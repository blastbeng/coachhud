"""Moving the configuration in and out of the application: export, import, reset.

The window needs three recovery paths that the command line already had in spirit
(``--dump-config``, ``--config``, ``--safe-mode``):

* **export** writes the current configuration to a file the user chose, and it is
  not a move: the file the application keeps using is untouched, so an export can
  never leave the app pointing somewhere else;
* **import** reads a file, validates it exactly like a startup would (schema
  version, migration, unknown keys, the active profile) and returns a configuration
  object; it never writes anything itself, so the caller decides whether to keep it;
* **reset** builds the factory configuration back, because hunting for the TOML
  file is not a recovery path a user should need.

A fourth function, :func:`change_summary`, answers "what changed" with dotted key
paths only. It is what the import confirmation and the status line show, and it
deliberately names keys rather than values: a value can be a token or a path, and a
confirmation dialog is not the place to print either twice.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from coachhud.config.model import Config, ConfigError, load
from coachhud.config.schema import defaults

#: Keys that record a decision the user already made rather than a preference, so a
#: reset keeps them: acknowledging the fair-play notice and finishing the walkthrough
#: are consents, and asking for them again would be a different product behaviour.
CONSENT_KEYS: tuple[str, ...] = ("app.onboarded", "app.fair_play_ack")

#: How many changed keys a summary names before it stops listing and says so.
SUMMARY_LIMIT = 8

#: Appended to a summary that had more changes than :data:`SUMMARY_LIMIT`.
SUMMARY_MORE = "…"


def _flatten(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Return ``{"a.b.c": value}`` for every leaf of a configuration tree."""
    flat: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten(value, path))
        else:
            flat[path] = value
    return flat


def change_summary(before: Config, after: Config) -> tuple[str, ...]:
    """Return the dotted paths whose value differs between two configurations."""
    old = _flatten(before.to_dict())
    new = _flatten(after.to_dict())
    missing = object()
    return tuple(
        path
        for path in sorted(set(old) | set(new))
        if old.get(path, missing) != new.get(path, missing)
    )


def summarise(paths: tuple[str, ...], limit: int = SUMMARY_LIMIT) -> str:
    """Render changed key paths as one plain line, never as a formatted fragment."""
    if not paths:
        return ""
    shown = list(paths[:limit])
    if len(paths) > limit:
        shown.append(SUMMARY_MORE)
    return ", ".join(shown)


def _write_atomic(text: str, target: Path) -> Path:
    """Write ``text`` to ``target`` through a temporary file in the same folder."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle_fd, temp_name = tempfile.mkstemp(prefix=".export-", suffix=".toml", dir=target.parent)
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return target


def export_to(config: Config, path: str | Path) -> Path:
    """Write the configuration to ``path`` and return it.

    The function is read-only towards the configuration itself: no source path is
    changed, no mtime is touched, so exporting and then saving still saves where the
    application was already saving. Raises :class:`ConfigError` when the
    configuration is not valid, because exporting a file the app would refuse to
    load is a trap.
    """
    target = Path(path).expanduser()
    return _write_atomic(config.to_toml(), target)


def import_from(path: str | Path, *, profile: str | None = None) -> Config:
    """Load a configuration file from ``path`` without writing anything.

    The file goes through the same path a startup goes through — TOML parse,
    migration, merge with the defaults, validation — so an import can fail for the
    same reasons the app would and never half-applies. Raises
    :class:`coachhud.config.ConfigError` with every problem, not the first one.
    """
    source = Path(path).expanduser()
    if not source.is_file():
        raise ConfigError(f"{source}: no such configuration file")
    return load(source, profile=profile, require_exists=True)


def reset_from(current: Config | None = None, *, path: str | Path | None = None) -> Config:
    """Return the factory configuration, keeping the consents the user already gave.

    ``app.onboarded`` and ``app.fair_play_ack`` survive a reset because they are not
    settings: they say the notice was shown and accepted. Everything else — provider,
    target window, tool switches, theme, voice — goes back to the shipped default.
    The returned object carries ``path`` as its source so the caller can save it over
    the file the application is really using.
    """
    fresh = Config(defaults(), None, None)
    for dotted in CONSENT_KEYS:
        if current is not None:
            fresh.set(dotted, current.get(dotted, fresh.get(dotted)))
    if path is not None:
        fresh.source_path = Path(path).expanduser()
    elif current is not None:
        fresh.source_path = current.source_path
    fresh.require_valid()
    return fresh


__all__ = [
    "CONSENT_KEYS",
    "SUMMARY_LIMIT",
    "SUMMARY_MORE",
    "change_summary",
    "export_to",
    "import_from",
    "reset_from",
    "summarise",
]
