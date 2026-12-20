"""The ``openai_compatible`` family: ``/chat/completions`` with a bearer token.

It covers the official OpenAI API, Azure OpenAI deployments (``api-key`` header and
``api-version`` query), gateways such as LiteLLM and OpenRouter, and the local
servers (Ollama, vLLM, llama.cpp) that expose the same shape.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from typing import Any

from coachhud.providers import (
    Completion,
    Message,
    ProviderConfigError,
    ProviderRequestError,
    ToolCall,
    Usage,
)
from coachhud.providers.base import BaseProvider, encode_images, tool_parameters

DEFAULT_CHAT_PATH = "/chat/completions"
DEFAULT_SPEECH_PATH = "/audio/speech"
#: Speech synthesis is slower than a chat hop and answers one blob, so it gets its own
#: ceiling instead of the request timeout a coaching tick uses.
SPEECH_TIMEOUT_S = 30.0


class OpenAICompatibleProvider(BaseProvider):
    """Chat completions, tolerant of gateways that differ in small ways."""

    family = "openai_compatible"

    # ------------------------------------------------------------------ request
    def _headers(self, *, key_required: bool = True) -> dict[str, str]:
        """Return the request headers, or raise when a required key is missing.

        ``key_required`` is False for the endpoints a local server may serve without
        authentication (speech): a missing key there is the server's decision, not a
        configuration error, and the header is simply left out.
        """
        headers = {"content-type": "application/json"}
        headers.update(self.spec.headers)
        if self.spec.auth == "none":
            pass  # a local server with no authentication
        elif self.spec.auth == "azure_api_key":
            key = self._require_key() if key_required else self.api_key
            if key:
                headers["api-key"] = key
        else:
            key = self._require_key() if key_required else self.api_key
            if key:
                headers["authorization"] = f"Bearer {key}"
        return headers

    def _query(self) -> dict[str, str] | None:
        if self.spec.auth != "azure_api_key":
            return None
        version = str(self.config.get("provider.api_version", "") or "") or self.spec.api_version
        if not version:
            raise ProviderRequestError(
                f"{self.label}: Azure OpenAI needs provider.api_version (for example 2024-10-21)"
            )
        return {"api-version": version}

    def _messages(
        self, messages: Sequence[Message], images: Sequence[bytes] | None
    ) -> list[dict[str, Any]]:
        wire = [_wire_message(message) for message in messages]
        encoded = encode_images(images)
        if not encoded:
            return wire

        parts: list[dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}
            for data in encoded
        ]
        for index in range(len(wire) - 1, -1, -1):
            if wire[index].get("role") == "user":
                content = wire[index].get("content", "")
                parts.append({"type": "text", "text": str(content)})
                wire[index] = {**wire[index], "content": parts}
                return wire

        wire.append({"role": "user", "content": parts})
        return wire

    def list_models(self) -> list[str]:
        """Ask the provider for its model list, falling back to the presets."""
        if not self.spec.models_path:
            return super().list_models()
        data = self.transport.get_json(
            self.base_url + self.spec.models_path,
            provider=self.label,
            headers=self._headers(),
            params=self._query(),
            timeout=float(self.config.get("provider.timeout_s", 30.0)),
        )
        entries = data.get("data") or data.get("models") or []
        ids = [
            str(entry.get("id") or entry.get("name"))
            for entry in entries
            if isinstance(entry, dict) and (entry.get("id") or entry.get("name"))
        ]
        return ids or super().list_models()

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Send one chat completion request and normalise the answer."""
        max_tokens, temperature, timeout, retries = self._limits(params)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(messages, self.images_for_request(images)),
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool_parameters(tool),
                    },
                }
                for tool in tools
            ]

        url = self.base_url + (self.spec.chat_path or DEFAULT_CHAT_PATH)
        started = time.monotonic()
        data, _status = self.transport.post_json(
            url,
            provider=self.label,
            headers=self._headers(),
            payload=payload,
            params=self._query(),
            timeout=timeout,
            retries=retries,
        )
        return self._parse(data, self._elapsed_ms(started))

    def embed(self, texts: Sequence[str], model: str | None = None) -> list[list[float]]:
        """Embed texts with the configured embeddings model, keeping the input order."""
        if not texts:
            return []
        if self.capabilities.embeddings == "no":
            raise ProviderConfigError(
                f"{self.label} ({self.id}): the catalog says this provider has no "
                "embeddings; pick another provider or memory.embeddings = local"
            )
        target = (model or str(self.config.get("memory.embeddings_model", "") or "")).strip()
        target = target or self.model
        data, _status = self.transport.post_json(
            self.base_url + self.spec.embeddings_path,
            provider=self.label,
            headers=self._headers(),
            payload={"model": target, "input": list(texts)},
            params=self._query(),
            timeout=float(self.config.get("provider.timeout_s", 60.0)),
            retries=int(self.config.get("provider.retries", 1)),
        )
        rows = data.get("data")
        if not isinstance(rows, list) or not rows:
            detail = str(data.get("error", data))[:200]
            raise ProviderRequestError(f"{self.label}: no embeddings in the response: {detail}")
        ordered = sorted(
            (row for row in rows if isinstance(row, dict)),
            key=lambda row: int(row.get("index") or 0),
        )
        vectors: list[list[float]] = []
        for row in ordered:
            vector = row.get("embedding")
            if not isinstance(vector, list) or not vector:
                raise ProviderRequestError(f"{self.label}: an embedding came back empty")
            vectors.append([float(value) for value in vector])
        if len(vectors) != len(texts):
            raise ProviderRequestError(
                f"{self.label}: {len(vectors)} embeddings for {len(texts)} texts"
            )
        return vectors

    # --------------------------------------------------------------------- speech
    def speak(self, text: str, voice: str | None = None, locale: str | None = None) -> bytes:
        """Return the WAV for ``text`` from the provider's ``/audio/speech`` endpoint.

        ``voice`` is the id the delivery layer resolved through its per-language chain;
        ``locale`` is part of the contract for the servers that need the language and is
        unused here, because an OpenAI-compatible server takes a voice and not a locale.
        The speech model and rate come from ``delivery.tts_model`` / ``delivery.tts_rate``:
        speech is a delivery setting, and this is the one place that reads it, so the two
        halves cannot disagree about which model was asked to talk.
        """
        spoken = " ".join(text.split())
        if not spoken:
            raise ProviderConfigError(f"{self.label} ({self.id}): there is nothing to speak")
        if self.spec.tts == "no":
            raise ProviderConfigError(
                f"{self.label} ({self.id}) does not serve /audio/speech: choose a provider "
                "that does, or set delivery.tts_backend = system"
            )
        speed = float(self.config.get("delivery.tts_rate", 1.0))
        reader = getattr(self.config, "tts_value", None)
        if callable(reader):
            speed = float(reader("rate", speed))
        payload = {
            "model": str(self.config.get("delivery.tts_model", "tts-1")),
            "voice": voice or "alloy",
            "input": spoken,
            "speed": speed,
            "response_format": "wav",
        }
        audio = self.transport.post_bytes(
            self.base_url + (self.spec.speech_path or DEFAULT_SPEECH_PATH),
            provider=f"{self.label} ({self.id})",
            headers=self._headers(key_required=False),
            payload=payload,
            params=self._query(),
            timeout=SPEECH_TIMEOUT_S,
            retries=int(self.config.get("provider.retries", 1)),
        )
        if not audio:
            raise ProviderRequestError(
                f"{self.label} ({self.id}): the speech endpoint returned an empty body"
            )
        return audio

    # ----------------------------------------------------------------- response
    def _parse(self, data: dict[str, Any], latency_ms: int) -> Completion:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            detail = str(data.get("error", data))[:200]
            raise ProviderRequestError(f"{self.label}: no choices in the response: {detail}")

        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") or {}
        finish_reason = str(choice.get("finish_reason") or "")
        text = _flatten_content(message.get("content"))
        if not text and finish_reason == "length" and not message.get("tool_calls"):
            # A reasoning model that ran out of tokens mid-thought returns a partial
            # chain of thought in reasoning_content and nothing in content. That is not
            # an answer: promoting it shows the player the model thinking out loud, so
            # refuse with the fix instead.
            reasoning = _flatten_content(message.get("reasoning_content"))
            if reasoning:
                raise ProviderRequestError(
                    f"{self.label}: the model hit max_tokens while reasoning and returned "
                    "no answer; raise provider.max_tokens or turn reasoning off"
                )
        if not text:
            # Reasoning models sometimes answer in reasoning_content with empty content.
            text = _flatten_content(message.get("reasoning_content"))

        tool_calls: list[ToolCall] = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            arguments = function.get("arguments")
            tool_calls.append(
                ToolCall(
                    id=str(call.get("id") or f"call-{index}"),
                    name=str(function.get("name") or ""),
                    arguments=_parse_arguments(arguments),
                )
            )

        usage_data = data.get("usage") or {}
        usage = Usage(
            prompt_tokens=int(usage_data.get("prompt_tokens") or 0),
            completion_tokens=int(usage_data.get("completion_tokens") or 0),
        )
        return Completion(
            text=text,
            tool_calls=tuple(tool_calls),
            usage=usage,
            latency_ms=latency_ms,
            model=str(data.get("model") or self.model),
            finish_reason=finish_reason,
        )


def _wire_message(message: Mapping[str, Any]) -> dict[str, Any]:
    """Translate a neutral message into the OpenAI chat wire shape.

    Tool calls travel in the neutral form the pipeline builds (``name`` plus
    ``arguments``); the wire wants ``function.arguments`` as a JSON string. Tool
    results answer with ``role: tool`` and the id of the call they belong to.
    """
    role = message.get("role")
    if role == "assistant" and message.get("tool_calls"):
        calls = []
        for call in message.get("tool_calls") or []:
            arguments = call.get("arguments")
            calls.append(
                {
                    "id": str(call.get("id") or ""),
                    "type": "function",
                    "function": {
                        "name": str(call.get("name") or ""),
                        "arguments": json.dumps(
                            arguments if isinstance(arguments, dict) else {}, ensure_ascii=False
                        ),
                    },
                }
            )
        content = message.get("content")
        return {"role": "assistant", "content": content or None, "tool_calls": calls}
    if role == "tool":
        return {
            "role": "tool",
            "tool_call_id": str(message.get("tool_call_id") or ""),
            "content": str(message.get("content") or ""),
        }
    return dict(message)


def _flatten_content(content: Any) -> str:
    """Accept a string or a list of text parts and return plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                chunks.append(part["text"])
        return "\n".join(chunk for chunk in chunks if chunk)
    return str(content)


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(str(raw))
    except json.JSONDecodeError:
        return {"_raw": str(raw)[:500]}
    return value if isinstance(value, dict) else {"_value": value}


__all__ = ["OpenAICompatibleProvider"]
