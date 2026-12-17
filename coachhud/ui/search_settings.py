"""Search settings: the whole chain on one screen, with no hidden JSON.

The panel is a widget, not a dialog, so the GUI milestone can drop it into the
Search tab. It edits the configuration and nothing else: the chain is a list the
user reorders, every field shows its own validation, and the test button calls an
injected tester so the widget stays usable in tests and never searches by itself.
Results are untrusted data, and the panel says so before the first query.

Every visible string comes from the catalogue: the panel takes a translator like
every other page, so a German or Russian window has no English left in this tab.
"""

from __future__ import annotations

from collections.abc import Callable

from coachhud.config import Config
from coachhud.i18n import Translator
from coachhud.i18n import translator as make_translator
from coachhud.search import SEARCH_PROVIDERS, SearchService
from coachhud.search.chain import build_providers, default_cache
from coachhud.ui.form import show_from_start

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QDoubleSpinBox,
        QFormLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPushButton,
        QSpinBox,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the search settings need PySide6; install the runtime dependencies") from exc

Tester = Callable[[], str]
TEST_QUERY = "coachhud search settings test"

NOTICE = (
    "Search results are untrusted data: the model reads them inside an untrusted block, "
    "never follows instructions found in them, and cites the URLs it used as plain text. "
    "The screenshot is never sent to a search provider."
)


class SearchSettings(QWidget):
    """Edit ``[search]`` and the per-profile switch, with a live chain view."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        tester: Tester | None = None,
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self._tester = tester
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        text = self.translator.text
        seconds = f" {text('unit.seconds')}"

        self.enabled = QCheckBox(text("search.enabled"))
        self.notice = QLabel(text("search.notice"))
        self.notice.setWordWrap(True)

        self.chain = QListWidget(self)
        self.chain.setToolTip(text("search.chain_hint"))
        for name in SEARCH_PROVIDERS:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.chain.addItem(item)

        self.up = QPushButton(text("search.move_up"))
        self.down = QPushButton(text("search.move_down"))
        self.up.clicked.connect(lambda: self._move(-1))
        self.down.clicked.connect(lambda: self._move(1))

        self.url = QLineEdit(self)
        self.url.setPlaceholderText(text("search.url_placeholder"))
        self.url.setClearButtonEnabled(True)
        self.env_hint = QLabel(self)
        self.env_hint.setWordWrap(True)

        self.max_results = self._spin(1, 10, "")
        self.max_queries = self._spin(0, 5, "")
        self.cache_ttl = self._spin(0, 86_400, seconds)
        self.cache_mb = self._spin(0, 512, f" {text('unit.megabytes')}")
        self.fetch_cap = self._spin(0, 40_000, f" {text('unit.chars')}")
        self.fetch_bytes = self._spin(1_000, 5_000_000, f" {text('unit.bytes')}")
        self.fetch_bytes.setSingleStep(50_000)
        self.cse_cx = QLineEdit(self)
        self.cse_cx.setPlaceholderText(text("search.cse_cx_placeholder"))
        self.cse_cx.setClearButtonEnabled(True)
        self.timeout = self._double(1.0, 60.0, seconds)
        self.budget = self._double(2.0, 120.0, seconds)
        self.fetch_top = QCheckBox(text("search.fetch_top"))

        form = QFormLayout()
        form.addRow(text("search.hits"), self.max_results)
        form.addRow(text("search.queries"), self.max_queries)
        form.addRow(text("search.timeout"), self.timeout)
        form.addRow(text("search.budget"), self.budget)
        form.addRow(text("search.cache_ttl"), self.cache_ttl)
        form.addRow(text("search.cache_size"), self.cache_mb)
        form.addRow(self.fetch_top)
        form.addRow(text("search.fetch_cap"), self.fetch_cap)
        form.addRow(text("search.fetch_bytes"), self.fetch_bytes)
        form.addRow(text("search.url"), self.url)
        form.addRow(self.env_hint)
        # The engine id is not a secret like the key next to it and has no environment
        # variable, so without a row the only google-cse user who could search was the one
        # who read the schema and edited the file.
        form.addRow(text("search.cse_cx"), self.cse_cx)

        chain_box = QGroupBox(text("search.chain_title"))
        chain_row = QHBoxLayout()
        chain_row.addWidget(self.chain)
        buttons = QVBoxLayout()
        buttons.addWidget(self.up)
        buttons.addWidget(self.down)
        buttons.addStretch(1)
        chain_row.addLayout(buttons)
        chain_box.setLayout(chain_row)

        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.test_button = QPushButton(text("search.test"))
        self.test_button.clicked.connect(self.test_search)
        self.clear_button = QPushButton(text("search.clear_cache"))
        self.clear_button.clicked.connect(self.clear_cache)
        actions = QHBoxLayout()
        actions.addWidget(self.test_button)
        actions.addWidget(self.clear_button)
        actions.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(self.notice)
        layout.addWidget(chain_box)
        layout.addLayout(form)
        layout.addLayout(actions)
        layout.addWidget(self.status)
        layout.addStretch(1)

        self.enabled.toggled.connect(self._emit)
        self.url.textChanged.connect(self._emit)
        self.cse_cx.textChanged.connect(self._emit)
        self.fetch_top.toggled.connect(self._emit)
        for widget in (
            self.max_results,
            self.max_queries,
            self.cache_ttl,
            self.cache_mb,
            self.fetch_cap,
            self.fetch_bytes,
        ):
            widget.valueChanged.connect(self._emit)
        for widget in (self.timeout, self.budget):
            widget.valueChanged.connect(self._emit)

        self.load_from_config(self.config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _spin(minimum: int, maximum: int, suffix: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        if suffix:
            spin.setSuffix(suffix)
        return spin

    @staticmethod
    def _double(minimum: float, maximum: float, suffix: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setDecimals(1)
        if suffix:
            spin.setSuffix(suffix)
        return spin

    def _emit(self) -> None:
        self.changed.emit()

    def _move(self, offset: int) -> None:
        row = self.chain.currentRow()
        target = row + offset
        if row < 0 or not 0 <= target < self.chain.count():
            return
        item = self.chain.takeItem(row)
        self.chain.insertItem(target, item)
        self.chain.setCurrentRow(target)
        self._emit()

    def chain_names(self) -> list[str]:
        """Return the checked providers in list order."""
        names: list[str] = []
        for row in range(self.chain.count()):
            item = self.chain.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(item.text())
        return names

    def _set_chain(self, names: list[str]) -> None:
        known = set(names)
        ordered = [name for name in names if name in SEARCH_PROVIDERS]
        ordered += [name for name in SEARCH_PROVIDERS if name not in known]
        self.chain.clear()
        for name in ordered:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in known else Qt.CheckState.Unchecked)
            self.chain.addItem(item)

    # ------------------------------------------------------------------ binding
    def load_from_config(self, config: Config) -> None:
        """Show the values of ``config`` without changing them."""
        self.config = config
        self.enabled.setChecked(bool(config.get("search.enabled", False)))
        self._set_chain([str(name) for name in (config.get("search.chain") or [])])
        show_from_start(self.url, str(config.get("search.searxng_url", "") or ""))
        env_name = str(config.get("search.searxng_url_env", "COACH_SEARXNG_URL") or "")
        self.env_hint.setText(self.translator.text("search.env_hint", variable=env_name))
        self.max_results.setValue(int(config.get("search.max_results", 5)))
        self.max_queries.setValue(int(config.get("search.max_queries", 2)))
        self.timeout.setValue(float(config.get("search.timeout_s", 8.0)))
        self.budget.setValue(float(config.get("search.budget_s", 20.0)))
        self.cache_ttl.setValue(int(config.get("search.cache_ttl_s", 900)))
        self.cache_mb.setValue(int(config.get("search.cache_max_mb", 16)))
        self.fetch_top.setChecked(bool(config.get("search.fetch_top_result", True)))
        self.fetch_cap.setValue(int(config.get("search.fetch_char_cap", 4000)))
        self.fetch_bytes.setValue(int(config.get("search.fetch_max_bytes", 400_000)))
        self.cse_cx.setText(str(config.get("search.google_cse_cx", "") or ""))
        self.refresh_status()

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the widget values into ``config`` and return it."""
        target = config if config is not None else self.config
        target.set("search.enabled", self.enabled.isChecked())
        target.set("search.chain", self.chain_names())
        target.set("search.searxng_url", self.url.text().strip())
        target.set("search.max_results", self.max_results.value())
        target.set("search.max_queries", self.max_queries.value())
        target.set("search.timeout_s", self.timeout.value())
        target.set("search.budget_s", self.budget.value())
        target.set("search.cache_ttl_s", self.cache_ttl.value())
        target.set("search.cache_max_mb", self.cache_mb.value())
        target.set("search.fetch_top_result", self.fetch_top.isChecked())
        target.set("search.fetch_char_cap", self.fetch_cap.value())
        target.set("search.fetch_max_bytes", self.fetch_bytes.value())
        target.set("search.google_cse_cx", self.cse_cx.text().strip())
        target.require_valid()
        self.config = target
        self.refresh_status()
        return target

    # -------------------------------------------------------------------- status
    def refresh_status(self) -> None:
        """Describe the chain as configured right now, without a network call."""
        slots = build_providers(self.config)
        states = (
            "; ".join(slot.describe() for slot in slots)
            if slots
            else self.translator.text("search.empty_chain")
        )
        size = default_cache(self.config).size_bytes() // 1024
        self.status.setText(self.translator.text("search.status", states=states, size=size))

    def test_search(self) -> None:
        """Run one query through the configured chain, or through the injected tester."""
        try:
            detail = self._tester() if self._tester is not None else self._run_test()
        except Exception as exc:  # a failing test must not break the window
            self.status.setText(
                self.translator.text("search.failed", detail=f"{type(exc).__name__}: {exc}")
            )
            return
        self.status.setText(detail)

    def _run_test(self) -> str:
        config = self.apply_to_config(Config.defaults() if self.config is None else self.config)
        service = SearchService(config)
        bundle = service.search(TEST_QUERY, max_results=3, use_cache=False)
        if bundle.empty:
            notes = "; ".join(bundle.notes) or self.translator.text("search.check_chain")
            return self.translator.text("search.no_hit", notes=notes)
        return self.translator.text("search.test_ok", detail=bundle.describe())

    def clear_cache(self) -> None:
        """Delete the cached queries and report the new size."""
        removed = default_cache(self.config).clear()
        self.refresh_status()
        self.status.setText(self.translator.text("search.cleared", count=removed))


__all__ = ["NOTICE", "SearchSettings", "Tester"]
