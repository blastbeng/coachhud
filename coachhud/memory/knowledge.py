"""One place that carries a game's knowledge when its profile id changes.

The game namespace is the profile id, so a rename is a new namespace: without this move
the lessons the player taught and the memory of the game stay under the old key and are
never read again — the exact failure the ``game:<id>`` namespace was meant to remove.

Both stores are opened independently and a failing one only leaves a log line behind: a
rename never fails because memory is off, needs setup or cannot open, and the profile
itself is already renamed by the time this runs. That is why there is one function here
instead of a copy in the window and another in the CLI: a rename has one route.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from coachhud.config.model import Config
from coachhud.memory.base import MemoryError
from coachhud.memory.facts import FactStore
from coachhud.memory.store import MemoryStore

log = logging.getLogger(__name__)

#: How a caller injects the store it already holds (the window reuses one; the CLI builds one).
StoreFactory = Callable[[], MemoryStore]


def move_game(
    config: Config, old: str, new: str, *, store_factory: StoreFactory | None = None
) -> int:
    """Move the memory and the learned facts of ``old`` to ``new``; return the count moved.

    ``store_factory`` exists so the window can pass the store it is already using instead
    of opening a second handle on the same database. A store that cannot open is logged
    and skipped, never raised: the rename itself has already happened and reporting an
    error here would suggest it did not.
    """
    moved = 0
    factory: StoreFactory = store_factory or (lambda: MemoryStore(config))
    try:
        store = factory()
        try:
            moved += store.move_game(old, new)
        finally:
            store.close()
    except (MemoryError, OSError) as exc:
        log.info("the memory of %r was not moved to %r: %s", old, new, exc)
    try:
        facts = FactStore(config)
        try:
            moved += facts.move_game(old, new)
        finally:
            facts.close()
    except (OSError, ValueError) as exc:
        log.info("the facts of %r were not moved to %r: %s", old, new, exc)
    if moved:
        log.info("%d entries of %r now live under %r", moved, old, new)
    return moved


__all__ = ["StoreFactory", "move_game"]
