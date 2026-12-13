"""Wire format shared by the Anthropic API and Bedrock's Claude models.

Both speak the same message shape: a ``system`` string, ``messages`` with content
blocks, and a response made of ``text`` and ``tool_use`` blocks. Keeping the
conversion here means the two adapters cannot drift.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from coachhud.providers import Completion, Message, ProviderRequestError, ToolCall, Usage
from coachhud.providers.base import encode_images, tool_parameters


def split_system(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    """Return the joined system text and the remaining conversation."""
    system_parts: list[str] = []
    conversation: list[Message] = []
    for message in messages:
        if message.get("role") == "system":
            content = message.get("content", "")
            if content:
                system_parts.append(str(content))
        else:
            conversation.append(message)
    return "\n\n".join(system_parts), conversation


def encode_messages(
    messages: Sequence[Message], images: Sequence[bytes] | None
) -> list[dict[str, Any]]:
    """Convert neutral messages to Anthropic content blocks.

    Assistant messages that asked for a tool become ``tool_use`` blocks; the
    neutral ``tool`` messages that answer them become ``tool_result`` blocks,
    merged into a single user turn as the Messages API requires.
    """
    wire: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": str(message.get("tool_call_id") or ""),
                "content": str(message.get("content") or ""),
            }
            if wire and wire[-1].get("_tool_results"):
                wire[-1]["content"].append(block)
            else:
                wire.append({"role": "user", "content": [block], "_tool_results": True})
            continue
        if role == "assistant" and message.get("tool_calls"):
            blocks: list[dict[str, Any]] = []
            raw_content = message.get("content", "")
            text = raw_content if isinstance(raw_content, str) else str(raw_content or "")
            if text:
                blocks.append({"type": "text", "text": text})
            for call in message.get("tool_calls") or []:
                arguments = call.get("arguments")
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(call.get("id") or ""),
                        "name": str(call.get("name") or ""),
                        "input": dict(arguments) if isinstance(arguments, dict) else {},
                    }
                )
            wire.append({"role": "assistant", "content": blocks})
            continue
        raw_content = message.get("content", "")
        text = raw_content if isinstance(raw_content, str) else str(raw_content)
        wire.append(
            {
                "role": "assistant" if role == "assistant" else "user",
                "content": [{"type": "text", "text": text}] if text else [],
            }
        )

    encoded = encode_images(images)
    if not encoded:
        return _strip_markers(wire)

    blocks: list[dict[str, Any]] = [
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": data},
        }
        for data in encoded
    ]
    for message in reversed(wire):
        if message["role"] == "user":
            message["content"] = [*blocks, *message["content"]]
            return _strip_markers(wire)

    wire.append({"role": "user", "content": blocks})
    return _strip_markers(wire)


def _strip_markers(wire: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove the internal merge marker before the payload is sent."""
    for message in wire:
        message.pop("_tool_results", None)
    return wire


def tools_payload(tools: Sequence[Any] | None) -> list[dict[str, Any]]:
    """Convert tool specs to Anthropic ``input_schema`` tools."""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool_parameters(tool),
        }
        for tool in tools or []
    ]


def parse_response(
    data: Mapping[str, Any], *, label: str, model: str, latency_ms: int
) -> Completion:
    """Normalise an Anthropic-shaped response into a :class:`Completion`."""
    blocks = data.get("content")
    if not isinstance(blocks, list):
        detail = str(data.get("error", data))[:200]
        raise ProviderRequestError(f"{label}: unexpected response shape: {detail}")

    texts: list[str] = []
    tool_calls: list[ToolCall] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
        elif block.get("type") == "tool_use":
            arguments = block.get("input")
            tool_calls.append(
                ToolCall(
                    id=str(block.get("id") or f"call-{len(tool_calls)}"),
                    name=str(block.get("name") or ""),
                    arguments=dict(arguments) if isinstance(arguments, dict) else {},
                )
            )

    usage_data = data.get("usage") or {}
    usage = Usage(
        prompt_tokens=int(usage_data.get("input_tokens") or 0),
        completion_tokens=int(usage_data.get("output_tokens") or 0),
    )
    return Completion(
        text="\n".join(texts),
        tool_calls=tuple(tool_calls),
        usage=usage,
        latency_ms=latency_ms,
        model=str(data.get("model") or model),
        finish_reason=str(data.get("stop_reason") or ""),
    )


__all__ = ["encode_messages", "parse_response", "split_system", "tools_payload"]
