"""Provider contract and the deterministic echo adapter."""

from __future__ import annotations

import pytest

from coachhud.config import Config
from coachhud.providers import Completion, ProviderConfigError, Usage
from coachhud.providers.echo import EchoProvider
from coachhud.providers.registry import available_ids, create

MESSAGES = [
    {"role": "system", "content": "You are a coach."},
    {"role": "user", "content": "What is the next move?"},
]


def test_registry_creates_the_echo_provider() -> None:
    provider = create(Config.defaults())
    assert isinstance(provider, EchoProvider)
    assert provider.id == "echo"
    assert "echo" in available_ids()


def test_registry_reports_unknown_providers() -> None:
    config = Config.defaults()
    config.data["provider"]["id"] = "does-not-exist"
    with pytest.raises(ProviderConfigError) as error:
        create(config)
    assert "does-not-exist" in str(error.value)
    assert "openai" in str(error.value)


def test_echo_answers_and_reports_usage() -> None:
    completion = create(Config.defaults()).complete(MESSAGES)
    assert isinstance(completion, Completion)
    assert "[echo] What is the next move?" in completion.text
    assert completion.usage.prompt_tokens > 0
    assert completion.usage.completion_tokens > 0
    assert completion.finish_reason == "stop"


def test_echo_is_deterministic() -> None:
    provider = create(Config.defaults())
    assert provider.complete(MESSAGES).text == provider.complete(MESSAGES).text


def test_echo_mentions_images_without_sending_them() -> None:
    completion = create(Config.defaults()).complete(MESSAGES, images=[b"frame"])
    assert "[1 image(s) attached, not sent anywhere]" in completion.text


def test_echo_mentions_tool_schemas_without_calling_them() -> None:
    completion = create(Config.defaults()).complete(MESSAGES, tools=[{"name": "echo"}])
    assert completion.tool_calls == ()
    assert "tool schema(s) offered" in completion.text


def test_echo_without_a_user_message_still_answers() -> None:
    completion = create(Config.defaults()).complete([{"role": "system", "content": "hi"}])
    assert "(no question)" in completion.text


def test_the_catalog_states_the_capability_by_default() -> None:
    config = Config.defaults()
    config.data["provider"]["id"] = "openai"
    config.set("provider.model", "gpt-4o")
    provider = create(config)
    assert provider.capabilities.vision == "yes"


def test_the_configured_vision_overrides_the_catalog() -> None:
    config = Config.defaults()
    config.data["provider"]["id"] = "openai"
    config.set("provider.model", "gpt-4o")
    config.set("provider.vision", "no")
    assert create(config).capabilities.vision == "no"
    assert create(config).text_only is True


def test_describe_declares_no_vision() -> None:
    description = create(Config.defaults()).describe()
    assert description["offline"] is True
    assert description["vision"] == "no"
    assert description["embeddings"] == "no"


def test_empty_completion_is_rejected() -> None:
    with pytest.raises(Exception, match="empty answer"):
        Completion(text="")


def test_usage_totals() -> None:
    assert Usage(prompt_tokens=3, completion_tokens=4).total_tokens == 7
