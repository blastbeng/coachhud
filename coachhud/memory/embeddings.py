"""Embeddings for memory: a local deterministic fallback, or the provider's API.

The local embedder is a hashing vectoriser: offline, instant, identical on every
machine, good enough to keep tests and air-gapped use working. The provider path
reuses a catalog entry that declares ``embeddings: yes`` and never falls back
silently, because mixing two vector spaces would quietly return nonsense.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from coachhud.config import Config
from coachhud.memory.base import MemoryUnavailable
from coachhud.providers import Provider, ProviderError

LOCAL_DIM = 256
_TOKEN = re.compile(r"[a-z0-9][a-z0-9'_-]*", re.IGNORECASE)


@runtime_checkable
class Embedder(Protocol):
    """Turns text into vectors; the same text always yields the same vector."""

    name: str

    def identify(self) -> str:
        """Return a printable description for the doctor and the UI."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in order."""


def _bucket(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    return value % dim, 1.0 if value & (1 << 63) else -1.0


def _features(text: str) -> list[str]:
    tokens = [match.group(0).lower() for match in _TOKEN.finditer(text)]
    features = list(tokens)
    features.extend(f"{left}~{right}" for left, right in itertools.pairwise(tokens))
    return features


class HashingEmbedder:
    """Deterministic bag-of-words embedding: no network, no model, no drift."""

    name = "local"

    def __init__(self, dim: int = LOCAL_DIM) -> None:
        self.dim = max(16, int(dim))

    def identify(self) -> str:
        return f"local hashing ({self.dim} dimensions)"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dim
            for feature in _features(text):
                index, sign = _bucket(feature, self.dim)
                vector[index] += sign
            norm = math.sqrt(sum(value * value for value in vector))
            vectors.append([value / norm for value in vector] if norm else vector)
        return vectors


class ProviderEmbedder:
    """The selected provider's embeddings endpoint, with a hard capability check."""

    name = "provider"

    def __init__(self, provider: Provider, *, model: str = "") -> None:
        capabilities = getattr(provider, "capabilities", None)
        if capabilities is not None and capabilities.embeddings == "no":
            raise MemoryUnavailable(
                f"{getattr(provider, 'id', 'the provider')} does not declare embeddings; "
                "choose another provider or set memory.embeddings = local"
            )
        if not hasattr(provider, "embed"):
            raise MemoryUnavailable(
                f"{getattr(provider, 'id', 'the provider')} has no embeddings endpoint"
            )
        self.provider = provider
        self.model = model.strip()

    def identify(self) -> str:
        model = self.model or str(getattr(self.provider, "model", "") or "default")
        return f"provider {getattr(self.provider, 'id', '?')} ({model})"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            vectors = self.provider.embed(list(texts), model=self.model or None)
        except ProviderError as exc:
            raise MemoryUnavailable(f"embeddings failed: {exc}") from exc
        if len(vectors) != len(texts):
            raise MemoryUnavailable(
                f"the provider returned {len(vectors)} embeddings for {len(texts)} texts"
            )
        return [[float(value) for value in vector] for vector in vectors]


def build_embedder(config: Config, *, provider: Provider | None = None) -> Embedder:
    """Return the embedder ``memory.embeddings`` asks for."""
    mode = str(config.get("memory.embeddings", "local") or "local")
    if mode != "provider":
        return HashingEmbedder()
    if provider is None:
        from coachhud.providers.registry import create as create_provider

        provider = create_provider(config)
    model = str(config.get("memory.embeddings_model", "") or "")
    return ProviderEmbedder(provider, model=model)


__all__ = ["LOCAL_DIM", "Embedder", "HashingEmbedder", "ProviderEmbedder", "build_embedder"]
