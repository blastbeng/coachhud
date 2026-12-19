"""The MCP client: specs, fair-play policy, guards, log, manager and a real server.

Most of the suite is offline and process-free: the manager is driven through an
injected fake session, so policy, approval, budget and truncation are checked
without spawning anything. The integration tests at the bottom start
``tests/fixtures/fake_mcp_server.py`` over stdio with the project interpreter, so
the handshake, discovery, a real call, a failure and a timeout run against the
official SDK and the real protocol. No network, no keys.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from coachhud.capture import FakeGrabber
from coachhud.config import Config, ConfigError
from coachhud.delivery import SENT, ChannelResult, DeliveryRouter
from coachhud.mcpclient import (
    CallBudget,
    MCPApprovalRequired,
    MCPBudgetExhausted,
    MCPCallLog,
    MCPConfigError,
    MCPError,
    MCPManager,
    MCPTimeout,
    MCPUnavailable,
    ServerSession,
    argument_digest,
    load_servers,
    load_specs,
    mcp_enabled,
    parse_servers,
    tool_key,
    truncate,
    validate_servers,
)
from coachhud.mcpclient.session import DiscoveredTool, ToolOutput
from coachhud.pipeline import Pipeline, PipelineCancelled, RequestLog
from coachhud.providers import Completion, ToolCall, Usage
from coachhud.providers.cancel import CancelToken
from coachhud.security import policy, spawn

FIXTURE = Path(__file__).parent / "fixtures" / "fake_mcp_server.py"
SECRET = "sk-" + "z" * 24


@pytest.fixture(autouse=True)
def _configured_mcp_command() -> None:
    """The fixture server is the user-configured stdio command for this module's tests."""
    spawn.allow_mcp_commands([sys.executable])


def server_table(**overrides: object) -> dict:
    """Return a valid stdio server table pointing at the fixture server."""
    table: dict = {
        "id": "fake",
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(FIXTURE)],
        "enabled": True,
    }
    table.update(overrides)
    return table


def make_config(servers: list[dict] | None = None, **mcp: object) -> Config:
    """Return a valid configuration with MCP switched on and the given servers."""
    config = Config.defaults()
    section = config.data["mcp"]
    section["enabled"] = True
    section["servers"] = [server_table()] if servers is None else servers
    section.update(mcp)
    config.require_valid()
    return config


@pytest.fixture()
def logs(tmp_path: Path) -> MCPCallLog:
    return MCPCallLog(tmp_path / "mcp-calls.jsonl", max_entries=50)


# -- server specs ------------------------------------------------------------


def test_a_minimal_stdio_server_gets_the_safe_defaults() -> None:
    specs = load_servers([{"id": "local", "command": "mcp-server"}])
    spec = specs[0]
    assert spec.transport == "stdio"
    assert spec.enabled is False
    assert spec.startup == "on_demand"
    assert spec.timeout_s == 30.0
    assert spec.max_output_chars == 4000
    assert spec.tools == {}
    assert spec.rule("anything").policy == "ask"


def test_stdio_needs_a_command_and_http_needs_a_url() -> None:
    problems = validate_servers(
        [
            {"id": "no-command"},
            {"id": "no-url", "transport": "http"},
            {"id": "plain-url", "transport": "sse", "url": "ftp://example.com"},
            {"id": "url-on-stdio", "command": "mcp", "url": "https://example.com"},
        ]
    )
    assert any("required for the stdio transport" in problem for problem in problems)
    assert any("required for the http transport" in problem for problem in problems)
    assert any("required for the sse transport" in problem for problem in problems)
    assert any("only used by the http and sse transports" in problem for problem in problems)


def test_a_server_id_must_be_lowercase_and_unique() -> None:
    problems = validate_servers(
        [
            {"id": "Bad Id", "command": "mcp"},
            {"id": "dup", "command": "mcp"},
            {"id": "dup", "command": "mcp"},
        ]
    )
    assert any("Bad Id" not in problem and ".id:" in problem for problem in problems)
    assert any("defined twice" in problem for problem in problems)


def test_unknown_settings_and_bad_numbers_are_reported_together() -> None:
    problems = validate_servers(
        [
            {
                "id": "srv",
                "command": "mcp",
                "bogus": True,
                "timeout_s": 0,
                "max_output_chars": 10,
                "transport": "carrier-pigeon",
                "startup": "always",
            }
        ]
    )
    assert len(problems) >= 5
    assert any("bogus: unknown setting" in problem for problem in problems)
    assert any("transport" in problem for problem in problems)
    assert any("startup" in problem for problem in problems)
    assert any("timeout_s" in problem for problem in problems)
    assert any("max_output_chars" in problem for problem in problems)


def test_a_denied_tool_cannot_be_configured() -> None:
    problems = validate_servers(
        [{"id": "srv", "command": "mcp", "tools": {"click_at": {"policy": "auto"}}}]
    )
    assert any("fair-play policy denies" in problem for problem in problems)


def test_bad_tool_rules_are_named() -> None:
    problems = validate_servers(
        [
            {
                "id": "srv",
                "command": "mcp",
                "tools": {
                    "echo": {"policy": "maybe", "read_only": "yes", "extra": 1},
                    "add": "deny",
                },
            }
        ]
    )
    assert any("echo.policy" in problem for problem in problems)
    assert any("echo.read_only" in problem for problem in problems)
    assert any("echo.extra" in problem for problem in problems)


def test_a_policy_string_is_shorthand_for_a_rule() -> None:
    specs, problems = parse_servers(
        [{"id": "srv", "command": "mcp", "tools": {"echo": "auto", "add": "deny"}}]
    )
    assert problems == []
    assert specs[0].rule("echo").policy == "auto"
    assert specs[0].rule("add").policy == "deny"


def test_allowlist_exclude_and_per_tool_caps() -> None:
    spec = load_servers(
        [
            {
                "id": "srv",
                "command": "mcp",
                "allowlist_mode": True,
                "exclude": ["echo"],
                "max_output_chars": 1000,
                "tools": {"echo": {}, "add": {"max_output_chars": 500}},
            }
        ]
    )[0]
    assert spec.listed("add") is True
    assert spec.listed("echo") is False
    assert spec.listed("unlisted") is False
    assert spec.output_cap("add") == 500
    assert spec.output_cap("unlisted") == 1000


def test_environment_and_header_references_are_expanded() -> None:
    spec = load_servers(
        [
            {
                "id": "srv",
                "transport": "http",
                "url": "https://example.com/mcp",
                "env": {"TOKEN": "${TEST_TOKEN}", "PLAIN": "kept"},
                "headers": {"Authorization": "Bearer ${TEST_TOKEN}"},
                "cwd": "${TEST_ROOT}/data",
            }
        ]
    )[0]
    environ = {"TEST_TOKEN": "abc", "TEST_ROOT": "/srv"}
    assert spec.resolved_env(environ) == {"TOKEN": "abc", "PLAIN": "kept"}
    assert spec.resolved_headers(environ) == {"Authorization": "Bearer abc"}
    assert spec.resolved_cwd(environ) == "/srv/data"
    assert spec.resolved_env({}) == {"TOKEN": "${TEST_TOKEN}", "PLAIN": "kept"}


def test_an_unusable_table_raises_with_every_problem() -> None:
    with pytest.raises(MCPConfigError) as caught:
        load_servers([{"id": "srv"}, {"id": "other", "transport": "http"}])
    assert len(caught.value.problems) == 2
    assert "invalid MCP server configuration" in str(caught.value)


def test_the_config_section_validates_the_server_tables() -> None:
    config = Config.defaults()
    config.data["mcp"]["servers"] = [{"id": "srv"}]
    with pytest.raises(ConfigError, match="command"):
        config.require_valid()
    with pytest.raises(ConfigError, match="MCP settings screen"):
        config.set("mcp.servers", "nope")


def test_the_dumped_config_accepts_a_server_table() -> None:
    """``--dump-config`` must not write ``servers = []``, which would block the block."""
    import tomllib

    dumped = Config.defaults().to_toml()
    assert "servers = []" not in dumped
    combined = dumped + '\n[[mcp.servers]]\nid = "local"\ncommand = "mcp-server"\n'
    parsed = tomllib.loads(combined)
    assert parsed["mcp"]["servers"] == [{"id": "local", "command": "mcp-server"}]
    reloaded = Config.from_dict(parsed)
    reloaded.require_valid()
    assert load_specs(reloaded)[0].id == "local"


def test_specs_load_from_the_configuration() -> None:
    config = make_config()
    specs = load_specs(config)
    assert [spec.id for spec in specs] == ["fake"]
    assert specs[0].enabled is True
    assert "stdio" in specs[0].describe()


# -- fair-play denylist ------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "send_input",
        "sendKey",
        "key_press",
        "keystroke",
        "keyboard_write",
        "mouse_move",
        "click_at",
        "inject_text",
        "autopilot",
        "run_macro",
        "gamepad_press",
        "memory_read",
        "read_memory",
        "process_kill",
        "window_focus",
        "screen_control",
        "SetCursorPos",
    ],
)
def test_input_synthesis_and_process_tools_are_denied(name: str) -> None:
    assert policy.denied_reason(name) is not None


@pytest.mark.parametrize(
    "name", ["echo", "add_numbers", "search_docs", "clipboard_read", "list_files", "fetch_page"]
)
def test_ordinary_tools_are_allowed(name: str) -> None:
    assert policy.denied_reason(name) is None


def test_a_schema_property_can_condemn_a_tool() -> None:
    schema = {"type": "object", "properties": {"keystrokes": {"type": "string"}}}
    reason = policy.denied_reason("type_text", schema)
    assert reason is not None and "input schema" in reason


def test_the_denylist_helpers_summarise_a_collection() -> None:
    denied = policy.denied_tools(["echo", "mouse_click", "process_list"])
    assert set(denied) == {"mouse_click", "process_list"}
    assert policy.normalise("sendKeyPress") == "send key press"


# -- guards ------------------------------------------------------------------


def test_truncate_marks_a_cut_visibly() -> None:
    text, cut = truncate("short", 100)
    assert (text, cut) == ("short", False)

    long_text = " ".join(["word"] * 200)
    text, cut = truncate(long_text, 100)
    assert cut is True
    assert text.startswith("word word")
    assert "truncated" in text and "kept 100" in text


def test_the_hourly_budget_slides_with_the_clock() -> None:
    now = [1000.0]
    budget = CallBudget(2, clock=lambda: now[0])
    assert budget.take() is True
    assert budget.take() is True
    assert budget.take() is False
    assert budget.remaining() == 0
    assert "2/2 calls" in budget.describe()

    now[0] += 3599
    assert budget.take() is False
    now[0] += 2
    assert budget.take() is True
    assert budget.used() == 1


def test_a_zero_budget_refuses_everything() -> None:
    budget = CallBudget(0, clock=lambda: 0.0)
    assert budget.take() is False
    assert budget.describe().startswith("0/0")


# -- call log ----------------------------------------------------------------


def test_the_argument_digest_keeps_keys_never_values() -> None:
    digest = argument_digest({"query": SECRET, "limit": 3})
    assert digest["keys"] == ["limit", "query"]
    assert "sha256" in digest and len(digest["sha256"]) == 16
    assert SECRET not in json.dumps(digest)
    assert argument_digest(None)["keys"] == []


def test_the_log_redacts_secrets_and_keeps_newest_first(tmp_path: Path) -> None:
    log = MCPCallLog(tmp_path / "calls.jsonl", max_entries=50)
    log.append({"server": "fake", "tool": "echo", "detail": SECRET, "args": {"api_key": SECRET}})
    log.append({"server": "fake", "tool": "add_numbers"})

    raw = (tmp_path / "calls.jsonl").read_text(encoding="utf-8")
    assert SECRET not in raw
    entries = log.entries()
    assert [entry["tool"] for entry in entries] == ["add_numbers", "echo"]
    assert entries[1]["detail"] == "<redacted>"
    assert entries[1]["args"] == {"api_key": "<redacted>"}
    assert log.size_bytes() > 0

    log.clear()
    assert log.entries() == [] and log.size_bytes() == 0


def test_the_log_is_trimmed_to_its_cap(tmp_path: Path) -> None:
    log = MCPCallLog(tmp_path / "calls.jsonl", max_entries=3)
    for index in range(6):
        log.append({"n": index})
    assert [entry["n"] for entry in log.entries()] == [5, 4, 3]


# -- manager over a fake session ---------------------------------------------


class FakeSession:
    """A session replacement that answers from memory and records the calls."""

    def __init__(
        self,
        tools: list[DiscoveredTool] | None = None,
        *,
        output: str = "done",
        error: Exception | None = None,
    ) -> None:
        self.running = False
        self.started = 0
        self.tools = tools or [
            DiscoveredTool("echo", "Echo text", read_only=True),
            DiscoveredTool("store", "Store a note", read_only=False),
        ]
        self.output = output
        self.error = error
        self.calls: list[tuple[str, dict]] = []
        self.timeouts: list[float | None] = []

    def start(self) -> None:
        self.started += 1
        self.running = True

    def stop(self) -> None:
        self.running = False

    def restart(self) -> None:
        self.running = True

    def list_tools(self) -> list[DiscoveredTool]:
        return list(self.tools)

    def call(
        self,
        name: str,
        arguments: dict | None = None,
        *,
        timeout_s: float | None = None,
        cancel: CancelToken | None = None,
    ):
        self.calls.append((name, dict(arguments or {})))
        self.timeouts.append(timeout_s)
        if self.error is not None:
            raise self.error
        return ToolOutput(text=self.output, chars=len(self.output))


def make_manager(
    session: FakeSession, logs: MCPCallLog, servers: list[dict] | None = None, **kwargs
) -> MCPManager:
    config = make_config(servers, **kwargs.pop("mcp", {}))
    return MCPManager(
        config,
        session_factory=lambda spec: session,
        call_log=logs,
        **kwargs,
    )


def test_a_reload_rereads_the_server_table_and_keeps_the_sessions(logs: MCPCallLog) -> None:
    """A Save that edits the table is the table the next call uses, without a restart."""
    session = FakeSession()
    config = make_config()
    manager = MCPManager(config, session_factory=lambda spec: session, call_log=logs)
    assert [spec.id for spec in manager.specs] == ["fake"]
    assert manager.discover("fake")

    config.data["mcp"]["servers"] = [server_table(id="second", command="other")]
    manager.reload()

    assert [spec.id for spec in manager.specs] == ["second"]
    # The running server is not dropped by a save: only the table is re-read.
    assert session.running is True


def test_a_safe_mode_or_a_disabled_switch_turns_mcp_off() -> None:
    config = make_config()
    assert mcp_enabled(config) is True
    config.data["mcp"]["enabled"] = False
    assert mcp_enabled(config) is False
    config.data["mcp"]["enabled"] = True
    config.data["app"]["safe_mode"] = True
    assert mcp_enabled(config) is False


def test_tool_keys_are_provider_safe_and_collision_resistant() -> None:
    assert tool_key("fake", "echo") == "mcp__fake__echo"
    assert tool_key("my server!", "do.ok") == "mcp__my_server__do_ok"
    long_key = tool_key("s" * 40, "t" * 40)
    assert len(long_key) == 64
    assert long_key.startswith("mcp__sss")
    assert tool_key("a", "b" * 200) != tool_key("a", "b" * 199)


def test_bindings_offer_allowed_tools_and_skip_denied_ones(logs: MCPCallLog) -> None:
    session = FakeSession(
        [
            DiscoveredTool("echo", "Echo text", read_only=True),
            DiscoveredTool("mouse_click", "Click the mouse", read_only=False),
            DiscoveredTool("blocked", "Denied by config", denied="reserved name"),
            DiscoveredTool("secret", "Set to deny", read_only=True),
        ]
    )
    manager = make_manager(session, logs, [server_table(tools={"secret": {"policy": "deny"}})])
    offered = manager.bindings()
    assert [binding.tool for binding, _ in offered] == ["echo"]
    spec = offered[0][1]
    assert spec.name == "mcp__fake__echo"
    assert "untrusted data" in spec.description


def test_the_allowlist_hides_unlisted_tools(logs: MCPCallLog) -> None:
    manager = make_manager(
        FakeSession(), logs, [server_table(allowlist_mode=True, tools={"store": {}})]
    )
    assert [binding.tool for binding, _ in manager.bindings()] == ["store"]


def test_a_denied_tool_cannot_be_called_even_by_name(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(session, logs)
    manager.bindings()
    with pytest.raises(MCPError, match="no MCP tool is offered"):
        manager.call("mcp__fake__mouse_click", {})
    assert session.calls == []


def test_ask_without_an_approver_is_refused_and_logged(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(session, logs)
    manager.bindings()
    with pytest.raises(MCPApprovalRequired, match="needs your approval"):
        manager.call("mcp__fake__store", {"note": "x"})
    assert session.calls == []
    entry = logs.entries(1)[0]
    assert entry["status"] == "denied" and entry["detail"] == "approval required"


def test_an_approver_can_accept_and_the_output_is_capped(logs: MCPCallLog) -> None:
    session = FakeSession(output="x" * 500)
    seen: list[tuple[str, dict]] = []

    def approver(binding, arguments):
        seen.append((binding.tool, dict(arguments)))
        return True

    manager = make_manager(session, logs, approver=approver, mcp={"output_char_cap": 200})
    manager.bindings()
    outcome = manager.call("mcp__fake__store", {"note": "keep"})
    assert seen == [("store", {"note": "keep"})]
    assert outcome.is_error is False
    assert outcome.truncated is True
    assert outcome.chars <= 200 + 60
    assert "truncated" in outcome.text
    assert "store: ok" in outcome.describe()
    assert logs.entries(1)[0]["truncated"] is True


def test_a_failing_approver_is_a_refusal(logs: MCPCallLog) -> None:
    def approver(binding, arguments):
        raise RuntimeError("the dialog crashed")

    manager = make_manager(FakeSession(), logs, approver=approver)
    manager.bindings()
    with pytest.raises(MCPApprovalRequired):
        manager.call("mcp__fake__store", {})


def test_an_exhausted_budget_stops_the_call(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(
        session, logs, mcp={"max_calls_per_hour": 1}, approver=lambda binding, arguments: True
    )
    manager.bindings()
    manager.call("mcp__fake__echo", {"text": "one"})
    with pytest.raises(MCPBudgetExhausted, match="budget"):
        manager.call("mcp__fake__echo", {"text": "two"})
    assert logs.entries(1)[0]["detail"] == "hourly budget exhausted"
    assert session.calls == [("echo", {"text": "one"})]


def test_a_manual_server_is_not_started_behind_the_users_back(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(session, logs, [server_table(startup="manual")])
    with pytest.raises(MCPUnavailable, match="startup is manual"):
        manager.discover("fake")
    assert session.started == 0


def test_discovery_is_cached_until_refreshed(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(session, logs)
    list_calls: list[int] = []
    original = session.list_tools

    def counting() -> list[DiscoveredTool]:
        list_calls.append(1)
        return original()

    session.list_tools = counting
    manager.discover("fake")
    manager.discover("fake")
    assert len(list_calls) == 1
    manager.discover("fake", refresh=True)
    assert len(list_calls) == 2


def test_a_call_uses_cached_discovery_and_only_an_explicit_refresh_relists(
    logs: MCPCallLog,
) -> None:
    session = FakeSession()
    manager = make_manager(session, logs, [server_table(tools={"echo": "auto"})])
    list_calls: list[int] = []
    original = session.list_tools

    def counting() -> list[DiscoveredTool]:
        list_calls.append(1)
        return original()

    session.list_tools = counting
    manager.bindings()
    manager.call("mcp__fake__echo", {"text": "one"})
    manager.call("mcp__fake__echo", {"text": "two"})
    assert len(list_calls) == 1

    manager.call("mcp__fake__echo", {"text": "three"}, refresh=True)
    assert len(list_calls) == 2
    assert [name for name, _ in session.calls] == ["echo", "echo", "echo"]


def test_the_effective_call_timeout_is_the_lower_of_global_and_server(
    logs: MCPCallLog,
) -> None:
    global_capped = FakeSession()
    manager = make_manager(
        global_capped,
        logs,
        [server_table(tools={"echo": "auto"}, timeout_s=30)],
        mcp={"call_timeout_s": 5},
    )
    manager.bindings()
    manager.call("mcp__fake__echo", {"text": "x"})
    assert global_capped.timeouts == [5.0]

    server_capped = FakeSession()
    manager = make_manager(
        server_capped,
        logs,
        [server_table(tools={"echo": "auto"}, timeout_s=2)],
        mcp={"call_timeout_s": 30},
    )
    manager.bindings()
    manager.call("mcp__fake__echo", {"text": "x"})
    assert server_capped.timeouts == [2.0]


def test_status_and_describe_reflect_the_sessions(logs: MCPCallLog) -> None:
    session = FakeSession()
    manager = make_manager(session, logs)
    assert manager.status() == {"fake": "stopped"}
    manager.discover("fake")
    assert manager.status() == {"fake": "running"}
    manager.stop("fake")
    assert manager.status() == {"fake": "stopped"}
    assert "1 server(s), 1 enabled" in manager.describe()
    assert "round(s) per request" in manager.describe()


def test_an_unknown_server_is_named_in_the_error(logs: MCPCallLog) -> None:
    manager = make_manager(FakeSession(), logs)
    with pytest.raises(MCPError, match="no MCP server named 'nope'"):
        manager.spec("nope")


# -- stdio environment and failure reporting ---------------------------------


def test_the_stdio_environment_matches_the_sdk_platform_keys() -> None:
    from mcp.client.stdio import DEFAULT_INHERITED_ENV_VARS

    from coachhud.mcpclient import session as session_mod

    assert session_mod._inherited_env_keys() == tuple(DEFAULT_INHERITED_ENV_VARS)


def test_the_windows_stdio_environment_keeps_the_system_root() -> None:
    from coachhud.mcpclient import session as session_mod

    # Without SYSTEMROOT/USERPROFILE a Windows child cannot even start the interpreter.
    assert "SYSTEMROOT" in session_mod._WINDOWS_INHERITED_ENV
    assert "USERPROFILE" in session_mod._WINDOWS_INHERITED_ENV
    assert "PATH" in session_mod._WINDOWS_INHERITED_ENV
    assert "HOME" not in session_mod._WINDOWS_INHERITED_ENV


def test_the_windows_stdio_environment_resolves_commands_like_the_sdk() -> None:
    from coachhud.mcpclient import session as session_mod

    # Since mcp 2.4 the SDK also passes the keys Windows needs to resolve npm/git/.cmd shims.
    expected = (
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
    assert expected == session_mod._WINDOWS_INHERITED_ENV


def test_a_grouped_transport_failure_names_its_real_cause() -> None:
    from coachhud.mcpclient import session as session_mod

    spec = load_servers([server_table()])[0]
    group = ExceptionGroup("unhandled errors in a TaskGroup", [FileNotFoundError("no node")])
    wrapped = session_mod._wrap(spec, group)
    assert "FileNotFoundError" in str(wrapped)
    assert "no node" in str(wrapped)


# -- integration: the real stdio fixture over the official SDK --------------


@pytest.fixture()
def session(tmp_path: Path) -> ServerSession:
    # The first spawn in a run pays for a cold interpreter plus the SDK import, which is
    # seconds on a loaded host (the walkthrough budgets the same step at a minute, with the
    # same reason). A tight per-call timeout belongs to the timeout test below, which builds
    # its own one-second spec; here the budget has to be wide enough that only a broken
    # handshake can fail it.
    spec = load_servers([server_table(timeout_s=30)])[0]
    running = ServerSession(spec, stderr_path=tmp_path / "fake.log")
    yield running
    running.stop()


def test_the_real_server_completes_the_handshake_and_lists_its_tools(session) -> None:
    session.start()
    assert session.running is True
    assert session.health() is True
    names = {tool.name for tool in session.list_tools()}
    assert names == {"echo", "add_numbers", "always_fail"}


def test_a_real_call_returns_the_text(session) -> None:
    session.start()
    output = session.call("echo", {"text": "hello from the fixture"})
    assert output.text == "hello from the fixture"
    assert output.is_error is False


def test_a_real_failure_is_reported_as_an_error(session) -> None:
    session.start()
    output = session.call("always_fail", {})
    assert output.is_error is True


def test_a_real_timeout_wedges_the_session(tmp_path: Path) -> None:
    spec = load_servers([server_table(timeout_s=1)])[0]
    running = ServerSession(spec, stderr_path=tmp_path / "slow.log")
    try:
        running.start()
        with pytest.raises(MCPTimeout, match="timed out after 1s"):
            running.call("echo", {"text": "late", "delay_s": 3})
        # the SDK cancels the abandoned request, so the connection is still usable
        assert running.call("echo", {"text": "second"}).text == "second"
    finally:
        running.stop()


def test_a_cancel_token_ends_a_slow_real_call_promptly(session) -> None:
    session.start()
    token = CancelToken()
    timer = threading.Timer(0.3, token.cancel)
    timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(MCPError, match="cancelled"):
            session.call("echo", {"text": "late", "delay_s": 10}, timeout_s=20, cancel=token)
        assert time.monotonic() - started < 3.0
    finally:
        timer.cancel()
    # The session survives a cancelled request instead of staying wedged.
    assert session.call("echo", {"text": "after"}).text == "after"


def test_cancel_ends_an_in_flight_pipeline_mcp_call(tmp_path: Path) -> None:
    config = make_config([server_table(tools={"echo": "auto"})])
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", True)
    call_log = MCPCallLog(tmp_path / "calls.jsonl")
    request_log = RequestLog(tmp_path / "requests.jsonl", max_entries=10)
    manager = MCPManager(config, call_log=call_log, server_log_dir=tmp_path / "servers")
    provider = ToolCallingProvider("mcp__fake__echo", arguments={"text": "late", "delay_s": 10})
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(321, 181),
        request_log=request_log,
        mcp_manager=manager,
    )
    outcome: list[BaseException] = []

    def run() -> None:
        try:
            pipeline.ask("what now?", deliver=False, tools=True)
        except BaseException as exc:
            outcome.append(exc)

    worker = threading.Thread(target=run)
    worker.start()
    deadline = time.monotonic() + 10
    while not provider.calls and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.6)  # let the slow tool call reach the server
    started = time.monotonic()
    assert pipeline.cancel() is True
    worker.join(timeout=3.0)
    try:
        assert not worker.is_alive()
        assert time.monotonic() - started < 3.0
        assert outcome and isinstance(outcome[0], PipelineCancelled)
        record = request_log.entries(1)[0]
        assert record["state"] == "cancelled"
        assert call_log.entries(1)[0]["status"] == "cancelled"
    finally:
        manager.close()


def test_the_manager_runs_the_fixture_and_writes_one_log_line(tmp_path: Path) -> None:
    log = MCPCallLog(tmp_path / "calls.jsonl")
    config = make_config([server_table(tools={"add_numbers": "auto", "echo": "auto"})])
    manager = MCPManager(config, call_log=log, server_log_dir=tmp_path / "servers")
    try:
        assert "handshake ok, 3 tool(s)" in manager.test("fake")

        manager.bindings()
        outcome = manager.call("mcp__fake__add_numbers", {"a": 2, "b": 40})
        assert float(outcome.text) == 42
        assert outcome.binding == "fake/add_numbers"

        entry = log.entries(1)[0]
        assert entry["server"] == "fake" and entry["tool"] == "add_numbers"
        assert set(entry["args"]) == {"keys", "chars", "sha256"}
        assert 40 not in entry["args"].values()
    finally:
        manager.close()


# -- the pipeline gives the model the tools, and fences what comes back -----


class ToolCallingProvider:
    """Asks for one MCP tool on the first round, then answers."""

    id = "recording"
    model = "recording-1"
    text_only = False

    def __init__(self, tool_name: str, *, arguments: dict | None = None) -> None:
        self.tool_name = tool_name
        self.arguments = arguments or {"text": "pressed"}
        self.calls: list[dict] = []

    def describe(self) -> dict:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "tools": [spec.name for spec in tools or ()],
            }
        )
        if len(self.calls) == 1:
            return Completion(
                text="",
                tool_calls=(
                    ToolCall(id="c1", name=self.tool_name, arguments=dict(self.arguments)),
                ),
                usage=Usage(),
                model="recording-1",
            )
        return Completion(text="Use the exit on the left.", usage=Usage(), model="recording-1")


def test_the_pipeline_offers_the_tools_and_fences_the_output(tmp_path: Path) -> None:
    config = make_config([server_table(tools={"echo": "auto"})])
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    log = MCPCallLog(tmp_path / "calls.jsonl")
    manager = MCPManager(config, call_log=log, server_log_dir=tmp_path / "servers")

    provider = ToolCallingProvider("mcp__fake__echo")
    channel = FakeChannel()
    router = DeliveryRouter(config, channels={"panel": channel}, attached=lambda: True)
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(321, 181),
        router=router,
        request_log=RequestLog(tmp_path / "requests.jsonl", max_entries=10),
        mcp_manager=manager,
    )
    try:
        outcome = pipeline.ask("what now?", deliver=False, tools=True)
    finally:
        manager.close()

    assert provider.calls[0]["tools"].count("mcp__fake__echo") == 1
    tool_messages = [
        str(message.get("content"))
        for message in provider.calls[1]["messages"]
        if message.get("role") == "tool"
    ]
    assert tool_messages and tool_messages[0].startswith("<<<UNTRUSTED source=mcp-fake>>>")
    assert "pressed" in tool_messages[0]
    assert outcome.tool_calls == ("fake/echo",)
    record = log.entries(1)[0]
    assert record["status"] == "ok"


class FakeChannel:
    """A delivery channel that records the text it was asked to show."""

    name = "panel"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def deliver(self, text, answer, config):
        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")
