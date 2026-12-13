"""The ``anthropic`` family: ``POST /v1/messages``."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any

from coachhud.providers import Completion, Message
from coachhud.providers._anthropic_wire import (
    encode_messages,
    parse_response,
    split_system,
    tools_payload,
)
from coachhud.providers.base import BaseProvider

DEFAULT_CHAT_PATH = "/messages"
DEFAULT_VERSION = "2023-06-01"


class AnthropicProvider(BaseProvider):
    """Anthropic Messages API."""

    family = "anthropic"

    def _headers(self) -> dict[str, str]:
        headers = {
            "content-type": "application/json",
            "x-api-key": self._require_key(),
            "anthropic-version": self.spec.headers.get("anthropic-version", DEFAULT_VERSION),
        }
        for key, value in self.spec.headers.items():
            headers.setdefault(key, value)
        return headers

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Send one Messages request and normalise the answer."""
        max_tokens, temperature, timeout, retries = self._limits(params)
        images = self.images_for_request(images)
        system, conversation = split_system(messages)

        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": encode_messages(conversation, images),
        }
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = tools_payload(tools)

        url = self.base_url + (self.spec.chat_path or DEFAULT_CHAT_PATH)
        started = time.monotonic()
        data, _status = self.transport.post_json(
            url,
            provider=self.label,
            headers=self._headers(),
            payload=payload,
            timeout=timeout,
            retries=retries,
        )
        return parse_response(
            data, label=self.label, model=self.model, latency_ms=self._elapsed_ms(started)
        )


__all__ = ["AnthropicProvider"]
