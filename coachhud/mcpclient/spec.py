"""MCP server specifications: what the user configured, validated into objects.

The configuration holds MCP servers as ``[[mcp.servers]]`` tables; this module is
the one place that knows their shape. It never starts a server and never talks to
one: it turns a table into a :class:`ServerSpec` (plus the per-tool rules) and
reports every problem with a message that says which key is wrong.

Defaults are the posture the product promises: a server is disabled unless the
user enabled it, an unknown tool starts at ``ask``, and a tool the fair-play
denylist names is refused whatever the file says.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from coachhud.security.policy import denied_reason

SERVER_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")
TRANSPORTS = ("stdio", "http", "sse")
STARTUP_MODES = ("on_demand", "manual")
POLICIES = ("auto", "ask", "deny")
DEFAULT_TIMEOUT_S = 30.0
DEFAULT_MAX_OUTPUT_CHARS = 4000

SERVER_KEYS = {
    "id",
    "label",
    "transport",
    "command",
    "args",
    "env",
    "cwd",
    "url",
    "headers",
    "enabled",
    "startup",
    "timeout_s",
    "allowlist_mode",
    "exclude",
    "max_output_chars",
    "note",
    "tools",
}
TOOL_KEYS = {"policy", "description", "note", "read_only", "max_output_chars"}


class MCPConfigError(ValueError):
    """One or more MCP server tables are unusable, reported together."""

    def __init__(self, problems: str | Sequence[str]) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        detail = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(f"invalid MCP server configuration:\n{detail}")


@dataclass(frozen=True)
class ToolRule:
    """What the user decided about one tool, before discovery adds defaults."""

    policy: str = "ask"
    description: str = ""
    note: str = ""
    read_only: bool | None = None
    max_output_chars: int = 0


@dataclass(frozen=True)
class ServerSpec:
    """One configured MCP server."""

    id: str
    transport: str = "stdio"
    label: str = ""
    command: str = ""
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    cwd: str = ""
    url: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    enabled: bool = False
    startup: str = "on_demand"
    timeout_s: float = DEFAULT_TIMEOUT_S
    allowlist_mode: bool = False
    exclude: tuple[str, ...] = ()
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS
    note: str = ""
    tools: Mapping[str, ToolRule] = field(default_factory=dict)

    def describe(self) -> str:
        """Return a one-line summary for the CLI, the doctor and the status badge."""
        if self.transport == "stdio":
            where = " ".join(part for part in (self.command, *self.args) if part) or "no command"
        else:
            where = self.url or "no url"
        state = "enabled" if self.enabled else "disabled"
        return (
            f"{self.id}: {self.transport} {where} ({state}, {self.startup}, "
            f"{self.timeout_s:g}s timeout, {len(self.tools)} rule(s))"
        )

    def rule(self, tool_name: str) -> ToolRule:
        """Return the configured rule for a tool, defaulting to ``ask``."""
        return self.tools.get(tool_name, ToolRule())

    def listed(self, tool_name: str) -> bool:
        """Return True when the allowlist/exclude settings let this tool be offered."""
        if tool_name in self.exclude:
            return False
        if self.allowlist_mode:
            return tool_name in self.tools
        return True

    def output_cap(self, tool_name: str) -> int:
        """Return the character cap for one tool's output."""
        rule = self.rule(tool_name)
        return rule.max_output_chars or self.max_output_chars

    def resolved_env(self, environ: Mapping[str, str] | None = None) -> dict[str, str]:
        """Return the server environment with ``${NAME}`` references expanded."""
        source = os.environ if environ is None else environ
        return {key: _expand(value, source) for key, value in self.env.items()}

    def resolved_headers(self, environ: Mapping[str, str] | None = None) -> dict[str, str]:
        """Return the HTTP headers with ``${NAME}`` references expanded."""
        source = os.environ if environ is None else environ
        return {key: _expand(value, source) for key, value in self.headers.items()}

    def resolved_cwd(self, environ: Mapping[str, str] | None = None) -> str | None:
        """Return the working directory with references expanded, or None."""
        if not self.cwd:
            return None
        return _expand(self.cwd, os.environ if environ is None else environ)


_DEFAULT_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand(text: str, environ: Mapping[str, str]) -> str:
    return _DEFAULT_ENV.sub(lambda match: environ.get(match.group(1), match.group(0)), text)


def _string_list(value: Any, path: str, problems: list[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        problems.append(f"{path}: expected a list of strings")
        return ()
    return tuple(value)


def _string_table(value: Any, path: str, problems: list[str]) -> dict[str, str]:
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not isinstance(item, str) for key, item in value.items()
    ):
        problems.append(f"{path}: expected a table of strings")
        return {}
    return dict(value)


def _parse_tool_rule(name: str, raw: Any, path: str, problems: list[str]) -> ToolRule:
    if isinstance(raw, str):
        raw = {"policy": raw}
    if not isinstance(raw, dict):
        problems.append(f"{path}: expected a table or a policy string")
        return ToolRule()
    problems.extend(f"{path}.{key}: unknown setting" for key in raw if key not in TOOL_KEYS)
    policy = raw.get("policy", "ask")
    if policy not in POLICIES:
        problems.append(f"{path}.policy: expected one of {', '.join(POLICIES)}, got {policy!r}")
        policy = "ask"
    read_only = raw.get("read_only")
    if read_only is not None and not isinstance(read_only, bool):
        problems.append(f"{path}.read_only: expected true or false")
        read_only = None
    cap = raw.get("max_output_chars", 0)
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        problems.append(f"{path}.max_output_chars: expected a non-negative integer")
        cap = 0
    reason = denied_reason(name)
    if reason:
        problems.append(f"{path}: the fair-play policy denies {name!r} ({reason})")
    return ToolRule(
        policy=str(policy),
        description=str(raw.get("description", "") or ""),
        note=str(raw.get("note", "") or ""),
        read_only=read_only,
        max_output_chars=cap,
    )


def _parse_server(raw: Any, index: int) -> tuple[ServerSpec | None, list[str]]:
    path = f"mcp.servers[{index}]"
    problems: list[str] = []
    if not isinstance(raw, dict):
        return None, [f"{path}: expected a table"]

    problems.extend(f"{path}.{key}: unknown setting" for key in raw if key not in SERVER_KEYS)

    server_id = raw.get("id")
    if not isinstance(server_id, str) or not SERVER_ID.fullmatch(server_id):
        problems.append(f"{path}.id: required, lowercase letters, digits, '-' and '_'")
        server_id = ""

    transport = raw.get("transport", "stdio")
    if transport not in TRANSPORTS:
        problems.append(
            f"{path}.transport: expected one of {', '.join(TRANSPORTS)}, got {transport!r}"
        )
        transport = "stdio"

    command = raw.get("command", "")
    if not isinstance(command, str):
        problems.append(f"{path}.command: expected a string")
        command = ""
    url = raw.get("url", "")
    if not isinstance(url, str):
        problems.append(f"{path}.url: expected a string")
        url = ""
    if transport == "stdio" and not command.strip():
        problems.append(f"{path}.command: required for the stdio transport")
    if transport != "stdio" and not url.startswith(("http://", "https://")):
        problems.append(f"{path}.url: required for the {transport} transport, http(s) only")
    if transport == "stdio" and url.strip():
        problems.append(f"{path}.url: only used by the http and sse transports")

    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        problems.append(f"{path}.enabled: expected true or false")
        enabled = False

    startup = raw.get("startup", "on_demand")
    if startup not in STARTUP_MODES:
        problems.append(
            f"{path}.startup: expected one of {', '.join(STARTUP_MODES)}, got {startup!r}"
        )
        startup = "on_demand"

    timeout = raw.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or not 1 <= timeout <= 300:
        problems.append(f"{path}.timeout_s: expected a number between 1 and 300")
        timeout = DEFAULT_TIMEOUT_S

    cap = raw.get("max_output_chars", DEFAULT_MAX_OUTPUT_CHARS)
    if isinstance(cap, bool) or not isinstance(cap, int) or not 200 <= cap <= 40_000:
        problems.append(f"{path}.max_output_chars: expected an integer between 200 and 40000")
        cap = DEFAULT_MAX_OUTPUT_CHARS

    allowlist = raw.get("allowlist_mode", False)
    if not isinstance(allowlist, bool):
        problems.append(f"{path}.allowlist_mode: expected true or false")
        allowlist = False

    args = _string_list(raw.get("args", []), f"{path}.args", problems)
    exclude = _string_list(raw.get("exclude", []), f"{path}.exclude", problems)
    env = _string_table(raw.get("env", {}), f"{path}.env", problems)
    headers = _string_table(raw.get("headers", {}), f"{path}.headers", problems)

    tools_raw = raw.get("tools", {})
    if not isinstance(tools_raw, dict):
        problems.append(f"{path}.tools: expected a table of tool rules")
        tools_raw = {}
    tools = {
        name: _parse_tool_rule(name, rule, f"{path}.tools.{name}", problems)
        for name, rule in tools_raw.items()
        if isinstance(name, str)
    }

    spec = ServerSpec(
        id=str(server_id or ""),
        transport=str(transport),
        label=str(raw.get("label", "") or ""),
        command=command,
        args=args,
        env=env,
        cwd=str(raw.get("cwd", "") or ""),
        url=url,
        headers=headers,
        enabled=bool(enabled),
        startup=str(startup),
        timeout_s=float(timeout),
        allowlist_mode=bool(allowlist),
        exclude=exclude,
        max_output_chars=int(cap),
        note=str(raw.get("note", "") or ""),
        tools=tools,
    )
    return spec, problems


def parse_servers(raw: Any) -> tuple[list[ServerSpec], list[str]]:
    """Return the parsed servers and every problem found, without raising."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["mcp.servers: expected a list of [[mcp.servers]] tables"]

    specs: list[ServerSpec] = []
    problems: list[str] = []
    seen: set[str] = set()
    for index, table in enumerate(raw):
        spec, issues = _parse_server(table, index)
        problems.extend(issues)
        if spec is None:
            continue
        if spec.id and spec.id in seen:
            problems.append(f"mcp.servers[{index}].id: {spec.id!r} is defined twice")
            continue
        seen.add(spec.id)
        specs.append(spec)
    return specs, problems


def validate_servers(raw: Any) -> list[str]:
    """Return the problems with ``mcp.servers``; an empty list means valid."""
    _, problems = parse_servers(raw)
    return problems


def load_servers(raw: Any) -> list[ServerSpec]:
    """Parse the servers or raise :class:`MCPConfigError` with every problem."""
    specs, problems = parse_servers(raw)
    if problems:
        raise MCPConfigError(problems)
    return specs


__all__ = [
    "DEFAULT_MAX_OUTPUT_CHARS",
    "DEFAULT_TIMEOUT_S",
    "POLICIES",
    "SERVER_ID",
    "STARTUP_MODES",
    "TRANSPORTS",
    "MCPConfigError",
    "ServerSpec",
    "ToolRule",
    "load_servers",
    "parse_servers",
    "validate_servers",
]
