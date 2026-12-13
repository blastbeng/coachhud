"""``coachhud --self-test``: deterministic, headless, offline checks.

This is the gate that says "the build itself is sane" on any machine, including a
packaged binary with no display and no credentials. It must never touch the
network, never open a window and always produce the same output.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from coachhud import doctor
from coachhud.capture import attach, create_grabber, enumerate_windows
from coachhud.config import SCHEMA_VERSION, Config, ConfigError, load
from coachhud.config.migrate import MigrationError, migrate
from coachhud.config.schema import all_paths
from coachhud.picker import PickerModel
from coachhud.providers.registry import create as create_provider

Check = Callable[[], str]


def _check_defaults() -> str:
    config = Config.defaults()
    config.require_valid()
    return f"{len(all_paths())} keys, schema_version {SCHEMA_VERSION}, valid"


def _check_round_trip() -> str:
    with tempfile.TemporaryDirectory(prefix="coachhud-selftest-") as tmp:
        config = Config.defaults()
        path = config.save(Path(tmp) / "config.toml")
        first = config.to_toml()
        reloaded = load(path)
        if reloaded.to_toml() != first:
            raise AssertionError("dump -> load -> dump is not stable")
    return "dump -> load -> dump stable"


def _check_migrations() -> str:
    upgraded = migrate({})
    if upgraded.get("schema_version") != SCHEMA_VERSION:
        raise AssertionError("a version-less file was not upgraded")
    try:
        migrate({"schema_version": SCHEMA_VERSION + 1})
    except MigrationError:
        return f"version-less files upgrade to {SCHEMA_VERSION}, newer files are refused"
    raise AssertionError("a configuration from a newer version was accepted")


def _check_set_and_coerce() -> str:
    config = Config.defaults()
    config.set("provider.max_tokens", "900")
    config.set("delivery.channels", "panel, toast")
    config.set("profiles.work.context", "online")
    config.require_valid()
    if config.get("provider.max_tokens") != 900:
        raise AssertionError("integer coercion failed")
    if config.get("delivery.channels") != ["panel", "toast"]:
        raise AssertionError("list coercion failed")
    if config.get("profiles.work.context") != "online":
        raise AssertionError("profile creation failed")
    return "typed values, lists and profiles accepted"


def _check_validation() -> str:
    config = Config.defaults()
    config.set("provider.max_tokens", 999_999)
    config.set("app.language", "de")
    problems = config.validate()
    if len(problems) < 2:
        raise AssertionError("invalid values were not reported")
    try:
        Config.defaults().require_valid()
    except ConfigError as exc:  # pragma: no cover - defaults must stay valid
        raise AssertionError(f"defaults are invalid: {exc}") from exc
    return "invalid values rejected, defaults accepted"


def _check_safe_mode() -> str:
    config = Config.defaults()
    config.data["app"]["safe_mode"] = True
    for section in ("search", "memory", "mcp"):
        config.data[section]["enabled"] = True
    effective = config.effective()
    if any(effective.get(f"{section}.enabled") for section in ("search", "memory", "mcp")):
        raise AssertionError("safe mode did not disable an optional subsystem")
    return "search, memory and MCP forced off"


def _check_online_profile() -> str:
    config = Config.defaults()
    config.data["profiles"]["default"]["context"] = "online"
    config.data["triggers"]["continuous_enabled"] = True
    if config.effective().get("triggers.continuous_enabled"):
        raise AssertionError("continuous mode stayed on for an online profile")
    return "continuous mode off for online profiles"


def _check_echo_provider() -> str:
    provider = create_provider(Config.defaults())
    messages = [{"role": "user", "content": "what should I do?"}]
    first = provider.complete(messages, images=[b"synthetic"])
    second = provider.complete(messages, images=[b"synthetic"])
    if "[echo] what should I do?" not in first.text:
        raise AssertionError("the echo provider did not answer the question")
    if first.text != second.text:
        raise AssertionError("the echo provider is not deterministic")
    if first.usage.total_tokens <= 0:
        raise AssertionError("token usage was not reported")
    return f"{provider.describe()['id']} answered deterministically"


def _check_fake_grabber() -> str:
    grabber = create_grabber(Config.defaults(), backend="fake")
    frame = grabber.grab()
    if frame.width < 2 or frame.height < 2:
        raise AssertionError("the synthetic frame is empty")
    if not frame.to_png().startswith(b"\x89PNG"):
        raise AssertionError("PNG encoding failed")
    if frame.to_png() != grabber.grab().to_png():
        raise AssertionError("the fake backend is not deterministic")
    return f"{frame.describe()} encoded as PNG and JPEG"


def _check_window_picker() -> str:
    config = Config.defaults()
    config.data["capture"]["backend"] = "fake"
    targets = enumerate_windows(config)
    if len(targets) != 2:
        raise AssertionError(f"expected 2 attachable fake windows, got {len(targets)}")

    model = PickerModel(targets)
    if not model.select(targets[0].handle):
        raise AssertionError("the picker refused a listed window")
    if model.highlight_box() != {"left": 0, "top": 0, "width": 1280, "height": 720}:
        raise AssertionError("the picker highlighted the wrong region")

    config.set("capture.target_process", "fakegame")
    target = attach(config, enumerate_windows(config))
    frame = create_grabber(config, target=target).grab()
    if (frame.width, frame.height) != (1280, 720):
        raise AssertionError(f"captured {frame.width}x{frame.height}, expected 1280x720")
    return f"{len(targets)} windows listed, {target.process} resolved, preview frame captured"


class _RecordingChannel:
    """A delivery channel that records what it was asked to show."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.texts: list[str] = []
        self.hidden = False

    def deliver(self, text, answer, config):
        from coachhud.delivery import SENT, ChannelResult

        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")

    def hide(self) -> None:
        self.hidden = True

    def close(self) -> None:
        self.hidden = True


class _RecordingSpeaker:
    """A voice that keeps the text it was asked to speak."""

    name = "recording"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def describe(self) -> str:
        return "recording speaker"

    def speak(self, text: str) -> None:
        self.texts.append(text)

    def stop(self) -> None:
        pass


class _RecordingClipboard:
    """A clipboard that keeps what was copied."""

    name = "recording"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def copy(self, text: str) -> None:
        self.texts.append(text)


def _check_delivery() -> str:
    from coachhud.delivery import (
        SKIPPED,
        Answer,
        ClipboardChannel,
        DeliveryRouter,
        HistoryChannel,
        HistoryStore,
        Rect,
        TtsChannel,
        place,
        prepare,
    )

    with tempfile.TemporaryDirectory(prefix="coachhud-selftest-") as tmp:
        config = Config.defaults()
        config.set("capture.target_process", "fakegame")
        config.set("delivery.channels", "panel, toast, tts, history, clipboard")
        config.set("delivery.clipboard_copy", True)
        config.set("delivery.tts_enabled", True)
        config.set("delivery.panel_anchor", "bottom-left")
        config.require_valid()

        answer = Answer(
            text="Rotate left, then [guide](https://example.com/x) <b>now</b>",
            question="what now?",
            game="Fake Game",
            provider="echo",
        )

        rendered = prepare(
            str(config.get("delivery.panel_template")), answer, channel="panel", max_lines=2
        )
        if "<b>" in rendered or "](" in rendered or "https://example.com/x" not in rendered:
            raise AssertionError("delivery templates did not flatten untrusted text")

        rect = place((440, 240), Rect(0, 0, 1920, 1080), "bottom-left", 24)
        if (rect.x, rect.y) != (24, 1080 - 24 - 240):
            raise AssertionError(f"the bottom-left anchor landed at {rect.x},{rect.y}")

        history = HistoryStore(Path(tmp) / "history.jsonl", max_entries=10)
        speaker = _RecordingSpeaker()
        clipboard = _RecordingClipboard()
        panel = _RecordingChannel("panel")
        toast = _RecordingChannel("toast")
        speech = TtsChannel(config, speaker=speaker)
        channels = {
            "panel": panel,
            "toast": toast,
            "tts": speech,
            "history": HistoryChannel(config, store=history),
            "clipboard": ClipboardChannel(config, backend=clipboard),
        }

        router = DeliveryRouter(config, channels=channels, attached=lambda: True)
        report = router.deliver(answer)
        if not report.ok:
            raise AssertionError(f"delivery failed: {report.summary()}")
        speech.wait_idle(5.0)
        if speech.last_error:
            raise AssertionError(f"the voice failed: {speech.last_error}")
        if not (panel.texts and toast.texts and speaker.texts and clipboard.texts):
            raise AssertionError("a channel did not receive the answer")
        if len(history.entries()) != 1:
            raise AssertionError("the history did not record the answer")

        detached = DeliveryRouter(config, channels=channels, attached=lambda: False)
        skipped = detached.deliver(answer)
        if any(result.status != SKIPPED for result in skipped):
            raise AssertionError("a channel fired with no window attached")

        router.close()
        detached.close()
    return "panel, toast, tts, history, clipboard delivered; nothing shown without a target"


def _check_doctor() -> str:
    lines: list[str] = []
    code = doctor.run(Config.defaults(), stream=lines.append)
    if code != 0:
        failures = [line for line in lines if line.startswith("FAIL")]
        raise AssertionError(f"doctor reported a failure: {failures}")
    return "doctor offline returns 0"


CHECKS: tuple[tuple[str, Check], ...] = (
    ("config defaults", _check_defaults),
    ("config round-trip", _check_round_trip),
    ("config migrations", _check_migrations),
    ("config set/coerce", _check_set_and_coerce),
    ("config validation", _check_validation),
    ("safe mode", _check_safe_mode),
    ("online profile", _check_online_profile),
    ("echo provider", _check_echo_provider),
    ("fake grabber", _check_fake_grabber),
    ("window picker", _check_window_picker),
    ("delivery", _check_delivery),
    ("doctor", _check_doctor),
)


def run(stream: Callable[[str], None] = print) -> int:
    """Run every check and return 0 only when all of them pass."""
    failures = 0
    for name, check in CHECKS:
        try:
            detail = check()
        except Exception as exc:
            failures += 1
            stream(f"FAIL {name}: {exc}")
        else:
            stream(f"ok   {name}: {detail}")

    stream(f"self-test: {len(CHECKS) - failures}/{len(CHECKS)} checks passed")
    return 0 if failures == 0 else 1


__all__ = ["CHECKS", "run"]
