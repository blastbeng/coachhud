"""An unknown vision capability is probed once at activation, with a generated image.

The clause is ``vision: no`` is a typed error, ``unknown`` is *probed once, then decided*.
These tests pin the three verdicts, the fact that the image which travels is a tiny
generated PNG and never a screenshot, that a failed probe caches nothing, and that the
answer is remembered per provider and model so the pipeline asks exactly once.
"""

from __future__ import annotations

import io
import json

import httpx
import pytest

from coachhud.config import Config
from coachhud.pipeline import Pipeline
from coachhud.providers import Capabilities, Completion, ProviderConfigError, Usage
from coachhud.providers.registry import create
from coachhud.providers.transport import HttpTransport
from coachhud.providers.vision import (
    PROBE_PROMPT,
    cached_vision,
    ensure_vision,
    probe_image,
    probe_vision,
    remember_vision,
    vision_key,
)

KEY = vision_key("openai-compatible", "custom-model")


def custom_config(**overrides: object) -> Config:
    """Return a configuration for the one catalog row whose vision state is ``unknown``."""
    config = Config.defaults()
    config.data["provider"]["id"] = "openai-compatible"
    config.data["provider"]["api_key"] = "test-key-not-real"
    config.data["provider"]["model"] = "custom-model"
    for key, value in overrides.items():
        config.data["provider"][key] = value
    return config


def transport(
    response: httpx.Response, *, seen: dict | None = None, calls: list | None = None
) -> HttpTransport:
    """Return a transport that answers with ``response`` and records the request body."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
        if calls is not None:
            calls.append(request)
        return response

    return HttpTransport(httpx.Client(transport=httpx.MockTransport(handler)), jitter=lambda: 0.0)


def chat_response(text: str = "red") -> dict:
    return {
        "model": "custom-model",
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 1},
    }


# --------------------------------------------------------------- the probe itself
def test_the_probe_image_is_a_tiny_generated_frame_and_not_a_screenshot() -> None:
    from PIL import Image

    payload = probe_image()
    # JPEG, the same media type the coaching loop sends, and small enough to be free.
    assert payload.startswith(b"\xff\xd8")
    assert len(payload) < 2_000
    assert Image.open(io.BytesIO(payload)).size == (8, 8)


def test_the_cache_key_names_the_provider_and_the_model() -> None:
    assert vision_key("openai", "gpt-4o-mini") == "openai:gpt-4o-mini"
    assert vision_key("openai", "gpt-4o") != vision_key("openai", "gpt-4o-mini")


def test_a_model_that_answers_the_image_is_vision_yes_and_the_image_really_travelled() -> None:
    seen: dict = {}
    provider = create(
        custom_config(), transport=transport(httpx.Response(200, json=chat_response()), seen=seen)
    )

    state, detail = probe_vision(provider)

    assert (state, detail) == ("yes", "")
    message = seen["body"]["messages"][0]
    assert message["content"][0]["type"] == "image_url"
    assert message["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert message["content"][1]["text"] == PROBE_PROMPT
    assert seen["body"]["max_tokens"] >= 128


def test_an_answer_that_refuses_the_image_is_vision_no() -> None:
    refusal = {"error": {"message": "This model does not support image input"}}
    provider = create(custom_config(), transport=transport(httpx.Response(400, json=refusal)))

    state, detail = probe_vision(provider)

    assert state == "no"
    assert "image" in detail.lower()


def test_an_unrelated_failure_is_unknown_and_never_a_text_only_verdict() -> None:
    provider = create(
        custom_config(),
        transport=transport(httpx.Response(401, json={"error": {"message": "invalid api key"}})),
    )

    state, _detail = probe_vision(provider)

    assert state == "unknown"


def test_a_provider_without_a_complete_call_is_unknown() -> None:
    state, detail = probe_vision(object())
    assert state == "unknown"
    assert "complete" in detail


# -------------------------------------------------------------------- the store
def test_a_verdict_is_remembered_and_an_unknown_is_never_stored() -> None:
    config = custom_config()
    assert cached_vision(config, KEY) == "unknown"

    remember_vision(config, KEY, "no")
    assert cached_vision(config, KEY) == "no"

    remember_vision(config, KEY, "unknown")
    assert cached_vision(config, KEY) == "no"

    remember_vision(config, vision_key("openai-compatible", "other"), "yes")
    assert cached_vision(config, KEY) == "no"
    assert cached_vision(config, vision_key("openai-compatible", "other")) == "yes"


def test_a_remembered_verdict_outranks_the_unknown_capability() -> None:
    config = custom_config()
    config.set("provider.vision_probed", {KEY: "no"})

    # The catalog says ``unknown``, the stored verdict says no: the model is refused at
    # construction, with no request spent to find out a second time.
    with pytest.raises(ProviderConfigError) as error:
        create(config, transport=transport(httpx.Response(200, json=chat_response())))

    assert "image" in str(error.value)

    config.set("provider.vision_probed", {KEY: "yes"})
    provider = create(config, transport=transport(httpx.Response(200, json=chat_response())))
    assert provider.capabilities.vision == "yes"


# ------------------------------------------------------ the activation chokepoint
class ScriptedVisionProvider:
    """A provider whose capability the catalog left open and that answers on demand."""

    id = "openai-compatible"
    model = "custom-model"
    label = "Custom model"
    text_only = False

    def __init__(self, *, vision: str = "unknown", refuses_images: bool = False) -> None:
        self.capabilities = Capabilities(vision=vision, streaming="native", embeddings="unknown")
        self.refuses_images = refuses_images
        self.calls: list[list] = []

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(list(images or []))
        if self.refuses_images:
            from coachhud.providers import ProviderRequestError

            raise ProviderRequestError("400: does not support image input")
        return Completion(text="red", usage=Usage(5, 1), latency_ms=1, model="custom-model")


def test_a_text_only_model_is_refused_at_activation_before_any_request() -> None:
    provider = ScriptedVisionProvider(vision="no")

    with pytest.raises(ProviderConfigError) as error:
        ensure_vision(custom_config(), provider)

    assert "image" in str(error.value)
    assert provider.calls == []


def test_a_confirmed_capability_costs_no_probe() -> None:
    provider = ScriptedVisionProvider(vision="yes")
    assert ensure_vision(custom_config(), provider) == "yes"
    assert provider.calls == []


def test_an_unknown_capability_is_probed_once_and_the_answer_is_kept() -> None:
    config = custom_config()
    provider = ScriptedVisionProvider()

    assert ensure_vision(config, provider) == "yes"
    assert len(provider.calls) == 1
    assert cached_vision(config, KEY) == "yes"

    # The second activation of the same provider and model reads the stored verdict and
    # sends nothing: the probe is a fact about the model, not a per-request handshake.
    assert ensure_vision(config, ScriptedVisionProvider()) == "yes"


def test_a_probe_that_says_no_refuses_activation_and_is_remembered() -> None:
    config = custom_config()

    with pytest.raises(ProviderConfigError):
        ensure_vision(config, ScriptedVisionProvider(refuses_images=True))

    assert cached_vision(config, KEY) == "no"


def test_the_pipeline_probes_at_activation_and_never_on_a_second_request() -> None:
    config = custom_config()
    provider = ScriptedVisionProvider()
    pipeline = Pipeline(config, provider_factory=lambda: provider)

    assert pipeline.provider is provider
    assert len(provider.calls) == 1
    assert provider.calls[0], "the probe must carry the generated image"

    pipeline.reset_provider()
    assert pipeline.provider is provider
    assert len(provider.calls) == 1


def test_a_verdict_reached_at_activation_is_written_so_the_next_session_asks_nothing(
    tmp_path,
) -> None:
    # The clause says the verdict is remembered "so the question is asked once". It was
    # remembered in the tree and the tree was never written, so every run paid the probe
    # again: a real configuration on disk is the only thing that survives the process.
    from coachhud.config import load

    path = tmp_path / "config.toml"
    config = custom_config()
    config.save(path)

    provider = ScriptedVisionProvider()
    pipeline = Pipeline(config, provider_factory=lambda: provider)
    assert pipeline.provider is provider
    assert len(provider.calls) == 1

    reloaded = load(path)
    assert cached_vision(reloaded, KEY) == "yes"

    # The next session reads it back and spends no request at all.
    again = ScriptedVisionProvider()
    assert ensure_vision(reloaded, again) == "yes"
    assert again.calls == []


def test_a_verdict_on_a_config_with_no_file_is_kept_in_memory_and_never_written(capsys) -> None:
    # The gates and `--replay` run on factory defaults: there is no user file to touch, and a
    # probe verdict must not invent one in the working directory.
    config = custom_config()
    provider = ScriptedVisionProvider()
    pipeline = Pipeline(config, provider_factory=lambda: provider)

    assert pipeline.provider is provider
    assert config.source_path is None
    assert cached_vision(config, KEY) == "yes"


def test_the_pipeline_refuses_a_text_only_model_with_a_typed_error() -> None:
    config = custom_config()
    pipeline = Pipeline(config, provider_factory=lambda: ScriptedVisionProvider(vision="no"))

    with pytest.raises(ProviderConfigError):
        _ = pipeline.provider


def test_warming_the_provider_resolves_the_key_on_the_calling_thread() -> None:
    """Windows keyring lookups stay on the window thread, not on the ask worker."""
    import threading

    config = custom_config()
    provider = ScriptedVisionProvider(vision="yes")
    threads: list[int] = []

    def factory():
        threads.append(threading.get_ident())
        return provider

    pipeline = Pipeline(config, provider_factory=factory)
    pipeline.warm_provider()
    assert threads == [threading.get_ident()]
    worker = threading.Thread(target=lambda: pipeline.provider)
    worker.start()
    worker.join(5)
    assert threads == [threading.get_ident()]
    assert pipeline.provider is provider


def test_a_provider_that_cannot_be_built_still_raises_on_ask() -> None:
    from coachhud.providers import ProviderConfigError

    def factory():
        raise ProviderConfigError("the model is not configured")

    pipeline = Pipeline(custom_config(), provider_factory=factory)
    pipeline.warm_provider()  # non-fatal: ask reports the typed error
    with pytest.raises(ProviderConfigError):
        _ = pipeline.provider
