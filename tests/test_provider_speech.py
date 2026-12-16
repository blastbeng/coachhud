"""Speech is part of the provider contract, not a second client in delivery.

The brief lists the contract as ``describe()``, ``list_models()``, ``embed(texts)``,
``speak(text, voice, locale)`` and ``complete(...)``. Speech used to live only in
``coachhud/delivery/tts.py``: the URL, the bearer header and the payload were built there,
so a change to the auth story had to be made twice and the wrong one was invisible. These
tests pin the contract: the base class names the method and refuses with an actionable
sentence, the OpenAI-compatible family owns the wire, and the catalog decides the path.
"""

from __future__ import annotations

import json

import httpx
import pytest

from coachhud.catalog import ProviderSpec, get_spec
from coachhud.config import Config
from coachhud.providers import ProviderConfigError, ProviderRequestError
from coachhud.providers.anthropic import AnthropicProvider
from coachhud.providers.base import BaseProvider
from coachhud.providers.openai_compatible import OpenAICompatibleProvider
from coachhud.providers.transport import HttpTransport


def config_with(base_url: str = "https://gateway.example/v1", **overrides: object) -> Config:
    config = Config.defaults()
    config.set("provider.base_url", base_url)
    config.set("provider.api_key", "test-key")
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    return config


def openai(client: httpx.Client, **overrides: object) -> OpenAICompatibleProvider:
    """Return the family adapter wired to a mock transport, exactly as delivery wires it."""
    return OpenAICompatibleProvider(
        config_with(**overrides),
        get_spec("openai"),
        transport=HttpTransport(client),
        model="gpt-4o-mini",
    )


def test_the_contract_names_speak() -> None:
    assert hasattr(BaseProvider, "speak")
    provider = AnthropicProvider(config_with(), get_spec("anthropic"))
    with pytest.raises(ProviderConfigError) as error:
        provider.speak("hold the corner")
    assert "no speech endpoint" in str(error.value)
    assert "delivery.tts_backend = system" in str(error.value)


def test_the_openai_family_posts_the_wav_the_delivery_layer_asked_for() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, content=b"RIFF-wav")

    provider = openai(
        httpx.Client(transport=httpx.MockTransport(handler)),
        delivery__tts_model="tts-1-hd",
        delivery__tts_rate=1.25,
    )

    assert provider.speak("Hold  the corner", voice="nova", locale="it-IT") == b"RIFF-wav"

    assert seen["url"] == "https://gateway.example/v1/audio/speech"
    assert seen["authorization"] == "Bearer test-key"
    payload = seen["payload"]
    assert payload["model"] == "tts-1-hd"
    assert payload["voice"] == "nova"
    assert payload["speed"] == 1.25
    assert payload["response_format"] == "wav"
    assert payload["input"] == "Hold the corner"


def test_the_catalog_decides_the_speech_path() -> None:
    spec = ProviderSpec(
        id="custom-tts",
        label="Custom",
        family="openai_compatible",
        tier="B",
        base_url="https://tts.example/v1",
        speech_path="/speech",
    )
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, content=b"RIFF")

    provider = OpenAICompatibleProvider(
        config_with("https://tts.example/v1"),
        spec,
        transport=HttpTransport(httpx.Client(transport=httpx.MockTransport(handler))),
        model="gpt-4o-mini",
    )
    provider.speak("hello")

    assert seen["url"] == "https://tts.example/v1/speech"


def test_the_shipped_openai_entry_declares_the_documented_path() -> None:
    assert get_spec("openai").speech_path == "/audio/speech"
    assert get_spec("openai").tts == "yes"


def test_a_provider_that_declares_no_speech_is_refused_before_the_request() -> None:
    called: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        called.append(str(request.url))
        return httpx.Response(200, content=b"RIFF")

    provider = OpenAICompatibleProvider(
        config_with(),
        get_spec("deepseek"),
        transport=HttpTransport(httpx.Client(transport=httpx.MockTransport(handler))),
        model="deepseek-chat",
    )
    with pytest.raises(ProviderConfigError) as error:
        provider.speak("hello")

    assert "deepseek" in str(error.value)
    assert "delivery.tts_backend = system" in str(error.value)
    assert called == []


def test_a_local_server_without_a_key_can_still_speak() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(200, content=b"RIFF")

    config = config_with("http://127.0.0.1:8080/v1")
    config.set("provider.api_key", "")
    config.set("provider.api_key_storage", "plaintext")
    provider = OpenAICompatibleProvider(
        config,
        get_spec("openai"),
        transport=HttpTransport(httpx.Client(transport=httpx.MockTransport(handler))),
        model="gpt-4o-mini",
    )

    provider.speak("hello")

    # A missing key on the speech endpoint is the server's decision, not a config error:
    # the chat path still refuses without one.
    assert seen["authorization"] is None
    with pytest.raises(ProviderConfigError):
        provider.complete([{"role": "user", "content": "hi"}])


def test_an_http_error_is_actionable_and_keeps_the_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key")

    provider = openai(httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(ProviderRequestError) as error:
        provider.speak("hello")

    assert "HTTP 401" in str(error.value)
    assert "API key" in str(error.value)


def test_an_empty_audio_body_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"")

    provider = openai(httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(ProviderRequestError) as error:
        provider.speak("hello")

    assert "empty body" in str(error.value)


def test_there_is_nothing_to_speak() -> None:
    provider = openai(httpx.Client())
    with pytest.raises(ProviderConfigError) as error:
        provider.speak("   \n  ")
    assert "nothing to speak" in str(error.value)
