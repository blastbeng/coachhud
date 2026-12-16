"""The UI vocabulary, in English and Italian, with English as the fallback.

Every string the graphical shell shows comes from a catalog here, so a language is
a data file and not a branch in the code. A missing key falls back to English and a
key missing everywhere is returned verbatim: the UI never crashes over a typo, and
``Translator.missing`` makes the gap visible in the tests.

Two shapes of the same data live here. The JSON catalogues (``en.json``, ``it.json``)
are what a translator edits and what the headless paths read. ``scripts/gen-ts.py``
turns them into Qt ``.ts`` catalogues and compiles each one with ``pyside6-lrelease``
into ``i18n/qt/<code>.qm``; the translator loads the compiled catalog when it is there,
so the graphical shell goes through Qt (which owns the per-language plural rules) and a
command that never imports Qt still works. A compiled catalogue is never authoritative
on its own: ``gen-ts.py --check`` is a gate, so a ``.qm`` that no longer matches its
JSON fails the build instead of shipping stale strings.

Answer language is a separate decision — ``app.answer_language`` — so a player can keep
an English interface and Italian answers.

The pseudo-locale ``en-XA`` is generated from English at load time: every string grows
by about 30% and gets accented characters, which is how the visual gate finds the
labels that only fit because English is short. Placeholders are left untouched so a
pseudo-rendered string still formats.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
CATALOG_DIR = Path(__file__).parent
#: Where the compiled Qt catalogues live, relative to the JSON ones.
QT_DIR_NAME = "qt"
#: The Qt context every message is written under; Qt requires one and we only need one.
QT_CONTEXT = "coachhud"
#: The pseudo-locale: not a language, a layout test.
PSEUDO_LOCALE = "en-XA"
#: A locale whose catalogue is an override layer on another shipped one. The file carries only
#: the keys that differ — Latin American Spanish is Castilian Spanish with the peninsular
#: vocabulary and the ``vosotros`` forms replaced, not a second translation of every string —
#: and the loader merges the base underneath it. A full copy is what drifts: a key fixed in
#: ``es-ES`` would stay stale in ``es-419``, and the test that reads this mapping fails if a
#: layer ever grows into one.
OVERRIDE_LAYERS: dict[str, str] = {"es-419": "es-ES"}
LANGUAGE_LABELS: dict[str, str] = {
    "en": "English",
    "it": "Italiano",
    "de-DE": "Deutsch",
    "fr-FR": "Français",
    "es-ES": "Español",
    "es-419": "Español (Latinoamérica)",
    "pt-BR": "Português (Brasil)",
    "ru-RU": "Русский",
    "ja-JP": "日本語",
    "ko-KR": "한국어",
    "th-TH": "ไทย",
    "zh-CN": "简体中文",
    "pl-PL": "Polski",
    "tr-TR": "Türkçe",
    PSEUDO_LOCALE: "Pseudo-locale (en-XA)",
}

#: The shipped tiers, with the coverage each one has to reach before a release.
TIER_1: tuple[str, ...] = ("en", "it", "de-DE", "fr-FR", "es-ES", "pt-BR", "ru-RU")
TIER_2: tuple[str, ...] = ("ja-JP", "ko-KR", "th-TH", "zh-CN")
TIER_3: tuple[str, ...] = ("pl-PL", "tr-TR")
TIER_TARGETS: dict[int, float] = {1: 1.0, 2: 0.95, 3: 0.0}

#: The CLDR plural categories a catalog may carry as siblings of a base key. The JSON layer
#: has no Qt numerus, so a pluralised string is ``key`` (the fallback) plus ``key_one``,
#: ``key_few``, ``key_many`` and so on — never "item(s)" glued together at runtime.
PLURAL_CATEGORIES: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")

#: The forms a language actually needs, per base language. Everything not listed here reads
#: the base key only: Japanese, Korean, Thai, Chinese and Turkish have one form.
PLURAL_FORMS: dict[str, tuple[str, ...]] = {
    "en": ("one",),
    "de": ("one",),
    "it": ("one",),
    "es": ("one",),
    "pt": ("one",),
    "fr": ("one",),
    "ru": ("one", "few", "many"),
    "pl": ("one", "few", "many"),
}


def tier_of(code: str) -> int:
    """Return the release tier a locale belongs to (3 for anything unlisted).

    A regional override layer is held to the tier of the catalogue it leans on: ``es-419``
    ships 100% of its strings because ``es-ES`` does, and reporting it as "best effort" would
    misstate the coverage the release notes have to carry.
    """
    if code in OVERRIDE_LAYERS:
        return tier_of(OVERRIDE_LAYERS[code])
    if code in TIER_1:
        return 1
    if code in TIER_2:
        return 2
    return 3


#: The name a model is asked to write in, per base language. Every shipped UI locale is here,
#: plus the Tier 2 and Tier 3 ones: ``answer_language`` is independent of the interface, so a
#: player with an English UI can still ask for Russian advice. A code that is not listed — a
#: free field, "Latin" — is passed through unchanged, which is what the user typed.
LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "it": "Italian",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "ru": "Russian",
    "ja": "Japanese",
    "ko": "Korean",
    "th": "Thai",
    "zh": "Simplified Chinese",
    "pl": "Polish",
    "tr": "Turkish",
}


def language_code(text: str) -> str:
    """Return the base language a code or a name refers to, or ``""`` when it names none.

    ``app.answer_language`` is a free field: it may hold ``de-DE``, ``de`` or ``German``. The
    UI needs one answer from all three — which tier the language belongs to — and the tier is
    keyed by code, so this is the single place that turns the typed form into one.
    """
    cleaned = text.strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    base = lowered.split("-", 1)[0]
    if base in LANGUAGE_NAMES:
        return base
    for code, name in LANGUAGE_NAMES.items():
        if name.lower() == lowered:
            return code
    return ""


def locale_of_language(text: str) -> str:
    """Return the shipped locale a code or a name refers to, or ``""`` when it names none.

    ``de`` and ``German`` both resolve to ``de-DE``, ``zh`` to ``zh-CN``: the tiers are keyed
    by the locale that ships, never by a bare language, so the lookup has to land on one.
    """
    base = language_code(text)
    if not base:
        return ""
    for code in (*TIER_1, *TIER_2, *TIER_3):
        if language_of(code) == base:
            return code
    return ""


def answer_language_tier(text: str) -> int:
    """Return the tier of an answer language given as a code or as a name.

    ``0`` means the value names no language this project ships — an empty field that follows
    the UI locale, "Latin", a typo. That is not a tier, and the caller uses the difference to
    tell "outside Tier 1" from "not ours to judge".
    """
    locale = locale_of_language(text)
    return tier_of(locale) if locale else 0


def language_of(code: str) -> str:
    """Return the base language of a locale code: ``pt-BR`` is ``pt``."""
    return code.split("-", 1)[0].lower()


def required_plural_forms(code: str) -> tuple[str, ...]:
    """Return the plural forms a language needs beyond the base key."""
    return PLURAL_FORMS.get(language_of(code), ())


def plural_category(code: str, count: int) -> str:
    """Return the CLDR plural category ``count`` falls in for the language of ``code``.

    Only the shipped languages are implemented, from the CLDR rules a translator can check:
    a language nobody has a catalog for gets ``other``, which is also the safe default for a
    catalog that carries no plural sibling at all.
    """
    language = language_of(code)
    if language in {"ja", "ko", "th", "zh", "tr"}:
        return "other"
    if language in {"ru", "pl"}:
        # "1 окно / 2 окна / 5 окон": the last two digits decide, with the teens as the
        # exception every Slavic language has.
        tens, hundreds = count % 10, count % 100
        if tens == 1 and hundreds != 11:
            return "one"
        if 2 <= tens <= 4 and not 12 <= hundreds <= 14:
            return "few"
        return "many"
    if language == "fr":
        # French counts zero with one ("0 fenêtre").
        return "one" if count in (0, 1) else "other"
    if language in {"en", "de", "it", "es", "pt"}:
        return "one" if count == 1 else "other"
    return "other"


def plural_key(base: str, category: str) -> str:
    """Return the catalog key holding one plural form of ``base``."""
    return f"{base}_{category}"


def plural_bases(strings: dict[str, str]) -> tuple[str, ...]:
    """Return every key of a catalog that has a plural sibling, e.g. ``mcp.saved``."""
    found: set[str] = set()
    for key in strings:
        base, separator, category = key.rpartition("_")
        if separator and category in PLURAL_CATEGORIES and base in strings:
            found.add(base)
    return tuple(sorted(found))


def plural_problems(strings: dict[str, str], code: str) -> tuple[str, ...]:
    """Return the pluralised keys of ``code`` that lack a form its language needs."""
    problems: list[str] = []
    for base in plural_bases(strings):
        for form in required_plural_forms(code):
            if plural_key(base, form) not in strings:
                problems.append(
                    f"{base}: {code} needs the {form!r} form ({plural_key(base, form)})"
                )
    return tuple(problems)


#: Accents for the pseudo-locale, chosen to be wider than the Latin originals.
_PSEUDO_ACCENTS = str.maketrans(
    {
        "a": "á",
        "e": "ë",
        "i": "î",
        "o": "ô",
        "u": "û",
        "c": "ç",
        "n": "ñ",
        "s": "š",
        "y": "ý",
        "A": "Á",
        "E": "Ë",
        "I": "Î",
        "O": "Ô",
        "U": "Û",
        "C": "Ç",
        "N": "Ñ",
        "S": "Š",
        "Y": "Ý",
    }
)
_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
#: How much longer the pseudo-locale is than English. The brief asks for +30%.
PSEUDO_GROWTH = 0.30


class I18nError(ValueError):
    """A catalog is missing, unreadable or not a flat object of strings."""


def pseudo_text(text: str) -> str:
    """Return ``text`` inflated by ~30% with accents, placeholders untouched."""
    pieces: list[str] = []
    last = 0
    for match in _PLACEHOLDER.finditer(text):
        pieces.append(_inflate(text[last : match.start()]))
        pieces.append(match.group(0))
        last = match.end()
    pieces.append(_inflate(text[last:]))
    return "".join(pieces)


def _inflate(chunk: str) -> str:
    if not chunk.strip():
        return chunk
    padding = "·" * max(1, round(len(chunk) * PSEUDO_GROWTH))
    return f"⟦{chunk.translate(_PSEUDO_ACCENTS)}{padding}⟧"


def pseudo_catalog(strings: dict[str, str]) -> dict[str, str]:
    """Return the pseudo-locale version of a whole catalog."""
    return {key: pseudo_text(value) for key, value in strings.items()}


def catalog_path(code: str, directory: Path | None = None) -> Path:
    """Return the file a language code is read from."""
    base = directory or CATALOG_DIR
    return base / f"{code}.json"


def available_languages(directory: Path | None = None) -> tuple[str, ...]:
    """Return every language with a catalog, English first."""
    base = directory or CATALOG_DIR
    if not base.is_dir():
        return (DEFAULT_LANGUAGE,)
    codes = sorted(path.stem for path in base.glob("*.json"))
    return tuple(sorted(codes, key=lambda code: (code != DEFAULT_LANGUAGE, code)))


#: The environment variables a desktop uses to state its language, in the order that wins.
_LOCALE_ENV: tuple[str, ...] = ("LC_ALL", "LC_MESSAGES", "LANG")


def normalize_locale(raw: str) -> str:
    """Turn a POSIX or Windows locale name into a catalog code: ``de_DE.UTF-8`` is ``de-DE``.

    ``language`` and ``COUNTRY`` are separated by ``_`` on POSIX and by ``-`` on Windows,
    and the encoding and modifier suffixes are not part of the language.
    """
    text = raw.strip()
    if not text:
        return ""
    for separator in (".", "@"):
        text = text.split(separator, 1)[0]
    parts = [part for part in text.replace("_", "-").split("-") if part]
    if not parts:
        return ""
    language = parts[0].lower()
    if len(language) not in {2, 3}:  # "C", "POSIX", "German_Germany" handled below
        return ""
    if len(parts) == 1:
        return language
    region = parts[1]
    if len(region) == 2:
        return f"{language}-{region.upper()}"
    # A UN M.49 region is three digits and keeps them: Latin American Spanish is ``es-419``
    # on every desktop that reports it, and dropping the region would open it in Castilian.
    if len(region) == 3 and region.isdigit():
        return f"{language}-{region}"
    return language


def system_language(directory: Path | None = None, *, raw: str = "") -> str:
    """Return the UI language the desktop asks for, or English when there is no catalog.

    This is the first-run default the contract asks for: a German desktop opens in German
    instead of English. ``raw`` is the answer a caller already has — the GUI passes Qt's
    system locale, which is the only thing that is right on Windows — and with no ``raw``
    the POSIX variables decide. An exact catalog wins (``pt-BR``), then the base language
    (``de`` for ``de_AT``); a language with no catalog — ``ja-JP`` before its catalog ships —
    falls back to English rather than opening a picker with nothing selected.
    """
    wanted = normalize_locale(raw)
    if not wanted:
        for name in _LOCALE_ENV:
            value = os.environ.get(name, "")
            if value and value.strip():
                wanted = normalize_locale(value)
                break
    if not wanted:
        return DEFAULT_LANGUAGE
    shipped = available_languages(directory)
    for code in shipped:
        if code.lower() == wanted.lower():
            return code
    base = language_of(wanted)
    for code in shipped:
        if language_of(code) == base:
            return code
    return DEFAULT_LANGUAGE


def qt_catalog_path(code: str, directory: Path | None = None) -> Path:
    """Return the compiled Qt catalogue for a language."""
    base = directory or CATALOG_DIR
    return base / QT_DIR_NAME / f"{code}.qm"


def load_qt_catalog(code: str, directory: Path | None = None) -> dict[str, str] | None:
    """Load a compiled ``.qm`` into a flat dictionary, or None when unusable.

    Qt is imported lazily: a command that never builds a window does not need it, and
    falling back to the JSON catalogue keeps the CLI working on a bare interpreter.
    """
    path = qt_catalog_path(code, directory)
    if not path.is_file():
        return None
    try:
        from PySide6.QtCore import QTranslator
    except ImportError:
        return None
    compiled = QTranslator()
    if not compiled.load(str(path)):
        return None
    try:
        english = load_catalog(DEFAULT_LANGUAGE, directory)
    except I18nError:
        return None
    # A locale may carry keys English does not have — the plural forms its language needs —
    # and the compiled catalogue is the artifact the release reads, so both sets are read.
    try:
        own = load_catalog(code, directory)
    except I18nError:
        own = {}
    wanted = set(english) | set(own)
    found = {key: text for key in wanted if (text := compiled.translate(QT_CONTEXT, key, "", -1))}
    return found or None


@dataclass(frozen=True)
class Coverage:
    """How complete one locale is, against the English catalog."""

    code: str
    total: int = 0
    translated: int = 0
    missing: tuple[str, ...] = ()

    @property
    def ratio(self) -> float:
        return self.translated / self.total if self.total else 1.0

    @property
    def tier(self) -> int:
        return tier_of(self.code)

    @property
    def target(self) -> float:
        return TIER_TARGETS[self.tier]

    @property
    def passes(self) -> bool:
        return self.ratio >= self.target

    def describe(self) -> str:
        percent = f"{self.ratio * 100:.0f}%"
        target = f"{self.target * 100:.0f}%"
        detail = f"{self.code} (tier {self.tier}): {self.translated}/{self.total} = {percent}"
        if not self.passes:
            detail += f", below the {target} target"
        if self.missing:
            detail += f", {len(self.missing)} missing ({', '.join(self.missing[:3])}"
            detail += ", …)" if len(self.missing) > 3 else ")"
        return detail


def coverage(code: str, directory: Path | None = None) -> Coverage:
    """Return the coverage of one locale against English."""
    english = load_catalog(DEFAULT_LANGUAGE, directory)
    if code == DEFAULT_LANGUAGE:
        return Coverage(code, len(english), len(english))
    try:
        strings = load_catalog(code, directory)
    except I18nError:
        return Coverage(code, len(english), 0, tuple(sorted(english)))
    missing = tuple(sorted(set(english) - set(strings)))
    return Coverage(code, len(english), len(english) - len(missing), missing)


def load_catalog(code: str, directory: Path | None = None) -> dict[str, str]:
    """Load one catalog, rejecting anything that is not a flat object of strings.

    A locale listed in :data:`OVERRIDE_LAYERS` is merged over its base catalogue: the regional
    file holds the differences and the base fills in every other key, so the result is a full
    language and never a half-translated one.
    """
    strings = _read_catalog(code, directory)
    base = OVERRIDE_LAYERS.get(code)
    if base is None:
        return strings
    merged = _read_catalog(base, directory)
    merged.update(strings)
    return merged


def _read_catalog(code: str, directory: Path | None = None) -> dict[str, str]:
    """Read one JSON file as a flat object of strings, or raise :class:`I18nError`."""
    path = catalog_path(code, directory)
    try:
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        available = ", ".join(available_languages(directory)) or "none"
        raise I18nError(f"unknown language {code!r} (available: {available})") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise I18nError(f"cannot read the {code!r} catalog: {exc}") from exc

    if not isinstance(payload, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in payload.items()
    ):
        raise I18nError(f"catalog {code!r} must be an object of string keys and values")
    return {str(key): str(value) for key, value in payload.items()}


def _normalise(code: str | None) -> str:
    """Return the locale code a user asked for, in the spelling the catalogs use.

    ``de`` and ``de-de`` both mean ``de-DE``: the file name is canonical, the input is
    whatever the setting or ``--locale`` held.
    """
    wanted = (code or DEFAULT_LANGUAGE).strip() or DEFAULT_LANGUAGE
    if wanted.casefold() == PSEUDO_LOCALE.casefold():
        return PSEUDO_LOCALE
    if "-" in wanted:
        language, _, region = wanted.partition("-")
        wanted = f"{language.lower()}-{region.upper()}"
    else:
        wanted = wanted.lower()
    for known in LANGUAGE_LABELS:
        if known.casefold() == wanted.casefold():
            return known
    return wanted


@dataclass(frozen=True)
class Translator:
    """One language, with the English catalog behind it for anything missing."""

    code: str
    strings: dict[str, str] = field(default_factory=dict)
    fallback: dict[str, str] = field(default_factory=dict)
    warning: str = ""
    #: True when the strings came from the compiled ``.qm`` rather than the JSON file.
    compiled_by_qt: bool = False

    @property
    def label(self) -> str:
        """Return the language name shown in the interface."""
        return LANGUAGE_LABELS.get(self.code, self.code)

    def text(self, key: str, /, **values: object) -> str:
        """Return one string, formatted with ``values`` when they are given.

        Passing ``count`` selects the plural form the language needs: ``mcp.saved`` with
        ``count=1`` reads ``mcp.saved_one`` in English and ``mcp.saved`` everywhere else,
        and ``count`` is still available to the template as ``{count}``.
        """
        template = self._template(key, values)
        if not values:
            return template
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            return template

    def _template(self, key: str, values: dict[str, object]) -> str:
        """Return the raw template for ``key``, honouring the plural category of ``count``."""
        count = values.get("count")
        if isinstance(count, int) and not isinstance(count, bool):
            category = plural_category(self.code, count)
            for candidate in (plural_key(key, category), plural_key(key, "other"), key):
                found = self.strings.get(candidate) or self.fallback.get(candidate)
                if found:
                    return found
        return self.strings.get(key) or self.fallback.get(key) or key

    def __call__(self, key: str, /, **values: object) -> str:
        """Shorthand so a widget can hold the translator itself."""
        return self.text(key, **values)

    def missing(self) -> tuple[str, ...]:
        """Return the keys English has and this catalog does not."""
        return tuple(sorted(set(self.fallback) - set(self.strings)))

    def describe(self) -> str:
        """Return a one-line status for the doctor and the CLI."""
        detail = f"{self.code} ({self.label}), {len(self.strings)} strings"
        detail += ", compiled Qt catalogue" if self.compiled_by_qt else ", JSON catalogue"
        if self.missing():
            detail += f", {len(self.missing())} missing"
        return detail + (f", {self.warning}" if self.warning else "")


def _candidates(requested: str) -> tuple[str, ...]:
    """Return the codes to try, in order: the exact one, then its base language.

    ``de-AT`` with no Austrian catalog is German with Austrian strings missing, not
    English: the base language is the honest fallback before the default one.
    """
    if "-" in requested:
        base = requested.split("-", 1)[0]
        if base != requested:
            return (requested, base)
    return (requested,)


def translator(code: str | None = None, directory: Path | None = None) -> Translator:
    """Return the translator for ``code``, falling back to English with a reason.

    The compiled Qt catalogue wins when it exists (that is the artifact the release
    ships); the JSON file is the authoring form and the fallback for a headless run.
    """
    fallback = load_catalog(DEFAULT_LANGUAGE, directory)
    requested = _normalise(code)
    if requested == PSEUDO_LOCALE:
        return Translator(PSEUDO_LOCALE, pseudo_catalog(fallback), dict(fallback))
    if requested == DEFAULT_LANGUAGE:
        return Translator(DEFAULT_LANGUAGE, dict(fallback), dict(fallback))
    for candidate in _candidates(requested):
        compiled = load_qt_catalog(candidate, directory)
        if compiled is not None:
            return Translator(candidate, compiled, dict(fallback), compiled_by_qt=True)
        try:
            strings = load_catalog(candidate, directory)
        except I18nError:
            continue
        return Translator(candidate, strings, dict(fallback))
    available = ", ".join(available_languages(directory)) or "none"
    return Translator(
        DEFAULT_LANGUAGE,
        dict(fallback),
        dict(fallback),
        f"unknown language {requested!r} (available: {available})",
    )


_CURRENT: Translator = translator(DEFAULT_LANGUAGE)


def use(code: str | None = None, directory: Path | None = None) -> Translator:
    """Install a translator as the process-wide default and return it."""
    global _CURRENT
    _CURRENT = translator(code, directory)
    return _CURRENT


def current() -> Translator:
    """Return the translator currently installed."""
    return _CURRENT


def tr(key: str, /, **values: object) -> str:
    """Translate one key with the installed translator."""
    return _CURRENT.text(key, **values)


__all__ = [
    "CATALOG_DIR",
    "DEFAULT_LANGUAGE",
    "LANGUAGE_LABELS",
    "LANGUAGE_NAMES",
    "PLURAL_CATEGORIES",
    "PLURAL_FORMS",
    "PSEUDO_GROWTH",
    "PSEUDO_LOCALE",
    "QT_CONTEXT",
    "QT_DIR_NAME",
    "TIER_1",
    "TIER_2",
    "TIER_3",
    "TIER_TARGETS",
    "Coverage",
    "I18nError",
    "Translator",
    "answer_language_tier",
    "available_languages",
    "catalog_path",
    "coverage",
    "current",
    "language_code",
    "language_of",
    "load_catalog",
    "load_qt_catalog",
    "locale_of_language",
    "plural_bases",
    "plural_category",
    "plural_key",
    "plural_problems",
    "pseudo_catalog",
    "pseudo_text",
    "qt_catalog_path",
    "required_plural_forms",
    "tier_of",
    "tr",
    "translator",
    "use",
]
