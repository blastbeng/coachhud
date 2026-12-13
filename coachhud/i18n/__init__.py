"""The UI vocabulary, in English and Italian, with English as the fallback.

Every string the graphical shell shows comes from a catalog here, so a language is
a data file and not a branch in the code. A missing key falls back to English and a
key missing everywhere is returned verbatim: the UI never crashes over a typo, and
``Translator.missing`` makes the gap visible in the tests.

The catalogs live next to this module (``en.json``, ``it.json``) and are shipped as
package data. Answer language is a separate decision — ``app.answer_language`` — so a
player can keep an English interface and Italian answers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
CATALOG_DIR = Path(__file__).parent
LANGUAGE_LABELS: dict[str, str] = {"en": "English", "it": "Italiano"}


class I18nError(ValueError):
    """A catalog is missing, unreadable or not a flat object of strings."""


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


def load_catalog(code: str, directory: Path | None = None) -> dict[str, str]:
    """Load one catalog, rejecting anything that is not a flat object of strings."""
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


@dataclass(frozen=True)
class Translator:
    """One language, with the English catalog behind it for anything missing."""

    code: str
    strings: dict[str, str] = field(default_factory=dict)
    fallback: dict[str, str] = field(default_factory=dict)
    warning: str = ""

    @property
    def label(self) -> str:
        """Return the language name shown in the interface."""
        return LANGUAGE_LABELS.get(self.code, self.code)

    def text(self, key: str, /, **values: object) -> str:
        """Return one string, formatted with ``values`` when they are given."""
        template = self.strings.get(key) or self.fallback.get(key) or key
        if not values:
            return template
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            return template

    def __call__(self, key: str, /, **values: object) -> str:
        """Shorthand so a widget can hold the translator itself."""
        return self.text(key, **values)

    def missing(self) -> tuple[str, ...]:
        """Return the keys English has and this catalog does not."""
        return tuple(sorted(set(self.fallback) - set(self.strings)))

    def describe(self) -> str:
        """Return a one-line status for the doctor and the CLI."""
        detail = f"{self.code} ({self.label}), {len(self.strings)} strings"
        if self.missing():
            detail += f", {len(self.missing())} missing"
        return detail + (f", {self.warning}" if self.warning else "")


def translator(code: str | None = None, directory: Path | None = None) -> Translator:
    """Return the translator for ``code``, falling back to English with a reason."""
    fallback = load_catalog(DEFAULT_LANGUAGE, directory)
    requested = (code or DEFAULT_LANGUAGE).strip().lower() or DEFAULT_LANGUAGE
    if requested == DEFAULT_LANGUAGE:
        return Translator(DEFAULT_LANGUAGE, dict(fallback), dict(fallback))
    try:
        strings = load_catalog(requested, directory)
    except I18nError as exc:
        return Translator(DEFAULT_LANGUAGE, dict(fallback), dict(fallback), str(exc))
    return Translator(requested, strings, dict(fallback))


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
    "I18nError",
    "Translator",
    "available_languages",
    "catalog_path",
    "current",
    "load_catalog",
    "tr",
    "translator",
    "use",
]
