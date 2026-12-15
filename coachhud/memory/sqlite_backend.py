"""Local memory: one SQLite file, vectors ranked by sqlite-vec when it loads.

The file is the source of truth for the default backend and lives in the data
folder, so it never leaves the machine. ``sqlite-vec`` is used for the cosine
search through its SQL function; when the extension cannot be loaded (an embedded
Python without loadable extensions) the same query runs in Python, so memory
keeps working and stays testable everywhere.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from coachhud.memory.base import (
    MemoryEntry,
    MemoryError,
    MemoryRecord,
    cosine,
    pack_vector,
    unpack_vector,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    collection TEXT NOT NULL,
    text TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    digest TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    dim INTEGER NOT NULL,
    embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS memories_digest ON memories(collection, digest);
CREATE INDEX IF NOT EXISTS memories_updated ON memories(collection, updated_at);
"""
COLUMNS = "id, collection, text, meta, digest, created_at, updated_at"


def _load_vector_extension(connection: sqlite3.Connection) -> bool:
    """Load sqlite-vec, returning False when this Python cannot load extensions."""
    try:
        import sqlite_vec

        connection.enable_load_extension(True)
    except (ImportError, AttributeError, sqlite3.Error):
        return False
    try:
        sqlite_vec.load(connection)
        return True
    except (AttributeError, sqlite3.Error):
        return False
    finally:
        with contextlib.suppress(AttributeError, sqlite3.Error):
            connection.enable_load_extension(False)


class SQLiteMemory:
    """A memory table in one SQLite file, searchable without a service."""

    name = "sqlite"

    def __init__(self, path: str | Path, *, vector_search: bool = True) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        try:
            self._db = sqlite3.connect(str(self.path), check_same_thread=False)
            self._db.executescript(SCHEMA)
        except sqlite3.Error as exc:  # pragma: no cover - depends on the filesystem
            raise MemoryError(f"cannot open the memory database {self.path}: {exc}") from exc
        self.has_vectors = vector_search and _load_vector_extension(self._db)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _entry(row: Sequence[Any]) -> MemoryEntry:
        meta: dict[str, Any]
        try:
            meta = json.loads(row[3] or "{}")
        except ValueError:  # pragma: no cover - only a corrupted file
            meta = {}
        return MemoryEntry(
            id=str(row[0]),
            collection=str(row[1]),
            text=str(row[2]),
            meta=meta if isinstance(meta, dict) else {},
            digest=str(row[4]),
            created_at=float(row[5]),
            updated_at=float(row[6]),
        )

    def _fetch(self, where: str, params: Sequence[Any]) -> list[MemoryEntry]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT {COLUMNS} FROM memories {where}", tuple(params)
            ).fetchall()
        return [self._entry(row) for row in rows]

    # ------------------------------------------------------------------ writes
    def upsert(self, record: MemoryRecord) -> MemoryEntry:
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO memories (id, collection, text, meta, digest, created_at, "
                    "updated_at, dim, embedding) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET text=excluded.text, meta=excluded.meta, "
                    "updated_at=excluded.updated_at, dim=excluded.dim, "
                    "embedding=excluded.embedding",
                    (
                        record.id,
                        record.collection,
                        record.text,
                        json.dumps(dict(record.meta), sort_keys=True),
                        record.digest,
                        record.created_at,
                        record.updated_at,
                        len(record.embedding),
                        pack_vector(record.embedding),
                    ),
                )
                self._db.commit()
            except sqlite3.Error as exc:  # pragma: no cover - disk-level failure
                raise MemoryError(f"cannot write the memory database: {exc}") from exc
        return MemoryEntry(
            id=record.id,
            collection=record.collection,
            text=record.text,
            meta=dict(record.meta),
            created_at=record.created_at,
            updated_at=record.updated_at,
            digest=record.digest,
        )

    def touch(self, memory_id: str, updated_at: float) -> MemoryEntry | None:
        with self._lock:
            self._db.execute(
                "UPDATE memories SET updated_at = ? WHERE id = ?", (updated_at, memory_id)
            )
            self._db.commit()
        rows = self._fetch("WHERE id = ?", [memory_id])
        return rows[0] if rows else None

    def find(self, collection: str, digest: str) -> MemoryEntry | None:
        rows = self._fetch("WHERE collection = ? AND digest = ?", [collection, digest])
        return rows[0] if rows else None

    # ------------------------------------------------------------------ reading
    def search(
        self,
        collections: Sequence[str],
        vector: Sequence[float],
        k: int,
    ) -> list[tuple[MemoryEntry, float]]:
        wanted = list(collections)
        if not wanted or not vector:
            return []
        placeholders = ", ".join("?" for _ in wanted)
        if self.has_vectors:
            sql = (
                f"SELECT {COLUMNS}, 1.0 - vec_distance_cosine(embedding, ?) AS score "
                f"FROM memories WHERE dim = ? AND collection IN ({placeholders}) "
                "ORDER BY score DESC LIMIT ?"
            )
            params = (pack_vector(vector), len(vector), *wanted, max(1, int(k)))
            try:
                with self._lock:
                    rows = self._db.execute(sql, params).fetchall()
                return [(self._entry(row[:7]), float(row[7])) for row in rows]
            except sqlite3.Error:
                self.has_vectors = False  # fall through to the Python ranking
        sql = (
            f"SELECT {COLUMNS}, embedding FROM memories WHERE dim = ? "
            f"AND collection IN ({placeholders})"
        )
        with self._lock:
            rows = self._db.execute(sql, (len(vector), *wanted)).fetchall()
        scored = [(self._entry(row[:7]), cosine(vector, unpack_vector(row[7]))) for row in rows]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[: max(1, int(k))]

    def records(
        self, collections: Sequence[str] | None = None, *, limit: int = 500
    ) -> list[MemoryEntry]:
        if collections:
            placeholders = ", ".join("?" for _ in collections)
            where = f"WHERE collection IN ({placeholders})"
            params: list[Any] = list(collections)
        else:
            where, params = "", []
        return self._fetch(f"{where} ORDER BY updated_at DESC LIMIT ?", [*params, int(limit)])

    def count(self, collection: str | None = None) -> int:
        with self._lock:
            if collection is None:
                row = self._db.execute("SELECT COUNT(*) FROM memories").fetchone()
            else:
                row = self._db.execute(
                    "SELECT COUNT(*) FROM memories WHERE collection = ?", (collection,)
                ).fetchone()
        return int(row[0]) if row else 0

    # ------------------------------------------------------------------ removal
    def delete(self, memory_id: str) -> bool:
        with self._lock:
            cursor = self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._db.commit()
        return cursor.rowcount > 0

    def delete_all(self, collections: Sequence[str] | None = None) -> int:
        with self._lock:
            if collections:
                placeholders = ", ".join("?" for _ in collections)
                cursor = self._db.execute(
                    f"DELETE FROM memories WHERE collection IN ({placeholders})",
                    tuple(collections),
                )
            else:
                cursor = self._db.execute("DELETE FROM memories")
            self._db.commit()
        return int(cursor.rowcount)

    def expire(self, before: float, collections: Sequence[str] | None = None) -> int:
        with self._lock:
            if collections:
                placeholders = ", ".join("?" for _ in collections)
                cursor = self._db.execute(
                    f"DELETE FROM memories WHERE updated_at < ? AND collection IN ({placeholders})",
                    (before, *collections),
                )
            else:
                cursor = self._db.execute("DELETE FROM memories WHERE updated_at < ?", (before,))
            self._db.commit()
        return int(cursor.rowcount)

    def older_than(self, before: float, collections: Sequence[str] | None = None) -> int:
        with self._lock:
            if collections:
                placeholders = ", ".join("?" for _ in collections)
                row = self._db.execute(
                    f"SELECT COUNT(*) FROM memories WHERE updated_at < ? "
                    f"AND collection IN ({placeholders})",
                    (before, *collections),
                ).fetchone()
            else:
                row = self._db.execute(
                    "SELECT COUNT(*) FROM memories WHERE updated_at < ?", (before,)
                ).fetchone()
        return int(row[0]) if row else 0

    def evict(self, collection: str, keep: int) -> int:
        keep = max(0, int(keep))
        with self._lock:
            cursor = self._db.execute(
                "DELETE FROM memories WHERE collection = ? AND id NOT IN ("
                "SELECT id FROM memories WHERE collection = ? "
                "ORDER BY updated_at DESC LIMIT ?)",
                (collection, collection, keep),
            )
            self._db.commit()
        return int(cursor.rowcount)

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(f"{self.path}{suffix}")
            try:
                total += candidate.stat().st_size
            except OSError:
                continue
        return total

    def close(self) -> None:
        with self._lock, contextlib.suppress(sqlite3.Error):
            self._db.close()


def _open_readonly(target: Path) -> sqlite3.Connection:
    """Open an existing database read-only, forcing a header read.

    ``sqlite3.connect`` is lazy, so a file that is not a database only fails on the
    first statement; running ``PRAGMA schema_version`` here makes that failure happen
    inside the ``try`` and turns it into a typed :class:`MemoryError`.
    """
    try:
        connection = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        connection.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error as exc:
        raise MemoryError(f"cannot read the memory database {target}: {exc}") from exc
    return connection


def probe_readable(path: str | Path) -> None:
    """Raise :class:`MemoryError` when an existing database cannot be read.

    Absence is not corruption — the first write creates the file — so a missing path
    returns quietly. A file that exists but is garbled, belongs to a schema this build
    cannot parse, or cannot be opened is reported to the caller instead of being
    mistaken for an empty database.
    """
    target = Path(path)
    if not target.exists():
        return
    _open_readonly(target).close()


def read_stats(path: str | Path) -> dict[str, int]:
    """Return row counts from an existing database without creating or writing it.

    A file that exists but cannot be read raises :class:`MemoryError` naming the path,
    so ``--doctor`` can report a broken database instead of a cheerful zero. An
    existing but empty file is a database whose schema was never created: it is empty,
    not broken, and answers with zero rows.
    """
    target = Path(path)
    if not target.exists():
        return {"entries": 0, "size_bytes": 0}
    connection = _open_readonly(target)
    try:
        try:
            row = connection.execute("SELECT COUNT(*) FROM memories").fetchone()
        except sqlite3.Error:  # the schema has not been created yet
            row = None
    finally:
        connection.close()
    return {"entries": int(row[0]) if row else 0, "size_bytes": target.stat().st_size}


def count_older(path: str | Path, before: float) -> int:
    """Count the entries a TTL would drop, without creating or writing the database."""
    target = Path(path)
    if not target.exists():
        return 0
    connection = _open_readonly(target)
    try:
        try:
            row = connection.execute(
                "SELECT COUNT(*) FROM memories WHERE updated_at < ?", (float(before),)
            ).fetchone()
        except sqlite3.Error:  # the schema has not been created yet
            row = None
    finally:
        connection.close()
    return int(row[0]) if row else 0


__all__ = ["SQLiteMemory", "count_older", "probe_readable", "read_stats"]
