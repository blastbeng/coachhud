"""One MCP server connection, kept alive in its own thread and event loop.

The official SDK is asynchronous and its transports use AnyIO task groups, which
require the context manager to be entered and left in the same task. So instead of
sprinkling ``asyncio.run`` per call, a session owns a thread whose loop runs one
long-lived task: it enters the transport, initialises the client, then serves a
queue of requests until it is asked to stop. Everything the rest of the app sees is
synchronous and bounded by the configured timeout.

Nothing here synthesises input or touches a game process; a session runs the
command or URL the user configured, and nothing else.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import os
import sys
import threading
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO

from coachhud.mcpclient.spec import ServerSpec
from coachhud.security import spawn
from coachhud.security.policy import denied_reason

if TYPE_CHECKING:
    from coachhud.providers.cancel import CancelToken


class MCPError(RuntimeError):
    """An MCP server could not be used; the message says what happened."""


class MCPCancelled(MCPError):
    """The player stopped the request while this MCP call was in flight."""


class MCPUnavailable(MCPError):
    """The server is not running (never started, stopped, or crashed)."""


class MCPTimeout(MCPError):
    """An operation exceeded the configured timeout."""


@dataclass(frozen=True)
class DiscoveredTool:
    """One tool as the server describes it, with the fair-play verdict."""

    name: str
    description: str = ""
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    read_only: bool | None = None
    denied: str | None = None

    @property
    def mutating(self) -> bool:
        """Return True when the tool is not known to be read-only."""
        return self.read_only is not True

    def describe(self) -> str:
        """Return a one-line summary for the CLI and the settings matrix."""
        access = "read-only" if self.read_only is True else "mutating"
        if self.denied:
            access = f"denied: {self.denied}"
        text = " ".join(self.description.split())[:80]
        return f"{self.name} ({access})" + (f": {text}" if text else "")


@dataclass(frozen=True)
class ToolOutput:
    """The text one tool call returned, already flattened."""

    text: str
    is_error: bool = False
    chars: int = 0

    def describe(self) -> str:
        """Return a one-line summary for the notes and the call log."""
        state = "error" if self.is_error else "ok"
        return f"{state}, {self.chars} chars"


# The JSON-RPC code the SDK uses for a request that outlived its read timeout.
REQUEST_TIMEOUT_CODE = -32001
# A short per-call timeout must not make the handshake impossible: a server process
# may need seconds to import and boot before it answers ``initialize``. One-off calls
# still pass the configured timeout explicitly, so this only relaxes discovery.
HANDSHAKE_FLOOR_S = 15.0

#: What a stdio server inherits from the app's environment; everything else it needs
#: comes from its own ``env`` table in the configuration. Matches the platform-specific
#: safe subset the official SDK passes to a stdio server: Windows needs ``SYSTEMROOT``
#: and ``USERPROFILE`` for the interpreter to start at all, ``COMSPEC``/``PATHEXT``/
#: ``PROGRAMFILES`` to resolve ``npm``, ``git`` and ``.cmd`` shims, POSIX needs ``HOME``
#: and ``PATH``.
_WINDOWS_INHERITED_ENV = (
    "APPDATA",
    "COMSPEC",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "PATH",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMW6432",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "USERNAME",
    "USERPROFILE",
    "WINDIR",
)
_POSIX_INHERITED_ENV = ("HOME", "LOGNAME", "PATH", "SHELL", "TERM", "USER")

_EOF = object()


def _inherited_env_keys() -> tuple[str, ...]:
    """Return the safe inheritance list for this platform, as the SDK defines it."""
    return _WINDOWS_INHERITED_ENV if sys.platform == "win32" else _POSIX_INHERITED_ENV


def _default_environment() -> dict[str, str]:
    """Return the safe environment subset a stdio MCP server inherits."""
    env: dict[str, str] = {}
    for key in _inherited_env_keys():
        value = os.environ.get(key)
        if value is None or value.startswith("()"):
            continue
        env[key] = value
    return env


class _StdioReadStream:
    """A minimal ReadStream over the child's stdout pipe, one JSON-RPC line at a time.

    The pipe is blocking, so a daemon thread reads it and hands each parsed message to
    the asyncio loop through a queue; the protocol client sees the same stream contract
    the SDK's own transport provides, while the child was started by the spawn chokepoint.
    """

    def __init__(self, process: spawn.Process, loop: asyncio.AbstractEventLoop) -> None:
        self._process = process
        self._loop = loop
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._closed = False
        self._thread = threading.Thread(
            target=self._read_lines, name="coachhud-mcp-stdout", daemon=True
        )
        self._thread.start()

    def _read_lines(self) -> None:
        from mcp import types
        from mcp.shared.message import SessionMessage

        stdout = self._process.stdout
        try:
            if stdout is not None:
                for raw in iter(stdout.readline, b""):
                    line = raw.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    try:
                        message = types.jsonrpc_message_adapter.validate_json(line, by_name=False)
                        item: Any = SessionMessage(message)
                    except Exception as exc:  # parse errors are values the session surfaces
                        item = exc
                    self._deliver(item)
        except (OSError, ValueError):
            pass
        finally:
            self._deliver(_EOF)

    def _deliver(self, item: Any) -> None:
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._queue.put_nowait, item)

    def close(self) -> None:
        self._closed = True
        self._deliver(_EOF)

    async def receive(self) -> Any:
        item = await self._queue.get()
        if item is _EOF:
            self._closed = True
            raise StopAsyncIteration
        return item

    def __aiter__(self) -> _StdioReadStream:
        return self

    async def __anext__(self) -> Any:
        return await self.receive()

    async def aclose(self) -> None:
        self.close()

    async def __aenter__(self) -> _StdioReadStream:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.close()


class _StdioWriteStream:
    """A minimal WriteStream that writes one JSON-RPC line to the child's stdin pipe."""

    def __init__(self, process: spawn.Process) -> None:
        self._process = process
        self._closed = False
        self._lock = threading.Lock()

    async def send(self, item: Any, /) -> None:
        from anyio import BrokenResourceError, ClosedResourceError

        if self._closed:
            raise ClosedResourceError()
        text = item.message.model_dump_json(by_alias=True, exclude_unset=True)
        data = (text + "\n").encode("utf-8")
        try:
            await asyncio.to_thread(self._write, data)
        except (OSError, ValueError) as exc:
            self._closed = True
            raise BrokenResourceError() from exc

    def _write(self, data: bytes) -> None:
        with self._lock:
            stdin = self._process.stdin
            if stdin is None:
                raise BrokenPipeError("the MCP server has no stdin")
            stdin.write(data)
            stdin.flush()

    async def aclose(self) -> None:
        self._closed = True
        with contextlib.suppress(OSError, ValueError):
            if self._process.stdin is not None:
                self._process.stdin.close()

    async def __aenter__(self) -> _StdioWriteStream:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()


@contextlib.asynccontextmanager
async def _stdio_transport(
    spec: ServerSpec, *, stderr: TextIO | None
) -> AsyncIterator[tuple[Any, Any]]:
    """Start the configured stdio server through the chokepoint and yield its streams."""
    env = _default_environment() | (spec.resolved_env() or {})
    process = spawn.start_mcp_server(
        [spec.command, *spec.args],
        env=env,
        cwd=spec.resolved_cwd(),
        stderr=stderr,
    )
    read = _StdioReadStream(process, asyncio.get_running_loop())
    write = _StdioWriteStream(process)
    try:
        yield read, write
    finally:
        await write.aclose()
        await read.aclose()
        with contextlib.suppress(Exception):
            await asyncio.to_thread(spawn.stop_process, process)


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError | concurrent.futures.TimeoutError):
        return True
    return getattr(exc, "code", None) == REQUEST_TIMEOUT_CODE


def _describe_failure(exc: BaseException) -> str:
    """Describe a failure so an ExceptionGroup still names its real cause.

    AnyIO wraps transport failures in a task group, whose ``str()`` says only "unhandled
    errors in a TaskGroup"; the actionable text is on the leaf exception inside it.
    """
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        leaves = [_describe_failure(item) for item in exc.exceptions]
        unique = list(dict.fromkeys(leaves))
        return " / ".join(unique) if unique else type(exc).__name__
    detail = str(exc)
    return f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__


def _wrap(spec: ServerSpec, exc: BaseException) -> MCPError:
    if isinstance(exc, MCPError):
        return exc
    if _is_timeout(exc):
        return MCPTimeout(f"{spec.id}: timed out after {spec.timeout_s:g}s")
    return MCPError(f"{spec.id}: {_describe_failure(exc)}")


def flatten_content(content: Any) -> str:
    """Return the text of a call result, naming non-text parts instead of rendering them."""
    parts: list[str] = []
    for item in content or []:
        kind = getattr(item, "type", "")
        if kind == "text":
            parts.append(str(getattr(item, "text", "")))
        elif kind in {"image", "audio"}:
            parts.append(f"[non-text content omitted: {kind}]")
        elif kind == "resource":
            parts.append("[resource content omitted]")
        else:
            parts.append(f"[{kind or 'content'} omitted]")
    return "\n".join(part for part in parts if part)


class ServerSession:
    """A running connection to one configured MCP server."""

    def __init__(
        self,
        spec: ServerSpec,
        *,
        client_name: str = "coachhud",
        client_version: str = "",
        stderr_path: Path | None = None,
    ) -> None:
        self.spec = spec
        self.client_name = client_name
        self.client_version = client_version
        # The server's own diagnostics go to a file, never to the app's console:
        # third-party noise must not look like CoachHUD output.
        self.stderr_path = stderr_path
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[tuple[str, concurrent.futures.Future, Any]] | None = None
        self._ready = threading.Event()
        self._startup_error: MCPError | None = None
        self._session: Any = None
        self._wedged = False

    # ------------------------------------------------------------------ lifecycle

    @property
    def running(self) -> bool:
        """Return True while the connection thread is serving requests."""
        return (
            self._thread is not None
            and self._thread.is_alive()
            and self._queue is not None
            and self._startup_error is None
            and not self._wedged
        )

    def start(self) -> None:
        """Start the server and complete the MCP handshake, or raise :class:`MCPError`."""
        if self.running:
            return
        if self._thread is not None:
            self.stop()
        self._ready.clear()
        self._startup_error = None
        self._wedged = False
        self._thread = threading.Thread(
            target=self._thread_main, name=f"coachhud-mcp-{self.spec.id}", daemon=True
        )
        self._thread.start()
        if not self._ready.wait(max(self.spec.timeout_s, HANDSHAKE_FLOOR_S) + 5):
            self.stop()
            raise MCPTimeout(f"{self.spec.id}: no handshake within {self.spec.timeout_s:g}s")
        if self._startup_error is not None:
            error = self._startup_error
            self.stop()
            raise error

    def stop(self) -> None:
        """Ask the session to close the transport and stop its thread, best effort."""
        loop, queue, thread = self._loop, self._queue, self._thread
        if thread is None:
            return
        if loop is not None and queue is not None and not loop.is_closed():
            future: concurrent.futures.Future = concurrent.futures.Future()
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(queue.put_nowait, ("stop", future, None))
            with contextlib.suppress(Exception):
                future.result(timeout=5)
        thread.join(timeout=5)
        self._thread = None
        self._loop = None
        self._queue = None
        self._session = None
        self._wedged = False

    def restart(self) -> None:
        """Stop and start again, so the next call gets a fresh process."""
        self.stop()
        self.start()

    def health(self) -> bool:
        """Return True when the server answers a ping right now."""
        try:
            self._submit("ping")
        except MCPError:
            return False
        return True

    # -------------------------------------------------------------------- requests

    def list_tools(self) -> list[DiscoveredTool]:
        """Return every tool the server advertises, with the fair-play verdict."""
        raw = self._submit("list")
        tools: list[DiscoveredTool] = []
        for item in raw:
            name = str(getattr(item, "name", "") or "")
            annotations = getattr(item, "annotations", None)
            read_only = getattr(annotations, "readOnlyHint", None)
            schema = dict(getattr(item, "input_schema", None) or {})
            tools.append(
                DiscoveredTool(
                    name=name,
                    description=str(getattr(item, "description", "") or ""),
                    input_schema=schema,
                    read_only=read_only if isinstance(read_only, bool) else None,
                    denied=denied_reason(name, schema),
                )
            )
        return tools

    def call(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        timeout_s: float | None = None,
        cancel: CancelToken | None = None,
    ) -> ToolOutput:
        """Run one tool and return its flattened text, or raise :class:`MCPError`.

        ``cancel`` lets a stop end the wait promptly and cancels the pending request
        inside the session loop instead of blocking until the timeout.
        """
        result = self._submit(
            "call",
            {
                "name": name,
                "arguments": dict(arguments or {}),
                "timeout_s": timeout_s if timeout_s is not None else self.spec.timeout_s,
                "cancel": cancel,
            },
            timeout_s,
            cancel=cancel,
        )
        text = flatten_content(getattr(result, "content", None))
        structured = getattr(result, "structured_content", None)
        if not text and structured:
            import json

            text = json.dumps(structured, ensure_ascii=False)
        return ToolOutput(
            text=text,
            is_error=bool(getattr(result, "is_error", False)),
            chars=len(text),
        )

    # ------------------------------------------------------------------- internals

    def _submit(
        self,
        op: str,
        payload: Any = None,
        timeout_s: float | None = None,
        *,
        cancel: CancelToken | None = None,
    ) -> Any:
        loop, queue = self._loop, self._queue
        if not self.running or loop is None or queue is None:
            raise MCPUnavailable(f"{self.spec.id}: the server is not running")
        if cancel is not None and cancel.cancelled:
            raise MCPCancelled(f"{self.spec.id}: {op} was cancelled")
        budget = self.spec.timeout_s if timeout_s is None else timeout_s
        # One second of grace over the SDK's own read timeout, so a server-side
        # timeout comes back as its own error instead of racing this one.
        timeout = budget + 1
        future: concurrent.futures.Future = concurrent.futures.Future()
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (op, future, payload))
        except RuntimeError as exc:  # the loop closed between the check and the call
            raise MCPUnavailable(f"{self.spec.id}: the connection is closed ({exc})") from exc
        deadline = time.monotonic() + timeout
        while True:
            if cancel is not None and cancel.cancelled:
                raise MCPCancelled(f"{self.spec.id}: {op} was cancelled")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                # The request is still queued inside the loop: treat the connection as
                # unusable and let the next call start it again.
                self._wedged = True
                raise MCPTimeout(f"{self.spec.id}: {op} timed out after {budget:g}s")
            try:
                return future.result(timeout=min(0.05, remaining))
            except concurrent.futures.TimeoutError:
                continue
            except MCPError:
                raise
            except Exception as exc:
                raise _wrap(self.spec, exc) from exc

    async def _call_tool(self, payload: Mapping[str, Any]) -> Any:
        """Run one tool call inside the session loop, watching the cancel token."""
        request = self._session.call_tool(
            payload["name"],
            payload["arguments"],
            read_timeout_seconds=float(payload.get("timeout_s") or self.spec.timeout_s),
        )
        token = payload.get("cancel")
        if token is None:
            return await request
        task = asyncio.ensure_future(request)
        try:
            while not task.done():
                if token.cancelled:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await task
                    raise MCPCancelled(f"{self.spec.id}: the tool {payload['name']} was cancelled")
                await asyncio.sleep(0.05)
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except BaseException as exc:
            self._startup_error = _wrap(self.spec, exc)
            self._ready.set()
        finally:
            with contextlib.suppress(Exception):
                loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()
            self._loop = None

    async def _serve(self) -> None:
        from mcp import ClientSession

        self._queue = asyncio.Queue()
        async with AsyncExitStack() as stack:
            read, write = await self._open(stack)
            session = await stack.enter_async_context(
                ClientSession(
                    read,
                    write,
                    read_timeout_seconds=max(self.spec.timeout_s, HANDSHAKE_FLOOR_S),
                )
            )
            await session.initialize()
            self._session = session
            self._ready.set()
            await self._pump()

    async def _open(self, stack: AsyncExitStack) -> tuple[Any, Any]:
        """Enter the configured transport and return its read/write streams."""
        if self.spec.transport == "stdio":
            errlog = self._errlog(stack)
            return await stack.enter_async_context(_stdio_transport(self.spec, stderr=errlog))

        headers = self.spec.resolved_headers()
        if self.spec.transport == "sse":
            from mcp.client.sse import sse_client

            return await stack.enter_async_context(
                sse_client(self.spec.url, headers=headers or None, timeout=self.spec.timeout_s)
            )

        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        http_client = await stack.enter_async_context(
            create_mcp_http_client(headers=headers or None)
        )
        streams = await stack.enter_async_context(
            streamable_http_client(self.spec.url, http_client=http_client)
        )
        return streams[0], streams[1]

    def _errlog(self, stack: AsyncExitStack) -> TextIO | None:
        """Return the stream the server's stderr goes to, and close it with the session."""
        if self.stderr_path is None:
            return None
        try:
            self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
            handle = self.stderr_path.open("a", encoding="utf-8", errors="replace")
        except OSError:
            return None
        stack.callback(handle.close)
        return handle

    async def _pump(self) -> None:
        """Serve queued requests until a stop is asked for or the transport ends."""
        assert self._queue is not None
        while True:
            op, future, payload = await self._queue.get()
            if op == "stop":
                if not future.done():
                    future.set_result(None)
                return
            try:
                if op == "ping":
                    await self._session.send_ping()
                    result: Any = True
                elif op == "list":
                    result = await self._list_all()
                elif op == "call":
                    result = await self._call_tool(payload)
                else:  # pragma: no cover - guarded by _submit callers
                    raise MCPError(f"{self.spec.id}: unknown operation {op!r}")
            except Exception as exc:
                if not future.done():
                    future.set_exception(_wrap(self.spec, exc))
            else:
                if not future.done():
                    future.set_result(result)

    async def _list_all(self) -> list[Any]:
        """Walk every page of ``tools/list`` so discovery is complete."""
        from mcp import types

        collected: list[Any] = []
        params = None
        while True:
            page = await self._session.list_tools(params=params)
            collected.extend(page.tools)
            cursor = getattr(page, "next_cursor", None)
            if not cursor:
                return collected
            params = types.PaginatedRequestParams(cursor=cursor)


__all__ = [
    "DiscoveredTool",
    "MCPCancelled",
    "MCPError",
    "MCPTimeout",
    "MCPUnavailable",
    "ServerSession",
    "ToolOutput",
    "flatten_content",
]
