"""Provider registry: configuration id in, adapter instance out.

The family decides the adapter; the catalog file decides the endpoint, the auth
method and the model presets. Adding a provider is a data file, never code.
"""

from __future__ import annotations

from coachhud.catalog import CatalogError, get_spec
from coachhud.catalog.loader import catalog_ids
from coachhud.config import Config
from coachhud.providers import Provider, ProviderConfigError
from coachhud.providers.anthropic import AnthropicProvider
from coachhud.providers.base import BaseProvider
from coachhud.providers.bedrock import BedrockProvider
from coachhud.providers.echo import EchoProvider
from coachhud.providers.gemini import GeminiProvider
from coachhud.providers.openai_compatible import OpenAICompatibleProvider
from coachhud.providers.transport import HttpTransport

ECHO_ID = "echo"

ADAPTERS: dict[str, type[BaseProvider]] = {
    "openai_compatible": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
    "bedrock": BedrockProvider,
}


def available_ids() -> list[str]:
    """Return every provider id this build can instantiate, echo included."""
    return [ECHO_ID, *catalog_ids()]


def create(
    config: Config,
    *,
    transport: HttpTransport | None = None,
    api_key: str | None = None,
) -> Provider:
    """Instantiate the provider selected by ``provider.id``."""
    effective = config.effective()
    provider_id = str(effective.get("provider.id", ECHO_ID) or ECHO_ID)

    if provider_id == ECHO_ID:
        return EchoProvider(effective)

    try:
        spec = get_spec(provider_id)
    except CatalogError as exc:
        raise ProviderConfigError(str(exc)) from exc

    adapter = ADAPTERS.get(spec.family)
    if adapter is None:
        raise ProviderConfigError(
            f"provider {provider_id!r} uses family {spec.family!r}, which this build "
            f"does not implement (known: {', '.join(sorted(ADAPTERS))})"
        )
    provider = adapter(effective, spec, api_key=api_key, transport=transport)
    # Vision is required, not preferred: a text-only model is visible in the catalog with
    # its reason, but it cannot be activated for coaching or asking.
    if provider.capabilities.vision == "no":
        raise ProviderConfigError(provider.vision_error())
    return provider


__all__ = ["ADAPTERS", "ECHO_ID", "available_ids", "create"]
