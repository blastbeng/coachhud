"""Local-first shared memory: text only, never screenshots.

The package is split so each part can be tested alone: :mod:`base` defines an
entry and the backend interface, :mod:`sqlite_backend` is the default local store,
:mod:`chroma_backend` the optional shared one, :mod:`embeddings` the deterministic
fallback and the provider path, and :mod:`store` every rule on top (redaction,
dedupe, TTL, eviction, weights, export/import).
"""

from __future__ import annotations

from coachhud.memory.base import (
    MemoryBackend,
    MemoryEntry,
    MemoryError,
    MemoryHit,
    MemoryRecord,
    MemoryUnavailable,
    age_label,
    content_hash,
    normalise_text,
)
from coachhud.memory.chroma_backend import ChromaMemory
from coachhud.memory.embeddings import (
    Embedder,
    HashingEmbedder,
    ProviderEmbedder,
    build_embedder,
)
from coachhud.memory.facts import (
    Fact,
    FactError,
    FactStore,
    correction_prompts_enabled,
    learning_enabled,
    ownership_of,
)
from coachhud.memory.sqlite_backend import (
    SQLiteMemory,
    count_older,
    probe_readable,
    read_stats,
)
from coachhud.memory.store import (
    EXPORT_VERSION,
    PROFILE_ALIAS,
    MemoryStats,
    MemoryStore,
    build_backend,
    game_id_of,
    memory_enabled,
    parse_weights,
    resolve_collection,
)

__all__ = [
    "EXPORT_VERSION",
    "PROFILE_ALIAS",
    "ChromaMemory",
    "Embedder",
    "Fact",
    "FactError",
    "FactStore",
    "HashingEmbedder",
    "MemoryBackend",
    "MemoryEntry",
    "MemoryError",
    "MemoryHit",
    "MemoryRecord",
    "MemoryStats",
    "MemoryStore",
    "MemoryUnavailable",
    "ProviderEmbedder",
    "SQLiteMemory",
    "age_label",
    "build_backend",
    "build_embedder",
    "content_hash",
    "correction_prompts_enabled",
    "count_older",
    "game_id_of",
    "learning_enabled",
    "memory_enabled",
    "normalise_text",
    "ownership_of",
    "parse_weights",
    "probe_readable",
    "read_stats",
    "resolve_collection",
]
