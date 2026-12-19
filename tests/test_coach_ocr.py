"""The optional local OCR pass: reading the frame's text before the request.

The pass is never a requirement: the vision model still reads the screenshot on its own,
and its reading wins when it arrives. These tests prove the three states of the engine
(usable, needs setup, disabled), that the local reading reaches ``{{observation}}``, that
the model can disagree, and that a broken pass never stops the coaching loop.
"""

from __future__ import annotations

import sys
import types

import pytest
from PIL import Image, ImageDraw

from coachhud import doctor
from coachhud.capture.base import Frame
from coachhud.config import Config
from coachhud.triggers import AskCoordinator, ContinuousMode
from coachhud.triggers import ocr as ocr_module
from coachhud.triggers.ocr import (
    TEXT_CHARS,
    OcrUnavailable,
    Reading,
    TesseractReader,
    build_reader,
    classify_scene,
    engine_state,
    reading_from_text,
)
from coachhud.triggers.policy import CoachingPolicy


class ManualClock:
    """A clock advanced by the test, so timers are deterministic."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def frame(colour: int = 0, *, marker: int = 0) -> Image.Image:
    """Return a deterministic frame; ``marker`` moves a HUD-sized block across it."""
    image = Image.new("RGB", (320, 180), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    draw.rectangle([(0, 0), (320, 60)], fill=(40 + colour % 60, 60, 90))
    if marker:
        left = (marker * 40) % 280
        draw.rectangle([(left, 130), (left + 40, 170)], fill=(210, 210, 210))
    return image


# ------------------------------------------------------------------ the reading


def test_a_quest_log_line_becomes_a_scene_label_and_text() -> None:
    reading = reading_from_text("  QUESTS\nFind the smith; 0/3 wolves killed  ")
    assert reading.text == "QUESTS Find the smith; 0/3 wolves killed"
    assert reading.scene == "quest log"
    assert not reading.empty
    assert reading.line() == ("scene: quest log · text: QUESTS Find the smith; 0/3 wolves killed")


@pytest.mark.parametrize(
    ("text", "scene"),
    [
        ("PAUSED\nResume   Quit", "pause menu"),
        ("Main Menu\nNew Game", "main menu"),
        ("Settings\nAudio controls apply", "settings menu"),
        ("Inventory  12/40", "inventory"),
        ("Tutorial: press Space to jump", "tutorial"),
        ("Level Up! 1 skill point", "level up"),
    ],
)
def test_scene_classification_is_deterministic(text: str, scene: str) -> None:
    assert classify_scene(text) == scene


def test_text_without_a_known_screen_has_no_invented_label() -> None:
    assert classify_scene("87 84 40") == ""
    assert reading_from_text("   \n  ").empty
    long = reading_from_text("word " * 200)
    assert len(long.text) == TEXT_CHARS
    assert long.text.startswith("word word")


# ------------------------------------------------------------------ the engine


def test_a_missing_extra_is_needs_setup_and_not_a_crash(monkeypatch) -> None:
    monkeypatch.setattr(ocr_module, "find_spec", lambda name: None)
    usable, detail = engine_state()
    assert usable is False
    assert detail.startswith("needs setup:")
    assert "[ocr]" in detail


def test_a_missing_tesseract_binary_is_needs_setup(monkeypatch) -> None:
    monkeypatch.setattr(ocr_module, "find_spec", lambda name: object())
    monkeypatch.setattr(ocr_module.shutil, "which", lambda name: None)
    usable, detail = engine_state()
    assert usable is False
    assert "tesseract" in detail and "PATH" in detail


def test_an_installed_engine_reports_itself(monkeypatch) -> None:
    monkeypatch.setattr(ocr_module, "find_spec", lambda name: object())
    monkeypatch.setattr(ocr_module.shutil, "which", lambda name: "/usr/bin/tesseract")
    usable, detail = engine_state()
    assert usable is True
    assert "tesseract" in detail


def test_the_reader_is_built_only_when_enabled_and_usable(monkeypatch) -> None:
    monkeypatch.setattr(ocr_module, "engine_state", lambda: (False, "needs setup: absent"))
    assert build_reader(True, "eng") is None
    assert build_reader(False, "eng") is None

    monkeypatch.setattr(ocr_module, "engine_state", lambda: (True, "ready"))
    reader = build_reader(True, "eng ita")
    assert isinstance(reader, TesseractReader)
    assert reader.languages == "eng ita"
    assert build_reader(False, "eng") is None


def test_the_reader_reads_a_frame_through_the_local_binding(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_image_to_string(image, **kwargs):
        seen["image"] = image
        seen["lang"] = kwargs.get("lang")
        return "QUEST\nFind the smith"

    monkeypatch.setitem(
        sys.modules, "pytesseract", types.SimpleNamespace(image_to_string=fake_image_to_string)
    )
    image = frame()
    reading = TesseractReader("eng ita").read(image)
    assert seen["image"] is image
    assert seen["lang"] == "eng ita"
    assert reading.scene == "quest log"
    assert "Find the smith" in reading.text


def test_a_missing_binding_or_a_failing_binary_is_typed(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    with pytest.raises(OcrUnavailable) as missing:
        TesseractReader().read(frame())
    assert "needs setup" in str(missing.value)

    def broken(image, **kwargs):
        raise RuntimeError("language pack ita not installed")

    monkeypatch.setitem(sys.modules, "pytesseract", types.SimpleNamespace(image_to_string=broken))
    with pytest.raises(OcrUnavailable) as failed:
        TesseractReader().read(frame())
    assert "language pack" in str(failed.value)


# ------------------------------------------------------------------ the policy


def test_the_local_reading_reaches_the_observation_and_the_window() -> None:
    policy = CoachingPolicy(change_threshold=0.0, warmup_frames=0, min_gap_s=0)
    reading = Reading(text="Find the smith; 0/3 wolves killed", scene="quest log")
    policy.observe(frame(0), 0.0, ocr=reading)
    policy.observe(frame(1, marker=1), 4.0)

    now = policy.observation_text(8.0)
    # The newest frame had no local pass; the earlier one kept the reading it was given
    # with, marked as local so the prompt can say where it came from.
    earlier = policy.recent_text(8.0)
    assert "scene: quest log" in earlier
    assert "Find the smith" in earlier
    assert "nothing was read on the previous frame" in now

    policy.observe(frame(2, marker=2), 8.0, ocr=reading)
    current = policy.observation_text(12.0)
    assert "scene, read locally on this frame: quest log" in current
    assert "text read locally on this frame: Find the smith" in current


def test_the_model_reading_replaces_the_local_one() -> None:
    policy = CoachingPolicy(change_threshold=0.0, warmup_frames=0, min_gap_s=0)
    policy.observe(frame(0), 0.0, ocr=Reading(text="87", scene="inventory"))
    policy.note_seen("boss arena", "Boss at 40%", 1.0)
    current = policy.observation_text(2.0)
    assert "scene, as read on the previous frame: boss arena" in current
    assert "text read on the previous frame: Boss at 40%" in current
    assert "inventory" not in current
    assert "87" not in current


def test_a_text_only_change_under_the_pixel_threshold_reaches_the_decision() -> None:
    """Visible text is part of the change signal, and the change must still settle."""
    policy = CoachingPolicy(change_threshold=0.02, warmup_frames=1, min_gap_s=0)
    policy.observe(frame(0), 0.0, ocr=Reading(text="Health 87"))
    # Identical pixels, different readable text: under the pixel threshold but a real change.
    first = policy.observe(frame(0), 4.0, ocr=Reading(text="Health 84"))
    assert first.changed is True
    assert not first.advise and "debounce" in first.reason
    # The new text persists for the second observation, so the debounce confirms it.
    confirmed = policy.observe(frame(0), 8.0, ocr=Reading(text="Health 84"))
    assert confirmed.changed is not False
    assert confirmed.advise


def test_a_blinking_cursor_with_identical_text_is_still_static() -> None:
    """A sub-threshold pixel flicker with the same readable text is ignored."""
    policy = CoachingPolicy(change_threshold=0.02, warmup_frames=0, min_gap_s=0, debounce_ticks=1)
    base = frame(0)
    blink = base.copy()
    blink.putpixel((5, 5), (255, 255, 255))
    policy.observe(base, 0.0, ocr=Reading(text="Health 87"))
    decision = policy.observe(blink, 4.0, ocr=Reading(text="Health 87"))
    assert decision.changed is False
    assert not decision.advise


def test_a_transient_text_change_that_reverts_is_not_advice() -> None:
    """A text change must persist across the debounce window like a pixel change."""
    policy = CoachingPolicy(change_threshold=0.02, warmup_frames=1, min_gap_s=0)
    policy.observe(frame(0), 0.0, ocr=Reading(text="Health 87"))
    flicker = policy.observe(frame(0), 4.0, ocr=Reading(text="Health 84"))
    assert not flicker.advise
    reverted = policy.observe(frame(0), 8.0, ocr=Reading(text="Health 87"))
    assert not reverted.advise and "did not persist" in reverted.reason


# ------------------------------------------------------------------ the loop


def test_the_loop_hands_the_local_reading_to_the_prompt() -> None:
    clock = ManualClock()
    captured: list[dict[str, object]] = []

    def ask(question: str, **options: object) -> str:
        captured.append(dict(options))
        return "Turn left at the arch."

    coordinator = AskCoordinator(ask, attached=lambda: True, min_interval_s=0.0, clock=clock)
    policy = CoachingPolicy(change_threshold=0.0, warmup_frames=0, min_gap_s=0, clock=clock)
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=lambda: Frame(image=frame(0), source="fake"),
        policy=policy,
        ocr=lambda image: Reading(text="Find the smith", scene="quest log"),
    )
    mode.start()
    clock.advance(4)
    assert mode.tick().accepted
    assert coordinator.wait_idle(2.0)

    observation = str(captured[0]["observation"])
    assert "scene, read locally on this frame: quest log" in observation
    assert "text read locally on this frame: Find the smith" in observation
    assert coordinator.wait_idle(2.0)


def test_a_failing_ocr_pass_never_stops_the_loop() -> None:
    clock = ManualClock()
    asked: list[str] = []
    calls: list[int] = []

    def ask(question: str, **options: object) -> str:
        asked.append(question)
        return "Turn left."

    def broken(image):
        calls.append(1)
        raise OcrUnavailable("tesseract failed: missing language pack")

    coordinator = AskCoordinator(ask, attached=lambda: True, min_interval_s=0.0, clock=clock)
    policy = CoachingPolicy(change_threshold=0.0, warmup_frames=0, min_gap_s=0, clock=clock)
    mode = ContinuousMode(
        coordinator,
        interval_s=4,
        clock=clock,
        threaded=False,
        probe=lambda: Frame(image=frame(0), source="fake"),
        policy=policy,
        ocr=broken,
    )
    mode.start()
    clock.advance(4)
    assert mode.tick().accepted
    assert coordinator.wait_idle(2.0)
    assert len(asked) == 1

    # The broken pass is dropped for the rest of the sitting instead of failing every tick.
    mode.policy.note_advice("Turn left.") if mode.policy is not None else None
    policy.reset()
    mode.start()
    clock.advance(4)
    mode.tick()
    coordinator.wait_idle(2.0)
    assert len(calls) == 1


# ------------------------------------------------------------------ doctor


def test_the_doctor_names_the_three_ocr_states(monkeypatch) -> None:
    config = Config.defaults()
    config.set("coach.ocr_enabled", False)
    result = doctor._check_ocr(config)
    assert result.status == doctor.SKIP
    assert "coach.ocr_enabled" in result.detail

    config.set("coach.ocr_enabled", True)
    monkeypatch.setattr(
        ocr_module, "engine_state", lambda: (False, "needs setup: the [ocr] extra is missing")
    )
    result = doctor._check_ocr(config)
    assert result.status == doctor.WARN
    assert "needs setup" in result.detail
    assert "model still reports" in result.detail

    monkeypatch.setattr(
        ocr_module, "engine_state", lambda: (True, "pytesseract with tesseract on PATH")
    )
    config.set("coach.ocr_languages", "eng ita")
    result = doctor._check_ocr(config)
    assert result.status == doctor.PASS
    assert "languages: eng ita" in result.detail


def test_safe_mode_disables_the_local_ocr_pass_with_a_named_reason() -> None:
    config = Config.defaults()
    config.set("app.safe_mode", True)
    effective = config.effective()
    assert effective.get("coach.ocr_enabled") is False
    result = doctor._check_ocr(effective)
    assert result.status == doctor.SKIP
    assert "safe mode forces it off" in result.detail
