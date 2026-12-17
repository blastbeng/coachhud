"""The Provider page: which model answers, at which endpoint, with which key.

The catalog supplies a default endpoint and model presets, but a self-hosted
provider (Ollama, LiteLLM, llama.cpp, a custom endpoint) only works with the URL
the user actually runs. The endpoint box therefore always shows the URL in use —
the override when there is one, the catalog default otherwise — and "Use default"
takes the override back. Saving keeps ``provider.base_url`` empty while the box
matches the catalog, so a catalog update still reaches the user.

"Test connection" runs ``list_models()`` against the configured endpoint on a
worker thread, reports the real error when it fails and fills the model list when
it succeeds. Nothing here blocks the window, and nothing is written to disk until
the window's Save button is pressed.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from coachhud.catalog import ProviderSpec
from coachhud.config import Config
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.providers.keys import env_names, key_source, store_api_key
from coachhud.ui.form import SettingsForm, show_from_start
from coachhud.ui.provider_info import (
    VISION_BLOCKED_KEY,
    connection_label,
    vision_blocked,
)
from coachhud.ui.provider_picker import ProviderPicker

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtWidgets import (
        QComboBox,
        QFormLayout,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the provider page needs PySide6; install the runtime dependencies") from exc

LIMIT_FIELDS = (
    "max_tokens",
    "temperature",
    "timeout_s",
    "retries",
    "vision",
    # The two spend caps. The pipeline enforces them with a hard stop, so leaving them out
    # of the limits group made the only way to set a budget the file itself.
    "budget_tokens_per_session",
    "budget_requests_per_session",
)
KEY_STORAGES = ("keyring", "env", "plaintext")
#: The bundled llama.cpp provider, the one whose cost is the user own hardware.
MANAGED_PROVIDER = "llamacpp-managed"
#: The auth value that means "this app runs the server": no key, no endpoint to type.
MANAGED_AUTH = "managed_loopback"


def endpoint_of(config: Config, spec: ProviderSpec | None) -> str:
    """Return the endpoint in use: the override, else the catalog default."""
    override = str(config.get("provider.base_url", "") or "").strip()
    if override:
        return override.rstrip("/")
    return (spec.base_url if spec else "").rstrip("/")


def validate_endpoint(text: str, spec: ProviderSpec | None) -> str | None:
    """Return the reason an endpoint cannot be used, or None when it is fine."""
    value = text.strip()
    if not value:
        if spec is not None and not spec.base_url:
            return "provider.error_endpoint_required"
        return "provider.error_endpoint_empty"
    if not value.startswith(("http://", "https://")):
        return "provider.error_url"
    return None


class ProbeThread(QThread):
    """Asks the configured endpoint for its model list, off the interface thread."""

    succeeded = Signal(list)
    failed = Signal(str)
    #: ``("provider:model", "yes"|"no")`` when the catalog had no answer for the vision
    #: capability: the probe settles it once and the page writes it into the configuration.
    vision_resolved = Signal(str, str)

    def __init__(
        self,
        config: Config,
        parent: QWidget | None = None,
        *,
        job: Callable[[], list[str]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._job = job

    def run(self) -> None:  # pragma: no cover - thread body, exercised through the UI
        from coachhud.providers import registry
        from coachhud.providers.vision import probe_vision, vision_key

        provider = None
        try:
            if self._job is not None:
                models = list(self._job())
            else:
                provider = registry.create(self._config)
                models = list(provider.list_models())
        except Exception as exc:  # the real error is what the user needs to read
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        if provider is not None:
            capabilities = getattr(provider, "capabilities", None)
            if str(getattr(capabilities, "vision", "unknown") or "unknown") == "unknown":
                # The endpoint answered, so this is the moment to settle the one capability
                # the catalog left open: a tiny generated image, asked once and remembered.
                state, _detail = probe_vision(provider)
                if state in ("yes", "no"):
                    key = vision_key(str(getattr(provider, "id", "")), str(provider.model))
                    self.vision_resolved.emit(key, state)
        self.succeeded.emit(models)


class ProviderSettings(QWidget):
    """The catalog picker plus the connection card for the selected provider."""

    changed = Signal()
    #: The bundled model has its own screen: the card sends the user there instead of
    #: duplicating a download button in two places.
    open_local = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._probe: ProbeThread | None = None
        #: The vision state the connection test settled for this endpoint, if it had to:
        #: the success line carries it, so the user reads one answer instead of two.
        self._vision_state = ""

        self.picker = ProviderPicker(self, buttons=False, translator=self.translator)
        self.picker.side.hide()
        self.picker.setMinimumWidth(420)
        for column in (2, 3):  # vision and embeddings live in the card's badge
            self.picker.tree.setColumnHidden(column, True)
        self.card = self._build_card()
        self.form = SettingsForm(
            self.config,
            section="provider",
            only=LIMIT_FIELDS,
            translator=self.translator,
            parent=self,
        )

        split = QHBoxLayout()
        split.setSpacing(16)
        split.addWidget(self.picker, 5)
        split.addWidget(self.card, 4, Qt.AlignmentFlag.AlignTop)

        limits = QGroupBox(self.translator.text("provider.limits"))
        limits.setMaximumWidth(620)
        limits_layout = QVBoxLayout(limits)
        limits_layout.addWidget(self.form)

        scroll_body = QWidget()
        body = QVBoxLayout(scroll_body)
        body.addLayout(split, 1)
        body.addWidget(limits)
        body.addStretch(1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(scroll_body)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)

        self.picker.provider_selected.connect(self._on_provider_changed)
        self.picker.select(str(self.config.get("provider.id", "") or ""))
        self._load()

    # ---------------------------------------------------------------- the card
    def _build_card(self) -> QWidget:
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self.title = QLabel(card)
        self.title.setObjectName("cardTitle")
        self.badge = QLabel(card)
        self.badge.setProperty("role", "pill")
        self.notes = QLabel(card)
        self.notes.setWordWrap(True)
        self.notes.setProperty("role", "muted")
        # The bundled model is the only provider whose cost is on this machine: the
        # same sentence the first run shows stays in front of whoever changes it later.
        self.local_note = QLabel(card)
        self.local_note.setWordWrap(True)
        self.local_note.setProperty("role", "warning")
        self.local_note.setText(self.translator.text("onboarding.inference.local_note"))
        self.local_note.setVisible(False)

        # The bundled model needs no endpoint and no key: those two fields are the
        # server's, and the server is ours. This block says what is installed instead,
        # and is the only thing the card shows in that mode.
        self.local_box = QFrame(card)
        self.local_box.setObjectName("elevated")
        local_layout = QVBoxLayout(self.local_box)
        local_layout.setContentsMargins(14, 12, 14, 12)
        local_layout.setSpacing(6)
        self.local_state = QLabel(self.local_box)
        self.local_state.setWordWrap(True)
        self.local_state.setProperty("role", "strong")
        self.local_detail = QLabel(self.local_box)
        self.local_detail.setWordWrap(True)
        self.local_detail.setProperty("role", "muted")
        self.local_button = QPushButton(self.translator.text("provider.local_open"), self.local_box)
        self.local_button.setProperty("variant", "primary")
        self.local_button.clicked.connect(self.open_local.emit)
        local_layout.addWidget(self.local_state)
        local_layout.addWidget(self.local_detail)
        local_layout.addWidget(self.local_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.local_box.setVisible(False)

        self.endpoint = QLineEdit(card)
        self.endpoint.setClearButtonEnabled(True)
        self.endpoint.setPlaceholderText(self.translator.text("provider.endpoint_placeholder"))
        self.endpoint.textChanged.connect(self._on_endpoint_typed)
        self.reset_endpoint = QPushButton(self.translator.text("provider.use_default"), card)
        self.reset_endpoint.clicked.connect(self._on_reset_endpoint)
        endpoint_row = QHBoxLayout()
        endpoint_row.setContentsMargins(0, 0, 0, 0)
        endpoint_row.addWidget(self.endpoint, 1)

        self.endpoint_hint = QLabel(card)
        self.endpoint_hint.setWordWrap(True)
        self.endpoint_hint.setProperty("role", "muted")
        # "Use default" sits with the hint rather than beside the box: the card is one
        # column of a splitter, and the button took a third of the width the address
        # needs — `https://api.openai.com/v1` was cut before the host ended.
        hint_row = QHBoxLayout()
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.addWidget(self.endpoint_hint, 1)
        hint_row.addWidget(self.reset_endpoint, 0, Qt.AlignmentFlag.AlignTop)

        self.model = QComboBox(card)
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.editTextChanged.connect(lambda _text: self._validate())

        self.key = QLineEdit(card)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setClearButtonEnabled(True)
        self.key.textChanged.connect(lambda _text: self.changed.emit())
        self.storage = QComboBox(card)
        self.storage.addItems(KEY_STORAGES)
        self.storage.currentTextChanged.connect(self._on_storage_changed)

        self.region = QLineEdit(card)
        self.api_version = QLineEdit(card)

        self.test_button = QPushButton(self.translator.text("provider.test"), card)
        self.test_button.clicked.connect(self.test_connection)
        self.test_status = QLabel(card)
        self.test_status.setWordWrap(True)
        self.test_status.setProperty("role", "muted")

        form = QFormLayout()
        form.setLabelAlignment(form.labelAlignment())
        form.setSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self._form = form
        self.endpoint_row = QWidget(card)
        self.endpoint_row.setLayout(endpoint_row)
        form.addRow(self.translator.text("provider.endpoint"), self.endpoint_row)
        self.endpoint_hint_row = QWidget(card)
        self.endpoint_hint_row.setLayout(hint_row)
        form.addRow("", self.endpoint_hint_row)
        form.addRow(self.translator.text("provider.model"), self.model)
        self.key_row = QWidget(card)
        key_row = QHBoxLayout(self.key_row)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(self.key, 1)
        key_row.addWidget(self.storage)
        form.addRow(self.translator.text("provider.key"), self.key_row)
        form.addRow(self.translator.text("provider.region"), self.region)
        form.addRow(self.translator.text("provider.version"), self.api_version)

        actions = QHBoxLayout()
        actions.addWidget(self.test_button)
        actions.addWidget(self.test_status, 1)

        layout.addWidget(self.title)
        layout.addWidget(self.badge)
        layout.addWidget(self.notes)
        layout.addWidget(self.local_note)
        layout.addWidget(self.local_box)
        layout.addLayout(form)
        layout.addLayout(actions)
        layout.addStretch(1)
        return card

    # ------------------------------------------------------------- selection
    def spec(self) -> ProviderSpec | None:
        """Return the selected catalog entry."""
        return self.picker.selected_spec()

    def _load(self) -> None:
        """Fill the card from the configuration and the selected provider."""
        spec = self.spec()
        if spec is None:
            self.title.setText(self.translator.text("provider.none"))
            return
        self.title.setText(spec.label)
        self.badge.setText(connection_label(spec))
        self.notes.setText(spec.notes)
        self.notes.setVisible(bool(spec.notes))

        self.endpoint.blockSignals(True)
        show_from_start(self.endpoint, endpoint_of(self.config, spec))
        self.endpoint.blockSignals(False)

        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem("", "")
        for model_id in spec.model_ids():
            self.model.addItem(model_id, model_id)
        current = str(self.config.get("provider.model", "") or "") or spec.default_model
        self.model.setEditText(current)
        self.model.blockSignals(False)

        managed = spec.auth == MANAGED_AUTH
        self.key.blockSignals(True)
        self.key.setText(str(self.config.get("provider.api_key", "") or ""))
        self.key.setEnabled(spec.auth not in ("none", MANAGED_AUTH))
        self.key.blockSignals(False)
        self.storage.blockSignals(True)
        self.storage.setCurrentText(str(self.config.get("provider.api_key_storage", "keyring")))
        self.storage.blockSignals(False)
        self._form.setRowVisible(self.key_row, not managed and spec.auth != "none")
        # The managed row has no endpoint to type and no key to paste: both are the
        # server's, and the card shows what is installed instead of an empty box.
        self._form.setRowVisible(self.endpoint_row, not managed)
        self._form.setRowVisible(self.endpoint_hint_row, not managed)
        self.local_box.setVisible(managed)
        if managed:
            self._load_managed()
        self.region.setText(str(self.config.get("provider.region", "") or spec.region))
        self._form.setRowVisible(self.region, spec.region != "" or spec.family == "bedrock")
        self.api_version.setText(
            str(self.config.get("provider.api_version", "") or spec.api_version)
        )
        self._form.setRowVisible(
            self.api_version, spec.api_version != "" or spec.id.startswith("azure")
        )
        self._refresh_hints()
        self._validate()

    def _load_managed(self) -> None:
        """Describe the bundled model in the card: installed, missing, or which one runs."""
        from coachhud.llamacpp.runtime import LocalRuntime

        try:
            state = LocalRuntime(self.config).readiness()
        except Exception as exc:  # a broken data folder is a sentence, not a crash
            self.local_state.setText(self.translator.text("provider.local_unavailable"))
            self.local_detail.setText(str(exc))
            return
        if state.ready:
            self.local_state.setText(
                self.translator.text(
                    "provider.local_ready",
                    model=state.model_id,
                    vision=self.translator.text(
                        "local.vision_yes" if state.vision else "local.vision_no"
                    ),
                )
            )
        else:
            self.local_state.setText(self.translator.text("provider.local_not_ready"))
        detail = state.reason or state.device or ""
        if state.estimate_mb:
            detail = "; ".join(
                part
                for part in (
                    self.translator.text("provider.local_estimate", mb=state.estimate_mb),
                    detail,
                )
                if part
            )
        self.local_detail.setText(detail)

    def _on_provider_changed(self, _provider_id: str) -> None:
        """The catalog selection changed: show that provider's endpoint and model."""
        spec = self.spec()
        if spec is None:
            return
        if self.picker.text_only_selected():
            # Listed with its reason, never activated: vision is required, so the page
            # keeps the previous provider and says what is missing.
            self._load()
            self.changed.emit()
            return
        self.config.set("provider.id", spec.id)
        if (
            spec.auth != MANAGED_AUTH
            and str(self.config.get("provider.model", "") or "") not in spec.model_ids()
        ):
            # The bundled model's name is a downloaded entry, not a catalog preset: the
            # preset list knows nothing about it, so it must survive the selection.
            self.config.set("provider.model", "")
        if spec.api_key_env:
            self.config.set("provider.api_key_env", spec.api_key_env)
        self.config.set("provider.vision", spec.vision)
        self._load()
        self.changed.emit()

    def _refresh_hints(self) -> None:
        spec = self.spec()
        managed = spec is not None and spec.auth == MANAGED_AUTH
        self.local_note.setVisible(spec is not None and spec.id == MANAGED_PROVIDER)
        self.local_box.setVisible(managed)
        if managed:
            if spec.auth != "none":
                self.key.setPlaceholderText(self.translator.text("provider.local_no_key"))
            self.test_button.setEnabled(True)
            return
        default = spec.base_url.rstrip("/") if spec and spec.base_url else ""
        if default:
            self.endpoint_hint.setText(self.translator.text("provider.endpoint_hint", url=default))
        else:
            self.endpoint_hint.setText(self.translator.text("provider.endpoint_none"))
        self.reset_endpoint.setEnabled(bool(default) and self.endpoint.text().strip() != default)
        if spec is not None and spec.auth != "none":
            names = env_names(self.config, spec)
            env = names[0] if names else "COACH_API_KEY"
            source = key_source(self.config, spec)
            self.key.setPlaceholderText(
                self.translator.text("provider.key_saved", source=source, env=env)
            )
            self.key.setEnabled(str(self.storage.currentText()) != "env")
        else:
            self.key.setPlaceholderText(self.translator.text("provider.auth_none"))
            self.key.setEnabled(False)

    def _on_storage_changed(self, _text: str) -> None:
        self._refresh_hints()
        self.changed.emit()

    def _on_endpoint_typed(self, _text: str) -> None:
        self._refresh_hints()
        self._validate()
        if self._probe is None or not self._probe.isRunning():
            self.test_status.clear()  # a result belongs to the URL that was probed
        self.changed.emit()

    def _on_reset_endpoint(self) -> None:
        spec = self.spec()
        if spec is not None:
            show_from_start(self.endpoint, spec.base_url.rstrip("/"))
        self._validate()
        self.changed.emit()

    def _validate(self) -> bool:
        """Show the reason the endpoint is unusable, and gate the test button."""
        spec = self.spec()
        if spec is not None and spec.auth == MANAGED_AUTH:
            # Nothing to type: the endpoint is resolved from the server we start.
            self.endpoint.setProperty("invalid", False)
            self.test_button.setEnabled(True)
            return True
        reason = validate_endpoint(self.endpoint.text(), self.spec())
        if reason:
            self.endpoint.setProperty("invalid", True)
            self.endpoint_hint.setText(self.translator.text(reason))
            self.endpoint_hint.setProperty("role", "error")
            self.test_button.setEnabled(False)
            ok = False
        else:
            self.endpoint.setProperty("invalid", False)
            self.endpoint_hint.setProperty("role", "muted")
            self.test_button.setEnabled(True)
            self._refresh_hints()
            ok = True
        for widget in (self.endpoint, self.endpoint_hint):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        return ok

    # ---------------------------------------------------------------- probing
    def test_connection(self) -> ProbeThread | None:
        """Probe the endpoint on a worker thread; return the thread."""
        if self._probe is not None and self._probe.isRunning():
            return None
        if not self._validate():
            return None
        config = Config.from_dict(self.config.effective().to_dict())
        self.apply_to_config(config)
        config.set(
            "provider.timeout_s",
            min(float(config.get("provider.timeout_s", 60.0) or 60.0), 10.0),
        )
        self.test_status.setProperty("role", "muted")
        self.test_status.setText(self.translator.text("provider.testing"))
        self.test_button.setEnabled(False)
        self._vision_state = ""  # a verdict belongs to the model that was probed
        spec = self.spec()
        if spec is not None and spec.auth == MANAGED_AUTH:
            # The probe of the bundled model starts it: there is no server to ask before.
            from coachhud.llamacpp.runtime import LocalRuntime

            self._probe = ProbeThread(
                config, self, job=lambda: LocalRuntime(config).provider().list_models()
            )
        else:
            self._probe = ProbeThread(config, self)
        self._probe.succeeded.connect(self._on_probe_ok)
        self._probe.failed.connect(self._on_probe_failed)
        self._probe.vision_resolved.connect(self._on_vision_resolved)
        self._probe.finished.connect(lambda: self.test_button.setEnabled(True))
        self._probe.start()
        return self._probe

    def _on_vision_resolved(self, key: str, state: str) -> None:
        """Remember the probed capability and keep it for the success line.

        The probe result is written into the configuration here, on the interface thread:
        the worker only reports what the endpoint answered, so the file write belongs to
        the page that owns the config and never races the request it is about to allow.
        """
        from coachhud.providers.vision import remember_vision

        remember_vision(self.config, key, state)
        self._vision_state = state

    def _on_probe_ok(self, models: list) -> None:
        self.test_status.setProperty("role", "success")
        # One full sentence per outcome: the vision verdict replaces the line instead of
        # being glued to it, because a fragment cannot be translated on its own.
        key = {
            "yes": "provider.test_ok_vision_yes",
            "no": "provider.test_ok_vision_no",
        }.get(self._vision_state, "provider.test_ok")
        self.test_status.setText(
            self.translator.text(key, count=len(models), models=", ".join(models[:6]))
        )
        if models:
            current = self.model.currentText().strip()
            self.model.blockSignals(True)
            self.model.clear()
            self.model.addItem("", "")
            for model_id in models:
                self.model.addItem(str(model_id), str(model_id))
            self.model.setEditText(current or str(models[0]))
            self.model.blockSignals(False)
        self.test_status.style().unpolish(self.test_status)
        self.test_status.style().polish(self.test_status)

    def _on_probe_failed(self, detail: str) -> None:
        self.test_status.setProperty("role", "error")
        self.test_status.setText(self.translator.text("provider.test_fail", detail=detail))
        self.test_status.style().unpolish(self.test_status)
        self.test_status.style().polish(self.test_status)

    # ---------------------------------------------------------------- binding
    def problems(self) -> list[str]:
        """Return the reasons the page cannot be saved, translated for the user."""
        spec = self.spec()
        reasons: list[str] = []
        if spec is not None and vision_blocked(spec):
            reasons.append(self.translator.text(VISION_BLOCKED_KEY))
        if spec is not None and spec.auth == MANAGED_AUTH:
            # The bundled model is saved without an endpoint and without a key; what it
            # needs is a downloaded model, and that is the local page's business.
            return reasons
        reason = validate_endpoint(self.endpoint.text(), spec)
        if reason:
            reasons.append(self.translator.text(reason))
        model = self.model.currentText().strip()
        if spec is not None and not model and not spec.default_model:
            reasons.append(self.translator.text("provider.error_model"))
        return reasons

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the card into ``config`` without touching the disk."""
        target = config if config is not None else self.config
        spec = self.spec()
        if spec is not None:
            target.set("provider.id", spec.id)
            text = self.endpoint.text().strip().rstrip("/")
            default = spec.base_url.rstrip("/")
            target.set("provider.base_url", "" if text == default else text)
            model = self.model.currentText().strip()
            if spec.auth == MANAGED_AUTH:
                # The model is an entry id the local page owns: a catalog preset here
                # would overwrite the one the user downloaded and selected.
                target.set("provider.api_key", "")
            else:
                target.set("provider.model", "" if model == spec.default_model else model)
            target.set("provider.api_key_storage", str(self.storage.currentText()))
            if spec.auth not in ("none", MANAGED_AUTH):
                target.set("provider.api_key_env", spec.api_key_env or "COACH_API_KEY")
            if self.region.isVisible():
                target.set("provider.region", self.region.text().strip())
            if self.api_version.isVisible():
                target.set("provider.api_version", self.api_version.text().strip())
            self._apply_key(spec, target)
        self.form.apply_to_config(target)
        self.config = target
        return target

    def _apply_key(self, spec: ProviderSpec, target: Config) -> None:
        """Store a freshly typed key where the user asked for it to live."""
        typed = self.key.text().strip()
        if spec.auth in ("none", MANAGED_AUTH) or not typed:
            return  # nothing to store: no credential exists for a server we start
        storage = str(self.storage.currentText())
        if storage == "plaintext":
            target.set("provider.api_key", typed)
            return
        target.set("provider.api_key", "")
        if storage == "keyring":
            with contextlib.suppress(Exception):  # no backend: the env stays the fallback
                store_api_key(spec.id, typed)

    def load_from_config(self, config: Config) -> None:
        """Show ``config`` on the page."""
        self.config = config
        self.form.load_from_config(config)
        self._load()


__all__ = ["ProbeThread", "ProviderSettings", "endpoint_of", "validate_endpoint"]
