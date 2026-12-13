"""The ``gemini`` family: ``POST /models/{model}:generateContent``."""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

from coachhud.providers import Completion, Message, ProviderRequestError, ToolCall, Usage
from coachhud.providers.base import BaseProvider, encode_images, tool_parameters

DEFAULT_CHAT_PATH = "/models/{model}:generateContent"


def _strip_markers(contents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove the internal merge marker before the payload is sent."""
    for entry in contents:
        entry.pop("_tool_results", None)
    return contents


class GeminiProvider(BaseProvider):
    """Google Generative Language API."""

    family = "gemini"

    def _url(self) -> str:
        path = self.spec.chat_path or DEFAULT_CHAT_PATH
        return self.base_url + path.format(model=quote(self.model, safe=""))

    def _contents(
        self, messages: Sequence[Message], images: Sequence[bytes] | None
    ) -> list[dict[str, Any]]:
        contents: list[dict[str, Any]] = []
        for message in messages:
            role = message.get("role")
            if role == "system":
                continue
            content = message.get("content", "")
            text = content if isinstance(content, str) else str(content)
            if role == "tool":
                part = {
                    "functionResponse": {
                        "name": str(message.get("name") or ""),
                        "response": {"output": str(message.get("content") or "")},
                    }
                }
                if contents and contents[-1].get("_tool_results"):
                    contents[-1]["parts"].append(part)
                else:
                    contents.append({"role": "user", "parts": [part], "_tool_results": True})
                continue
            if role == "assistant" and message.get("tool_calls"):
                parts: list[dict[str, Any]] = []
                if text:
                    parts.append({"text": text})
                for call in message.get("tool_calls") or []:
                    arguments = call.get("arguments")
                    parts.append(
                        {
                            "functionCall": {
                                "name": str(call.get("name") or ""),
                                "args": dict(arguments) if isinstance(arguments, dict) else {},
                            }
                        }
                    )
                contents.append({"role": "model", "parts": parts or [{"text": ""}]})
                continue
            contents.append(
                {"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]}
            )

        encoded = encode_images(images)
        if encoded:
            parts = [{"inline_data": {"mime_type": "image/jpeg", "data": data}} for data in encoded]
            for entry in reversed(contents):
                if entry["role"] == "user":
                    entry["parts"] = [*parts, *entry["parts"]]
                    return _strip_markers(contents)
            contents.append({"role": "user", "parts": parts})
        return _strip_markers(contents)

    def list_models(self) -> list[str]:
        """List models via the key query parameter, falling back to the presets."""
        if not self.spec.models_path:
            return super().list_models()
        data = self.transport.get_json(
            self.base_url + self.spec.models_path,
            provider=self.label,
            headers={"content-type": "application/json"},
            params={"key": self._require_key()},
            timeout=float(self.config.get("provider.timeout_s", 30.0)),
        )
        entries = data.get("models") or []
        ids = [
            str(entry.get("name", "")).removeprefix("models/")
            for entry in entries
            if isinstance(entry, dict) and entry.get("name")
        ]
        return ids or super().list_models()

    def complete(
        self,
        messages: Sequence[Message],
        images: Sequence[bytes] | None = None,
        tools: Sequence[Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> Completion:
        """Send one generateContent request and normalise the answer."""
        max_tokens, temperature, timeout, retries = self._limits(params)
        images = self.images_for_request(images)

        system_parts = [
            str(message.get("content", ""))
            for message in messages
            if message.get("role") == "system" and message.get("content")
        ]

        payload: dict[str, Any] = {
            "contents": self._contents(messages, images),
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool_parameters(tool),
                        }
                        for tool in tools
                    ]
                }
            ]

        started = time.monotonic()
        data, _status = self.transport.post_json(
            self._url(),
            provider=self.label,
            headers={"content-type": "application/json"},
            payload=payload,
            params={"key": self._require_key()},
            timeout=timeout,
            retries=retries,
        )
        return self._parse(data, self._elapsed_ms(started))

    def _parse(self, data: dict[str, Any], latency_ms: int) -> Completion:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            detail = str(data.get("promptFeedback", data))[:200]
            raise ProviderRequestError(f"{self.label}: no candidates in the response: {detail}")

        candidate = candidates[0] if isinstance(candidates[0], dict) else {}
        parts = (candidate.get("content") or {}).get("parts") or []
        texts: list[str] = []
        tool_calls: list[ToolCall] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if isinstance(part.get("text"), str):
                texts.append(part["text"])
            if isinstance(part.get("functionCall"), dict):
                call = part["functionCall"]
                tool_calls.append(
                    ToolCall(
                        id=f"call-{len(tool_calls)}",
                        name=str(call.get("name") or ""),
                        arguments=call.get("args") if isinstance(call.get("args"), dict) else {},
                    )
                )

        usage_data = data.get("usageMetadata") or {}
        usage = Usage(
            prompt_tokens=int(usage_data.get("promptTokenCount") or 0),
            completion_tokens=int(usage_data.get("candidatesTokenCount") or 0),
        )
        return Completion(
            text="\n".join(texts),
            tool_calls=tuple(tool_calls),
            usage=usage,
            latency_ms=latency_ms,
            model=str(data.get("modelVersion") or self.model),
            finish_reason=str(candidate.get("finishReason") or ""),
        )


__all__ = ["GeminiProvider"]
