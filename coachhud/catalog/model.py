"""The provider catalog data model.

A provider is data, not code: one TOML file under ``coachhud/catalog/providers``
declares how to reach it, how it authenticates, which models are offered and what
the model can do. Only the four request families (plus the offline ``echo``
family) have code behind them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FAMILIES = ("openai_compatible", "anthropic", "gemini", "bedrock", "echo")
TIERS = ("A", "B", "C")  # A official API, B gateway/self-hosted, C best-effort
AUTH_KINDS = (
    "api_key",
    "azure_api_key",
    "aws_sigv4",
    "gcp_service_account",
    "oauth_documented",
    "managed_loopback",
    "none",
)
CAPABILITY_STATES = ("yes", "no", "unknown")
STREAMING_STATES = ("native", "aggregated")


class CatalogError(ValueError):
    """A provider file is missing, malformed or internally inconsistent."""

    def __init__(self, problems: str | list[str]) -> None:
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__(
            "invalid provider catalog entry:\n"
            + "\n".join(f"  - {problem}" for problem in self.problems)
        )


@dataclass(frozen=True)
class ModelPreset:
    """One model offered by a provider."""

    id: str
    label: str = ""
    vision: str = "unknown"
    default: bool = False


@dataclass(frozen=True)
class ProviderSpec:
    """Everything needed to build a request to one provider."""

    id: str
    label: str
    family: str
    tier: str
    base_url: str
    auth: str = "api_key"
    chat_path: str = ""
    models_path: str = ""
    embeddings_path: str = "/embeddings"
    speech_path: str = "/audio/speech"
    api_key_env: str = ""
    api_version: str = ""
    region: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    models: tuple[ModelPreset, ...] = ()
    vision: str = "unknown"
    streaming: str = "native"
    embeddings: str = "no"
    tts: str = "unknown"
    docs_url: str = ""
    notes: str = ""
    source: str = ""

    @property
    def default_model(self) -> str:
        """Return the model preset to use when the config names none."""
        for preset in self.models:
            if preset.default:
                return preset.id
        return self.models[0].id if self.models else ""

    def preset(self, model_id: str) -> ModelPreset | None:
        """Return the preset for ``model_id``, or None when the model is not listed."""
        wanted = (model_id or "").strip()
        if not wanted:
            return None
        for preset in self.models:
            if preset.id == wanted:
                return preset
        return None

    def model_ids(self) -> list[str]:
        """Return every model id, default first."""
        ordered = [preset.id for preset in self.models if preset.default]
        ordered.extend(preset.id for preset in self.models if not preset.default)
        return ordered

    @property
    def off_by_default(self) -> bool:
        """Tier C entries are best-effort and never enabled by default."""
        return self.tier == "C"

    def to_dict(self) -> dict[str, object]:
        """Return a plain mapping, used by ``--providers`` and the docs generator."""
        return {
            "id": self.id,
            "label": self.label,
            "family": self.family,
            "tier": self.tier,
            "base_url": self.base_url,
            "auth": self.auth,
            "api_key_env": self.api_key_env,
            "vision": self.vision,
            "streaming": self.streaming,
            "embeddings": self.embeddings,
            "tts": self.tts,
            "models": [preset.id for preset in self.models],
            "default_model": self.default_model,
            "docs_url": self.docs_url,
            "notes": self.notes,
            "off_by_default": self.off_by_default,
        }


__all__ = [
    "AUTH_KINDS",
    "CAPABILITY_STATES",
    "FAMILIES",
    "STREAMING_STATES",
    "TIERS",
    "CatalogError",
    "ModelPreset",
    "ProviderSpec",
]
