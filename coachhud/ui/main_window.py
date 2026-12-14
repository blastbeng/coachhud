"""The application window: the attached window, Ask now, and every settings tab.

The window is the daily surface. It shows the attached window with a live preview and
its state, offers one question box and one button, and keeps the three per-request
switches — search, memory, tools — where the user can see them. Behind it sit twelve
tabs; each one edits one section of the configuration through
:class:`coachhud.ui.form.SettingsForm` or a purpose-built screen, so nothing is only
reachable from a file.

The ask runs on a worker thread: the interface never blocks on a network call, and one
request at a time is enforced by the pipeline itself. Text coming back from a model is
shown as plain text, never rendered.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from coachhud.capture import CaptureError, Frame, Identity, Target, is_portal_target
from coachhud.config import Config, ConfigError
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.memory import MemoryStore
from coachhud.picker.dialog import PreviewView, WindowPicker
from coachhud.ui.form import ChannelList, SettingsForm
from coachhud.ui.mcp_settings import MCPSettings
from coachhud.ui.memory_settings import MemoryBrowser, MemorySettings
from coachhud.ui.prompt_editor import PromptEditor
from coachhud.ui.provider_settings import ProviderSettings
from coachhud.ui.search_settings import SearchSettings
from coachhud.ui.theme_editor import ThemeEditor

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QThread, QTimer, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QFrame,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the main window needs PySide6; install the runtime dependencies") from exc

#: Tab order and the catalog key of each label, in the order the product describes them.
TAB_KEYS: tuple[str, ...] = (
    "ask",
    "provider",
    "capture",
    "overlay",
    "popup",
    "voice",
    "search",
    "memory",
    "mcp",
    "prompt",
    "triggers",
    "theme",
    "advanced",
)

STATE_REFRESH_MS = 2000

Asker = Callable[..., Any]
StateProvider = Callable[[], Target | None]
FrameProvider = Callable[[Target], Frame | None]
PickerFactory = Callable[[], Any]


class AskThread(QThread):
    """Runs one ask off the interface thread and reports the outcome."""

    answered = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        asker: Asker,
        question: str,
        toggles: dict[str, bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._asker = asker
        self._question = question
        self._toggles = dict(toggles)

    def run(self) -> None:  # pragma: no cover - exercised through the window
        try:
            outcome = self._asker(self._question, **self._toggles)
        except Exception as exc:  # a failing ask must not take the window down
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.answered.emit(outcome)


class MainWindow(QWidget):
    """The tabbed main window."""

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        asker: Asker | None = None,
        window_state: StateProvider | None = None,
        frame_provider: FrameProvider | None = None,
        picker_factory: PickerFactory | None = None,
        memory_store_factory: Callable[[], MemoryStore] | None = None,
        path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self.path = path
        self._asker = asker
        self._window_state = window_state
        self._frame_provider = frame_provider
        self._picker_factory = picker_factory
        self._memory_store_factory = memory_store_factory
        self._thread: AskThread | None = None
        self._pipeline: Any = None
        self._editors: list[Any] = []

        self.setObjectName("appRoot")
        self.setWindowTitle(self.translator.text("app.title"))
        self.resize(1240, 920)
        self.setMinimumSize(940, 620)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self._build_tabs()
        header = self._build_header()
        footer = self._build_footer()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        layout.addWidget(header)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(footer)

        self._timer = QTimer(self)
        self._timer.setInterval(STATE_REFRESH_MS)
        self._timer.timeout.connect(self.refresh_state)
        self._timer.start()
        self.refresh_state()

    # ------------------------------------------------------------------ header
    def _build_header(self) -> QWidget:
        header = QWidget(self)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(12)

        self.title_label = QLabel(self.translator.text("app.title"), header)
        self.title_label.setProperty("role", "title")
        self.subtitle_label = QLabel(self.translator.text("app.tagline"), header)
        self.subtitle_label.setProperty("role", "subtitle")
        self.status_pill = QLabel(header)
        self.status_pill.setProperty("role", "pill")
        self.status_pill.setAccessibleName(self.translator.text("home.window"))

        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        layout.addLayout(titles, 1)
        layout.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    # --------------------------------------------------------------- ask page
    def _build_ask_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        window_card = QFrame(page)
        window_card.setObjectName("card")
        window_card.setMinimumWidth(300)
        window_card.setMaximumWidth(340)
        self.preview = PreviewView(window_card, theme=self.theme_editor.theme())
        self.preview.setMinimumSize(240, 135)
        self.preview.setMaximumSize(320, 200)
        self.preview.setAccessibleName(self.translator.text("window.frame"))

        window_title = QLabel(self.translator.text("home.window"), window_card)
        window_title.setObjectName("cardTitle")
        self.state = QLabel(window_card)
        self.state.setWordWrap(True)
        self.state.setProperty("role", "muted")
        self.model_summary = QLabel(window_card)
        self.model_summary.setProperty("role", "muted")
        self.model_summary.setWordWrap(True)
        self.change_button = QPushButton(self.translator.text("home.change_window"), window_card)
        self.change_button.clicked.connect(lambda: self.choose_window())
        window_body = QVBoxLayout(window_card)
        window_body.setContentsMargins(14, 12, 14, 12)
        window_body.setSpacing(8)
        window_body.addWidget(window_title)
        window_body.addWidget(self.preview)
        window_body.addWidget(self.state)
        window_body.addWidget(self.model_summary)
        window_body.addWidget(self.change_button)
        window_body.addStretch(1)

        ask_card = QFrame(page)
        ask_card.setObjectName("card")
        question_title = QLabel(self.translator.text("home.question"), ask_card)
        question_title.setObjectName("cardTitle")
        self.question = QLineEdit(ask_card)
        self.question.setPlaceholderText(self.translator.text("ask.question_placeholder"))
        self.question.setClearButtonEnabled(True)
        self.question.setAccessibleName(self.translator.text("ask.question"))
        self.question.setMinimumHeight(34)
        self.question.returnPressed.connect(lambda: self.ask_now())
        self.ask_button = QPushButton(self.translator.text("ask.now"), ask_card)
        self.ask_button.setProperty("variant", "primary")
        self.ask_button.setMinimumHeight(34)
        self.ask_button.setDefault(True)
        self.ask_button.clicked.connect(lambda: self.ask_now())

        self.toggle_search = QCheckBox(self.translator.text("ask.search"), ask_card)
        self.toggle_memory = QCheckBox(self.translator.text("ask.memory"), ask_card)
        self.toggle_tools = QCheckBox(self.translator.text("ask.tools"), ask_card)
        for box, key in (
            (self.toggle_search, "search.enabled"),
            (self.toggle_memory, "memory.enabled"),
            (self.toggle_tools, "mcp.enabled"),
        ):
            box.setToolTip(
                f"{key}: this switch applies to the next ask only; the tab keeps the default."
            )
        # Search and memory are on out of the box: the switches have to say so, or the
        # default would be silently overruled by an unchecked box on every ask.
        self.sync_toggles()

        toggles = QHBoxLayout()
        toggles.setSpacing(14)
        toggles.addWidget(QLabel(self.translator.text("home.toggles"), ask_card))
        toggles.addWidget(self.toggle_search)
        toggles.addWidget(self.toggle_memory)
        toggles.addWidget(self.toggle_tools)
        toggles.addStretch(1)

        answer_title = QLabel(self.translator.text("home.answer"), ask_card)
        answer_title.setObjectName("cardTitle")
        self.answer = QPlainTextEdit(ask_card)
        self.answer.setObjectName("answer")
        self.answer.setReadOnly(True)
        self.answer.setMinimumHeight(140)
        self.answer.setPlaceholderText(self.translator.text("ask.empty"))
        self.answer.setAccessibleName(self.translator.text("home.answer"))

        self.ask_status = QLabel(ask_card)
        self.ask_status.setWordWrap(True)
        self.ask_status.setProperty("role", "muted")

        ask_row = QHBoxLayout()
        ask_row.setSpacing(8)
        ask_row.addWidget(self.question, 1)
        ask_row.addWidget(self.ask_button)

        ask_body = QVBoxLayout(ask_card)
        ask_body.setContentsMargins(14, 12, 14, 12)
        ask_body.setSpacing(8)
        ask_body.addWidget(question_title)
        ask_body.addLayout(ask_row)
        ask_body.addLayout(toggles)
        ask_body.addWidget(answer_title)
        ask_body.addWidget(self.answer, 1)
        ask_body.addWidget(self.ask_status)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(window_card, 0, Qt.AlignmentFlag.AlignTop)
        body.addWidget(ask_card, 1)
        layout.addLayout(body, 1)
        return page

    def _build_footer(self) -> QHBoxLayout:
        self.save_button = QPushButton(self.translator.text("save.button"), self)
        self.save_button.setProperty("variant", "primary")
        self.save_button.clicked.connect(lambda: self.save())
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        footer = QHBoxLayout()
        footer.setSpacing(12)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.save_button)
        return footer

    # -------------------------------------------------------------------- tabs
    def _build_tabs(self) -> None:
        self.provider_settings = ProviderSettings(
            self.config, translator=self.translator, parent=self
        )
        # The picker and the limits form stay reachable under their old names: they
        # are the same objects the page owns, not a second copy of the state.
        self.provider_picker = self.provider_settings.picker
        self.provider_form = self.provider_settings.form
        provider_tab = self.provider_settings
        self.provider_settings.changed.connect(self.refresh_config_preview)

        self.capture_form = SettingsForm(
            self.config,
            section="capture",
            only=("backend", "client_area_only", "max_width", "jpeg_quality"),
            translator=self.translator,
            parent=self,
        )
        # The Wayland screen source has no window geometry to read: the region is the crop
        # the user chose, so it belongs with the frame settings.
        self.capture_region_form = SettingsForm(
            self.config,
            section="capture",
            only=("region", "portal_timeout"),
            translator=self.translator,
            parent=self,
        )
        self.capture_identity_form = SettingsForm(
            self.config,
            section="capture",
            only=("target_process", "target_title_regex", "target_class", "target_hwnd"),
            translator=self.translator,
            parent=self,
        )
        self.capture_status = QLabel(self)
        self.capture_status.setWordWrap(True)
        self.capture_status.setProperty("role", "muted")
        capture_tab = QWidget(self)
        capture_layout = QVBoxLayout(capture_tab)
        capture_layout.setContentsMargins(14, 14, 14, 14)
        capture_layout.setSpacing(12)

        attach_card = QFrame(capture_tab)
        attach_card.setObjectName("card")
        attach_title = QLabel(self.translator.text("capture.title"), attach_card)
        attach_title.setObjectName("cardTitle")
        attach_hint = QLabel(self.translator.text("capture.hint"), attach_card)
        attach_hint.setWordWrap(True)
        attach_hint.setProperty("role", "muted")
        self.choose_button = QPushButton(self.translator.text("capture.choose"), attach_card)
        self.choose_button.setProperty("variant", "primary")
        self.choose_button.clicked.connect(self.choose_window)
        self.detach_button = QPushButton(self.translator.text("capture.clear"), attach_card)
        self.detach_button.clicked.connect(self.detach_window)
        self.probe_button = QPushButton(self.translator.text("capture.probe"), attach_card)
        self.probe_button.setToolTip(self.translator.text("capture.probe_hint"))
        self.probe_button.clicked.connect(self.probe_capture)
        attach_actions = QHBoxLayout()
        attach_actions.addWidget(self.choose_button)
        attach_actions.addWidget(self.detach_button)
        attach_actions.addWidget(self.probe_button)
        attach_actions.addStretch(1)
        attach_body = QVBoxLayout(attach_card)
        attach_body.setContentsMargins(16, 14, 16, 14)
        attach_body.setSpacing(8)
        attach_body.addWidget(attach_title)
        attach_body.addWidget(attach_hint)
        attach_body.addLayout(attach_actions)
        attach_body.addWidget(self.capture_status)

        quality_card = QFrame(capture_tab)
        quality_card.setObjectName("card")
        quality_title = QLabel(self.translator.text("capture.quality"), quality_card)
        quality_title.setObjectName("cardTitle")
        quality_body = QVBoxLayout(quality_card)
        quality_body.setContentsMargins(16, 14, 16, 14)
        quality_body.setSpacing(8)
        quality_body.addWidget(quality_title)
        self.capture_form.setMaximumWidth(640)
        quality_body.addWidget(self.capture_form)
        region_hint = QLabel(self.translator.text("capture.region_hint"), quality_card)
        region_hint.setWordWrap(True)
        region_hint.setProperty("role", "muted")
        quality_body.addWidget(region_hint)
        self.capture_region_form.setMaximumWidth(640)
        quality_body.addWidget(self.capture_region_form)

        identity_card = QFrame(capture_tab)
        identity_card.setObjectName("card")
        identity_title = QLabel(self.translator.text("capture.identity"), identity_card)
        identity_title.setObjectName("cardTitle")
        identity_hint = QLabel(self.translator.text("capture.identity_hint"), identity_card)
        identity_hint.setWordWrap(True)
        identity_hint.setProperty("role", "muted")
        identity_body = QVBoxLayout(identity_card)
        identity_body.setContentsMargins(16, 14, 16, 14)
        identity_body.setSpacing(8)
        identity_body.addWidget(identity_title)
        identity_body.addWidget(identity_hint)
        self.capture_identity_form.setMaximumWidth(640)
        identity_body.addWidget(self.capture_identity_form)

        capture_layout.addWidget(attach_card)
        capture_layout.addWidget(quality_card)
        capture_layout.addWidget(identity_card)
        capture_layout.addStretch(1)

        self.overlay_form = SettingsForm(
            self.config,
            section="delivery",
            prefix="panel_",
            translator=self.translator,
            parent=self,
        )
        self.popup_form = SettingsForm(
            self.config,
            section="delivery",
            prefix="toast_",
            translator=self.translator,
            parent=self,
        )
        self.voice_form = SettingsForm(
            self.config, section="delivery", prefix="tts_", translator=self.translator, parent=self
        )

        self.search_settings = SearchSettings(self.config, translator=self.translator, parent=self)
        self.memory_settings = MemorySettings(self.config, translator=self.translator, parent=self)
        self.memory_browser = MemoryBrowser(
            store_factory=self._memory_store_factory or (lambda: MemoryStore(self.config)),
            translator=self.translator,
            parent=self,
        )
        self.mcp_settings = MCPSettings(self.config, translator=self.translator, parent=self)

        self.prompt_editor = PromptEditor(
            self.config, translator=self.translator, path=self.path, parent=self
        )

        self.triggers_form = SettingsForm(
            self.config, section="triggers", translator=self.translator, parent=self
        )
        triggers_tab = QWidget(self)
        triggers_layout = QVBoxLayout(triggers_tab)
        triggers_layout.addWidget(self.triggers_form)
        self.online_warning = QLabel(triggers_tab)
        self.online_warning.setWordWrap(True)
        self.online_warning.setProperty("role", "warning")
        triggers_layout.addWidget(self.online_warning)
        triggers_layout.addStretch(1)
        self._refresh_online_warning()

        self.theme_editor = ThemeEditor(self.config, translator=self.translator, parent=self)

        self.channel_list = ChannelList(self.config, translator=self.translator, parent=self)
        self.history_form = SettingsForm(
            self.config,
            section="delivery",
            only=("history_max_entries", "history_template"),
            translator=self.translator,
            parent=self,
        )
        self.clipboard_form = SettingsForm(
            self.config,
            section="delivery",
            prefix="clipboard_",
            translator=self.translator,
            parent=self,
        )
        self.pipeline_form = SettingsForm(
            self.config, section="pipeline", translator=self.translator, parent=self
        )
        self.app_form = SettingsForm(
            self.config, section="app", skip=("theme",), translator=self.translator, parent=self
        )
        advanced_tab = QWidget(self)
        advanced_layout = QVBoxLayout(advanced_tab)
        advanced_layout.addWidget(self.channel_list)
        advanced_layout.addWidget(self.history_form)
        advanced_layout.addWidget(self.clipboard_form)
        advanced_layout.addWidget(self.pipeline_form)
        advanced_layout.addWidget(self.app_form)
        self.config_preview = QPlainTextEdit(advanced_tab)
        self.config_preview.setReadOnly(True)
        self.config_preview.setMaximumHeight(180)
        self.refresh_config_button = QPushButton(
            self.translator.text("advanced.refresh"), advanced_tab
        )
        self.refresh_config_button.clicked.connect(self.refresh_config_preview)
        advanced_layout.addWidget(QLabel(self.translator.text("advanced.config"), advanced_tab))
        advanced_layout.addWidget(self.config_preview)
        advanced_layout.addWidget(self.refresh_config_button)
        advanced_layout.addStretch(1)

        # The Memory tab is two screens in one: the switches above, and what was actually
        # stored below. The browser reads its store only when the tab is opened, so a window
        # that is never asked about memory never touches the database.
        self._memory_tab = QWidget(self)
        memory_layout = QVBoxLayout(self._memory_tab)
        memory_layout.setContentsMargins(0, 0, 0, 0)
        memory_layout.addWidget(self.memory_settings)
        memory_layout.addWidget(self.memory_browser, 1)

        tabs: dict[str, QWidget] = {
            "ask": self._build_ask_page(),
            "provider": provider_tab,
            "capture": capture_tab,
            "overlay": self._wrapped(self.overlay_form, self.translator.text("page.overlay")),
            "popup": self._wrapped(self.popup_form, self.translator.text("page.popup")),
            "voice": self._wrapped(self.voice_form, self.translator.text("page.voice")),
            "search": self.search_settings,
            "memory": self._memory_tab,
            "mcp": self.mcp_settings,
            "prompt": self.prompt_editor,
            "triggers": triggers_tab,
            "theme": self.theme_editor,
            "advanced": advanced_tab,
        }
        for key in TAB_KEYS:
            page = tabs[key]
            if key not in ("provider", "memory"):
                # The provider page and the memory tab own their scrolling: a table inside a
                # scroll area would nest two scroll bars and hide the entries behind it.
                page = self._scrollable(page)
            self.tabs.addTab(page, self.translator.text(f"tab.{key}"))
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._editors = [
            self.provider_settings,
            self.capture_form,
            self.capture_identity_form,
            self.overlay_form,
            self.popup_form,
            self.voice_form,
            self.search_settings,
            self.memory_settings,
            self.triggers_form,
            self.theme_editor,
            self.channel_list,
            self.history_form,
            self.clipboard_form,
            self.pipeline_form,
            self.app_form,
        ]
        self.refresh_config_preview()

    def _on_tab_changed(self, index: int) -> None:
        """Load what was stored the moment the Memory tab is opened, not before."""
        if index < 0 or self.tabs.widget(index) is not self._memory_tab:
            return
        self.memory_browser.refresh()

    def _wrapped(self, form: QWidget, title: str) -> QWidget:
        """Put one form on a card, on a page that scrolls instead of growing the window."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        card = QFrame(page)
        card.setObjectName("card")
        heading = QLabel(title, card)
        heading.setObjectName("cardTitle")
        body = QVBoxLayout(card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        body.addWidget(heading)
        form.setMaximumWidth(680)
        body.addWidget(form)
        layout.addWidget(card)
        layout.addStretch(1)
        return MainWindow._scrollable(page)

    @staticmethod
    def _scrollable(page: QWidget) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------ state
    def tab_titles(self) -> list[str]:
        """Return the visible tab labels, in order."""
        return [self.tabs.tabText(index) for index in range(self.tabs.count())]

    def _refresh_online_warning(self) -> None:
        profile = self.config.profile()
        online = str(profile.get("context", "singleplayer")) == "online"
        self.online_warning.setVisible(online)
        self.online_warning.setText(self.translator.text("triggers.online") if online else "")

    def refresh_state(self) -> str:
        """Update the attached-window line and the preview; return the line shown."""
        target = self._window_state() if self._window_state is not None else None
        if target is None:
            identity = Identity.from_config(self.config)
            text = self.translator.text("window.none") if identity.empty else identity.describe()
        else:
            text = self.translator.text(
                "window.attached",
                title=target.label,
                process=target.process or "—",
                width=target.width,
                height=target.height,
            )
        self.state.setText(text)
        self.model_summary.setText(self._model_summary())
        attached = target is not None or not Identity.from_config(self.config).empty
        self.status_pill.setText(
            self.translator.text("home.ready")
            if attached
            else self.translator.text("home.no_window")
        )
        self.status_pill.setProperty("state", "ok" if attached else "idle")
        self.status_pill.style().unpolish(self.status_pill)
        self.status_pill.style().polish(self.status_pill)

        frame = None
        if target is not None and self._frame_provider is not None:
            try:
                frame = self._frame_provider(target)
            except Exception:  # a missing frame is a state, not a crash
                frame = None
        if frame is not None:
            self.preview.set_frame(frame)
        else:
            self.preview.show_message(self._preview_message(target))
        return text

    def _preview_message(self, target: Any) -> str:
        """Explain the empty preview instead of showing a generic one."""
        if target is None:
            return self.translator.text("capture.none")
        if is_portal_target(target):
            return self.translator.text("capture.portal_preview")
        return self.translator.text("window.no_frame")

    def _model_summary(self) -> str:
        """Return the one line that says which model answers."""
        from coachhud.catalog import CatalogError, get_spec

        provider_id = str(self.config.get("provider.id", "") or "echo")
        model = str(self.config.get("provider.model", "") or "")
        label = provider_id
        try:
            spec = get_spec(provider_id)
        except CatalogError:
            spec = None
        if spec is not None:
            label = spec.label
            model = model or spec.default_model
        elif not model:
            model = self.translator.text("ask.none")
        return self.translator.text("home.model", provider=label, model=model)

    def refresh_config_preview(self) -> str:
        """Render the effective configuration in the Advanced tab."""
        try:
            text = self.config.effective().to_toml()
        except ConfigError as exc:
            text = str(exc)
        self.config_preview.setPlainText(text)
        return text

    # -------------------------------------------------------------- attachment
    def choose_window(self) -> Any:
        """Open the picker, store the choice and update the state line."""
        try:
            dialog = (
                self._picker_factory()
                if self._picker_factory is not None
                else WindowPicker(self, config=self.config)
            )
        except Exception as exc:
            self.capture_status.setText(
                self.translator.text("capture.unavailable", detail=str(exc))
            )
            return None
        if not dialog.exec():
            return None
        identity = dialog.apply_to_config(self.config)
        self.capture_form.load_from_config(self.config)
        self.capture_identity_form.load_from_config(self.config)
        self.capture_status.setText(identity.describe())
        self.refresh_state()
        return identity

    def probe_capture(self) -> Any:
        """Read one frame of a window the user confirms, and keep nothing.

        The probe is opportunistic: it never runs by itself, it never launches or
        foregrounds a window, and the list it offers comes from windows that are
        already on screen. The choice made here *is* the consent.
        """
        from coachhud.capture import enumerate_windows
        from coachhud.capture.probe import candidates_of, run_probe

        try:
            candidates, _ = candidates_of(enumerate_windows(self.config))
        except CaptureError as exc:
            self.capture_status.setText(
                self.translator.text("capture.unavailable", detail=str(exc))
            )
            return None
        if not candidates:
            self.capture_status.setText(self.translator.text("capture.probe_none"))
            return None
        labels = [candidate.describe() for candidate in candidates]
        choice, accepted = QInputDialog.getItem(
            self,
            self.translator.text("capture.probe_title"),
            self.translator.text("capture.probe_ask"),
            labels,
            0,
            False,
        )
        if not accepted or choice not in labels:
            return None
        target = candidates[labels.index(choice)].target
        result = run_probe(
            self.config,
            targets=[candidate.target for candidate in candidates],
            window=target.handle,
            consented=True,
        )
        self.config.set("capture.probe_consent", True)
        self.capture_status.setText(result.line())
        self.refresh_state()
        return result

    def detach_window(self) -> Config:
        """Forget the attached window; nothing is captured until another is picked."""
        for key in ("capture.target_process", "capture.target_class"):
            self.config.set(key, "")
        self.config.set("capture.target_title_regex", "")
        self.config.set("capture.target_hwnd", 0)
        self.config.set("capture.target_handle", "")
        self.capture_form.load_from_config(self.config)
        self.capture_identity_form.load_from_config(self.config)
        self.capture_status.setText(self.translator.text("capture.detached"))
        self.refresh_state()
        return self.config

    # -------------------------------------------------------------------- ask
    def sync_toggles(self) -> dict[str, bool]:
        """Reset the three switches to the configuration defaults and return them.

        The switches are a per-request override, never a second source of truth: they
        start where the tabs are, and the Ask button sends exactly what they show.
        """
        from coachhud.mcpclient import mcp_enabled
        from coachhud.memory import memory_enabled
        from coachhud.search import search_enabled

        effective = self.config.effective()
        for box, enabled in (
            (self.toggle_search, search_enabled(effective)),
            (self.toggle_memory, memory_enabled(effective)),
            (self.toggle_tools, mcp_enabled(effective)),
        ):
            box.setChecked(bool(enabled))
        return self.toggles()

    def toggles(self) -> dict[str, bool]:
        """Return the three per-request switches as the asker receives them."""
        return {
            "search": self.toggle_search.isChecked(),
            "memory": self.toggle_memory.isChecked(),
            "tools": self.toggle_tools.isChecked(),
        }

    def _default_ask(self, question: str, **toggles: bool) -> Any:
        if self._pipeline is None:
            from coachhud.pipeline import Pipeline

            self._pipeline = Pipeline(self.config)
        return self._pipeline.ask(question, **toggles)

    def ask_now(self) -> AskThread | None:
        """Start one ask on a worker thread; return the thread, or None while busy."""
        if self._thread is not None and self._thread.isRunning():
            return None
        self.answer.setPlainText(self.translator.text("ask.working"))
        self.ask_status.setText("")
        asker = self._asker or self._default_ask
        self._thread = AskThread(asker, self.question.text().strip(), self.toggles(), self)
        self._thread.answered.connect(self._on_answered)
        self._thread.failed.connect(self._on_failed)
        self._thread.start()
        return self._thread

    def _on_answered(self, outcome: object) -> None:
        text = getattr(outcome, "text", None)
        self.answer.setPlainText(str(text if text is not None else outcome))
        describe = getattr(outcome, "describe", None)
        detail = str(describe()) if callable(describe) else ""
        notes = tuple(getattr(outcome, "notes", ()) or ())
        if notes:
            # Why a tool was skipped belongs in front of the user, not only in the log.
            detail = self.translator.text("ask.status_notes", detail=detail, notes="; ".join(notes))
        self.ask_status.setText(detail)
        self.ask_status.setToolTip("\n".join(notes))

    def _on_failed(self, detail: str) -> None:
        self.answer.setPlainText(self.translator.text("ask.failed", detail=detail))
        self.ask_status.setText(detail)

    # ------------------------------------------------------------------- save
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Collect every tab into ``config`` and return it."""
        target = config if config is not None else self.config
        for editor in self._editors:
            editor.apply_to_config(target)
        self.mcp_settings.apply(target)
        self.config = target
        return target

    def save(self) -> Path | None:
        """Apply every tab, validate and write the configuration file."""
        try:
            problems = self.provider_settings.problems()
            if problems:
                self.status.setText(self.translator.text("save.failed", detail="; ".join(problems)))
                return None
            self.apply_to_config()
            self.config.require_valid()
            saved = self.config.save(self.path)
        except (ConfigError, OSError) as exc:
            self.status.setText(self.translator.text("save.failed", detail=str(exc)))
            return None
        self.status.setText(self.translator.text("save.saved", path=str(saved)))
        self.refresh_config_preview()
        # The database path may have changed with the save: the next visit re-reads it.
        self.memory_browser.reset_store()
        # The tabs just changed the defaults: the ask switches follow them instead of
        # keeping a state that no longer matches what the app will do.
        self.sync_toggles()
        self.refresh_state()
        return saved

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(2000)


def attached_state(config: Config) -> StateProvider:
    """Return a callable reporting the attached window, or None; never guesses one."""

    def state() -> Target | None:
        identity = Identity.from_config(config)
        if identity.empty:
            return None
        from coachhud.capture import enumerate_windows, resolve_target

        try:
            return resolve_target(enumerate_windows(config), identity)
        except Exception:  # a headless session is a state, not a crash
            return None

    return state


def create_window(
    config: Config,
    *,
    translator: Translator | None = None,
    asker: Asker | None = None,
    window_state: StateProvider | None = None,
    frame_provider: FrameProvider | None = None,
    path: str | Path | None = None,
) -> MainWindow:
    """Build the window with the live collaborators wired in."""
    return MainWindow(
        config,
        translator=translator,
        asker=asker,
        window_state=window_state or attached_state(config),
        frame_provider=frame_provider,
        path=path,
    )


__all__ = [
    "STATE_REFRESH_MS",
    "TAB_KEYS",
    "AskThread",
    "MainWindow",
    "attached_state",
    "create_window",
]
