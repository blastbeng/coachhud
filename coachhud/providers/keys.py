"""API key resolution and storage: keyring first, environment second, plaintext last.

The keyring is the default because a key in the OS credential store never lands in
a file this project can accidentally publish. The environment is the fallback for
CI and containers; a plaintext key in the local config exists only if the user
chooses it explicitly, and the UI warns.
"""

from __future__ import annotations

import contextlib
import os

from coachhud.catalog import ProviderSpec
from coachhud.config import Config

KEYRING_SERVICE = "coachhud"


def _keyring():
    try:
        import keyring

        return keyring
    except Exception:  # pragma: no cover - optional dependency broken
        return None


def env_names(config: Config, spec: ProviderSpec | None) -> list[str]:
    """Return the environment variables consulted, in order, without duplicates."""
    names: list[str] = []
    if spec is not None and spec.api_key_env:
        names.append(spec.api_key_env)
    configured = str(config.get("provider.api_key_env", "") or "")
    if configured and configured not in names:
        names.append(configured)
    return names


def resolve_api_key(config: Config, spec: ProviderSpec | None = None) -> str | None:
    """Return the key to use, or None when nothing is configured."""
    storage = str(config.get("provider.api_key_storage", "keyring"))

    if storage == "keyring" and spec is not None:
        keyring = _keyring()
        if keyring is not None:
            try:
                value = keyring.get_password(KEYRING_SERVICE, spec.id)
            except Exception:  # pragma: no cover - backend failure
                value = None
            if value:
                return value

    for name in env_names(config, spec):
        value = os.environ.get(name)
        if value:
            return value

    plaintext = str(config.get("provider.api_key", "") or "")
    return plaintext or None


#: Auth kinds that run without an API key from the user: a local server with no auth and
#: the bundled model whose server CoachHUD starts with an ephemeral key of its own.
KEYLESS_AUTH = ("none", "managed_loopback")


def key_required(spec: ProviderSpec | None) -> bool:
    """Return True when this provider needs a credential from the user."""
    return spec is not None and spec.auth not in KEYLESS_AUTH


def key_source(config: Config, spec: ProviderSpec | None = None) -> str:
    """Describe where the key would come from, for ``--doctor``."""
    if spec is not None and not key_required(spec):
        return "not required"
    storage = str(config.get("provider.api_key_storage", "keyring"))
    if storage == "keyring" and spec is not None:
        keyring = _keyring()
        if keyring is not None:
            try:
                if keyring.get_password(KEYRING_SERVICE, spec.id):
                    return "keyring"
            except Exception:  # pragma: no cover - backend failure
                pass
    for name in env_names(config, spec):
        if os.environ.get(name):
            return f"env:{name}"
    if str(config.get("provider.api_key", "") or ""):
        return "plaintext"
    return "missing"


def store_api_key(provider_id: str, api_key: str) -> None:
    """Save a key in the OS keyring."""
    keyring = _keyring()
    if keyring is None:
        raise RuntimeError("no keyring backend is available; use the environment variable")
    keyring.set_password(KEYRING_SERVICE, provider_id, api_key)


def forget_api_key(provider_id: str) -> None:
    """Remove a key from the OS keyring, ignoring a missing entry."""
    keyring = _keyring()
    if keyring is None:
        return
    with contextlib.suppress(Exception):  # pragma: no cover - backend specific
        keyring.delete_password(KEYRING_SERVICE, provider_id)


__all__ = [
    "KEYLESS_AUTH",
    "KEYRING_SERVICE",
    "env_names",
    "forget_api_key",
    "key_required",
    "key_source",
    "resolve_api_key",
    "store_api_key",
]
