"""Shared behaviour for the family adapters."""

from __future__ import annotations

import base64
import time
from collections.abc import Mapping, Sequence
from typing import Any

from coachhud.catalog import ProviderSpec
from coachhud.config import Config
from coachhud.providers import (
    Capabilities,
    Completion,
    Message,
    ProviderConfigError,
    ToolSpec,
)
from coachhud.providers.keys import key_source, resolve_api_key
from coachhud.providers.transport import HttpTransport


def encode_images(images: Sequence[bytes] | None) -> list[str]:
    """Base64-encode frames for an inline image block."""
    return [base64.b64encode(image).decode("ascii") for image in (images or [])]


class BaseProvider:
    """Configuration, credentials and limits shared by every HTTP adapter."""

    family = ""

    def __init__(
        self,
        config: Config,
        spec: ProviderSpec,
        *,
        api_key: str | None = None,
        transport: HttpTransport | None = None,
    ) -> None:
        self.config = config
        self.spec = spec
        self.id = spec.id
        self.label = spec.label
        self.transport = transport or HttpTransport()
        if spec.auth == "none":
            # Local servers (Ollama, vLLM, ...) authenticate with nothing.
            self.api_key = api_key or ""
        else:
            self.api_key = api_key if api_key is not None else resolve_api_key(config, spec)
        model = str(config.get("provider.model", "") or spec.default_model)
        if not model:
            raise ProviderConfigError(
                f"{spec.label} ({spec.id}): no model configured; set provider.model"
            )
        self.model = model
        # The catalog is the default; ``provider.vision`` is the manual override for a
        # model the catalog cannot know, and stays "unknown" unless the user sets it.
        requested = str(config.get("provider.vision", "unknown") or "unknown")
        self.capabilities = Capabilities(
            vision=spec.vision if requested == "unknown" else requested,
            streaming=spec.streaming,
            embeddings=spec.embeddings,
        )

    @property
    def base_url(self) -> str:
        """Return the endpoint, preferring the config override."""
        base = str(self.config.get("provider.base_url", "") or "").strip()
        base = base or self.spec.base_url.strip()
        if not base:
            raise ProviderConfigError(
                f"{self.label} ({self.id}): provider.base_url is empty; set the endpoint"
            )
        return base.rstrip("/")

    def describe(self) -> dict[str, Any]:
        """Return a printable description for the UI, doctor and logs."""
        return {
            "id": self.id,
            "label": self.label,
            "family": self.family,
            "tier": self.spec.tier,
            "model": self.model,
            "base_url": str(self.config.get("provider.base_url", "") or "") or self.spec.base_url,
            "vision": self.capabilities.vision,
            "streaming": self.capabilities.streaming,
            "embeddings": self.capabilities.embeddings,
            "needs_key": self.needs_key,
            "text_only": self.text_only,
            "key": key_source(self.config, self.spec),
        }

    @property
    def needs_key(self) -> bool:
        """Return True when the provider cannot answer without a credential.

        The bundled model authenticates with the ephemeral key its own server is started
        with, so the user is never asked for one: ``managed_loopback`` needs no key from
        the outside world.
        """
        return self.spec.auth not in ("none", "managed_loopback")

    @property
    def text_only(self) -> bool:
        """Return True when the catalog says this model cannot see images."""
        return self.capabilities.vision == "no"

    def images_for_request(self, images: Sequence[bytes] | None) -> Sequence[bytes] | None:
        """Drop images for a text-only model instead of sending a rejected request."""
        if images and self.text_only:
            return None
        return images

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[ToolSpec] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Answer one request (implemented by each family)."""
        raise NotImplementedError

    def list_models(self) -> list[str]:
        """Return model ids; adapters with a models endpoint override this."""
        return self.spec.model_ids()

    def embed(self, texts: Sequence[str], model: str | None = None) -> list[list[float]]:
        """Return one embedding per text (implemented by families that have one)."""
        raise ProviderConfigError(
            f"{self.label} ({self.id}): this family has no embeddings endpoint; "
            "use a provider that declares embeddings, or memory.embeddings = local"
        )

    # ------------------------------------------------------------------ helpers
    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderConfigError(
                f"{self.label} ({self.id}): no API key found. Store it in the OS keyring "
                "or set the environment variable named by provider.api_key_env."
            )
        return self.api_key

    def _limits(self, params: Mapping[str, Any] | None) -> tuple[int, float, float, int]:
        merged = params or {}
        max_tokens = int(merged.get("max_tokens") or self.config.get("provider.max_tokens", 700))
        temperature = float(merged.get("temperature", self.config.get("provider.temperature", 0.4)))
        timeout = float(self.config.get("provider.timeout_s", 60.0))
        retries = int(self.config.get("provider.retries", 1))
        return max_tokens, temperature, timeout, retries

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.monotonic() - started) * 1000)


def tool_parameters(tool: ToolSpec) -> dict[str, Any]:
    """Return a JSON schema for a tool, defaulting to an empty object."""
    return dict(tool.parameters) if tool.parameters else {"type": "object", "properties": {}}


__all__ = ["BaseProvider", "encode_images", "tool_parameters"]
