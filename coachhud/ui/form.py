"""Schema-driven settings forms: every configuration key, its type, its own range.

The GUI is not a second configuration surface. Each tab builds its widgets from
``coachhud.config.schema``, so a key exists in one place, the tooltip is the same
text the generated reference page shows, and a test can assert that every key of a
section is reachable from the window. Server lists (``table_list`` keys) are the one
exception: they have their own editors and are never rendered as a text box.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from coachhud.config import Config
from coachhud.config.schema import (
    CHANNELS,
    COACH_OVERRIDE_FIELDS,
    TTS_OVERRIDE_FIELDS,
    Field,
    fields_at,
)
from coachhud.i18n import (
    LANGUAGE_LABELS,
    PSEUDO_LOCALE,
    Translator,
    coverage,
)
from coachhud.i18n import translator as make_translator
from coachhud.ui.labels import field_label, humanised

try:  # pragma: no cover - import guard for the headless gates
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QSpinBox,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("the settings forms need PySide6; install the runtime dependencies") from exc

INT_LIMIT = 1_000_000
FLOAT_LIMIT = 1_000_000.0
TEXT_KINDS = ("str", "regex", "hotkey")


def show_from_start(field: QLineEdit, text: str) -> None:
    """Fill a box that is narrower than its content and leave it reading from the start.

    ``QLineEdit.setText`` leaves the caret at the end, so an address or a path wider than its
    field painted its tail — ``s://api.openai.com/v1`` for an endpoint,
    ``achud/memory.db`` for a database — the right characters, read as a broken value. Every
    endpoint, gateway, portal URL and absolute path in the windows goes through here, so the
    convention lives in one place instead of seven.
    """
    field.setText(text)
    field.setCursorPosition(0)


def choice_label(field: Field, choice: str) -> str:
    """Return what a dropdown shows for ``choice``.

    A locale is only offered when its catalogue exists, and here it says both what it is
    called and how complete it is — the placeholder a reviewer would otherwise have to
    look up with ``--i18n-status``. Every other enum keeps showing its raw value.
    """
    if field.name != "language":
        return choice
    if choice == PSEUDO_LOCALE:
        return f"{LANGUAGE_LABELS.get(choice, choice)}"
    label = LANGUAGE_LABELS.get(choice, choice)
    if label.casefold() == choice.casefold():
        return f"{choice} · {coverage(choice).ratio:.0%}"
    return f"{label} ({choice}) · {coverage(choice).ratio:.0%}"


def theme_choices(translator: Translator) -> list[tuple[str, str]]:
    """Return ``(id, label)`` for every theme on disk, with "same as the app" first.

    A surface theme is optional by design: the empty id means the overlay follows
    ``app.theme``, and it has to be a visible, selectable row — otherwise the only way back
    to the shared palette would be clearing a text box.
    """
    from coachhud.theme import ThemeError, available_theme_ids, load_theme

    choices: list[tuple[str, str]] = [("", translator.text("form.theme_follows_app"))]
    for identifier in available_theme_ids():
        try:
            label = load_theme(identifier).label
        except ThemeError:
            label = identifier
        choices.append((identifier, f"{label} ({identifier})"))
    return choices


def label_for(field: Field, prefix: str = "") -> str:
    """Return the label a field name produces in English, with its acronyms upper-cased.

    Kept as the documented fallback for :func:`coachhud.ui.labels.field_label`: a schema key
    that no catalogue knows yet still reads ``Max lines`` rather than
    ``field.delivery.panel_max_lines.label``, and the English catalogue holds exactly this
    text, so the translated row and the fallback row are the same string in ``en``.
    """
    return humanised(field.name, prefix)


def fields_for(
    section: str,
    *,
    prefix: str = "",
    only: Iterable[str] | None = None,
    skip: Iterable[str] = (),
) -> tuple[Field, ...]:
    """Return the fields of one section, minus the server lists, in schema order.

    ``table_list``, ``map_str`` and ``table`` are left out on purpose: a list of servers, a
    table of locale = voice and a nested table such as ``coach.learning`` are not a text box,
    and the screen that owns them edits them key by key. A generic form that rendered them as
    one editable line would write a string over a table.
    """
    known = fields_at(section)
    if not known:
        raise KeyError(f"unknown configuration section {section!r}")
    wanted = set(only) if only is not None else None
    if wanted is not None:
        known_names = {field.name for field in known}
        unknown = sorted(name for name in wanted if name not in known_names)
        if unknown:
            raise KeyError(
                f"unknown configuration key(s) for section {section!r}: {', '.join(unknown)}"
            )
    avoided = set(skip)
    unrenderable = {"table_list", "map_str", "table"}
    return tuple(
        field
        for field in known
        if field.kind not in unrenderable
        and (not prefix or field.name.startswith(prefix))
        and (wanted is None or field.name in wanted)
        and field.name not in avoided
    )


def key_bounds(section: str, name: str) -> tuple[int, int]:
    """Return the integer limits the schema gives one key, ready for a spin box.

    Two screens edit the same ``int`` key — the schema-driven form and the first-run
    wizard — and the wizard used to repeat the numbers next to the widget it built. A
    wizard narrower than the schema hides a value the configuration accepts; a wider one
    accepts a value ``require_valid()`` rejects on save. Reading the ``Field`` keeps one
    source of truth for both.
    """
    known = fields_at(section)
    if not known:
        raise KeyError(f"unknown configuration section {section!r}")
    for field in known:
        if field.name == name:
            low = int(field.minimum) if field.minimum is not None else 0
            high = int(field.maximum) if field.maximum is not None else INT_LIMIT
            return low, high
    raise KeyError(f"unknown configuration key {section}.{name}")


def editor_tooltip(field: Field) -> str:
    """Return the shared tooltip of one schema field: doc, range and choices."""
    limits = ""
    if field.minimum is not None or field.maximum is not None:
        low = "" if field.minimum is None else f"{field.minimum:g}"
        high = "" if field.maximum is None else f"{field.maximum:g}"
        limits = f" ({low}…{high})"
    choices = f" · one of {', '.join(field.choices)}" if field.choices else ""
    return f"{field.doc}{limits}{choices}"


def editor_widget(
    field: Field,
    translator: Translator,
    *,
    section: str,
    prefix: str = "",
    on_change: Callable[[], object] | None = None,
) -> QWidget:
    """Build the one widget a schema field needs, with its tooltip and accessible name.

    The settings form and the per-profile override form share this builder, so a kind of
    key is rendered the same way wherever it appears and a new kind cannot be added to one
    screen while the other one keeps guessing.
    """
    if field.kind == "bool":
        box = QCheckBox()
        if on_change is not None:
            box.toggled.connect(on_change)
        widget: QWidget = box
    elif field.kind == "enum":
        combo = QComboBox()
        for choice in field.choices:
            combo.addItem(choice_label(field, choice), choice)
        if on_change is not None:
            combo.currentIndexChanged.connect(on_change)
        widget = combo
    elif field.kind == "theme":
        combo = QComboBox()
        for identifier, label in theme_choices(translator):
            combo.addItem(label, identifier)
        if on_change is not None:
            combo.currentIndexChanged.connect(on_change)
        widget = combo
    elif field.kind == "int":
        spin = QSpinBox()
        spin.setRange(int(field.minimum or 0), int(field.maximum or INT_LIMIT))
        if on_change is not None:
            spin.valueChanged.connect(on_change)
        widget = spin
    elif field.kind == "float":
        number = QDoubleSpinBox()
        number.setRange(
            float(field.minimum if field.minimum is not None else -FLOAT_LIMIT),
            float(field.maximum if field.maximum is not None else FLOAT_LIMIT),
        )
        number.setDecimals(3)
        number.setSingleStep(0.1)
        if on_change is not None:
            number.valueChanged.connect(on_change)
        widget = number
    else:
        line = QLineEdit()
        line.setClearButtonEnabled(True)
        if field.kind == "list_str":
            line.setPlaceholderText(translator.text("form.list_hint"))
        if on_change is not None:
            line.textChanged.connect(on_change)
        widget = line
    widget.setToolTip(editor_tooltip(field))
    widget.setAccessibleName(field_label(translator, section, field, prefix))
    return widget


def editor_value(field: Field, widget: QWidget) -> object:
    """Return the value a widget built by :func:`editor_widget` currently shows."""
    if isinstance(widget, QCheckBox):
        return widget.isChecked()
    if isinstance(widget, QComboBox):
        data = widget.currentData()
        return widget.currentText() if data is None else data
    if isinstance(widget, QSpinBox):
        return int(widget.value())
    if isinstance(widget, QDoubleSpinBox):
        return float(widget.value())
    if isinstance(widget, QLineEdit):
        text = widget.text().strip()
        if field.kind == "list_str":
            return [item.strip() for item in text.split(",") if item.strip()]
        return text
    raise TypeError(f"{field.name}: no editor for kind {field.kind!r}")


def load_editor(field: Field, widget: QWidget, value: object) -> None:
    """Show ``value`` in a widget built by :func:`editor_widget`, without signalling."""
    widget.blockSignals(True)
    try:
        if isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
        elif isinstance(widget, QComboBox):
            index = widget.findData(str(value))
            if index < 0:
                index = widget.findText(str(value))
            widget.setCurrentIndex(max(0, index))
        elif isinstance(widget, QSpinBox | QDoubleSpinBox):
            widget.setValue(float(value) if isinstance(widget, QDoubleSpinBox) else int(value))
        elif isinstance(widget, QLineEdit):
            text = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
            show_from_start(widget, text)
    finally:
        widget.blockSignals(False)


class SettingsForm(QWidget):
    """One section of the configuration, rendered from the schema."""

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        section: str = "app",
        prefix: str = "",
        only: Iterable[str] | None = None,
        skip: Iterable[str] = (),
        translator: Translator | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.section = section
        self.prefix = prefix
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self.fields = fields_for(section, prefix=prefix, only=only, skip=skip)
        self.widgets: dict[str, QWidget] = {}

        layout = QFormLayout(self)
        # A label longer than the column moves above its field instead of setting the minimum
        # width of the whole page: German and Russian labels are half again as long as the
        # English ones, and without this the settings dialog cannot be narrowed on a laptop
        # screen in either language.
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for field in self.fields:
            widget = self._build(field)
            self.widgets[field.name] = widget
            layout.addRow(field_label(self.translator, section, field, prefix), widget)
        self.load_from_config(self.config)

    # --------------------------------------------------------------------- build
    def _build(self, field: Field) -> QWidget:
        return editor_widget(
            field,
            self.translator,
            section=self.section,
            prefix=self.prefix,
            on_change=self.changed,
        )

    @staticmethod
    def _tooltip(field: Field) -> str:
        return editor_tooltip(field)

    # ------------------------------------------------------------------- binding
    def value_for(self, field: Field) -> object:
        """Return the value currently shown by the widget of ``field``."""
        return editor_value(field, self.widgets[field.name])

    def load_from_config(self, config: Config) -> None:
        """Show the values of ``config`` without writing anything back."""
        self.config = config
        for field in self.fields:
            value = config.get(f"{self.section}.{field.name}", field.default)
            # A schema field can hold an address, a path or a title regex, all of them
            # wider than the box: the shared loader fills through the one helper so no
            # section can forget the convention the panels were fixed for.
            load_editor(field, self.widgets[field.name], value)

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write every visible field into ``config`` and return it."""
        target = config if config is not None else self.config
        for field in self.fields:
            target.set(f"{self.section}.{field.name}", self.value_for(field))
        self.config = target
        return target

    def choose(self, name: str, value: str) -> None:
        """Select ``value`` in a choice field.

        The visible text of a dropdown can be a label — a language shows its coverage next
        to its name — so callers and tests select by value and never by the text they see.
        """
        combo = self.widgets[name]
        if not isinstance(combo, QComboBox):
            raise TypeError(f"{name}: not a choice field")
        index = combo.findData(value)
        if index < 0:
            index = combo.findText(value)
        if index < 0:
            raise KeyError(f"{name}: {value!r} is not one of its choices")
        combo.setCurrentIndex(index)

    def describe(self) -> str:
        """Return a one-line summary for the status bar and the tests."""
        return f"{self.section}: {len(self.fields)} setting(s)"


class ChannelList(QWidget):
    """A set of delivery channels, as a checklist instead of a text field.

    The same control serves two lists, because they are the same question asked twice:
    which channels deliver an answer (``delivery.channels``) and which ones the coach may
    push its own advice on (``delivery.coach_muted``, where a ticked box means quiet).
    """

    changed = Signal()

    def __init__(
        self,
        config: Config | None = None,
        *,
        translator: Translator | None = None,
        path: str = "delivery.channels",
        title_key: str = "channels.title",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config or Config.defaults()
        self.translator = translator or make_translator(self.config.get("app.language", "en"))
        self.path = path
        self.boxes: dict[str, QCheckBox] = {}

        self.title = QLabel(self.translator.text(title_key))
        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        for name in CHANNELS:
            box = QCheckBox(name)
            box.toggled.connect(self.changed)
            self.boxes[name] = box
            layout.addWidget(box)
        self.load_from_config(self.config)

    def checked(self) -> list[str]:
        """Return the checked channels in the canonical order."""
        return [name for name in CHANNELS if self.boxes[name].isChecked()]

    def set_checked(self, names: Iterable[str]) -> None:
        """Check exactly ``names`` and nothing else."""
        wanted = set(names)
        for name, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(name in wanted)
            box.blockSignals(False)

    def load_from_config(self, config: Config) -> None:
        """Show the channels listed in ``path`` of ``config``."""
        self.config = config
        self.set_checked([str(name) for name in (config.get(self.path) or [])])

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write the checked channels into ``config`` and return it."""
        target = config if config is not None else self.config
        target.set(self.path, self.checked())
        self.config = target
        return target


class ProfileCoachForm(QWidget):
    """The sparse ``profiles.<name>.coach`` layer: cadence and caps for one game.

    A profile carries only what the player overrode; each unticked row reads the global
    ``[coach]`` value and says so, so the screen never pretends a default was saved as an
    override. Saving writes the ticked keys into the active profile and removes the rest,
    which is what keeps two games able to coach at two different paces.
    """

    changed = Signal()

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
        self.fields = COACH_OVERRIDE_FIELDS
        self.boxes: dict[str, QCheckBox] = {}
        self.widgets: dict[str, QWidget] = {}
        self.notes: dict[str, QLabel] = {}

        layout = QFormLayout(self)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        title = QLabel(self.translator.text("profiles.coach.title"))
        title.setObjectName("cardTitle")
        layout.addRow(title)
        hint = QLabel(self.translator.text("profiles.coach.hint"))
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        layout.addRow(hint)
        for field in self.fields:
            box = QCheckBox(field_label(self.translator, "coach", field))
            box.setToolTip(field.doc)
            widget = editor_widget(field, self.translator, section="coach", on_change=self.changed)
            note = QLabel()
            note.setProperty("role", "muted")
            note.setWordWrap(True)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(box)
            row_layout.addWidget(widget)
            row_layout.addWidget(note)
            layout.addRow(row)
            self.boxes[field.name] = box
            self.widgets[field.name] = widget
            self.notes[field.name] = note
            box.toggled.connect(
                lambda checked, name=field.name: self._on_toggled(name, bool(checked))
            )
        self.load_from_config(self.config)

    def _on_toggled(self, name: str, checked: bool) -> None:
        widget = self.widgets[name]
        widget.setEnabled(checked)
        if checked:
            self.notes[name].setText(self.translator.text("profiles.coach.overridden"))
        else:
            self.notes[name].setText("")
            # Unticking means "inherit", and the box shows what it is inheriting right now.
            field = next(item for item in self.fields if item.name == name)
            inherited = self.config.get(f"coach.{name}", field.default)
            self.notes[name].setText(
                self.translator.text("profiles.coach.inherits", value=inherited)
            )
        self.changed.emit()

    def load_from_config(self, config: Config) -> None:
        """Show the active profile's overrides, with the inherited value for unticked rows."""
        self.config = config
        overrides = config.profile_coach()
        for field in self.fields:
            box = self.boxes[field.name]
            overridden = field.name in overrides
            value = (
                overrides[field.name]
                if overridden
                else config.get(f"coach.{field.name}", field.default)
            )
            box.blockSignals(True)
            box.setChecked(overridden)
            box.blockSignals(False)
            load_editor(field, self.widgets[field.name], value)
            self.widgets[field.name].setEnabled(overridden)
            self.notes[field.name].setText(
                self.translator.text("profiles.coach.overridden")
                if overridden
                else self.translator.text("profiles.coach.inherits", value=value)
            )

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write every ticked row as an override and drop every unticked one."""
        target = config if config is not None else self.config
        for field in self.fields:
            if self.boxes[field.name].isChecked():
                target.set_profile_coach(field.name, editor_value(field, self.widgets[field.name]))
            else:
                target.clear_profile_coach(field.name)
        self.config = target
        return target

    def describe(self) -> str:
        """Return a one-line summary for the status bar and the tests."""
        return f"profiles.coach: {len(self.fields)} setting(s)"


class ProfileVoiceForm(QWidget):
    """The sparse ``profiles.<name>.tts`` layer: voice and speech rate for one game.

    TTS is the low-vision path, so the voice and the rate a player needs are remembered
    per profile like the coaching cadence. Unticked rows inherit the global ``[delivery]``
    values and say so; saving writes only the ticked rows into the active profile.
    """

    changed = Signal()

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
        self.fields = TTS_OVERRIDE_FIELDS
        self.boxes: dict[str, QCheckBox] = {}
        self.widgets: dict[str, QWidget] = {}
        self.notes: dict[str, QLabel] = {}

        layout = QFormLayout(self)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        title = QLabel(self.translator.text("profiles.tts.title"))
        title.setObjectName("cardTitle")
        layout.addRow(title)
        hint = QLabel(self.translator.text("profiles.tts.hint"))
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        layout.addRow(hint)
        for field in self.fields:
            box = QCheckBox(field_label(self.translator, "tts", field))
            box.setToolTip(field.doc)
            widget = editor_widget(field, self.translator, section="tts", on_change=self.changed)
            note = QLabel()
            note.setProperty("role", "muted")
            note.setWordWrap(True)
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(box)
            row_layout.addWidget(widget)
            row_layout.addWidget(note)
            layout.addRow(row)
            self.boxes[field.name] = box
            self.widgets[field.name] = widget
            self.notes[field.name] = note
            box.toggled.connect(
                lambda checked, name=field.name: self._on_toggled(name, bool(checked))
            )
        self.load_from_config(self.config)

    def _inherited(self, field: Field) -> object:
        """Return the global value an unticked row inherits (``voice`` has its own wording)."""
        return self.config.get(f"delivery.tts_{field.name}", field.default)

    def _note(self, field: Field, overridden: bool, value: object) -> str:
        if overridden:
            return self.translator.text("profiles.tts.overridden")
        if field.name == "voice":
            return self.translator.text("profiles.tts.inherits_voice")
        return self.translator.text("profiles.tts.inherits", value=value)

    def _on_toggled(self, name: str, checked: bool) -> None:
        field = next(item for item in self.fields if item.name == name)
        widget = self.widgets[name]
        widget.setEnabled(checked)
        self.notes[name].setText(self._note(field, checked, self._inherited(field)))
        self.changed.emit()

    def load_from_config(self, config: Config) -> None:
        """Show the active profile's voice overrides, with the inherited value for unticked rows."""
        self.config = config
        overrides = config.profile_tts()
        for field in self.fields:
            box = self.boxes[field.name]
            raw = overrides.get(field.name)
            overridden = field.name in overrides and not (
                field.name == "voice" and not str(raw or "").strip()
            )
            value = raw if overridden else self._inherited(field)
            box.blockSignals(True)
            box.setChecked(overridden)
            box.blockSignals(False)
            load_editor(field, self.widgets[field.name], value)
            self.widgets[field.name].setEnabled(overridden)
            self.notes[field.name].setText(self._note(field, overridden, value))

    def apply_to_config(self, config: Config | None = None) -> Config:
        """Write every ticked row as an override and drop every unticked one."""
        target = config if config is not None else self.config
        for field in self.fields:
            value = editor_value(field, self.widgets[field.name])
            if self.boxes[field.name].isChecked() and not (
                field.name == "voice" and not str(value or "").strip()
            ):
                target.set_profile_tts(field.name, value)
            else:
                target.clear_profile_tts(field.name)
        self.config = target
        return target

    def describe(self) -> str:
        """Return a one-line summary for the status bar and the tests."""
        return f"profiles.tts: {len(self.fields)} setting(s)"


__all__ = [
    "INT_LIMIT",
    "ChannelList",
    "ProfileCoachForm",
    "ProfileVoiceForm",
    "SettingsForm",
    "choice_label",
    "editor_tooltip",
    "editor_value",
    "editor_widget",
    "fields_for",
    "key_bounds",
    "label_for",
    "load_editor",
    "show_from_start",
]
