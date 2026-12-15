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


def _v1_to_v2(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 2 = a 30-day TTL by default.

    Until 1.14 the default was ``memory.ttl_days = 0``, meaning "keep forever", and every
    configuration written by those releases carries that value whether or not the user ever
    touched it. Silently switching to 30 would delete an existing user's old summaries on
    the first write, so the migration sets the new default together with
    ``memory.ttl_confirmed = false``: nothing is dropped, the count is reported by
    ``--doctor`` and in the memory settings, and the deletion happens once the user
    accepts the limit. A configuration that already had a finite TTL needs no ceremony.
    """
    memory = raw.get("memory")
    if not isinstance(memory, dict):
        return raw
    days = memory.get("ttl_days", 0)
    finite = isinstance(days, int) and not isinstance(days, bool) and days > 0
    if not finite:
        memory["ttl_days"] = 30
    memory.setdefault("ttl_confirmed", finite)
    return raw


def _v2_to_v3(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 3 = no ``delivery.panel_click_through``.

    The overlay is click-through by design — it is a drawing surface that must never
    take a click away from the game — so the setting could never be honoured: it was
    stored, shown in the window and read by nothing. Removing the key is the honest
    fix, and dropping it here keeps a configuration written by an older release
    loading instead of failing as "unknown setting".
    """
    delivery = raw.get("delivery")
    if isinstance(delivery, dict):
        delivery.pop("panel_click_through", None)
    return raw


MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {
    0: _v0_to_v1,
    1: _v1_to_v2,
    2: _v2_to_v3,
}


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
