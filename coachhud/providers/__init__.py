"""Provider contract shared by every family adapter.

The pipeline talks to :class:`Provider` and nothing else. A provider receives
messages, optional images, optional tool schemas and request parameters, and
returns a :class:`Completion`. Family adapters (OpenAI-compatible, Anthropic,
Gemini, Bedrock) translate this contract to their wire format.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# OpenAI-style message mapping: {"role": "user" | "assistant" | "system", "content": str}.
Message = Mapping[str, Any]


class ProviderError(RuntimeError):
    """Base class for provider problems, always actionable for the user."""


class ProviderConfigError(ProviderError):
    """The provider is unknown, unconfigured or missing credentials."""


class ProviderRequestError(ProviderError):
    """The provider answered with an error or an unusable payload."""


@dataclass(frozen=True)
class ToolSpec:
    """A tool offered to the model, in the neutral shape adapters translate."""

    name: str
    description: str = ""
    parameters: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolCall:
    """A tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Usage:
    """Token usage reported by a provider."""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """Total tokens billed for the request."""
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class Completion:
    """One model answer, normalised across families."""

    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    model: str = ""
    finish_reason: str = ""

    def __post_init__(self) -> None:
        if not self.text and not self.tool_calls:
            raise ProviderRequestError(
                "the provider returned an empty answer and no tool call; "
                "check the model name and the provider logs"
            )


@dataclass(frozen=True)
class Capabilities:
    """What a provider/model can do, declared by the catalog or the adapter."""

    vision: str = "unknown"  # yes | no | unknown
    streaming: str = "native"  # native | aggregated
    embeddings: str = "no"  # yes | no | unknown


@runtime_checkable
class Provider(Protocol):
    """The single interface the pipeline depends on."""

    id: str

    def describe(self) -> dict[str, Any]:
        """Return a small, printable description of the provider and model."""

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Answer one request."""


__all__ = [
    "CancelToken",
    "Capabilities",
    "Completion",
    "Message",
    "Provider",
    "ProviderConfigError",
    "ProviderError",
    "ProviderRequestError",
    "RequestCancelled",
    "ToolCall",
    "ToolSpec",
    "Usage",
]


def __getattr__(name: str) -> Any:
    """Resolve the cancellation primitives without importing the transport at module load."""
    if name in ("CancelToken", "RequestCancelled"):
        from coachhud.providers import cancel

        return getattr(cancel, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
