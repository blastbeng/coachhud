"""The application window: the attached window, the next question, and the log.

The window is the daily surface and it is deliberately small: one top bar that says what
is attached and what answers, one card for the window the model reads, one card for the
answer with the question box under it, and a log viewer that opens from the top bar. The
fifteen settings screens live behind one button, in :class:`coachhud.ui.settings_dialog`,
because a wall of tabs is where a new user gets lost.

The ask runs on a worker thread: the interface never blocks on a network call, and one
request at a time is enforced by the pipeline itself. Text coming back from a model is
shown as plain text, never rendered.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from coachhud import applog
from coachhud import profiles as profile_rules
from coachhud.capture import CaptureError, Frame, Identity, Target, is_portal_target
from coachhud.config import Config, ConfigError
from coachhud.config import transfer as config_transfer
from coachhud.delivery import DeliveryRouter
from coachhud.delivery.history import HistoryStore
from coachhud.i18n import LANGUAGE_LABELS, Translator
from coachhud.i18n import translator as make_translator
from coachhud.memory import FactError, MemoryStore
from coachhud.memory.correction import (
    CorrectionError,
    correct_advice,
    reject_advice,
)
from coachhud.picker.dialog import PreviewView, WindowPicker
from coachhud.pipeline.availability import (
    MCP,
    MEMORY,
    NEEDS_SETUP,
    SEARCH,
    ToolState,
    resolve_tools,
)
from coachhud.prompts import MODE_COACH
from coachhud.theme import resolve_theme
from coachhud.triggers import (
    OFF,
    PAUSE_BUDGET,
    PAUSE_FULLSCREEN,
    PAUSE_MODEL_UNLOADED,
    PAUSE_NEEDS_SETUP,
    PAUSE_PROVIDER,
    PAUSE_SAFE_MODE,
    PAUSE_TARGET_LOST,
    PAUSE_USER,
    PAUSED,
    RUNNING,
    STOPPED,
    TriggerController,
)
from coachhud.ui.flow_layout import button_row
from coachhud.ui.form import ChannelList, ProfileCoachForm, ProfileVoiceForm, SettingsForm
from coachhud.ui.history_panel import HistoryPanel
from coachhud.ui.learned_panel import LearnedPanel
from coachhud.ui.local_model_page import LocalModelPage
from coachhud.ui.log_panel import LogPanel
from coachhud.ui.mcp_settings import MCPSettings
from coachhud.ui.memory_settings import MemoryBrowser, MemorySettings
from coachhud.ui.probe_allowlist import ProbeSettings
from coachhud.ui.profiles_page import ProfilesPage
from coachhud.ui.prompt_editor import PromptEditor
from coachhud.ui.provider_settings import MANAGED_PROVIDER, ProviderSettings
from coachhud.ui.redaction_editor import RedactionEditor
from coachhud.ui.search_settings import SearchSettings
from coachhud.ui.sections import SECTION_KEYS
from coachhud.ui.settings_dialog import SettingsDialog
from coachhud.ui.theme_editor import ThemeEditor
from coachhud.ui.voice_settings import VoiceSettings

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QThread, QTimer, Signal
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QHBoxLayout,
        QInputDialog,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the main window needs PySide6; install the runtime dependencies") from exc

#: The settings sections, in navigation order. Kept under the historical name so a
#: caller that only wanted "what is configurable" does not have to know about the dialog.
TAB_KEYS: tuple[str, ...] = SECTION_KEYS

STATE_REFRESH_MS = 2000
SPEECH_REFRESH_MS = 500
#: A memory write is a one-shot event, not a state: the pill says it was stored and
#: hides itself after this long. No fade, so reduced motion needs no special case.
MEMORY_INDICATOR_MS = 6000

Asker = Callable[..., Any]
StateProvider = Callable[[], Target | None]
FrameProvider = Callable[[Target], Frame | None]
PickerFactory = Callable[[], Any]
#: How the window answers an ``ask``-policy tool call: the tool's name and the arguments
#: it wants, and whether this one call may run.
ToolApprover = Callable[[str, Mapping[str, Any]], bool]

#: How long the ask thread waits for the player to answer the approval dialog. A player
#: who walks away is not an approval: the call is refused and the answer says so.
APPROVAL_TIMEOUT_S = 120.0


class ToolApprovalRequest:
    """One tool call waiting for the player's answer, handed to the interface thread."""

    def __init__(self, tool: str, arguments: Mapping[str, Any] | None = None) -> None:
        self.tool = tool
        self.arguments = dict(arguments or {})
        self.granted = False
        self.done = threading.Event()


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
    """The daily window: the source, the answer, the question box and the log."""

    #: A triggered ask finishes on the trigger thread, so its outcome is posted here:
    #: the answer widgets belong to the interface thread and nowhere else.
    triggered_answered = Signal(object)
    triggered_failed = Signal(str)
    #: The stop accelerator fires on the hotkey pump thread; the voice belongs to the
    #: interface thread, so the click is posted here instead of cutting audio in place.
    stop_voice_requested = Signal()
    #: An ``ask``-policy tool ran on the ask thread; the dialog belongs to the interface
    #: thread, so the request is posted here and the ask thread waits for the answer.
    tool_approval_requested = Signal(object)

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        asker: Asker | None = None,
        canceller: Callable[[], Any] | None = None,
        window_state: StateProvider | None = None,
        frame_provider: FrameProvider | None = None,
        picker_factory: PickerFactory | None = None,
        memory_store_factory: Callable[[], MemoryStore] | None = None,
        history_store_factory: Callable[[], HistoryStore] | None = None,
        fact_store_factory: Callable[[], Any] | None = None,
        model_manager_factory: Callable[[], Any] | None = None,
        binary_manager_factory: Callable[[], Any] | None = None,
        server_manager_factory: Callable[[], Any] | None = None,
        delivery: Any = None,
        hotkey_backend: Any = None,
        stop_hotkey_backend: Any = None,
        trigger_threaded: bool = True,
        trigger_clock: Callable[[], float] | None = None,
        coach_probe: Callable[[], Any] | None = None,
        path: str | Path | None = None,
        confirm: Callable[[str, str], bool] | None = None,
        tool_approver: ToolApprover | None = None,
        provider_factory: Callable[[], Any] | None = None,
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
        self._history_store_factory = history_store_factory
        self._fact_store_factory = fact_store_factory
        self._model_manager_factory = model_manager_factory
        self._binary_manager_factory = binary_manager_factory
        self._server_manager_factory = server_manager_factory
        self._thread: AskThread | None = None
        # Set by the stop control and consumed by the failure path, so a cancellation is
        # reported as what it is instead of as an error the player did not cause.
        self._cancel_requested = False
        self._canceller = canceller
        self._pipeline: Any = None
        # The triggers own the optional accelerator and the continuous timer; the window
        # owns them, so closing the window is what ends a running timer and releases a
        # bound accelerator.
        self.trigger: TriggerController | None = None
        self._trigger_backend = hotkey_backend
        self._stop_trigger_backend = stop_hotkey_backend
        self._trigger_threaded = trigger_threaded
        self._trigger_clock = trigger_clock or time.monotonic
        self._trigger_toggles: dict[str, bool] = {}
        # The last file mtime that failed to load, so one broken edit on disk is
        # reported once instead of on every state tick.
        self._reload_failed_mtime: int | None = None
        # The coaching policy reads one frame per tick. Production points this at the real
        # pipeline; a test injects a scripted frame so the loop is driven without a display.
        self._coach_probe = coach_probe
        # The bundled server has exactly one owner: the page that starts it, the ask that
        # uses it and the idle timer that stops it must all see the same manager.
        self._local: Any = None
        # The window owns the delivery router so the stop button silences the very voice
        # the pipeline speaks through: two routers would be two speakers, and stopping one
        # would leave the other talking.
        self._delivery = delivery or DeliveryRouter(self.config)
        # One confirmation rule for a destructive or fair-play-relevant choice: the delete
        # of a profile and the switch to an online one ask the same question, and a test
        # injects the answer instead of clicking a modal.
        self._confirm = confirm or self._ask_confirm
        # A tool set to ``ask`` is refused unless the player says yes, and the question is a
        # dialog: the answer is the boundary a test or the walkthrough provides, so the flow
        # is driven without a modal waiting on a human.
        self._tool_approver = tool_approver
        self.approval_timeout_s = APPROVAL_TIMEOUT_S
        # The provider is a process boundary too: the walkthrough and the tests hand over a
        # scripted one instead of reaching the network. Production leaves this None and the
        # pipeline resolves the configured provider.
        self._provider_override = provider_factory
        # Export and import are two file dialogs and nothing else: the choosers are the
        # boundary a test or the walkthrough answers, so the flow is driven through the
        # buttons without a modal on screen.
        self._export_chooser: Callable[[str, str, str], str | None] | None = None
        self._import_chooser: Callable[[str, str, str], str | None] | None = None
        self._editors: list[Any] = []
        # The learned facts have one owner too: the correction written from the history
        # panel and the list on the coaching screen must read the same rows.
        self._fact_store: Any = None
        self._tool_states: dict[str, ToolState] | None = None
        self._sheet = ""
        self._log = applog.logger(__name__)

        self.setObjectName("appRoot")
        self.setWindowTitle(self.translator.text("app.title"))
        self.resize(1260, 860)
        self.setMinimumSize(980, 620)

        # Paint the configured theme before the screens are built: a fresh window must open
        # on coachhud-dark, and every page must be measured with the same styling it will
        # have on screen instead of being laid out unstyled and resized after the fact.
        from coachhud.theme import DEFAULT_THEME_ID, resolve_theme
        from coachhud.ui.styling import stylesheet

        initial, _ = resolve_theme(str(self.config.get("app.theme", "") or DEFAULT_THEME_ID))
        self._sheet = stylesheet(initial)
        self.setStyleSheet(self._sheet)

        # The screens first: the source card paints itself with the theme the editor holds.
        self._build_pages()
        self.settings_dialog = SettingsDialog(
            self._pages,
            self.translator,
            on_save=self.save,
            parent=self,
        )
        self.settings_dialog.sectionChanged.connect(self._on_section_changed)
        self.tabs = self.settings_dialog.nav  # the historical name, same object

        self.log_panel = LogPanel(self.translator, parent=self)
        self.log_panel.setVisible(False)

        # The answers are already on disk: this is the window on that file. It reads the
        # store only when it is opened or refreshed, so a closed panel costs nothing.
        self.history_panel = HistoryPanel(
            self.translator,
            store_factory=self.history_store,
            facts_factory=self.fact_store,
            parent=self,
        )
        self.history_panel.setVisible(False)
        # A correction is a fact the player can see immediately: the learned list on the
        # coaching screen refreshes without a save or a restart.
        self.history_panel.corrected.connect(self._on_correction)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_topbar())
        body = self._build_body()
        body_scroll = QScrollArea(self)
        body_scroll.setObjectName("mainBodyScroll")
        body_scroll.setWidgetResizable(True)
        body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_scroll.setWidget(body)
        self.body_scroll = body_scroll
        layout.addWidget(body_scroll, 1)
        layout.addWidget(self.history_panel, 0)
        layout.addWidget(self.log_panel, 0)
        layout.addWidget(self._build_footer())

        # The ask switches are built above; the trigger thread reads a snapshot of them,
        # never the widgets, because a widget belongs to this thread only.
        self._remember_toggles()
        for box in (self.toggle_search, self.toggle_memory, self.toggle_tools):
            box.toggled.connect(self._remember_toggles)
        self.triggered_answered.connect(self._on_answered)
        self.triggered_failed.connect(self._on_failed)
        self.stop_voice_requested.connect(self.stop_speaking)
        self.tool_approval_requested.connect(self._on_tool_approval_requested)
        self._build_triggers()

        self._timer = QTimer(self)
        self._timer.setInterval(STATE_REFRESH_MS)
        self._timer.timeout.connect(self.refresh_state)
        self._timer.start()
        # Speech ends on its own, so its indicator needs a faster clock than the window
        # state: half a second is short enough to feel like a state and long enough that
        # polling an event flag costs nothing.
        self._speech_timer = QTimer(self)
        self._speech_timer.setInterval(SPEECH_REFRESH_MS)
        self._speech_timer.timeout.connect(self.refresh_speech)
        self._speech_timer.start()
        # The memory pill is a one-shot: it hides itself, so the write is announced
        # without pinning a line on screen for the rest of the session.
        self._memory_indicator_timer = QTimer(self)
        self._memory_indicator_timer.setSingleShot(True)
        self._memory_indicator_timer.timeout.connect(self._hide_memory_indicator)
        self._memory_state = "idle"
        self.refresh_profiles()
        self.refresh_state()
        self._refresh_safe_mode_note()
        # The window is built before the theme editor has read the configuration, so paint
        # the configured theme once here: a fresh window must open on coachhud-dark instead
        # of an unstyled default until the user picks a theme.
        self.repaint_theme()
        self._log.info("window ready")

    # ------------------------------------------------------------------ top bar
    def _badge(self, parent: QWidget, text: str) -> QLabel:
        label = QLabel(text, parent)
        label.setProperty("role", "badge")
        return label

    def _build_topbar(self) -> QWidget:
        bar = QFrame(self)
        bar.setObjectName("topbar")
        # Two rows: the brand and the window buttons on top, the state badges below.
        # One row squeezed every badge below its text as soon as the window reached
        # its minimum width.
        stack = QVBoxLayout(bar)
        stack.setContentsMargins(20, 10, 20, 10)
        stack.setSpacing(6)
        layout = QHBoxLayout()
        layout.setSpacing(14)

        self.brand_mark = QLabel(self.translator.text("app.mark"), bar)
        self.brand_mark.setObjectName("brandMark")
        self.title_label = QLabel(self.translator.text("app.title"), bar)
        self.title_label.setObjectName("brandTitle")
        self.subtitle_label = QLabel(self.translator.text("app.tagline"), bar)
        self.subtitle_label.setObjectName("brandTagline")

        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)

        self.badge_window = self._badge(bar, "")
        self.badge_model = self._badge(bar, "")
        self.badge_search = self._badge(bar, "")
        self.badge_memory = self._badge(bar, "")
        self.badge_tools = self._badge(bar, "")

        badges = QHBoxLayout()
        badges.setSpacing(6)
        for badge in (
            self.badge_window,
            self.badge_model,
            self.badge_search,
            self.badge_memory,
            self.badge_tools,
        ):
            badge.setToolTip(self.translator.text("badge.hint"))
            badges.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.settings_button = QPushButton(self.translator.text("settings.button"), bar)
        self.settings_button.setProperty("variant", "ghost")
        self.settings_button.clicked.connect(lambda: self.open_settings())
        self.history_button = QPushButton(self.translator.text("history.title"), bar)
        self.history_button.setObjectName("historyButton")
        self.history_button.setProperty("variant", "ghost")
        self.history_button.setCheckable(True)
        self.history_button.setToolTip(self.translator.text("history.hint"))
        self.history_button.toggled.connect(self.toggle_history)
        self.log_button = QPushButton(self.translator.text("log.title"), bar)
        self.log_button.setProperty("variant", "ghost")
        self.log_button.setCheckable(True)
        self.log_button.setToolTip(self.translator.text("log.hint"))
        self.log_button.toggled.connect(self.toggle_log)

        layout.addWidget(self.brand_mark)
        layout.addLayout(titles)
        layout.addStretch(1)
        layout.addWidget(self.settings_button)
        layout.addWidget(self.history_button)
        layout.addWidget(self.log_button)
        badges.addStretch(1)
        stack.addLayout(layout)
        stack.addLayout(badges)
        return bar

    # --------------------------------------------------------------------- body
    def _build_body(self) -> QWidget:
        body = QWidget(self)
        layout = QHBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 12)
        layout.setSpacing(16)
        layout.addWidget(self._build_source_card(), 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._build_answer_area(), 1)
        return body

    def _build_source_card(self) -> QWidget:
        card = QFrame(self)
        card.setObjectName("card")
        card.setMinimumWidth(320)
        card.setMaximumWidth(360)
        self._source_card = card

        heading = QLabel(self.translator.text("home.window"), card)
        heading.setObjectName("cardTitle")
        hint = QLabel(self.translator.text("home.attach_hint"), card)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)

        self.preview = PreviewView(
            card, theme=self.theme_editor.theme(), translator=self.translator
        )
        self.preview.setMinimumSize(280, 158)
        self.preview.setMaximumHeight(220)
        self.preview.setAccessibleName(self.translator.text("window.frame"))

        self.state = QLabel(card)
        self.state.setWordWrap(True)
        self.state.setProperty("role", "strong")
        self.model_summary = QLabel(card)
        self.model_summary.setProperty("role", "muted")
        self.model_summary.setWordWrap(True)

        self.change_button = QPushButton(self.translator.text("home.change_window"), card)
        self.change_button.setProperty("variant", "primary")
        self.change_button.clicked.connect(lambda: self.choose_window())
        self.detach_button = QPushButton(self.translator.text("capture.clear"), card)
        self.detach_button.setProperty("variant", "ghost")
        self.detach_button.clicked.connect(lambda: self.detach_window())
        actions = button_row(self.change_button, self.detach_button, spacing=8)

        self.capture_status = QLabel(card)
        self.capture_status.setWordWrap(True)
        self.capture_status.setProperty("role", "muted")

        divider = QFrame(card)
        divider.setObjectName("divider")

        self.probe_button = QPushButton(self.translator.text("capture.probe"), card)
        self.probe_button.setProperty("variant", "ghost")
        self.probe_button.setToolTip(self.translator.text("capture.probe_hint"))
        self.probe_button.clicked.connect(self.probe_capture)

        self.online_warning = QLabel(card)
        self.online_warning.setWordWrap(True)
        self.online_warning.setProperty("role", "warning")
        self._refresh_online_warning()

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(9)
        layout.addWidget(heading)
        layout.addWidget(hint)
        layout.addWidget(self.preview)
        layout.addWidget(self.state)
        layout.addWidget(self.model_summary)
        layout.addWidget(actions)
        layout.addWidget(divider)
        layout.addWidget(self.probe_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.capture_status)
        layout.addWidget(self.online_warning)
        layout.addStretch(1)
        return card

    def _build_answer_area(self) -> QWidget:
        area = QWidget(self)
        layout = QVBoxLayout(area)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        answer_card = QFrame(area)
        answer_card.setObjectName("card")
        heading = QLabel(self.translator.text("home.answer"), answer_card)
        heading.setObjectName("cardTitle")
        self.copy_button = QPushButton(self.translator.text("shell.copy"), answer_card)
        self.copy_button.setProperty("variant", "ghost")
        self.copy_button.clicked.connect(self.copy_answer)
        # The voice is the low-vision path, so it gets a control and a state, not just a
        # setting: the pill says it is speaking, the button stops this answer at once.
        # A memory write is the one privacy event a user must be able to see: the
        # pill says "recording" while the store is called and "remembered" (or why
        # not) for a moment after, driven by the same outcome the answer carries.
        self.memory_state = QLabel(answer_card)
        self.memory_state.setObjectName("memoryState")
        self.memory_state.setProperty("role", "pill")
        self.memory_state.setProperty("state", "ok")
        self.memory_state.setVisible(False)
        self.speech_state = QLabel(answer_card)
        self.speech_state.setObjectName("speechState")
        self.speech_state.setProperty("role", "pill")
        self.speech_state.setProperty("state", "ok")
        self.speech_state.setText(self.translator.text("voice.speaking"))
        self.speech_state.setVisible(False)
        self.stop_speaking_button = QPushButton(self.translator.text("voice.stop"), answer_card)
        self.stop_speaking_button.setObjectName("stopSpeaking")
        self.stop_speaking_button.setProperty("variant", "ghost")
        self.stop_speaking_button.setToolTip(self.translator.text("voice.stop_hint"))
        self.stop_speaking_button.setEnabled(False)
        self.stop_speaking_button.setAccessibleName(self.translator.text("voice.stop"))
        self.stop_speaking_button.clicked.connect(self.stop_speaking)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(heading)
        head.addStretch(1)
        head.addWidget(self.memory_state)
        head.addWidget(self.speech_state)
        head.addWidget(self.stop_speaking_button)
        head.addWidget(self.copy_button)

        self.answer = QPlainTextEdit(answer_card)
        self.answer.setObjectName("answer")
        self.answer.setReadOnly(True)
        self.answer.setMinimumHeight(220)
        self.answer.setPlaceholderText(self.translator.text("ask.empty"))
        self.answer.setAccessibleName(self.translator.text("home.answer"))

        self.ask_status = QLabel(answer_card)
        self.ask_status.setWordWrap(True)
        self.ask_status.setProperty("role", "muted")

        # The way to correct the coach: one sentence it must not forget ("those four
        # minions are mine"). It is stored for this game, so every later session knows.
        self.teach_input = QLineEdit(answer_card)
        self.teach_input.setObjectName("teachInput")
        self.teach_input.setPlaceholderText(self.translator.text("memory.teach_placeholder"))
        self.teach_input.setAccessibleName(self.translator.text("memory.teach"))
        self.teach_input.returnPressed.connect(lambda: self.teach_coach())
        self.teach_button = QPushButton(self.translator.text("memory.teach"), answer_card)
        self.teach_button.setProperty("variant", "ghost")
        self.teach_button.clicked.connect(lambda: self.teach_coach())
        teach_row = QHBoxLayout()
        teach_row.setSpacing(8)
        teach_row.addWidget(self.teach_input, 1)
        teach_row.addWidget(self.teach_button)
        self.teach_status = QLabel(answer_card)
        self.teach_status.setObjectName("teachStatus")
        self.teach_status.setWordWrap(True)
        self.teach_status.setProperty("role", "muted")

        body = QVBoxLayout(answer_card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(9)
        body.addLayout(head)
        body.addWidget(self.answer, 1)
        body.addLayout(teach_row)
        body.addWidget(self.teach_status)
        body.addWidget(self.ask_status)

        # The coach is the product, so it owns a control on the first screen: a line
        # that says what it is doing and the one button that silences it.
        coach_bar = QFrame(area)
        coach_bar.setObjectName("coachBar")
        self.coach_state = QLabel(coach_bar)
        self.coach_state.setObjectName("coachState")
        self.coach_state.setWordWrap(True)
        self.coach_state.setProperty("role", "strong")
        self.coach_button = QPushButton(coach_bar)
        self.coach_button.setObjectName("coachButton")
        # The coach switch is the main capability, not a secondary action: it reads as the
        # primary control on the first screen so it can be found and toggled immediately.
        self.coach_button.setProperty("variant", "primary")
        self.coach_button.clicked.connect(self.toggle_continuous)
        coach_layout = QHBoxLayout(coach_bar)
        coach_layout.setContentsMargins(14, 8, 14, 8)
        coach_layout.setSpacing(10)
        coach_layout.addWidget(self.coach_state, 1)
        coach_layout.addWidget(self.coach_button)

        composer = QFrame(area)
        composer.setObjectName("composer")
        self.question = QLineEdit(composer)
        self.question.setObjectName("composerInput")
        self.question.setPlaceholderText(self.translator.text("ask.question_placeholder"))
        self.question.setClearButtonEnabled(True)
        self.question.setAccessibleName(self.translator.text("ask.question"))
        self.question.setMinimumHeight(40)
        self.question.returnPressed.connect(lambda: self.ask_now())
        self.ask_button = QPushButton(self.translator.text("ask.now"), composer)
        self.ask_button.setProperty("variant", "primary")
        self.ask_button.setMinimumHeight(40)
        self.ask_button.setDefault(True)
        self.ask_button.clicked.connect(lambda: self.ask_now())
        # The stop control is the other half of one request in flight: a slow generation,
        # a hanging provider or a tool round that is going nowhere must be interruptible,
        # from the keyboard and without killing the window.
        self.stop_button = QPushButton(self.translator.text("ask.stop"), composer)
        self.stop_button.setObjectName("stopAsk")
        self.stop_button.setProperty("variant", "ghost")
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setAccessibleName(self.translator.text("ask.stop"))
        self.stop_button.setToolTip(self.translator.text("ask.stop_hint"))
        self.stop_button.setVisible(False)
        self.stop_button.clicked.connect(lambda: self.cancel_ask())

        self.toggle_search = QCheckBox(self.translator.text("ask.search"), composer)
        self.toggle_memory = QCheckBox(self.translator.text("ask.memory"), composer)
        self.toggle_tools = QCheckBox(self.translator.text("ask.tools"), composer)
        for box, key in (
            (self.toggle_search, "search.enabled"),
            (self.toggle_memory, "memory.enabled"),
            (self.toggle_tools, "mcp.enabled"),
        ):
            box.setToolTip(self.translator.text("ask.toggle_hint", key=key))
        # Search and memory are on out of the box: the switches have to say so, or the
        # default would be silently overruled by an unchecked box on every ask.
        self.sync_toggles()

        toggles = QHBoxLayout()
        toggles.setSpacing(16)
        toggles.addWidget(QLabel(self.translator.text("home.toggles"), composer))
        toggles.addWidget(self.toggle_search)
        toggles.addWidget(self.toggle_memory)
        toggles.addWidget(self.toggle_tools)
        toggles.addStretch(1)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.question, 1)
        row.addWidget(self.ask_button)
        row.addWidget(self.stop_button)

        # Correcting what the coach just said is the player's other input, and it happens
        # here because the overlay never takes a click: "those minions are mine" plus one
        # button, bound to the newest advisory, is the whole flow. Anything older is in the
        # history panel, which asks the same question and writes the same fact.
        self.correction_label = QLabel(self.translator.text("ask.correction_label"), composer)
        self.correction_label.setProperty("role", "muted")
        self.correction_subject = QLineEdit(composer)
        self.correction_subject.setObjectName("correctionSubject")
        self.correction_subject.setPlaceholderText(self.translator.text("ask.correction_subject"))
        self.correction_subject.setClearButtonEnabled(True)
        self.correction_subject.setAccessibleName(self.translator.text("ask.correction_label"))
        self.correction_subject.setToolTip(self.translator.text("ask.correction_hint"))
        self.correction_buttons: dict[str, QPushButton] = {}
        correction_row = QHBoxLayout()
        correction_row.setSpacing(8)
        correction_row.addWidget(self.correction_label)
        correction_row.addWidget(self.correction_subject, 1)
        correction_actions = QHBoxLayout()
        correction_actions.setSpacing(8)
        for ownership, key in (
            ("mine", "history.correct_mine"),
            ("enemy", "history.correct_enemy"),
            ("neutral", "history.correct_neutral"),
            ("ignore", "history.correct_ignore"),
        ):
            button = QPushButton(self.translator.text(key), composer)
            button.setObjectName(f"correction{ownership.capitalize()}")
            button.setToolTip(self.translator.text("ask.correction_hint"))
            button.clicked.connect(
                lambda _checked=False, label=ownership: self.correct_last_advice(label)
            )
            self.correction_buttons[ownership] = button
            correction_actions.addWidget(button)
        correction_actions.addStretch(1)

        self.correction_status = QLabel(composer)
        self.correction_status.setObjectName("correctionStatus")
        self.correction_status.setProperty("role", "muted")
        self.correction_status.setWordWrap(True)

        composer_body = QVBoxLayout(composer)
        composer_body.setContentsMargins(14, 10, 14, 10)
        composer_body.setSpacing(6)
        composer_body.addLayout(row)
        composer_body.addLayout(toggles)
        composer_body.addLayout(correction_row)
        composer_body.addLayout(correction_actions)
        composer_body.addWidget(self.correction_status)

        layout.addWidget(answer_card, 1)
        layout.addWidget(coach_bar)
        layout.addWidget(composer)
        return area

    def _build_footer(self) -> QWidget:
        footer = QFrame(self)
        footer.setObjectName("onboardingFooter")
        self.status = QLabel(footer)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        # The profile switcher lives outside the settings dialog on purpose: changing game
        # is the one configuration change a player makes mid-session, and it must not
        # require finding a modal.
        self.profile_label = QLabel(self.translator.text("profiles.switcher"), footer)
        self.profile_label.setProperty("role", "muted")
        self.profile_combo = QComboBox(footer)
        self.profile_combo.setObjectName("profileCombo")
        self.profile_combo.setAccessibleName(self.translator.text("profiles.switcher"))
        self.profile_combo.setToolTip(self.translator.text("profiles.switcher_hint"))
        self.profile_combo.activated.connect(self._on_profile_chosen)
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(20, 8, 20, 8)
        layout.setSpacing(12)
        layout.addWidget(self.profile_label)
        layout.addWidget(self.profile_combo)
        layout.addWidget(self.status, 1)
        return footer

    # ---------------------------------------------------------------- profiles
    def refresh_profiles(self) -> tuple[object, ...]:
        """Show the configured profiles in the footer switcher and on the profiles page.

        The combo is rebuilt rather than edited, so a renamed or removed profile cannot leave
        a stale entry behind; the signal is blocked while it fills, because a rebuild is not
        a user choice.
        """
        rows = self.profiles_page.refresh(self.config.active_profile)
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for profile in rows:
            label = profile.label if profile.label != profile.name else profile.name
            self.profile_combo.addItem(f"{label}", profile.name)
            index = self.profile_combo.count() - 1
            self.profile_combo.setItemData(index, profile.describe(), Qt.ItemDataRole.ToolTipRole)
        active = self.profile_combo.findData(self.config.active_profile)
        if active >= 0:
            self.profile_combo.setCurrentIndex(active)
        self.profile_combo.blockSignals(False)
        return rows

    def move_profile_knowledge(self, old: str, new: str) -> int:
        """Move the memory and the learned facts to a renamed profile's new key.

        The game namespace is the profile id, so a rename is a new namespace: without
        this move the lessons the player taught would stay under the old key and never
        be read again. The move itself lives in :mod:`coachhud.memory.knowledge`, which
        the ``--profiles rename`` command calls too, so a rename has one route.
        """
        from coachhud.memory.knowledge import move_game

        factory = self._memory_store_factory
        return move_game(self.config, old, new, store_factory=factory)

    def switch_profile(self, name: str) -> str:
        """Make a profile active, persist it and re-apply the configuration to the window.

        Switching is a save, not a second way to write the file: the pages are collected
        first, so a name typed on the profiles page is not thrown away by the switch. An
        online profile asks for confirmation, because the flag is a fair-play choice and
        never a one-click accident.
        """
        try:
            wanted = profile_rules.find(self.config, name)
        except profile_rules.ProfileError as exc:
            self.status.setText(self.translator.text("save.failed", detail=str(exc)))
            return ""
        if wanted.name == self.config.active_profile:
            self.refresh_profiles()
            return wanted.name
        if wanted.online and not self._confirm(
            self.translator.text("profiles.confirm_online_title"),
            self.translator.text("profiles.confirm_online_body", name=wanted.name),
        ):
            self.refresh_profiles()
            self.status.setText(self.translator.text("profiles.switch_cancelled"))
            return ""
        try:
            self.apply_to_config()
            profile_rules.switch(self.config, wanted.name)
            # The cadence form is bound to the active profile: load the new profile's
            # overrides before save() collects the pages, or the stale unchecked rows of
            # the old profile would erase the new profile's layer.
            self.profile_coach_form.load_from_config(self.config)
            self.profile_voice_form.load_from_config(self.config)
        except (profile_rules.ProfileError, ConfigError) as exc:
            self.refresh_profiles()
            self.status.setText(self.translator.text("save.failed", detail=str(exc)))
            return ""
        if self.save() is None:
            self.refresh_profiles()
            return ""
        # The profile layer is read by the prompt and by the ask switches: the window shows
        # the new layer now, not after a restart.
        self.prompt_editor.load_from_config(self.config)
        self.prompt_editor.refresh()
        self.sync_toggles()
        self._refresh_online_warning()
        self._refresh_language_hint()
        self._refresh_voice_preview()
        self.refresh_profiles()
        self.status.setText(self.translator.text("profiles.switched", name=wanted.name))
        self._log.info("profile switched to %s", wanted.name)
        return wanted.name

    def _on_profile_chosen(self, _index: int) -> None:
        name = str(self.profile_combo.currentData() or "")
        if name:
            self.switch_profile(name)

    def approve_tool(self, tool: str, arguments: Mapping[str, Any] | None = None) -> bool:
        """Ask the player whether one ``ask``-policy tool call may run.

        The pipeline calls this from the ask thread, so the question is posted to the
        interface thread and this thread waits for the answer: the dialog must own the
        interface while it is up. A question nobody answers is a refusal — silence is not
        approval for code that changes things outside the window.
        """
        request = ToolApprovalRequest(tool, arguments)
        if QThread.currentThread() is self.thread():
            self._on_tool_approval_requested(request)
            return request.granted
        self.tool_approval_requested.emit(request)
        request.done.wait(self.approval_timeout_s)
        return request.granted

    def _on_tool_approval_requested(self, request: ToolApprovalRequest) -> None:
        """Show the approval dialog here, on the thread that owns the widgets."""
        try:
            if self._tool_approver is not None:
                request.granted = bool(self._tool_approver(request.tool, request.arguments))
            else:
                from coachhud.ui.tool_approval import ToolApprovalDialog

                request.granted = ToolApprovalDialog.ask(
                    request.tool, request.arguments, self, translator=self.translator
                )
        except Exception:  # a dialog that fails is a refusal, never a licence
            self._log.exception("the tool approval dialog failed; the call is refused")
            request.granted = False
        finally:
            request.done.set()

    def _ask_confirm(self, title: str, body: str) -> bool:  # pragma: no cover - a modal
        """Ask a yes/no question with the shipped button order and the safe default."""
        answer = QMessageBox.question(
            self,
            title,
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ----------------------------------------------------------------- settings
    def open_settings(self, section: str = "") -> SettingsDialog:
        """Show the settings dialog, optionally on one section."""
        if section:
            self.settings_dialog.open_section(section)
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        return self.settings_dialog

    def toggle_log(self, visible: bool | None = None) -> bool:
        """Show or hide the in-app log; return whether it is visible."""
        wanted = (not self.log_panel.isVisible()) if visible is None else bool(visible)
        self.log_panel.setVisible(wanted)
        self.log_button.setChecked(wanted)
        if wanted:
            self.log_panel.refresh()
        return wanted

    def history_store(self) -> HistoryStore:
        """Return the store the history panel reads, capped as the configuration says."""
        if self._history_store_factory is not None:
            return self._history_store_factory()
        return HistoryStore(max_entries=int(self.config.get("delivery.history_max_entries", 500)))

    def fact_store(self) -> Any:
        """Return the learned-fact store the history panel and the learned panel share.

        One object per window: the correction written from the history panel and the list
        shown on the coaching screen read the same in-memory rows, so a correction appears
        without a restart.
        """
        from coachhud.memory import FactStore

        if self._fact_store is None:
            self._fact_store = (
                self._fact_store_factory()
                if self._fact_store_factory is not None
                else FactStore(self.config)
            )
        return self._fact_store

    def toggle_history(self, visible: bool | None = None) -> bool:
        """Show or hide the stored answers; return whether they are visible."""
        wanted = (not self.history_panel.isVisible()) if visible is None else bool(visible)
        self.history_panel.setVisible(wanted)
        self.history_button.setChecked(wanted)
        if wanted:
            # The panel reads the file when it opens, so an answer written while it was
            # closed is there on the first look instead of on the second.
            self.history_panel.refresh()
        return wanted

    def copy_answer(self) -> str:
        """Put the answer on the clipboard; return the text that was copied."""
        text = self.answer.toPlainText()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self.status.setText(self.translator.text("shell.copied"))
        return text

    # ------------------------------------------------------------------- voice
    def speech_channel(self) -> Any:
        """Return the spoken channel the ask delivers through; never creates a speaker."""
        return self._delivery.existing("tts")

    def memory_write_state(self) -> str:
        """Return the indicator state: ``idle``, ``writing``, ``stored``, ``failed`` or ``off``."""
        return self._memory_state

    def show_memory_indicator(self, state: str, detail: str = "") -> None:
        """Announce a memory write; ``off``/``idle`` hides the pill.

        ``writing`` stays until the answer arrives, ``stored`` and ``failed`` hide
        themselves after :data:`MEMORY_INDICATOR_MS`. Nothing animates, so reduced
        motion needs no branch here.
        """
        self._memory_state = state or "idle"
        self._memory_indicator_timer.stop()
        if self._memory_state in {"idle", "off"}:
            self.memory_state.setVisible(False)
            self.memory_state.clear()
            self.memory_state.setToolTip("")
            return
        if self._memory_state == "writing":
            text = self.translator.text("memory.recording")
            style = "ok"
        elif self._memory_state == "stored":
            text = self.translator.text("memory.recorded")
            style = "ok"
        else:  # failed
            text = self.translator.text("memory.write_failed", detail=detail)
            style = "warn"
        self.memory_state.setText(text)
        self.memory_state.setProperty("state", style)
        self.memory_state.style().unpolish(self.memory_state)
        self.memory_state.style().polish(self.memory_state)
        self.memory_state.setToolTip(detail)
        self.memory_state.setVisible(True)
        if self._memory_state in {"stored", "failed"}:
            self._memory_indicator_timer.start(MEMORY_INDICATOR_MS)

    def _hide_memory_indicator(self) -> None:
        """Let the remembered/failed pill disappear; the tooltip keeps the reason."""
        self._memory_state = "idle"
        self.memory_state.setVisible(False)

    def _paint_memory_write(self, write: object) -> None:
        """Show the memory write an outcome carries, or hide the pill when memory was off."""
        state = str(getattr(write, "state", "off") or "off")
        if state == "stored":
            self.show_memory_indicator("stored", str(getattr(write, "collection", "") or ""))
        elif state == "failed":
            self.show_memory_indicator("failed", str(getattr(write, "reason", "") or ""))
        else:
            self.show_memory_indicator("off")

    def refresh_speech(self) -> bool:
        """Paint the speaking indicator from the channel state; return whether it speaks."""
        channel = self.speech_channel()
        speaking = bool(getattr(channel, "speaking", False))
        self.speech_state.setVisible(speaking)
        self.stop_speaking_button.setEnabled(speaking)
        return speaking

    def audition_voice(self, text: str) -> Any:
        """Read one sample sentence through the voice the answers speak with."""
        return self._delivery.channel("tts").say(text, self.config)

    def stop_speaking(self) -> bool:
        """Silence the answer being spoken now; the next answer speaks again."""
        channel = self.speech_channel()
        stop = getattr(channel, "stop_speaking", None)
        if callable(stop):
            stop()
        else:
            stop = getattr(channel, "hide", None)
            if callable(stop):
                stop()
        self.refresh_speech()
        self.status.setText(self.translator.text("voice.stopped"))
        return True

    # ------------------------------------------------------------------- pages
    def _build_pages(self) -> None:
        """Build every settings screen once; the dialog shows them and never copies them."""
        self.provider_settings = ProviderSettings(
            self.config, translator=self.translator, parent=self
        )
        # The picker and the limits form stay reachable under their old names: they
        # are the same objects the page owns, not a second copy of the state.
        self.provider_picker = self.provider_settings.picker
        self.provider_form = self.provider_settings.form
        self.provider_settings.changed.connect(self.refresh_config_preview)

        # The bundled model has its own screen: the provider card sends the user here.
        self.local_model_page = LocalModelPage(
            self.config,
            translator=self.translator,
            parent=self,
            model_manager_factory=self._model_manager_factory,
            binary_manager_factory=self._binary_manager_factory,
            server_manager_factory=self._page_server_factory(),
        )
        self.provider_settings.open_local.connect(lambda: self.open_settings("local_model"))
        self.local_model_page.changed.connect(self.refresh_config_preview)

        self.language_form = SettingsForm(
            self.config,
            section="app",
            only=("language", "answer_language"),
            translator=self.translator,
            parent=self,
        )
        # The answer language is a free field and the bundled engine is the default install,
        # so "a small local model answers this language less reliably" belongs here, where the
        # language is chosen — not in a promise of parity the engine cannot hold.
        self.language_hint = QLabel(self)
        self.language_hint.setWordWrap(True)
        self.language_hint.setProperty("role", "muted")
        # A profile can override the answer language on the Profiles screen, so the field
        # above can read one thing while the coach answers in another: the note says so.
        self.language_profile_note = QLabel(self)
        self.language_profile_note.setWordWrap(True)
        self.language_profile_note.setProperty("role", "muted")
        language_notes = QWidget(self)
        language_notes_layout = QVBoxLayout(language_notes)
        language_notes_layout.setContentsMargins(0, 0, 0, 0)
        language_notes_layout.setSpacing(6)
        language_notes_layout.addWidget(self.language_profile_note)
        language_notes_layout.addWidget(self.language_hint)
        self.language_form.changed.connect(self._refresh_language_hint)
        # The hint is about the pair (engine, language), so a provider choice moves it too.
        self.provider_settings.changed.connect(self._refresh_language_hint)
        self.provider_picker.provider_selected.connect(self._refresh_language_hint)
        self.local_model_page.changed.connect(self._refresh_language_hint)
        self._refresh_language_hint()
        language_page = self._wrapped(
            self.language_form,
            self.translator.text("settings.language_title"),
            note=language_notes,
        )

        self.capture_form = SettingsForm(
            self.config,
            section="capture",
            only=("backend", "max_width", "jpeg_quality"),
            translator=self.translator,
            parent=self,
        )
        # The Wayland screen source has no window geometry to read: the region is the crop
        # the user chose, so it belongs with the frame settings.
        self.capture_region_form = SettingsForm(
            self.config,
            section="capture",
            only=("region", "portal_timeout", "stream"),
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
        # The masks are drawn on the frame itself: the page needs the last frame, so the
        # editor is built with the other capture widgets and refreshed by refresh_state.
        self.redaction_editor = RedactionEditor(
            self.config,
            translator=self.translator,
            parent=self,
            theme=resolve_theme(str(self.config.get("app.theme", "") or ""))[0],
        )
        # The allowlist and the consent are the two saved settings the probe reads, so the
        # page that offers the probe is the page that shows them.
        self.probe_settings = ProbeSettings(
            self.config,
            translator=self.translator,
            parent=self,
        )
        self.probe_settings.consent_changed.connect(self.persist_probe_state)
        capture_page = self._build_capture_page()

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
        # The per-locale map is not a schema field a generic form can draw: it is a table of
        # locale = voice, and the screen also shows what the chain resolves to right now.
        # The audition speaks through the window's own channel, so the stop control above
        # the answer silences the sample exactly like an answer.
        self.voice_settings = VoiceSettings(
            self.config,
            translator=self.translator,
            speaker=self.audition_voice,
            parent=self,
        )
        # The per-profile voice layer sits beside the global controls: TTS is the
        # low-vision path, so the voice and rate a player needs are remembered per game.
        self.profile_voice_form = ProfileVoiceForm(
            self.config, translator=self.translator, parent=self
        )
        voice_page = self._build_voice_page()

        self.search_settings = SearchSettings(self.config, translator=self.translator, parent=self)
        self.memory_settings = MemorySettings(
            self.config,
            translator=self.translator,
            store_factory=self._memory_store_factory or (lambda: MemoryStore(self.config)),
            parent=self,
        )
        self.memory_browser = MemoryBrowser(
            store_factory=self._memory_store_factory or (lambda: MemoryStore(self.config)),
            translator=self.translator,
            parent=self,
        )
        # The MCP page tests a connection and loads a tool matrix, and both need a manager.
        # It is handed the pipeline's own, lazily: one session per server for the screen and
        # the answer alike, and nothing spawned by a dialog that was only opened.
        self.mcp_settings = MCPSettings(
            self.config,
            manager_factory=lambda: self._pipeline_for().mcp,
            translator=self.translator,
            parent=self,
        )

        # The profile is the first thing a player changes between games: the list is a page
        # in the dialog, and the same switcher sits in the footer so it stays reachable while
        # the window is behind a game.
        self.profiles_page = ProfilesPage(
            self.config, translator=self.translator, confirm=self._confirm, parent=self
        )
        self.profiles_page.changed.connect(self.refresh_config_preview)
        self.profiles_page.changed.connect(self._refresh_language_hint)
        self.profiles_page.changed.connect(self._refresh_voice_preview)
        self.profiles_page.switchRequested.connect(self.switch_profile)
        self.profiles_page.renamed.connect(self.move_profile_knowledge)

        self.prompt_editor = PromptEditor(
            self.config, translator=self.translator, path=self.path, parent=self
        )

        self.triggers_form = SettingsForm(
            self.config, section="coach", translator=self.translator, parent=self
        )
        # What the coach learns belongs to the coaching screen: it is part of how the coach
        # works, not a separate subsystem the player has to go looking for.
        self.learning_form = SettingsForm(
            self.config, section="coach.learning", translator=self.translator, parent=self
        )
        # The per-profile cadence layer lives beside the global switches: same keys, scoped
        # to the game in use, because a puzzle and a shooter do not want the same pace.
        self.profile_coach_form = ProfileCoachForm(
            self.config, translator=self.translator, parent=self
        )
        triggers_page = QWidget(self)
        triggers_layout = QVBoxLayout(triggers_page)
        triggers_layout.setContentsMargins(14, 14, 14, 14)
        triggers_layout.addWidget(self.triggers_form)
        triggers_layout.addWidget(self.profile_coach_form)
        # The live state of the two optional triggers: what the accelerator is really
        # doing in this process, and the continuous run with its guards. The configured
        # values are above, in the form; these are what the application actually did.
        self.trigger_hotkey_state = QLabel(triggers_page)
        self.trigger_hotkey_state.setWordWrap(True)
        self.trigger_hotkey_state.setProperty("role", "muted")
        self.trigger_stop_hotkey_state = QLabel(triggers_page)
        self.trigger_stop_hotkey_state.setObjectName("stopHotkeyState")
        self.trigger_stop_hotkey_state.setWordWrap(True)
        self.trigger_stop_hotkey_state.setProperty("role", "muted")
        self.trigger_continuous_state = QLabel(triggers_page)
        self.trigger_continuous_state.setWordWrap(True)
        self.trigger_continuous_state.setProperty("role", "muted")
        self.trigger_continuous_button = QPushButton(
            self.translator.text("coach.start"), triggers_page
        )
        self.trigger_continuous_button.setProperty("variant", "primary")
        self.trigger_continuous_button.clicked.connect(self.toggle_continuous)
        triggers_layout.addWidget(self.trigger_hotkey_state)
        triggers_layout.addWidget(self.trigger_stop_hotkey_state)
        triggers_layout.addWidget(self.trigger_continuous_state)
        triggers_layout.addWidget(self.trigger_continuous_button)
        self.online_warning_page = QLabel(triggers_page)
        self.online_warning_page.setWordWrap(True)
        self.online_warning_page.setProperty("role", "warning")
        triggers_layout.addWidget(self.online_warning_page)
        # Muting the coach per channel is not switching the channel off: the player's own
        # questions keep using it, and the box that says so sits where the coach lives.
        self.coach_mute_list = ChannelList(
            self.config,
            translator=self.translator,
            path="delivery.coach_muted",
            title_key="channels.coach_muted_title",
            parent=triggers_page,
        )
        triggers_layout.addWidget(self.coach_mute_list)
        learning_title = QLabel(self.translator.text("coach.learning.title"), triggers_page)
        learning_title.setObjectName("cardTitle")
        triggers_layout.addWidget(learning_title)
        self.learning_form.setMaximumWidth(640)
        triggers_layout.addWidget(self.learning_form)
        # What was actually learned, next to the switches: a fact the player cannot see is
        # a fact they cannot correct, and the correction is what makes the coach useful.
        self.learned_panel = LearnedPanel(
            self.translator, store_factory=self.fact_store, parent=triggers_page
        )
        triggers_layout.addWidget(self.learned_panel)
        triggers_layout.addStretch(1)

        self.theme_editor = ThemeEditor(self.config, translator=self.translator, parent=self)
        # Picking a theme is supposed to be visible: the sheet is repainted from the tokens
        # the editor shows, before anything is saved, so "use this theme" needs no restart.
        self.theme_editor.changed.connect(self.repaint_theme)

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
        # Theme, interface language and answer language have their own screens; a second
        # widget bound to the same key would overwrite the user's edit on Save.
        self.app_form = SettingsForm(
            self.config,
            section="app",
            skip=("theme", "language", "answer_language"),
            translator=self.translator,
            parent=self,
        )
        advanced_page = self._build_advanced_page()

        # The Memory page is two screens in one: the switches above, and what was actually
        # stored below. The browser reads its store only when the page is opened, so a
        # window that is never asked about memory never touches the database.
        memory_page = QWidget(self)
        memory_layout = QVBoxLayout(memory_page)
        memory_layout.setContentsMargins(0, 0, 0, 0)
        memory_layout.addWidget(self.memory_settings)
        memory_layout.addWidget(self.memory_browser, 1)

        self._pages: dict[str, QWidget] = {
            "profiles": self.profiles_page,
            "language": language_page,
            "provider": self.provider_settings,
            "local_model": self.local_model_page,
            "capture": capture_page,
            "overlay": self._wrapped(self.overlay_form, self.translator.text("page.overlay")),
            "popup": self._wrapped(self.popup_form, self.translator.text("page.popup")),
            "voice": voice_page,
            "search": self._wrapped(self.search_settings, self.translator.text("tab.search")),
            "memory": memory_page,
            "mcp": self.mcp_settings,
            "prompt": self.prompt_editor,
            "coach": self._scrollable(triggers_page),
            "theme": self.theme_editor,
            "advanced": advanced_page,
        }

        self._editors = [
            self.profiles_page,
            self.language_form,
            self.provider_settings,
            # After the provider page, so the model the local page selected is the one
            # that survives a save instead of being cleared by the catalog preset.
            self.local_model_page,
            self.capture_form,
            self.capture_region_form,
            self.capture_identity_form,
            self.redaction_editor,
            self.probe_settings,
            self.overlay_form,
            self.popup_form,
            self.voice_form,
            self.voice_settings,
            self.profile_voice_form,
            self.search_settings,
            self.memory_settings,
            self.triggers_form,
            self.profile_coach_form,
            self.learning_form,
            self.theme_editor,
            self.channel_list,
            self.coach_mute_list,
            self.history_form,
            self.clipboard_form,
            self.pipeline_form,
            self.app_form,
        ]
        self.refresh_config_preview()

    def _build_capture_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        attach_card = QFrame(page)
        attach_card.setObjectName("card")
        attach_title = QLabel(self.translator.text("capture.title"), attach_card)
        attach_title.setObjectName("cardTitle")
        attach_hint = QLabel(self.translator.text("capture.hint"), attach_card)
        attach_hint.setWordWrap(True)
        attach_hint.setProperty("role", "muted")
        self.choose_button = QPushButton(self.translator.text("capture.choose"), attach_card)
        self.choose_button.setProperty("variant", "primary")
        self.choose_button.clicked.connect(self.choose_window)
        self.detach_button_page = QPushButton(self.translator.text("capture.clear"), attach_card)
        self.detach_button_page.clicked.connect(lambda: self.detach_window())
        self.probe_button_page = QPushButton(self.translator.text("capture.probe"), attach_card)
        self.probe_button_page.setToolTip(self.translator.text("capture.probe_hint"))
        self.probe_button_page.clicked.connect(self.probe_capture)
        attach_actions = QHBoxLayout()
        attach_actions.addWidget(self.choose_button)
        attach_actions.addWidget(self.detach_button_page)
        attach_actions.addWidget(self.probe_button_page)
        attach_actions.addStretch(1)
        attach_body = QVBoxLayout(attach_card)
        attach_body.setContentsMargins(16, 14, 16, 14)
        attach_body.setSpacing(8)
        attach_body.addWidget(attach_title)
        attach_body.addWidget(attach_hint)
        attach_body.addLayout(attach_actions)
        probe_title = QLabel(self.translator.text("capture.probe_allowlist"), attach_card)
        probe_title.setProperty("role", "muted")
        probe_hint = QLabel(self.translator.text("capture.probe_allowlist_hint"), attach_card)
        probe_hint.setWordWrap(True)
        probe_hint.setProperty("role", "muted")
        attach_body.addWidget(probe_title)
        attach_body.addWidget(probe_hint)
        self.probe_settings.setMaximumWidth(640)
        attach_body.addWidget(self.probe_settings)

        quality_card = QFrame(page)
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

        redaction_card = QFrame(page)
        redaction_card.setObjectName("card")
        redaction_title = QLabel(self.translator.text("capture.redaction_title"), redaction_card)
        redaction_title.setObjectName("cardTitle")
        redaction_hint = QLabel(self.translator.text("capture.redaction_hint"), redaction_card)
        redaction_hint.setWordWrap(True)
        redaction_hint.setProperty("role", "muted")
        redaction_body = QVBoxLayout(redaction_card)
        redaction_body.setContentsMargins(16, 14, 16, 14)
        redaction_body.setSpacing(8)
        redaction_body.addWidget(redaction_title)
        redaction_body.addWidget(redaction_hint)
        redaction_body.addWidget(self.redaction_editor)

        identity_card = QFrame(page)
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

        layout.addWidget(attach_card)
        layout.addWidget(quality_card)
        layout.addWidget(redaction_card)
        layout.addWidget(identity_card)
        layout.addStretch(1)
        return self._scrollable(page)

    def _build_voice_page(self) -> QWidget:
        """The voice screen: the switches, then the map that decides who reads what."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self._card(self.translator.text("page.voice"), self.voice_form))
        layout.addWidget(self._card(self.translator.text("voice.map"), self.voice_settings))
        layout.addWidget(
            self._card(self.translator.text("profiles.tts.title"), self.profile_voice_form)
        )
        layout.addStretch(1)
        return self._scrollable(page)

    def _card(self, title: str, body: QWidget) -> QWidget:
        """Put one widget on a titled card, the shape every settings page uses."""
        card = QFrame(self)
        card.setObjectName("card")
        heading = QLabel(title, card)
        heading.setObjectName("cardTitle")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        layout.addWidget(heading)
        body.setMaximumWidth(700)
        layout.addWidget(body)
        return card

    def _build_advanced_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self.channel_list)
        layout.addWidget(self.history_form)
        layout.addWidget(self.clipboard_form)
        layout.addWidget(self.pipeline_form)
        layout.addWidget(self.app_form)
        layout.addWidget(
            self._card(
                self.translator.text("advanced.transfer_title"), self._build_transfer_box(page)
            )
        )
        self.config_preview = QPlainTextEdit(page)
        self.config_preview.setObjectName("mono")
        self.config_preview.setReadOnly(True)
        self.config_preview.setMaximumHeight(200)
        self.refresh_config_button = QPushButton(self.translator.text("advanced.refresh"), page)
        self.refresh_config_button.clicked.connect(self.refresh_config_preview)
        layout.addWidget(QLabel(self.translator.text("advanced.config"), page))
        layout.addWidget(self.config_preview)
        layout.addWidget(self.refresh_config_button)
        layout.addStretch(1)
        return self._scrollable(page)

    def _build_transfer_box(self, parent: QWidget) -> QWidget:
        """The three recovery paths, as buttons a user can reach without a file manager."""
        box = QWidget(parent)
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        lead = QLabel(self.translator.text("advanced.transfer_lead"), box)
        lead.setProperty("role", "muted")
        lead.setWordWrap(True)
        column.addWidget(lead)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.export_config_button = QPushButton(self.translator.text("advanced.export"), box)
        self.export_config_button.setObjectName("exportConfigButton")
        self.export_config_button.clicked.connect(self.export_config_clicked)
        self.import_config_button = QPushButton(self.translator.text("advanced.import"), box)
        self.import_config_button.setObjectName("importConfigButton")
        self.import_config_button.clicked.connect(self.import_config_clicked)
        self.reset_config_button = QPushButton(self.translator.text("advanced.reset"), box)
        self.reset_config_button.setObjectName("resetConfigButton")
        self.reset_config_button.clicked.connect(self.reset_config_clicked)
        for button in (
            self.export_config_button,
            self.import_config_button,
            self.reset_config_button,
        ):
            # Keyboard first: the three of them are the recovery path when the app no
            # longer behaves, so none of them may need a pointer.
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            row.addWidget(button)
        row.addStretch(1)
        column.addLayout(row)

        self.transfer_status = QLabel("", box)
        self.transfer_status.setObjectName("transferStatus")
        self.transfer_status.setWordWrap(True)
        column.addWidget(self.transfer_status)

        self.safe_mode_note = QLabel("", box)
        self.safe_mode_note.setObjectName("safeModeNote")
        self.safe_mode_note.setWordWrap(True)
        self.safe_mode_note.setVisible(False)
        column.addWidget(self.safe_mode_note)
        return box

    def _on_section_changed(self, key: str) -> None:
        """Load what was stored the moment its page is opened, not before."""
        if key == "memory":
            self.memory_browser.refresh()
        elif key == "coach":
            self.learned_panel.refresh()

    def last_advice_record(self) -> dict[str, Any] | None:
        """Return the newest advisory the coach pushed, or None when it has not spoken.

        The ask box corrects what is on screen now — the advice the player is reacting to —
        so it binds to the newest ``coach`` record and never to an answer the player asked
        for. Everything older stays in the history panel, where a row can be chosen.
        """
        try:
            records = self.history_store().entries()
        except (OSError, ValueError) as exc:
            self._log.warning("the history could not be read for a correction: %s", exc)
            return None
        for record in records:
            if str(record.get("mode") or "") != MODE_COACH:
                continue
            if str(record.get("answer") or "").strip():
                return record
        return None

    def correct_last_advice(self, ownership: str) -> str:
        """Store the player's sentence as a fact about the newest advisory.

        The subject is what the player typed; ``ignore`` marks the advisory itself wrong
        instead of labelling its entities. Returns the sentence shown, so a walkthrough can
        assert on what the player reads.
        """
        text = self.translator.text
        record = self.last_advice_record()
        if record is None:
            message = text("ask.correction_none")
            self.correction_status.setText(message)
            return ""
        try:
            store = self.fact_store()
            if ownership == "ignore":
                reject_advice(store, record)
                message = text("history.correct_rejected", game=store.game_name())
            else:
                fact, subject = correct_advice(
                    store,
                    record,
                    ownership,
                    subject=self.correction_subject.text(),
                )
                message = text(
                    "history.correct_stored",
                    game=store.game_name(),
                    subject=subject,
                    ownership=fact.value,
                )
        except CorrectionError as exc:
            if exc.reason == "no_subject":
                message = text("history.correct_need_subject")
                self.correction_subject.setFocus()
            elif exc.reason == "no_advice":
                message = text("ask.correction_none")
            else:
                message = text("history.correct_failed", detail=str(exc))
            self.correction_status.setText(message)
            return ""
        except (FactError, OSError) as exc:
            message = text("history.correct_failed", detail=str(exc))
            self.correction_status.setText(message)
            return ""
        self.correction_status.setText(message)
        self.correction_subject.clear()
        self._on_correction(message)
        return message

    def _on_correction(self, message: str) -> None:
        """Repaint the learned list after a correction, and say what was stored."""
        self.learned_panel.refresh()
        self._log.info("the player corrected the coach: %s", message)

    def _wrapped(self, form: QWidget, title: str, note: QWidget | None = None) -> QWidget:
        """Put one form on a card, on a page that scrolls instead of growing the dialog.

        ``note`` is an optional line under the form: the language page uses it for the hint
        the contract asks for, and it stays a plain label so the same text is translated once.
        """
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
        form.setMaximumWidth(700)
        body.addWidget(form)
        if note is not None:
            body.addWidget(note)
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
        """Return the visible settings labels, in navigation order."""
        return [
            self.tabs.item(row).text()
            for row in range(self.tabs.count())
            if self.tabs.item(row).flags() != Qt.ItemFlag.NoItemFlags
        ]

    def _refresh_online_warning(self) -> None:
        profile = self.config.profile()
        online = str(profile.get("context", "singleplayer")) == "online"
        text = self.translator.text("coach.online") if online else ""
        for label in (self.online_warning, self.online_warning_page):
            label.setVisible(online)
            label.setText(text)

    def _refresh_language_hint(self) -> None:
        """Say that a small local model answers a Tier 2/3 language less reliably.

        Two conditions, both from the configuration: the active provider is the bundled
        engine (a cloud model of any size is not what the hint is about), and the answer
        language resolves to a locale outside Tier 1. The language resolves through the
        same chain as ``Config.answer_language_code`` — profile override, global answer
        language, interface language — so a Tier 2/3 interface raises the hint even while
        both answer fields are empty.
        """
        from coachhud.i18n import answer_language_tier, locale_of_language

        # Read the fields, not the saved values: the hint has to answer a keystroke, not
        # wait for the dialog to be accepted.
        typed = str(self.language_form.value_for(self._answer_language_field()) or "").strip()
        typed_ui = str(self.language_form.value_for(self._language_field()) or "").strip()
        profile_answer = str(self.config.profile().get("answer_language", "") or "").strip()
        answer = (
            profile_answer or typed or typed_ui or str(self.config.get("app.language", "en") or "")
        )
        tier = answer_language_tier(answer)
        local = str(self.config.get("provider.id", "") or "") == MANAGED_PROVIDER
        shown = local and tier > 1
        if shown:
            language = locale_of_language(answer) or answer
            text = self.translator.text(
                "language.local_quality",
                language=LANGUAGE_LABELS.get(language, language),
            )
        else:
            text = ""
        self.language_hint.setVisible(shown)
        self.language_hint.setText(text)
        if profile_answer:
            language = locale_of_language(profile_answer) or profile_answer
            note = self.translator.text(
                "language.profile_override",
                profile=self.config.active_profile,
                language=LANGUAGE_LABELS.get(language, language),
            )
        else:
            note = ""
        self.language_profile_note.setVisible(bool(note))
        self.language_profile_note.setText(note)

    def _refresh_voice_preview(self) -> None:
        """Recompute the voice preview when the answer language may have changed under it."""
        refresh = getattr(self.voice_settings, "refresh", None)
        if callable(refresh):
            refresh()

    def _answer_language_field(self) -> Any:
        """Return the schema field behind the answer-language box on the Language page."""
        from coachhud.config.schema import fields_at

        return next(field for field in fields_at("app") if field.name == "answer_language")

    def _language_field(self) -> Any:
        """Return the schema field behind the interface-language box on the Language page."""
        from coachhud.config.schema import fields_at

        return next(field for field in fields_at("app") if field.name == "language")

    def _set_badge(self, badge: QLabel, text: str, state: str) -> None:
        badge.setText(text)
        badge.setProperty("state", state)
        badge.style().unpolish(badge)
        badge.style().polish(badge)

    def _refresh_badges(self, attached: bool) -> None:
        self._set_badge(
            self.badge_window,
            self.translator.text("badge.window")
            + " · "
            + (
                self.translator.text("badge.attached")
                if attached
                else self.translator.text("badge.detached")
            ),
            "ok" if attached else "off",
        )
        self._set_badge(
            self.badge_model,
            self._model_badge_text(),
            "ok" if str(self.config.get("provider.id", "")) not in ("", "echo") else "warn",
        )
        states = self.tool_states()
        for badge, enabled, label_key, name in (
            (self.badge_search, self.toggle_search.isChecked(), "ask.search", SEARCH),
            (self.badge_memory, self.toggle_memory.isChecked(), "ask.memory", MEMORY),
            (self.badge_tools, self.toggle_tools.isChecked(), "ask.tools", MCP),
        ):
            state = states.get(name) or ToolState(name, NEEDS_SETUP)
            if not enabled:
                label, style = self.translator.text("badge.off"), "off"
            elif not state.usable:
                label, style = self.translator.text("badge.needs_setup"), "warn"
            else:
                label, style = self.translator.text("badge.on"), "ok"
            self._set_badge(badge, f"{self.translator.text(label_key)} · {label}", style)
            # The reason is the resolver's own sentence: it names the missing piece, and
            # being untranslated it never drifts from what --doctor prints.
            tip = self.translator.text("badge.hint")
            if enabled and not state.usable and state.reason:
                tip = f"{tip} {state.reason}"
            badge.setToolTip(tip)

    def tool_states(self, *, refresh: bool = False) -> dict[str, ToolState]:
        """Return the resolved state of every built-in tool, cached until the config moves.

        Resolving is side-effect free but not free: it builds the search chain and reads
        the MCP server table, so the top bar asks once and again only when a save changed
        the configuration.
        """
        if refresh or self._tool_states is None:
            self._tool_states = resolve_tools(self.config)
        return self._tool_states

    def _model_badge_text(self) -> str:
        from coachhud.catalog import CatalogError, get_spec

        provider_id = str(self.config.get("provider.id", "") or "")
        try:
            spec = get_spec(provider_id)
        except CatalogError:
            spec = None
        label = (
            spec.label if spec is not None else (provider_id or self.translator.text("ask.none"))
        )
        return f"{label}"

    def _reload_external_config(self) -> bool:
        """Pick up edits made to the configuration file while the window is open.

        The state tick is the clock: ``Config.reload_if_changed`` compares the file mtime
        with the one this object last read or wrote, so a Save from the window itself
        never triggers a reload. An edit that does not validate is not applied half-way:
        the window keeps the configuration it has, and the error is logged once per mtime.
        """
        source = self.config.source_path
        if source is None:
            return False
        try:
            changed = self.config.reload_if_changed()
        except ConfigError as exc:
            try:
                mtime = source.stat().st_mtime_ns
            except OSError:
                mtime = None
            if mtime != self._reload_failed_mtime:
                self._reload_failed_mtime = mtime
                self._log.error("configuration on disk was not applied: %s", exc)
            return False
        self._reload_failed_mtime = None
        if not changed:
            return False
        self._log.info("configuration reloaded from %s", source)
        self._reload_widgets()
        self._after_config_saved()
        return True

    def refresh_state(self) -> str:
        """Update the attached-window line and the preview; return the line shown."""
        if self._reload_external_config():
            # ``_after_config_saved`` has already refreshed every surface from the file.
            return self.state.text()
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
        self._refresh_badges(attached)

        frame = None
        if target is not None and self._frame_provider is not None:
            try:
                frame = self._frame_provider(target)
            except Exception:  # a missing frame is a state, not a crash
                frame = None
        if frame is not None:
            self.preview.set_frame(frame)
            self.redaction_editor.set_frame(frame)
        else:
            self.preview.show_message(self._preview_message(target))
        self._unload_idle_local()
        # The coach starts itself once there is something to watch, and the tick is
        # where the page stops saying "running" after the run hit its cap.
        self._auto_start_coach(attached)
        self.refresh_triggers()
        return text

    def _unload_idle_local(self) -> bool:
        """Stop the bundled server once it has been idle for its limit; return whether it did.

        The window is the only object that lives as long as the server, so its state tick
        is the clock the idle limit counts against. A failure here is a log line, never a
        crash: the model staying resident is a nuisance, a broken window is not.
        """
        from coachhud.llamacpp.runtime import is_managed

        if self._local is None or not is_managed(self.config):
            return False
        try:
            if not self._local.unload_if_idle():
                return False
        except Exception as exc:  # a stop that fails must not stop the state tick
            self._log.info("idle unload skipped: %s", exc)
            return False
        self._log.info("local model unloaded after idle")
        self.model_summary.setText(self._model_summary())
        self.local_model_page.refresh()
        self._pause_coach_model_unloaded()
        return True

    #: How long the coach stays visibly paused after the bundled model was unloaded. The next
    #: tick is what starts the server again, so the pause lasts long enough to be read and no
    #: longer: the weights go away while the screen is quiet, and the reload happens exactly
    #: when something changes again.
    MODEL_UNLOADED_RETRY_S = 5.0

    def _pause_coach_model_unloaded(self) -> None:
        """Show ``model unloaded`` the moment the weights go away, before any request fails.

        The manager knows the server stopped, so the loop must not wait for a request to
        time out to say so: the typed pause lands on the indicator immediately and the short
        retry takes the coach back to observing once the model is warm again.
        """
        trigger = self.trigger
        if trigger is None:
            return
        continuous = trigger.continuous
        if continuous.state != RUNNING:
            return
        continuous.pause_for(PAUSE_MODEL_UNLOADED, retry_in_s=self.MODEL_UNLOADED_RETRY_S)
        self.refresh_triggers()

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
        """Render the effective configuration in the Advanced page."""
        try:
            text = self.config.effective().to_toml()
        except ConfigError as exc:
            text = str(exc)
        self.config_preview.setPlainText(text)
        return text

    # ------------------------------------------------------- configuration transfer
    def set_export_chooser(self, chooser: Callable[[str, str, str], str | None] | None) -> None:
        """Answer the export path without a dialog, as a walkthrough or a test does."""
        self._export_chooser = chooser

    def set_import_chooser(self, chooser: Callable[[str, str, str], str | None] | None) -> None:
        """Answer the import path without a dialog, as a walkthrough or a test does."""
        self._import_chooser = chooser

    def choose_export_path(self) -> str:
        """Return the path to write the configuration to; a test may answer it."""
        title = self.translator.text("advanced.export_title")
        suggested = "coachhud-config.toml"
        filters = self.translator.text("advanced.toml_filter")
        if self._export_chooser is not None:
            return self._export_chooser(title, suggested, filters) or ""
        path, _chosen = QFileDialog.getSaveFileName(self, title, suggested, filters)
        return path or ""

    def choose_import_path(self) -> str:
        """Return the path to read a configuration from; a test may answer it."""
        title = self.translator.text("advanced.import_title")
        suggested = "coachhud-config.toml"
        filters = self.translator.text("advanced.toml_filter")
        if self._import_chooser is not None:
            return self._import_chooser(title, suggested, filters) or ""
        path, _chosen = QFileDialog.getOpenFileName(self, title, suggested, filters)
        return path or ""

    def export_config_clicked(self) -> Path | None:
        """Ask where to export, then export. A cancelled dialog is not an error."""
        target = self.choose_export_path()
        if not target:
            return None
        return self.export_config_to(target)

    def export_config_to(self, path: str | Path) -> Path | None:
        """Write the configuration as it is on screen to ``path``.

        The pages are collected first, so the file says what the user is looking at and
        not what was last saved: an export taken before a Save is the reason someone
        emails themselves a configuration. Nothing else moves — the application keeps
        reading and writing its own file.
        """
        try:
            self.apply_to_config()
            written = config_transfer.export_to(self.config, path)
        except (ConfigError, OSError) as exc:
            self.transfer_status.setText(
                self.translator.text("advanced.export_failed", detail=str(exc))
            )
            self._log.error("configuration not exported: %s", exc)
            return None
        self.transfer_status.setText(self.translator.text("advanced.exported", path=str(written)))
        self._log.info("configuration exported to %s", written)
        return written

    def import_config_clicked(self) -> tuple[str, ...] | None:
        """Ask which file to import, then import it."""
        source = self.choose_import_path()
        if not source:
            return None
        return self.import_config_from(source)

    def import_config_from(self, path: str | Path) -> tuple[str, ...] | None:
        """Validate a configuration file, confirm the change and adopt it.

        Returns the dotted keys that changed, or ``None`` when the import was refused or
        cancelled. A file that does not validate leaves the running configuration
        untouched: the problems are shown, which is the whole value of importing through
        the app instead of copying a TOML by hand.
        """
        try:
            incoming = config_transfer.import_from(path, profile=self.config.active_profile)
        except ConfigError as exc:
            detail = "; ".join(exc.problems)
            self.transfer_status.setText(
                self.translator.text("advanced.import_failed", detail=detail)
            )
            self._log.error("configuration not imported from %s: %s", path, detail)
            return None
        changed = config_transfer.change_summary(self.config, incoming)
        if not self._confirm(
            self.translator.text("advanced.import_confirm_title"),
            self.translator.text(
                "advanced.import_confirm",
                path=str(path),
                changed=self._changed_text(changed),
            ),
        ):
            self.transfer_status.setText(
                self.translator.text("advanced.import_cancelled", path=str(path))
            )
            return None
        return self._adopt(incoming, "advanced.imported", path=str(path))

    def reset_config_clicked(self) -> tuple[str, ...] | None:
        """Ask for confirmation, then go back to the shipped defaults."""
        return self.reset_config()

    def reset_config(self) -> tuple[str, ...] | None:
        """Replace the configuration with the factory one, keeping the consents."""
        if not self._confirm(
            self.translator.text("advanced.reset_confirm_title"),
            self.translator.text("advanced.reset_confirm"),
        ):
            self.transfer_status.setText(self.translator.text("advanced.reset_cancelled"))
            return None
        incoming = config_transfer.reset_from(self.config, path=self.path)
        return self._adopt(incoming, "advanced.reset_done")

    def _adopt(self, incoming: Config, message_key: str, **values: object) -> tuple[str, ...]:
        """Write an imported or factory configuration over the running one."""
        changed = config_transfer.change_summary(self.config, incoming)
        # The whole tree, active profile included: the object the window holds stays the
        # same one every page and every ask already points at.
        self.config.data = incoming.to_dict()
        try:
            saved = self.config.save(self.path)
        except (ConfigError, OSError) as exc:
            self.transfer_status.setText(
                self.translator.text("advanced.import_failed", detail=str(exc))
            )
            self._log.error("configuration from the transfer was not saved: %s", exc)
            return changed
        self._reload_widgets()
        self._after_config_saved()
        self.transfer_status.setText(
            self.translator.text(message_key, changed=self._changed_text(changed), **values)
        )
        self._log.info("%s: %s", message_key, saved)
        return changed

    def _changed_text(self, changed: tuple[str, ...]) -> str:
        """Say what changed in one line, or say that nothing did."""
        if not changed:
            return self.translator.text("advanced.changed_none")
        return self.translator.text(
            "advanced.changed_keys", keys=config_transfer.summarise(changed)
        )

    def _reload_widgets(self) -> None:
        """Push the configuration that is now in memory back into every screen.

        An import or a reset replaces the whole tree. A page that kept the values it was
        built with would show them — and write them back on the next Save, which is how
        a user silently loses an import. Every editor is asked to reload; the two that
        own their list instead of a form get their own call.
        """
        for editor in self._editors:
            reloader = getattr(editor, "load_from_config", None)
            if not callable(reloader):
                continue
            try:
                reloader(self.config)
            except TypeError:  # a page that reads the configuration it already holds
                reloader()
        self.profiles_page.refresh(self.config.active_profile)
        self.mcp_settings.load_from_config(self.config)

    def _refresh_safe_mode_note(self) -> str:
        """Show the one sentence that explains why the tools are off in safe mode."""
        active = bool(self.config.get("app.safe_mode", False))
        self.safe_mode_note.setVisible(active)
        text = self.translator.text("advanced.safe_mode_on") if active else ""
        self.safe_mode_note.setText(text)
        return text

    # ------------------------------------------------------------------- theme
    def repaint_theme(self) -> str:
        """Paint the window with the tokens the theme editor currently shows.

        The preview inside the editor only ever proved the tokens, not the surfaces the user
        is looking at: before this, choosing a theme changed the configuration and the window
        kept the old palette until the next start. The sheet is applied to the window, which
        is the subtree the player is looking at — the window, the settings dialog and every
        dialog parented to it — and reused until the tokens change, so typing in a token box
        is not a repolish per keystroke. Returns the sheet that was applied.
        """
        if QApplication.instance() is None:  # pragma: no cover - a window needs one
            return ""
        from coachhud.ui.styling import stylesheet

        sheet = stylesheet(self.theme_editor.theme())
        if sheet != self._sheet:
            self._sheet = sheet
            self.setStyleSheet(sheet)
        self._refresh_themed_layout()
        return sheet

    def _refresh_themed_layout(self) -> None:
        """Re-measure the controls whose minimum depends on the active stylesheet."""
        dialog = getattr(self, "settings_dialog", None)
        if dialog is not None:
            dialog.refresh_minimum_width()
        card = getattr(self, "_source_card", None)
        if card is not None:
            self.change_button.ensurePolished()
            self.detach_button.ensurePolished()
            needed = (
                self.change_button.sizeHint().width()
                + self.detach_button.sizeHint().width()
                + 8
                + 32
                + 8
            )
            card.setMaximumWidth(max(360, needed))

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
            self._report_capture(self.translator.text("capture.unavailable", detail=str(exc)))
            return None
        if not dialog.exec():
            return None
        identity = dialog.apply_to_config(self.config)
        self.capture_form.load_from_config(self.config)
        self.capture_identity_form.load_from_config(self.config)
        self._report_capture(identity.describe())
        self._log.info("window attached: %s", identity.describe())
        self.refresh_state()
        return identity

    def _report_capture(self, message: str) -> None:
        """Show one capture message in both places that can currently be on screen."""
        self.capture_status.setText(message)
        self.status.setText(message)

    def probe_capture(self) -> Any:
        """Read one frame of a window the user confirms, and keep nothing.

        The probe is opportunistic: it never runs by itself, it never launches or
        foregrounds a window, and the list it offers comes from windows that are
        already on screen. The choice made here *is* the consent.
        """
        from coachhud.capture import enumerate_windows
        from coachhud.capture.probe import candidates_of, online_guard, run_probe

        online, online_identity = online_guard(self.config)
        # The same filter run_probe applies, applied here too: a dialog that lists a window
        # the probe will then refuse is a dead end the user cannot explain to themselves.
        allowlist = tuple(self.config.get("capture.probe_allowlist") or ())
        synthetic = tuple(self.config.get("probe.synthetic_targets") or ())
        try:
            candidates, _ = candidates_of(
                enumerate_windows(self.config),
                allowlist=allowlist,
                synthetic=synthetic,
                online=online,
                online_identity=online_identity,
            )
        except CaptureError as exc:
            self._report_capture(self.translator.text("capture.unavailable", detail=str(exc)))
            return None
        if not candidates:
            self._report_capture(self.translator.text("capture.probe_none"))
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
        self.persist_probe_state()
        self._report_capture(result.line())
        self._log.info("capture probe: %s", result.line())
        self.refresh_state()
        return result

    def persist_probe_state(self, granted: bool = True) -> bool:
        """Write the probe consent and the allowlist the page now shows.

        Consent is a state, not a pending edit: the confirmation just happened, and a
        window that kept it in memory would ask the same question on the next start while
        the documentation promised it had been stored. Both keys are written together,
        because they are what ``--doctor`` and ``run_probe`` read.
        """
        self.probe_settings.apply_to_config(self.config)
        try:
            saved = self.config.save(self.path)
        except (ConfigError, OSError) as exc:
            self.probe_settings.status.setText(self.translator.text("save.failed", detail=str(exc)))
            self._log.error("probe consent not saved: %s", exc)
            return False
        self._log.info("probe consent %s, saved to %s", granted, saved)
        if granted:
            # A withdrawal already said what it did; a grant says where it was stored.
            self.probe_settings.status.setText(self.translator.text("capture.probe_saved"))
        return True

    def detach_window(self) -> Config:
        """Forget the attached window; nothing is captured until another is picked."""
        from coachhud.capture import clear_target

        clear_target(self.config)
        self.capture_form.load_from_config(self.config)
        self.capture_identity_form.load_from_config(self.config)
        self._report_capture(self.translator.text("capture.detached"))
        self._log.info("window detached")
        self.refresh_state()
        return self.config

    # -------------------------------------------------------------------- ask
    def sync_toggles(self) -> dict[str, bool]:
        """Reset the three switches to the configuration defaults and return them.

        The switches are a per-request override, never a second source of truth: they
        start where the settings are, and the Ask button sends exactly what they show.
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

    def _pipeline_for(self) -> Any:
        """Return the window's pipeline, rebuilt against the current configuration."""
        from coachhud.pipeline import Pipeline

        # The window's own router is handed over, so the stop button and the pipeline
        # share one voice instead of two.
        self._delivery.config = self.config
        if self._pipeline is None:
            self._pipeline = Pipeline(
                self.config,
                provider_factory=self._provider_factory(),
                router=self._delivery,
                tool_approver=self.approve_tool,
            )
        else:
            # The endpoint of the bundled server changes with every start: resolve it
            # again instead of keeping a provider pointed at a port that may be gone.
            self._pipeline.config = self.config
            self._pipeline.reset_provider()
        return self._pipeline

    def _default_ask(self, question: str, **toggles: bool) -> Any:
        return self._pipeline_for().ask(question, **toggles)

    def coach_probe(self) -> Any:
        """Capture one frame for the coaching policy; the pipeline reuses it for the ask."""
        if self._coach_probe is not None:
            return self._coach_probe()
        return self._pipeline_for().probe_frame()

    def teach_coach(self) -> str:
        """Store what the player taught about this game; return the sentence shown.

        This is the correction path the product needs: the player sees the coach call
        their own minions enemies, says so once, and every later answer — in this run and
        in the next ones — carries the lesson.

        The learned fact is written first and on its own, because it is the record the
        prompt always carries and the one an advisory is checked against; the memory note
        is the extra that makes the same sentence findable by similarity. Learning works
        with the memory backend off, and the sentence says which of the two happened
        instead of dropping the correction.
        """
        from coachhud.memory import (
            FactError,
            FactStore,
            MemoryError,
            MemoryStore,
            content_hash,
            memory_enabled,
        )

        text = self.teach_input.text().strip()
        if not text:
            return ""
        fact = None
        game = ""
        fact_error = ""
        try:
            facts = FactStore(self.config)
            try:
                game = facts.game_name()
                fact = facts.learn(
                    f"player.note:{content_hash(text)[:8]}",
                    text,
                    scope="game",
                    source="user-corrected",
                    evidence=f"the player's own words about {game}",
                    weight=2.0,
                )
            finally:
                facts.close()
        except (FactError, OSError) as exc:
            fact_error = str(exc)
            self._log.info("the lesson was not stored as a fact: %s", exc)
        if not memory_enabled(self.config.effective()):
            if fact is None:
                message = self.translator.text(
                    "memory.teach_failed", detail=fact_error or "learning is off"
                )
                self.teach_status.setText(message)
                return message
            self.teach_input.clear()
            message = self.translator.text("coach.learning.teach_stored", game=game)
            self.teach_status.setText(message)
            self._log.info("taught the coach a fact for %s", fact.scope_key)
            return message
        store: MemoryStore | None = None
        try:
            store = MemoryStore(self.config)
            entry = store.remember_teaching(text)
        except MemoryError as exc:
            if fact is None:
                message = self.translator.text("memory.teach_failed", detail=str(exc))
                self.teach_status.setText(message)
                self._log.info("teach failed: %s", exc)
                return message
            # The lesson is safe as a fact; only the recallable note is missing, and the
            # sentence says so rather than implying nothing was learned.
            self.teach_input.clear()
            message = self.translator.text("coach.learning.teach_stored", game=game)
            self.teach_status.setText(message)
            self._log.info("the lesson was stored as a fact only: %s", exc)
            return message
        finally:
            if store is not None:
                store.close()
        self.teach_input.clear()
        message = self.translator.text(
            "memory.teach_stored", game=entry.meta.get("game", ""), collection=entry.collection
        )
        self.teach_status.setText(message)
        self._log.info("taught the coach: %s", entry.collection)
        return message

    # ----------------------------------------------------------------- triggers
    def _build_triggers(self) -> TriggerController:
        """(Re)build the trigger controller from the configuration and arm it.

        One controller per configuration: a save may change the accelerator or the
        continuous guards, and re-binding is what makes the window follow the file.
        """
        if self.trigger is not None:
            self.trigger.close()
        # Resolve the credential on the window thread before the tick worker starts.
        self._pipeline_for().warm_provider()
        self.trigger = TriggerController(
            self.config,
            self._triggered_ask,
            hotkey_backend=self._trigger_backend,
            stop_hotkey_backend=self._stop_trigger_backend,
            # Emitted, never called: the pump thread does not own the audio channel.
            stop_voice=lambda: self.stop_voice_requested.emit(),
            clock=self._trigger_clock,
            threaded=self._trigger_threaded,
            probe=self.coach_probe,
            # A region the tracker kept in view becomes an `observed-by-app` fact through
            # the pipeline's own store: the loop hands it over, it never writes learning.
            observer=lambda key, value, evidence="": self._pipeline_for().note_observed(
                key, value, evidence=evidence
            ),
        )
        self._log.info("triggers: %s", self.trigger.start())
        # A pause belongs to the profile it was made on and survives a restart: the
        # player who paused one game is not talked over the next time it is attached.
        if self.config.active_profile in self._paused_profiles():
            self.trigger.continuous.pause(PAUSE_USER)
        self.refresh_triggers()
        return self.trigger

    def _paused_profiles(self) -> list[str]:
        """Return the profiles whose coach the player paused, as the configuration stores them."""
        stored = self.config.get("coach.paused_profiles", []) or []
        return [str(name) for name in stored] if isinstance(stored, list) else []

    def _remember_pause(self, paused: bool) -> None:
        """Store the pause for the active profile and write it, without losing the window."""
        names = [name for name in self._paused_profiles() if name != self.config.active_profile]
        if paused:
            names.append(self.config.active_profile)
        self.config.set("coach.paused_profiles", names)
        if self.path is None:
            return
        try:
            self.config.save(self.path)
        except OSError as exc:  # a read-only file is a status line, not a crash
            self._log.error("pause not saved: %s", exc)

    def _remember_toggles(self) -> dict[str, bool]:
        """Keep the snapshot the trigger thread asks with in step with the switches."""
        self._trigger_toggles = self.toggles()
        return self._trigger_toggles

    def _triggered_ask(self, question: str, **options: Any) -> Any:
        """Run one ask started by the hotkey or the timer, and report it on this thread."""
        asker = self._asker or self._default_ask
        try:
            outcome = asker(question, **dict(self._trigger_toggles), **options)
        except Exception as exc:
            self.triggered_failed.emit(f"{type(exc).__name__}: {exc}")
            raise
        self.triggered_answered.emit(outcome)
        return outcome

    def toggle_continuous(self) -> str:
        """Start or stop the coach; return the sentence the pages show.

        It is one switch with two faces — the bar on the first screen and the Triggers
        page — so stopping it from either place keeps the other in step, and a stop is
        remembered: attaching another window does not talk over the player again.
        """
        trigger = self.trigger
        if trigger is None:
            return ""
        if trigger.continuous.state == RUNNING:
            trigger.continuous.pause(PAUSE_USER)
            self._remember_pause(True)
            self._log.info("coach paused by the player")
        elif trigger.continuous.state == PAUSED:
            resumed = trigger.continuous.resume()
            if resumed.state == PAUSED:
                # The cause is not the player's switch (safe mode): the indicator keeps
                # its typed reason and the log says why the click did not start anything.
                self._log.info("coach not resumed: %s", resumed.reason)
            else:
                self._set_coach_enabled(True)
                self._remember_pause(False)
                self._log.info("coach resumed by the player")
        else:
            result = trigger.continuous.start(self.question.text().strip())
            if result.accepted:
                self._set_coach_enabled(True)
                self._remember_pause(False)
            else:
                # A refused start (no window attached yet, safe mode) is a state, not a
                # stop the player made: attaching a window must still arm the coach.
                self._log.info("coach refused: %s", result.reason)
        self.refresh_triggers()
        return self.trigger_continuous_state.text()

    def _set_coach_enabled(self, enabled: bool) -> None:
        """Keep ``coach.enabled`` and its Coaching checkbox in step with the main switch.

        The first-screen control is the player's trigger for continuous mode, so starting
        it from a configuration that had the coach switched off must stay started after a
        restart instead of reverting at the next launch.
        """
        if bool(self.config.get("coach.enabled", True)) == enabled:
            return
        self.config.set("coach.enabled", enabled)
        widget = self.triggers_form.widgets.get("enabled")
        if isinstance(widget, QCheckBox):
            widget.blockSignals(True)
            widget.setChecked(enabled)
            widget.blockSignals(False)

    def coach_running(self) -> bool:
        """Return True while the coach is watching the attached window on its timer."""
        trigger = self.trigger
        return trigger is not None and trigger.continuous.state in {RUNNING, PAUSED}

    def _auto_start_coach(self, attached: bool) -> None:
        """Arm the coach as soon as there is a window to watch, unless it was stopped.

        Continuous coaching is on by default, but a timer with nothing attached would
        only refuse: the arm waits for the window, then starts once and lets the normal
        guards take over.
        """
        trigger = self.trigger
        if trigger is None or not attached:
            return
        if self.config.active_profile in self._paused_profiles():
            return
        if not bool(self.config.get("coach.enabled", True)):
            return
        if bool(self.config.get("app.safe_mode", False)):
            return
        if trigger.continuous.state == PAUSED and trigger.continuous.reason == PAUSE_TARGET_LOST:
            resumed = trigger.continuous.resume()
            if resumed.state == RUNNING:
                self._log.info("coach resumed: the window is attached again")
                self.refresh_triggers()
            return
        if trigger.continuous.state != OFF:
            return
        result = trigger.continuous.start(self.question.text().strip())
        if result.accepted:
            self._log.info("coach started: %s", trigger.continuous.describe())
            self.refresh_triggers()

    def _paint_coach(self, status: object) -> str:
        """Paint the coach state on the first screen; return the sentence shown.

        The indicator is the promise made visible: ``armed``, ``observing``, ``thinking``,
        ``advising`` or ``paused`` with the typed reason, never a spinner and never a stale
        "thinking" after a pause.
        """
        trigger = self.trigger
        interval = trigger.continuous.interval_s if trigger is not None else 0
        state = str(getattr(status, "state", OFF))
        display = str(getattr(status, "display", "") or state)
        running = state in {RUNNING, PAUSED}
        if state == STOPPED:
            text = self.translator.text(
                "home.coach_stopped", reason=str(getattr(status, "reason", "") or "—")
            )
        elif not running:
            key = (
                "home.coach_waiting"
                if Identity.from_config(self.config).empty
                else "home.coach_off"
            )
            text = self.translator.text(key)
        elif display == "paused":
            text = self.translator.text(
                "coach.state.paused", reason=self.pause_text(str(getattr(status, "reason", "")))
            )
        else:
            key = {
                "observing": "coach.state.observing",
                "thinking": "coach.state.thinking",
                "advising": "coach.state.advising",
            }.get(display, "coach.state.armed")
            text = self.translator.text(
                key,
                seconds=interval,
                change=round(float(getattr(status, "change", 0.0) or 0.0) * 100),
                advisories=int(getattr(status, "asks", 0)),
            )
        self.coach_state.setText(text)
        # One control with two faces: "Stop" while it is watching, "Start" once paused or off,
        # so the button always says what the next click will do.
        self.coach_button.setText(
            self.translator.text("coach.stop" if state == RUNNING else "coach.start")
        )
        # The control says what it does ("Stop the coach" / "Start the coach"); the tooltip
        # spells out that it is the continuous-mode switch on the first screen.
        self.coach_button.setToolTip(self.translator.text("coach.toggle_hint"))
        return text

    def pause_text(self, reason: str) -> str:
        """Translate a typed pause reason, keeping the retry seconds when there are any."""
        if reason.startswith(PAUSE_PROVIDER):
            seconds = "?"
            for part in reason.replace("(", " ").replace(")", " ").split():
                if part.endswith("s") and part[:-1].isdigit():
                    seconds = part[:-1]
            return self.translator.text("coach.pause.provider", seconds=seconds)
        key = {
            PAUSE_USER: "coach.pause.user",
            PAUSE_TARGET_LOST: "coach.pause.target",
            PAUSE_FULLSCREEN: "coach.pause.fullscreen",
            PAUSE_BUDGET: "coach.pause.budget",
            PAUSE_SAFE_MODE: "coach.pause.safe_mode",
            PAUSE_MODEL_UNLOADED: "coach.pause.model_unloaded",
            PAUSE_NEEDS_SETUP: "coach.pause.setup",
        }.get(reason)
        return self.translator.text(key) if key else reason

    def refresh_triggers(self) -> dict[str, str]:
        """Paint the accelerator and continuous state; return the two sentences shown."""
        trigger = self.trigger
        if trigger is None:
            return {}
        state = trigger.hotkey_state()
        key = {
            "none": "coach.hotkey_none",
            "invalid": "coach.hotkey_invalid",
            "unavailable": "coach.hotkey_unavailable",
            "refused": "coach.hotkey_refused",
            "bound": "coach.hotkey_bound",
            "configured": "coach.hotkey_configured",
        }[state["state"]]
        hotkey_text = self.translator.text(
            key, combo=state["combo"], reason=state["reason"], backend=state["reason"]
        )
        stop_state = trigger.stop_hotkey_state()
        stop_key = {
            "none": "coach.hotkey_none",
            "invalid": "coach.hotkey_invalid",
            "unavailable": "coach.hotkey_unavailable",
            "refused": "coach.hotkey_refused",
            "bound": "coach.hotkey_bound",
            "configured": "coach.hotkey_configured",
        }[stop_state["state"]]
        stop_hotkey_text = self.translator.text(
            "coach.stop_hotkey_label",
            state=self.translator.text(
                stop_key,
                combo=stop_state["combo"],
                reason=stop_state["reason"],
                backend=stop_state["reason"],
            ),
        )
        status = trigger.continuous.status()
        if status.state == RUNNING:
            key = {
                "observing": "coach.continuous_observing",
                "thinking": "coach.continuous_thinking",
                "advising": "coach.continuous_advising",
            }.get(status.coaching, "coach.continuous_armed")
            continuous_text = self.translator.text(
                key,
                asks=status.asks,
                suppressed=status.suppressed,
                dropped=status.dropped,
            )
        elif status.state == PAUSED:
            continuous_text = self.translator.text(
                "coach.continuous_paused_reason",
                reason=self.pause_text(status.reason),
                asks=status.asks,
            )
        elif status.state == STOPPED:
            continuous_text = self.translator.text(
                "coach.continuous_stopped", reason=status.reason or "—"
            )
        elif status.reason:
            continuous_text = self.translator.text("coach.continuous_refused", reason=status.reason)
        else:
            continuous_text = self.translator.text("coach.continuous_off")
        self.trigger_hotkey_state.setText(hotkey_text)
        self.trigger_stop_hotkey_state.setText(stop_hotkey_text)
        self.trigger_continuous_state.setText(continuous_text)
        self.trigger_continuous_button.setText(
            self.translator.text("coach.stop" if status.state == RUNNING else "coach.start")
        )
        self._paint_coach(status)
        return {
            "hotkey": hotkey_text,
            "stop_hotkey": stop_hotkey_text,
            "continuous": continuous_text,
        }

    def local_runtime(self) -> Any:
        """Return the one local runtime of the window, building it on first use.

        A ``llama-server`` child belongs to one :class:`ServerManager`, and a second
        manager in the same process is told another one holds the lock. The bundled page
        and the ask therefore share this runtime; without it the second ask would fail
        and the idle limit would watch a server nobody started.
        """
        from coachhud.llamacpp.runtime import LocalRuntime

        if self._local is None:
            self._local = LocalRuntime(
                self.config,
                binary=self._binary_manager_factory() if self._binary_manager_factory else None,
                models=self._model_manager_factory() if self._model_manager_factory else None,
                server=self._server_manager_factory() if self._server_manager_factory else None,
            )
        elif self._local.config is not self.config:
            self._local.rebind(self.config)
        return self._local

    def _page_server_factory(self) -> Callable[[], Any]:
        """Return how the bundled page reaches the server, which is always the shared one."""
        return lambda: self.local_runtime().server

    def _provider_factory(self) -> Callable[[], Any] | None:
        """Return how to build the provider for the next ask, when it is not the catalog's."""
        from coachhud.llamacpp.runtime import is_managed

        if self._provider_override is not None:
            return self._provider_override
        if not is_managed(self.config):
            return None
        return lambda: self.local_runtime().provider()

    def ask_now(self) -> AskThread | None:
        """Start one ask on a worker thread; return the thread, or None while busy."""
        if self._thread is not None and self._thread.isRunning():
            return None
        self.answer.setPlainText(self.translator.text("ask.working"))
        self.ask_status.setText("")
        if self.toggle_memory.isChecked() and bool(self.config.get("memory.autocapture", False)):
            self.show_memory_indicator("writing")
        else:
            self.show_memory_indicator("off")
        asker = self._asker or self._default_ask
        self._pipeline_for().warm_provider()
        self._cancel_requested = False
        self._thread = AskThread(asker, self.question.text().strip(), self.toggles(), self)
        self._thread.answered.connect(self._on_answered)
        self._thread.failed.connect(self._on_failed)
        self._thread.finished.connect(self._on_ask_finished)
        self._paint_running(True)
        self._thread.start()
        return self._thread

    def _cancel_hook(self) -> Callable[[], Any] | None:
        """Return what stops a running request, or None when nothing can."""
        if self._canceller is not None:
            return self._canceller
        pipeline = self._pipeline
        cancel = getattr(pipeline, "cancel", None)
        return cancel if callable(cancel) else None

    def _paint_running(self, running: bool) -> None:
        """Show the stop control exactly while something is running, and say why not."""
        hook = self._cancel_hook()
        self.stop_button.setVisible(bool(running) and hook is not None)
        self.stop_button.setEnabled(bool(running) and hook is not None)
        self.ask_button.setEnabled(not running)
        # The composer stays editable: typing the next question while the model thinks is
        # the normal case, and the stop control, not the input, is what changes.
        self.question.setEnabled(True)

    def cancel_ask(self) -> bool:
        """Stop the request in flight; return True when there was one to stop.

        The stop is reported at once, because a request that takes ten more seconds to
        unwind must not look like a crash: the panel says it was cancelled, the stop
        control disappears and the busy state is released when the worker ends.
        """
        thread = self._thread
        if thread is None or not thread.isRunning():
            return False
        hook = self._cancel_hook()
        if hook is None:
            return False
        self._cancel_requested = True
        try:
            hook()
        except Exception as exc:  # a failed stop must not take the window down
            self.ask_status.setText(f"{type(exc).__name__}: {exc}")
        self.answer.setPlainText(self.translator.text("ask.cancelled"))
        self.ask_status.setText("")
        self._paint_running(False)
        return True

    def _on_ask_finished(self) -> None:
        """Release the busy state the moment the worker ends, whatever it ended with."""
        self._paint_running(False)

    def _on_answered(self, outcome: object) -> None:
        if self._cancel_requested:
            # The stop was pressed while the worker was already finishing. A request the
            # player ended is an outcome, and the answer that lands afterwards must not
            # replace the sentence the stop wrote: which of the two arrived first used to
            # decide what the panel said, and only the order of the event loop made that
            # look stable.
            self._cancel_requested = False
            self.refresh_triggers()
            return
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
        write = getattr(outcome, "memory", None)
        self._paint_memory_write(write)
        # The answer may already be spoken: paint the indicator now instead of waiting
        # for the poll, so the stop control is there while the first sentence plays.
        self.refresh_speech()
        # A triggered ask counts towards a continuous run, so its state moves too.
        self.refresh_triggers()
        # An open history shows the answer that was just stored, without a second click.
        if self.history_panel.isVisible():
            self.history_panel.refresh()

    def _on_failed(self, detail: str) -> None:
        if self._cancel_requested:
            # The player asked for this: it is an outcome, not a failure, and the words
            # must not accuse a provider of breaking when it did what it was told.
            self._cancel_requested = False
            self.answer.setPlainText(self.translator.text("ask.cancelled"))
            self.ask_status.setText("")
            return
        self.answer.setPlainText(self.translator.text("ask.failed", detail=detail))
        self.ask_status.setText(detail)

    # ------------------------------------------------------------------- save
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Collect every page into ``config`` and return it."""
        target = config if config is not None else self.config
        for editor in self._editors:
            editor.apply_to_config(target)
        self.mcp_settings.apply(target)
        self.config = target
        return target

    def save(self) -> Path | None:
        """Apply every page, validate and write the configuration file."""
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
            self._log.error("configuration not saved: %s", exc)
            return None
        self.status.setText(self.translator.text("save.saved", path=str(saved)))
        self._log.info("configuration saved to %s", saved)
        self._after_config_saved()
        return saved

    def _after_config_saved(self) -> None:
        """Make every surface describe the configuration that is now in memory.

        One list, called by both paths that replace the configuration — Save, which
        writes what the pages hold, and an import or a reset, which replace what they
        hold — so the two can never leave the window in different states.
        """
        # The saved theme is the one on screen: a save never leaves the window painted with
        # a palette the configuration no longer holds.
        self.repaint_theme()
        self.refresh_config_preview()
        # The masks are saved settings: an import or a reset replaces what the page holds,
        # so the editor is re-read from the configuration the window now describes.
        self.redaction_editor.load_from_config(self.config)
        # The database path may have changed with the save: the next visit re-reads it.
        self.memory_browser.reset_store()
        # The history cap is a saved setting too, and the panel applies it on its next read.
        self.history_panel.reset_store()
        # Learning scope, caps and the fact database path are saved settings: the fact store
        # is reopened, so a correction is never written into the previous profile's file.
        if self._fact_store is not None:
            self._fact_store.close()
            self._fact_store = None
        self.history_panel.reset_facts()
        self.learned_panel.reset_store()
        self.learned_panel.refresh()
        # Tool availability is a property of the configuration: resolve it again now, so
        # the badges stop saying what the file no longer says.
        self.tool_states(refresh=True)
        # The server table is part of that configuration: a Save that added, edited or
        # removed a server has to be the one the next tool call uses, not the one the
        # manager parsed when the dialog opened.
        manager = getattr(self._pipeline, "mcp_if_started", None) if self._pipeline else None
        if manager is not None:
            manager.reload()
        # The settings just changed the defaults: the ask switches follow them instead of
        # keeping a state that no longer matches what the app will do.
        self.sync_toggles()
        # The Voice page switch is the persisted mute: saving it off has to silence the
        # sentence already playing, not only the next answer.
        channel = self.speech_channel()
        sync_enabled = getattr(channel, "sync_enabled", None)
        if callable(sync_enabled):
            sync_enabled(self.config)
        self.refresh_speech()
        # A profile created, renamed or marked online is a saved change like any other, and
        # the footer switcher is the visible half of it.
        self.refresh_profiles()
        self._refresh_online_warning()
        self._refresh_language_hint()
        self._refresh_voice_preview()
        self._refresh_safe_mode_note()
        self._remember_toggles()
        # A saved accelerator or interval is the one the application must use from now on:
        # re-binding here is what makes the Triggers page describe the running process.
        self._build_triggers()
        self.refresh_state()

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        self._speech_timer.stop()
        # A running timer and a registered accelerator must not outlive the window: the
        # first would keep asking a closed application, the second would keep the
        # combination away from the game.
        if self.trigger is not None:
            self.trigger.close()
        if self._thread is not None and self._thread.isRunning():
            # A delivery is posted to this thread, so waiting here has to keep the event
            # loop running or the request would wait for the very loop that is blocked.
            deadline = time.monotonic() + 2.0
            while self._thread.isRunning() and time.monotonic() < deadline:
                QApplication.processEvents()
                self._thread.wait(50)
        # An MCP server is third-party code in a child process: closing the window must
        # not leave it running behind an application the player has closed.
        self._close_mcp()
        # Closing the window must not leave a voice talking to an empty room.
        self._delivery.hide()

    def _close_mcp(self) -> None:
        """Stop every MCP server the pipeline started; safe when none did."""
        manager = getattr(self._pipeline, "mcp_if_started", None) if self._pipeline else None
        if manager is None:
            return
        try:
            manager.close()
        except Exception:  # a server that will not stop is a log line, not a failed close
            self._log.exception("closing the MCP servers failed")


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
    delivery: Any = None,
    path: str | Path | None = None,
    confirm: Callable[[str, str], bool] | None = None,
    tool_approver: ToolApprover | None = None,
    provider_factory: Callable[[], Any] | None = None,
    coach_probe: Callable[[], Any] | None = None,
) -> MainWindow:
    """Build the window with the live collaborators wired in."""
    return MainWindow(
        config,
        translator=translator,
        asker=asker,
        window_state=window_state or attached_state(config),
        frame_provider=frame_provider,
        delivery=delivery,
        path=path,
        confirm=confirm,
        tool_approver=tool_approver,
        provider_factory=provider_factory,
        coach_probe=coach_probe,
    )


__all__ = [
    "STATE_REFRESH_MS",
    "TAB_KEYS",
    "AskThread",
    "MainWindow",
    "ToolApprovalRequest",
    "ToolApprover",
    "attached_state",
    "create_window",
]
