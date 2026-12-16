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
from coachhud.providers.cancel import CancelToken
from coachhud.providers.keys import key_source, resolve_api_key
from coachhud.providers.transport import HttpTransport


def encode_images(images: Sequence[bytes] | None) -> list[str]:
    """Base64-encode frames for an inline image block."""
    return [base64.b64encode(image).decode("ascii") for image in (images or [])]


def selected_model(config: Config, spec: ProviderSpec) -> str:
    """Return the model the request will name: the configured one or the catalog default."""
    return str(config.get("provider.model", "") or spec.default_model)


def resolve_vision(config: Config, spec: ProviderSpec) -> str:
    """Return the vision state of the model that is about to answer.

    Three sources, in this order: ``provider.vision`` when the user stated it, the
    catalog preset of the selected model, and the provider-level capability. A model that
    cannot accept images is not a preference in this product — the coach has nothing to
    look at — so this is the single rule every activation path asks.
    """
    requested = str(config.get("provider.vision", "unknown") or "unknown")
    if requested in ("yes", "no"):
        return requested
    model = selected_model(config, spec)
    preset = spec.preset(model)
    if preset is not None and preset.vision in ("yes", "no"):
        return preset.vision
    # A capability the probe already settled is a fact about this model, so it outranks the
    # provider-level ``unknown`` and stops the activation from asking a second time.
    from coachhud.providers.vision import cached_vision, vision_key

    probed = cached_vision(config, vision_key(spec.id, model))
    if probed in ("yes", "no"):
        return probed
    return spec.vision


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
        model: str | None = None,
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
        # A speech-only client has no chat model to resolve, so the caller may name one;
        # every chat path leaves this empty and resolves it from the configuration.
        model = model or selected_model(config, spec)
        if not model:
            raise ProviderConfigError(
                f"{spec.label} ({spec.id}): no model configured; set provider.model"
            )
        self.model = model
        self.capabilities = Capabilities(
            vision=resolve_vision(config, spec),
            streaming=spec.streaming,
            embeddings=spec.embeddings,
        )

    @property
    def cancel(self) -> CancelToken | None:
        """Return the token the running request watches, or None when nothing cancels it."""
        return self.transport.cancel

    @cancel.setter
    def cancel(self, token: CancelToken | None) -> None:
        """Hand the pipeline's token to the transport that will use it."""
        self.transport.cancel = token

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
        """Return the frames to send, refusing instead of silently dropping them.

        Vision is required by the product, so a text-only model is never the right answer
        to the wrong question: it is a configuration error, and it says so.
        """
        if images and self.text_only:
            raise ProviderConfigError(self.vision_error())
        return images

    def vision_error(self) -> str:
        """Return the actionable reason a text-only model cannot coach."""
        return (
            f"{self.label} ({self.id}) model {self.model!r} cannot accept images, and "
            "CoachHUD coaches from the screen. Choose a vision model for this provider, "
            "or switch to a provider that has one."
        )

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

    def speak(self, text: str, voice: str | None = None, locale: str | None = None) -> bytes:
        """Return the audio for ``text`` (implemented by families that have speech).

        The family adapters own their wire format, so speech follows the same rule as
        :meth:`complete` and :meth:`embed`: the contract is here and the transport is
        the adapter's. ``voice`` is the id the delivery layer resolved through its
        per-language chain; ``locale`` is there for a server that needs the language and
        is unused by the OpenAI-compatible one.
        """
        raise ProviderConfigError(
            f"{self.label} ({self.id}): this family has no speech endpoint; "
            "choose a provider that declares tts, or set delivery.tts_backend = system"
        )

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


__all__ = [
    "BaseProvider",
    "encode_images",
    "resolve_vision",
    "selected_model",
    "tool_parameters",
]
