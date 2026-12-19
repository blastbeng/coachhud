"""The replay harness: a recording drives the real loop with no display and no network.

These tests are the contract's "proof, not opinions" for the coaching loop on footage: a
scripted frame sequence, a fake clock, the offline provider. They assert on what the loop
*emitted* — the advice log, the prompt each advice was rendered from, the fingerprints —
never on an internal flag.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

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
    CorpusMetadataError,
    ReplayUnavailable,
    fingerprint,
    read_corpus_meta,
    run_coach,
    run_replay,
    sequence_digest,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "coach-replay.py"


def _replay_script():
    """Import the harness script so its messages are asserted, not copied."""
    spec = importlib.util.spec_from_file_location("coach_replay", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_frames(folder: Path, count: int, *, size: tuple[int, int] = (160, 90)) -> Path:
    """Write ``count`` distinguishable frames, newest last, into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        image = Image.new("RGB", size, (index * 20 % 256, 40, 90))
        image.save(folder / f"frame{index}.png", format="PNG")
    return folder


def _write_changing_frames(folder: Path, count: int, *, size: tuple[int, int] = (160, 90)) -> Path:
    """Write ``count`` frames that persist as changes, one after another.

    Alternating black and white clears the change threshold on every pair, but it is the
    definition of a one-frame flicker: the debounce ignores it, and a cooldown test that used
    it would be testing silence. Eight vertical bands encode the frame number in brightness,
    so every frame differs from the one before it and from the first frame by well over the
    threshold. Frames that merely drift in hue do not work: the detector compares luminance,
    where a step of twenty in red is a step of six.
    """
    folder.mkdir(parents=True, exist_ok=True)
    band = max(1, size[0] // 8)
    for index in range(count):
        image = Image.new("RGB", size, (0, 0, 0))
        draw = ImageDraw.Draw(image)
        for bit in range(8):
            if index & (1 << bit):
                draw.rectangle(
                    [(bit * band, 0), ((bit + 1) * band - 1, size[1] - 1)],
                    fill=(240, 240, 240),
                )
        image.save(folder / f"frame{index}.png", format="PNG")
    return folder


def make_config(**overrides: object) -> Config:
    """Return a validated configuration with the given dotted overrides."""
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    config.require_valid()
    return config


class ScriptedProvider:
    """A vision-capable model with canned advice, one line per call.

    The echo provider repeats the question, so it cannot prove continuity or dedupe: every
    advisory would be the same sentence. This one answers from a list and then repeats its
    last line, which is exactly the scripted sequence the contract asks for.
    """

    id = "scripted"
    model = "scripted-1"
    text_only = False

    def __init__(self, texts: list[str]) -> None:
        self.texts = list(texts)
        self.calls = 0

    def describe(self) -> dict[str, str]:
        return {"id": self.id, "model": self.model}

    def complete(self, messages, images=None, tools=None, params=None):
        from coachhud.providers import Completion, Usage

        index = min(self.calls, len(self.texts) - 1)
        self.calls += 1
        return Completion(
            text=self.texts[index],
            usage=Usage(100, 20),
            latency_ms=1,
            model=self.model,
        )


def fast(config: Config) -> Config:
    """Make a short clip produce advice on every change, with the shipped policy intact."""
    for key, value in {
        "coach.warmup_frames": 0,
        "coach.advice_min_gap_s": 0,
        "coach.fingerprint_ttl_s": 600,
    }.items():
        config.set(key, value)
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
    config = fast(make_config(coach__tick_interval_s=5, coach__max_asks=10))
    out = tmp_path / "out"
    scripted = ScriptedProvider(["Turn left at the arch.", "Block, do not dodge."])
    report = run_replay(
        config, _write_frames(tmp_path / "clip", 12), fps=1.0, out=out, provider=scripted
    )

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
    config = fast(make_config(coach__tick_interval_s=5, coach__max_asks=10))
    scripted = ScriptedProvider(["Turn left at the arch.", "Block, do not dodge."])
    report = run_replay(
        config,
        _write_frames(tmp_path / "clip", 12),
        fps=1.0,
        out=tmp_path / "out",
        provider=scripted,
    )
    assert len(report.advisories) >= 2
    first, second = report.advisories[0], report.advisories[1]
    assert first.advice.strip()
    assert first.advice in second.prompt
    assert report.continuity >= 1


def test_a_repeated_advice_is_suppressed_instead_of_delivered_twice(tmp_path) -> None:
    """The model repeating itself is a defect the policy must catch, not a log entry."""
    config = fast(make_config(coach__tick_interval_s=5, coach__max_asks=10))
    scripted = ScriptedProvider(
        ["Turn left at the arch.", "Turn left at the arch.", "Block instead."]
    )
    report = run_replay(
        config,
        _write_frames(tmp_path / "clip", 12),
        fps=1.0,
        out=tmp_path / "out",
        provider=scripted,
    )
    assert report.suppressed >= 1
    assert report.repeats == 0
    fingerprints = [advice.fingerprint for advice in report.advisories]
    assert len(fingerprints) == len(set(fingerprints))


def test_two_runs_of_one_recording_agree(tmp_path) -> None:
    config = make_config(coach__tick_interval_s=5, coach__max_asks=10)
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
    config = make_config(coach__tick_interval_s=5, coach__warmup_frames=0)
    scripted = ScriptedProvider(["Turn left at the arch.", "Block, do not dodge."])
    report = run_coach(config, ticks=2, out=tmp_path / "out", provider=scripted)
    assert len(report.advisories) == 2
    assert report.provider == "scripted"
    assert (tmp_path / "out" / ADVICE_LOG).is_file()


def test_the_headless_loop_line_says_ticks_and_never_zero_frames(tmp_path) -> None:
    """``--coach`` has no recording, so "0 frame(s) at 1 fps (0.0s of footage)" is a lie."""
    config = make_config(coach__tick_interval_s=5, coach__warmup_frames=0)
    scripted = ScriptedProvider(["Turn left at the arch."])
    report = run_coach(config, ticks=1, out=tmp_path / "out", provider=scripted)

    text = report.summary()
    assert text.startswith("coach: ")
    assert "on the synthetic grabber" in text
    assert "frame(s)" not in text
    assert "of footage" not in text


def test_a_recording_still_reports_its_frames(tmp_path) -> None:
    config = make_config(coach__tick_interval_s=5, coach__warmup_frames=0)
    frames = _write_frames(tmp_path / "frames", 3)
    scripted = ScriptedProvider(["Turn left at the arch."])
    report = run_replay(
        config, frames, fps=2.0, offline=True, out=tmp_path / "out", provider=scripted
    )

    text = report.summary()
    assert text.startswith("replay: 3 frame(s) at 2 fps")
    assert "1.5s of footage" in text


def test_the_replay_never_reaches_the_network_or_the_memory_store(tmp_path, monkeypatch) -> None:
    """A replay is reproducible: search, memory and MCP are off for every ask."""
    import coachhud.pipeline.runner as runner

    seen: list[dict[str, object]] = []
    original = runner.Pipeline.ask

    def spy(self, question="", **kwargs):  # type: ignore[no-untyped-def]
        seen.append(dict(kwargs))
        return original(self, question, **kwargs)

    monkeypatch.setattr(runner.Pipeline, "ask", spy)
    config = fast(make_config(coach__tick_interval_s=5))
    run_replay(config, _write_frames(tmp_path / "clip", 6), fps=1.0, out=tmp_path / "out")
    assert seen
    assert all(item["search"] is False for item in seen)
    assert all(item["memory"] is False for item in seen)
    assert all(item["tools"] is False for item in seen)


def test_an_invalid_interval_is_rejected_by_the_configuration(tmp_path) -> None:
    with pytest.raises(ConfigError):
        make_config(coach__tick_interval_s=-1)


def test_stretching_the_same_frames_buys_the_run_more_advice(tmp_path) -> None:
    """``--fps`` is the *recorded* cadence, so a lower value is a longer timeline.

    The same eight frames are eight seconds of footage at 1 fps — one advisory at the
    starting tick, then the 45 s cooldown keeps the loop quiet to the end — and eighty
    seconds at 0.1 fps, which fits a second advisory past the cooldown. That is the lever
    the silent-run hint has to name: stretching the clip, never shortening it.
    """
    config = make_config(
        coach__tick_interval_s=1,
        coach__warmup_frames=0,
        coach__advice_min_gap_s=45,
        coach__fingerprint_ttl_s=0,
    )
    frames = _write_changing_frames(tmp_path / "clip", 8)
    short = run_replay(config, frames, fps=1.0, out=tmp_path / "short")
    stretched = run_replay(config, frames, fps=0.1, out=tmp_path / "long")
    assert len(short.advisories) == 1
    assert len(stretched.advisories) == 2
    assert short.advisories[0].at_s == stretched.advisories[0].at_s == 0.0
    # The change lands on frame 5 at 50 s, persists on frame 6 at 60 s, and that
    # confirmation is the first observation past the 45 s cooldown.
    assert stretched.advisories[1].at_s == 60.0


def test_the_silent_hint_names_the_lever_that_works() -> None:
    hint = _replay_script().SILENT_HINT
    assert "lower --fps" in hint
    assert "coach.advice_min_gap_s" in hint
    # The first draft named the two levers that make the problem worse or change nothing.
    assert "raise --fps" not in hint
    assert "continuous_interval_s" not in hint


def test_the_corpus_run_ignores_the_configuration_on_this_disk(tmp_path, monkeypatch) -> None:
    """The same recording must give the same advice on every machine.

    The harness used to load the user's own configuration, so a checkout whose owner had
    set a thirty-second cadence replayed a corpus entry with a third of the observations of
    a fresh one and reported different numbers as if they described the shipped loop. The
    default run is now measured against the factory defaults; ``--provider profile`` is the
    only path that reads the disk, because there the configured coach is the subject.
    """
    frames = _write_changing_frames(tmp_path / "clip", 8)
    hostile = tmp_path / "config-home"
    hostile.mkdir()
    (hostile / "config.toml").write_text(
        "[triggers]\ncontinuous_interval_s = 30\nadvice_min_gap_s = 0\nfingerprint_ttl_s = 0\n",
        encoding="utf-8",
    )
    pristine = tmp_path / "pristine-home"
    pristine.mkdir()
    script = _replay_script()

    def play(home: Path, name: str) -> tuple[dict, list[dict]]:
        monkeypatch.setenv("COACHHUD_CONFIG_HOME", str(home))
        out = tmp_path / name
        assert script.main(["--frames", str(frames), "--fps", "0.1", "--out", str(out)]) == 0
        report = json.loads((out / REPORT_FILE).read_text(encoding="utf-8"))
        advices = [
            json.loads(line)
            for line in (out / ADVICE_LOG).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        return report, advices

    def shape(advices: list[dict]) -> list[tuple]:
        """The measurable part of an advice line; latency is a stopwatch, not a result."""
        return [(a["index"], a["at_s"], a["advice"], a["fingerprint"]) for a in advices]

    clean, clean_advices = play(pristine, "clean")
    infected, infected_advices = play(hostile, "infected")
    assert clean == infected
    assert shape(clean_advices) == shape(infected_advices)
    assert clean["ticks"] == 8

    # The assertion is not vacuous: run the clip the way the old harness would have — with
    # the file's thirty seconds and no gap — and the advice really does land elsewhere.
    as_loaded = run_replay(
        make_config(
            coach__tick_interval_s=30,
            coach__advice_min_gap_s=0,
            coach__fingerprint_ttl_s=0,
        ),
        frames,
        fps=0.1,
        out=tmp_path / "as-loaded",
    )
    assert [advice.at_s for advice in as_loaded.advisories] != [
        advice["at_s"] for advice in clean_advices
    ]


# ------------------------------------------------- the corpus entry's provenance


def _corpus_entry(
    root: Path,
    *,
    frames: int = 3,
    genre: str = "fps",
    slug: str = "sample",
    **overrides: object,
) -> Path:
    """Write a corpus entry the way the acquisition step does, metadata included."""
    # The folder name is not what the provenance tests are about: a metadata override may
    # blank a field (``genre=None`` proves a missing one is refused) without moving the entry.
    entry = root / (genre or "fps") / (slug or "sample")
    _write_changing_frames(entry / "frames", frames)
    meta: dict[str, object] = {
        "title": "Sample duel",
        "genre": genre,
        "slug": slug,
        "source_url": "https://example.invalid/sample.webm",
        "source_licence": "CC0 — public domain",
        "captured": "2026-01-01",
        "resolution": "160x90",
        "fps": 1.0,
        "frame_count": frames,
        "source_sha256": "0" * 64,
        "sequence_sha256": sequence_digest(frame_paths(entry)),
        "expected_notices": ["A HUD is on screen."],
    }
    meta.update(overrides)
    (entry / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return entry


def test_a_corpus_entry_that_declares_its_provenance_is_verified_and_played(tmp_path) -> None:
    entry = _corpus_entry(tmp_path, frames=4)
    meta = read_corpus_meta(entry)
    assert meta is not None
    assert meta["genre"] == "fps"
    line = _replay_script()._corpus_line(str(entry))
    # The line is the evidence: the recording is named *and* its hash was recomputed.
    assert "fps/sample" in line and "4 frame(s), sequence verified" in line
    report = run_replay(make_config(), entry, fps=1.0, out=tmp_path / "out")
    assert report.ticks == 4


def test_a_folder_of_stills_needs_no_metadata(tmp_path) -> None:
    folder = _write_changing_frames(tmp_path / "clip", 2)
    assert read_corpus_meta(folder) is None
    assert _replay_script()._corpus_line(str(folder)) == ""
    assert run_replay(make_config(), folder, fps=1.0, out=tmp_path / "out").ticks == 2


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"source_licence": ""}, "missing source_licence"),
        ({"genre": None}, "missing genre"),
        ({"expected_notices": []}, "expected_notices is empty"),
        ({"frame_count": 99}, r"frame_count 99 but 3 frame\(s\) present"),
    ],
)
def test_incomplete_metadata_names_what_is_missing(tmp_path, overrides, expected) -> None:
    entry = _corpus_entry(tmp_path, **overrides)
    with pytest.raises(CorpusMetadataError, match=expected):
        read_corpus_meta(entry)
    with pytest.raises(CorpusMetadataError, match=expected):
        run_replay(make_config(), entry, fps=1.0, out=tmp_path / "out")


def test_frames_that_no_longer_match_the_hash_are_not_played_as_evidence(tmp_path) -> None:
    entry = _corpus_entry(tmp_path, frames=3)
    # A re-extraction with different settings leaves the count intact and the footage changed.
    Image.new("RGB", (160, 90), (10, 20, 30)).save(entry / "frames" / "frame1.png", format="PNG")
    with pytest.raises(CorpusMetadataError, match="sequence_sha256 does not match"):
        read_corpus_meta(entry)
    # The harness turns it into a named failure, never a run that quotes untraceable footage.
    exit_code = _replay_script().main(["--frames", str(entry), "--out", str(tmp_path / "out")])
    assert exit_code == 1


def test_an_unreadable_metadata_file_is_a_named_error(tmp_path) -> None:
    entry = _corpus_entry(tmp_path, frames=2)
    (entry / "meta.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(CorpusMetadataError, match="unreadable metadata"):
        read_corpus_meta(entry)


def test_a_corpus_root_replays_every_entry_and_counts_the_genres(tmp_path, capsys) -> None:
    """`--corpus` walks the root, so the review line describes the footage, not the command.

    The session reports "n entries, g of six genres", and a hand-typed shell loop is how one
    entry quietly stops being replayed: it stays on disk, nobody notices it was skipped, and
    the number in the report stays the same. Discovery belongs to the harness.
    """
    script = _replay_script()
    _corpus_entry(tmp_path, frames=4, genre="fps", slug="duel")
    _corpus_entry(tmp_path, frames=4, genre="racing", slug="pitbox")
    out = tmp_path / "out"
    assert script.main(["--corpus", str(tmp_path), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "replay: fps/duel — " in printed
    assert "replay: racing/pitbox — " in printed
    assert "2 entr(ies), 2 genre(s) covered (fps, racing)" in printed
    # One log per entry: a repeat in the second clip is not a repeat in the first.
    assert (out / "fps-duel" / ADVICE_LOG).is_file()
    assert (out / "racing-pitbox" / ADVICE_LOG).is_file()


def test_a_corpus_root_with_no_frames_is_the_footage_pending_reason(tmp_path, capsys) -> None:
    """An empty corpus is missing footage, so it is the report's PENDING string, not a pass."""
    script = _replay_script()
    (tmp_path / "arpg" / "not-recorded").mkdir(parents=True)
    assert script.main(["--corpus", str(tmp_path)]) == 3
    assert "no footage available" in capsys.readouterr().err


def test_frames_and_corpus_are_one_choice_not_two(tmp_path, capsys) -> None:
    """Exactly one input, so a run cannot half-describe a clip and half-describe a corpus."""
    script = _replay_script()
    _corpus_entry(tmp_path, frames=2)
    with pytest.raises(SystemExit):
        script.main(["--frames", str(tmp_path), "--corpus", str(tmp_path)])
    assert "--frames" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        script.main([])


# ------------------------------------------------------- walking the whole corpus


def test_corpus_entries_finds_every_entry_and_sorts_them(tmp_path) -> None:
    """Discovery is stable and complete: the review quotes a count, not a typed list."""
    _corpus_entry(tmp_path, frames=2, genre="fps", slug="duel")
    _corpus_entry(tmp_path, frames=2, genre="arpg", slug="hub")
    _corpus_entry(tmp_path, frames=2, genre="arpg", slug="elite")

    found = [
        entry.relative_to(tmp_path).as_posix()
        for entry in _replay_script().corpus_entries(tmp_path)
    ]

    assert found == ["arpg/elite", "arpg/hub", "fps/duel"]


def test_corpus_entries_accepts_a_root_that_is_itself_a_recording(tmp_path) -> None:
    """``--corpus`` on one recording means the same as ``--frames`` on it."""
    folder = _write_changing_frames(tmp_path / "clip", 2)
    assert _replay_script().corpus_entries(folder) == [folder]


def test_a_corpus_run_walks_every_entry_and_reports_the_genres_it_covered(tmp_path, capsys) -> None:
    _corpus_entry(tmp_path / "corpus", frames=2, genre="fps", slug="duel")
    _corpus_entry(tmp_path / "corpus", frames=2, genre="arpg", slug="hub")
    out = tmp_path / "out"

    code = _replay_script().main(
        ["--corpus", str(tmp_path / "corpus"), "--out", str(out), "--fps", "1"]
    )

    assert code == 0
    printed = capsys.readouterr().out
    # One log per entry, so a repeat in the second clip cannot be read as a repeat in the first.
    assert (out / "arpg-hub").is_dir() and (out / "fps-duel").is_dir()
    assert "corpus" in printed and "2 entr(ies), 2 genre(s) covered (arpg, fps)" in printed


def test_a_corpus_root_with_no_frames_is_the_pending_reason_verbatim(tmp_path, capsys) -> None:
    """The report's PENDING vocabulary is a constant here, not a sentence retyped per run."""
    (tmp_path / "corpus").mkdir()

    code = _replay_script().main(["--corpus", str(tmp_path / "corpus")])

    assert code == 3
    assert "no footage available" in capsys.readouterr().err


def test_frames_and_corpus_together_are_a_usage_error(tmp_path) -> None:
    """One recording or one corpus root: a run that names both has no meaning."""
    with pytest.raises(SystemExit) as exit_info:
        _replay_script().main(["--frames", str(tmp_path), "--corpus", str(tmp_path)])
    assert exit_info.value.code != 0
