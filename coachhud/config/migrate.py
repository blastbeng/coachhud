"""Schema migrations for ``config.toml``.

A configuration written by an older release is upgraded step by step until it
matches :data:`coachhud.config.schema.SCHEMA_VERSION`. A configuration written by
a *newer* release is refused with a clear message instead of being mangled: the
user must upgrade the app, not downgrade the file.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from coachhud.config.schema import SCHEMA_VERSION


class MigrationError(ValueError):
    """Raised when a configuration cannot be brought to the current schema."""


def _v0_to_v1(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 0 = a file without ``schema_version``.

    Nothing had to be renamed yet; the merge with the defaults fills anything the
    older file never wrote. The step exists so the chain is explicit and testable.
    """
    raw.pop("schema_version", None)
    return raw


MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {0: _v0_to_v1}


def migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Return ``raw`` upgraded to the current schema version."""
    version = raw.get("schema_version", 0)
    if isinstance(version, bool) or not isinstance(version, int):
        raise MigrationError(f"schema_version must be an integer, got {version!r}")

    if version > SCHEMA_VERSION:
        raise MigrationError(
            f"this configuration uses schema_version {version}, but this build understands "
            f"up to {SCHEMA_VERSION}: upgrade CoachHUD instead of downgrading the file"
        )

    data = dict(raw)
    while version < SCHEMA_VERSION:
        migration = MIGRATIONS.get(version)
        if migration is None:
            raise MigrationError(
                f"no migration path from schema_version {version} to {version + 1}"
            )
        data = migration(data)
        version += 1
        data["schema_version"] = version
    return data


__all__ = ["MIGRATIONS", "MigrationError", "migrate"]
