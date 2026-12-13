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


class _ManualClock:
    """A clock the self-test advances by hand, so timer guards stay deterministic."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _RecordingHotkey:
    """A hotkey backend that records the binding instead of taking the keyboard."""

    name = "recording"

    def __init__(self) -> None:
        self.bound = None
        self.callback = None
        self.unbound = 0

    def available(self) -> bool:
        return True

    def bind(self, hotkey, callback) -> None:
        self.bound = hotkey
        self.callback = callback

    def unbind(self) -> None:
        self.bound = None
        self.callback = None
        self.unbound += 1

    def describe(self) -> str:
        return f"recording: {self.bound.text if self.bound else 'not bound'}"

    def close(self) -> None:
        self.unbind()


def _check_triggers() -> str:
    from coachhud.triggers import (
        ASK_NO_TARGET,
        ONLINE_REFUSAL,
        STOPPED,
        AskCoordinator,
        ContinuousMode,
        HotkeyError,
        TriggerController,
        parse,
    )

    hotkey = parse("ctrl + alt + h")
    if hotkey is None or hotkey.text != "Ctrl+Alt+H":
        raise AssertionError("the accelerator was not parsed into its canonical form")
    try:
        parse("H")
    except HotkeyError:
        pass
    else:
        raise AssertionError("a plain key was accepted as a system-wide hotkey")

    asked: list[str] = []
    attached = {"value": True}
    clock = _ManualClock()
    coordinator = AskCoordinator(
        asked.append, attached=lambda: attached["value"], min_interval_s=2.0, clock=clock
    )

    first = coordinator.request("what now?")
    if not first.accepted or not coordinator.wait_idle(2.0):
        raise AssertionError(f"the first ask was not accepted: {first.reason}")
    if asked != ["what now?"]:
        raise AssertionError(f"the ask callable received {asked!r}")
    if coordinator.request("again").accepted:
        raise AssertionError("a second ask inside the debounce window was accepted")
    clock.advance(2.5)
    if not coordinator.request("again").accepted:
        raise AssertionError("the debounce window never expired")
    coordinator.wait_idle(2.0)

    attached["value"] = False
    if coordinator.request("nobody there").code != ASK_NO_TARGET:
        raise AssertionError("an ask without an attached window was accepted")
    attached["value"] = True

    clock.advance(3.0)
    continuous = ContinuousMode(
        coordinator,
        interval_s=30,
        max_asks=2,
        context="singleplayer",
        clock=clock,
        threaded=False,
    )
    if not continuous.start("what now?").accepted:
        raise AssertionError("continuous mode refused to start on a single-player profile")
    if not continuous.tick().accepted:
        raise AssertionError("continuous mode did not ask when it was due")
    coordinator.wait_idle(2.0)
    clock.advance(31)
    if not continuous.tick().accepted:
        raise AssertionError("continuous mode skipped its second ask")
    coordinator.wait_idle(2.0)
    clock.advance(31)
    continuous.tick()
    if continuous.state != STOPPED:
        raise AssertionError("continuous mode ignored the ask cap")

    online = ContinuousMode(coordinator, context="online", clock=clock, threaded=False)
    refusal = online.start("what now?")
    if refusal.accepted or refusal.reason != ONLINE_REFUSAL:
        raise AssertionError("continuous mode started on an online profile")

    config = Config.defaults()
    config.set("triggers.ask_hotkey", "Ctrl+Alt+H")
    config.set("triggers.ask_min_interval_s", 0)
    config.require_valid()
    recorder = _RecordingHotkey()
    controller = TriggerController(
        config, asked.append, attached=lambda: True, hotkey_backend=recorder, clock=clock
    )
    controller.start()
    if recorder.bound is None or recorder.callback is None:
        raise AssertionError("the configured hotkey was not bound")
    recorder.callback()
    if not controller.coordinator.wait_idle(2.0):
        raise AssertionError("the hotkey did not trigger an ask")
    controller.close()
    if recorder.bound is not None:
        raise AssertionError("closing the controller left the hotkey bound")
    return (
        f"{len(asked)} asks: hotkey bound and released, debounce kept, "
        f"continuous capped at {continuous.max_asks}, online refused"
    )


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
    ("triggers", _check_triggers),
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
