"""The memory policy: redaction, dedupe, TTL, eviction, weights, export.

One object the pipeline, the CLI and the UI share. It owns every rule the
backends do not: text is redacted before it is written, a repetition refreshes the
existing row instead of adding a second one, a collection never grows past
``memory.max_entries``, and recalled memories are merged across collections with
their weights. Nothing here ever stores a screenshot.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coachhud.config import Config, memory_db_path
from coachhud.memory.base import (
    MemoryBackend,
    MemoryEntry,
    MemoryError,
    MemoryHit,
    MemoryRecord,
    content_hash,
    normalise_text,
    render_hits,
)
from coachhud.memory.chroma_backend import ChromaMemory
from coachhud.memory.embeddings import Embedder, build_embedder
from coachhud.memory.sqlite_backend import SQLiteMemory
from coachhud.security.redaction import redact, redact_value

EXPORT_VERSION = 1
#: The legacy alias an older release used for the active game's collection. It is still
#: read — a configuration or an export written by that release keeps working — and it is
#: never written again: the collection named after the profile is ``game:<id>``.
PROFILE_ALIAS = "profile"
SESSION_ALIAS = "session"
GAME_ALIAS = "game"

log = logging.getLogger(__name__)

#: A lesson is one of the entries in the game collection, so the scan behind
#: :meth:`MemoryStore.teachings` reads a few times the requested count and filters.
TEACHING_SCAN_FACTOR = 4

#: One id per process: the coach's memory of "this sitting" is the run of the app that
#: produced it, so the ask, the memory page and the teaching control all agree on it.
PROCESS_SESSION_ID = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def memory_enabled(config: Config) -> bool:
    """Return True when this request may read and write memory."""
    return bool(config.get("memory.enabled", False))


def slug_of(value: str) -> str:
    """Return a stable collection fragment for a game or profile name."""
    cleaned = "".join(char if char.isalnum() else "-" for char in str(value or "").lower())
    return "-".join(part for part in cleaned.split("-") if part) or "unknown"


def game_id_of(profile: str) -> str:
    """Return the id a game's knowledge is keyed by: the profile's own key.

    The game's *name* is a label the player edits ("this is Path of Exile 2"), so it
    cannot be the namespace: two profiles of one title would share every fact, and
    renaming the label would orphan them. The profile key is unique, validated and
    stable, which is what the ``game:<profile-id>`` naming asks for.
    """
    return slug_of(profile)


def resolve_collection(name: str, profile: str, game: str | None = None) -> str:
    """Expand the ``game`` and legacy ``profile`` aliases to this game's collection."""
    cleaned = str(name or "").strip()
    if not cleaned or cleaned in {PROFILE_ALIAS, GAME_ALIAS}:
        return f"{GAME_ALIAS}:{game or game_id_of(profile)}"
    return cleaned


def parse_weights(entries: Sequence[str]) -> dict[str, float]:
    """Read ``name=weight`` pairs, ignoring malformed ones and clamping at zero."""
    weights: dict[str, float] = {}
    for entry in entries:
        name, separator, value = str(entry).partition("=")
        if not separator or not name.strip():
            continue
        try:
            weight = float(value)
        except ValueError:
            continue
        weights[name.strip()] = max(0.0, weight)
    return weights


def build_backend(config: Config, *, path: str | Path | None = None) -> MemoryBackend:
    """Return the backend ``memory.backend`` asks for."""
    backend = str(config.get("memory.backend", "sqlite") or "sqlite")
    if backend == "chroma":
        url = str(config.get("memory.chroma_url", "") or "").strip()
        if not url:
            env_name = str(config.get("memory.chroma_url_env", "COACH_CHROMA_URL") or "")
            url = os.environ.get(env_name, "") if env_name else ""
        return ChromaMemory(url)
    configured = str(config.get("memory.db_path", "") or "").strip()
    target = (
        Path(path)
        if path is not None
        else (Path(configured).expanduser() if configured else memory_db_path())
    )
    return SQLiteMemory(target)


@dataclass(frozen=True)
class MemoryStats:
    """A printable snapshot of the store, for the doctor and the UI."""

    backend: str
    embedder: str
    entries: int
    collections: tuple[str, ...]
    size_bytes: int

    def describe(self) -> str:
        size = f"{self.size_bytes / 1024:.1f} KB" if self.size_bytes else "remote"
        return (
            f"backend {self.backend}, {self.entries} entries in "
            f"{', '.join(self.collections) or 'no collection'}, {size}; {self.embedder}"
        )


class MemoryStore:
    """Remember, recall and forget text, with the rules applied in one place."""

    def __init__(
        self,
        config: Config,
        *,
        backend: MemoryBackend | None = None,
        embedder: Embedder | None = None,
        clock=time.time,
        game: str | None = None,
        session_id: str | None = None,
    ) -> None:
        self.config = config.effective()
        self.backend = backend if backend is not None else build_backend(self.config)
        self.embedder = embedder if embedder is not None else build_embedder(self.config)
        self._clock = clock
        self._game = game
        self._session_id = session_id or PROCESS_SESSION_ID
        self._adopted = False
        if memory_enabled(self.config):
            self.adopt_legacy()

    @classmethod
    def from_config(cls, config: Config, **kwargs: Any) -> MemoryStore:
        """Build a store from the effective configuration."""
        return cls(config, **kwargs)

    # ------------------------------------------------------------------ shape
    def now(self) -> float:
        return float(self._clock())

    def profile(self) -> str:
        return self.config.active_profile

    def default_collection(self) -> str:
        """Return the collection an explicit write goes to when no collection is named."""
        return self.game_collection()

    def session_id(self) -> str:
        """Return the id of this sitting, shared by every component of the process."""
        return self._session_id

    def session_collection(self) -> str:
        """Return the collection the coach's own advice for this sitting goes to.

        A session is one run of the app: what the coach advised twenty minutes ago in
        this game is worth more than what it advised last week, and it disappears from
        the recall once the app is restarted instead of piling up forever.
        """
        return f"{SESSION_ALIAS}:{self.profile()}:{self.session_id()}"

    def game_name(self) -> str:
        """Return the game this store is coaching, or the profile name when none is set."""
        if self._game:
            return str(self._game)
        return str(self.config.profile().get("game", "") or "") or self.profile()

    def game_id(self) -> str:
        """Return the id of this game's memory: the profile key, never its name."""
        return game_id_of(self.profile())

    def game_collection(self) -> str:
        """Return the collection where the player's lessons for this game live."""
        return f"{GAME_ALIAS}:{self.game_id()}"

    def legacy_collections(self) -> list[str]:
        """Return the collections an older release kept this profile's knowledge in.

        Before 1.26 the game collection was keyed by the game's *name*
        (``game:<game-name>``) and before that by ``profile:<name>``. Both are read once
        by :meth:`adopt_legacy` and never written again.
        """
        current = self.game_collection()
        candidates = [
            f"{PROFILE_ALIAS}:{self.profile()}",
            f"{GAME_ALIAS}:{slug_of(self.game_name())}",
        ]
        return [name for name in dict.fromkeys(candidates) if name != current]

    def adopt_legacy(self) -> int:
        """Move what an older release stored under another name into this game's collection.

        The move is a copy of the text, its metadata and its timestamps followed by the
        deletion of the old key, so it is safe to interrupt: nothing is ever stored
        twice (dedupe keeps the second copy out) and the old collection is gone
        afterwards. One line goes to the log, because a namespace that changes silently
        is exactly the kind of thing the user has to be able to read.
        """
        if self._adopted:
            return 0
        self._adopted = True
        moved = 0
        for source in self.legacy_collections():
            try:
                entries = self.backend.records([source], limit=100_000)
                target = self.game_collection()
                for entry in entries:
                    if self.backend.find(target, entry.digest) is None:
                        self.backend.upsert(
                            MemoryRecord(
                                id=uuid.uuid4().hex,
                                collection=target,
                                text=entry.text,
                                meta=dict(entry.meta),
                                created_at=entry.created_at,
                                updated_at=entry.updated_at,
                                digest=entry.digest,
                                embedding=tuple(getattr(entry, "embedding", ()) or ()),
                            )
                        )
                        moved += 1
                if entries:
                    self.backend.delete_all([source])
                    log.info(
                        "memory: %s moved to %s (%d entries); the old key is never written again",
                        source,
                        target,
                        len(entries),
                    )
            except MemoryError as exc:
                # A backend that refuses the move leaves the old rows readable under their
                # old name; the app keeps working and the log says why.
                log.warning(
                    "memory: %s could not be moved to %s: %s", source, self.game_collection(), exc
                )
        return moved

    def move_game(self, old_id: str, new_id: str) -> int:
        """Move a game's memory to another id, so a profile rename keeps its knowledge.

        Renaming a profile moves its configuration key, which is the game id: without
        this the lessons would stay under the old key forever.
        """
        source = f"{GAME_ALIAS}:{slug_of(old_id)}"
        target = f"{GAME_ALIAS}:{slug_of(new_id)}"
        if source == target:
            return 0
        moved = 0
        for entry in self.backend.records([source], limit=100_000):
            if self.backend.find(target, entry.digest) is None:
                self.backend.upsert(
                    MemoryRecord(
                        id=uuid.uuid4().hex,
                        collection=target,
                        text=entry.text,
                        meta=dict(entry.meta),
                        created_at=entry.created_at,
                        updated_at=entry.updated_at,
                        digest=entry.digest,
                        embedding=tuple(getattr(entry, "embedding", ()) or ()),
                    )
                )
                moved += 1
        self.backend.delete_all([source])
        if moved:
            log.info("memory: %s moved to %s (%d entries)", source, target, moved)
        return moved

    def collections(self) -> list[str]:
        """Return the recalled collections, aliases resolved.

        The session and the game come first and are never optional: they are the
        coach's memory of *this* sitting and of *this* game, which is the whole point
        of learning from a session. ``memory.collections`` still decides the extra
        collections (``global``, ``profile``) that are read alongside them.
        """
        names = [str(name) for name in (self.config.get("memory.collections") or [])]
        resolved = [
            resolve_collection(name, self.profile(), self.game_id())
            for name in names
            if str(name).strip()
        ]
        intrinsic = [self.session_collection(), self.game_collection()]
        if not resolved:
            resolved = ["global", self.game_collection()]
        merged = intrinsic + [name for name in resolved if name not in intrinsic]
        seen: list[str] = []
        for name in merged:
            if name not in seen:
                seen.append(name)
        return seen

    def weights(self) -> dict[str, float]:
        """Return per-collection weights with the aliases expanded."""
        raw = parse_weights([str(item) for item in (self.config.get("memory.weights") or [])])
        return {
            resolve_collection(name, self.profile(), self.game_id()): weight
            for name, weight in raw.items()
        }

    def unresolve(self, collection: str) -> str:
        """Turn the active game's collection back into the ``game`` alias for the config."""
        if collection == self.game_collection():
            return GAME_ALIAS
        return collection

    def resolve(self, name: str) -> str:
        """Expand one collection name against this store's profile, game and sitting."""
        if str(name or "").strip() == SESSION_ALIAS:
            return self.session_collection()
        return resolve_collection(name, self.profile(), self.game_id())

    # ------------------------------------------------------------------ writes
    def remember(
        self,
        text: str,
        *,
        collection: str | None = None,
        meta: Mapping[str, Any] | None = None,
    ) -> MemoryEntry:
        """Store one note, redacted, deduplicated and capped; return the stored entry."""
        cleaned = redact(normalise_text(text))
        if not cleaned:
            raise MemoryError("nothing to remember: the text is empty")
        where = self.resolve(collection or self.default_collection())
        digest = content_hash(cleaned)
        now = self.now()
        if bool(self.config.get("memory.dedupe", True)):
            existing = self.backend.find(where, digest)
            if existing is not None:
                touched = self.backend.touch(existing.id, now)
                return touched or existing
        cleaned_meta = redact_value({str(key): value for key, value in dict(meta or {}).items()})
        vector = self.embedder.embed([cleaned])[0]
        record = MemoryRecord(
            id=uuid.uuid4().hex,
            collection=where,
            text=cleaned,
            meta=cleaned_meta if isinstance(cleaned_meta, dict) else {},
            created_at=now,
            updated_at=now,
            digest=digest,
            embedding=tuple(vector),
        )
        entry = self.backend.upsert(record)
        self._enforce_caps(where, now)
        return entry

    def remember_teaching(self, text: str) -> MemoryEntry:
        """Store a fact the player taught the coach, for this game and every session.

        This is the answer to "those four minions are mine, stop telling me to kill
        them": a lesson is written by the player, it lives in the game's collection so
        it survives restarts, and it is injected on every ask instead of waiting to be
        similar enough to a query.
        """
        cleaned = normalise_text(text)
        if not cleaned:
            raise MemoryError("nothing to learn: the note is empty")
        game = self.game_name()
        return self.remember(
            f"The player told you, about {game}: {cleaned}",
            collection=self.game_collection(),
            meta={"kind": "teaching", "game": game},
        )

    def teachings(self, limit: int = 8) -> list[MemoryHit]:
        """Return the newest lessons for this game, as hits the renderer understands.

        They bypass the similarity floor on purpose: a lesson is ground truth about the
        game, not something to be matched against the current question. The game
        collection also holds ordinary notes — everything an explicit write lands in
        when the caller names no collection — so only the entries the player actually
        taught are returned here; the rest is recalled by similarity like any memory.
        """
        entries = self.backend.records(
            [self.game_collection()], limit=max(1, int(limit)) * TEACHING_SCAN_FACTOR
        )
        lessons = [entry for entry in entries if str(entry.meta.get("kind", "")) == "teaching"]
        return [
            MemoryHit(entry=entry, score=1.0, weight=1.0) for entry in lessons[: max(1, int(limit))]
        ]

    def ttl_days(self) -> int:
        """Return the configured lifetime in days; 0 means keep forever."""
        return max(0, int(self.config.get("memory.ttl_days", 0) or 0))

    def ttl_confirmed(self) -> bool:
        """Return whether the lifetime may be applied to what is already stored.

        An upgraded configuration starts unconfirmed, because switching the old "keep
        forever" default to 30 days would delete the user's summaries behind their back.
        While it is unconfirmed nothing expires: the count is reported instead.
        """
        return bool(self.config.get("memory.ttl_confirmed", True))

    def pending_expiry(self) -> int:
        """Return how many entries the TTL would remove right now, without removing them."""
        days = self.ttl_days()
        if days <= 0:
            return 0
        return self.backend.older_than(self.now() - days * 86_400, self.collections())

    def apply_expiry(self) -> int:
        """Expire what the TTL covers now and return the count; called on confirmation."""
        days = self.ttl_days()
        if days <= 0:
            return 0
        return self.backend.expire(self.now() - days * 86_400, self.collections())

    def _enforce_caps(self, collection: str, now: float) -> None:
        days = self.ttl_days()
        if days > 0 and self.ttl_confirmed():
            self.backend.expire(now - days * 86_400, [collection])
        limit = max(10, int(self.config.get("memory.max_entries", 5000)))
        if self.backend.count(collection) > limit:
            self.backend.evict(collection, limit)

    # ----------------------------------------------------------------- reading
    def recall(
        self,
        query: str,
        *,
        k: int | None = None,
        collections: Sequence[str] | None = None,
        min_similarity: float | None = None,
    ) -> list[MemoryHit]:
        """Return the closest memories across the selected collections, weighted."""
        cleaned = normalise_text(query)
        if not cleaned:
            return []
        top_k = max(1, int(k if k is not None else self.config.get("memory.top_k", 5)))
        floor = float(
            min_similarity
            if min_similarity is not None
            else self.config.get("memory.min_similarity", 0.2)
        )
        names = [self.resolve(name) for name in collections] if collections else self.collections()
        weights = self.weights()
        vector = self.embedder.embed([cleaned])[0]
        raw = self.backend.search(names, vector, max(top_k * 3, top_k))
        best: dict[str, MemoryHit] = {}
        for entry, score in raw:
            if score < floor:
                continue
            weight = weights.get(entry.collection, 1.0)
            if weight <= 0:
                continue
            key = entry.digest or entry.id
            candidate = MemoryHit(entry=entry, score=score * weight, weight=weight)
            if key not in best or candidate.score > best[key].score:
                best[key] = candidate
        ordered = sorted(best.values(), key=lambda hit: hit.score, reverse=True)
        return ordered[:top_k]

    def render(self, hits: Sequence[MemoryHit]) -> str:
        """Return the block the prompt receives, labelled with collection and age."""
        return render_hits(hits, self.now())

    def entries(self, collection: str | None = None, *, limit: int = 200) -> list[MemoryEntry]:
        """Return stored entries newest first, for the browser."""
        names = [resolve_collection(collection, self.profile())] if collection else None
        return self.backend.records(names, limit=limit)

    def count(self, collection: str | None = None) -> int:
        names = resolve_collection(collection, self.profile()) if collection else None
        return self.backend.count(names)

    # ------------------------------------------------------------------ removal
    def forget(self, memory_id: str | None = None, *, collection: str | None = None) -> int:
        """Delete one entry, one collection or everything; return the count removed."""
        if memory_id:
            return 1 if self.backend.delete(memory_id) else 0
        names = [resolve_collection(collection, self.profile())] if collection else None
        return self.backend.delete_all(names)

    # ----------------------------------------------------------------- transfer
    def export(self) -> dict[str, Any]:
        """Return a JSON-ready copy: text, metadata and timestamps, never vectors."""
        entries = self.backend.records(None, limit=100_000)
        return {
            "version": EXPORT_VERSION,
            "exported_at": self.now(),
            "entries": [
                {
                    "collection": entry.collection,
                    "text": entry.text,
                    "meta": dict(entry.meta),
                    "created_at": entry.created_at,
                    "updated_at": entry.updated_at,
                    "digest": entry.digest,
                }
                for entry in entries
            ],
        }

    def import_(self, payload: Mapping[str, Any] | Sequence[Any]) -> tuple[int, int]:
        """Merge an export back in; return (imported, skipped)."""
        raw_entries = payload.get("entries") if isinstance(payload, Mapping) else payload
        if not isinstance(raw_entries, (list, tuple)):
            raise MemoryError("the import file has no 'entries' list")
        imported = 0
        skipped = 0
        for item in raw_entries:
            if not isinstance(item, Mapping):
                skipped += 1
                continue
            text = str(item.get("text") or "")
            if not text.strip():
                skipped += 1
                continue
            collection = str(item.get("collection") or self.default_collection())
            digest = content_hash(redact(normalise_text(text)))
            duplicate = (
                self.backend.find(collection, digest)
                if bool(self.config.get("memory.dedupe", True))
                else None
            )
            self.remember(
                text,
                collection=collection,
                meta=item.get("meta") if isinstance(item.get("meta"), Mapping) else None,
            )
            if duplicate is not None:
                skipped += 1
            else:
                imported += 1
        return imported, skipped

    # -------------------------------------------------------------------- stats
    def stats(self) -> MemoryStats:
        """Return a printable snapshot without writing anything."""
        return MemoryStats(
            backend=self.backend.name,
            embedder=self.embedder.identify(),
            entries=self.backend.count(None),
            collections=tuple(self.collections()),
            size_bytes=self.backend.size_bytes(),
        )

    def close(self) -> None:
        self.backend.close()


__all__ = [
    "EXPORT_VERSION",
    "GAME_ALIAS",
    "PROCESS_SESSION_ID",
    "PROFILE_ALIAS",
    "SESSION_ALIAS",
    "MemoryStats",
    "MemoryStore",
    "build_backend",
    "game_id_of",
    "memory_enabled",
    "parse_weights",
    "resolve_collection",
    "slug_of",
]
