"""MCP settings: the servers, their transports and the tool policy matrix.

A first-class screen, not a JSON box. On the left the configured servers with a
status badge (running / stopped / error / tools discovered); on the right the
selected server's transport fields, its enable switch, its timeout and startup
mode, and the tool matrix that matters: every discovered tool with its access
(read-only or mutating, heuristic plus manual override) and a policy selector
``auto`` / ``ask`` / ``deny``.

The screen edits the configuration and nothing else: starting a server or loading
its tools happens through an injected manager or discoverer, so the widget stays
usable in tests and never launches third-party code by itself. Every write keeps
the shipped posture: a new server is disabled, an unknown tool starts at ``ask``,
and moving a mutating tool to ``auto`` asks for confirmation first.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence

from coachhud.config import Config, ConfigError
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.mcpclient import (
    MCPConfigError,
    MCPError,
    MCPManager,
    ServerSpec,
    parse_servers,
    validate_servers,
)
from coachhud.security.policy import denied_reason
from coachhud.ui.form import show_from_start

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFormLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the MCP settings need PySide6; install the runtime dependencies") from exc

NOTICE = (
    "An MCP server is third-party code running with your privileges. CoachHUD ships no "
    "server and cannot vouch for one, so a new server starts disabled and every tool starts "
    "at 'ask'. Tools that look like input synthesis, process or memory access, or screen "
    "control are refused by the fair-play policy whatever the configuration says."
)
TRANSPORTS = ("stdio", "http", "sse")
STARTUP_MODES = ("on_demand", "manual")
POLICIES = ("auto", "ask", "deny")
DEFAULT_SERVER = {
    "id": "",
    "label": "",
    "transport": "stdio",
    "command": "",
    "args": [],
    "env": {},
    "cwd": "",
    "url": "",
    "headers": {},
    "enabled": False,
    "startup": "on_demand",
    "timeout_s": 30.0,
    "allowlist_mode": False,
    "exclude": [],
    "max_output_chars": 4000,
    "note": "",
    "tools": {},
}

Discoverer = Callable[[str], Sequence[object]]
Tester = Callable[[str], str]
Confirmer = Callable[[str], bool]


def _pairs(text: str) -> dict[str, str]:
    """Parse ``Key: value`` or ``Key=value`` items separated by commas or newlines."""
    pairs: dict[str, str] = {}
    for chunk in text.replace("\n", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        key, separator, value = chunk.partition("=") if "=" in chunk else chunk.partition(":")
        if separator and key.strip():
            pairs[key.strip()] = value.strip()
    return pairs


def _pairs_text(pairs: object) -> str:
    if not isinstance(pairs, dict):
        return ""
    return ", ".join(f"{key}={value}" for key, value in pairs.items())


def caption_row(layout: QFormLayout, text: str, field: QWidget) -> None:
    """Add a form row whose caption wraps instead of widening the whole page.

    ``QFormLayout.addRow(str, widget)`` builds a label that never wraps, so a translated
    caption sets a floor on the width of the page: the Russian "rounds of tools per request"
    is 212px on its own and the page then cannot shrink without a horizontal scroll bar. A
    wrapping label reports its longest word as its minimum, which is what fits.
    """
    label = QLabel(text)
    label.setWordWrap(True)
    label.setBuddy(field)
    layout.addRow(label, field)


class MCPSettings(QWidget):
    """Edit ``[mcp]``: global switch, guards, servers and the tool policy matrix."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        manager: MCPManager | None = None,
        manager_factory: Callable[[], MCPManager | None] | None = None,
        discoverer: Discoverer | None = None,
        tester: Tester | None = None,
        confirmer: Confirmer | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        text = self.translator.text
        self._manager = manager
        self._manager_factory = manager_factory
        self._discoverer = discoverer
        self._tester = tester
        self._confirmer = confirmer
        self._servers: list[dict] = copy.deepcopy(list(self.config.get("mcp.servers", [])))
        self._tools: list[object] = []

        self.enabled = QCheckBox(text("mcp.enabled"))
        self.notice = QLabel(text("mcp.notice"))
        self.notice.setWordWrap(True)

        self.server_list = QListWidget(self)
        self.server_list.setToolTip(text("mcp.servers_hint"))
        self.server_list.currentRowChanged.connect(self._on_server_selected)
        self.add_button = QPushButton(text("common.add"))
        self.duplicate_button = QPushButton(text("common.duplicate"))
        self.remove_button = QPushButton(text("common.remove"))
        self.test_button = QPushButton(text("provider.test"))
        self.add_button.clicked.connect(self.add_server)
        self.duplicate_button.clicked.connect(self.duplicate_server)
        self.remove_button.clicked.connect(self.remove_server)
        self.test_button.clicked.connect(self.test_selected)

        self.server_field = QLineEdit()
        self.server_field.setPlaceholderText(text("mcp.id_hint"))
        self.label_field = QLineEdit()
        self.transport = QComboBox()
        self.transport.addItems(TRANSPORTS)
        self.transport.currentTextChanged.connect(self._on_transport_changed)
        self.command = QLineEdit()
        self.command.setPlaceholderText(text("mcp.command_hint"))
        self.args = QLineEdit()
        self.args.setPlaceholderText(text("mcp.args_hint"))
        self.cwd = QLineEdit()
        self.cwd.setPlaceholderText(text("mcp.cwd_hint"))
        self.url = QLineEdit()
        self.url.setPlaceholderText(text("mcp.url_placeholder"))
        self.headers = QLineEdit()
        self.headers.setPlaceholderText(text("mcp.headers_hint"))
        self.env = QLineEdit()
        self.env.setPlaceholderText(text("mcp.env_hint"))
        self.enable_server = QCheckBox(text("mcp.enable"))
        self.startup = QComboBox()
        self.startup.addItems(STARTUP_MODES)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(1.0, 300.0)
        self.timeout.setSuffix(f" {text('unit.seconds')}")
        self.allowlist = QCheckBox(text("mcp.field_allowlist"))
        self.exclude = QLineEdit()
        self.exclude.setPlaceholderText(text("mcp.exclude_hint"))
        self.max_output = QSpinBox()
        self.max_output.setRange(200, 40_000)
        self.max_output.setSuffix(f" {text('unit.chars')}")
        self.server_note = QLineEdit()
        self.server_note.setPlaceholderText(text("mcp.note_hint"))

        transport_form = QFormLayout()
        transport_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        caption_row(transport_form, text("mcp.field_id"), self.server_field)
        caption_row(transport_form, text("mcp.field_label"), self.label_field)
        caption_row(transport_form, text("mcp.field_transport"), self.transport)
        caption_row(transport_form, text("mcp.field_command"), self.command)
        caption_row(transport_form, text("mcp.field_args"), self.args)
        caption_row(transport_form, text("mcp.field_cwd"), self.cwd)
        caption_row(transport_form, text("mcp.field_url"), self.url)
        caption_row(transport_form, text("mcp.field_headers"), self.headers)
        caption_row(transport_form, text("mcp.field_env"), self.env)
        caption_row(transport_form, text("mcp.field_startup"), self.startup)
        caption_row(transport_form, text("mcp.field_timeout"), self.timeout)
        caption_row(transport_form, text("mcp.field_output"), self.max_output)
        caption_row(transport_form, text("mcp.field_exclude"), self.exclude)
        transport_form.addRow(self.allowlist)
        transport_form.addRow(self.server_note)
        transport_form.addRow(self.enable_server)

        server_box = QGroupBox(text("mcp.server"))
        server_box.setLayout(transport_form)

        self.tools_button = QPushButton(text("mcp.load_tools"))
        self.tools_button.clicked.connect(self.refresh_tools)
        self.tools = QTableWidget(0, 4, self)
        self.tools.setHorizontalHeaderLabels(
            [
                text("mcp.column_tool"),
                text("mcp.column_description"),
                text("mcp.column_access"),
                text("mcp.column_policy"),
            ]
        )
        self.tools.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tools.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tools.horizontalHeader().setStretchLastSection(True)
        self.tools.itemSelectionChanged.connect(self._on_tool_selected)
        self.tool_description = QLineEdit()
        self.tool_description.setPlaceholderText(text("mcp.description_hint"))
        self.tool_note = QLineEdit()
        self.tool_note.setPlaceholderText(text("mcp.prompt_note_hint"))
        self.read_only = QComboBox()
        self.read_only.addItems(["heuristic", "read-only", "mutating"])

        tool_form = QFormLayout()
        tool_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        caption_row(tool_form, text("mcp.description_override"), self.tool_description)
        caption_row(tool_form, text("mcp.prompt_note"), self.tool_note)
        caption_row(tool_form, text("mcp.access_override"), self.read_only)

        tools_box = QGroupBox(text("mcp.matrix"))
        tools_layout = QVBoxLayout()
        tools_layout.addWidget(self.tools_button)
        tools_layout.addWidget(self.tools)
        tools_layout.addLayout(tool_form)
        tools_box.setLayout(tools_layout)

        self.iterations = QSpinBox()
        self.iterations.setRange(0, 8)
        self.calls_per_hour = QSpinBox()
        self.calls_per_hour.setRange(0, 10_000)
        self.call_timeout = QDoubleSpinBox()
        self.call_timeout.setRange(1.0, 300.0)
        self.call_timeout.setSuffix(f" {text('unit.seconds')}")
        self.output_cap = QSpinBox()
        self.output_cap.setRange(200, 40_000)
        self.output_cap.setSuffix(f" {text('unit.chars')}")

        guards = QFormLayout()
        guards.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        caption_row(guards, text("mcp.guard_iterations"), self.iterations)
        caption_row(guards, text("mcp.guard_calls"), self.calls_per_hour)
        caption_row(guards, text("mcp.guard_timeout"), self.call_timeout)
        caption_row(guards, text("mcp.guard_output"), self.output_cap)
        guards_box = QGroupBox(text("mcp.guards"))
        guards_box.setLayout(guards)

        # A column of buttons beside the list, not a row under it: four translated captions
        # in a row are 447px in Russian against 70px of list, and the row cannot wrap, so it
        # set the width of the whole page. Beside the list the widest caption is the column.
        buttons = QVBoxLayout()
        buttons.setSpacing(6)
        for button in (
            self.add_button,
            self.duplicate_button,
            self.remove_button,
            self.test_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.server_list, 1)
        row.addLayout(buttons)

        left = QVBoxLayout()
        left.addWidget(QLabel(text("mcp.servers")))
        left.addLayout(row, 1)
        left.addWidget(guards_box)
        left.addStretch(1)

        right = QVBoxLayout()
        right.addWidget(server_box)
        right.addWidget(tools_box, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(self.notice)
        columns = QVBoxLayout()
        columns.addLayout(left)
        columns.addLayout(right, 1)
        layout.addLayout(columns)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.enabled.toggled.connect(self._emit)
        self.tool_description.editingFinished.connect(self._save_tool_overrides)
        self.tool_note.editingFinished.connect(self._save_tool_overrides)
        self.read_only.activated.connect(lambda _index: self._save_tool_overrides())
        self.enabled.setChecked(bool(self.config.get("mcp.enabled", False)))
        self._load_guards()
        self._reload_list()
        if self._servers:
            self.server_list.setCurrentRow(0)

    # ------------------------------------------------------------------ small API

    def server_ids(self) -> list[str]:
        """Return the ids of the configured servers, in list order."""
        return [str(server.get("id", "")) for server in self._servers]

    def _manager_of(self) -> MCPManager | None:
        """Return the manager behind this page, building the app's own one on first use.

        The page is handed a manager (the tests do) or a factory (the window does, and it
        hands over the one the pipeline itself uses, so the screen and the answer share a
        single session per server). Without one of the two, ``Test connection`` and
        ``Refresh tools`` had nothing to talk to and said so, which left two buttons of the
        MCP screen dead in the shipped application.
        """
        if self._manager is None and self._manager_factory is not None:
            self._manager = self._manager_factory()
        return self._manager

    def badges(self) -> dict[str, str]:
        """Return ``id -> badge`` as the server list shows it, for the tests."""
        states: dict[str, str] = {}
        manager = self._manager_of()
        if manager is not None:
            try:
                states = manager.status()
            except (MCPError, MCPConfigError):
                states = {}
        return {
            str(server.get("id", "")): self._badge(server, states.get(str(server.get("id", ""))))
            for server in self._servers
        }

    def current_server(self) -> dict | None:
        """Return the server table being edited, or None."""
        row = self.server_list.currentRow()
        return self._servers[row] if 0 <= row < len(self._servers) else None

    # ------------------------------------------------------------------- editing

    def add_server(self) -> dict:
        """Append a disabled stdio server with a fresh id and select it."""
        server = copy.deepcopy(DEFAULT_SERVER)
        server["id"] = self._fresh_id()
        self._servers.append(server)
        self._reload_list()
        self.server_list.setCurrentRow(len(self._servers) - 1)
        self._emit()
        return server

    def duplicate_server(self) -> dict | None:
        """Copy the selected server under a new id, disabled."""
        current = self.current_server()
        if current is None:
            return None
        self._collect(current)
        server = copy.deepcopy(current)
        server["id"] = self._fresh_id(f"{current.get('id', 'server')}-copy")
        server["enabled"] = False
        self._servers.append(server)
        self._reload_list()
        self.server_list.setCurrentRow(len(self._servers) - 1)
        self._emit()
        return server

    def remove_server(self) -> bool:
        """Remove the selected server; never the last confirmation, it is explicit."""
        row = self.server_list.currentRow()
        if not 0 <= row < len(self._servers):
            return False
        del self._servers[row]
        self._reload_list()
        if self._servers:
            self.server_list.setCurrentRow(min(row, len(self._servers) - 1))
        else:
            self._clear_form()
        self._emit()
        return True

    def test_selected(self) -> str:
        """Test the selected server through the injected tester, never by itself."""
        text = self.translator.text
        server = self.current_server()
        if server is None:
            return text("mcp.no_server")
        self._collect(server)
        server_id = str(server.get("id", ""))
        tester = self._tester
        if tester is None:
            # No injected tester: the screen tests through the app's own manager, which is
            # the path a player uses. Only a page with neither falls back to saying so.
            manager = self._manager_of()
            if manager is not None:
                tester = manager.test
        if tester is None:
            self.status.setText(text("mcp.no_tester"))
            return text("mcp.tester_absent")
        try:
            detail = tester(server_id)
        except MCPError as exc:
            detail = text("mcp.failed", detail=str(exc))
        self.status.setText(detail)
        self._reload_list()
        return detail

    def refresh_tools(self) -> int:
        """Load the selected server's tools through the manager or the injected discoverer."""
        server = self.current_server()
        if server is None:
            return 0
        self._collect(server)
        server_id = str(server.get("id", ""))
        try:
            manager = self._manager_of()
            if self._discoverer is not None:
                tools = list(self._discoverer(server_id))
            elif manager is not None:
                tools = list(manager.discover(server_id, refresh=True))
            else:
                self.status.setText(self.translator.text("mcp.no_manager"))
                return 0
        except MCPError as exc:
            self.status.setText(self.translator.text("mcp.discovery_failed", detail=str(exc)))
            self._tools = []
            self.tools.setRowCount(0)
            return 0
        self._tools = tools
        self._fill_tools(server, tools)
        offered = sum(1 for tool in tools if not getattr(tool, "denied", None))
        self.status.setText(
            self.translator.text("mcp.discovered", count=len(tools), usable=offered)
        )
        return len(tools)

    def set_policy(self, row: int, policy: str) -> bool:
        """Change one tool policy, asking first before a mutating tool goes to auto."""
        server = self.current_server()
        if server is None or not 0 <= row < len(self._tools):
            return False
        tool = self._tools[row]
        name = str(getattr(tool, "name", ""))
        if (
            policy == "auto"
            and self._mutating(server, tool)
            and not self._confirm(self.translator.text("mcp.confirm_auto", name=name))
        ):
            policy = "ask"
            self.status.setText(self.translator.text("mcp.auto_refused", name=name))
        rules = server.setdefault("tools", {})
        rule = rules.setdefault(name, {})
        if isinstance(rule, str):
            rule = {"policy": rule}
            rules[name] = rule
        rule["policy"] = policy
        self._fill_tools(server, self._tools)
        self._emit()
        return True

    def apply(self, target: Config | None = None) -> list[str]:
        """Write the screen back into the configuration; return any problems."""
        current = self.current_server()
        if current is not None:
            self._collect(current)
        target = target or self.config
        section = target.section("mcp")
        section["enabled"] = self.enabled.isChecked()
        section["max_tool_iterations"] = self.iterations.value()
        section["max_calls_per_hour"] = self.calls_per_hour.value()
        section["call_timeout_s"] = self.call_timeout.value()
        section["output_char_cap"] = self.output_cap.value()
        section["servers"] = copy.deepcopy(self._servers)
        problems = validate_servers(section["servers"])
        if problems:
            self.status.setText("; ".join(problems[:3]))
            return problems
        try:
            target.require_valid()
        except ConfigError as exc:
            self.status.setText(str(exc).splitlines()[0])
            return list(exc.problems)
        # The table just written is the one the next call must use: a manager that parsed
        # the previous list is re-read here instead of on the next restart.
        manager = self._manager_of()
        if manager is not None:
            manager.reload()
        self.status.setText(self.translator.text("mcp.saved", count=len(self._servers)))
        self.changed.emit()
        return []

    # ------------------------------------------------------------------ internals

    def _confirm(self, question: str) -> bool:
        if self._confirmer is not None:
            return self._confirmer(question)
        answer = QMessageBox.question(
            self,
            self.translator.text("mcp.confirm_title"),
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _fresh_id(self, base: str = "server") -> str:
        taken = set(self.server_ids())
        candidate = base.strip("-") or "server"
        index = 1
        while candidate in taken:
            index += 1
            candidate = f"{base}-{index}"
        return candidate

    def _badge(self, server: dict, state: str | None) -> str:
        text = self.translator.text
        if not server.get("enabled"):
            return text("mcp.badge_disabled")
        if state is None:
            return text("mcp.badge_stopped")
        if state == "running":
            return text("mcp.badge_running")
        if state == "error":
            return text("mcp.badge_error")
        return state

    def load_from_config(self, config: Config) -> None:
        """Re-read the servers from a configuration that was replaced under this page.

        The page keeps its own copy of the server list, so an imported or reset
        configuration would otherwise be invisible here and written back over on the next
        Save. The copy is rebuilt, the list is repainted and the guards follow.
        """
        self.config = config
        self._servers = copy.deepcopy(list(config.get("mcp.servers", [])))
        self._tools = []
        self.enabled.setChecked(bool(config.get("mcp.enabled", False)))
        self._load_guards()
        self._reload_list()
        self._clear_form()

    def _reload_list(self) -> None:
        badges = self.badges()
        current = self.server_list.currentRow()
        self.server_list.blockSignals(True)
        self.server_list.clear()
        for server in self._servers:
            server_id = str(server.get("id", ""))
            label = server.get("label") or "-"
            self.server_list.addItem(f"{server_id} [{badges.get(server_id, 'disabled')}] {label}")
        self.server_list.blockSignals(False)
        if self._servers:
            self.server_list.setCurrentRow(max(0, min(current, len(self._servers) - 1)))
        self._toggle_editor(bool(self._servers))

    def _toggle_editor(self, available: bool) -> None:
        for widget in (
            self.server_field,
            self.label_field,
            self.transport,
            self.command,
            self.args,
            self.cwd,
            self.url,
            self.headers,
            self.env,
            self.startup,
            self.timeout,
            self.max_output,
            self.exclude,
            self.allowlist,
            self.server_note,
            self.enable_server,
            self.tools_button,
            self.tools,
        ):
            widget.setEnabled(available)

    def _clear_form(self) -> None:
        self.tools.setRowCount(0)
        self._tools = []

    def _on_server_selected(self, row: int) -> None:
        if not 0 <= row < len(self._servers):
            return
        server = self._servers[row]
        self.server_field.setText(str(server.get("id", "")))
        self.label_field.setText(str(server.get("label", "")))
        self.transport.setCurrentText(str(server.get("transport", "stdio")))
        self.command.setText(str(server.get("command", "")))
        self.args.setText(", ".join(str(item) for item in server.get("args", []) or []))
        self.cwd.setText(str(server.get("cwd", "")))
        show_from_start(self.url, str(server.get("url", "")))
        self.headers.setText(_pairs_text(server.get("headers")))
        self.env.setText(_pairs_text(server.get("env")))
        self.enable_server.setChecked(bool(server.get("enabled", False)))
        self.startup.setCurrentText(str(server.get("startup", "on_demand")))
        self.timeout.setValue(float(server.get("timeout_s", 30.0) or 30.0))
        self.max_output.setValue(int(server.get("max_output_chars", 4000) or 4000))
        self.allowlist.setChecked(bool(server.get("allowlist_mode", False)))
        self.exclude.setText(", ".join(str(item) for item in server.get("exclude", []) or []))
        self.server_note.setText(str(server.get("note", "")))
        self._on_transport_changed(str(server.get("transport", "stdio")))
        self._clear_form()

    def _on_transport_changed(self, transport: str) -> None:
        stdio = transport == "stdio"
        self.command.setEnabled(stdio)
        self.args.setEnabled(stdio)
        self.cwd.setEnabled(stdio)
        self.env.setEnabled(stdio)
        self.url.setEnabled(not stdio)
        self.headers.setEnabled(not stdio)

    def _collect(self, server: dict) -> None:
        """Read the form back into the server table."""
        server["id"] = self.server_field.text().strip()
        server["label"] = self.label_field.text().strip()
        server["transport"] = self.transport.currentText()
        server["command"] = self.command.text().strip()
        server["args"] = [item.strip() for item in self.args.text().split(",") if item.strip()]
        server["cwd"] = self.cwd.text().strip()
        server["url"] = self.url.text().strip()
        server["headers"] = _pairs(self.headers.text())
        server["env"] = _pairs(self.env.text())
        server["enabled"] = self.enable_server.isChecked()
        server["startup"] = self.startup.currentText()
        server["timeout_s"] = float(self.timeout.value())
        server["max_output_chars"] = int(self.max_output.value())
        server["allowlist_mode"] = self.allowlist.isChecked()
        server["exclude"] = [
            item.strip() for item in self.exclude.text().split(",") if item.strip()
        ]
        server["note"] = self.server_note.text().strip()

    def _load_guards(self) -> None:
        self.iterations.setValue(int(self.config.get("mcp.max_tool_iterations", 3)))
        self.calls_per_hour.setValue(int(self.config.get("mcp.max_calls_per_hour", 60)))
        self.call_timeout.setValue(float(self.config.get("mcp.call_timeout_s", 30.0)))
        self.output_cap.setValue(int(self.config.get("mcp.output_char_cap", 4000)))

    def _mutating(self, server: dict, tool: object) -> bool:
        """Return True unless the tool is known (or declared) to be read-only."""
        override = server.get("tools", {}).get(str(getattr(tool, "name", ""))) or {}
        if isinstance(override, dict) and isinstance(override.get("read_only"), bool):
            return not override["read_only"]
        return getattr(tool, "read_only", None) is not True

    def _fill_tools(self, server: dict, tools: Sequence[object]) -> None:
        rules = server.get("tools", {})
        self.tools.setRowCount(len(tools))
        for row, tool in enumerate(tools):
            name = str(getattr(tool, "name", ""))
            rule = rules.get(name) or {}
            if isinstance(rule, str):
                rule = {"policy": rule}
            description = str(rule.get("description") or getattr(tool, "description", ""))
            denied = denied_reason(name, getattr(tool, "input_schema", None))
            access = (
                self.translator.text("mcp.access_denied")
                if denied
                else (
                    self.translator.text("mcp.access_read_only")
                    if not self._mutating(server, tool)
                    else self.translator.text("mcp.access_mutating")
                )
            )
            self.tools.setItem(row, 0, QTableWidgetItem(name))
            self.tools.setItem(row, 1, QTableWidgetItem(" ".join(description.split())[:120]))
            self.tools.setItem(row, 2, QTableWidgetItem(access))
            combo = QComboBox()
            combo.addItems(POLICIES)
            combo.setCurrentText(str(rule.get("policy", "ask")))
            if denied:
                combo.setCurrentText("deny")
                combo.setEnabled(False)
            combo.activated.connect(
                lambda _index, source=combo, target=row: self._policy_chosen(source, target)
            )
            self.tools.setCellWidget(row, 3, combo)

    def _policy_chosen(self, combo: QComboBox, row: int) -> None:
        self.set_policy(row, combo.currentText())

    def _save_tool_overrides(self) -> None:
        """Store the description, note and access override of the selected tool."""
        server = self.current_server()
        rows = {index.row() for index in self.tools.selectedIndexes()}
        if server is None or not rows:
            return
        row = min(rows)
        if not 0 <= row < len(self._tools):
            return
        name = str(getattr(self._tools[row], "name", ""))
        rules = server.setdefault("tools", {})
        rule = rules.get(name) or {}
        if isinstance(rule, str):
            rule = {"policy": rule}
        rule["description"] = self.tool_description.text().strip()
        rule["note"] = self.tool_note.text().strip()
        choice = self.read_only.currentText()
        if choice == "read-only":
            rule["read_only"] = True
        elif choice == "mutating":
            rule["read_only"] = False
        else:
            rule.pop("read_only", None)
        rules[name] = {key: value for key, value in rule.items() if value not in ("", None)}
        self._fill_tools(server, self._tools)
        self._emit()

    def _on_tool_selected(self) -> None:
        server = self.current_server()
        rows = {index.row() for index in self.tools.selectedIndexes()}
        if server is None or not rows:
            return
        row = min(rows)
        if not 0 <= row < len(self._tools):
            return
        name = str(getattr(self._tools[row], "name", ""))
        rule = server.get("tools", {}).get(name) or {}
        if isinstance(rule, str):
            rule = {"policy": rule}
        self.tool_description.setText(str(rule.get("description", "")))
        self.tool_note.setText(str(rule.get("note", "")))
        override = rule.get("read_only")
        self.read_only.setCurrentText(
            "heuristic" if override is None else ("read-only" if override else "mutating")
        )

    def _emit(self) -> None:
        self.changed.emit()

    @property
    def specs(self) -> list[ServerSpec]:
        """Return the current tables parsed as specs, for the caller's display."""
        specs, _ = parse_servers(self._servers)
        return specs


__all__ = ["DEFAULT_SERVER", "NOTICE", "POLICIES", "TRANSPORTS", "MCPSettings"]
