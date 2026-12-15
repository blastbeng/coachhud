"""Themes as data: the token set every surface is painted with.

The whole UI is token-driven — no module paints a hardcoded colour. The shipped
default is ``coachhud-dark``, the dark Visual Studio blue palette, with a
``high-contrast`` alternative; the in-game overlay inherits the same tokens, so a
panel stays readable over gameplay. The old id ``visual-studio-dark`` is not a theme
file any more: a configuration that still names it is migrated to ``coachhud-dark``,
and the alias in :data:`LEGACY_THEME_IDS` covers the files the migration cannot reach
(a hand-edited file, a repository-local overlay) with a one-line notice.

This module is the loader, the validator and the writer. The shipped files live in
``coachhud/themes``; an edited theme is saved in the user configuration directory
and shadows a shipped one with the same id, so a user theme never changes the
repository. ``--dump-theme`` prints exactly what the surfaces are painted with.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coachhud.config.paths import config_dir

DEFAULT_THEME_ID = "coachhud-dark"

#: Ids a configuration written by an older release may still name. The schema migration
#: rewrites the value; this map is what keeps a file the migration never saw (a
#: hand-edited one, ``config.local.toml``) painting the shipped palette instead of
#: falling back silently. A legacy id is an alias, never a second theme file.
LEGACY_THEME_IDS: dict[str, str] = {"visual-studio-dark": DEFAULT_THEME_ID}

THEMES_DIR = Path(__file__).with_name("themes")

TOKEN_NAMES: tuple[str, ...] = (
    "background",
    "surface",
    "elevated",
    "activity_bar",
    "border",
    "focus",
    "accent",
    "accent_hover",
    "selection",
    "text",
    "text_strong",
    "text_muted",
    "link",
    "error",
    "warning",
    "success",
    "shadow",
)

_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?$")


class ThemeError(ValueError):
    """A theme file is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Theme:
    """One loaded theme: an id, a label and every colour token."""

    id: str
    label: str
    tokens: dict[str, str]
    source: str = ""

    def color(self, name: str) -> str:
        """Return the hex colour for one token, or fail with a clear message."""
        try:
            return self.tokens[name]
        except KeyError as exc:
            raise ThemeError(
                f"theme {self.id!r} has no token {name!r} (known: {', '.join(TOKEN_NAMES)})"
            ) from exc


def user_themes_dir() -> Path:
    """Return the folder holding the themes the user edited."""
    return config_dir() / "themes"


def _directories(directory: Path | None) -> tuple[Path, ...]:
    """Return the folders searched for a theme, user themes first."""
    return (directory,) if directory is not None else (user_themes_dir(), THEMES_DIR)


def theme_path(theme_id: str, directory: Path | None = None) -> Path:
    """Return the file a theme id is loaded from; a user theme shadows a shipped one."""
    for base in _directories(directory):
        candidate = base / f"{theme_id}.json"
        if candidate.is_file():
            return candidate
    if directory is not None:
        return directory / f"{theme_id}.json"
    return THEMES_DIR / f"{theme_id}.json"


def available_theme_ids(directory: Path | None = None) -> tuple[str, ...]:
    """Return every theme id on disk, sorted, whether or not each one is valid."""
    found: set[str] = set()
    for base in _directories(directory):
        if base.is_dir():
            found.update(path.stem for path in base.glob("*.json"))
    return tuple(sorted(found))


def validate_theme(payload: Any) -> list[str]:
    """Return every problem with a raw theme mapping, in a stable order."""
    if not isinstance(payload, dict):
        return ["theme: expected a JSON object"]

    problems: list[str] = []
    for key in ("id", "label", "tokens"):
        if key not in payload:
            problems.append(f"theme: missing {key!r}")

    if "id" in payload and not isinstance(payload["id"], str):
        problems.append("theme.id: expected a string")
    if "label" in payload and not isinstance(payload["label"], str):
        problems.append("theme.label: expected a string")

    tokens = payload.get("tokens")
    if not isinstance(tokens, dict):
        problems.append("theme.tokens: expected an object of colour tokens")
        return problems

    problems.extend(
        f"theme.tokens.{name}: unknown token" for name in tokens if name not in TOKEN_NAMES
    )
    for name in TOKEN_NAMES:
        value = tokens.get(name)
        if value is None:
            problems.append(f"theme.tokens.{name}: missing token")
        elif not isinstance(value, str) or not _COLOUR.match(value):
            problems.append(f"theme.tokens.{name}: expected #RRGGBB or #RRGGBBAA, got {value!r}")
    return problems


def load_theme(theme_id: str | None = None, directory: Path | None = None) -> Theme:
    """Load and validate one theme, raising :class:`ThemeError` when it is unusable."""
    identifier = (theme_id or "").strip() or DEFAULT_THEME_ID
    path = theme_path(identifier, directory)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        available = ", ".join(available_theme_ids(directory)) or "none"
        raise ThemeError(f"unknown theme {identifier!r} (available: {available})") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ThemeError(f"cannot read theme {identifier!r}: {exc}") from exc

    problems = validate_theme(payload)
    if problems:
        detail = "; ".join(problems)
        raise ThemeError(f"theme {identifier!r} is invalid: {detail}")

    return Theme(
        id=str(payload["id"]),
        label=str(payload["label"]),
        tokens={str(name): str(value) for name, value in payload["tokens"].items()},
        source=str(path),
    )


def resolve_theme(theme_id: str | None = None, directory: Path | None = None) -> tuple[Theme, str]:
    """Load a theme, falling back to the default and returning why it fell back.

    A legacy id is honoured through :data:`LEGACY_THEME_IDS`, with the notice the
    window, the doctor and ``--dump-theme`` print: the palette is the shipped one, and
    the old name is said out loud instead of disappearing.
    """
    requested = (theme_id or "").strip()
    replacement = LEGACY_THEME_IDS.get(requested)
    if replacement is not None:
        return (
            load_theme(replacement, directory),
            f"theme {requested!r} is the old id of {replacement!r}: painting {replacement}",
        )
    try:
        return load_theme(requested, directory), ""
    except ThemeError as exc:
        fallback = load_theme(DEFAULT_THEME_ID, directory)
        return fallback, str(exc)


def surface_theme(
    app_theme: str | None, surface: str | None = None, directory: Path | None = None
) -> tuple[Theme, str]:
    """Return the theme of one surface, following the application theme when it has none.

    The overlay panel and the toasts can each pick their own theme, because a palette that is
    comfortable in a window is not always readable over a bright scene. An empty surface id is
    not an error: it means "the same as the application", which is the default for both.
    """
    chosen = (surface or "").strip() or (app_theme or "").strip()
    return resolve_theme(chosen, directory)


def save_theme(theme: Theme | dict[str, Any], directory: Path | None = None) -> Path:
    """Validate a theme and write it atomically, by default into the user folder."""
    payload: dict[str, Any]
    if isinstance(theme, Theme):
        payload = {"id": theme.id, "label": theme.label, "tokens": dict(theme.tokens)}
    else:
        payload = dict(theme)

    problems = validate_theme(payload)
    if problems:
        raise ThemeError(f"cannot save this theme: {'; '.join(problems)}")

    base = directory or user_themes_dir()
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{payload['id']}.json"
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def delete_user_theme(theme_id: str) -> bool:
    """Delete an edited theme from the user folder; return whether a file was removed."""
    path = user_themes_dir() / f"{theme_id}.json"
    if not path.is_file():
        return False
    path.unlink()
    return True


def report(theme: Theme) -> str:
    """Render a theme as the plain-text report ``--dump-theme`` prints."""
    lines = [f"id: {theme.id}", f"label: {theme.label}", f"source: {theme.source or 'built in'}"]
    lines.extend(f"{name}: {theme.color(name)}" for name in TOKEN_NAMES)
    return "\n".join(lines) + "\n"


__all__ = [
    "DEFAULT_THEME_ID",
    "LEGACY_THEME_IDS",
    "THEMES_DIR",
    "TOKEN_NAMES",
    "Theme",
    "ThemeError",
    "available_theme_ids",
    "delete_user_theme",
    "load_theme",
    "report",
    "resolve_theme",
    "save_theme",
    "surface_theme",
    "theme_path",
    "user_themes_dir",
    "validate_theme",
]
