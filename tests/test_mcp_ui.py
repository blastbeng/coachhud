"""The MCP settings screen, exercised offscreen where Qt can load.

The Linux CI runner has no libEGL, so PySide6 cannot import there; the module is
skipped only in that case. No test starts a server: discovery, the connection test
and the confirmation dialog all take injected callables.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.mcpclient import DiscoveredTool
from coachhud.ui import mcp_settings


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_config(servers: list[dict] | None = None, **mcp: object) -> Config:
    config = Config.defaults()
    section = config.data["mcp"]
    section["enabled"] = True
    section["servers"] = servers or [
        {
            "id": "fake",
            "transport": "stdio",
            "command": "mcp-server",
            "args": ["--stdio"],
            "enabled": True,
        }
    ]
    section.update(mcp)
    config.require_valid()
    return config


class FakeManager:
    """A manager replacement that only reports status."""

    def __init__(self, state: str = "running") -> None:
        self.state = state

    def status(self) -> dict[str, str]:
        return {"fake": self.state}


def test_the_panel_loads_the_servers_and_the_guards(app) -> None:
    panel = mcp_settings.MCPSettings(make_config(max_tool_iterations=5, output_char_cap=1500))
    assert panel.enabled.isChecked() is True
    assert panel.server_ids() == ["fake"]
    assert panel.iterations.value() == 5
    assert panel.output_cap.value() == 1500
    current = panel.current_server()
    assert current is not None
    assert current["command"] == "mcp-server"
    assert current["args"] == ["--stdio"]
    assert panel.command.text() == "mcp-server"


def test_the_notice_states_the_third_party_warning(app) -> None:
    panel = mcp_settings.MCPSettings(make_config())
    assert "third-party" in panel.notice.text()
    assert "fair-play" in panel.notice.text()


def test_badges_come_from_the_manager_status(app) -> None:
    panel = mcp_settings.MCPSettings(make_config(), manager=FakeManager("running"))
    assert panel.badges() == {"fake": "running"}
    stopped = mcp_settings.MCPSettings(make_config(), manager=FakeManager("error"))
    assert stopped.badges() == {"fake": "error"}


def test_a_new_server_is_disabled_with_a_fresh_id(app) -> None:
    panel = mcp_settings.MCPSettings(make_config())
    server = panel.add_server()
    assert server["enabled"] is False
    assert server["transport"] == "stdio"
    assert server["startup"] == "on_demand"
    assert panel.server_ids() == ["fake", "server"]
    assert panel.add_server()["id"] == "server-2"


def test_duplicate_and_remove_work_on_the_selection(app) -> None:
    panel = mcp_settings.MCPSettings(make_config())
    copy = panel.duplicate_server()
    assert copy is not None and copy["id"] == "fake-copy"
    assert copy["enabled"] is False
    assert panel.remove_server() is True
    assert panel.server_ids() == ["fake"]


def test_the_tool_matrix_shows_access_and_policy(app) -> None:
    tools = [
        DiscoveredTool("echo", "Echo the text", read_only=True),
        DiscoveredTool("store", "Store a note", read_only=False),
        DiscoveredTool("mouse_click", "Click the mouse", read_only=False, denied="mouse control"),
    ]
    panel = mcp_settings.MCPSettings(make_config(), discoverer=lambda server_id: tools)
    assert panel.refresh_tools() == 3
    matrix = panel.tools
    assert matrix.rowCount() == 3
    assert matrix.item(0, 0).text() == "echo"
    assert matrix.item(0, 2).text() == "read-only"
    assert matrix.item(1, 2).text() == "mutating"
    assert matrix.item(2, 2).text() == "denied"
    denied_combo = matrix.cellWidget(2, 3)
    assert denied_combo.currentText() == "deny"
    assert denied_combo.isEnabled() is False
    assert "3 tools discovered, 2 usable" in panel.status.text()


def test_a_mutating_tool_needs_confirmation_before_auto(app) -> None:
    tools = [DiscoveredTool("echo", read_only=True), DiscoveredTool("store", read_only=False)]
    answers = [False]
    panel = mcp_settings.MCPSettings(
        make_config(),
        discoverer=lambda server_id: tools,
        confirmer=lambda question: answers[0],
    )
    panel.refresh_tools()

    panel.set_policy(1, "auto")
    server = panel.current_server()
    assert server["tools"]["store"]["policy"] == "ask"
    assert "stays at ask" in panel.status.text()

    answers[0] = True
    panel.set_policy(1, "auto")
    assert panel.current_server()["tools"]["store"]["policy"] == "auto"

    panel.set_policy(0, "auto")
    assert panel.current_server()["tools"]["echo"]["policy"] == "auto"


def test_a_test_connection_uses_the_injected_tester(app) -> None:
    panel = mcp_settings.MCPSettings(
        make_config(), tester=lambda server_id: f"{server_id}: handshake ok"
    )
    assert panel.test_selected() == "fake: handshake ok"
    assert "handshake ok" in panel.status.text()


def test_apply_saves_the_screen_and_validates_it(app) -> None:
    target = make_config()
    panel = mcp_settings.MCPSettings(target)
    panel.enabled.setChecked(False)
    panel.calls_per_hour.setValue(10)
    panel.server_note.setText("documented in the note")
    problems = panel.apply(target)
    assert problems == []
    assert target.get("mcp.enabled") is False
    assert target.get("mcp.max_calls_per_hour") == 10
    assert target.get("mcp.servers")[0]["note"] == "documented in the note"
    assert "saved" in panel.status.text()

    panel.command.setText("")
    problems = panel.apply(target)
    assert problems and "command" in problems[0]


def test_the_panel_never_starts_a_server_by_itself(app) -> None:
    panel = mcp_settings.MCPSettings(make_config())
    assert panel.refresh_tools() == 0
    assert "no manager is wired" in panel.status.text()
    assert panel.test_selected() == "no tester"
    assert "no tester is wired" in panel.status.text()


def test_the_screen_drives_the_manager_the_window_hands_it(app) -> None:
    """The shipped window passes a factory; the screen must test, discover and save on it.

    Every other test injects a tester or a discoverer, which is why two dead buttons on
    the real MCP screen stayed invisible: the application handed the page neither, and
    ``Test connection`` answered "no tester" while ``Refresh tools`` loaded nothing.
    """
    built: list[AppManager] = []

    class AppManager(FakeManager):
        def __init__(self) -> None:
            super().__init__("running")
            self.discoveries = 0
            self.reloads = 0

        def test(self, server_id: str) -> str:
            return f"{server_id}: stdio handshake ok, 3 tool(s), 1 read-only"

        def discover(self, server_id: str, *, refresh: bool = False) -> list[DiscoveredTool]:
            self.discoveries += 1
            return [
                DiscoveredTool("echo", "Echo", read_only=True),
                DiscoveredTool("add_numbers", "Add", read_only=True),
                DiscoveredTool("always_fail", "Fail", read_only=True),
            ]

        def reload(self) -> None:
            self.reloads += 1

    def factory() -> AppManager:
        manager = AppManager()
        built.append(manager)
        return manager

    config = make_config()
    panel = mcp_settings.MCPSettings(config, manager_factory=factory)
    assert panel.badges() == {"fake": "running"}
    assert panel.test_selected() == "fake: stdio handshake ok, 3 tool(s), 1 read-only"
    assert panel.refresh_tools() == 3
    assert len(built) == 1, "a click built a second manager instead of reusing the window's"
    assert built[0].discoveries == 1

    assert panel.apply(config) == []
    assert built[0].reloads == 1, "a Save left the manager on the previous server table"


def test_the_screen_speaks_the_ui_language(app) -> None:
    """A German window gets German buttons, badges and access tags, not the English ones."""
    from coachhud.i18n import translator

    panel = mcp_settings.MCPSettings(make_config(), translator=translator("de-DE"))
    assert panel.add_button.text() == "Hinzufügen"
    assert panel.tools_button.text() == "Werkzeuge laden"
    assert panel.badges() == {"fake": "gestoppt"}
    assert panel.remove_button.text() != "Remove"

    discoverer_panel = mcp_settings.MCPSettings(
        make_config(),
        discoverer=lambda server_id: [DiscoveredTool("echo", "Echo", read_only=True)],
        translator=translator("de-DE"),
    )
    discoverer_panel.refresh_tools()
    assert discoverer_panel.tools.item(0, 2).text() == "nur lesen"


def test_a_long_server_url_is_read_from_its_start(app) -> None:
    panel = mcp_settings.MCPSettings(
        make_config(
            servers=[
                {
                    "id": "gateway",
                    "transport": "http",
                    "url": "https://gateway.example.com/mcp/v1",
                    "enabled": False,
                }
            ]
        )
    )
    assert panel.url.text().startswith("https://gateway.example.com")
    assert panel.url.cursorPosition() == 0
