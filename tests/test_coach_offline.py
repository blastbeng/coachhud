"""Offline parity: the coaching loop on the bundled engine, with nothing leaving the machine.

The clause is explicit — *Offline: bundled llama.cpp, local memory, no network. Capture,
continuity, advice and pause behave exactly as online* and *the offline script runs against
the fake llama-server with zero network calls*. Every other test drives a provider object
in-process, which proves the pipeline but never the wire; this one spawns
``tests/fixtures/fake_llama_server.py``, points the real ``openai_compatible`` adapter at
it over a real loopback socket, and asserts on the request the server would receive:

* the frame goes out as an image block, exactly as a cloud tick sends it;
* the continuity blocks (observation, earlier advice) are in the prompt;
* the advice is delivered on the active channel, tagged as a coaching tick;
* the only socket opened is loopback — an offline profile cannot fall back to a cloud
  provider, and this is the assertion that would catch it if it ever tried;
* a bundled engine that is not listening is a typed, actionable error, not a crash.

No model, no GPU, no network: the server is the standard library on 127.0.0.1.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from coachhud.capture import FakeGrabber
from coachhud.config import Config
from coachhud.delivery import SENT, ChannelResult, DeliveryRouter
from coachhud.pipeline import MODE_ASK, MODE_COACH, Pipeline, PipelineError, RequestLog
from coachhud.providers.registry import create

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "fixtures" / "fake_llama_server.py"
#: The ephemeral key ``llama-server`` is started with; the fixture enforces it like the real one.
KEY = "local-" + "k" * 20


class FakeLlamaServer:
    """The bundled engine, as the app meets it: a real process on a real loopback port."""

    def __init__(self, record: Path) -> None:
        self.record = record
        self.process = subprocess.Popen(
            [
                sys.executable,
                str(FAKE),
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--api-key",
                KEY,
                "--record",
                str(record),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.port = self._await_port()

    def last_request(self) -> dict:
        """Return the last chat payload the server received, as it went over the wire."""
        assert self.record.exists(), "the bundled engine received no chat request"
        return json.loads(self.record.read_text(encoding="utf-8"))

    def _await_port(self) -> int:
        assert self.process.stdout is not None
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            line = self.process.stdout.readline()
            if not line:
                break
            if "listening on" in line:
                return int(line.rsplit(":", 1)[1].strip())
        self.stop()
        raise AssertionError("the fake llama-server never reported its port")

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - the fixture always exits
                self.process.kill()
                self.process.wait(timeout=10)
        if self.process.stdout is not None:
            self.process.stdout.close()


@pytest.fixture
def bundled_server(tmp_path: Path):
    server = FakeLlamaServer(tmp_path / "last-request.json")
    try:
        yield server
    finally:
        server.stop()


class RecordingProvider:
    """The real adapter, wrapped so the test can read the request that went on the wire."""

    text_only = False

    def __init__(self, inner: object) -> None:
        self.inner = inner
        self.id = inner.id
        self.model = inner.model
        self.label = inner.label
        self.cancel = None
        self.calls: list[dict] = []

    def complete(self, messages, images=None, tools=None, params=None):
        self.calls.append(
            {
                "messages": [dict(message) for message in messages],
                "images": list(images or []),
            }
        )
        return self.inner.complete(messages, images=images, tools=tools, params=params)

    def describe(self) -> dict:
        return {"id": self.id, "model": self.model}


class RecordingChannel:
    """The panel, recording the text it was asked to show."""

    name = "panel"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.answers: list[object] = []

    def deliver(self, text, answer, config):
        self.texts.append(text)
        self.answers.append(answer)
        return ChannelResult(self.name, SENT, "recorded")


def offline_config(base_url: str) -> Config:
    """A configuration naming the bundled engine, as the local-model screen would write it."""
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", False)
    config.set("provider.id", "openai-compatible")
    config.set("provider.base_url", base_url)
    config.set("provider.api_key", KEY)
    config.set("provider.model", "fake-model")
    # The custom-endpoint row ships ``vision = unknown``, which activation would probe once.
    # Seeding the answer keeps this test on the tick path instead of re-proving the probe.
    config.set("provider.vision_probed", {"openai-compatible:fake-model": "yes"})
    config.require_valid()
    return config


def make_pipeline(tmp_path: Path, base_url: str) -> tuple[Pipeline, RecordingChannel]:
    config = offline_config(base_url)
    channel = RecordingChannel()
    router = DeliveryRouter(config, channels={"panel": channel}, attached=lambda: True)
    provider = RecordingProvider(create(config))
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(321, 181),
        router=router,
        request_log=RequestLog(tmp_path / "requests.jsonl", max_entries=10),
    )
    return pipeline, channel


def test_a_coaching_tick_answers_the_bundled_engine_and_sends_the_frame(
    tmp_path: Path, bundled_server: FakeLlamaServer
) -> None:
    pipeline, channel = make_pipeline(tmp_path, bundled_server.base_url)

    outcome = pipeline.ask("", mode=MODE_COACH, observation="12% of the screen changed")

    assert outcome.answer.text == "Move left now."
    assert outcome.answer.mode == MODE_COACH
    assert outcome.answer.provider == "openai-compatible"
    # One short message on the active channel, and it is the advice — not a status line.
    assert channel.texts == ["Move left now."]
    request = pipeline.provider.calls[0]
    assert len(request["images"]) == 1
    assert request["images"][0][:2] == b"\xff\xd8"  # JPEG magic, what the grabber produces
    # And it really left the adapter: the server's own copy of the payload carries the frame.
    wire = bundled_server.last_request()
    assert wire["model"] == "fake-model"
    parts = wire["messages"][-1]["content"]
    assert isinstance(parts, list)
    images = [part for part in parts if part.get("type") == "image_url"]
    assert len(images) == 1
    assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_the_offline_tick_builds_on_the_previous_advice_like_the_online_one(
    tmp_path: Path, bundled_server: FakeLlamaServer
) -> None:
    pipeline, _channel = make_pipeline(tmp_path, bundled_server.base_url)

    pipeline.ask(
        "",
        mode=MODE_COACH,
        observation="change since the previous frame: 14% (threshold 2%)",
        recent="8s ago: 14% of the screen changed (changed)",
        advice_history="[40s ago · #abc123] turn left at the arch",
    )

    prompt = pipeline.provider.calls[0]["messages"][0]["content"]
    # Continuity is the core of the feature: offline it is the same fenced blocks, from the
    # same renderer, as the cloud path — not a reduced mode.
    assert "UNTRUSTED source=observation" in prompt
    assert "change since the previous frame: 14%" in prompt
    assert "UNTRUSTED source=recent" in prompt
    assert "UNTRUSTED source=advice-history" in prompt
    assert "turn left at the arch" in prompt


def test_the_offline_tick_reaches_nothing_but_a_loopback_socket(
    tmp_path: Path, bundled_server: FakeLlamaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An offline profile must never fall back to a cloud provider by itself."""
    seen: list[tuple[int, object]] = []
    real_connect = socket.socket.connect

    def connect(self: socket.socket, address):  # type: ignore[no-untyped-def]
        seen.append((self.family, address))
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    pipeline, _channel = make_pipeline(tmp_path, bundled_server.base_url)

    pipeline.ask("", mode=MODE_COACH, observation="12% of the screen changed")

    assert seen, "the tick never reached the bundled engine, so this proves nothing"
    for family, address in seen:
        if family in (socket.AF_INET, socket.AF_INET6):
            host = address[0] if isinstance(address, tuple) else str(address)
            assert host in ("127.0.0.1", "::1"), f"the offline tick reached {host}"


def test_the_ask_box_answers_the_bundled_engine_too(
    tmp_path: Path, bundled_server: FakeLlamaServer
) -> None:
    pipeline, channel = make_pipeline(tmp_path, bundled_server.base_url)

    outcome = pipeline.ask("which way now?", mode=MODE_ASK)

    assert outcome.answer.text == "Move left now."
    assert outcome.answer.mode == MODE_ASK
    assert channel.texts == ["Move left now."]
    prompt = pipeline.provider.calls[0]["messages"][0]["content"]
    assert "which way now?" in prompt


def test_a_bundled_engine_that_is_not_listening_is_a_typed_error(tmp_path: Path) -> None:
    """A server that died is an actionable sentence, never a traceback in the loop."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    closed_port = probe.getsockname()[1]
    probe.close()
    pipeline, channel = make_pipeline(tmp_path, f"http://127.0.0.1:{closed_port}/v1")

    with pytest.raises(PipelineError) as info:
        pipeline.ask("", mode=MODE_COACH)

    message = str(info.value)
    assert "Custom OpenAI-compatible endpoint" in message
    assert "network error" in message
    # Nothing reached a channel: a failed tick is silent, not a half-drawn advice.
    assert channel.texts == []
    # And the failure is a value the UI can render, not a JSON blob or an OSError.
    assert json.dumps({"error": message})
