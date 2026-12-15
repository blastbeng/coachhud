"""What a memory is, and the narrow interface every backend implements.

A memory is text with a collection name and a content hash: no screenshot, no
frame, no attachment ever enters it. The hash is the identity used for dedupe, so
"remember this" twice costs one row. Backends only store and rank; the rules
(redaction, TTL, eviction, weights) live in :mod:`coachhud.memory.store`, which is
why the local SQLite file and an optional Chroma server behave the same.
"""

from __future__ import annotations

import hashlib
import math
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

SECONDS_PER_DAY = 86_400


class MemoryError(RuntimeError):
    """The memory cannot be used; the message says what to change."""


class MemoryUnavailable(MemoryError):
    """The configured backend is not reachable or not installed."""


def normalise_text(text: str) -> str:
    """Collapse whitespace so two spellings of the same note share one hash."""
    return " ".join(text.split())


def content_hash(text: str) -> str:
    """Return the stable identity of a memory's text."""
    return hashlib.sha256(normalise_text(text).lower().encode("utf-8")).hexdigest()


def pack_vector(vector: Sequence[float]) -> bytes:
    """Serialise an embedding as little-endian float32, the shape sqlite-vec reads."""
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(blob: bytes) -> tuple[float, ...]:
    """Read a float32 blob back into a tuple of floats."""
    count = len(blob) // 4
    return struct.unpack(f"<{count}f", blob[: count * 4])


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    """Return the cosine similarity of two vectors, or 0.0 when one is empty."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def age_label(seconds: float) -> str:
    """Return a short human age for a memory, used in the prompt label."""
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return "just now"
    minutes = seconds / 60
    if minutes < 90:
        return f"{round(minutes)} min ago"
    hours = minutes / 60
    if hours < 36:
        return f"{round(hours)} h ago"
    days = hours / 24
    if days < 60:
        return f"{round(days)} d ago"
    return f"{round(days / 30)} months ago"


@dataclass(frozen=True)
class MemoryEntry:
    """One stored note, as the UI, the export and the prompt see it."""

    id: str
    collection: str
    text: str
    meta: Mapping[str, Any] = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0
    digest: str = ""

    def line(self, now: float) -> str:
        """Return one printable line with the age, for the prompt block."""
        return f"- [{age_label(now - self.updated_at)}] {self.text}"


@dataclass(frozen=True)
class MemoryRecord(MemoryEntry):
    """A memory plus the embedding and dimension the backend stores."""

    embedding: tuple[float, ...] = ()


@dataclass(frozen=True)
class MemoryHit:
    """A recalled memory with its similarity and the collection weight applied."""

    entry: MemoryEntry
    score: float
    weight: float = 1.0

    def line(self, now: float) -> str:
        """Return one printable line, labelled with its collection and age."""
        age = age_label(now - self.entry.updated_at)
        return f"- [{self.entry.collection}, {age}] {self.entry.text}"


@runtime_checkable
class MemoryBackend(Protocol):
    """Storage only: put, find, rank, delete. No policy, no prompt text."""

    name: str

    def upsert(self, record: MemoryRecord) -> MemoryEntry:
        """Store a record, replacing an existing one with the same id."""

    def find(self, collection: str, digest: str) -> MemoryEntry | None:
        """Return the entry with this hash in this collection, if any."""

    def touch(self, memory_id: str, updated_at: float) -> MemoryEntry | None:
        """Refresh the timestamp of one entry, keeping its text and embedding."""

    def search(
        self,
        collections: Sequence[str],
        vector: Sequence[float],
        k: int,
    ) -> list[tuple[MemoryEntry, float]]:
        """Return the ``k`` closest entries with their cosine similarity."""

    def records(
        self, collections: Sequence[str] | None = None, *, limit: int = 500
    ) -> list[MemoryEntry]:
        """Return entries newest first, for the browser and the export."""

    def delete(self, memory_id: str) -> bool:
        """Delete one entry; return True when it existed."""

    def delete_all(self, collections: Sequence[str] | None = None) -> int:
        """Delete every entry, or every entry in ``collections``; return the count."""

    def expire(self, before: float, collections: Sequence[str] | None = None) -> int:
        """Delete entries not updated since ``before``; return the count."""

    def older_than(self, before: float, collections: Sequence[str] | None = None) -> int:
        """Count the entries ``expire`` would remove, without removing them."""

    def count(self, collection: str | None = None) -> int:
        """Return the number of stored entries."""

    def evict(self, collection: str, keep: int) -> int:
        """Drop the oldest entries above ``keep`` in one collection; return the count."""

    def size_bytes(self) -> int:
        """Return the storage footprint, as a rough number for the UI."""

    def close(self) -> None:
        """Release the connection or the HTTP client."""


def render_hits(hits: Sequence[MemoryHit], now: float) -> str:
    """Render recalled memories as the lines the prompt block carries."""
    return "\n".join(hit.line(now) for hit in hits)


__all__ = [
    "MemoryBackend",
    "MemoryEntry",
    "MemoryError",
    "MemoryHit",
    "MemoryRecord",
    "MemoryUnavailable",
    "age_label",
    "content_hash",
    "cosine",
    "normalise_text",
    "pack_vector",
    "render_hits",
    "unpack_vector",
]
