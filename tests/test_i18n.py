"""Both catalogs, English as the fallback, and a translator that never throws.

The interface strings are data. These tests are the gate that keeps the two files in
step: same keys, same placeholders, no empty string, and a missing key that degrades to
English instead of turning a window into a traceback.
"""

from __future__ import annotations

import json
import string
from pathlib import Path

import pytest

from coachhud.i18n import (
    CATALOG_DIR,
    DEFAULT_LANGUAGE,
    LANGUAGE_LABELS,
    I18nError,
    Translator,
    available_languages,
    load_catalog,
    translator,
    use,
)

CATALOGS = ("en", "it")


def placeholders(template: str) -> set[str]:
    """Return every ``{name}`` a template formats."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.fixture(autouse=True)
def restore_default_translator() -> object:
    """Leave the process-wide translator on English after each test."""
    yield None
    use(DEFAULT_LANGUAGE)


def test_english_and_italian_ship() -> None:
    assert available_languages()[:2] == ("en", "it")
    assert set(LANGUAGE_LABELS) >= set(CATALOGS)


def test_the_catalogs_have_the_same_keys() -> None:
    english = load_catalog("en")
    italian = load_catalog("it")
    assert sorted(set(english) - set(italian)) == []
    assert sorted(set(italian) - set(english)) == []


def test_placeholders_match_between_languages() -> None:
    english = load_catalog("en")
    italian = load_catalog("it")
    for key, template in english.items():
        assert placeholders(template) == placeholders(italian[key]), key


def test_no_string_is_empty_and_files_are_utf8() -> None:
    for code in CATALOGS:
        payload = json.loads((CATALOG_DIR / f"{code}.json").read_text(encoding="utf-8"))
        assert payload, code
        assert all(value.strip() for value in payload.values()), code


def test_the_italian_catalog_is_actually_translated() -> None:
    english = load_catalog("en")
    italian = load_catalog("it")
    identical = [key for key in english if english[key] == italian[key]]
    # A handful of strings are deliberately the same (the product name, "MCP", "Search").
    assert len(identical) < len(english) // 4


def test_the_translator_formats_a_value() -> None:
    vocabulary = translator("it")
    assert vocabulary.text("window.attached", title="Gioco", process="game.exe", width=1, height=2)
    assert "Gioco" in vocabulary.text(
        "window.attached", title="Gioco", process="game.exe", width=1, height=2
    )


def test_an_unknown_language_falls_back_to_english_with_a_reason() -> None:
    vocabulary = translator("de")
    assert vocabulary.code == DEFAULT_LANGUAGE
    assert "de" in vocabulary.warning
    assert vocabulary.text("ask.now") == load_catalog("en")["ask.now"]


def test_a_missing_key_is_returned_verbatim() -> None:
    assert translator("it").text("does.not.exist") == "does.not.exist"


def test_a_partial_catalog_falls_back_to_english(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(json.dumps({"ask.now": "Ask now"}), encoding="utf-8")
    (tmp_path / "xx.json").write_text(json.dumps({"ask.now": "Chiedi"}), encoding="utf-8")
    vocabulary = translator("xx", tmp_path)
    assert vocabulary.text("ask.now") == "Chiedi"
    assert vocabulary.text("window.none") == "window.none"


def test_missing_reports_the_gap(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(
        json.dumps({"ask.now": "Ask now", "save.button": "Save"}), encoding="utf-8"
    )
    (tmp_path / "xx.json").write_text(json.dumps({"ask.now": "Chiedi"}), encoding="utf-8")
    assert translator("xx", tmp_path).missing() == ("save.button",)


def test_a_broken_catalog_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(json.dumps({"ask.now": "Ask now"}), encoding="utf-8")
    (tmp_path / "xx.json").write_text(json.dumps(["not", "a", "catalog"]), encoding="utf-8")
    with pytest.raises(I18nError):
        load_catalog("xx", tmp_path)


def test_a_missing_catalog_lists_the_alternatives(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(json.dumps({"ask.now": "Ask now"}), encoding="utf-8")
    with pytest.raises(I18nError) as error:
        load_catalog("zz", tmp_path)
    assert "available" in str(error.value)


def test_a_value_with_braces_does_not_break_formatting() -> None:
    vocabulary = Translator("en", {"x": "a {b} c"}, {})
    assert vocabulary.text("x") == "a {b} c"
    assert vocabulary.text("x", b="1") == "a 1 c"


def test_use_installs_the_process_default() -> None:
    from coachhud.i18n import tr

    use("it")
    assert tr("ask.now") == load_catalog("it")["ask.now"]
    use("en")
    assert tr("ask.now") == load_catalog("en")["ask.now"]


def test_describe_counts_the_strings() -> None:
    detail = translator("it").describe()
    assert "it (Italiano)" in detail
    assert "0 missing" not in detail
    assert "missing" not in detail
