"""Provider registry: configuration id in, adapter instance out.

The full catalog arrives with the provider milestones; adding a family here is
the only code change a new request format will ever need.
"""

from __future__ import annotations

from collections.abc import Callable

from coachhud.config import Config
from coachhud.providers import Provider, ProviderConfigError
from coachhud.providers.echo import EchoProvider

ProviderFactory = Callable[[Config], Provider]

PROVIDERS: dict[str, ProviderFactory] = {
    "echo": EchoProvider,
}


def available_ids() -> list[str]:
    """Return the provider ids this build can instantiate."""
    return sorted(PROVIDERS)


def create(config: Config) -> Provider:
    """Instantiate the provider configured in ``provider.id``."""
    provider_id = str(config.get("provider.id", "echo"))
    factory = PROVIDERS.get(provider_id)
    if factory is None:
        known = ", ".join(available_ids())
        raise ProviderConfigError(
            f"provider {provider_id!r} is not available in this build (known: {known}); "
            "the full catalog arrives with the provider milestone"
        )
    return factory(config.effective())


__all__ = ["PROVIDERS", "ProviderFactory", "available_ids", "create"]
