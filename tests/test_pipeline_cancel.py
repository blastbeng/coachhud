"""Stopping an ask that is already running, without a half-written answer.

One request in flight is only usable if the player can end it: a slow CPU-only
generation, a provider that hangs until its timeout or a tool round that is going
nowhere must stop from one control, and the stop must leave the panel, the history and
the memory exactly as they were. These tests drive the pipeline with a provider that
blocks until it is cancelled, so nothing here needs a network or a display.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from coachhud.capture import FakeGrabber
from coachhud.config import Config
from coachhud.delivery import SENT, ChannelResult, DeliveryRouter
from coachhud.pipeline import Pipeline, PipelineBusy, PipelineCancelled, RequestLog
from coachhud.providers import Completion, Usage
from coachhud.providers.cancel import CancelToken, RequestCancelled
from coachhud.providers.transport import HttpTransport


class BlockingProvider:
    """Answers only after the request is cancelled, the way a hanging socket does."""

    id = "blocking"
    model = "blocking-1"
    text_only = False

    def __init__(self, token: CancelToken, released: threading.Event | None = None) -> None:
        self.token = token
        self.started = threading.Event()
        self.returned = threading.Event()
        self.asked = 0
        self.release = released or threading.Event()

    def describe(self) -> dict[str, str]:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        self.asked += 1
        self.started.set()
        # A real transport blocks in the socket and only notices at its next boundary;
        # the fake blocks on the very token the interface sets.
        deadline = time.monotonic() + 5
        while not self.token.cancelled and time.monotonic() < deadline:
            self.release.wait(0.01)
        self.returned.set()
        return Completion(text="Turn left at the arch.", usage=Usage(10, 4), model="blocking-1")


class RecordingChannel:
    """A channel that records what it was asked to show."""

    name = "panel"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def deliver(self, text, answer, config):
        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")


def cancelled_ask(pipeline, question: str = "first") -> None:
    """Run one ask that the test cancels from another thread."""
    with pytest.raises(PipelineCancelled):
        pipeline.ask(question, include_frame=False)


def make_config(tmp_path: Path) -> Config:
    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("pipeline.history_turns", 0)
    config.set("pipeline.log_requests", True)
    config.set("memory.autocapture", True)
    config.require_valid()
    return config


def make_pipeline(tmp_path: Path, config: Config, provider, token: CancelToken):
    channel = RecordingChannel()
    router = DeliveryRouter(config, channels={"panel": channel}, attached=lambda: True)
    log = RequestLog(tmp_path / "requests.jsonl", max_entries=10)
    pipeline = Pipeline(
        config,
        provider=provider,
        grabber=FakeGrabber(321, 181),
        router=router,
        request_log=log,
        cancel_token=token,
    )
    return pipeline, channel, log


def test_a_cancel_stops_the_request_and_delivers_nothing(tmp_path) -> None:
    token = CancelToken()
    provider = BlockingProvider(token)
    config = make_config(tmp_path)
    pipeline, channel, log = make_pipeline(tmp_path, config, provider, token)

    failures: list[BaseException] = []

    def run() -> None:
        try:
            pipeline.ask("what now?", include_frame=False)
        except BaseException as exc:  # the assertion below names what came back
            failures.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert provider.started.wait(5), "the request never reached the provider"
    assert pipeline.cancel() is True, "there was a request in flight to stop"
    assert provider.returned.wait(5), "the provider was not released by the cancel"
    worker.join(5)

    assert not worker.is_alive(), "a cancelled request left its worker running"
    assert len(failures) == 1 and isinstance(failures[0], PipelineCancelled)
    assert channel.texts == [], "a cancelled answer was delivered"
    assert not pipeline.busy, "the busy flag was not released"
    # The history and the memory are untouched: a request that was stopped never
    # happened as far as the coach's continuity is concerned.
    assert pipeline.last is None
    lines = log.entries()
    assert len(lines) == 1 and lines[0]["state"] == "cancelled"
    assert lines[0]["answer_chars"] == 0


def test_the_busy_flag_is_free_again_for_the_next_ask(tmp_path) -> None:
    token = CancelToken()
    provider = BlockingProvider(token)
    config = make_config(tmp_path)
    pipeline, channel, _ = make_pipeline(tmp_path, config, provider, token)

    worker = threading.Thread(target=cancelled_ask, args=(pipeline,), daemon=True)
    worker.start()
    assert provider.started.wait(5)
    assert pipeline.cancel()
    worker.join(5)
    assert not pipeline.busy

    # The same token is armed again: a stale cancel cannot kill the request that follows.
    provider.release.set()
    outcome = pipeline.ask("second", include_frame=False)
    assert outcome.text == "Turn left at the arch."
    assert channel.texts == ["Turn left at the arch."]


def test_cancelling_with_nothing_in_flight_says_so(tmp_path) -> None:
    token = CancelToken()
    provider = BlockingProvider(token)
    pipeline, _, _ = make_pipeline(tmp_path, make_config(tmp_path), provider, token)
    assert pipeline.cancel() is False
    assert not token.cancelled


def test_a_token_cancelled_before_the_ask_does_not_kill_it(tmp_path) -> None:
    # The interface may have kept the token from a previous request; clearing it at the
    # start of every ask is what keeps a late stop from hitting the wrong request.
    token = CancelToken()
    token.cancel()
    provider = BlockingProvider(token)
    provider.release.set()
    pipeline, _, _ = make_pipeline(tmp_path, make_config(tmp_path), provider, token)
    assert pipeline.ask("still here", include_frame=False).text == "Turn left at the arch."


def test_a_busy_pipeline_still_refuses_a_second_caller(tmp_path) -> None:
    token = CancelToken()
    provider = BlockingProvider(token)
    pipeline, _, _ = make_pipeline(tmp_path, make_config(tmp_path), provider, token)
    worker = threading.Thread(target=cancelled_ask, args=(pipeline,), daemon=True)
    worker.start()
    assert provider.started.wait(5)
    with pytest.raises(PipelineBusy):
        pipeline.ask("second", include_frame=False)
    pipeline.cancel()
    worker.join(5)


def test_the_transport_refuses_to_send_a_cancelled_request() -> None:
    token = CancelToken()
    token.cancel()
    transport = HttpTransport(cancel=token)
    with pytest.raises(RequestCancelled):
        transport.post_json("https://provided.invalid/v1/chat", provider="fake", payload={})
    with pytest.raises(RequestCancelled):
        transport.get_json("https://provided.invalid/v1/models", provider="fake")


def test_the_transport_waits_out_no_backoff_for_a_cancelled_request() -> None:
    # The jitter sleep is part of the request: a stop must not sit it out.
    token = CancelToken()
    transport = HttpTransport(jitter=lambda: 5.0, cancel=token)

    def stop_soon() -> None:
        token.cancel()

    timer = threading.Timer(0.05, stop_soon)
    timer.start()
    started = time.monotonic()
    with pytest.raises(RequestCancelled):
        transport._sleep()
    elapsed = time.monotonic() - started
    timer.join()
    assert elapsed < 2.0, "the backoff was not interruptible"
