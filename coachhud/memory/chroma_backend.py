"""Optional Chroma over HTTP, for sharing one memory across machines.

Chroma owns the embeddings and the ranking; this backend only maps the app's
collections onto metadata filters inside a single Chroma collection. It is off by
default and needs an endpoint the user already runs: nothing is discovered, nothing
is assumed, and an unreachable server is a typed error the doctor reports instead
of an exception inside an ask.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from coachhud.memory.base import (
    MemoryEntry,
    MemoryRecord,
    MemoryUnavailable,
)

COLLECTION = "coachhud"
TENANT = "default_tenant"
DATABASE = "default_database"
_TIMEOUT = 10.0


class ChromaMemory:
    """A Chroma ``/api/v1`` collection addressed through metadata filters."""

    name = "chroma"

    def __init__(
        self,
        url: str,
        *,
        client: httpx.Client | None = None,
        timeout: float = _TIMEOUT,
    ) -> None:
        base = str(url or "").strip().rstrip("/")
        if not base:
            raise MemoryUnavailable(
                "memory.backend is chroma but no endpoint is set: fill memory.chroma_url "
                "or the COACH_CHROMA_URL environment variable"
            )
        self.url = base
        self._client = client or httpx.Client(timeout=timeout)
        self._timeout = timeout
        self._id: str | None = None

    # ------------------------------------------------------------------ plumbing
    def _params(self) -> dict[str, str]:
        return {"tenant": TENANT, "database": DATABASE}

    def _request(
        self, method: str, path: str, *, allow_missing: bool = False, **kwargs: Any
    ) -> Any:
        try:
            response = self._client.request(
                method, f"{self.url}{path}", timeout=self._timeout, **kwargs
            )
        except httpx.HTTPError as exc:
            raise MemoryUnavailable(f"Chroma at {self.url} is unreachable: {exc}") from exc
        if allow_missing and response.status_code == 404:
            return None
        if response.status_code >= 400:
            detail = " ".join(response.text.split())[:200]
            raise MemoryUnavailable(
                f"Chroma replied HTTP {response.status_code} to {method} {path}: {detail}"
            )
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    def _resolve(self, *, create: bool) -> str | None:
        if self._id is not None:
            return self._id
        payload = self._request(
            "GET",
            f"/api/v1/collections/{COLLECTION}",
            params=self._params(),
            allow_missing=True,
        )
        if isinstance(payload, dict) and payload.get("id"):
            self._id = str(payload["id"])
            return self._id
        if not create:
            return None
        created = self._request(
            "POST",
            "/api/v1/collections",
            params=self._params(),
            json={"name": COLLECTION, "get_or_create": True, "metadata": {"app": "coachhud"}},
        )
        if isinstance(created, dict) and created.get("id"):
            self._id = str(created["id"])
            return self._id
        raise MemoryUnavailable("Chroma did not return a collection id")

    def _collection_path(self, suffix: str, *, create: bool = True) -> str | None:
        identifier = self._resolve(create=create)
        return None if identifier is None else f"/api/v1/collections/{identifier}{suffix}"

    @staticmethod
    def _entry(identifier: str, document: str, metadata: dict[str, Any]) -> MemoryEntry:
        return MemoryEntry(
            id=identifier,
            collection=str(metadata.get("collection", "global")),
            text=str(document or ""),
            meta={
                key: value
                for key, value in metadata.items()
                if key not in ("collection", "digest", "created_at", "updated_at")
            },
            digest=str(metadata.get("digest", "")),
            created_at=float(metadata.get("created_at", 0.0) or 0.0),
            updated_at=float(metadata.get("updated_at", 0.0) or 0.0),
        )

    @staticmethod
    def _where(collections: Sequence[str]) -> dict[str, Any] | None:
        names = list(collections)
        if not names:
            return None
        if len(names) == 1:
            return {"collection": names[0]}
        return {"collection": {"$in": names}}

    def _get(
        self,
        collections: Sequence[str] | None,
        *,
        limit: int = 500,
        where: dict[str, Any] | None = None,
    ) -> list[MemoryEntry]:
        path = self._collection_path("/get")
        if path is None:
            return []
        clause = where if where is not None else self._where(collections or [])
        body: dict[str, Any] = {
            "limit": max(1, int(limit)),
            "include": ["documents", "metadatas"],
        }
        if clause:
            body["where"] = clause
        payload = self._request("POST", path, json=body)
        if not isinstance(payload, dict):
            return []
        ids = payload.get("ids") or []
        documents = payload.get("documents") or []
        metadatas = payload.get("metadatas") or []
        entries: list[MemoryEntry] = []
        for index, identifier in enumerate(ids):
            document = documents[index] if index < len(documents) else ""
            metadata = metadatas[index] if index < len(metadatas) else {}
            entries.append(self._entry(str(identifier), str(document or ""), dict(metadata or {})))
        return entries

    # ------------------------------------------------------------------ writes
    def upsert(self, record: MemoryRecord) -> MemoryEntry:
        path = self._collection_path("/upsert")
        if path is None:  # pragma: no cover - resolve(create=True) cannot return None
            raise MemoryUnavailable("Chroma has no collection to write to")
        metadata = {
            "collection": record.collection,
            "digest": record.digest,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            **{str(key): value for key, value in record.meta.items()},
        }
        self._request(
            "POST",
            path,
            json={
                "ids": [record.id],
                "embeddings": [list(record.embedding)],
                "documents": [record.text],
                "metadatas": [metadata],
            },
        )
        return MemoryEntry(
            id=record.id,
            collection=record.collection,
            text=record.text,
            meta=dict(record.meta),
            created_at=record.created_at,
            updated_at=record.updated_at,
            digest=record.digest,
        )

    @staticmethod
    def _metadata(entry: MemoryEntry, *, updated_at: float) -> dict[str, Any]:
        return {
            "collection": entry.collection,
            "digest": entry.digest,
            "created_at": entry.created_at,
            "updated_at": updated_at,
            **{str(key): value for key, value in entry.meta.items()},
        }

    def touch(self, memory_id: str, updated_at: float) -> MemoryEntry | None:
        path = self._collection_path("/get")
        if path is None:
            return None
        payload = self._request(
            "POST",
            path,
            json={"ids": [memory_id], "include": ["documents", "metadatas"]},
        )
        if not isinstance(payload, dict) or not payload.get("ids"):
            return None
        metadata = (payload.get("metadatas") or [{}])[0] or {}
        document = (payload.get("documents") or [""])[0] or ""
        entry = self._entry(memory_id, str(document), dict(metadata))
        update_path = self._collection_path("/update")
        if update_path is None:  # pragma: no cover
            return None
        self._request(
            "POST",
            update_path,
            json={"ids": [memory_id], "metadatas": [self._metadata(entry, updated_at=updated_at)]},
        )
        return MemoryEntry(
            id=entry.id,
            collection=entry.collection,
            text=entry.text,
            meta=entry.meta,
            created_at=entry.created_at,
            updated_at=updated_at,
            digest=entry.digest,
        )

    def find(self, collection: str, digest: str) -> MemoryEntry | None:
        found = self._get(
            None, limit=1, where={"$and": [{"collection": collection}, {"digest": digest}]}
        )
        return found[0] if found else None

    # ------------------------------------------------------------------ reading
    def search(
        self,
        collections: Sequence[str],
        vector: Sequence[float],
        k: int,
    ) -> list[tuple[MemoryEntry, float]]:
        path = self._collection_path("/query")
        if path is None or not vector:
            return []
        body: dict[str, Any] = {
            "query_embeddings": [list(vector)],
            "n_results": max(1, int(k)),
            "include": ["documents", "metadatas", "distances"],
        }
        clause = self._where(collections)
        if clause:
            body["where"] = clause
        payload = self._request("POST", path, json=body)
        if not isinstance(payload, dict):
            return []
        ids = (payload.get("ids") or [[]])[0]
        documents = (payload.get("documents") or [[]])[0]
        metadatas = (payload.get("metadatas") or [[]])[0]
        distances = (payload.get("distances") or [[]])[0]
        hits: list[tuple[MemoryEntry, float]] = []
        for index, identifier in enumerate(ids):
            document = documents[index] if index < len(documents) else ""
            metadata = metadatas[index] if index < len(metadatas) else {}
            distance = float(distances[index]) if index < len(distances) else 1.0
            hits.append(
                (
                    self._entry(str(identifier), str(document or ""), dict(metadata or {})),
                    max(-1.0, 1.0 - distance),
                )
            )
        return hits

    def records(
        self, collections: Sequence[str] | None = None, *, limit: int = 500
    ) -> list[MemoryEntry]:
        entries = self._get(collections, limit=limit)
        entries.sort(key=lambda entry: entry.updated_at, reverse=True)
        return entries

    def count(self, collection: str | None = None) -> int:
        if collection is not None:
            return len(self._get(None, limit=10_000, where={"collection": collection}))
        path = self._collection_path("/count")
        if path is None:
            return 0
        payload = self._request("GET", path)
        return int(payload) if isinstance(payload, int) else 0

    # ------------------------------------------------------------------ removal
    def delete(self, memory_id: str) -> bool:
        path = self._collection_path("/delete")
        if path is None:
            return False
        self._request("POST", path, json={"ids": [memory_id]})
        return True

    def delete_all(self, collections: Sequence[str] | None = None) -> int:
        entries = (
            self._get(collections, limit=10_000) if collections else self._get(None, limit=10_000)
        )
        if not entries:
            return 0
        path = self._collection_path("/delete")
        if path is None:
            return 0
        self._request("POST", path, json={"ids": [entry.id for entry in entries]})
        return len(entries)

    def expire(self, before: float, collections: Sequence[str] | None = None) -> int:
        stale = [
            entry
            for entry in self._get(collections, limit=10_000)
            if entry.updated_at and entry.updated_at < before
        ]
        if not stale:
            return 0
        path = self._collection_path("/delete")
        if path is None:
            return 0
        self._request("POST", path, json={"ids": [entry.id for entry in stale]})
        return len(stale)

    def older_than(self, before: float, collections: Sequence[str] | None = None) -> int:
        return sum(
            1
            for entry in self._get(collections, limit=10_000)
            if entry.updated_at and entry.updated_at < before
        )

    def evict(self, collection: str, keep: int) -> int:
        entries = self._get(None, limit=10_000, where={"collection": collection})
        entries.sort(key=lambda entry: entry.updated_at, reverse=True)
        excess = entries[max(0, int(keep)) :]
        if not excess:
            return 0
        path = self._collection_path("/delete")
        if path is None:  # pragma: no cover
            return 0
        self._request("POST", path, json={"ids": [entry.id for entry in excess]})
        return len(excess)

    def size_bytes(self) -> int:
        """Return 0: the database lives on the server, not on this machine."""
        return 0

    def close(self) -> None:
        self._client.close()


__all__ = ["COLLECTION", "ChromaMemory"]
