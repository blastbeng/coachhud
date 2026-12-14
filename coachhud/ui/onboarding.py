"""First run: provider, key, window, delivery — with the fair-play notice first.

The walkthrough writes the user configuration and nothing else. It states the
fair-play position before anything else is chosen and will not go on until it is
acknowledged; the acknowledgement is stored in ``app.fair_play_ack`` so the notice is
shown once, not on every start. A key goes to the keyring through an injected
callback, never into the file, and the connection test is injected too, so the whole
flow is exercisable headless and offline.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from coachhud.capture import EnumerationError, Target, enumerate_windows, store_target
from coachhud.catalog import ProviderSpec, specs
from coachhud.config import Config, ConfigError
from coachhud.i18n import (
    LANGUAGE_LABELS,
    Translator,
    available_languages,
)
from coachhud.i18n import translator as make_translator
from coachhud.mcpclient import mcp_enabled
from coachhud.memory import memory_enabled
from coachhud.providers.keys import store_api_key
from coachhud.search import search_enabled
from coachhud.ui.form import ChannelList

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the walkthrough needs PySide6; install the runtime dependencies") from exc

Enumerator = Callable[[], Sequence[Target]]
Tester = Callable[[str, str], str]
KeyStore = Callable[[str, str], None]

TARGET_ROLE = Qt.ItemDataRole.UserRole
FIRST_ATTACHMENT = "panel"
#: The provider a fresh install starts from when the configured one is not in the catalog.
DEFAULT_PROVIDER = "openai"


def probe_provider(provider_id: str, api_key: str) -> str:
    """List the models of a provider with an explicit key; the default connection test."""
    from coachhud.providers.registry import create

    probe = Config.defaults()
    probe.set("provider.id", provider_id)
    provider = create(probe, api_key=api_key.strip() or None)
    models = provider.list_models()
    return f"{provider_id}: {len(models)} model(s)"


class OnboardingWizard(QDialog):
    """The six steps of the first run, in a stack the tests can walk through."""

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        enumerator: Enumerator | None = None,
        tester: Tester | None = None,
        key_store: KeyStore | None = None,
        catalog: Sequence[ProviderSpec] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self._enumerator = enumerator
        self._tester = tester or probe_provider
        self._key_store = key_store or store_api_key
        self._catalog = list(catalog) if catalog is not None else list(specs())
        self._cached_targets: list[Target] = []
        self._keep_message = ""
        self.completed = False

        self.setWindowTitle(self.translator.text("onboarding.title"))
        self.resize(720, 560)

        self.step_label = QLabel(self)
        self.step_label.setProperty("role", "muted")
        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._welcome_page())
        self.stack.addWidget(self._provider_page())
        self.stack.addWidget(self._key_page())
        self.stack.addWidget(self._window_page())
        self.stack.addWidget(self._delivery_page())
        self.stack.addWidget(self._optional_page())

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setProperty("role", "warning")

        self.back_button = QPushButton(self.translator.text("onboarding.back"), self)
        self.back_button.clicked.connect(self.previous_page)
        self.next_button = QPushButton(self.translator.text("onboarding.next"), self)
        self.next_button.setDefault(True)
        self.next_button.clicked.connect(self.next_page)
        self.cancel_button = QPushButton(self.translator.text("onboarding.cancel"), self)
        self.cancel_button.clicked.connect(self.reject)

        actions = QHBoxLayout()
        actions.addWidget(self.back_button)
        actions.addStretch(1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.next_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.step_label)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.status)
        layout.addLayout(actions)

        self._sync_language(self.config.get("app.language", "en"))
        self._sync_provider(str(self.config.get("provider.id", "openai") or "openai"))
        self._update_buttons()

    # ------------------------------------------------------------------- pages
    def _page(self, title_key: str, body_key: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        title = QLabel(self.translator.text(title_key))
        title.setProperty("role", "title")
        body = QLabel(self.translator.text(body_key))
        body.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(body)
        return page, layout

    def _welcome_page(self) -> QWidget:
        page, layout = self._page("onboarding.welcome.title", "onboarding.welcome.body")

        layout.addWidget(QLabel(self.translator.text("onboarding.language")))
        self.language = QComboBox(page)
        for code in available_languages():
            self.language.addItem(LANGUAGE_LABELS.get(code, code), code)
        layout.addWidget(self.language)

        notice_title = QLabel(self.translator.text("onboarding.fair_play.title"), page)
        notice_title.setProperty("role", "warning")
        notice = QLabel(self.translator.text("onboarding.fair_play.body"), page)
        notice.setWordWrap(True)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        self.accept_box = QCheckBox(self.translator.text("onboarding.fair_play.accept"), page)
        layout.addWidget(notice_title)
        layout.addWidget(notice)
        layout.addWidget(self.accept_box)
        layout.addStretch(1)
        return page

    def _provider_page(self) -> QWidget:
        page, layout = self._page("onboarding.provider.title", "onboarding.provider.body")
        self.provider = QComboBox(page)
        for spec in self._catalog:
            self.provider.addItem(f"{spec.label} — {spec.id} (tier {spec.tier})", spec.id)
        self.provider.currentIndexChanged.connect(self._on_provider_changed)
        self.tier_note = QLabel(page)
        self.tier_note.setWordWrap(True)
        self.tier_note.setProperty("role", "warning")
        layout.addWidget(self.provider)
        layout.addWidget(self.tier_note)
        layout.addStretch(1)
        return page

    def _key_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        title = QLabel(self.translator.text("onboarding.key.title"))
        title.setProperty("role", "title")
        self.key_body = QLabel()
        self.key_body.setWordWrap(True)
        self.key = QLineEdit(page)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText(self.translator.text("onboarding.key.placeholder"))
        self.test_button = QPushButton(self.translator.text("onboarding.key.test"), page)
        self.test_button.clicked.connect(self.test_connection)
        self.key_status = QLabel(self.translator.text("onboarding.key.optional"), page)
        self.key_status.setWordWrap(True)
        self.key_status.setProperty("role", "muted")
        layout.addWidget(title)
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
        layout.addWidget(self.windows, 1)
        layout.addWidget(self.refresh_button)
        layout.addWidget(self.window_status)
        return page

    def _delivery_page(self) -> QWidget:
        page, layout = self._page("onboarding.delivery.title", "onboarding.delivery.body")
        self.channels = ChannelList(self.config, translator=self.translator, parent=page)
        layout.addWidget(self.channels)
        layout.addStretch(1)
        return page

    def _optional_page(self) -> QWidget:
        page, layout = self._page("onboarding.optional.title", "onboarding.optional.body")
        self.search = QCheckBox(self.translator.text("onboarding.optional.search"), page)
        self.memory = QCheckBox(self.translator.text("onboarding.optional.memory"), page)
        self.mcp = QCheckBox(self.translator.text("onboarding.optional.mcp"), page)
        # The disclosure shows the real defaults: search and memory arrive switched on,
        # MCP stays off until a server exists. One click disables either of the two.
        effective = self.config.effective()
        self.search.setChecked(search_enabled(effective))
        self.memory.setChecked(memory_enabled(effective))
        self.mcp.setChecked(mcp_enabled(effective))
        for box in (self.search, self.memory, self.mcp):
            layout.addWidget(box)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------- navigation
    @property
    def index(self) -> int:
        """Return the page currently shown."""
        return self.stack.currentIndex()

    def _update_buttons(self) -> None:
        last = self.index == self.stack.count() - 1
        self.step_label.setText(
            self.translator.text("onboarding.step", index=self.index + 1, total=self.stack.count())
        )
        self.back_button.setEnabled(self.index > 0)
        self.next_button.setText(
            self.translator.text("onboarding.finish")
            if last
            else self.translator.text("onboarding.next")
        )

    def _problem(self) -> str:
        """Return the reason this page cannot be left, or an empty string."""
        if self.index == 0 and not self.accept_box.isChecked():
            return self.translator.text("onboarding.fair_play.required")
        if self.index == 4 and not self.channels.checked():
            return self.translator.text("channels.none")
        return ""

    def next_page(self) -> bool:
        """Advance one page, or finish; return False when the page is not complete."""
        problem = self._problem()
        self.status.setText(problem)
        if problem:
            return False
        if self.index == self.stack.count() - 1:
            return self.finish()
        self.stack.setCurrentIndex(self.index + 1)
        if self.index == 3 and self.windows.count() == 0:
            self.refresh_windows()
        self._update_buttons()
        return True

    def previous_page(self) -> bool:
        """Go back one page; return False when already on the first one."""
        if self.index == 0:
            return False
        self.stack.setCurrentIndex(self.index - 1)
        self.status.setText("")
        self._update_buttons()
        return True

    # --------------------------------------------------------------- selection
    def _sync_language(self, code: str) -> None:
        position = self.language.findData(str(code))
        self.language.setCurrentIndex(max(0, position))

    def _sync_provider(self, provider_id: str) -> None:
        position = self.provider.findData(str(provider_id))
        if position < 0:
            position = self.provider.findData(DEFAULT_PROVIDER)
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

    def _targets(self) -> list[Target]:
        return list(self._cached_targets)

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
        if targets:
            self.windows.setCurrentRow(0)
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

    # ------------------------------------------------------------------- write
    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write every answer into the configuration and return it."""
        target = config if config is not None else self.config
        target.set("app.language", str(self.language.currentData() or "en"))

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
        if not target.get("app.safe_mode"):
            target.set("search.enabled", self.search.isChecked())
            target.set("memory.enabled", self.memory.isChecked())
            target.set("mcp.enabled", self.mcp.isChecked())

        target.set("app.fair_play_ack", True)
        target.set("app.onboarded", True)
        target.require_valid()
        self.config = target
        return target

    def finish(self) -> bool:
        """Apply the answers and close; return False when the configuration is invalid."""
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
    "DEFAULT_PROVIDER",
    "FIRST_ATTACHMENT",
    "Enumerator",
    "OnboardingWizard",
    "probe_provider",
]
