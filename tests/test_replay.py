"""The replay harness: a recording drives the real loop with no display and no network.

These tests are the contract's "proof, not opinions" for the coaching loop on footage: a
scripted frame sequence, a fake clock, the offline provider. They assert on what the loop
*emitted* — the advice log, the prompt each advice was rendered from, the fingerprints —
never on an internal flag.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from coachhud.capture import (
    ReplayError,
    ReplayExhausted,
    ReplayGrabber,
    create_replay_grabber,
    frame_paths,
    frames_directory,
)
from coachhud.capture.factory import create_grabber
from coachhud.config import Config, ConfigError
from coachhud.replay import (
    ADVICE_LOG,
    REPORT_FILE,
    ReplayUnavailable,
    fingerprint,
    run_coach,
    run_replay,
)


def _write_frames(folder: Path, count: int, *, size: tuple[int, int] = (160, 90)) -> Path:
    """Write ``count`` distinguishable frames, newest last, into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        image = Image.new("RGB", size, (index * 20 % 256, 40, 90))
        image.save(folder / f"frame{index}.png", format="PNG")
    return folder


def make_config(**overrides: object) -> Config:
    """Return a validated configuration with the given dotted overrides."""
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    config.require_validation: object = None  # keep attribute access obvious for readers
    config.require_valid()
    return config


# --------------------------------------------------------------- the recording


def test_the_frames_are_played_in_natural_order(tmp_path) -> None:
    folder = _write_frames(tmp_path / "clip", 12)
    names = [path.name for path in frame_paths(folder)]
    assert names[:3] == ["frame0.png", "frame1.png", "frame2.png"]
    # frame10 sorts after frame9 because the number is compared as a number.
    assert names[-1] == "frame11.png"
    assert names.index("frame10.png") < names.index("frame11.png")


def test_a_corpus_entry_and_its_frames_folder_mean_the_same_recording(tmp_path) -> None:
    entry = tmp_path / "arpg" / "poe2"
    _write_frames(entry / "frames", 4)
    assert frames_directory(entry) == entry / "frames"
    assert frames_directory(entry / "frames") == entry / "frames"
    assert len(frame_paths(entry)) == 4


def test_a_folder_without_frames_is_a_typed_error(tmp_path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert frame_paths(empty) == ()
    grabber = create_replay_grabber(empty, fps=1.0)
    assert grabber.available() is False
    with pytest.raises(ReplayError, match="holds no frames"):
        grabber.grab()


def test_the_grabber_plays_one_frame_per_grab_at_frame_time(tmp_path) -> None:
    grabber = ReplayGrabber(_write_frames(tmp_path / "clip", 3), fps=2.0)
    first = grabber.grab()
    second = grabber.grab()
    # Frame time, not wall clock: two runs of one recording must agree exactly.
    assert (first.captured_at, second.captured_at) == (0.0, 0.5)
    assert first.source == "replay:frame0.png"
    assert grabber.position == 2
    grabber.grab()
    assert grabber.exhausted is True
    with pytest.raises(ReplayExhausted, match="ended after 3 frame"):
        grabber.grab()


def test_the_grabber_downscales_like_the_live_path(tmp_path) -> None:
    grabber = ReplayGrabber(_write_frames(tmp_path / "clip", 1, size=(640, 360)), max_width=320)
    frame = grabber.grab()
    assert (frame.width, frame.height) == (320, 180)


def test_seek_follows_the_clock_instead_of_the_asks(tmp_path) -> None:
    grabber = ReplayGrabber(_write_frames(tmp_path / "clip", 10), fps=1.0)
    grabber.seek(7)
    assert grabber.grab().source == "replay:frame7.png"
    grabber.seek(99)  # past the end is clamped, never an index error
    assert grabber.exhausted is True


def test_the_replay_backend_cannot_be_selected_from_the_configuration_alone() -> None:
    with pytest.raises(Exception, match="replay backend plays a recorded frame directory"):
        create_grabber(Config.defaults(), backend="replay")


# ---------------------------------------------------------------- fingerprints


def test_the_fingerprint_ignores_case_punctuation_and_spacing() -> None:
    assert fingerprint("Turn left at the arch.") == fingerprint("  turn LEFT at  the arch ")
    assert fingerprint("Turn left") != fingerprint("Turn right")


# ------------------------------------------------------------------ the loop


def test_a_recording_produces_advice_with_prompts_timings_and_fingerprints(tmp_path) -> None:
    config = make_config(triggers__continuous_interval_s=5, triggers__continuous_max_asks=10)
    out = tmp_path / "out"
    report = run_replay(config, _write_frames(tmp_path / "clip", 12), fps=1.0, out=out)

    assert report.frames == 12
    assert len(report.advisories) >= 2
    lines = [
        json.loads(line)
        for line in (out / ADVICE_LOG).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) == len(report.advisories)
    first = lines[0]
    assert first["frame"].endswith("x90")
    assert first["fingerprint"] == fingerprint(first["advice"])
    assert first["latency_ms"] >= 0
    assert "You are CoachHUD" in first["prompt"]
    payload = json.loads((out / REPORT_FILE).read_text(encoding="utf-8"))
    assert payload["advisories"] == len(report.advisories)
    assert payload["frames"] == 12


def test_the_second_advice_sees_the_first_one_in_its_prompt(tmp_path) -> None:
    """Continuity, the core of the feature: advice two builds on advice one."""
    config = make_config(triggers__continuous_interval_s=5, triggers__continuous_max_asks=10)
    report = run_replay(
        config, _write_frames(tmp_path / "clip", 12), fps=1.0, out=tmp_path / "out"
    )
    assert len(report.advisories) >= 2
    first, second = report.advisories[0], report.advisories[1]
    assert first.advice.strip()
    assert first.advice in second.prompt
    assert report.continuity >= 1


def test_identical_advice_is_recorded_as_a_repeat_with_its_original(tmp_path) -> None:
    """The echo provider repeats itself: the log must say so, not hide it."""
    config = make_config(triggers__continuous_interval_s=5, triggers__continuous_max_asks=10)
    report = run_replay(
        config, _write_frames(tmp_path / "clip", 12), fps=1.0, out=tmp_path / "out"
    )
    assert report.repeats >= 1
    repeated = [advice for advice in report.advisories if advice.duplicated]
    assert repeated[0].repeat_of == 1


def test_two_runs_of_one_recording_agree(tmp_path) -> None:
    config = make_config(triggers__continuous_interval_s=5, triggers__continuous_max_asks=10)
    frames = _write_frames(tmp_path / "clip", 8)
    first = run_replay(config, frames, fps=1.0, out=tmp_path / "a")
    second = run_replay(config, frames, fps=1.0, out=tmp_path / "b")
    # Timings are wall clock and may differ by a millisecond; what the loop concluded must not.
    assert [(a.frame, a.fingerprint, a.prompt) for a in first.advisories] == [
        (b.frame, b.fingerprint, b.prompt) for b in second.advisories
    ]


def test_a_missing_recording_is_a_pending_reason_not_a_crash(tmp_path) -> None:
    with pytest.raises(ReplayUnavailable, match="no footage available"):
        run_replay(Config.defaults(), tmp_path / "nope", out=tmp_path / "out")


def test_the_headless_loop_ticks_against_the_synthetic_grabber(tmp_path) -> None:
    config = make_config(triggers__continuous_interval_s=5)
    report = run_coach(config, ticks=2, out=tmp_path / "out")
    assert len(report.advisories) == 2
    assert report.provider == "echo"
    assert (tmp_path / "out" / ADVICE_LOG).is_file()


def test_the_replay_never_reaches_the_network_or_the_memory_store(tmp_path, monkeypatch) -> None:
    """A replay is reproducible: search, memory and MCP are off for every ask."""
    import coachhud.pipeline.runner as runner

    seen: list[dict[str, object]] = []
    original = runner.Pipeline.ask

    def spy(self, question="", **kwargs):  # type: ignore[no-untyped-def]
        seen.append(dict(kwargs))
        return original(self, question, **kwargs)

    monkeypatch.setattr(runner.Pipeline, "ask", spy)
    config = make_config(triggers__continuous_interval_s=5)
    run_replay(config, _write_frames(tmp_path / "clip", 6), fps=1.0, out=tmp_path / "out")
    assert seen
    assert all(item["search"] is False for item in seen)
    assert all(item["memory"] is False for item in seen)
    assert all(item["tools"] is False for item in seen)


def test_an_invalid_interval_is_rejected_by_the_configuration(tmp_path) -> None:
    with pytest.raises(ConfigError):
        make_config(triggers__continuous_interval_s=-1)
