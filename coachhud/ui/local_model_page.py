"""The Local model page: get ``llama-server``, get weights, pick a GPU, run it.

Everything the bundled model needs lives here, in the order it becomes true: the server
binary, then the weights, then the device, then the process. The page is a view — it owns
no state and never guesses — and every long action runs on a worker thread with a real
progress bar, because a 4 GB download in a frozen window reads as a crash.

The search box asks HuggingFace, the verdict card says what the repository would cost and
whether it fits, the licence is an explicit tick, and nothing is downloaded before it.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Mapping
from typing import Any

from coachhud.config import Config
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.llamacpp.binary import BinaryError, BinaryManager, Update
from coachhud.llamacpp.device import (
    COEXISTENCE,
    Device,
    DevicesReport,
    enumerate_devices,
    total_ram_mb,
)
from coachhud.llamacpp.models import (
    DEFAULT_CONTEXT,
    DEFAULT_MODEL_REPO,
    PRIORITY_VALUES,
    HuggingFaceClient,
    ModelEntry,
    ModelError,
    ModelManager,
    ModelUpdate,
    RepoPlan,
    human_size,
    quant_group,
    slug_of,
    vision_suggestions,
)
from coachhud.llamacpp.policy import (
    OVERSIZED,
    Candidate,
    SelectionPolicy,
    backend_choices,
    judge,
    resolve_backend,
    target,
    unavailable,
)
from coachhud.llamacpp.runtime import LocalError, LocalRuntime
from coachhud.llamacpp.server import ServerError, ServerManager
from coachhud.ui.flow_layout import button_row
from coachhud.ui.form import SettingsForm

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFormLayout,
        QFrame,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "the local model page needs PySide6; install the runtime dependencies"
    ) from exc

MIB = 1024 * 1024
COMPLETED = 100
POLICIES = ("auto", "manual", "split")
#: Every build a combo may have to name, so a configuration set by hand still reads as a
#: word instead of a raw id. ``backend_choices`` returns the subset this machine can run.
BACKENDS = ("auto", "cuda", "vulkan", "rocm", "metal", "cpu")
#: How many search hits are judged. Each one costs a file listing, so the screen assesses a
#: page of results rather than every repository HuggingFace knows about.
SEARCH_LIMIT = 10
#: The binary settings, edited next to the binary card. Until this form existed the two keys
#: were readable by the manager and unreachable from the window: an external build could only
#: be configured by editing the file by hand.
BINARY_KEYS: tuple[str, ...] = ("binary_mode", "binary_path")
#: The rest of the runtime settings, edited next to the start/stop controls that read them.
#: The server takes the port, the timeouts and the extra arguments at spawn time, so a change
#: here is written into the configuration immediately and the next start uses it.
RUNTIME_KEYS: tuple[str, ...] = (
    "port",
    "startup_timeout_s",
    "idle_unload_s",
    "reasoning",
    "models_dir",
    "extra_args",
)


def megabytes(value: float) -> str:
    """Return a size in megabytes a person reads; the byte formatter is the one source."""
    return human_size(value * MIB)


class Worker(QThread):
    """Run one blocking job off the interface thread, reporting progress and outcome."""

    # Byte counts exceed a 32-bit Qt int on any real model, so the signal carries 64-bit
    # values instead of silently truncating a multi-gigabyte download.
    advanced = Signal("qlonglong", "qlonglong")
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, job: Callable[[Callable[[int, int], None]], Any], parent: QWidget) -> None:
        super().__init__(parent)
        self._job = job

    def run(self) -> None:  # pragma: no cover - thread body, driven through the page
        try:
            outcome = self._job(self.advanced.emit)
        except (ModelError, BinaryError, ServerError, LocalError, OSError) as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # a network failure must not take the window down
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.done.emit(outcome)


class LocalModelPage(QWidget):
    """The binary, the weights, the hardware and the running server, on one screen."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        parent: QWidget | None = None,
        model_manager_factory: Callable[[], ModelManager] | None = None,
        binary_manager_factory: Callable[[], BinaryManager] | None = None,
        server_manager_factory: Callable[[], ServerManager] | None = None,
        hf_client_factory: Callable[[], HuggingFaceClient] | None = None,
        devices_factory: Callable[[], DevicesReport] | None = None,
        ram_factory: Callable[[], int] | None = None,
        confirm: Callable[[str, str], bool] | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._models_factory = model_manager_factory or (lambda: ModelManager(self.config))
        self._binary_factory = binary_manager_factory or (lambda: BinaryManager(self.config))
        self._server_factory = server_manager_factory or (
            lambda: ServerManager(self.config, binary=self._binary_factory())
        )
        self._hf_factory = hf_client_factory or (lambda: HuggingFaceClient())
        self._devices_factory = devices_factory or enumerate_devices
        self._ram_factory = ram_factory or total_ram_mb
        self._confirm = confirm or self._ask
        self._workers: list[Worker] = []
        self._plan: RepoPlan | None = None
        #: Every repository the last search judged, with its download count, so turning an
        #: escape hatch on re-renders the table without asking HuggingFace again.
        self._assessed: tuple[tuple[Candidate, int], ...] = ()
        self._cpu_only = False
        #: The last device enumeration, kept so the build picker can re-explain itself
        #: without asking the hardware a second time on every click.
        self._report: DevicesReport | None = None
        self._models: ModelManager | None = None
        self._binary: BinaryManager | None = None
        self._server: ServerManager | None = None
        #: The last update check. ``None`` means nobody has asked yet, which is not the
        #: same as "nothing to update" and must not render as one.
        self._offer: Update | None = None
        #: What the last model update check found, by entry id.
        self._model_updates: dict[str, ModelUpdate] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self._build_server_card())
        layout.addWidget(self._build_models_card())
        layout.addWidget(self._build_search_card())
        layout.addWidget(self._build_hardware_card())
        layout.addWidget(self._build_process_card())
        layout.addStretch(1)
        # Both rows write straight into the configuration, which is what the manager and the
        # spawn read; the connection is made once both forms exist so neither can fire first.
        self.binary_form.changed.connect(self._on_runtime_changed)
        self.runtime_form.changed.connect(self._on_runtime_changed)
        self.refresh()

    # ------------------------------------------------------------------ managers
    def models(self) -> ModelManager:
        """Return the model manager, created once per page."""
        if self._models is None:
            self._models = self._models_factory()
        return self._models

    def binary(self) -> BinaryManager:
        """Return the binary manager, created once per page."""
        if self._binary is None:
            self._binary = self._binary_factory()
        return self._binary

    @property
    def offer(self) -> Update:
        """Return the last update check, or an empty verdict before the first one."""
        return self._offer or Update(state="")

    def server(self) -> ServerManager:
        """Return the server manager, created once per page."""
        if self._server is None:
            self._server = self._server_factory()
        return self._server

    def runtime(self) -> LocalRuntime:
        """Return a runtime over this page's managers, so the state has one source."""
        return LocalRuntime(
            self.config,
            binary=self.binary(),
            models=self.models(),
            server=self.server(),
            devices=self._devices_factory,
        )

    # -------------------------------------------------------------------- cards
    def _card(self, title: str, lead: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        heading = QLabel(title, card)
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)
        if lead:
            note = QLabel(lead, card)
            note.setWordWrap(True)
            note.setProperty("role", "muted")
            layout.addWidget(note)
        return card, layout

    def _build_server_card(self) -> QWidget:
        card, layout = self._card(
            self.translator.text("local.binary_title"), self.translator.text("local.binary_lead")
        )
        self.binary_label = QLabel(card)
        self.binary_label.setProperty("role", "strong")
        self.binary_label.setWordWrap(True)
        self.binary_note = QLabel(card)
        self.binary_note.setWordWrap(True)
        self.binary_note.setProperty("role", "muted")
        self.install_binary_button = QPushButton(self.translator.text("local.binary_install"), card)
        self.install_binary_button.setProperty("variant", "primary")
        self.install_binary_button.clicked.connect(self.install_binary)
        # ``llamacpp.binary.update`` was stored and never acted on: this is the control that
        # reads it. The check is one button, the offer it finds is a second one, and the
        # build that was replaced stays one click away.
        self.check_binary_button = QPushButton(self.translator.text("local.binary_check"), card)
        self.check_binary_button.clicked.connect(self.check_binary_update)
        self.update_binary_button = QPushButton(self.translator.text("local.binary_update"), card)
        self.update_binary_button.setProperty("variant", "primary")
        self.update_binary_button.setVisible(False)
        self.update_binary_button.clicked.connect(self.install_binary)
        self.rollback_binary_button = QPushButton(
            self.translator.text("local.binary_rollback"), card
        )
        self.rollback_binary_button.setVisible(False)
        self.rollback_binary_button.clicked.connect(self.rollback_binary)
        self.update_binary_note = QLabel(card)
        self.update_binary_note.setWordWrap(True)
        self.update_binary_note.setProperty("role", "muted")
        self.update_binary_note.setVisible(False)
        buttons = button_row(
            self.install_binary_button,
            self.check_binary_button,
            self.update_binary_button,
            self.rollback_binary_button,
        )
        self.binary_progress = QProgressBar(card)
        self.binary_progress.setVisible(False)
        # Managed or external is a configuration key the manager already honoured: the two
        # rows that used to be missing are the ones that let the user point at their own
        # build instead of editing the file.
        self.binary_form = SettingsForm(
            self.config,
            section="llamacpp",
            only=BINARY_KEYS,
            translator=self.translator,
            parent=card,
        )
        layout.addWidget(self.binary_label)
        layout.addWidget(self.binary_note)
        layout.addWidget(self.update_binary_note)
        layout.addWidget(self.binary_form)
        layout.addWidget(buttons)
        layout.addWidget(self.binary_progress)
        return card

    def _build_models_card(self) -> QWidget:
        card, layout = self._card(
            self.translator.text("local.models_title"), self.translator.text("local.models_lead")
        )
        self.models_table = QTableWidget(card)
        self.models_table.setColumnCount(5)
        self.models_table.setHorizontalHeaderLabels(
            [
                self.translator.text("local.column_model"),
                self.translator.text("local.column_quant"),
                self.translator.text("local.column_size"),
                self.translator.text("local.column_vision"),
                self.translator.text("local.column_state"),
            ]
        )
        self.models_table.verticalHeader().setVisible(False)
        self.models_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.models_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.models_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.models_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.models_table.setMinimumHeight(160)

        self.use_model_button = QPushButton(self.translator.text("local.use"), card)
        self.use_model_button.clicked.connect(self.use_selected)
        self.remove_model_button = QPushButton(self.translator.text("local.remove"), card)
        self.remove_model_button.setProperty("variant", "danger")
        self.remove_model_button.clicked.connect(self.remove_selected)
        self.refresh_models_button = QPushButton(self.translator.text("local.refresh"), card)
        self.refresh_models_button.setProperty("variant", "ghost")
        self.refresh_models_button.clicked.connect(self.refresh)
        self.check_updates_button = QPushButton(self.translator.text("local.check_updates"), card)
        self.check_updates_button.clicked.connect(self.check_model_updates)
        self.update_model_button = QPushButton(self.translator.text("local.update_model"), card)
        self.update_model_button.clicked.connect(self.update_selected)
        self.remove_previous_button = QPushButton(
            self.translator.text("local.remove_previous"), card
        )
        self.remove_previous_button.setProperty("variant", "danger")
        self.remove_previous_button.clicked.connect(self.remove_previous_selected)

        buttons = button_row(
            self.use_model_button,
            self.remove_model_button,
            self.refresh_models_button,
        )
        update_buttons = button_row(
            self.check_updates_button,
            self.update_model_button,
            self.remove_previous_button,
        )

        self.model_update_note = QLabel(card)
        self.model_update_note.setWordWrap(True)
        self.model_update_note.setProperty("role", "muted")
        self.model_update_note.setVisible(False)
        self.model_progress = QProgressBar(card)
        self.model_progress.setVisible(False)

        self.vision_note = QLabel(card)
        self.vision_note.setWordWrap(True)
        self.vision_note.setProperty("role", "warning")
        self.vision_note.setVisible(False)
        self.suggestions = QLabel(card)
        self.suggestions.setWordWrap(True)
        self.suggestions.setProperty("role", "muted")
        self.suggestions.setVisible(False)

        layout.addWidget(self.models_table)
        layout.addWidget(buttons)
        layout.addWidget(update_buttons)
        layout.addWidget(self.model_update_note)
        layout.addWidget(self.model_progress)
        layout.addWidget(self.vision_note)
        layout.addWidget(self.suggestions)
        self.models_table.itemSelectionChanged.connect(self._on_model_selection_changed)

        # Per-entry configuration: the values ModelEntry.server_args passes to
        # llama-server when this model starts. The selected row decides which entry the
        # form edits; Save writes it through ModelManager.save_entry.
        self.entry_model = QLabel(card)
        self.entry_model.setProperty("role", "muted")
        self.entry_model.setWordWrap(True)
        self.entry_form = QFormLayout()
        # A translated caption plus a long priority label cannot share one line at the
        # settings dialog's minimum width: wrap the field under its caption there instead
        # of giving the page a horizontal floor it would scroll sideways over.
        self.entry_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.entry_quant = QLineEdit(card)
        self.entry_mmproj = QLineEdit(card)
        self.entry_context = QSpinBox(card)
        self.entry_context.setRange(512, 1_048_576)
        self.entry_context.setSingleStep(512)
        self.entry_gpu_layers = QSpinBox(card)
        self.entry_gpu_layers.setRange(-1, 512)
        self.entry_threads = QSpinBox(card)
        self.entry_threads.setRange(0, 512)
        self.entry_batch = QSpinBox(card)
        self.entry_batch.setRange(0, 8192)
        self.entry_batch.setSingleStep(64)
        self.entry_flash = QCheckBox(self.translator.text("local.entry_flash"), card)
        self.entry_flash.setAccessibleName(self.translator.text("local.entry_flash"))
        self.entry_chat_template = QLineEdit(card)
        self.entry_jinja = QCheckBox(self.translator.text("local.entry_jinja"), card)
        self.entry_jinja.setAccessibleName(self.translator.text("local.entry_jinja"))
        self.entry_priority = QComboBox(card)
        for name in PRIORITY_VALUES:
            self.entry_priority.addItem(self.translator.text(f"local.entry_priority.{name}"), name)
        self.entry_temp = QDoubleSpinBox(card)
        self.entry_temp.setRange(0.0, 2.0)
        self.entry_temp.setDecimals(2)
        self.entry_temp.setSingleStep(0.05)
        self.entry_top_p = QDoubleSpinBox(card)
        self.entry_top_p.setRange(0.0, 2.0)
        self.entry_top_p.setDecimals(2)
        self.entry_top_p.setSingleStep(0.05)
        self.entry_top_k = QSpinBox(card)
        self.entry_top_k.setRange(0, 10_000)
        self.entry_min_p = QDoubleSpinBox(card)
        self.entry_min_p.setRange(0.0, 2.0)
        self.entry_min_p.setDecimals(3)
        self.entry_min_p.setSingleStep(0.01)
        self.entry_idle = QSpinBox(card)
        self.entry_idle.setRange(0, 86_400)
        self.entry_idle.setSingleStep(30)
        self.entry_extra = QLineEdit(card)
        for key, placeholder_key, widget in (
            ("local.entry_quant", "local.entry_quant_placeholder", self.entry_quant),
            ("local.entry_mmproj", "local.entry_mmproj_placeholder", self.entry_mmproj),
            (
                "local.entry_chat_template",
                "local.entry_chat_template_placeholder",
                self.entry_chat_template,
            ),
        ):
            label = self.translator.text(key)
            widget.setAccessibleName(label)
            widget.setPlaceholderText(self.translator.text(placeholder_key))
            widget.setClearButtonEnabled(True)
            self.entry_form.addRow(label, widget)
        for key, widget in (
            ("local.entry_context", self.entry_context),
            ("local.entry_gpu_layers", self.entry_gpu_layers),
            ("local.entry_threads", self.entry_threads),
            ("local.entry_batch", self.entry_batch),
        ):
            label = self.translator.text(key)
            widget.setAccessibleName(label)
            self.entry_form.addRow(label, widget)
        self.entry_form.addRow("", self.entry_flash)
        self.entry_form.addRow("", self.entry_jinja)
        for key, widget in (
            ("local.entry_priority", self.entry_priority),
            ("local.entry_temp", self.entry_temp),
            ("local.entry_top_p", self.entry_top_p),
            ("local.entry_top_k", self.entry_top_k),
            ("local.entry_min_p", self.entry_min_p),
            ("local.entry_idle", self.entry_idle),
            ("local.entry_extra", self.entry_extra),
        ):
            label = self.translator.text(key)
            widget.setAccessibleName(label)
            self.entry_form.addRow(label, widget)
        self.entry_extra.setPlaceholderText(self.translator.text("local.entry_extra_placeholder"))
        self.save_entry_button = QPushButton(self.translator.text("local.entry_save"), card)
        self.save_entry_button.clicked.connect(self.save_entry)
        # Any edit clears the last "saved" sentence, so a stale confirmation never sits
        # under a form that has already changed.
        self.entry_flash.toggled.connect(self._on_entry_edited)
        self.entry_jinja.toggled.connect(self._on_entry_edited)
        for spinner in (
            self.entry_context,
            self.entry_gpu_layers,
            self.entry_threads,
            self.entry_batch,
            self.entry_top_k,
            self.entry_idle,
        ):
            spinner.valueChanged.connect(self._on_entry_edited)
        for decimal in (self.entry_temp, self.entry_top_p, self.entry_min_p):
            decimal.valueChanged.connect(self._on_entry_edited)
        for line in (
            self.entry_quant,
            self.entry_mmproj,
            self.entry_chat_template,
            self.entry_extra,
        ):
            line.textChanged.connect(self._on_entry_edited)
        self.entry_priority.currentIndexChanged.connect(self._on_entry_edited)
        self.entry_status = QLabel(card)
        self.entry_status.setProperty("role", "muted")
        self.entry_status.setWordWrap(True)
        layout.addWidget(self.entry_model)
        layout.addLayout(self.entry_form)
        layout.addWidget(self.save_entry_button)
        layout.addWidget(self.entry_status)
        return card

    def _build_search_card(self) -> QWidget:
        card, layout = self._card(
            self.translator.text("local.search_title"), self.translator.text("local.search_lead")
        )
        self.query = QLineEdit(card)
        self.query.setPlaceholderText(self.translator.text("local.search_placeholder"))
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.search)
        self.search_button = QPushButton(self.translator.text("local.search_button"), card)
        self.search_button.clicked.connect(self.search)
        row = QHBoxLayout()
        row.addWidget(self.query, 1)
        row.addWidget(self.search_button)

        # The three other ways to name a model the brief asks for: a repository id
        # typed by hand, a link pasted from the browser (Hugging Face links resolve
        # to their repository, other links are a direct GGUF download) or a .gguf
        # file already on disk.
        self.source = QLineEdit(card)
        self.source.setPlaceholderText(self.translator.text("local.source_placeholder"))
        self.source.setAccessibleName(self.translator.text("local.source_label"))
        self.source.setClearButtonEnabled(True)
        self.source.returnPressed.connect(self.inspect_source)
        self.source_button = QPushButton(self.translator.text("local.inspect"), card)
        self.source_button.clicked.connect(self.inspect_source)
        source_row = QHBoxLayout()
        source_row.addWidget(self.source, 1)
        source_row.addWidget(self.source_button)

        self.results = QTableWidget(card)
        self.results.setColumnCount(4)
        self.results.setHorizontalHeaderLabels(
            [
                self.translator.text("local.column_repository"),
                self.translator.text("local.downloads"),
                self.translator.text("local.column_verdict"),
                self.translator.text("local.column_why"),
            ]
        )
        self.results.verticalHeader().setVisible(False)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            self.results.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self.results.setMinimumHeight(140)
        self.results.itemSelectionChanged.connect(self._on_result_selected)
        self.results.itemActivated.connect(lambda _item: self.inspect_selected())

        # The one escape hatch. There is no switch for text-only entries: they are listed
        # read-only with their reason, because a model that cannot see the screen is a
        # configuration mistake in this product, not a preference.
        self.show_oversized = QCheckBox(self.translator.text("local.show_oversized"), card)
        self.show_oversized.toggled.connect(lambda _state: self._render_results())
        hatches = QHBoxLayout()
        hatches.addWidget(self.show_oversized)
        hatches.addStretch(1)

        self.inspect_button = QPushButton(self.translator.text("local.inspect"), card)
        self.inspect_button.setProperty("variant", "ghost")
        self.inspect_button.clicked.connect(self.inspect_selected)

        self.verdict = QFrame(card)
        self.verdict.setObjectName("elevated")
        verdict_layout = QVBoxLayout(self.verdict)
        verdict_layout.setContentsMargins(14, 12, 14, 12)
        verdict_layout.setSpacing(6)
        self.verdict_title = QLabel(self.verdict)
        self.verdict_title.setProperty("role", "strong")
        self.verdict_state = QLabel(self.verdict)
        self.verdict_state.setProperty("role", "pill")
        self.verdict_detail = QLabel(self.verdict)
        self.verdict_detail.setWordWrap(True)
        self.verdict_detail.setProperty("role", "muted")
        self.verdict_reason = QLabel(self.verdict)
        self.verdict_reason.setWordWrap(True)
        self.verdict_reason.setProperty("role", "muted")
        self.verdict_reason.setVisible(False)
        self.verdict_fit = QLabel(self.verdict)
        self.verdict_fit.setWordWrap(True)
        self.verdict_fit.setProperty("role", "muted")
        self.quant = QComboBox(self.verdict)
        self.quant.setEditable(True)
        self.license = QCheckBox(self.translator.text("local.license_tick"), self.verdict)
        self.license.toggled.connect(self._refresh_download_button)
        self.download_button = QPushButton(self.translator.text("local.download"), self.verdict)
        self.download_button.setProperty("variant", "primary")
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.download)
        self.download_progress = QProgressBar(self.verdict)
        self.download_progress.setVisible(False)
        verdict_layout.addWidget(self.verdict_title)
        verdict_layout.addWidget(self.verdict_state, 0, Qt.AlignmentFlag.AlignLeft)
        verdict_layout.addWidget(self.verdict_detail)
        verdict_layout.addWidget(self.verdict_reason)
        verdict_layout.addWidget(self.verdict_fit)
        verdict_layout.addWidget(self.quant)
        verdict_layout.addWidget(self.license)
        verdict_layout.addWidget(self.download_button, 0, Qt.AlignmentFlag.AlignLeft)
        verdict_layout.addWidget(self.download_progress)
        self.verdict.setVisible(False)

        self.search_status = QLabel(card)
        self.search_status.setWordWrap(True)
        self.search_status.setProperty("role", "muted")
        self.search_hint = QLabel(card)
        self.search_hint.setWordWrap(True)
        self.search_hint.setProperty("role", "muted")
        self.search_hint.setVisible(False)

        layout.addLayout(row)
        layout.addLayout(source_row)
        layout.addWidget(self.results)
        layout.addLayout(hatches)
        layout.addWidget(self.inspect_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.verdict)
        layout.addWidget(self.search_status)
        layout.addWidget(self.search_hint)
        return card

    def _build_hardware_card(self) -> QWidget:
        card, layout = self._card(
            self.translator.text("local.hardware_title"),
            self.translator.text("local.hardware_lead"),
        )
        self.devices_label = QLabel(card)
        self.devices_label.setWordWrap(True)
        self.devices_label.setObjectName("mono")

        self.policy = QComboBox(card)
        for name in POLICIES:
            self.policy.addItem(self.translator.text(f"local.policy.{name}"), name)
        self.policy.currentIndexChanged.connect(self._on_device_changed)
        self.device_index = QSpinBox(card)
        self.device_index.setRange(-1, 32)
        self.device_index.setSpecialValueText(self.translator.text("local.policy.auto_index"))
        self.device_index.valueChanged.connect(self._on_device_changed)
        self.split = QLineEdit(card)
        self.split.setPlaceholderText(self.translator.text("local.split_placeholder"))
        self.split.editingFinished.connect(self._on_device_changed)
        self.headroom = QSpinBox(card)
        self.headroom.setRange(0, 65536)
        self.headroom.setSingleStep(256)
        self.headroom.setSuffix(f" {self.translator.text('local.unit_mb')}")
        self.headroom.valueChanged.connect(self._on_device_changed)
        # The build is a decision of its own, next to the device: CUDA is NVIDIA's own
        # runtime and the fastest path there, Vulkan is the only build an AMD card can run,
        # and both are offered on NVIDIA because a driver can disagree with us.
        self.backend = QComboBox(card)
        self.backend.currentIndexChanged.connect(self._on_device_changed)
        self.backend_note = QLabel(card)
        self.backend_note.setWordWrap(True)
        self.backend_note.setProperty("role", "muted")

        form = QFormLayout()
        # A translated caption plus a long backend label cannot share one line at the
        # settings dialog's minimum width: wrap the field under its caption there instead of
        # setting a horizontal floor that makes the whole page scroll sideways.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow(self.translator.text("local.policy"), self.policy)
        form.addRow(self.translator.text("local.device_index"), self.device_index)
        form.addRow(self.translator.text("local.split"), self.split)
        form.addRow(self.translator.text("local.headroom"), self.headroom)
        form.addRow(self.translator.text("local.backend"), self.backend)

        self.coexistence_note = QLabel(
            self.translator.text("local.coexistence", values=COEXISTENCE.describe()), card
        )
        self.coexistence_note.setWordWrap(True)
        self.coexistence_note.setProperty("role", "warning")
        self.coexistence_note.setVisible(False)
        # The preset is a decision, not a warning: it is switchable, and what it writes is
        # on the same line so nobody has to guess what "coexistence" changed.
        self.coexistence_box = QCheckBox(self.translator.text("local.coexistence_apply"), card)
        self.coexistence_box.setChecked(bool(self.config.get("llamacpp.coexistence", True)))
        self.coexistence_box.setVisible(False)
        self.coexistence_box.toggled.connect(self._on_coexistence_toggled)
        # The cost is stated once: the notice can be dismissed and brought back from the
        # same card, so reopening the page no longer repeats it on every visit.
        self.coexistence_dismiss_button = QPushButton(
            self.translator.text("local.coexistence_dismiss"), card
        )
        self.coexistence_dismiss_button.setProperty("variant", "ghost")
        self.coexistence_dismiss_button.setVisible(False)
        self.coexistence_dismiss_button.clicked.connect(self._on_coexistence_dismissed)
        self.coexistence_restore_button = QPushButton(
            self.translator.text("local.coexistence_restore"), card
        )
        self.coexistence_restore_button.setProperty("variant", "ghost")
        self.coexistence_restore_button.setVisible(False)
        self.coexistence_restore_button.clicked.connect(self._on_coexistence_restored)
        notice_row = QHBoxLayout()
        notice_row.setContentsMargins(0, 0, 0, 0)
        notice_row.addWidget(self.coexistence_note, 1)
        notice_row.addWidget(self.coexistence_dismiss_button)
        notice_row.addWidget(self.coexistence_restore_button)

        layout.addWidget(self.devices_label)
        layout.addLayout(form)
        layout.addWidget(self.backend_note)
        layout.addLayout(notice_row)
        layout.addWidget(self.coexistence_box)
        return card

    def _build_process_card(self) -> QWidget:
        card, layout = self._card(
            self.translator.text("local.server_title"), self.translator.text("local.server_lead")
        )
        self.server_state = QLabel(card)
        self.server_state.setWordWrap(True)
        self.server_state.setProperty("role", "muted")
        self.start_button = QPushButton(self.translator.text("local.start"), card)
        self.start_button.setProperty("variant", "primary")
        self.start_button.clicked.connect(self.start_server)
        self.stop_button = QPushButton(self.translator.text("local.stop"), card)
        self.stop_button.setProperty("variant", "ghost")
        self.stop_button.clicked.connect(self.stop_server)
        self.server_log = QPlainTextEdit(card)
        self.server_log.setObjectName("mono")
        self.server_log.setReadOnly(True)
        self.server_log.setMaximumHeight(150)
        # The port, the two timeouts, the reasoning mode and the extra arguments are read by
        # the spawn, and every one of them had no control: the client of a local server had
        # to know the key names to change the port it listens on.
        self.runtime_form = SettingsForm(
            self.config,
            section="llamacpp",
            only=RUNTIME_KEYS,
            translator=self.translator,
            parent=card,
        )
        row = QHBoxLayout()
        row.addWidget(self.start_button)
        row.addWidget(self.stop_button)
        row.addStretch(1)
        layout.addWidget(self.server_state)
        layout.addWidget(self.runtime_form)
        layout.addLayout(row)
        layout.addWidget(self.server_log)
        return card

    # -------------------------------------------------------------------- state
    def refresh(self) -> None:
        """Re-read the binary, the models, the devices and the server."""
        self._refresh_binary()
        self._refresh_models()
        self._refresh_devices()
        self._refresh_server()

    def _refresh_binary(self) -> None:
        manager = self.binary()
        status = manager.status()
        build_id = str(status.get("installed", "") or "")
        ready = bool(status.get("ready"))
        mode = str(status.get("mode", "managed"))
        if mode == "external":
            external = str(status.get("external", "") or "")
            self.binary_label.setText(
                self.translator.text("local.binary_external", path=external or "—")
            )
        elif ready:
            self.binary_label.setText(
                self.translator.text("local.binary_installed", build=build_id)
            )
        else:
            self.binary_label.setText(self.translator.text("local.binary_missing"))
        backends = ", ".join(str(item) for item in status.get("backends") or [])
        self.binary_note.setText(
            self.translator.text(
                "local.binary_note",
                platform=str(status.get("platform", "")),
                machine=str(status.get("machine", "")),
                backends=backends or "—",
            )
        )
        policy = manager.update_policy()
        self.install_binary_button.setVisible(mode != "external" and not ready)
        self.install_binary_button.setEnabled(not ready)
        # A disabled button cannot download anything, and it used to be disabled while
        # labelled "Download the update". The update button exists only when a check found
        # an offer, and the check itself is what ``llamacpp.binary.update`` drives.
        self.check_binary_button.setVisible(mode != "external" and ready)
        self.check_binary_button.setEnabled(ready and policy != "off")
        self.update_binary_button.setVisible(mode != "external" and self.offer.due)
        self.rollback_binary_button.setVisible(mode != "external" and bool(status.get("previous")))
        self._refresh_update_note(mode, ready, policy)

    def _active_id(self) -> str:
        try:
            return self.runtime().entry().id
        except (ModelError, LocalError):  # pragma: no cover - defensive
            return ""

    def _refresh_models(self) -> None:
        manager = self.models()
        active = self._active_id()
        rows: list[tuple[str, str, str, str, str]] = []
        installed = {record.id: record for record in manager.records()}
        seen: set[str] = set()

        def state_text(identifier: str, present: bool) -> str:
            text = self.translator.text(
                "local.state_installed" if present else "local.state_missing"
            )
            update = self._model_updates.get(identifier)
            if present and update is not None and update.due:
                text += " · " + self.translator.text("local.state_update")
            return text

        for entry in manager.entries():
            seen.add(entry.id)
            record = installed.get(entry.id)
            rows.append(
                (
                    entry.id,
                    record.quant if record else (entry.filename or "—"),
                    megabytes(sum(size for _path, size in record.files) / MIB) if record else "—",
                    self.translator.text("local.vision_yes")
                    if manager.vision(entry)
                    else self.translator.text("local.vision_no"),
                    state_text(entry.id, record is not None),
                )
            )
        for identifier, record in installed.items():
            if identifier in seen:
                continue
            rows.append(
                (
                    identifier,
                    record.quant or "—",
                    megabytes(sum(size for _path, size in record.files) / MIB),
                    self.translator.text("local.vision_yes")
                    if record.projector
                    else self.translator.text("local.vision_no"),
                    state_text(identifier, True),
                )
            )
        self.models_table.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, text in enumerate(row):
                item = QTableWidgetItem(text)
                if row[0] == active:
                    item.setData(Qt.ItemDataRole.UserRole, True)
                self.models_table.setItem(index, column, item)
            if row[0] == active:
                self.models_table.selectRow(index)
        self.use_model_button.setEnabled(bool(rows))
        self._on_model_selection_changed()

        entry = manager.entry(active) if active else None
        vision = manager.vision(entry) if entry is not None else False
        self.vision_note.setVisible(not vision)
        self.suggestions.setVisible(not vision)
        if not vision:
            names = ", ".join(item.repo for item in vision_suggestions())
            self.suggestions.setText(self.translator.text("local.vision_suggestions", repos=names))

    def _refresh_devices(self) -> None:
        report = self._devices_factory()
        self._report = report
        self._refresh_backends(report)
        if not report.known:
            self.devices_label.setText(self.translator.text("local.devices_unknown"))
            self._render_coexistence(False)
            return
        lines = [device.describe() for device in report.devices]
        self.devices_label.setText("\n".join(lines) or self.translator.text("local.devices_none"))
        single = len(report.devices) == 1
        if single:
            self.coexistence_note.setText(
                self.translator.text("local.coexistence", values=COEXISTENCE.describe())
            )
        self._render_coexistence(single)

    def _render_coexistence(self, single: bool) -> None:
        """Show the notice until it is dismissed, and keep the restore button in its place."""
        wanted = bool(self.config.get("llamacpp.coexistence_notice", True))
        self.coexistence_note.setVisible(single and wanted)
        self.coexistence_dismiss_button.setVisible(single and wanted)
        self.coexistence_restore_button.setVisible(single and not wanted)
        self.coexistence_box.setVisible(single)

    def _on_coexistence_toggled(self, state: bool) -> None:
        """Store the preset switch and repaint the note that explains it."""
        self.config.set("llamacpp.coexistence", bool(state))
        self.coexistence_note.setEnabled(bool(state))
        self.changed.emit()

    def _on_coexistence_dismissed(self) -> None:
        """Remember that the single-GPU cost was read and stop repeating it."""
        self.config.set("llamacpp.coexistence_notice", False)
        self._render_coexistence(True)
        self.changed.emit()

    def _on_coexistence_restored(self) -> None:
        """Bring the single-GPU notice back on demand."""
        self.config.set("llamacpp.coexistence_notice", True)
        self._render_coexistence(True)
        self.changed.emit()

    def _on_runtime_changed(self) -> None:
        """Write the binary and runtime rows into the configuration as they are edited.

        The manager reads ``llamacpp.binary_*`` when it resolves the executable and the server
        reads the rest at spawn time: a value typed here has to be live before the next Start,
        not only after the window is saved.
        """
        self.binary_form.apply_to_config(self.config)
        self.runtime_form.apply_to_config(self.config)
        self.changed.emit()

    def backend_options(self, report: DevicesReport | None = None) -> tuple[str, ...]:
        """Return the builds the picker offers: ``auto`` first, then what these cards run.

        A value that was set by hand and that no card here can run stays in the list so the
        note can explain why it is not used, instead of the picker silently rewriting the
        configuration the user wrote.
        """
        found = report if report is not None else (self._report or self._devices_factory())
        options = ["auto", *backend_choices(found)]
        wanted = str(self.config.get("llamacpp.backend", "auto") or "auto").strip().lower()
        for name in BACKENDS:
            if name in options or name != wanted:
                continue
            options.append(name)
        return tuple(options)

    def resolved_backend(self) -> tuple[str, str]:
        """Return the build this page would download and run, and the reason for it."""
        return resolve_backend(self.config, devices=self._report)

    def _backend_reason_text(self, report: DevicesReport, wanted: str) -> str:
        """Phrase the backend decision for the current documents and the chosen value."""
        resolved, _reason = resolve_backend(self.config, devices=report)
        if wanted in ("", "auto"):
            return self.translator.text("local.backend_reason_auto", backend=resolved)
        allowed = backend_choices(report)
        if wanted in allowed:
            return self.translator.text("local.backend_reason_chosen", backend=resolved)
        return self.translator.text(
            "local.backend_reason_blocked",
            wanted=wanted,
            allowed=" / ".join(allowed),
            backend=resolved,
        )

    def _refresh_backends(self, report: DevicesReport) -> None:
        """Fill the build picker from the cards, keeping whatever the configuration says."""
        wanted = str(self.config.get("llamacpp.backend", "auto") or "auto").strip().lower()
        self.backend.blockSignals(True)
        self.backend.clear()
        for name in self.backend_options(report):
            self.backend.addItem(self.translator.text(f"local.backend.{name}"), name)
        index = self.backend.findData(wanted)
        self.backend.setCurrentIndex(index if index >= 0 else 0)
        self.backend.blockSignals(False)
        self.backend_note.setText(self._backend_reason_text(report, wanted))

    def _refresh_server(self) -> None:
        state = self.server().status()
        self.server_state.setText(state.describe())
        self.start_button.setEnabled(not state.running)
        self.stop_button.setEnabled(state.running)
        lines = self.server().logs(limit=8)
        self.server_log.setPlainText("\n".join(lines))

    # ------------------------------------------------------------------ binary
    def install_binary(self) -> Worker | None:
        """Download the pinned build for this machine, verified, on a worker thread."""
        # The picker says what the cards can run, and the policy has the last word: a value
        # that this machine cannot execute is replaced by the vendor default here too, so
        # the button and the note above it never disagree.
        backend, _reason = self.resolved_backend()
        return self._run(
            lambda progress: self.binary().install_from_release(backend=backend, progress=progress),
            self.binary_progress,
            self._on_binary_installed,
            self.install_binary_button,
            after=self._refresh_binary,
        )

    def _on_binary_installed(self, installed: object) -> None:
        detail = getattr(installed, "describe", None)
        self.binary_note.setText(str(detail()) if callable(detail) else str(installed))
        # The offer that was just installed is gone: the next refresh must not keep showing
        # a build the user already has.
        self._offer = None
        self._refresh_binary()
        self.changed.emit()

    def check_binary_update(self) -> Worker:
        """Ask the release feed what it publishes and show what it compared.

        The check installs nothing by itself: ``notify`` stops at the sentence and at an
        enabled update button, ``auto`` goes one step further and only while no server is
        running, because the switch replaces the executable a live process has open.
        """
        backend, _reason = self.resolved_backend()
        return self._run(
            lambda _progress: self.binary().check_update(backend=backend),
            None,
            self._on_update_checked,
            self.check_binary_button,
            after=self._refresh_binary,
        )

    def _on_update_checked(self, found: object) -> None:
        if not isinstance(found, Update):
            return
        self._offer = found
        self.changed.emit()
        if (
            found.due
            and self.binary().update_policy() == "auto"
            and not self.server().status().running
        ):
            self.install_binary()

    def _refresh_update_note(self, mode: str, ready: bool, policy: str) -> None:
        """Say what the last check found, in one full sentence or not at all."""
        offer = self.offer
        if mode == "external" or not ready:
            self.update_binary_note.setVisible(False)
            return
        if offer.due:
            running = policy == "auto" and self.server().status().running
            key = "local.binary_busy" if running else "local.binary_available"
            text = self.translator.text(
                key,
                build=offer.offered,
                size=megabytes(offer.megabytes),
                installed=offer.installed,
            )
        elif offer.state == "current":
            text = self.translator.text("local.binary_current", build=offer.installed)
        elif offer.state == "error":
            text = self.translator.text("local.binary_check_failed", reason=offer.reason)
        elif policy == "off":
            text = self.translator.text("local.binary_check_off", setting="llamacpp.binary_update")
        else:
            self.update_binary_note.setVisible(False)
            return
        self.update_binary_note.setText(text)
        self.update_binary_note.setVisible(True)

    def rollback_binary(self) -> None:
        """Switch back to the build that was current before the last install."""
        try:
            rolled = self.binary().rollback()
        except BinaryError as exc:
            self.binary_note.setText(str(exc))
            self._refresh_binary()
            return
        self._offer = None
        self._refresh_binary()
        self.binary_note.setText(
            self.translator.text("local.binary_rolled_back", build=rolled.build_id)
        )
        self.changed.emit()

    # ------------------------------------------------------------------ models
    def _on_result_selected(self) -> None:
        self.inspect_button.setEnabled(bool(self.selected_repo()))

    def selected_repo(self) -> str:
        """Return the repository selected in the results table, or an empty string."""
        rows = self.results.selectionModel().selectedRows() if self.results.selectionModel() else []
        if not rows:
            return ""
        item = self.results.item(rows[0].row(), 0)
        return item.text() if item is not None else ""

    def search(self) -> Worker | None:
        """Ask HuggingFace, then judge every hit before a row is shown."""
        query = self.query.text().strip()
        if not query:
            self.search_status.setText(self.translator.text("local.search_empty"))
            return None
        self.search_status.setText(self.translator.text("local.searching"))

        def job(_progress: Callable[[int, int], None]) -> Any:
            found = self._hf_factory().search(query, limit=SEARCH_LIMIT)
            devices, headroom, ram = self.policy_target()
            return tuple(
                (
                    self.judge_repo(str(getattr(model, "id", "")), devices, headroom, ram),
                    int(getattr(model, "downloads", 0) or 0),
                )
                for model in found
                if str(getattr(model, "id", ""))
            )

        return self._run(job, None, self._on_search_done, self.search_button)

    # ------------------------------------------------------------------- policy
    def policy_target(self) -> tuple[tuple[Device, ...], int, int]:
        """Return the devices the policy judges against, the headroom and the installed RAM.

        Delegated to :func:`coachhud.llamacpp.policy.target`, the same function the CLI uses,
        so the verdict in the table and the flags on the command line cannot disagree.
        """
        return target(
            self.config,
            devices=self._devices_factory(),
            ram_mb=int(self._ram_factory() or 0),
        )

    def judge_repo(
        self, repo: str, devices: tuple[Device, ...], headroom: int, ram: int
    ) -> Candidate:
        """Return the verdict for one repository: offered, text-only, oversized or no GGUF."""
        try:
            plan = self.models().plan(repo)
        except ModelError as exc:
            return unavailable(repo, str(exc))
        return judge(plan, devices=devices, headroom_mb=headroom, ram_mb=ram)

    def judge_source(
        self, source: str, devices: tuple[Device, ...], headroom: int, ram: int
    ) -> Candidate:
        """Return the verdict for a repository id, URL or local .gguf path typed by hand."""
        plan = self.models().plan_source(source)
        return judge(plan, devices=devices, headroom_mb=headroom, ram_mb=ram)

    def selection_policy(self) -> SelectionPolicy:
        """Return the policy the table applies: one switch, and nothing else."""
        return SelectionPolicy(show_oversized=self.show_oversized.isChecked())

    def _verdict_text(self, verdict: str) -> str:
        return self.translator.text(f"local.verdict.{verdict}")

    def _reason_text(self, candidate: Candidate) -> str:
        return candidate.detail or candidate.estimate.describe()

    def _on_search_done(self, outcome: object) -> None:
        self._assessed = tuple(outcome or ())  # type: ignore[assignment]
        self._cpu_only = bool(self._assessed) and self._assessed[0][0].cpu_only
        self._render_results()
        if self.results.rowCount():
            self.results.selectRow(0)
            self.inspect_selected()

    def _render_results(self) -> None:
        """Fill the table from the assessed repositories under the current policy."""
        policy = self.selection_policy()
        shown = [row for row in self._assessed if policy.keeps(row[0])]
        hidden = len(self._assessed) - len(shown)
        self.results.setRowCount(len(shown))
        for index, (candidate, downloads) in enumerate(shown):
            self.results.setItem(index, 0, QTableWidgetItem(candidate.repo))
            self.results.setItem(index, 1, QTableWidgetItem(f"{downloads:,}"))
            self.results.setItem(index, 2, QTableWidgetItem(self._verdict_text(candidate.verdict)))
            self.results.setItem(index, 3, QTableWidgetItem(self._reason_text(candidate)))
        if not self._assessed:
            self.search_status.setText(self.translator.text("local.search_none"))
        else:
            self.search_status.setText(
                self.translator.text(
                    "local.search_assessed",
                    count=len(self._assessed),
                    listed=len(shown),
                    hidden=hidden,
                )
            )
        self._refresh_search_hint(hidden)

    def _refresh_search_hint(self, hidden: int) -> None:
        """Say why rows are missing, and that the CPU is slower, without repeating it."""
        if hidden > 0:
            lesson = self.translator.text("local.search_hidden", count=hidden)
        elif self._cpu_only and self._assessed:
            lesson = self.translator.text("local.search_cpu")
        else:
            lesson = ""
        self.search_hint.setText(lesson)
        self.search_hint.setVisible(bool(lesson))

    def inspect_source(self) -> Worker | None:
        """Inspect a repository id, a URL or a local .gguf file path typed by the user."""
        text = self.source.text().strip()
        if not text:
            self.search_status.setText(self.translator.text("local.source_empty"))
            return None
        self.search_status.setText(self.translator.text("local.inspecting"))
        self.verdict.setVisible(False)

        def job(_progress: Callable[[int, int], None]) -> Any:
            devices, headroom, ram = self.policy_target()
            return self.judge_source(text, devices, headroom, ram)

        return self._run(job, None, self._on_plan, self.source_button)

    def inspect_selected(self) -> Worker | None:
        """Show what installing the selected repository would download and what it costs."""
        repo = self.selected_repo()
        if not repo:
            self.search_status.setText(self.translator.text("local.search_pick"))
            return None
        known = next((candidate for candidate, _ in self._assessed if candidate.repo == repo), None)
        if known is not None:  # the search already planned it: no second call, no wait
            self._on_plan(known)
            return None
        self.search_status.setText(self.translator.text("local.inspecting"))
        self.verdict.setVisible(False)

        def job(_progress: Callable[[int, int], None]) -> Any:
            devices, headroom, ram = self.policy_target()
            return self.judge_repo(repo, devices, headroom, ram)

        return self._run(job, None, self._on_plan, self.search_button)

    def _on_plan(self, outcome: object) -> None:
        candidate = outcome if isinstance(outcome, Candidate) else None
        if candidate is None:  # pragma: no cover - the job always answers with a verdict
            return
        plan = candidate.plan
        self._plan = plan
        self.verdict.setVisible(True)
        self.verdict_title.setText(str(plan.local_path or plan.url or plan.repo))
        files = ", ".join(item.name for item in plan.shards)
        oversized = candidate.verdict == OVERSIZED
        pill = (
            "local.verdict.oversized"
            if oversized
            else "local.verdict_vision"
            if plan.vision
            else "local.verdict_text"
        )
        self.verdict_state.setText(self.translator.text(pill))
        self.verdict_state.setProperty("role", "pill")
        self.verdict_state.setProperty("state", "warn" if oversized or not plan.vision else "ok")
        self.verdict_state.style().unpolish(self.verdict_state)
        self.verdict_state.style().polish(self.verdict_state)
        self.verdict_detail.setText(
            self.translator.text(
                "local.verdict_detail",
                files=files or "—",
                size=megabytes(plan.total_bytes / MIB) if plan.total_bytes else "—",
                projector=(plan.projector.name if plan.projector else "—"),
            )
        )
        self.verdict_reason.setText(candidate.detail)
        self.verdict_reason.setVisible(bool(candidate.detail))
        self._refresh_fit(candidate)
        self.quant.blockSignals(True)
        self.quant.clear()
        for path in dict.fromkeys(quant_group(item.path) for item in plan.shards):
            self.quant.addItem(path)
        self.quant.blockSignals(False)
        self.license.setChecked(False)
        self._refresh_download_button()
        # The verdict says everything about this repository; the "reading the file list"
        # sentence written before a fallback inspection is the only thing to clear.
        if self.search_status.text() == self.translator.text("local.inspecting"):
            self.search_status.clear()

    def _refresh_fit(self, candidate: Candidate) -> None:
        """Say whether the estimate fits what this machine can give, and where that came from."""
        estimate = megabytes(candidate.estimate.total_mb)
        budget = megabytes(candidate.budget_mb)
        if not candidate.budget_known:
            key = "local.fit_unknown"
            self.verdict_fit.setText(self.translator.text(key, estimate=estimate))
            return
        if candidate.verdict == OVERSIZED:
            key = "local.fit_over"
        elif candidate.cpu_only:
            key = "local.fit_cpu"
        else:
            key = "local.fit_ok"
        self.verdict_fit.setText(self.translator.text(key, estimate=estimate, budget=budget))

    def _refresh_download_button(self) -> None:
        # A model with no bound projector cannot see the screen: it is listed read-only
        # with its reason, never installable from here, whatever the licence tick says.
        ready = bool(self._plan) and self._plan.vision and self.license.isChecked()
        self.download_button.setEnabled(ready)

    def download(self) -> Worker | None:
        """Install the inspected repository, with the licence tick as the consent."""
        plan = self._plan
        if plan is None or not plan.vision or not self.license.isChecked():
            return None
        if plan.local_file:
            entry = ModelEntry(
                id=slug_of(plan.repo),
                path=plan.local_path,
                mmproj=plan.local_projector,
                context=DEFAULT_CONTEXT,
                license=self.translator.text("local.license_confirm"),
            )
        elif plan.url:
            entry = ModelEntry(
                id=slug_of(plan.repo),
                url=plan.url,
                context=DEFAULT_CONTEXT,
                license=self.translator.text("local.license_confirm"),
            )
        else:
            entry = ModelEntry(
                id=self.models().id_for_repo(plan.repo),
                repo=plan.repo,
                filename=self.quant.currentText().strip(),
                context=DEFAULT_CONTEXT,
                license=self.translator.text("local.license_confirm"),
            )
        self.download_progress.setVisible(True)
        self.download_progress.setValue(0)
        self.download_button.setEnabled(False)

        def job(progress: Callable[[int, int], None]) -> Any:
            return self.models().install(entry, accept_license=True, progress=progress, plan=plan)

        return self._run(
            job,
            self.download_progress,
            self._on_downloaded,
            self.search_button,
            after=self._refresh_models,
        )

    def _on_downloaded(self, record: object) -> None:
        identifier = str(getattr(record, "id", ""))
        self.download_progress.setValue(COMPLETED)
        self.search_status.setText(self.translator.text("local.downloaded", model=identifier))
        self.use(identifier)
        self._refresh_models()
        self._refresh_server()

    # ------------------------------------------------------------------- use/rm
    def selected_model(self) -> str:
        """Return the id of the model selected in the table, or an empty string."""
        rows = self.models_table.selectionModel().selectedRows() if self.models_table else []
        if not rows:
            return ""
        item = self.models_table.item(rows[0].row(), 0)
        return item.text() if item is not None else ""

    def use(self, identifier: str = "") -> bool:
        """Point the app at one installed model and switch the provider to it."""
        wanted = identifier or self.selected_model()
        if not wanted:
            return False
        self.config.set("provider.id", "llamacpp-managed")
        self.config.set("provider.model", wanted)
        self.config.set("provider.api_key", "")
        self.config.set("provider.base_url", "")
        self._refresh_models()
        self.changed.emit()
        return True

    def use_selected(self) -> bool:
        """The button: use the highlighted row."""
        return self.use()

    def remove_selected(self) -> bool:
        """Delete one model's weights, after a confirmation that names what goes."""
        identifier = self.selected_model()
        if not identifier:
            return False
        if not self._confirm(
            self.translator.text("local.remove"),
            self.translator.text("local.remove_question", model=identifier),
        ):
            return False
        freed = self.models().remove(identifier, purge=True)
        if str(self.config.get("provider.model", "") or "") == identifier:
            self.config.set("provider.model", "")  # the weights are gone: nothing to load
        self.search_status.setText(
            self.translator.text("local.removed", model=identifier, mb=freed)
        )
        self._refresh_models()
        self.changed.emit()
        return True

    def _on_model_selection_changed(self) -> None:
        """Enable the row actions for what is selected and refresh the update sentence."""
        identifier = self.selected_model()
        records = {record.id: record for record in self.models().records()}
        installed = identifier in records
        self.update_model_button.setEnabled(installed)
        self.remove_previous_button.setEnabled(
            bool(identifier) and installed and self.models().has_previous(identifier)
        )
        self._load_entry_controls(identifier)
        self._render_model_update_note()

    def _entry_widgets(self) -> tuple[QWidget, ...]:
        """Every widget of the per-model settings form, in display order."""
        return (
            self.entry_quant,
            self.entry_mmproj,
            self.entry_chat_template,
            self.entry_context,
            self.entry_gpu_layers,
            self.entry_threads,
            self.entry_batch,
            self.entry_flash,
            self.entry_jinja,
            self.entry_priority,
            self.entry_temp,
            self.entry_top_p,
            self.entry_top_k,
            self.entry_min_p,
            self.entry_idle,
            self.entry_extra,
        )

    def _load_entry_controls(self, identifier: str) -> None:
        """Show the selected model's settings, or disarm the editor when none is picked."""
        has_model = bool(identifier)
        for widget in (*self._entry_widgets(), self.save_entry_button):
            widget.setEnabled(has_model)
        if not has_model:
            self.entry_model.setText(self.translator.text("local.entry_none"))
            return
        try:
            entry = self.models().entry(identifier)
        except (ModelError, LocalError):
            entry = None
        self.entry_model.setText(self.translator.text("local.entry_model", model=identifier))
        if entry is None:  # pragma: no cover - a selected row always names a known entry
            return
        self.entry_quant.setText(entry.filename)
        self.entry_mmproj.setText(entry.mmproj)
        self.entry_chat_template.setText(entry.chat_template)
        self.entry_context.setValue(entry.context)
        self.entry_gpu_layers.setValue(entry.gpu_layers)
        self.entry_threads.setValue(entry.threads)
        self.entry_batch.setValue(entry.batch)
        self.entry_flash.setChecked(entry.flash_attn)
        self.entry_jinja.setChecked(entry.jinja)
        priority = self.entry_priority.findData(entry.priority)
        self.entry_priority.setCurrentIndex(priority if priority >= 0 else 0)
        self.entry_temp.setValue(entry.temp)
        self.entry_top_p.setValue(entry.top_p)
        self.entry_top_k.setValue(entry.top_k)
        self.entry_min_p.setValue(entry.min_p)
        self.entry_idle.setValue(entry.idle_unload_s)
        self.entry_extra.setText(" ".join(entry.extra_args))

    def _on_entry_edited(self, *_args: object) -> None:
        """Clear the last save sentence once the form no longer matches it."""
        if self.entry_status.text():
            self.entry_status.clear()

    def _entry_extra_args(self) -> tuple[str, ...]:
        """Split the extra-arguments line into the argv items llama-server receives."""
        text = self.entry_extra.text().strip()
        if not text:
            return ()
        try:
            return tuple(shlex.split(text))
        except ValueError:
            return tuple(text.split())

    def save_entry(self) -> bool:
        """Persist the per-model settings of the selected row into the configuration."""
        identifier = self.selected_model()
        if not identifier:
            self.entry_status.setText(self.translator.text("local.entry_none"))
            return False
        try:
            current = self.models().entry(identifier)
            entry = ModelEntry(
                id=current.id,
                repo=current.repo,
                filename=self.entry_quant.text().strip(),
                mmproj=self.entry_mmproj.text().strip(),
                path=current.path,
                url=current.url,
                context=self.entry_context.value(),
                gpu_layers=self.entry_gpu_layers.value(),
                threads=self.entry_threads.value(),
                batch=self.entry_batch.value(),
                flash_attn=self.entry_flash.isChecked(),
                chat_template=self.entry_chat_template.text().strip(),
                jinja=self.entry_jinja.isChecked(),
                priority=str(self.entry_priority.currentData() or "normal"),
                temp=self.entry_temp.value(),
                top_p=self.entry_top_p.value(),
                top_k=self.entry_top_k.value(),
                min_p=self.entry_min_p.value(),
                idle_unload_s=self.entry_idle.value(),
                license=current.license,
                extra_args=self._entry_extra_args(),
            )
            self.models().save_entry(entry)
        except ModelError as exc:
            self.entry_status.setText(str(exc))
            return False
        self.entry_status.setText(self.translator.text("local.entry_saved", model=identifier))
        self.changed.emit()
        return True

    def _render_model_update_note(self) -> None:
        """Show the last model update check in one full sentence."""
        if not self._model_updates:
            return
        identifier = self.selected_model()
        update = self._model_updates.get(identifier)
        if update is None:
            update = next(
                (item for item in self._model_updates.values() if item.due),
                next(iter(self._model_updates.values())),
            )
        if update.due:
            text = self.translator.text(
                "local.update_available",
                model=update.id,
                size=megabytes(update.size / MIB),
            )
        elif update.state == "current":
            text = self.translator.text("local.update_current", model=update.id)
        elif update.state == "local":
            text = self.translator.text("local.update_local", model=update.id)
        elif update.state == "error":
            text = self.translator.text("local.update_error", model=update.id, reason=update.reason)
        else:
            text = self.translator.text("local.update_nothing")
        self.model_update_note.setText(text)
        self.model_update_note.setVisible(True)

    def check_model_updates(self) -> Worker:
        """Ask the repository of every installed model whether it published a new build."""
        return self._run(
            lambda _progress: self.models().check_updates(),
            None,
            self._on_model_updates_checked,
            self.check_updates_button,
            after=self._refresh_models,
        )

    def _on_model_updates_checked(self, outcome: object) -> None:
        updates = outcome if isinstance(outcome, tuple) else ()
        self._model_updates = {item.id: item for item in updates if isinstance(item, ModelUpdate)}
        self._refresh_models()
        self.changed.emit()
        if not self._model_updates:
            self.model_update_note.setText(self.translator.text("local.update_nothing"))
            self.model_update_note.setVisible(True)
            return
        self._render_model_update_note()

    def update_selected(self) -> Worker | None:
        """Download the newer build of the selected model beside the old one."""
        identifier = self.selected_model()
        records = {record.id: record for record in self.models().records()}
        if not identifier or identifier not in records:
            self.model_update_note.setText(self.translator.text("local.update_nothing"))
            self.model_update_note.setVisible(True)
            return None
        if self.server().status().running:
            self.model_update_note.setText(self.translator.text("local.update_running"))
            self.model_update_note.setVisible(True)
            return None
        update = self._model_updates.get(identifier)
        if update is None:
            self.model_update_note.setText(self.translator.text("local.update_check_first"))
            self.model_update_note.setVisible(True)
            return None
        if not update.due:
            if update.state == "current":
                self.model_update_note.setText(
                    self.translator.text("local.update_current", model=identifier)
                )
            elif update.state == "local":
                self.model_update_note.setText(
                    self.translator.text("local.update_local", model=identifier)
                )
            elif update.state == "error":
                self.model_update_note.setText(
                    self.translator.text(
                        "local.update_error", model=identifier, reason=update.reason
                    )
                )
            else:
                self.model_update_note.setText(update.describe())
            self.model_update_note.setVisible(True)
            return None
        if not self._confirm(
            self.translator.text("local.update_model"),
            self.translator.text(
                "local.update_confirm",
                model=identifier,
                size=megabytes(update.size / MIB),
            ),
        ):
            return None
        return self._run(
            lambda progress: self.models().upgrade(
                identifier, accept_license=True, progress=progress
            ),
            self.model_progress,
            self._on_model_upgraded,
            self.update_model_button,
            after=self._refresh_models,
        )

    def _on_model_upgraded(self, outcome: object) -> None:
        identifier = str(getattr(outcome, "id", "") or self.selected_model())
        self._model_updates.pop(identifier, None)
        self.model_update_note.setText(self.translator.text("local.update_done", model=identifier))
        self.model_update_note.setVisible(True)
        self._refresh_models()
        self.changed.emit()

    def remove_previous_selected(self) -> bool:
        """Delete the weights the last update kept, after an explicit confirmation."""
        identifier = self.selected_model()
        if not identifier or not self.models().has_previous(identifier):
            self.model_update_note.setText(
                self.translator.text("local.previous_none", model=identifier or "—")
            )
            self.model_update_note.setVisible(True)
            return False
        mb = int(self.models().previous_bytes(identifier) / MIB)
        if not self._confirm(
            self.translator.text("local.remove_previous"),
            self.translator.text("local.previous_confirm", model=identifier, mb=mb),
        ):
            return False
        freed = self.models().discard_previous(identifier)
        self.model_update_note.setText(
            self.translator.text("local.previous_removed", model=identifier, mb=freed)
        )
        self.model_update_note.setVisible(True)
        self._refresh_models()
        self.changed.emit()
        return True

    # ------------------------------------------------------------------ devices
    def _on_device_changed(self) -> None:
        policy = str(self.policy.currentData() or "auto")
        value = self.device_index.value()
        if policy == "auto":  # the index only means something in manual mode
            value = -1
        self.config.set("llamacpp.device_policy", policy)
        self.config.set("llamacpp.device_index", value)
        self.config.set("llamacpp.vram_headroom_mb", self.headroom.value())
        weights = [part.strip() for part in self.split.text().split(",") if part.strip()]
        self.config.set("llamacpp.tensor_split", weights)
        # An empty picker has not been filled from the hardware yet: writing "auto" here
        # would overwrite a configuration that was set by hand.
        backend = str(self.backend.currentData() or "auto")
        if self.backend.count():
            self.config.set("llamacpp.backend", backend)
        self.device_index.setEnabled(policy in ("manual", "split"))
        self.split.setEnabled(policy == "split")
        if self._report is not None:
            # The note follows the picker: an explicit value the cards cannot run says so
            # immediately, without a second enumeration of the hardware.
            self.backend_note.setText(self._backend_reason_text(self._report, backend))
        self.changed.emit()

    # ------------------------------------------------------------------ process
    def start_server(self) -> Worker | None:
        """Start llama-server on the selected model, with the state reported as it loads."""
        self.server_state.setText(self.translator.text("local.starting"))

        def job(_progress: Callable[[int, int], None]) -> Any:
            return self.server().start(self._model_path(), entry=self.runtime().entry())

        return self._run(job, None, lambda _state: self._refresh_server(), self.start_button)

    def _model_path(self) -> str:
        entry = self.runtime().entry()
        path = self.models().model_path(entry)
        return str(path or "")

    def stop_server(self) -> None:
        """Stop the server and show the state it stopped in."""
        try:
            self.server().stop()
        except ServerError as exc:  # pragma: no cover - the message is the point
            self.server_state.setText(str(exc))
        self._refresh_server()

    # ------------------------------------------------------------------- worker
    def _run(
        self,
        job: Callable[[Callable[[int, int], None]], Any],
        progress_bar: QProgressBar | None,
        on_done: Callable[[object], None],
        button: QPushButton,
        after: Callable[[], None] | None = None,
    ) -> Worker:
        worker = Worker(job, self)
        self._workers.append(worker)
        button.setEnabled(False)
        if progress_bar is not None:
            progress_bar.setVisible(True)
            progress_bar.setRange(0, 0)
            worker.advanced.connect(
                lambda done, total: self._on_progress(progress_bar, done, total)
            )

        def finished() -> None:
            button.setEnabled(True)
            if progress_bar is not None:
                progress_bar.setRange(0, 100)
            # The page may have refreshed itself into a state where the button has nothing
            # left to do (a build that is now installed): let it have the last word.
            if after is not None:
                after()

        worker.done.connect(on_done)
        worker.failed.connect(lambda detail: self._on_failed(detail, progress_bar))
        worker.finished.connect(finished)
        worker.finished.connect(
            lambda: self._workers.remove(worker) if worker in self._workers else None
        )
        worker.start()
        return worker

    def _on_progress(self, bar: QProgressBar, done: int, total: int) -> None:
        if total <= 0:
            bar.setRange(0, 0)
            return
        bar.setRange(0, 100)
        bar.setValue(min(COMPLETED, int(done * COMPLETED / total)))

    def _on_failed(self, detail: str, progress_bar: QProgressBar | None) -> None:
        if progress_bar is not None:
            progress_bar.setVisible(False)
        message = detail if detail else self.translator.text("local.failed_generic")
        if progress_bar is self.binary_progress:
            self.binary_note.setText(message)
        elif progress_bar is self.model_progress:
            self.model_update_note.setText(message)
            self.model_update_note.setVisible(True)
        else:
            self.search_status.setText(message)

    @staticmethod
    def _ask(title: str, question: str) -> bool:
        answer = QMessageBox.question(
            None,
            title,
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ------------------------------------------------------------------- config
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the device, binary and runtime choices into the configuration."""
        target = config if config is not None else self.config
        # The two schema-driven forms own their keys outright, so they write into whatever
        # tree the caller is collecting — the same one a Save writes to disk.
        self.binary_form.apply_to_config(target)
        self.runtime_form.apply_to_config(target)
        if target is not self.config:
            for key in (
                "provider.id",
                "provider.model",
                "provider.api_key",
                "provider.base_url",
                "llamacpp.backend",
                "llamacpp.device_policy",
                "llamacpp.device_index",
                "llamacpp.vram_headroom_mb",
                "llamacpp.tensor_split",
            ):
                value = self.config.get(key, None)
                if value is not None:
                    target.set(key, value)
            models = self.config.get("llamacpp.models") or []
            if models:
                target.section("llamacpp")["models"] = [
                    dict(table) for table in models if isinstance(table, dict)
                ]
        return target

    def load_from_config(self) -> None:
        """Fill the controls from the configuration, without emitting changes."""
        if not self.backend.count():
            self._refresh_backends(
                self._report if self._report is not None else self._devices_factory()
            )
        for widget in (self.policy, self.device_index, self.split, self.headroom, self.backend):
            widget.blockSignals(True)
        wanted_backend = str(self.config.get("llamacpp.backend", "auto") or "auto")
        found_backend = self.backend.findData(wanted_backend)
        self.backend.setCurrentIndex(found_backend if found_backend >= 0 else 0)
        index = self.policy.findData(
            str(self.config.get("llamacpp.device_policy", "auto") or "auto")
        )
        self.policy.setCurrentIndex(max(0, index))
        self.device_index.setValue(int(self.config.get("llamacpp.device_index", -1) or -1))
        self.split.setText(
            ",".join(str(item) for item in self.config.get("llamacpp.tensor_split") or [])
        )
        self.headroom.setValue(int(self.config.get("llamacpp.vram_headroom_mb", 2048) or 0))
        for widget in (self.policy, self.device_index, self.split, self.headroom, self.backend):
            widget.blockSignals(False)
        self.binary_form.load_from_config(self.config)
        self.runtime_form.load_from_config(self.config)
        self._on_device_changed()


def default_repo() -> str:
    """Return the repository the first run offers, for the empty-state sentence."""
    return DEFAULT_MODEL_REPO


def plan_summary(plan: Mapping[str, Any] | None) -> str:  # pragma: no cover - debugging aid
    if not plan:
        return ""
    return str(plan)


__all__ = [
    "BACKENDS",
    "BINARY_KEYS",
    "POLICIES",
    "RUNTIME_KEYS",
    "LocalModelPage",
    "Worker",
    "default_repo",
    "megabytes",
    "slug_of",
]
