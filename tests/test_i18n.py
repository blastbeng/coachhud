"""Every shipped catalog, English as the fallback, and a translator that never throws.

The interface strings are data. These tests are the gate that keeps every shipped file in
step with English: same keys, same placeholders, no empty string, and a missing key that
degrades to English instead of turning a window into a traceback.
"""

from __future__ import annotations

import json
import re
import string
from pathlib import Path

import pytest

from coachhud.i18n import (
    CATALOG_DIR,
    DEFAULT_LANGUAGE,
    LANGUAGE_LABELS,
    TIER_1,
    I18nError,
    Translator,
    available_languages,
    language_of,
    load_catalog,
    normalize_locale,
    system_language,
    translator,
    use,
)

#: Every catalogue that ships, English first. A new language is held to the same rules
#: the moment its JSON file exists — that is what makes adding one a data change.
CATALOGS = available_languages()
TRANSLATED = tuple(code for code in CATALOGS if code != DEFAULT_LANGUAGE)


def placeholders(template: str) -> set[str]:
    """Return every ``{name}`` a template formats."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


@pytest.fixture(autouse=True)
def restore_default_translator() -> object:
    """Leave the process-wide translator on English after each test."""
    yield None
    use(DEFAULT_LANGUAGE)


def test_the_tier_one_locales_ship() -> None:
    assert set(TIER_1) <= set(CATALOGS)
    assert set(LANGUAGE_LABELS) >= set(CATALOGS)


def test_the_brief_locales_ship_at_their_tier() -> None:
    """M14: every brief locale ships, Tier 2 at 95% or better and Tier 3 complete."""
    from coachhud.i18n import TIER_2, TIER_3, coverage

    assert set(TIER_2) <= set(CATALOGS)
    assert set(TIER_3) <= set(CATALOGS)
    for code in (*TIER_2, *TIER_3):
        report = coverage(code)
        assert report.passes, report.describe()


@pytest.mark.parametrize("code", TRANSLATED)
def test_the_catalogs_have_the_same_keys(code: str) -> None:
    english = load_catalog(DEFAULT_LANGUAGE)
    other = load_catalog(code)
    assert sorted(set(english) - set(other)) == []
    # The only keys a catalog may add are the plural forms its own language needs: Russian
    # has three, English one, so a symmetric difference here is either a typo or a form
    # nobody reads.
    from coachhud.i18n import plural_bases, plural_key, required_plural_forms

    allowed = {
        plural_key(base, form)
        for base in plural_bases(english)
        for form in required_plural_forms(code)
    }
    assert sorted(set(other) - set(english) - allowed) == []


@pytest.mark.parametrize("code", TRANSLATED)
def test_placeholders_match_between_languages(code: str) -> None:
    english = load_catalog(DEFAULT_LANGUAGE)
    other = load_catalog(code)
    for key, template in english.items():
        assert placeholders(template) == placeholders(other[key]), key


def test_no_string_is_empty_and_files_are_utf8() -> None:
    for code in CATALOGS:
        payload = json.loads((CATALOG_DIR / f"{code}.json").read_text(encoding="utf-8"))
        assert payload, code
        assert all(value.strip() for value in payload.values()), code


@pytest.mark.parametrize("code", TRANSLATED)
def test_every_catalog_is_actually_translated(code: str) -> None:
    english = load_catalog(DEFAULT_LANGUAGE)
    other = load_catalog(code)
    identical = [key for key in english if english[key] == other[key]]
    # A handful of strings are deliberately the same (the product name, "MCP", a label
    # that happens to spell the same in that language), but not a quarter of the file.
    assert len(identical) < len(english) // 4, identical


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


# ------------------------------------------------------- compile, coverage, pseudo
def test_the_pseudo_locale_is_about_a_third_longer_than_english() -> None:
    from coachhud.i18n import PSEUDO_GROWTH, pseudo_text

    source = "Wait for the heal to come back, then re-engage"
    inflated = pseudo_text(source)

    assert len(inflated) >= len(source) * (1 + PSEUDO_GROWTH)
    assert inflated != source


def test_the_pseudo_locale_leaves_placeholders_alone() -> None:
    from coachhud.i18n import pseudo_text

    inflated = pseudo_text("Ask now ({seconds}s)")
    assert "{seconds}" in inflated
    # Formatting still works, which is the whole reason the placeholder is untouched.
    assert "5" in inflated.format(seconds=5)


def test_the_pseudo_locale_translates_every_key() -> None:
    from coachhud.i18n import PSEUDO_LOCALE

    pseudo = translator(PSEUDO_LOCALE)

    assert pseudo.code == PSEUDO_LOCALE
    assert not pseudo.missing()
    assert pseudo("ask.now") != load_catalog("en")["ask.now"]


def test_a_locale_code_is_normalised_to_the_catalog_spelling() -> None:
    assert translator("it-IT").code == "it"
    assert translator("EN").code == "en"
    from coachhud.i18n import PSEUDO_LOCALE

    assert translator("en-xa").code == PSEUDO_LOCALE


def test_coverage_counts_what_is_missing(tmp_path: Path) -> None:
    from coachhud.i18n import coverage

    (tmp_path / "en.json").write_text(json.dumps({"a": "A", "b": "B", "c": "C"}), encoding="utf-8")
    (tmp_path / "it.json").write_text(json.dumps({"a": "A"}), encoding="utf-8")

    report = coverage("it", tmp_path)

    assert (report.total, report.translated) == (3, 1)
    assert report.missing == ("b", "c")
    assert not report.passes
    assert "below the 100% target" in report.describe()


def test_an_absent_locale_reports_zero_coverage(tmp_path: Path) -> None:
    from coachhud.i18n import coverage

    (tmp_path / "en.json").write_text(json.dumps({"a": "A"}), encoding="utf-8")

    report = coverage("de-DE", tmp_path)

    assert report.ratio == 0.0
    assert report.tier == 1
    assert report.target == 1.0


def test_the_tiers_are_the_ones_the_brief_asks_for() -> None:
    from coachhud.i18n import TIER_1, TIER_2, TIER_3, tier_of

    assert TIER_1 == ("en", "it", "de-DE", "fr-FR", "es-ES", "pt-BR", "ru-RU")
    assert TIER_2 == ("ja-JP", "ko-KR", "th-TH", "zh-CN")
    assert TIER_3 == ("pl-PL", "tr-TR")
    assert tier_of("de-DE") == 1
    assert tier_of("ja-JP") == 2
    assert tier_of("pl-PL") == 3


# ------------------------------------------- regional override layers (es-419 over es-ES)
def test_a_regional_layer_is_an_override_and_not_a_copy() -> None:
    from coachhud.i18n import OVERRIDE_LAYERS, catalog_path

    assert OVERRIDE_LAYERS == {"es-419": "es-ES"}
    regional = json.loads(catalog_path("es-419").read_text(encoding="utf-8"))
    castilian = json.loads(catalog_path("es-ES").read_text(encoding="utf-8"))
    # A regional file carries the differences: every key it names exists in the base, the layer
    # stays a small share of it, and nothing in it repeats a string unchanged. A copy of the
    # whole catalogue is what goes stale the first time the base is corrected.
    assert set(regional) <= set(castilian)
    assert 0 < len(regional) < len(castilian) // 10
    assert [key for key, value in regional.items() if value == castilian[key]] == []


def test_a_regional_layer_loads_the_whole_language() -> None:
    from coachhud.i18n import coverage, tier_of

    english = load_catalog(DEFAULT_LANGUAGE)
    regional = load_catalog("es-419")
    castilian = load_catalog("es-ES")

    assert set(regional) == set(english)
    # The keys the layer rewrites come from the layer, everything else from the base beneath it.
    assert regional["history.delete_armed"] == "Presiona otra vez en Eliminar todo"
    assert regional["app.title"] == castilian["app.title"]
    assert coverage("es-419").passes
    # A layer is held to the tier of the catalogue it leans on, not to "best effort".
    assert tier_of("es-419") == tier_of("es-ES") == 1


def test_the_spanish_regional_locale_is_selectable() -> None:
    assert normalize_locale("es_419.UTF-8") == "es-419"

    vocabulary = translator("es-419")

    assert vocabulary.code == "es-419"
    assert vocabulary.label == "Español (Latinoamérica)"
    assert vocabulary.text("local.remove") == "Eliminar los archivos"


def test_the_compiled_catalogue_is_what_the_interface_reads() -> None:
    pytest.importorskip("PySide6.QtCore")
    from coachhud.i18n import qt_catalog_path

    assert qt_catalog_path("it").is_file(), "run python scripts/gen-ts.py"
    compiled = translator("it")

    assert compiled.compiled_by_qt
    assert compiled("ask.now") == load_catalog("it")["ask.now"]


def test_a_catalog_without_a_compiled_twin_falls_back_to_json(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(json.dumps({"a": "A"}), encoding="utf-8")
    (tmp_path / "it.json").write_text(json.dumps({"a": "A it"}), encoding="utf-8")

    vocabulary = translator("it", tmp_path)

    assert not vocabulary.compiled_by_qt
    assert vocabulary("a") == "A it"


# ------------------------------------------------------------- plural forms, per locale
@pytest.mark.parametrize("code", CATALOGS)
def test_every_shipped_catalog_has_the_plural_forms_its_language_needs(code: str) -> None:
    from coachhud.i18n import plural_problems

    assert plural_problems(load_catalog(code), code) == ()


def test_the_forms_a_language_does_not_need_are_not_asked_for() -> None:
    from coachhud.i18n import required_plural_forms

    assert required_plural_forms("en") == ("one",)
    assert required_plural_forms("ru-RU") == ("one", "few", "many")
    # Japanese, Korean, Thai, Chinese and Turkish have a single form: a `_few` there would
    # be a translator inventing a distinction the language does not make.
    assert required_plural_forms("ja-JP") == ()
    assert required_plural_forms("tr-TR") == ()


def test_a_count_selects_the_form_the_language_needs() -> None:
    vocabulary = translator("ru-RU")
    saved = load_catalog("ru-RU")

    assert vocabulary.text("mcp.saved", count=1) == saved["mcp.saved_one"].format(count=1)
    assert vocabulary.text("mcp.saved", count=3) == saved["mcp.saved_few"].format(count=3)
    assert vocabulary.text("mcp.saved", count=5) == saved["mcp.saved_many"].format(count=5)
    # The teens are the exception the Slavic rules exist for, and 21 is singular again.
    assert vocabulary.text("mcp.saved", count=11) == saved["mcp.saved_many"].format(count=11)
    assert vocabulary.text("mcp.saved", count=21) == saved["mcp.saved_one"].format(count=21)
    assert vocabulary.text("mcp.saved", count=22) == saved["mcp.saved_few"].format(count=22)


def test_a_plural_sentence_reads_correctly_for_a_single_item() -> None:
    english = translator("en")

    assert english.text("mcp.saved", count=1) == "1 server saved"
    assert english.text("mcp.saved", count=0) == "0 servers saved"
    # A count with a second number in the sentence keeps both: the noun agrees with `count`,
    # the other placeholder is formatted as it comes.
    assert english.text("mcp.discovered", count=1, usable=1) == "1 tool discovered, 1 usable"
    assert english.text("mcp.discovered", count=4, usable=3) == "4 tools discovered, 3 usable"


def test_the_window_summary_follows_the_number_of_windows() -> None:
    english = translator("en")

    assert english.text("picker.summary", count=1, visible=1, total=1, state="ok") == (
        "1 of 1 window, ok"
    )
    assert english.text("picker.summary", count=4, visible=2, total=4, state="ok") == (
        "2 of 4 windows, ok"
    )


def test_a_catalog_without_the_form_falls_back_to_the_base_key(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(
        json.dumps({"loaded": "{count} files loaded"}), encoding="utf-8"
    )

    vocabulary = translator("en", tmp_path)

    assert vocabulary.text("loaded", count=1) == "1 files loaded"


def test_the_gate_names_the_form_a_catalog_is_missing() -> None:
    from coachhud.i18n import plural_problems

    incomplete = {"mcp.saved": "x", "mcp.saved_one": "x"}

    problems = plural_problems(incomplete, "ru-RU")

    assert len(problems) == 2
    assert all("mcp.saved" in problem for problem in problems)
    assert any("'few'" in problem for problem in problems)


def test_no_catalog_glues_a_plural_with_parentheses() -> None:
    # "1 tool(s)" is what the sibling keys replaced: it is unreadable in every language and
    # it cannot be translated.
    for code in CATALOGS:
        for key, value in load_catalog(code).items():
            assert "(s)" not in value, f"{code}:{key}"


def test_the_pseudo_locale_pluralises_too() -> None:
    from coachhud.i18n import PSEUDO_LOCALE, pseudo_text

    pseudo = translator(PSEUDO_LOCALE)
    english_one = load_catalog("en")["mcp.saved_one"]

    # The layout test has to exercise the long form as well: a singular that stays English
    # while the plural grows is the label that only fits in Tokyo.
    assert pseudo.text("mcp.saved", count=1) == pseudo_text(english_one).format(count=1)
    assert len(pseudo.text("mcp.saved", count=1)) > len(english_one.format(count=1))


# ------------------------------------------------- the source-level gate for literals
#: Calls whose argument is shown to the user. A literal here is a string the pseudo-locale
#: cannot catch: "Refresh" and its pseudo twin both render as words when the translator was
#: never asked, so only the source text can prove the gap.
TEXT_CALLS = frozenset(
    {
        "setText",
        "setPlaceholderText",
        "setToolTip",
        "setWindowTitle",
        "setSuffix",
        "setPrefix",
        "setHorizontalHeaderLabels",
        "setHeaderLabels",
        "addTab",
        "setTabText",
        "setStatusTip",
        "setAccessibleName",
        "setAccessibleDescription",
    }
)
#: Widget constructors whose first positional argument is a label.
TEXT_BUTTONS = frozenset({"QLabel", "QPushButton", "QCheckBox", "QGroupBox", "QRadioButton"})
#: The one exception: values that *are* the configuration or the protocol. ``auto``/``ask``/
#: ``deny`` are stored in the file, ``stdio``/``http``/``sse`` are what the SDK receives, and a
#: collection name is an id. Translating them would change the data, not the interface.
DATA_VALUES = frozenset(
    {
        "",
        "all",
        "auto",
        "ask",
        "chroma",
        "deny",
        "global",
        "heuristic",
        "http",
        "local",
        "manual",
        "mutating",
        "on_demand",
        "profile",
        "provider",
        "read-only",
        "session",
        "sqlite",
        "sse",
        "stdio",
    }
)


#: A fragment is a word when it holds two letters in a row. ``"search: "`` is prose that
#: would render in English whatever the locale; ``", "``, ``" — "`` and ``"{width}x{h}"``
#: are punctuation and data, and translating them would be wrong.
WORD = re.compile(r"[^\W\d_]{2,}")


def _literal_strings(node: object) -> list[str]:
    """Return the plain string literals inside one call argument, f-strings included."""
    import ast

    found: list[str] = []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        found.append(node.value)
    if isinstance(node, ast.JoinedStr):
        # An f-string hands the translator nothing, so its constant fragments are the same
        # hole a literal is: ``setText(f"search: {detail}")`` stayed English in every window.
        for part in node.values:
            if (
                isinstance(part, ast.Constant)
                and isinstance(part.value, str)
                and WORD.search(part.value)
            ):
                found.append(part.value)
    if isinstance(node, (ast.List, ast.Tuple)):
        for element in node.elts:
            found.extend(_literal_strings(element))
    return found


def literal_offenders(source: str, name: str = "sample.py") -> list[str]:
    """Return the user-visible literals a module source shows without the translator."""
    import ast

    offenders: list[str] = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        call = getattr(func, "id", None) or getattr(func, "attr", None) or ""
        arguments: list[object] = []
        if call in TEXT_BUTTONS and node.args:
            arguments = [node.args[0]]
        elif call in TEXT_CALLS:
            arguments = list(node.args)
        for argument in arguments:
            for literal in _literal_strings(argument):
                if literal not in DATA_VALUES:
                    offenders.append(f"{name}:{node.lineno}: {literal!r}")
    return offenders


def test_no_ui_module_shows_a_literal_that_bypasses_the_translator() -> None:
    """Every user-visible string in ``coachhud/ui`` comes from a catalogue key.

    The check is a source scan on purpose: a hardcoded English word renders as English in the
    English window and as English again in the pseudo-locale, so the visual gate is blind to it.
    Only the data values (a collection id, a transport name, a policy keyword) are exempt.
    """
    ui_dir = Path(__file__).resolve().parent.parent / "coachhud" / "ui"
    offenders: list[str] = []
    for path in sorted(ui_dir.glob("*.py")):
        offenders.extend(literal_offenders(path.read_text(encoding="utf-8"), path.name))
    assert offenders == [], "these literals bypass the translator:\n" + "\n".join(offenders)


def test_the_literal_gate_catches_a_new_hardcoded_string() -> None:
    """The gate above is only worth having if it fails on the next English word somebody adds."""
    bad = 'button = QPushButton("Save again")\nhint = QLineEdit()\nhint.setPlaceholderText("type here")\n'
    assert literal_offenders(bad) == ["sample.py:1: 'Save again'", "sample.py:3: 'type here'"]

    good = 'button = QPushButton(text("save.button"))\nstore = QComboBox()\nstore.addItems(["sqlite"])\n'
    assert literal_offenders(good) == []

    # An f-string hands the translator nothing, so its words are the same hole as a literal:
    # ``f"search: {detail}"`` rendered in English whatever the locale ever asked for.
    formatted = 'label.setText(f"search: {detail}")\nsize.setText(f"{width}x{height}")\n'
    assert literal_offenders(formatted) == ["sample.py:1: 'search: '"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("de_DE.UTF-8", "de-DE"),
        ("it_IT.UTF-8", "it-IT"),
        ("pt_BR", "pt-BR"),
        ("ru_RU.utf8", "ru-RU"),
        ("de-AT", "de-AT"),
        ("ja_JP@calendar=japanese", "ja-JP"),
        ("en", "en"),
        ("C", ""),
        ("C.UTF-8", ""),
        ("POSIX", ""),
        ("", ""),
    ],
)
def test_a_desktop_locale_name_becomes_a_catalog_code(raw: str, expected: str) -> None:
    """POSIX and Windows spell the same language three ways, and the catalogue knows one."""
    assert normalize_locale(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("de_DE.UTF-8", "de-DE"),
        ("pt_BR.UTF-8", "pt-BR"),
        ("ru_RU.UTF-8", "ru-RU"),
        # A language whose catalogue does not ship yet must not leave the picker empty.
        ("nl_NL.UTF-8", DEFAULT_LANGUAGE),
        ("C.UTF-8", DEFAULT_LANGUAGE),
        # The Tier 2 batch ships: a Japanese desktop opens in Japanese now.
        ("ja_JP.UTF-8", "ja-JP"),
    ],
)
def test_the_first_run_language_is_the_desktop_one_when_it_ships(raw: str, expected: str) -> None:
    """The brief's default is the system locale, and English when there is no catalogue."""
    assert system_language(raw=raw) == expected


def test_an_unshipped_region_lands_on_the_catalogue_of_its_language() -> None:
    """``de-AT`` has no catalogue of its own; the German one is the honest answer."""
    assert system_language(raw="de_AT") == "de-DE"


def test_a_regionless_desktop_locale_picks_the_first_catalogue_of_that_language() -> None:
    """``pt`` alone still opens Portuguese, and it opens the catalogue that ships."""
    assert system_language(raw="pt") in available_languages()
    assert language_of(system_language(raw="pt")) == "pt"


def test_the_i18n_docs_document_the_font_fallback_chain() -> None:
    """The i18n clause: no bundled CJK font blobs, a documented fallback chain and glyph
    coverage verified per shipped locale. The tofu check is the visual gate's; the chain
    itself is documentation, and this keeps a page edit from dropping it.
    """
    pages = Path(__file__).resolve().parents[1] / "docs" / "i18n"
    english = (pages / "index.md").read_text(encoding="utf-8")
    italian = (pages / "index.it.md").read_text(encoding="utf-8")
    assert "No font file is bundled" in english
    assert "system fallback chain" in english
    assert "Nessun file di font è distribuito" in italian
    assert "catena di ripiego" in italian
