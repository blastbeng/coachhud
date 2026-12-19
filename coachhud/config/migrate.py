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


def _v3_to_v4(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 4 = the default theme id is ``coachhud-dark``, the only dark set shipped.

    Until 1.19 two dark themes shipped: ``visual-studio-dark`` (the original Visual Studio
    blue palette) and ``coachhud-dark`` (a second, teal one). The blueprint names one
    default with one palette, so the blue token set is now ``coachhud-dark`` itself and the
    old id is no longer a theme file. A configuration that still names it — in the window,
    in the overlay or in the toasts — is rewritten here, so the app opens on a palette that
    exists rather than on a fallback warning.
    """
    legacy = {"visual-studio-dark": "coachhud-dark"}
    app = raw.get("app")
    if isinstance(app, dict):
        theme = app.get("theme")
        if isinstance(theme, str) and theme in legacy:
            app["theme"] = legacy[theme]
    delivery = raw.get("delivery")
    if isinstance(delivery, dict):
        for key in ("panel_theme", "toast_theme"):
            theme = delivery.get(key)
            if isinstance(theme, str) and theme in legacy:
                delivery[key] = legacy[theme]
    return raw


def _v4_to_v5(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 5 = the recalled game collection is ``game``, not ``profile``.

    Until 1.26 the recalled collections named the active profile's notes ``profile``,
    which is the legacy ``profile:<name>`` key: the blueprint allows one naming only —
    ``global``, ``game:<profile-id>`` and ``session``. The alias is still accepted when a
    file, an export or a script names it, and it resolves to the game collection, but it
    is never written again; this migration rewrites the stored value so a dump has one
    spelling.
    """
    memory = raw.get("memory")
    if not isinstance(memory, dict):
        return raw
    collections = memory.get("collections")
    if isinstance(collections, list):
        memory["collections"] = [
            "game" if str(name).strip() == "profile" else name for name in collections
        ]
    weights = memory.get("weights")
    if isinstance(weights, list):
        rewritten: list[str] = []
        for entry in weights:
            name, separator, value = str(entry).partition("=")
            if separator and name.strip() == "profile":
                rewritten.append(f"game={value}")
            else:
                rewritten.append(str(entry))
        memory["weights"] = rewritten
    return raw


def _v5_to_v6(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 6 = the coach is armed by default, and a factory file says so.

    Continuous coaching is the product: attaching a window arms it, on every profile and
    with every provider family, and only the player — or a typed automatic pause — may
    stop it. The keys were introduced with the opposite factory defaults, so every
    configuration written by those releases carries them whether or not the user ever
    touched a control, and the effect is not cosmetic: ``continuous_enabled = false``
    starts nothing at all, ``continuous_max_asks = 20`` ends the loop after twenty
    advisories (``stopped after 20 advice``), ``continuous_interval_s = 30`` looks at the
    window seven times slower than the shipped cadence, and
    ``continuous_stop_on_error = true`` turns one unreachable provider into a dead coach
    instead of the typed pause that backs off and resumes alone.

    Only a value still equal to the old factory default is rewritten, the same rule the
    TTL migration uses: a cadence the user chose is kept untouched. A deliberate pause is
    stored in ``triggers.paused_profiles`` and is not consulted here, so resuming an
    upgraded file never overrides a pause the player actually made — and the result is
    visible by construction, because the coaching indicator is always on screen.
    """
    triggers = raw.get("triggers")
    if not isinstance(triggers, dict):
        return raw
    if triggers.get("continuous_enabled") is False:
        triggers["continuous_enabled"] = True
    if triggers.get("continuous_interval_s") == 30:
        triggers["continuous_interval_s"] = 4
    if triggers.get("continuous_max_asks") == 20:
        triggers["continuous_max_asks"] = 0
    if triggers.get("continuous_stop_on_error") is True:
        triggers["continuous_stop_on_error"] = False
    return raw


def _v6_to_v7(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 7 = the coaching keys live under ``coach``, learning under ``coach.learning``.

    The brief names ``coach.enabled``, ``coach.session_persist`` and ``coach.learning.*``;
    the tree had ``[triggers]`` for the loop and a flat ``[learning]`` table. The keys moved
    and two of them were renamed, so a file written by an older release is rewritten here:
    every value the player chose is carried over untouched, and only the table names and the
    four ``continuous_*`` prefixes change. Nothing is dropped — a key the new schema does not
    know would fail validation as ``unknown setting``, which is a broken file, not a
    migration.
    """
    coach = raw.get("coach")
    if not isinstance(coach, dict):
        coach = raw.pop("triggers", {})
        if not isinstance(coach, dict):
            coach = {}
    renames = {
        "continuous_enabled": "enabled",
        "continuous_interval_s": "tick_interval_s",
        "continuous_max_asks": "max_asks",
        "continuous_stop_on_error": "stop_on_error",
    }
    for old, new in renames.items():
        if old in coach:
            coach[new] = coach.pop(old)

    learning = raw.pop("learning", None)
    if not isinstance(learning, dict):
        learning = {}
    # `session_persist` was never part of what the coach learned; it is a switch on the
    # session itself, which is why it moves up one level instead of staying in the table.
    persist = learning.pop("session_persist", None)
    if persist is not None:
        coach.setdefault("session_persist", persist)
    table = coach.get("learning")
    if not isinstance(table, dict):
        table = {}
    table.update(learning)
    if table:
        coach["learning"] = table
    raw["coach"] = coach
    return raw


def _v7_to_v8(raw: dict[str, Any]) -> dict[str, Any]:
    """Version 8 = no ``capture.client_area_only``.

    Capture reads the client area of the attached window by design — it is what every
    capture page, the limitations page and the fair-play boundary promise — so the
    setting could never be honoured: it was stored, shown in the window and read by
    nothing. Removing the key is the honest fix, and dropping it here keeps a
    configuration written by an older release loading instead of failing as "unknown
    setting".
    """
    capture = raw.get("capture")
    if isinstance(capture, dict):
        capture.pop("client_area_only", None)
    return raw


MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {
    0: _v0_to_v1,
    1: _v1_to_v2,
    2: _v2_to_v3,
    3: _v3_to_v4,
    4: _v4_to_v5,
    5: _v5_to_v6,
    6: _v6_to_v7,
    7: _v7_to_v8,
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
