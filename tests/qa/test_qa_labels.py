"""The row-label gate: every row a settings form draws has a translated label.

A settings row is built from ``coachhud.config.schema``, so its label used to be derived
from the field name — ``panel_max_lines`` → "Max lines" — and that derivation is English by
construction. A German window therefore showed a translated tab title over an English form,
and the i18n gate could not see it: a string that is *always* English covers the same keys in
every locale and reports 100%. Issue #12 is that hole, and this file is the check that closes
it.

Three directions, all asserted here:

* every row the window really draws has ``field.<section>.<name>.label`` in every shipped
  catalogue, so a new schema key cannot reach a window with an English row;
* the English text is exactly what the derivation produces, so ``en`` never drifts from the
  fallback a translation-less key still gets;
* a key no catalogue knows falls back to the derivation, never to the key name on screen.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config, load, schema
from coachhud.i18n import DEFAULT_LANGUAGE, available_languages, load_catalog
from coachhud.i18n import translator as make_translator
from coachhud.ui.form import SettingsForm
from coachhud.ui.labels import field_key, field_label, humanised
from coachhud.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(scope="module")
def window(app, tmp_path_factory):
    root = tmp_path_factory.mktemp("labels")
    path = root / "config.toml"
    built = MainWindow(load(path), path=path, trigger_threaded=False)
    yield built
    built.close()


def catalogue(locale: str) -> dict[str, str]:
    """Return one shipped catalogue, read the way the app reads it.

    ``load_catalog`` is what the window itself calls, and it merges a regional override layer
    over its base, so this gate judges the text a player really sees and not one raw file.
    """
    return load_catalog(locale)


def drawn_rows(window: MainWindow) -> list[tuple[str, object, str]]:
    """Return ``(section, field, prefix)`` for every row the window draws."""
    return [
        (form.section, field, form.prefix)
        for form in window.findChildren(SettingsForm)
        for field in form.fields
    ]


def test_every_drawn_row_has_a_label_in_every_shipped_locale(window) -> None:
    """A catalogue missing one row is a form with one English line in a translated window."""
    rows = drawn_rows(window)
    assert rows, "the window drew no settings rows at all"
    missing: list[str] = []
    for locale in available_languages():
        texts = catalogue(locale)
        for section, field, _prefix in rows:
            key = field_key(section, field.name)
            if not texts.get(key, "").strip():
                missing.append(f"{locale}: {key}")
    assert not missing, "settings rows with no translated label:\n" + "\n".join(sorted(missing))


def test_the_english_row_label_is_what_the_schema_derives(window) -> None:
    """``en`` holds the derived text, so the catalogue and the fallback say the same thing."""
    texts = catalogue(DEFAULT_LANGUAGE)
    diverged = [
        f"{field_key(section, field.name)}: {texts[key]!r} != {humanised(field.name, prefix)!r}"
        for section, field, prefix in drawn_rows(window)
        for key in [field_key(section, field.name)]
        if texts.get(key) != humanised(field.name, prefix)
    ]
    assert not diverged, "the English catalogue drifted from the derived label:\n" + "\n".join(
        diverged
    )


def test_a_translated_window_shows_a_translated_row_and_not_the_english_one() -> None:
    """The whole point: the row on screen is the translation, taken through the form."""
    italian = SettingsForm(
        Config.defaults(), section="capture", translator=make_translator("it"), prefix=""
    )
    german = SettingsForm(
        Config.defaults(), section="capture", translator=make_translator("de-DE"), prefix=""
    )
    assert italian.widgets["region"].accessibleName() == "Regione"
    assert german.widgets["region"].accessibleName() == "Bereich"
    # The derivation is still what an untranslated key gets, and it is not shown here.
    assert italian.widgets["region"].accessibleName() != humanised("region")


def test_a_surface_prefix_does_not_change_the_key() -> None:
    """``delivery`` renders on four pages with four prefixes and has one label to translate."""
    fields = {field.name: field for field in schema.SECTIONS_BY_NAME["delivery"].fields}
    italian = make_translator("it")
    panel = field_label(italian, "delivery", fields["panel_opacity"], "panel_")
    assert panel == "Opacità"
    assert (
        field_key("delivery", fields["panel_opacity"].name) == "field.delivery.panel_opacity.label"
    )


def test_a_key_no_catalogue_knows_falls_back_to_the_derived_label() -> None:
    """A schema key written before its translation exists reads as words, never as its key."""

    class Untranslated:
        """A translator that knows nothing: ``text`` hands the key back, as the real one does."""

        def text(self, key: str, **values: object) -> str:
            del values
            return key

    fields = {field.name: field for field in schema.SECTIONS_BY_NAME["delivery"].fields}
    field = fields["panel_max_lines"]
    assert field_label(Untranslated(), "delivery", field, "panel_") == "Max lines"
    assert field_label(Untranslated(), "delivery", field, "panel_") != field_key(
        "delivery", field.name
    )


def test_every_label_key_names_a_field_the_schema_declares() -> None:
    """A renamed field would leave its old label behind; this notices before a user does."""
    declared = {
        (section.name, field.name) for section in schema.SECTIONS for field in section.fields
    }
    # Sparse profile override tables (``profiles.<name>.tts``) are schema fields too, and their
    # forms label rows with the table name as the section (``field.tts.voice.label``).
    declared.update(
        (field.name, child.name)
        for field in schema.PROFILE_FIELDS
        if field.kind == "table"
        for child in field.fields
    )
    orphans = [
        key
        for key in catalogue(DEFAULT_LANGUAGE)
        if key.startswith("field.") and tuple(key.split(".")[1:3]) not in declared
    ]
    assert not orphans, "label keys with no field behind them:\n" + "\n".join(sorted(orphans))


def test_profile_override_rows_have_a_label_in_every_shipped_locale() -> None:
    """The sparse per-profile rows are labelled from the catalogue, not left in English."""
    rows = [("coach", field) for field in schema.COACH_OVERRIDE_FIELDS]
    rows += [("tts", field) for field in schema.TTS_OVERRIDE_FIELDS]
    missing = [
        f"{locale}: {field_key(section, field.name)}"
        for locale in available_languages()
        for texts in [catalogue(locale)]
        for section, field in rows
        if not texts.get(field_key(section, field.name), "").strip()
    ]
    assert not missing, "profile rows with no translated label:\n" + "\n".join(sorted(missing))
