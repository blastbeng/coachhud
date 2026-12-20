"""Golden request/response tests for the four provider families, fully offline."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from coachhud.config import Config
from coachhud.providers import ProviderConfigError, ProviderRequestError, ToolSpec
from coachhud.providers.registry import create
from coachhud.providers.transport import HttpTransport

IMAGE = b"\xff\xd8jpeg-bytes"
IMAGE_B64 = base64.b64encode(IMAGE).decode("ascii")
TOOL = ToolSpec(
    name="echo",
    description="Echo the text back",
    parameters={"type": "object", "properties": {"text": {"type": "string"}}},
)


def config_for(provider_id: str, **overrides: object) -> Config:
    config = Config.defaults()
    config.data["provider"]["id"] = provider_id
    config.data["provider"]["api_key"] = "test-key-not-real"
    config.data["provider"]["model"] = ""
    for key, value in overrides.items():
        config.data["provider"][key] = value
    return config


def recording_transport(response: dict, *, seen: dict | None = None) -> HttpTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["url"] = str(request.url)
            seen["headers"] = dict(request.headers)
            seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=response)

    return HttpTransport(httpx.Client(transport=httpx.MockTransport(handler)), jitter=lambda: 0.0)


def chat_response(text: str = "hello") -> dict:
    return {
        "model": "test-model",
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 3},
    }


# --------------------------------------------------------------------- openai
def test_openai_request_is_golden() -> None:
    seen: dict = {}
    provider = create(
        config_for("openai"), transport=recording_transport(chat_response(), seen=seen)
    )
    completion = provider.complete(
        [{"role": "system", "content": "S"}, {"role": "user", "content": "Q"}],
        images=[IMAGE],
        tools=[TOOL],
        params={"max_tokens": 42, "temperature": 0.1},
    )

    assert seen["url"] == "https://api.openai.com/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer test-key-not-real"
    body = seen["body"]
    assert body["model"] == "gpt-4o-mini"
    assert body["max_tokens"] == 42
    assert body["temperature"] == 0.1
    assert body["stream"] is False
    assert body["messages"][1]["content"] == [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{IMAGE_B64}"}},
        {"type": "text", "text": "Q"},
    ]
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "echo",
                "description": "Echo the text back",
                "parameters": TOOL.parameters,
            },
        }
    ]
    assert completion.text == "hello"
    assert completion.usage.total_tokens == 14
    assert completion.latency_ms >= 0


def test_openai_reasoning_fallback_and_tool_calls() -> None:
    response = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "reasoning_content": "thinking out loud",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "function": {"name": "echo", "arguments": '{"text": "hi"}'},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ]
    }
    provider = create(config_for("openai"), transport=recording_transport(response))
    completion = provider.complete([{"role": "user", "content": "Q"}])
    assert completion.text == "thinking out loud"
    assert completion.tool_calls[0].name == "echo"
    assert completion.tool_calls[0].arguments == {"text": "hi"}


def test_openai_truncated_reasoning_is_not_promoted_to_an_answer() -> None:
    """A chain of thought cut off by max_tokens is not advice; refuse with the fix."""
    response = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "reasoning_content": "The player is playing... wait let me look again",
                },
                "finish_reason": "length",
            }
        ]
    }
    provider = create(config_for("openai"), transport=recording_transport(response))
    with pytest.raises(ProviderRequestError, match="hit max_tokens while reasoning"):
        provider.complete([{"role": "user", "content": "Q"}])


def test_openai_without_choices_is_an_actionable_error() -> None:
    provider = create(config_for("openai"), transport=recording_transport({"error": "boom"}))
    with pytest.raises(ProviderRequestError, match="no choices"):
        provider.complete([{"role": "user", "content": "Q"}])


def test_openai_model_list_comes_from_the_endpoint() -> None:
    provider = create(
        config_for("openai"),
        transport=recording_transport({"data": [{"id": "gpt-4o-mini"}, {"id": "other"}]}),
    )
    assert provider.list_models() == ["gpt-4o-mini", "other"]


# ------------------------------------------------------------------ anthropic
def test_anthropic_request_is_golden() -> None:
    seen: dict = {}
    response = {
        "model": "claude-3-5-sonnet-latest",
        "content": [{"type": "text", "text": "hi"}],
        "usage": {"input_tokens": 7, "output_tokens": 2},
        "stop_reason": "end_turn",
    }
    provider = create(config_for("anthropic"), transport=recording_transport(response, seen=seen))
    completion = provider.complete(
        [{"role": "system", "content": "be brief"}, {"role": "user", "content": "Q"}],
        images=[IMAGE],
    )

    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "test-key-not-real"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    body = seen["body"]
    assert body["system"] == "be brief"
    assert body["max_tokens"] == 700
    assert body["messages"][0]["content"] == [
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": IMAGE_B64},
        },
        {"type": "text", "text": "Q"},
    ]
    assert completion.text == "hi"
    assert completion.usage.total_tokens == 9
    assert completion.finish_reason == "end_turn"


def test_anthropic_tool_use_blocks_become_tool_calls() -> None:
    response = {
        "content": [
            {"type": "text", "text": "calling"},
            {"type": "tool_use", "id": "toolu_1", "name": "echo", "input": {"text": "x"}},
        ],
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    provider = create(config_for("anthropic"), transport=recording_transport(response))
    completion = provider.complete([{"role": "user", "content": "Q"}])
    assert completion.tool_calls[0].id == "toolu_1"
    assert completion.tool_calls[0].arguments == {"text": "x"}


# --------------------------------------------------------------------- gemini
def test_gemini_request_is_golden() -> None:
    seen: dict = {}
    response = {
        "candidates": [{"content": {"parts": [{"text": "hi"}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
    }
    provider = create(config_for("gemini"), transport=recording_transport(response, seen=seen))
    completion = provider.complete(
        [{"role": "system", "content": "be brief"}, {"role": "user", "content": "Q"}],
        images=[IMAGE],
    )

    assert seen["url"].startswith(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"
    )
    assert "key=test-key-not-real" in seen["url"]
    body = seen["body"]
    assert body["systemInstruction"] == {"parts": [{"text": "be brief"}]}
    assert body["contents"][0]["parts"] == [
        {"inline_data": {"mime_type": "image/jpeg", "data": IMAGE_B64}},
        {"text": "Q"},
    ]
    assert body["generationConfig"]["maxOutputTokens"] == 700
    assert completion.text == "hi"
    assert completion.usage.total_tokens == 7


def test_gemini_function_call_becomes_a_tool_call() -> None:
    response = {
        "candidates": [
            {"content": {"parts": [{"functionCall": {"name": "echo", "args": {"text": "x"}}}]}}
        ]
    }
    provider = create(config_for("gemini"), transport=recording_transport(response))
    completion = provider.complete([{"role": "user", "content": "Q"}])
    assert completion.tool_calls[0].name == "echo"
    assert completion.tool_calls[0].arguments == {"text": "x"}


# -------------------------------------------------------------------- bedrock
def test_bedrock_request_is_signed(monkeypatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)

    seen: dict = {}
    response = {
        "content": [{"type": "text", "text": "hi"}],
        "usage": {"input_tokens": 3, "output_tokens": 1},
    }
    provider = create(config_for("bedrock"), transport=recording_transport(response, seen=seen))
    completion = provider.complete([{"role": "user", "content": "Q"}], images=[IMAGE])

    assert seen["url"] == (
        "https://bedrock-runtime.us-east-1.amazonaws.com/model/"
        "anthropic.claude-3-5-sonnet-20240620-v1%3A0/invoke"
    )
    authorization = seen["headers"]["authorization"]
    assert authorization.startswith(
        "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/",
    )
    assert "SignedHeaders=" in authorization and "Signature=" in authorization
    body = seen["body"]
    assert body["anthropic_version"] == "bedrock-2023-05-31"
    assert body["messages"][0]["content"][0]["type"] == "image"
    assert completion.text == "hi"


def test_bedrock_requires_aws_credentials(monkeypatch) -> None:
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    provider = create(config_for("bedrock", api_key=""), transport=recording_transport({}))
    with pytest.raises(ProviderConfigError, match="AWS_ACCESS_KEY_ID"):
        provider.complete([{"role": "user", "content": "Q"}])


# ------------------------------------------------------------- shared failures
def test_missing_key_is_actionable() -> None:
    provider = create(
        config_for("openai", api_key="", api_key_env="COACH_TEST_UNSET_KEY"),
        transport=recording_transport({}),
    )
    with pytest.raises(ProviderConfigError, match="no API key"):
        provider.complete([{"role": "user", "content": "Q"}])


def test_bedrock_endpoint_comes_from_the_region() -> None:
    provider = create(config_for("bedrock", base_url=""), transport=recording_transport({}))
    assert provider.base_url == "https://bedrock-runtime.us-east-1.amazonaws.com"


def test_base_url_override_wins_over_the_catalog() -> None:
    seen: dict = {}
    provider = create(
        config_for("openai", base_url="https://gateway.example.com/v1"),
        transport=recording_transport(chat_response(), seen=seen),
    )
    provider.complete([{"role": "user", "content": "Q"}])
    assert seen["url"] == "https://gateway.example.com/v1/chat/completions"


def test_blank_override_falls_back_to_the_catalog() -> None:
    provider = create(config_for("openai", base_url="   "), transport=recording_transport({}))
    assert provider.base_url == "https://api.openai.com/v1"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "authentication failed"),
        (403, "authentication failed"),
        (404, "endpoint or model not found"),
        (429, "rate limited"),
        (400, "request rejected"),
    ],
)
def test_client_errors_are_mapped_and_never_retried(status: int, expected: str) -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(status, json={"error": {"message": "detail here"}})

    provider = create(
        config_for("openai"),
        transport=HttpTransport(
            httpx.Client(transport=httpx.MockTransport(handler)), jitter=lambda: 0.0
        ),
    )
    with pytest.raises(ProviderRequestError, match=expected):
        provider.complete([{"role": "user", "content": "Q"}])
    assert attempts["count"] == 1


def test_server_errors_are_retried_once_then_reported() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="try later")
        return httpx.Response(200, json=chat_response("second try"))

    provider = create(
        config_for("openai"),
        transport=HttpTransport(
            httpx.Client(transport=httpx.MockTransport(handler)), jitter=lambda: 0.0
        ),
    )
    completion = provider.complete([{"role": "user", "content": "Q"}])
    assert attempts["count"] == 2
    assert completion.text == "second try"


def test_retries_never_exceed_the_configured_budget() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(500, text="boom")

    provider = create(
        config_for("openai", retries=1),
        transport=HttpTransport(
            httpx.Client(transport=httpx.MockTransport(handler)), jitter=lambda: 0.0
        ),
    )
    with pytest.raises(ProviderRequestError, match="server error"):
        provider.complete([{"role": "user", "content": "Q"}])
    assert attempts["count"] == 2


# ------------------------------------------------ keyless and text-only models
def test_keyless_local_provider_sends_no_authorization() -> None:
    seen: dict = {}
    provider = create(
        config_for("ollama"), transport=recording_transport(chat_response(), seen=seen)
    )
    provider.complete([{"role": "user", "content": "Q"}])
    assert seen["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert seen["body"]["model"] == "local-model"
    assert "authorization" not in seen["headers"]


def test_a_text_only_model_is_never_built_and_says_why() -> None:
    """It used to drop the frame in silence; vision is required, so it is an error."""
    with pytest.raises(ProviderConfigError, match="cannot accept images"):
        create(
            config_for("deepseek", model="deepseek-chat"),
            transport=recording_transport(chat_response()),
        )


# ------------------------------------------------------- tool results round trip
TOOL_MESSAGES = [
    {"role": "system", "content": "S"},
    {"role": "user", "content": "Q"},
    {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"id": "call-1", "name": "web_search", "arguments": {"query": "build"}},
        ],
    },
    {"role": "tool", "tool_call_id": "call-1", "name": "web_search", "content": "1. hit"},
]


def test_openai_tool_result_messages_are_golden() -> None:
    seen: dict = {}
    provider = create(
        config_for("openai"),
        transport=recording_transport(chat_response("done"), seen=seen),
    )
    provider.complete(TOOL_MESSAGES, tools=[TOOL])
    messages = seen["body"]["messages"]
    assistant = messages[2]
    assert assistant["role"] == "assistant"
    assert assistant["content"] is None
    assert assistant["tool_calls"][0]["type"] == "function"
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"query": "build"}
    assert messages[3] == {"role": "tool", "tool_call_id": "call-1", "content": "1. hit"}


def test_anthropic_tool_result_messages_are_golden() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "done"}],
                "usage": {"input_tokens": 3, "output_tokens": 2},
            },
        )

    provider = create(
        config_for("anthropic"),
        transport=HttpTransport(httpx.Client(transport=httpx.MockTransport(handler))),
    )
    provider.complete(TOOL_MESSAGES, tools=[TOOL])
    messages = seen["body"]["messages"]
    assert messages[1]["role"] == "assistant"
    assert messages[1]["content"][0] == {
        "type": "tool_use",
        "id": "call-1",
        "name": "web_search",
        "input": {"query": "build"},
    }
    assert messages[2]["role"] == "user"
    assert messages[2]["content"][0]["type"] == "tool_result"
    assert messages[2]["content"][0]["tool_use_id"] == "call-1"
    assert "_tool_results" not in messages[2]


def test_gemini_tool_result_messages_are_golden() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "done"}]}}], "usageMetadata": {}},
        )

    provider = create(
        config_for("gemini"),
        transport=HttpTransport(httpx.Client(transport=httpx.MockTransport(handler))),
    )
    provider.complete(TOOL_MESSAGES, tools=[TOOL])
    contents = seen["body"]["contents"]
    assert contents[1]["role"] == "model"
    assert contents[1]["parts"][0]["functionCall"] == {
        "name": "web_search",
        "args": {"query": "build"},
    }
    assert contents[2]["role"] == "user"
    response = contents[2]["parts"][0]["functionResponse"]
    assert response["name"] == "web_search"
    assert response["response"]["output"] == "1. hit"
    assert "_tool_results" not in contents[2]


# ------------------------------------------------------------------ embeddings
def test_openai_embeddings_request_is_golden() -> None:
    seen: dict = {}
    response = {
        "model": "text-embedding-3-small",
        "data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}],
    }
    provider = create(config_for("openai"), transport=recording_transport(response, seen=seen))
    vectors = provider.embed(["a", "b"], model="text-embedding-3-small")
    assert seen["url"] == "https://api.openai.com/v1/embeddings"
    assert seen["headers"]["authorization"] == "Bearer test-key-not-real"
    assert seen["body"] == {"model": "text-embedding-3-small", "input": ["a", "b"]}
    assert vectors == [[1.0, 0.0], [0.0, 1.0]], "the input order must survive"


def test_openai_embeddings_use_the_provider_model_by_default() -> None:
    seen: dict = {}
    response = {"data": [{"index": 0, "embedding": [0.5, 0.5]}]}
    provider = create(config_for("openai"), transport=recording_transport(response, seen=seen))
    assert provider.embed(["only"]) == [[0.5, 0.5]]
    assert seen["body"]["model"] == "gpt-4o-mini"


def test_openai_embeddings_can_be_disabled_by_the_catalog() -> None:
    provider = create(config_for("anthropic"))
    with pytest.raises(ProviderConfigError, match="no embeddings endpoint"):
        provider.embed(["a"])


def test_embeddings_with_an_empty_input_do_not_call_the_provider() -> None:
    provider = create(config_for("openai"), transport=recording_transport({"data": []}))
    assert provider.embed([]) == []


def test_embeddings_reject_an_empty_vector() -> None:
    provider = create(
        config_for("openai"),
        transport=recording_transport({"data": [{"index": 0, "embedding": []}]}),
    )
    with pytest.raises(ProviderRequestError, match="empty"):
        provider.embed(["a"])


def test_embeddings_require_one_vector_per_text() -> None:
    provider = create(
        config_for("openai"),
        transport=recording_transport({"data": [{"index": 0, "embedding": [1.0]}]}),
    )
    with pytest.raises(ProviderRequestError, match="1 embeddings for 2 texts"):
        provider.embed(["a", "b"])
