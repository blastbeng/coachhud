"""First run: fair play, language, where the model runs, the window, the channel, the tools.

The walkthrough writes the user configuration and nothing else. It opens on the fair-play
notice, because the position of this app has to be read before anything is chosen, and it
will not go on until that notice is acknowledged; the acknowledgement is stored in
``app.fair_play_ack`` so the notice is shown once, not on every start.

The inference step is the one that decides what kind of app this is, so it is two large
cards and not a list of thirty provider ids: the **bundled local model** is preselected and
says plainly what it costs (a strong GPU, two GPUs recommended — the game on one, the model on
the other — and a CPU-only machine that works but is slow), next to an **external
provider** that needs no GPU and sends the screenshot to somebody else. Picking local then
offers one download; picking external asks for the provider and the key.

Every collaborator is injectable — the window list, the connection test, the key store and
the model installer — so the whole flow runs headless, offline and without a download.
"""

from __future__ import annotations

import copy
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from coachhud.capture import EnumerationError, Target, enumerate_windows, store_target
from coachhud.catalog import ProviderSpec, specs
from coachhud.config import Config, ConfigError
from coachhud.i18n import LANGUAGE_LABELS, Translator, available_languages
from coachhud.i18n import translator as make_translator
from coachhud.mcpclient import (
    MCPConfigError,
    MCPError,
    MCPManager,
    load_servers,
    mcp_enabled,
    validate_servers,
)
from coachhud.memory import memory_enabled
from coachhud.pipeline.availability import mcp_state, search_state
from coachhud.providers.keys import store_api_key
from coachhud.search import build_providers, search_enabled
from coachhud.ui.form import ChannelList, key_bounds, show_from_start

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDialog,
        QFormLayout,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSpinBox,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the walkthrough needs PySide6; install the runtime dependencies") from exc

Enumerator = Callable[[], Sequence[Target]]
Tester = Callable[[str, str], str]
MCPTester = Callable[[Config, str], str]
KeyStore = Callable[[str, str], None]
Progress = Callable[[int, int], None]
#: Asked between chunks by the downloader: True means stop and remove the ``.part``.
Cancel = Callable[[], bool]
Installer = Callable[[Config, object, Progress, Cancel], object]
Clock = Callable[[], float]


@dataclass(frozen=True)
class ModelPlan:
    """What the download will cost, resolved before the button is pressed.

    ``total`` is the byte size the repository publishes, ``partial`` what an interrupted
    attempt already left on disk, and ``detail`` the reason the size is unknown — the
    card shows it instead of a number, because a made-up size is worse than none.
    """

    total: int = 0
    partial: int = 0
    detail: str = ""


def plan_model(config: Config, entry: object) -> ModelPlan:
    """Ask the repository what installing ``entry`` would download; the default planner."""
    from coachhud.llamacpp.models import ModelManager

    manager = ModelManager(config)
    repo = str(getattr(entry, "repo", "") or "")
    if not repo:
        return ModelPlan(detail=getattr(entry, "id", "the entry has no repository"))
    plan = manager.plan(repo)
    return ModelPlan(total=plan.total_bytes, partial=manager.partial_bytes(entry))  # type: ignore[arg-type]


def progress_line(translator: Translator, done: int, total: int, elapsed: float) -> str:
    """Return the line under the bar: bytes, rate and the time left.

    A rate needs a window to mean anything, so under a fifth of a second only the bytes
    are reported; a percentage without a total is not reported at all.
    """
    from coachhud.llamacpp.models import human_size

    rate = done / elapsed if elapsed >= 0.2 and done > 0 else 0.0
    if total <= 0:
        if rate:
            return translator.text(
                "onboarding.local_model.progress_unknown",
                done=human_size(done),
                rate=human_size(rate),
            )
        return translator.text("onboarding.local_model.progress_bytes", done=human_size(done))
    if not rate:
        return translator.text(
            "onboarding.local_model.progress_start",
            done=human_size(done),
            total=human_size(total),
            percent=int(done * 100 / total),
        )
    return translator.text(
        "onboarding.local_model.progress",
        done=human_size(done),
        total=human_size(total),
        percent=int(done * 100 / total),
        rate=human_size(rate),
        eta=remaining_time((total - done) / rate),
    )


def remaining_time(seconds: float) -> str:
    """Return a countdown a person reads at a glance: ``2:05``, ``1:02:05``."""
    whole = int(max(0.0, seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


TARGET_ROLE = Qt.ItemDataRole.UserRole
#: Selection marks: shapes, not words, so they carry no catalogue entry.
SELECTED_MARK = "\u25cf"
UNSELECTED_MARK = "\u25cb"
FIRST_ATTACHMENT = "panel"
#: The provider a walkthrough with no useful configuration starts from: the bundled model.
DEFAULT_PROVIDER = "llamacpp-managed"
#: The provider the external branch opens on.
DEFAULT_EXTERNAL_PROVIDER = "openai"

#: The query the search test sends: a neutral string no provider has a reason to refuse.
SEARCH_TEST_QUERY = "coachhud search setup test"

#: Page indices, in the order the stack holds them.
FAIR_PLAY = 0
LANGUAGE = 1
INFERENCE = 2
LOCAL_MODEL = 3
PROVIDER = 4
WINDOW = 5
DELIVERY = 6
TOOLS = 7
PAGE_COUNT = 8


def describe_models(models: list[str]) -> str:
    """Return the connection-test sentence, translated and with the right plural form."""
    from coachhud import i18n

    listed = ", ".join(models[:6]) or "—"
    return i18n.tr("provider.test_ok", count=len(models), models=listed)


def probe_provider(provider_id: str, api_key: str) -> str:
    """List the models of a provider with an explicit key; the default connection test."""
    from coachhud.providers.registry import create

    probe = Config.defaults()
    probe.set("provider.id", provider_id)
    provider = create(probe, api_key=api_key.strip() or None)
    return describe_models(provider.list_models())


def install_model(
    config: Config, entry: object, progress: Progress, cancel: Cancel | None = None
) -> object:
    """Download one model entry into the user data directory; the default installer."""
    from coachhud.llamacpp.models import ModelManager

    manager = ModelManager(config)
    return manager.install(entry, accept_license=True, progress=progress, cancel=cancel)  # type: ignore[arg-type]


def test_mcp_server(config: Config, server_id: str) -> str:
    """Start one server, complete the handshake, read its tools and stop it."""
    return MCPManager(config).test(server_id)


class _OptionCard(QFrame):
    """One big choice: a title, an explanation, and the card itself is the control."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("hero")
        self.setProperty("selected", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._checked = False
        self.marker = QLabel(self)
        self.marker.setText(UNSELECTED_MARK)
        self.marker.setProperty("role", "strong")
        self.title = QLabel(self)
        self.title.setObjectName("cardTitle")
        self.title.setWordWrap(True)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.note.setProperty("role", "muted")
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self.marker, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.title, 1)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(6)
        body.addLayout(head)
        body.addWidget(self.note)

    def set_title(self, title: str, note: str) -> None:
        self.title.setText(title)
        self.note.setText(note)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        self._checked = bool(checked)
        self.marker.setText(SELECTED_MARK if checked else UNSELECTED_MARK)
        self.setProperty("selected", "true" if checked else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event: object) -> None:  # pragma: no cover - Qt callback
        self.clicked.emit()
        super().mouseReleaseEvent(event)  # type: ignore[arg-type]


class _InstallThread(QThread):
    """Download one model without freezing the walkthrough."""

    # Byte counts exceed a 32-bit Qt int on any real model, so the signal carries 64-bit
    # values instead of silently truncating a multi-gigabyte download.
    advanced = Signal("qlonglong", "qlonglong")
    finished_ok = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        installer: Installer,
        config: Config,
        entry: object,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._installer = installer
        self._config = config
        self._entry = entry
        #: Read by the downloader between chunks; setting it is the whole cancel.
        self._stop = False

    def stop(self) -> None:
        """Ask the transfer to end; the partial file is removed by the downloader."""
        self._stop = True

    @property
    def stopped(self) -> bool:
        return self._stop

    def run(self) -> None:  # pragma: no cover - exercised through the wizard
        from coachhud.llamacpp.models import DownloadCancelled

        try:
            record = self._installer(
                self._config, self._entry, self.advanced.emit, lambda: self._stop
            )
        except DownloadCancelled:
            self.cancelled.emit()
            return
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.finished_ok.emit(record)


class OnboardingWizard(QDialog):
    """The eight screens of the first run, in a stack the tests can walk through."""

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        enumerator: Enumerator | None = None,
        tester: Tester | None = None,
        key_store: KeyStore | None = None,
        catalog: Sequence[ProviderSpec] | None = None,
        installer: Installer | None = None,
        planner: Callable[[Config, object], ModelPlan] | None = None,
        clock: Clock | None = None,
        search_tester: Callable[[], str] | None = None,
        mcp_tester: MCPTester | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._enumerator = enumerator
        self._tester = tester or probe_provider
        self._key_store = key_store or store_api_key
        self._catalog = list(catalog) if catalog is not None else list(specs())
        self._installer = installer or install_model
        self._planner = planner or plan_model
        self._clock = clock or time.monotonic
        self._search_tester = search_tester
        self._mcp_tester = mcp_tester
        existing_servers = self.config.get("mcp.servers", []) or []
        self._mcp_servers: list[dict[str, object]] = [
            copy.deepcopy(table) for table in existing_servers if isinstance(table, dict)
        ]
        self._cached_targets: list[Target] = []
        self._keep_message = ""
        self._install_thread: _InstallThread | None = None
        self._installed = ""
        self._plan: ModelPlan | None = None
        self._started_at = 0.0
        self.completed = False

        self.setWindowTitle(self.translator.text("onboarding.title"))
        self.setObjectName("onboarding")
        self.resize(900, 700)
        self.setMinimumSize(760, 600)

        self.step_label = QLabel(self)
        self.step_label.setProperty("role", "muted")

        self.stack = QStackedWidget(self)
        # Every page scrolls inside the stack, as the settings dialog does. Without it the
        # dialog's minimum height is the tallest page at the current width, so a wrapped
        # pseudo-locale sentence is enough to make the platform force the window taller than
        # the size it was asked for.
        for page in (
            self._fair_play_page(),
            self._language_page(),
            self._inference_page(),
            self._local_model_page(),
            self._provider_page(),
            self._window_page(),
            self._delivery_page(),
            self._tools_page(),
        ):
            scroll = QScrollArea(self)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "warning")

        self.back_button = QPushButton(self.translator.text("onboarding.back"), self)
        self.back_button.setProperty("variant", "ghost")
        self.back_button.clicked.connect(self.previous_page)
        self.next_button = QPushButton(self.translator.text("onboarding.next"), self)
        self.next_button.setProperty("variant", "primary")
        self.next_button.setDefault(True)
        self.next_button.clicked.connect(self.next_page)
        self.cancel_button = QPushButton(self.translator.text("onboarding.cancel"), self)
        self.cancel_button.setProperty("variant", "ghost")
        self.cancel_button.clicked.connect(self.reject)

        footer = QFrame(self)
        footer.setObjectName("onboardingFooter")
        buttons = QHBoxLayout(footer)
        buttons.setContentsMargins(0, 10, 0, 0)
        buttons.setSpacing(10)
        buttons.addWidget(self.back_button)
        buttons.addWidget(self.step_label)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(self._header())
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.status)
        layout.addWidget(footer)

        self._sync_language(str(self.config.get("app.language", "en")))
        self._sync_inference("local")
        self._sync_provider(str(self.config.get("provider.id", "") or DEFAULT_EXTERNAL_PROVIDER))
        self._update_buttons()

    # ------------------------------------------------------------------- pieces
    def _header(self) -> QWidget:
        header = QWidget(self)
        mark = QLabel(self.translator.text("app.mark"), header)
        mark.setObjectName("brandMark")
        title = QLabel(self.translator.text("onboarding.title"), header)
        title.setProperty("role", "title")
        lead = QLabel(self.translator.text("onboarding.welcome.body"), header)
        lead.setProperty("role", "lead")
        lead.setWordWrap(True)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(title)
        text.addWidget(lead)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text, 1)
        return header

    def _page(self, title_key: str, body_key: str = "") -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        title = QLabel(self.translator.text(title_key))
        title.setProperty("role", "title")
        layout.addWidget(title)
        if body_key:
            body = QLabel(self.translator.text(body_key))
            body.setProperty("role", "lead")
            body.setWordWrap(True)
            layout.addWidget(body)
        return page, layout

    def _option_card(self, page: QWidget, title_key: str, note_key: str) -> _OptionCard:
        card = _OptionCard(page)
        card.set_title(self.translator.text(title_key), self.translator.text(note_key))
        return card

    # -------------------------------------------------------------------- pages
    def _fair_play_page(self) -> QWidget:
        page, layout = self._page("onboarding.fair_play.title")
        notice = QLabel(self.translator.text("onboarding.fair_play.body"), page)
        notice.setWordWrap(True)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        self.accept_box = QCheckBox(self.translator.text("onboarding.fair_play.accept"), page)
        layout.addWidget(notice)
        layout.addWidget(self.accept_box)
        layout.addStretch(1)
        return page

    def _language_page(self) -> QWidget:
        page, layout = self._page("onboarding.language.title", "onboarding.language.lead")
        self.language_buttons: dict[str, QPushButton] = {}
        grid = QGridLayout()
        grid.setSpacing(8)
        for index, code in enumerate(available_languages()):
            button = QPushButton(LANGUAGE_LABELS.get(code, code), page)
            button.setProperty("variant", "option")
            button.setCheckable(True)
            button.setMinimumHeight(46)
            button.clicked.connect(
                lambda _checked=False, selected=code: self.choose_language(selected)
            )
            self.language_buttons[code] = button
            grid.addWidget(button, index // 3, index % 3)
        layout.addLayout(grid)
        layout.addStretch(1)
        return page

    def _inference_page(self) -> QWidget:
        page, layout = self._page("onboarding.inference.title", "onboarding.inference.lead")
        self.local_card = self._option_card(
            page, "onboarding.inference.local", "onboarding.inference.local_note"
        )
        self.external_card = self._option_card(
            page, "onboarding.inference.external", "onboarding.inference.external_note"
        )
        # The card is the control: a duplicate button under each card is a second label
        # for the same choice and it reads like two different decisions.
        self.local_button = self.local_card
        self.external_button = self.external_card
        self.local_card.clicked.connect(lambda: self.choose_inference("local"))
        self.external_card.clicked.connect(lambda: self.choose_inference("external"))
        layout.addWidget(self.local_card)
        layout.addWidget(self.external_card)
        layout.addStretch(1)
        return page

    def _local_model_page(self) -> QWidget:
        page, layout = self._page("onboarding.local_model.title", "onboarding.local_model.lead")
        from coachhud.llamacpp.models import default_entry

        self.entry = default_entry()
        card = QFrame(page)
        card.setObjectName("card")
        self.model_title = QLabel(self.entry.id, card)
        self.model_title.setObjectName("cardTitle")
        self.model_detail = QLabel(
            self.translator.text(
                "onboarding.local_model.model",
                model=self.entry.repo or self.entry.id,
                vision=self.translator.text("onboarding.local_model.vision"),
            ),
            card,
        )
        self.model_detail.setWordWrap(True)
        self.model_detail.setProperty("role", "muted")
        self.model_note = QLabel(self.translator.text("onboarding.local_model.vision_note"), card)
        self.model_note.setWordWrap(True)
        self.model_note.setProperty("role", "warning")
        self.license_note = QLabel(
            self.translator.text("onboarding.local_model.license", license=self.entry.license), card
        )
        self.license_note.setWordWrap(True)
        self.license_note.setProperty("role", "muted")
        # The size belongs on the card, before the click: a multi-gigabyte transfer with no
        # number in front of it is an unknown wait, and the resume line is what makes the
        # second attempt read as a continuation instead of a restart.
        self.model_size = QLabel(page)
        self.model_size.setWordWrap(True)
        self.model_size.setProperty("role", "strong")
        self.model_resume = QLabel(page)
        self.model_resume.setWordWrap(True)
        self.model_resume.setProperty("role", "muted")
        body = QVBoxLayout(card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(6)
        body.addWidget(self.model_title)
        body.addWidget(self.model_detail)
        body.addWidget(self.model_note)
        body.addWidget(self.license_note)
        body.addWidget(self.model_size)
        body.addWidget(self.model_resume)

        self.download_button = QPushButton(
            self.translator.text("onboarding.local_model.download"), page
        )
        self.download_button.setProperty("variant", "primary")
        self.download_button.clicked.connect(self.download_model)
        self.stop_download = QPushButton(
            self.translator.text("onboarding.local_model.cancel"), page
        )
        self.stop_download.setProperty("variant", "ghost")
        self.stop_download.setVisible(False)
        self.stop_download.clicked.connect(self.cancel_download)
        self.later_button = QPushButton(self.translator.text("onboarding.local_model.later"), page)
        self.later_button.setProperty("variant", "ghost")
        self.later_button.clicked.connect(lambda: self.next_page())
        self.progress = QProgressBar(page)
        self.progress.setVisible(False)
        self.progress.setRange(0, 100)
        self.install_status = QLabel(page)
        self.install_status.setWordWrap(True)
        self.install_status.setProperty("role", "muted")

        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addWidget(self.download_button)
        actions.addWidget(self.stop_download)
        actions.addWidget(self.later_button)
        actions.addStretch(1)

        layout.addWidget(card)
        layout.addLayout(actions)
        layout.addWidget(self.progress)
        layout.addWidget(self.install_status)
        layout.addStretch(1)
        return page

    def _provider_page(self) -> QWidget:
        page, layout = self._page("onboarding.provider.title", "onboarding.provider.body")
        self.provider = QComboBox(page)
        for spec in self._catalog:
            self.provider.addItem(
                self.translator.text(
                    "onboarding.provider.item", label=spec.label, id=spec.id, tier=spec.tier
                ),
                spec.id,
            )
        self.provider.currentIndexChanged.connect(self._on_provider_changed)
        self.tier_note = QLabel(page)
        self.tier_note.setWordWrap(True)
        self.tier_note.setProperty("role", "warning")
        self.key_body = QLabel(page)
        self.key_body.setWordWrap(True)
        self.key_body.setProperty("role", "muted")
        self.key = QLineEdit(page)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText(self.translator.text("onboarding.key.placeholder"))
        self.test_button = QPushButton(self.translator.text("onboarding.key.test"), page)
        self.test_button.clicked.connect(self.test_connection)
        self.key_status = QLabel(self.translator.text("onboarding.key.optional"), page)
        self.key_status.setWordWrap(True)
        self.key_status.setProperty("role", "muted")
        layout.addWidget(self.provider)
        layout.addWidget(self.tier_note)
        layout.addWidget(self.key_body)
        layout.addWidget(self.key)
        layout.addWidget(self.test_button)
        layout.addWidget(self.key_status)
        layout.addStretch(1)
        return page

    def _window_page(self) -> QWidget:
        page, layout = self._page("onboarding.window.title", "onboarding.window.body")
        self.windows = QListWidget(page)
        self.windows.setAccessibleName(self.translator.text("onboarding.window.title"))
        self.refresh_button = QPushButton(self.translator.text("onboarding.window.refresh"), page)
        self.refresh_button.clicked.connect(self.refresh_windows)
        self.window_status = QLabel(page)
        self.window_status.setWordWrap(True)
        self.window_status.setProperty("role", "muted")
        layout.addWidget(self.windows, 1)
        layout.addWidget(self.refresh_button)
        layout.addWidget(self.window_status)
        return page

    def _delivery_page(self) -> QWidget:
        page, layout = self._page("onboarding.delivery.title", "onboarding.delivery.body")
        self.channels = ChannelList(self.config, translator=self.translator, parent=page)
        layout.addWidget(self.channels)

        # Cadence is the other half of "how the coach talks to me": the channel list says
        # where the advice appears, these two say how often the app looks and how often it is
        # allowed to speak. They show the values the configuration already holds — the
        # factory defaults on a first run — so a player who leaves them alone gets the slow
        # tick, and a player who wants a coach that reacts faster does not have to find the
        # settings dialog to say so.
        effective = self.config.effective()
        cadence = QFrame(page)
        cadence.setObjectName("onboardingCadence")
        body = QVBoxLayout(cadence)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(8)
        heading = QLabel(self.translator.text("onboarding.delivery.cadence"), cadence)
        heading.setProperty("role", "strong")
        body.addWidget(heading)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        self.interval = QSpinBox(cadence)
        self.interval.setObjectName("onboardingInterval")
        self.interval.setRange(*key_bounds("coach", "tick_interval_s"))
        self.interval.setValue(int(effective.get("coach.tick_interval_s", 4) or 4))
        interval_label = QLabel(self.translator.text("onboarding.delivery.interval"), cadence)
        interval_label.setWordWrap(True)
        interval_label.setBuddy(self.interval)

        self.gap = QSpinBox(cadence)
        self.gap.setObjectName("onboardingGap")
        self.gap.setRange(*key_bounds("coach", "advice_min_gap_s"))
        self.gap.setValue(int(effective.get("coach.advice_min_gap_s", 45) or 45))
        gap_label = QLabel(self.translator.text("onboarding.delivery.gap"), cadence)
        gap_label.setWordWrap(True)
        gap_label.setBuddy(self.gap)

        grid.addWidget(interval_label, 0, 0)
        grid.addWidget(self.interval, 0, 1)
        grid.addWidget(gap_label, 1, 0)
        grid.addWidget(self.gap, 1, 1)
        grid.setColumnStretch(0, 1)
        body.addLayout(grid)

        hint = QLabel(self.translator.text("onboarding.delivery.cadence_hint"), cadence)
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        body.addWidget(hint)

        layout.addWidget(cadence)
        layout.addStretch(1)
        return page

    def _tools_page(self) -> QWidget:
        page, layout = self._page("onboarding.optional.title", "onboarding.optional.body")
        text = self.translator.text
        self.search = QCheckBox(text("onboarding.optional.search"), page)
        self.memory = QCheckBox(text("onboarding.optional.memory"), page)
        self.mcp = QCheckBox(text("onboarding.optional.mcp"), page)
        # The disclosure shows the real defaults: search and memory arrive switched on,
        # MCP stays off until a server exists. One click disables either of the two.
        effective = self.config.effective()
        self.search.setChecked(search_enabled(effective))
        self.memory.setChecked(memory_enabled(effective))
        self.mcp.setChecked(mcp_enabled(effective))

        # "On" is not the same as "working": search ships enabled and needs a backend, and
        # the first run is where the player can give it one instead of discovering it later
        # from a log. The line below the switch says which of the two it is.
        self.search_state = QLabel(page)
        self.search_state.setObjectName("onboardingSearchState")
        self.search_state.setWordWrap(True)
        self.search_state.setProperty("role", "muted")

        self.configure_search = QPushButton(text("onboarding.optional.configure_search"), page)
        self.configure_search.setObjectName("onboardingConfigureSearch")
        self.configure_search.setToolTip(text("onboarding.optional.configure_search_hint"))
        self.configure_search.clicked.connect(self.reveal_search_setup)

        self.search_setup = QFrame(page)
        self.search_setup.setObjectName("onboardingSearchSetup")
        self.search_setup.setVisible(False)
        self.search_url = QLineEdit(self.search_setup)
        self.search_url.setObjectName("onboardingSearchUrl")
        self.search_url.setPlaceholderText(text("search.url_placeholder"))
        self.search_url.setClearButtonEnabled(True)
        self.search_url.setAccessibleName(text("search.url"))
        show_from_start(self.search_url, str(effective.get("search.searxng_url", "") or ""))
        self.search_url.textChanged.connect(lambda _value: self.refresh_search_state())
        self.search_test = QPushButton(text("search.test"), self.search_setup)
        self.search_test.setObjectName("onboardingSearchTest")
        self.search_test.clicked.connect(self.test_search)
        self.search_status = QLabel(self.search_setup)
        self.search_status.setObjectName("onboardingSearchStatus")
        self.search_status.setWordWrap(True)
        setup_row = QHBoxLayout()
        setup_row.setSpacing(8)
        setup_row.addWidget(self.search_url, 1)
        setup_row.addWidget(self.search_test)
        setup_body = QVBoxLayout(self.search_setup)
        setup_body.setContentsMargins(12, 10, 12, 10)
        setup_body.setSpacing(6)
        setup_body.addLayout(setup_row)
        setup_body.addWidget(self.search_status)

        # MCP is the third switch and the only one that ships off. A server is third-party
        # code, so the step says what the switch means right now and offers the one form a
        # first run needs: add a server and test its handshake, or leave it for later.
        self.mcp_state = QLabel(page)
        self.mcp_state.setObjectName("onboardingMcpState")
        self.mcp_state.setWordWrap(True)
        self.mcp_state.setProperty("role", "muted")

        self.configure_mcp = QPushButton(text("onboarding.optional.configure_mcp"), page)
        self.configure_mcp.setObjectName("onboardingConfigureMcp")
        self.configure_mcp.setToolTip(text("onboarding.optional.configure_mcp_hint"))
        self.configure_mcp.clicked.connect(self.reveal_mcp_setup)

        self.mcp_setup = QFrame(page)
        self.mcp_setup.setObjectName("onboardingMcpSetup")
        self.mcp_setup.setVisible(False)
        self.mcp_id = QLineEdit(self.mcp_setup)
        self.mcp_id.setObjectName("onboardingMcpId")
        self.mcp_id.setPlaceholderText(text("onboarding.optional.mcp_id_hint"))
        self.mcp_id.setAccessibleName(text("mcp.field_id"))
        self.mcp_transport = QComboBox(self.mcp_setup)
        self.mcp_transport.setObjectName("onboardingMcpTransport")
        self.mcp_transport.addItems(("stdio", "http", "sse"))
        self.mcp_transport.setAccessibleName(text("mcp.field_transport"))
        self.mcp_command = QLineEdit(self.mcp_setup)
        self.mcp_command.setObjectName("onboardingMcpCommand")
        self.mcp_command.setPlaceholderText(text("mcp.command_hint"))
        self.mcp_command.setAccessibleName(text("mcp.field_command"))
        self.mcp_args = QLineEdit(self.mcp_setup)
        self.mcp_args.setObjectName("onboardingMcpArgs")
        self.mcp_args.setPlaceholderText(text("mcp.args_hint"))
        self.mcp_args.setAccessibleName(text("mcp.field_args"))
        self.mcp_url = QLineEdit(self.mcp_setup)
        self.mcp_url.setObjectName("onboardingMcpUrl")
        self.mcp_url.setPlaceholderText(text("mcp.url_placeholder"))
        self.mcp_url.setAccessibleName(text("mcp.field_url"))
        self.mcp_enable = QCheckBox(text("onboarding.optional.mcp_enable"), self.mcp_setup)
        self.mcp_enable.setObjectName("onboardingMcpEnable")
        self.mcp_add = QPushButton(text("onboarding.optional.mcp_add"), self.mcp_setup)
        self.mcp_add.setObjectName("onboardingMcpAdd")
        self.mcp_add.clicked.connect(self.add_mcp_server)
        self.mcp_test = QPushButton(text("onboarding.optional.mcp_test"), self.mcp_setup)
        self.mcp_test.setObjectName("onboardingMcpTest")
        self.mcp_test.clicked.connect(self.test_mcp_server)
        self.mcp_status = QLabel(self.mcp_setup)
        self.mcp_status.setObjectName("onboardingMcpStatus")
        self.mcp_status.setWordWrap(True)

        mcp_form = QFormLayout()
        mcp_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        mcp_form.setContentsMargins(0, 0, 0, 0)
        mcp_form.setSpacing(8)
        for label_key, field in (
            ("mcp.field_id", self.mcp_id),
            ("mcp.field_transport", self.mcp_transport),
            ("mcp.field_command", self.mcp_command),
            ("mcp.field_args", self.mcp_args),
            ("mcp.field_url", self.mcp_url),
        ):
            caption = QLabel(text(label_key), self.mcp_setup)
            caption.setWordWrap(True)
            caption.setBuddy(field)
            mcp_form.addRow(caption, field)
        mcp_form.addRow(self.mcp_enable)
        mcp_buttons = QHBoxLayout()
        mcp_buttons.setSpacing(8)
        mcp_buttons.addWidget(self.mcp_add)
        mcp_buttons.addWidget(self.mcp_test)
        mcp_buttons.addStretch(1)
        mcp_body = QVBoxLayout(self.mcp_setup)
        mcp_body.setContentsMargins(12, 10, 12, 10)
        mcp_body.setSpacing(6)
        mcp_body.addLayout(mcp_form)
        mcp_body.addLayout(mcp_buttons)
        mcp_body.addWidget(self.mcp_status)

        layout.addWidget(self.search)
        layout.addWidget(self.search_state)
        layout.addWidget(self.configure_search)
        layout.addWidget(self.search_setup)
        layout.addWidget(self.memory)
        layout.addWidget(self.mcp)
        layout.addWidget(self.mcp_state)
        layout.addWidget(self.configure_mcp)
        layout.addWidget(self.mcp_setup)
        layout.addStretch(1)
        self.search.toggled.connect(lambda _checked: self.refresh_search_state())
        self.mcp.toggled.connect(lambda _checked: self.refresh_mcp_state())
        self.mcp_transport.currentTextChanged.connect(self._sync_mcp_transport)
        self.refresh_search_state()
        self._sync_mcp_transport(self.mcp_transport.currentText())
        self.refresh_mcp_state()
        return page

    def reveal_search_setup(self) -> bool:
        """Show the SearXNG field and its test; return whether it is visible now."""
        self.search_setup.setVisible(True)
        self.search_url.setFocus()
        return True

    def search_probe_config(self) -> Config:
        """Return the configuration the page describes right now, without writing it.

        The URL typed here is applied to a copy, so the state line and the test button tell
        the truth about what the player is looking at instead of about the saved file.
        """
        probe = Config(self.config.to_dict())
        typed = self.search_url.text().strip()
        if typed:
            probe.set("search.searxng_url", typed)
        probe.set("search.enabled", self.search.isChecked())
        return probe.effective()

    def refresh_search_state(self) -> str:
        """Say what the switch means right now: off, needs a backend, or ready with which.

        A fresh install is exactly the middle case — search is on and unusable — and saying
        "on" without saying that would leave the player with a tool that reports ``needs
        setup`` on every ask and no hint about what to do. The sentence comes from
        :func:`coachhud.pipeline.availability.search_state`, the same state the badge, the
        ask and ``--doctor`` read, so the first run cannot promise what the product will not
        do.
        """
        text = self.translator.text
        config = self.search_probe_config()
        state = search_state(config)
        if not self.search.isChecked():
            message = text("onboarding.optional.search_off")
        elif state.needs_setup:
            message = text("onboarding.optional.search_needs_backend", reason=state.reason)
        else:
            usable = [slot.name for slot in build_providers(config) if slot.usable]
            message = text("onboarding.optional.search_ready", providers=", ".join(usable))
        self.search_state.setText(message)
        self.configure_search.setVisible(self.search.isChecked())
        return message

    def test_search(self) -> str:
        """Run one query through the chain as configured; return the sentence shown."""
        text = self.translator.text
        try:
            detail = (
                self._search_tester() if self._search_tester is not None else self.run_search_test()
            )
        except Exception as exc:  # a failing test must never close the wizard
            detail = text("search.failed", detail=f"{type(exc).__name__}: {exc}")
        self.search_status.setText(detail)
        self.refresh_search_state()
        return detail

    def run_search_test(self) -> str:
        """Query the chain once and report the hit count, or the state that blocks it."""
        from coachhud.search import SearchService

        service = SearchService(self.search_probe_config())
        bundle = service.search(SEARCH_TEST_QUERY, max_results=3, use_cache=False)
        if bundle.empty:
            notes = "; ".join(bundle.notes) or self.translator.text("search.check_chain")
            return self.translator.text("search.no_hit", notes=notes)
        return self.translator.text("search.test_ok", detail=bundle.describe())

    def reveal_mcp_setup(self) -> bool:
        """Show the MCP server form; return whether it is visible now."""
        self.mcp_setup.setVisible(True)
        self.mcp_id.setFocus()
        return True

    def _sync_mcp_transport(self, transport: str) -> None:
        """Enable the fields the chosen transport uses and disable the other pair."""
        stdio = transport == "stdio"
        self.mcp_command.setEnabled(stdio)
        self.mcp_args.setEnabled(stdio)
        self.mcp_url.setEnabled(not stdio)

    def _mcp_probe_servers(self, extra: dict[str, object] | None = None) -> list[dict[str, object]]:
        """Return the saved servers plus the form's candidate, replacing its same id."""
        servers = [copy.deepcopy(server) for server in self._mcp_servers]
        if extra is not None:
            for index, server in enumerate(servers):
                if server.get("id") == extra.get("id"):
                    servers[index] = copy.deepcopy(extra)
                    break
            else:
                servers.append(copy.deepcopy(extra))
        return servers

    def mcp_probe_config(self) -> Config:
        """Return the configuration the MCP block describes right now, without writing it."""
        probe = Config(self.config.to_dict())
        probe.section("mcp")["servers"] = self._mcp_probe_servers()
        probe.section("mcp")["enabled"] = self.mcp.isChecked()
        return probe.effective()

    def refresh_mcp_state(self) -> str:
        """Say what the MCP switch means right now: off, needs setup, or ready with which."""
        text = self.translator.text
        config = self.mcp_probe_config()
        state = mcp_state(config)
        if not self.mcp.isChecked():
            message = text("onboarding.optional.mcp_off")
        elif state.needs_setup:
            message = text("onboarding.optional.mcp_needs_setup", reason=state.reason)
        else:
            try:
                specs = load_servers(config.get("mcp.servers", []))
            except MCPConfigError:
                specs = []
            enabled = ", ".join(spec.id for spec in specs if spec.enabled)
            message = text("onboarding.optional.mcp_ready", servers=enabled)
        self.mcp_state.setText(message)
        self.configure_mcp.setVisible(self.mcp.isChecked())
        if not self.mcp.isChecked():
            self.mcp_setup.setVisible(False)
        return message

    def _fresh_mcp_id(self) -> str:
        taken = {str(server.get("id", "")) for server in self._mcp_servers}
        candidate = "server"
        index = 1
        while candidate in taken:
            index += 1
            candidate = f"server-{index}"
        return candidate

    def mcp_candidate(self) -> tuple[dict[str, object], list[str]]:
        """Return the server the form describes and every problem validation found."""
        typed_id = self.mcp_id.text().strip().lower()
        transport = self.mcp_transport.currentText()
        command = self.mcp_command.text().strip()
        if not typed_id and command:
            typed_id = command.split()[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        server_id = re.sub(r"[^a-z0-9_-]+", "-", typed_id).strip("-_")[:64]
        if not server_id:
            server_id = self._fresh_mcp_id()
        elif not server_id[0].isalnum():
            server_id = f"s-{server_id}"[:64]
        args = [item.strip() for item in self.mcp_args.text().split(",") if item.strip()]
        fields: dict[str, object] = {
            "id": server_id,
            "transport": transport,
            "command": command if transport == "stdio" else "",
            "args": args if transport == "stdio" else [],
            "url": self.mcp_url.text().strip() if transport != "stdio" else "",
            "enabled": self.mcp_enable.isChecked(),
        }
        server: dict[str, object] = {
            "id": server_id,
            "label": "",
            "transport": transport,
            "command": command if transport == "stdio" else "",
            "args": args if transport == "stdio" else [],
            "env": {},
            "cwd": "",
            "url": self.mcp_url.text().strip() if transport != "stdio" else "",
            "headers": {},
            "enabled": self.mcp_enable.isChecked(),
            "startup": "on_demand",
            "timeout_s": 30.0,
            "allowlist_mode": False,
            "exclude": [],
            "max_output_chars": 4000,
            "note": "",
            "tools": {},
        }
        existing = next(
            (copy.deepcopy(item) for item in self._mcp_servers if item.get("id") == server_id), None
        )
        if existing is not None:
            # The form edits the transport, the endpoint and the enable flag only: keep the
            # headers, environment, tools and policies the server already carries.
            existing.update(fields)
            server = existing
        problems = validate_servers([server])
        return server, problems

    def add_mcp_server(self) -> str:
        """Validate the form and store the server in the list; return the status line."""
        text = self.translator.text
        server, problems = self.mcp_candidate()
        if problems:
            message = text("onboarding.optional.mcp_invalid", detail="; ".join(problems[:3]))
            self.mcp_status.setText(message)
            return message
        server_id = str(server["id"])
        for index, existing in enumerate(self._mcp_servers):
            if existing.get("id") == server_id:
                self._mcp_servers[index] = server
                break
        else:
            self._mcp_servers.append(server)
        message = text("onboarding.optional.mcp_added", id=server_id)
        self.mcp_status.setText(message)
        self.refresh_mcp_state()
        return message

    def test_mcp_server(self) -> str:
        """Test the server the form describes, without saving it; return the status line."""
        text = self.translator.text
        server, problems = self.mcp_candidate()
        if problems:
            message = text("onboarding.optional.mcp_invalid", detail="; ".join(problems[:3]))
            self.mcp_status.setText(message)
            return message
        probe = Config(self.config.to_dict())
        probe.section("mcp")["servers"] = self._mcp_probe_servers(server)
        probe.section("mcp")["enabled"] = True
        probe = probe.effective()
        server_id = str(server["id"])
        try:
            if self._mcp_tester is not None:
                message = self._mcp_tester(probe, server_id)
            else:
                message = test_mcp_server(probe, server_id)
        except (MCPConfigError, MCPError) as exc:
            message = text("mcp.failed", detail=str(exc))
        except Exception as exc:  # a failing test must never close the wizard
            message = text("mcp.failed", detail=f"{type(exc).__name__}: {exc}")
        self.mcp_status.setText(message)
        return message

    # ------------------------------------------------------------- navigation
    @property
    def index(self) -> int:
        """Return the page currently shown."""
        return self.stack.currentIndex()

    @property
    def inference(self) -> str:
        """Return ``local`` or ``external``, the choice that decides the whole app."""
        return "local" if self.local_button.isChecked() else "external"

    def _forward(self) -> int:
        """Return the page after the current one, honouring the inference branch."""
        if self.index == INFERENCE:
            return LOCAL_MODEL if self.inference == "local" else PROVIDER
        order = {
            FAIR_PLAY: LANGUAGE,
            LANGUAGE: INFERENCE,
            LOCAL_MODEL: WINDOW,
            PROVIDER: WINDOW,
            WINDOW: DELIVERY,
            DELIVERY: TOOLS,
        }
        return order.get(self.index, self.index)

    def _backward(self) -> int:
        """Return the page before the current one, honouring the inference branch."""
        if self.index == WINDOW:
            return LOCAL_MODEL if self.inference == "local" else PROVIDER
        order = {
            LANGUAGE: FAIR_PLAY,
            INFERENCE: LANGUAGE,
            LOCAL_MODEL: INFERENCE,
            PROVIDER: INFERENCE,
            DELIVERY: WINDOW,
            TOOLS: DELIVERY,
        }
        return order.get(self.index, self.index)

    def _path(self) -> tuple[int, ...]:
        """Return the screens this walkthrough path shows, in the order it visits them.

        The inference branch picks the fourth screen (the download or the provider card);
        both paths show the same number of screens, so the counter is honest on both and
        never skips a number or ends past its total.
        """
        branch = LOCAL_MODEL if self.inference == "local" else PROVIDER
        return (FAIR_PLAY, LANGUAGE, INFERENCE, branch, WINDOW, DELIVERY, TOOLS)

    def _visible_steps(self) -> int:
        """Return how many screens this path shows, so the counter is honest."""
        return len(self._path())

    def _step_number(self) -> int:
        """Return the 1-based ordinal of the current page along the visible path."""
        path = self._path()
        return path.index(self.index) + 1 if self.index in path else 1

    def _update_buttons(self) -> None:
        last = self.index == TOOLS
        self.step_label.setText(
            self.translator.text(
                "onboarding.step", index=self._step_number(), total=self._visible_steps()
            )
        )
        self.back_button.setEnabled(self.index != FAIR_PLAY)
        self.next_button.setText(
            self.translator.text("onboarding.finish")
            if last
            else self.translator.text("onboarding.next")
        )

    def _problem(self) -> str:
        """Return the reason this page cannot be left, or an empty string."""
        if self.index == FAIR_PLAY and not self.accept_box.isChecked():
            return self.translator.text("onboarding.fair_play.required")
        if self.index == DELIVERY and not self.channels.checked():
            return self.translator.text("channels.none")
        return ""

    def next_page(self) -> bool:
        """Advance one page, or finish; return False when the page is not complete."""
        problem = self._problem()
        self.status.setText(problem)
        if problem:
            return False
        if self.index == TOOLS:
            return self.finish()
        target = self._forward()
        self.stack.setCurrentIndex(target)
        if target == WINDOW and self.windows.count() == 0:
            self.refresh_windows()
        if target == LOCAL_MODEL:
            # Resolved on the visit, not at construction: a walkthrough abandoned on the
            # inference step must not have asked the network anything.
            self.resolve_plan()
        self._update_buttons()
        return True

    def previous_page(self) -> bool:
        """Go back one page; return False when already on the first one."""
        if self.index == FAIR_PLAY:
            return False
        self.stack.setCurrentIndex(self._backward())
        self.status.setText("")
        self._update_buttons()
        return True

    # --------------------------------------------------------------- selection
    def choose_language(self, code: str) -> str:
        """Select one UI language and return it."""
        for key, button in self.language_buttons.items():
            button.setChecked(key == code)
        return code

    def selected_language(self) -> str:
        """Return the language currently selected in the grid."""
        for code, button in self.language_buttons.items():
            if button.isChecked():
                return code
        return "en"

    def choose_inference(self, choice: str) -> str:
        """Select ``local`` or ``external``; the two cards follow the choice."""
        local = choice == "local"
        self.local_button.setChecked(local)
        self.external_button.setChecked(not local)
        for card, selected in ((self.local_card, local), (self.external_card, not local)):
            card.setProperty("selected", "true" if selected else "false")
            card.style().unpolish(card)
            card.style().polish(card)
        self._update_buttons()
        return "local" if local else "external"

    def _sync_language(self, code: str) -> None:
        self.choose_language(code if code in self.language_buttons else "en")

    def _sync_inference(self, choice: str) -> None:
        self.choose_inference(choice)

    def _sync_provider(self, provider_id: str) -> None:
        position = self.provider.findData(str(provider_id))
        if position < 0:
            position = self.provider.findData(DEFAULT_EXTERNAL_PROVIDER)
        self.provider.setCurrentIndex(max(0, position))
        self._on_provider_changed()

    def _on_provider_changed(self) -> None:
        spec = self.selected_spec()
        if spec is None:
            return
        self.tier_note.setText(
            self.translator.text("onboarding.provider.tier_c") if spec.tier == "C" else ""
        )
        variable = spec.api_key_env or "—"
        self.key_body.setText(
            self.translator.text("onboarding.key.body", provider=spec.label, variable=variable)
        )

    def selected_spec(self) -> ProviderSpec | None:
        """Return the catalog entry the provider combo points at."""
        provider_id = str(self.provider.currentData() or "")
        return next((spec for spec in self._catalog if spec.id == provider_id), None)

    def selected_target(self) -> Target | None:
        """Return the window the user picked, if any."""
        item = self.windows.currentItem()
        if item is None:
            return None
        index = int(item.data(TARGET_ROLE))
        targets = list(self._cached_targets)
        return targets[index] if 0 <= index < len(targets) else None

    def refresh_windows(self) -> list[Target]:
        """List the attachable windows through the injected or the real enumerator."""
        self.windows.clear()
        try:
            targets = (
                list(self._enumerator())
                if self._enumerator is not None
                else list(enumerate_windows(self.config))
            )
        except (EnumerationError, OSError) as exc:
            self._cached_targets = []
            self.window_status.setText(self.translator.text("capture.unavailable", detail=str(exc)))
            return []
        self._cached_targets = targets
        for index, target in enumerate(targets):
            item = QListWidgetItem(target.describe())
            item.setData(TARGET_ROLE, index)
            self.windows.addItem(item)
        # No window is preselected: attaching is an explicit choice the player makes in
        # the list, never one this page makes on their behalf.
        self.windows.clearSelection()
        if targets:
            self.window_status.setText("")
        else:
            self.window_status.setText(self.translator.text("capture.none"))
        return targets

    def test_connection(self) -> str:
        """Probe the chosen provider with the typed key; return what happened."""
        spec = self.selected_spec()
        if spec is None:
            self.key_status.setText(self.translator.text("onboarding.provider.title"))
            return ""
        self.key_status.setText(self.translator.text("onboarding.key.testing"))
        try:
            detail = self._tester(spec.id, self.key.text().strip())
        except Exception as exc:  # a failing probe must not close the window
            detail = f"{type(exc).__name__}: {exc}"
            self.key_status.setProperty("role", "error")
        else:
            self.key_status.setProperty("role", "success")
        self.key_status.setText(detail)
        self.key_status.style().unpolish(self.key_status)
        self.key_status.style().polish(self.key_status)
        return detail

    # ------------------------------------------------------------------ model
    def resolve_plan(self, *, refresh: bool = False) -> ModelPlan:
        """Ask what this download costs and put the answer on the card, once per visit."""
        if self._plan is not None and not refresh:
            return self._plan
        try:
            plan = self._planner(self.config, self.entry)
        except Exception as exc:  # an unreachable repository is a sentence, not a crash
            plan = ModelPlan(detail=f"{type(exc).__name__}: {exc}")
        self._plan = plan
        self.model_size.setText(self._plan_text(plan))
        self.model_resume.setText(self._resume_text(plan))
        return plan

    def _plan_text(self, plan: ModelPlan) -> str:
        if plan.total:
            from coachhud.llamacpp.models import human_size

            return self.translator.text("onboarding.local_model.size", size=human_size(plan.total))
        return self.translator.text(
            "onboarding.local_model.size_unknown", detail=plan.detail or "—"
        )

    def _resume_text(self, plan: ModelPlan) -> str:
        if not plan.partial:
            return ""
        from coachhud.llamacpp.models import human_size

        return self.translator.text("onboarding.local_model.resume", size=human_size(plan.partial))

    def download_model(self) -> _InstallThread | None:
        """Start the one-click download of the default model; return its thread."""
        if self._install_thread is not None and self._install_thread.isRunning():
            return None
        self.download_button.setEnabled(False)
        self.stop_download.setEnabled(True)
        self.stop_download.setVisible(True)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.install_status.setProperty("role", "muted")
        self.install_status.setText(self.translator.text("onboarding.local_model.downloading"))
        self._started_at = self._clock()
        self._install_thread = _InstallThread(self._installer, self.config, self.entry, self)
        self._install_thread.advanced.connect(self._on_progress)
        self._install_thread.finished_ok.connect(self._on_installed)
        self._install_thread.failed.connect(self._on_install_failed)
        self._install_thread.cancelled.connect(self._on_download_cancelled)
        self._install_thread.start()
        return self._install_thread

    def cancel_download(self) -> bool:
        """Ask the running transfer to stop; return False when nothing is in flight."""
        if self._install_thread is None or not self._install_thread.isRunning():
            return False
        self._install_thread.stop()
        self.stop_download.setEnabled(False)
        self.install_status.setText(self.translator.text("onboarding.local_model.cancelling"))
        return True

    def _stop_download(self) -> None:
        """End a transfer before the window goes away; the ``.part`` file goes with it."""
        if self._install_thread is not None and self._install_thread.isRunning():
            self._install_thread.stop()
            self._install_thread.wait(5000)

    def _status(self, key: str, role: str, **values: object) -> None:
        self.install_status.setProperty("role", role)
        self.install_status.setText(self.translator.text(key, **values))
        self.install_status.style().unpolish(self.install_status)
        self.install_status.style().polish(self.install_status)

    def _on_progress(self, done: int, total: int) -> None:
        elapsed = max(0.0, self._clock() - self._started_at)
        self.install_status.setText(progress_line(self.translator, done, total, elapsed))
        if total <= 0:
            self.progress.setRange(0, 0)
            return
        self.progress.setRange(0, 100)
        self.progress.setValue(int(done * 100 / total))

    def _on_installed(self, record: object) -> None:
        self._installed = str(getattr(record, "id", self.entry.id))
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.stop_download.setVisible(False)
        self.download_button.setEnabled(True)
        self._status("onboarding.local_model.installed", "success", model=self._installed)

    def _on_download_cancelled(self) -> None:
        # Nothing to undo but the line that promised a size: the partial file is gone, so
        # the resume note is cleared and the button is ready for a fresh attempt.
        self.progress.setVisible(False)
        self.stop_download.setVisible(False)
        self.download_button.setEnabled(True)
        self.model_resume.setText("")
        self._status("onboarding.local_model.cancelled", "muted")

    def _on_install_failed(self, detail: str) -> None:
        # A download that fails is a state: the walkthrough stays usable and the model
        # can be fetched later from the settings, so nothing is reverted.
        self.download_button.setEnabled(True)
        self.stop_download.setVisible(False)
        self.progress.setVisible(False)
        self._status("onboarding.local_model.failed", "error", detail=detail)

    # ------------------------------------------------------------------- write
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write every answer into the configuration and return it."""
        target = config if config is not None else self.config
        target.set("app.language", self.selected_language())

        if self.inference == "local":
            # The bundled model: the provider id is static, the base URL and the key are
            # resolved at runtime by the server manager.
            target.set("provider.id", DEFAULT_PROVIDER)
            target.set("provider.model", "")
            target.set("provider.api_key_storage", "keyring")
        else:
            spec = self.selected_spec()
            if spec is not None:
                target.set("provider.id", spec.id)
                if spec.api_key_env:
                    target.set("provider.api_key_env", spec.api_key_env)
                key = self.key.text().strip()
                if key:
                    try:
                        self._key_store(spec.id, key)
                    except Exception as exc:  # a locked or missing keyring must not block setup
                        self._keep_message = self.translator.text(
                            "onboarding.key.failed", detail=str(exc)
                        )
                        self.status.setText(self._keep_message)
                    else:
                        target.set("provider.api_key_storage", "keyring")

        window = self.selected_target()
        if window is not None:
            store_target(target, window)

        channels = self.channels.checked() or [FIRST_ATTACHMENT]
        target.set("delivery.channels", channels)
        # Cadence is a coaching key, not a delivery one, but it is answered on the delivery
        # step: the pace of the advice belongs with the place it appears, and a first run
        # that leaves it alone keeps the factory values it was shown.
        target.set("coach.tick_interval_s", self.interval.value())
        target.set("coach.advice_min_gap_s", self.gap.value())
        if not target.get("app.safe_mode"):
            target.set("search.enabled", self.search.isChecked())
            # The guided field is the one place a fresh install can give search a backend:
            # what is typed here is what the first ask will use, not a value kept for later.
            typed_url = self.search_url.text().strip()
            if typed_url:
                target.set("search.searxng_url", typed_url)
            target.set("memory.enabled", self.memory.isChecked())
            target.set("mcp.enabled", self.mcp.isChecked())
            if self._mcp_servers:
                target.section("mcp")["servers"] = copy.deepcopy(self._mcp_servers)

        target.set("app.fair_play_ack", True)
        target.set("app.onboarded", True)
        target.require_valid()
        self.config = target
        return target

    def reject(self) -> None:
        """Cancel the walkthrough, taking any running download with it."""
        self._stop_download()
        super().reject()

    def closeEvent(self, event: object) -> None:  # pragma: no cover - Qt callback
        self._stop_download()
        super().closeEvent(event)  # type: ignore[arg-type]

    def finish(self) -> bool:
        """Apply the answers and close; return False when the configuration is invalid."""
        self._stop_download()
        try:
            self.apply_to_config()
        except ConfigError as exc:
            self.status.setText(str(exc))
            return False
        self.completed = True
        # A keyring that refused the key stays visible instead of a plain "done".
        self.status.setText(self._keep_message or self.translator.text("onboarding.done"))
        self.accept()
        return True


__all__ = [
    "DEFAULT_EXTERNAL_PROVIDER",
    "DEFAULT_PROVIDER",
    "DELIVERY",
    "FAIR_PLAY",
    "FIRST_ATTACHMENT",
    "INFERENCE",
    "LANGUAGE",
    "LOCAL_MODEL",
    "PAGE_COUNT",
    "PROVIDER",
    "TOOLS",
    "WINDOW",
    "Enumerator",
    "OnboardingWizard",
    "install_model",
    "probe_provider",
    "test_mcp_server",
]
