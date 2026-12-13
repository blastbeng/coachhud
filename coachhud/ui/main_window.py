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

from coachhud.capture import Frame, Identity, Target
from coachhud.config import Config, ConfigError
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.picker.dialog import PreviewView, WindowPicker
from coachhud.ui.form import ChannelList, SettingsForm
from coachhud.ui.mcp_settings import MCPSettings
from coachhud.ui.memory_settings import MemorySettings
from coachhud.ui.prompt_editor import PromptEditor
from coachhud.ui.provider_picker import ProviderPicker
from coachhud.ui.search_settings import SearchSettings
from coachhud.ui.theme_editor import ThemeEditor

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import QThread, QTimer, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPlainTextEdit,
        QPushButton,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the main window needs PySide6; install the runtime dependencies") from exc

#: Tab order and the catalog key of each label, in the order the product describes them.
TAB_KEYS: tuple[str, ...] = (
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
        self._thread: AskThread | None = None
        self._pipeline: Any = None
        self._editors: list[Any] = []

        self.setWindowTitle(self.translator.text("app.title"))
        self.resize(1080, 780)

        self.tabs = QTabWidget(self)
        self._build_tabs()
        header = self._build_header()
        footer = self._build_footer()

        layout = QVBoxLayout(self)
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
        header = QGroupBox(self)
        self.preview = PreviewView(header, theme=self.theme_editor.theme())
        self.preview.setMinimumSize(240, 135)
        self.preview.setMaximumSize(320, 180)
        self.preview.setAccessibleName(self.translator.text("window.frame"))

        self.state = QLabel(header)
        self.state.setWordWrap(True)
        self.state.setProperty("role", "muted")

        self.question = QLineEdit(header)
        self.question.setPlaceholderText(self.translator.text("ask.question_placeholder"))
        self.question.setClearButtonEnabled(True)
        self.question.setAccessibleName(self.translator.text("ask.question"))

        self.ask_button = QPushButton(self.translator.text("ask.now"), header)
        self.ask_button.setDefault(True)
        self.ask_button.clicked.connect(lambda: self.ask_now())

        self.toggle_search = QCheckBox(self.translator.text("ask.search"), header)
        self.toggle_memory = QCheckBox(self.translator.text("ask.memory"), header)
        self.toggle_tools = QCheckBox(self.translator.text("ask.tools"), header)

        toggles = QHBoxLayout()
        for box, key in (
            (self.toggle_search, "search.enabled"),
            (self.toggle_memory, "memory.enabled"),
            (self.toggle_tools, "mcp.enabled"),
        ):
            box.setToolTip(
                f"{key}: this switch applies to the next ask only; the tab keeps the default."
            )
            toggles.addWidget(box)
        toggles.addStretch(1)

        self.answer = QPlainTextEdit(header)
        self.answer.setReadOnly(True)
        self.answer.setMaximumHeight(110)
        self.answer.setPlaceholderText(self.translator.text("ask.empty"))
        self.answer.setAccessibleName(self.translator.text("ask.now"))

        self.ask_status = QLabel(header)
        self.ask_status.setWordWrap(True)
        self.ask_status.setProperty("role", "muted")

        right = QVBoxLayout()
        right.addWidget(self.state)
        ask_row = QHBoxLayout()
        ask_row.addWidget(self.question, 1)
        ask_row.addWidget(self.ask_button)
        right.addLayout(ask_row)
        right.addLayout(toggles)
        right.addWidget(self.answer)
        right.addWidget(self.ask_status)

        body = QHBoxLayout(header)
        body.addWidget(self.preview, 0)
        body.addLayout(right, 1)
        header.setLayout(body)
        return header

    def _build_footer(self) -> QHBoxLayout:
        self.save_button = QPushButton(self.translator.text("save.button"), self)
        self.save_button.clicked.connect(lambda: self.save())
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.save_button)
        return footer

    # -------------------------------------------------------------------- tabs
    def _build_tabs(self) -> None:
        self.provider_picker = ProviderPicker(self, buttons=False)
        # Open on the provider in use; an id outside the catalog keeps the first row.
        self.provider_picker.select(str(self.config.get("provider.id", "") or ""))
        self.provider_form = SettingsForm(
            self.config, section="provider", skip=("id",), translator=self.translator, parent=self
        )
        provider_tab = QWidget(self)
        provider_layout = QVBoxLayout(provider_tab)
        provider_layout.addWidget(self.provider_picker, 1)
        provider_layout.addWidget(self.provider_form)
        self.provider_picker.provider_selected.connect(self._on_provider_selected)

        self.capture_form = SettingsForm(
            self.config, section="capture", translator=self.translator, parent=self
        )
        capture_tab = QWidget(self)
        capture_layout = QVBoxLayout(capture_tab)
        capture_layout.addWidget(self.capture_form)
        self.choose_button = QPushButton(self.translator.text("capture.choose"), capture_tab)
        self.choose_button.clicked.connect(self.choose_window)
        self.detach_button = QPushButton(self.translator.text("capture.clear"), capture_tab)
        self.detach_button.clicked.connect(self.detach_window)
        capture_actions = QHBoxLayout()
        capture_actions.addWidget(self.choose_button)
        capture_actions.addWidget(self.detach_button)
        capture_actions.addStretch(1)
        capture_layout.addLayout(capture_actions)
        self.capture_status = QLabel(capture_tab)
        self.capture_status.setWordWrap(True)
        self.capture_status.setProperty("role", "muted")
        capture_layout.addWidget(self.capture_status)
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

        self.search_settings = SearchSettings(self.config, parent=self)
        self.memory_settings = MemorySettings(self.config, parent=self)
        self.mcp_settings = MCPSettings(self.config, parent=self)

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

        tabs: dict[str, QWidget] = {
            "provider": provider_tab,
            "capture": capture_tab,
            "overlay": self._wrapped(self.overlay_form),
            "popup": self._wrapped(self.popup_form),
            "voice": self._wrapped(self.voice_form),
            "search": self.search_settings,
            "memory": self.memory_settings,
            "mcp": self.mcp_settings,
            "prompt": self.prompt_editor,
            "triggers": triggers_tab,
            "theme": self.theme_editor,
            "advanced": advanced_tab,
        }
        for key in TAB_KEYS:
            self.tabs.addTab(tabs[key], self.translator.text(f"tab.{key}"))

        self._editors = [
            self.provider_picker,
            self.provider_form,
            self.capture_form,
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

    @staticmethod
    def _wrapped(form: QWidget) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(form)
        layout.addStretch(1)
        return page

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

        frame = None
        if target is not None and self._frame_provider is not None:
            try:
                frame = self._frame_provider(target)
            except Exception:  # a missing frame is a state, not a crash
                frame = None
        if frame is not None:
            self.preview.set_frame(frame)
        else:
            self.preview.show_message(
                self.translator.text("window.no_frame")
                if target is not None
                else self.translator.text("capture.none")
            )
        return text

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
        self.capture_status.setText(identity.describe())
        self.refresh_state()
        return identity

    def detach_window(self) -> Config:
        """Forget the attached window; nothing is captured until another is picked."""
        for key in ("capture.target_process", "capture.target_class"):
            self.config.set(key, "")
        self.config.set("capture.target_title_regex", "")
        self.config.set("capture.target_hwnd", 0)
        self.capture_form.load_from_config(self.config)
        self.capture_status.setText(self.translator.text("capture.detached"))
        self.refresh_state()
        return self.config

    # -------------------------------------------------------------------- ask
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
        self.ask_status.setText(str(describe()) if callable(describe) else "")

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
            self.apply_to_config()
            self.config.require_valid()
            saved = self.config.save(self.path)
        except (ConfigError, OSError) as exc:
            self.status.setText(self.translator.text("save.failed", detail=str(exc)))
            return None
        self.status.setText(self.translator.text("save.saved", path=str(saved)))
        self.refresh_config_preview()
        return saved

    def _on_provider_selected(self, provider_id: str) -> None:
        self.provider_picker.apply_to_config(self.config)
        self.provider_form.load_from_config(self.config)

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
