"""Wayland live capture: a ``ScreenCast`` portal session and its PipeWire stream.

The screenshot portal in :mod:`coachhud.capture.portal` hands one image per request, which
is enough for "Ask now" but not for a live preview or a fast tick. The documented way to get
a stream is ``org.freedesktop.portal.ScreenCast``: the desktop asks the user once, hands back
a PipeWire node and a file descriptor, and the client decodes frames from that node.

Decoding is the only part that needs a library: GStreamer through PyGObject, declared as the
optional ``[fast-capture]`` extra and imported only when present. Without it this module says
exactly what is missing and the grabber falls back to one screenshot per tick — the pure
Python path the product guarantees. Nothing here is mandatory, nothing installs a system
Python binding, and no frame is ever written to disk.

The D-Bus calls go out as raw ``Message`` objects for the same reason as the screenshot
client: introspecting the portal parses XML whose property names some releases spell with
hyphens, which ``dbus-next`` rejects.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from PIL import Image

from coachhud.capture.portal import (
    DEFAULT_TIMEOUT_S,
    PORTAL_BUS,
    PORTAL_PATH,
    RESPONSE_SUCCESS,
    PortalDenied,
    PortalError,
    PortalUnavailable,
    _bus_address,
    _portal_call,
    _run_awaitable,
)

SCREENCAST_INTERFACE = "org.freedesktop.portal.ScreenCast"
SESSION_INTERFACE = "org.freedesktop.portal.Session"

#: What the user is told when the screen-cast permission dialog was cancelled: the
#: manual pass asserts this wording stays plain and actionable.
SCREENCAST_DENIED_MESSAGE = (
    "the screen-cast request was cancelled in the desktop's permission dialog: "
    "allow it once and attach the window again"
)

#: ``SelectSources`` source types.
SOURCE_MONITOR = 1
SOURCE_WINDOW = 2
SOURCE_VIRTUAL = 4

#: ``cursor_mode``: the cursor is never part of what the coach reads.
CURSOR_HIDDEN = 0
CURSOR_EMBEDDED = 1

#: How long a single ``try-pull-sample`` waits before reporting "no new frame".
FRAME_WAIT_S = 2.0

#: The pipeline every decoded frame goes through. ``path`` is the PipeWire socket the portal
#: handed us, ``target-object`` the node the user picked. ``drop`` keeps only the newest
#: frame, so a slow consumer never builds a backlog of stale advice.
PIPELINE_TEMPLATE = (
    "pipewiresrc path={fd} target-object={node} ! "
    "videoconvert ! video/x-raw,format=RGB ! "
    "appsink name=coachhud-sink sync=false max-buffers=2 drop=true emit-signals=false"
)


class StreamUnavailable(PortalUnavailable):
    """No live stream on this session: the portal, the extra, or the desktop said no."""


class StreamError(PortalError):
    """The stream was opened but a frame could not be decoded."""


@dataclass(frozen=True)
class StreamSource:
    """One stream the portal agreed to: its PipeWire node and its pixel size."""

    node_id: int
    width: int = 0
    height: int = 0
    x: int = 0
    y: int = 0

    def describe(self) -> str:
        """Return the node and its geometry the way the doctor and the log print them."""
        size = f"{self.width}x{self.height}" if self.width and self.height else "size unknown"
        return f"pipewire node {self.node_id} ({size} at {self.x},{self.y})"


def pipeline_description(fd: int, node_id: int) -> str:
    """Return the GStreamer pipeline that decodes one PipeWire node into RGB frames."""
    return PIPELINE_TEMPLATE.format(fd=int(fd), node=_escape_node(node_id))


def _escape_node(node_id: int) -> str:
    """PipeWire node identifiers are decimal in the portal: never a free-form string."""
    return str(int(node_id))


def decode_available() -> tuple[bool, str]:
    """Return whether frames can be decoded here, and the reason when they cannot.

    The check imports nothing permanently: a machine without the extra pays one failed
    import and keeps working through the screenshot portal.
    """
    try:
        import gi
    except Exception as exc:  # ImportError, but a broken GIRepository raises too
        return (
            False,
            "the [fast-capture] extra (PyGObject + GStreamer) is not installed: "
            f"pip install -e '.[fast-capture]' ({type(exc).__name__})",
        )
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
    except Exception as exc:
        return (
            False,
            "GStreamer is not usable through PyGObject: install the GStreamer 1.0 runtime "
            f"of your distribution ({exc})",
        )
    try:
        if not Gst.is_initialized():
            Gst.init(None)
        if Gst.ElementFactory.find("pipewiresrc") is None:
            return (
                False,
                "GStreamer has no pipewiresrc element: install the PipeWire plugin of your "
                "distribution (gstreamer1.0-pipewire)",
            )
    except Exception as exc:  # a half-installed GStreamer is a reason, not a traceback
        return False, f"GStreamer could not be queried: {exc}"
    return True, "GStreamer pipewiresrc"


@dataclass
class StreamSession:
    """An open portal session plus the PipeWire socket it handed over."""

    source: StreamSource
    fd: int
    session_path: str
    bus: Any = None
    closed: bool = field(default=False)

    def close(self) -> None:
        """Close the portal session and the file descriptor, once, whatever went wrong."""
        if self.closed:
            return
        self.closed = True
        if self.bus is not None:
            try:
                call = self.bus.call(
                    _message(
                        destination=PORTAL_BUS,
                        path=self.session_path,
                        interface=SESSION_INTERFACE,
                        member="Close",
                    )
                )
                if asyncio.iscoroutine(call):
                    _run_awaitable(lambda: call, 2.0)
            except Exception:  # the session may already be gone; nothing to recover
                pass
            with contextlib.suppress(Exception):
                self.bus.disconnect()
        try:
            import os

            os.close(self.fd)
        except OSError:
            pass


def _message(**kwargs: Any) -> Any:
    """Build a ``dbus-next`` ``Message`` (imported here so the module loads without it)."""
    from dbus_next import Message

    return Message(**kwargs)


def _fd_from_reply(reply: Any) -> int:
    """Take the unix file descriptor out of an ``OpenPipeWireRemote`` reply."""
    body = getattr(reply, "body", []) or []
    value = body[0] if body else None
    for attribute in ("take", "fileno"):
        method = getattr(value, attribute, None)
        if callable(method):
            return int(method())
    if isinstance(value, int):
        return value
    raise StreamError("the portal answered the stream request without a file descriptor")


def _source_from_props(entry: Any) -> StreamSource:
    """Turn one ``streams`` entry ``(u, a{sv})`` into a :class:`StreamSource`."""
    try:
        node_id, props = entry
    except (TypeError, ValueError) as exc:
        raise StreamError(f"the portal returned a malformed stream entry: {entry!r}") from exc
    size = props.get("size") if hasattr(props, "get") else None
    size_value = getattr(size, "value", size) or (0, 0)
    position = props.get("position") if hasattr(props, "get") else None
    position_value = getattr(position, "value", position) or (0, 0)
    try:
        width, height = int(size_value[0]), int(size_value[1])
        x, y = int(position_value[0]), int(position_value[1])
    except (TypeError, ValueError, IndexError):
        width = height = x = y = 0
    return StreamSource(int(node_id), width, height, x, y)


class PortalScreenCastClient:
    """The real client: a ``ScreenCast`` session through ``dbus-next`` and the session bus."""

    name = SCREENCAST_INTERFACE

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        bus_address: str | None = None,
        connect: Any = None,
        sources: int = SOURCE_MONITOR | SOURCE_WINDOW,
        cursor_mode: int = CURSOR_HIDDEN,
        multiple: bool = False,
    ) -> None:
        self.timeout = float(timeout)
        self._bus_address = bus_address
        self._connect = connect
        self.sources = int(sources)
        self.cursor_mode = int(cursor_mode)
        self.multiple = bool(multiple)
        self._probed: bool | None = None
        self._reason = ""

    # -------------------------------------------------------------- availability
    def available(self) -> bool:
        """Probe the portal once and remember the answer.

        This is about D-Bus only: whether frames can be decoded is a property of the
        decoder, so :class:`ScreenCastStream` asks both and reports whichever is missing.
        """
        if self._probed is None:
            try:
                _run_awaitable(self._probe, min(self.timeout, 5.0))
                self._probed = True
                self._reason = f"{SCREENCAST_INTERFACE} on the session bus"
            except PortalError as exc:
                self._probed = False
                self._reason = str(exc)
            except Exception as exc:  # a broken bus is a reason, not a traceback
                self._probed = False
                self._reason = f"the session bus could not be reached: {exc}"
        return bool(self._probed)

    @property
    def unavailable_reason(self) -> str:
        """Why :meth:`available` said no, in words the doctor can print."""
        return self._reason

    def describe(self) -> str:
        """Describe the portal, or why it cannot be used."""
        if not self.available():
            return f"Wayland ScreenCast unavailable: {self._reason}"
        where = self._bus_address or _bus_address() or "session bus"
        return f"Wayland ScreenCast ({SCREENCAST_INTERFACE}) on {where}"

    async def _probe(self) -> None:
        from dbus_next import Message, MessageType

        bus = await self._new_bus()
        try:
            reply = await bus.call(
                Message(
                    destination=PORTAL_BUS,
                    path=PORTAL_PATH,
                    interface="org.freedesktop.DBus.Introspectable",
                    member="Introspect",
                )
            )
            if reply.message_type == MessageType.ERROR:
                raise StreamUnavailable(f"{PORTAL_BUS} did not answer the introspection call")
            xml = str(reply.body[0]) if reply.body else ""
            if SCREENCAST_INTERFACE not in xml:
                raise StreamUnavailable(
                    f"this desktop exposes no {SCREENCAST_INTERFACE}: install the portal "
                    "backend of your desktop (for example xdg-desktop-portal-gnome)"
                )
        finally:
            bus.disconnect()

    # -------------------------------------------------------------------- session
    def open_stream(self) -> StreamSession:
        """Open a portal session and return it with its PipeWire socket.

        The awaitable enforces the portal timeout itself, so the outer guard only needs
        enough slack to let that typed error travel back to the caller.
        """
        return _run_awaitable(self._open, self.timeout + 5)

    async def _new_bus(self) -> Any:
        if self._connect is not None:
            return await self._connect()
        address = self._bus_address or _bus_address()
        if address is None:
            raise StreamUnavailable(
                "no session bus (DBUS_SESSION_BUS_ADDRESS is unset): the portal needs the "
                "graphical session, not a bare SSH login"
            )
        try:
            from dbus_next.aio import MessageBus
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise StreamUnavailable(f"dbus-next is not installed: {exc}") from exc
        try:
            return await MessageBus(bus_address=address).connect()
        except Exception as exc:
            raise StreamUnavailable(
                f"the session bus at {address} refused the connection: {exc}"
            ) from exc

    async def _open(self) -> StreamSession:
        from dbus_next import Variant

        bus = await self._new_bus()
        opened = False
        try:
            token = f"coachhud_cast_{id(bus) & 0xFFFF}"
            response, results = await _portal_call(
                bus,
                interface=SCREENCAST_INTERFACE,
                member="CreateSession",
                signature="a{sv}",
                body=[
                    {
                        "handle_token": Variant("s", token),
                        "session_handle_token": Variant("s", token),
                    }
                ],
                timeout=self.timeout,
            )
            _check_response(response, "CreateSession")
            session_handle = _value(results.get("session_handle"))
            if not isinstance(session_handle, str) or not session_handle:
                raise StreamError("the portal opened no session handle")
            response, _ = await _portal_call(
                bus,
                interface=SCREENCAST_INTERFACE,
                member="SelectSources",
                signature="oa{sv}",
                body=[
                    session_handle,
                    {
                        "handle_token": Variant("s", f"{token}_sources"),
                        "types": Variant("u", self.sources),
                        "multiple": Variant("b", self.multiple),
                        "cursor_mode": Variant("u", self.cursor_mode),
                    },
                ],
                timeout=self.timeout,
            )
            _check_response(response, "SelectSources")
            response, results = await _portal_call(
                bus,
                interface=SCREENCAST_INTERFACE,
                member="Start",
                signature="osa{sv}",
                body=[
                    session_handle,
                    "",
                    {"handle_token": Variant("s", f"{token}_start")},
                ],
                timeout=self.timeout,
            )
            _check_response(response, "Start")
            streams = _value(results.get("streams")) or []
            if not streams:
                raise StreamError("the portal started a session without a stream")
            source = _source_from_props(streams[0])

            reply = await bus.call(
                _message(
                    destination=PORTAL_BUS,
                    path=PORTAL_PATH,
                    interface=SCREENCAST_INTERFACE,
                    member="OpenPipeWireRemote",
                    signature="oa{sv}",
                    body=[session_handle, {}],
                )
            )
            from dbus_next import MessageType

            if reply.message_type == MessageType.ERROR:
                name = getattr(reply, "error_name", "") or "unknown error"
                raise StreamError(f"the portal refused the PipeWire socket: {name}".strip())
            fd = _fd_from_reply(reply)
            opened = True
            return StreamSession(source=source, fd=fd, session_path=session_handle, bus=bus)
        except PortalUnavailable as exc:
            if isinstance(exc, StreamUnavailable):
                raise
            # "this desktop has no ScreenCast" means the live transport is unavailable
            # here, which is exactly what the grabber falls back from.
            raise StreamUnavailable(str(exc)) from exc
        finally:
            if not opened:
                with contextlib.suppress(Exception):
                    bus.disconnect()


def _check_response(response: int, step: str) -> None:
    """Map a portal response code to the typed refusal the app reports."""
    from coachhud.capture.portal import RESPONSE_CANCELLED

    if response == RESPONSE_CANCELLED:
        raise PortalDenied(SCREENCAST_DENIED_MESSAGE)
    if response != RESPONSE_SUCCESS:
        raise StreamError(f"the portal returned response code {response} for {step}")


def _value(item: Any) -> Any:
    """Unwrap a ``dbus-next`` ``Variant`` (which carries ``.value``) or return it as is."""
    return getattr(item, "value", item)


class GstPipeWireDecoder:
    """Decode frames from a PipeWire node with GStreamer, when the extra is installed."""

    name = "gstreamer pipewire"

    def __init__(self, fd: int, node_id: int) -> None:
        self.fd = int(fd)
        self.node_id = int(node_id)
        self._pipeline: Any = None
        self._sink: Any = None
        self._gst: Any = None
        self._started = False

    def available(self) -> bool:
        """Return True when GStreamer and its PipeWire source can be used."""
        return decode_available()[0]

    def describe(self) -> str:
        """Return the pipeline that decodes this node."""
        return pipeline_description(self.fd, self.node_id)

    def start(self) -> None:
        """Build the pipeline and put it in ``PLAYING``."""
        if self._started:
            return
        ready, reason = decode_available()
        if not ready:
            raise StreamUnavailable(reason)
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        self._gst = Gst
        if not Gst.is_initialized():
            Gst.init(None)
        pipeline = Gst.parse_launch(self.describe())
        sink = pipeline.get_by_name("coachhud-sink")
        if sink is None:
            raise StreamError("the decode pipeline has no appsink")
        pipeline.set_state(Gst.State.PLAYING)
        self._pipeline = pipeline
        self._sink = sink
        self._started = True

    def read(self, timeout_s: float = FRAME_WAIT_S) -> Image.Image | None:
        """Return the newest decoded frame, or None when none arrived in time."""
        if not self._started:
            self.start()
        gst = self._gst
        sample = self._sink.emit("try-pull-sample", int(max(0.0, timeout_s) * gst.SECOND))
        if sample is None:
            return None
        return _image_from_sample(sample)

    def close(self) -> None:
        """Tear the pipeline down; never leave a decoder thread behind."""
        if self._pipeline is not None:
            with contextlib.suppress(Exception):
                self._pipeline.set_state(self._gst.State.NULL)
        self._pipeline = None
        self._sink = None
        self._started = False


def _image_from_sample(sample: Any) -> Image.Image:
    """Convert one GStreamer ``GstSample`` of RGB frames into a Pillow image."""
    from gi.repository import Gst

    buffer = sample.get_buffer()
    caps = sample.get_caps()
    structure = caps.get_structure(0) if caps is not None else None
    if structure is None:
        raise StreamError("a decoded frame arrived without caps")
    width = int(structure.get_value("width"))
    height = int(structure.get_value("height"))
    ok, mapped = buffer.map(Gst.MapFlags.READ)
    if not ok:
        raise StreamError("the decoded frame could not be mapped for reading")
    try:
        stride = buffer.get_size() // max(1, height)
        data = bytes(mapped.data)
    finally:
        buffer.unmap(mapped)
    expected = width * height * 3
    if len(data) < expected:
        raise StreamError(f"a decoded frame is {len(data)} bytes, expected {expected}")
    return Image.frombuffer("RGB", (width, height), data[:expected], "raw", "RGB", stride, 1).copy()


@runtime_checkable
class StreamClient(Protocol):
    """Anything that can hand back live frames of the attached source."""

    name: str

    @property
    def fps(self) -> float:
        """Return the rate the preview may tick at while this stream runs."""

    def available(self) -> bool:
        """Return True when a stream can be opened right now."""

    def describe(self) -> str:
        """Return a short human description for the doctor."""

    def next_image(self, timeout_s: float = FRAME_WAIT_S) -> Image.Image | None:
        """Return the newest frame, or None when nothing new arrived in time."""

    def close(self) -> None:
        """Release the session, the socket and the decoder."""


class ScreenCastStream:
    """The live path: open a portal session once, then pull frames from it."""

    name = "wayland_screencast"

    def __init__(
        self,
        client: PortalScreenCastClient | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        decoder_factory: Any = None,
        decoder_ready: Any = None,
    ) -> None:
        self.client = client or PortalScreenCastClient(timeout=timeout)
        self.timeout = float(timeout)
        self._decoder_factory = decoder_factory or GstPipeWireDecoder
        # A caller that brings its own decoder says whether it can decode; the shipped
        # GStreamer decoder answers with the extra's own availability probe.
        self._decoder_ready = decoder_ready or (
            decode_available if decoder_factory is None else (lambda: (True, "injected decoder"))
        )
        self._session: StreamSession | None = None
        self._decoder: Any = None
        self._failed: str = ""
        self.rate = 10.0

    def _ready(self) -> tuple[bool, str]:
        """Return whether this stream can produce frames, and why not when it cannot."""
        if self._session is not None:
            return True, self.client.name
        ready, detail = self._decoder_ready()
        if not ready:
            return False, detail
        if not self.client.available():
            return False, self.client.unavailable_reason
        return True, detail

    @property
    def fps(self) -> float:
        """Return the rate the preview may tick at (the decoder runs as fast as it can)."""
        return self.rate

    def available(self) -> bool:
        """Return True when a stream can be opened on this session."""
        return self._ready()[0]

    @property
    def unavailable_reason(self) -> str:
        """Why the stream is not running, in words the UI and the doctor print."""
        if self._failed:
            return self._failed
        return self._ready()[1]

    def describe(self) -> str:
        """Describe the stream: the node geometry and where it came from."""
        if self._session is not None:
            return f"{self.client.name}: {self._session.source.describe()}"
        ready, detail = self._ready()
        if not ready:
            return f"{self.client.describe()}; no live stream: {detail}"
        return f"{self.client.describe()}; live PipeWire stream via {detail}"

    def next_image(self, timeout_s: float = FRAME_WAIT_S) -> Image.Image | None:
        """Return the newest live frame, opening the session on the first call."""
        if self._decoder is None:
            self._open()
        if self._decoder is None:
            return None
        try:
            return self._decoder.read(timeout_s)
        except StreamError:
            raise
        except Exception as exc:  # a decoder failure must be a reason, not a traceback
            self._failed = f"the stream stopped decoding: {exc}"
            self.close()
            raise StreamError(self._failed) from exc

    def _open(self) -> None:
        ready, detail = self._ready()
        if not ready:
            self._failed = detail
            return
        try:
            self._session = self.client.open_stream()
            self._decoder = self._decoder_factory(self._session.fd, self._session.source.node_id)
            self._decoder.start()
        except PortalDenied:
            self.close()
            raise
        except PortalError as exc:
            self._failed = str(exc)
            self.close()
            if isinstance(exc, PortalUnavailable) and not isinstance(exc, StreamUnavailable):
                # "this desktop has no ScreenCast" is the stream being unavailable here,
                # not a broken request: the grabber falls back to one screenshot per ask.
                raise StreamUnavailable(str(exc)) from exc
        except Exception as exc:
            self._failed = f"the stream could not be opened: {exc}"
            self.close()

    def close(self) -> None:
        """Release the decoder, the socket and the portal session."""
        if self._decoder is not None:
            with contextlib.suppress(Exception):
                self._decoder.close()
        self._decoder = None
        if self._session is not None:
            self._session.close()
        self._session = None


class FakeStreamClient:
    """A live stream stand-in: fixed frames, no bus and no PipeWire, for tests and CI."""

    name = "fake screencast"

    def __init__(
        self,
        images: list[Image.Image] | None = None,
        *,
        failure: Exception | None = None,
        fps: float = 10.0,
    ) -> None:
        self.images = images or [Image.new("RGB", (640, 360), (32, 64, 96))]
        self.failure = failure
        self.rate = float(fps)
        self.frames = 0
        self.closed = 0
        self._index = 0

    @property
    def fps(self) -> float:
        """Return the rate the stand-in claims to run at."""
        return self.rate

    def available(self) -> bool:
        """The stand-in needs no bus: it is available unless it was told to fail."""
        return self.failure is None

    @property
    def unavailable_reason(self) -> str:
        """Why the stand-in is not running, in the words the grabber reports."""
        return "" if self.failure is None else str(self.failure)

    def describe(self) -> str:
        """Describe the stand-in for the doctor and the log."""
        return f"fake screencast ({len(self.images)} frame(s), no D-Bus, no PipeWire)"

    def next_image(self, timeout_s: float = FRAME_WAIT_S) -> Image.Image | None:
        """Return the next fixed frame, cycling through the script."""
        if self.failure is not None:
            raise self.failure
        image = self.images[self._index % len(self.images)]
        self._index += 1
        self.frames += 1
        return image.copy()

    def close(self) -> None:
        """Record that the stream was released."""
        self.closed += 1


__all__ = [
    "CURSOR_EMBEDDED",
    "CURSOR_HIDDEN",
    "FRAME_WAIT_S",
    "PIPELINE_TEMPLATE",
    "SCREENCAST_DENIED_MESSAGE",
    "SCREENCAST_INTERFACE",
    "SESSION_INTERFACE",
    "SOURCE_MONITOR",
    "SOURCE_VIRTUAL",
    "SOURCE_WINDOW",
    "FakeStreamClient",
    "GstPipeWireDecoder",
    "PortalScreenCastClient",
    "ScreenCastStream",
    "StreamClient",
    "StreamError",
    "StreamSession",
    "StreamSource",
    "StreamUnavailable",
    "decode_available",
    "pipeline_description",
]
