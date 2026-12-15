"""A deterministic, offline provider.

It exists so that tests, ``--self-test`` and ``--doctor`` exercise the real
pipeline — message in, :class:`Completion` out — without a network, a key or a
provider account. It is also the factory default, so a fresh install starts in a
state where asking cannot fail.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from coachhud.config import Config
from coachhud.providers import Capabilities, Completion, Message, Usage


class EchoProvider:
    """Answers by restating the question, deterministically."""

    family = "echo"

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config.defaults()
        self.id = str(self.config.get("provider.id", "echo"))
        self.model = str(self.config.get("provider.model", "") or "echo-1")
        # A fake is vision-capable by construction: the vision requirement is validated on
        # real providers, never on the offline paths that prove the loop.
        self.capabilities = Capabilities(vision="yes", streaming="aggregated", embeddings="no")

    def describe(self) -> dict[str, Any]:
        """Return the offline description used by ``--doctor`` and the UI."""
        return {
            "id": self.id,
            "family": self.family,
            "model": self.model,
            "vision": self.capabilities.vision,
            "embeddings": self.capabilities.embeddings,
            "offline": True,
        }

    def list_models(self) -> list[str]:
        """Return the single synthetic model."""
        return [self.model]

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Mapping[str, Any]] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Echo the last user message, noting how many images were attached."""
        question = _last_user_text(messages).strip() or "(no question)"
        parts = [f"[echo] {question}"]
        if images:
            parts.append(f"[{len(images)} image(s) attached, not sent anywhere]")
        if tools:
            parts.append(f"[{len(tools)} tool schema(s) offered, none called]")
        if params and any(key.startswith("max_lines") for key in params):
            parts.append(f"[max_lines={params['max_lines']}]")
        text = "\n".join(parts)

        prompt_tokens = sum(len(str(message.get("content", "")).split()) for message in messages)
        completion_tokens = len(text.split())
        return Completion(
            text=text,
            usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
            latency_ms=0,
            model=self.model,
            finish_reason="stop",
        )


def _last_user_text(messages: Sequence[Message]) -> str:
    for message in reversed(list(messages)):
        if message.get("role") == "user":
            content = message.get("content", "")
            return content if isinstance(content, str) else str(content)
    return ""


__all__ = ["EchoProvider"]
