"""The live capture probe: consent, candidate filtering, assertions, PENDING semantics.

Everything here runs offline: the windows come from :class:`FakeEnumerator`, the
frames from :class:`FakeGrabber`, and the one request the probe makes is answered
by the ``echo`` provider. No display, no game, no network.
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

from coachhud.capture import CaptureError, FakeGrabber
from coachhud.capture.identity import is_own_window
from coachhud.capture.probe import (
    ANTI_CHEAT_PROCESSES,
    Candidate,
    candidates_of,
    clean_allowlist_entry,
    is_anti_cheat,
    looks_like_game,
    online_guard,
    pick_candidate,
    run_probe,
    synthetic_reason,
)
from coachhud.capture.targets import FakeEnumerator, Target
from coachhud.config import Config

GAME = Target(
    handle="fake:1001",
    title="Fake Game — Practice Arena",
    process="fakegame.exe",
    window_class="FakeGameWindow",
    width=640,
    height=360,
)

ANTI_CHEAT = Target(
    handle="fake:2001",
    title="Easy Anti-Cheat",
    process="EasyAntiCheat.exe",
    window_class="EAC",
    width=800,
    height=600,
)

DESKTOP = Target(
    handle="fake:2002",
    title="Desktop",
    process="gnome-shell",
    window_class="shell",
    width=1920,
    height=1080,
)

OWN = Target(
    handle="fake:2003",
    title="CoachHUD",
    process="coachhud",
    window_class="CoachHUD",
    width=1240,
    height=920,
)

#: The window the harness is allowed to create on Linux, big enough to be an ordinary window.
XTERM = Target(
    handle="x11:4242",
    title="capture probe xterm",
    process="xterm",
    window_class="XTerm",
    width=640,
    height=480,
)

#: The same terminal opened small: under the floor an ordinary window has to clear.
SMALL = Target(
    handle="x11:4243",
    title="capture probe xterm",
    process="xterm",
    window_class="XTerm",
    width=280,
    height=160,
)


class _ExplodingGrabber:
    """A grabber that fails the test if anything captures without consent."""

    name = "exploding"

    def available(self) -> bool:
        """Claim availability so only the consent rule can stop the probe."""
        return True

    def describe(self) -> str:
        """Describe the trap."""
        return "exploding grabber"

    def grab(self):
        """Fail loudly: nothing should reach the capture without confirmation."""
        raise AssertionError("the probe captured without confirmation")


class _FailingGrabber(_ExplodingGrabber):
    """A grabber that raises the typed capture error the probe must report."""

    def grab(self):
        """Fail the way a locked or vanished window fails."""
        raise CaptureError("the window disappeared while it was being read")


def _frame(width: int = 640, height: int = 360):
    return FakeGrabber(width=width, height=height).grab()


def test_no_confirmation_captures_nothing() -> None:
    result = run_probe(Config.defaults(), grabber=_ExplodingGrabber(), targets=[GAME])
    assert result.status == "PENDING"
    assert "no window confirmed" in result.reason
    assert result.frame is None


def test_anti_cheat_windows_are_dropped_quietly() -> None:
    assert is_anti_cheat(ANTI_CHEAT) is True
    for process in ("BEService.exe", "vgc.exe", "EasyAntiCheat.exe", "xigncode.exe"):
        assert process.casefold().removesuffix(".exe") in ANTI_CHEAT_PROCESSES
    candidates, notes = candidates_of([ANTI_CHEAT, GAME])
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]
    assert notes and "anti-cheat" in notes[0]


def test_shell_desktop_and_own_windows_are_not_candidates() -> None:
    assert looks_like_game(DESKTOP) is False
    assert looks_like_game(OWN) is False
    assert looks_like_game(GAME) is True
    candidates, _ = candidates_of([DESKTOP, OWN, GAME])
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]


def test_a_window_of_an_online_profile_is_never_a_probe_candidate() -> None:
    """An online profile is excluded from every automated validation, allowlist or not."""
    config = Config.defaults()
    config.set("profiles.default.context", "online")
    config.set("profiles.default.game", "Fake Game")
    online, identity = online_guard(config)
    candidates, notes = candidates_of(
        [GAME, DESKTOP], allowlist=["fakegame"], online=online, online_identity=identity
    )
    assert candidates == []
    assert notes and "online profile 'default'" in notes[0]
    result = run_probe(config, grabber=_ExplodingGrabber(), targets=[GAME], window=GAME.handle)
    assert result.status == "PENDING"
    assert result.frame is None
    assert any("online profile" in note for note in result.notes)


def test_the_stored_identity_of_an_online_profile_is_excluded_and_others_stay() -> None:
    other = Target(handle="fake:3001", title="Editor", process="code", width=900, height=700)
    config = Config.defaults()
    config.set("profiles.default.context", "online")
    config.set("capture.target_process", "fakegame.exe")
    online, identity = online_guard(config)
    candidates, notes = candidates_of([GAME, other], online=online, online_identity=identity)
    assert [candidate.target.handle for candidate in candidates] == [other.handle]
    assert notes and "online profile 'default'" in notes[0]


def test_any_online_profile_keeps_a_window_matching_its_game_name_out() -> None:
    config = Config.defaults()
    config.set("profiles.ranked.game", "Fake Game")
    config.set("profiles.ranked.context", "online")
    online, identity = online_guard(config)
    candidates, _ = candidates_of([GAME], online=online, online_identity=identity)
    assert candidates == []


def test_a_singleplayer_profile_does_not_keep_its_window_out_of_the_probe() -> None:
    config = Config.defaults()
    config.set("profiles.default.game", "Fake Game")
    config.set("capture.target_process", "fakegame.exe")
    online, identity = online_guard(config)
    assert online == () and identity is None
    candidates, notes = candidates_of([GAME], online=online, online_identity=identity)
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]
    assert notes == []


def test_an_allowlist_narrows_the_candidates_to_what_the_user_chose() -> None:
    other = Target(handle="fake:3001", title="Editor", process="code", width=900, height=700)
    candidates, _ = candidates_of([GAME, other], allowlist=["fakegame"])
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]
    candidates, _ = candidates_of([GAME, other], allowlist=["Code"])
    assert [candidate.target.handle for candidate in candidates] == [other.handle]


def test_a_declared_synthetic_target_is_a_candidate_with_no_game_open() -> None:
    """The harness may open one ordinary window so capture can be validated without a title.

    ``probe.synthetic_targets`` is that declaration: ``notepad`` on Windows, ``xterm`` on
    Linux. Without it the probe on a desktop with no game running answers ``no candidate
    window``, which is the case the synthetic target exists to remove.
    """
    candidates, _ = candidates_of([XTERM, DESKTOP, OWN], synthetic=["xterm"])
    assert [candidate.target.handle for candidate in candidates] == [XTERM.handle]
    assert "declared synthetic test target" in candidates[0].describe()
    assert looks_like_game(SMALL) is False


def test_a_declared_synthetic_target_survives_a_narrowing_allowlist() -> None:
    """An allowlist narrows *ordinary* windows; a declared harness window stays offered."""
    other = Target(handle="fake:3001", title="Editor", process="code", width=900, height=700)
    candidates, _ = candidates_of([XTERM, GAME, other], allowlist=["fakegame"], synthetic=["xterm"])
    assert [candidate.target.handle for candidate in candidates] == [XTERM.handle, GAME.handle]
    # With no declaration the same allowlist offers only the allowlisted window.
    candidates, _ = candidates_of([XTERM, GAME, other], allowlist=["fakegame"])
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]


def test_a_synthetic_window_below_the_ordinary_size_floor_is_still_offered() -> None:
    """A 100x30 terminal is a small window, and it is exactly what the harness starts."""
    candidates, _ = candidates_of([SMALL])
    assert candidates == []
    candidates, _ = candidates_of([SMALL], synthetic=["xterm"])
    assert [candidate.target.handle for candidate in candidates] == [SMALL.handle]


def test_the_declaration_never_beats_an_anti_cheat_a_shell_or_this_app() -> None:
    """Every safety filter keeps its answer: the declaration only widens the ordinary case."""
    candidates, notes = candidates_of([ANTI_CHEAT], synthetic=["easyanticheat"])
    assert candidates == []
    assert notes and "anti-cheat" in notes[0]
    candidates, _ = candidates_of([DESKTOP], synthetic=["gnome-shell"])
    assert candidates == []
    candidates, _ = candidates_of([OWN], synthetic=["coachhud"])
    assert candidates == []

    config = Config.defaults()
    config.set("profiles.default.context", "online")
    config.set("profiles.default.game", "Fake Game")
    online, identity = online_guard(config)
    candidates, notes = candidates_of(
        [GAME], synthetic=["fakegame"], online=online, online_identity=identity
    )
    assert candidates == []
    assert notes and "online profile" in notes[0]


def test_run_probe_uses_the_declared_synthetic_targets_of_the_config() -> None:
    """The whole run reaches the capture, which is what the harness needs from the probe."""
    config = Config.defaults()
    config.set("probe.synthetic_targets", ["xterm"])
    result = run_probe(config, grabber=_FailingGrabber(), targets=[SMALL], window=SMALL.handle)
    assert result.status == "PENDING"
    assert "disappeared" in result.reason, result.reason
    # The same window with no declared target never becomes a candidate at all.
    config.set("probe.synthetic_targets", [])
    result = run_probe(config, grabber=_FailingGrabber(), targets=[SMALL], window=SMALL.handle)
    assert result.status == "PENDING"
    assert "no candidate" in result.reason


def test_the_harness_never_titles_its_window_as_this_application() -> None:
    """A window titled with the product name is filtered as this app's own, probe and picker.

    ``is_own_window`` rejects any window whose title mentions CoachHUD, because the app run
    from source has a python process name. So the harness must not put that name on the
    synthetic xterm or on the video window it opens: otherwise the probe can never offer the
    window it just opened, and the picker can never attach the footage it put on screen.
    """
    root = Path(__file__).resolve().parents[1]
    probe = (root / "scripts" / "probe-remote-linux.sh").read_text(encoding="utf-8")
    footage_linux = (root / "scripts" / "footage-live-linux.sh").read_text(encoding="utf-8")
    footage_win = (root / "scripts" / "footage-live-win.ps1").read_text(encoding="utf-8")

    probe_titles = re.findall(r'-T "([^"]+)"', probe)
    assert probe_titles, "probe-remote-linux.sh no longer titles its synthetic xterm"
    linux_title = re.search(r'^TITLE="([^"]+)"$', footage_linux, re.MULTILINE)
    win_title = re.search(r"\$Title = '([^']+)'", footage_win)
    assert linux_title and win_title, "the footage helpers no longer name their window"

    for title in (probe_titles[0], linux_title.group(1), win_title.group(1)):
        rendered = title.replace("$match", "xterm")
        window = Target(
            handle="x11:1",
            title=rendered,
            process="xterm",
            window_class="XTerm",
            width=640,
            height=480,
        )
        assert not is_own_window(window), f"harness titles its window {rendered!r}"
    # The synthetic xterm is still recognised as the declared target, by its process name.
    synthetic = Target(
        handle="x11:2",
        title=probe_titles[0].replace("$match", "xterm"),
        process="xterm",
        window_class="XTerm",
        width=640,
        height=480,
    )
    assert synthetic_reason(synthetic, ("xterm",)) != ""


def test_an_allowlist_entry_is_a_name_and_never_a_path_or_a_glob() -> None:
    """The page refuses junk at entry time, so a typo cannot silence the probe for months."""
    assert clean_allowlist_entry("notepad") == ("notepad", "")
    assert clean_allowlist_entry("  Path of Exile 2  ") == ("Path of Exile 2", "")
    assert clean_allowlist_entry('"xterm"') == ("xterm", "")
    assert clean_allowlist_entry("POE 2: Act 2") == ("POE 2: Act 2", "")
    assert clean_allowlist_entry("") == ("", "empty")
    assert clean_allowlist_entry("   ") == ("", "empty")
    assert clean_allowlist_entry("/usr/bin/xterm") == ("", "path")
    assert clean_allowlist_entry("C:\\Windows\\notepad.exe") == ("", "path")
    assert clean_allowlist_entry("note*") == ("", "wildcard")
    assert clean_allowlist_entry("note?") == ("", "wildcard")
    assert clean_allowlist_entry("[A]rena") == ("", "wildcard")


def test_a_hand_written_allowlist_is_filtered_by_the_same_rule() -> None:
    """A wildcard in config.toml used to match nothing in silence; it is ignored, not obeyed."""
    other = Target(handle="fake:3001", title="Editor", process="code", width=900, height=700)
    candidates, _ = candidates_of([GAME, other], allowlist=["*"])
    assert candidates == []
    candidates, _ = candidates_of([GAME, other], allowlist=["/usr/bin/fakegame"])
    assert candidates == []
    candidates, _ = candidates_of([GAME, other], allowlist=["fakegame"])
    assert [candidate.target.handle for candidate in candidates] == [GAME.handle]


def test_pick_candidate_by_handle_first_then_substring() -> None:
    candidates = [Candidate(GAME), Candidate(DESKTOP)]
    assert pick_candidate(candidates, "fake:1001") is candidates[0]
    assert pick_candidate(candidates, "arena") is candidates[0]
    assert pick_candidate(candidates, "nope") is None
    assert pick_candidate(candidates, "") is None


def test_an_unknown_window_name_reports_the_candidates() -> None:
    result = run_probe(
        Config.defaults(), grabber=_ExplodingGrabber(), targets=[GAME], window="nope"
    )
    assert result.status == "PENDING"
    assert "no candidate matches" in result.reason
    assert "Practice Arena" in result.reason


def test_no_candidate_window_is_pending_not_an_error() -> None:
    result = run_probe(Config.defaults(), targets=[DESKTOP, OWN], window="anything")
    assert result.status == "PENDING"
    assert result.reason.startswith("no candidate window")


def test_a_named_window_passes_and_reports_its_checks() -> None:
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=GAME.width, height=GAME.height),
        targets=[GAME],
        window="arena",
    )
    assert result.passed is True
    assert result.line() == "capture-probe: PASS (window: fakegame.exe)"
    assert result.frame is not None and result.frame.width == 640
    joined = " | ".join(result.checks)
    assert "not blank" in joined
    assert "client area matches the window" in joined
    assert any("echo" in note for note in result.notes)


def test_the_probe_request_never_leaves_the_machine() -> None:
    config = Config.defaults()
    config.set("provider.id", "litellm-hybrid")
    result = run_probe(
        config,
        grabber=FakeGrabber(width=GAME.width, height=GAME.height),
        targets=[GAME],
        window="arena",
    )
    assert result.passed is True
    request = next(note for note in result.notes if note.startswith("request: "))
    assert request.startswith("request: echo/")
    assert config.get("provider.id") == "litellm-hybrid"


def test_a_blank_frame_explains_exclusive_fullscreen() -> None:
    blank = _frame()
    blank = type(blank)(image=Image.new("RGB", (640, 360), (12, 12, 12)), source="mss")
    result = run_probe(
        Config.defaults(), grabber=_StaticGrabber(blank), targets=[GAME], window="arena"
    )
    assert result.status == "PENDING"
    assert "blank frame" in result.reason
    assert "borderless" in result.reason
    assert result.frame is not None


def test_a_frame_wider_than_the_cap_is_rejected() -> None:
    config = Config.defaults()
    config.set("capture.max_width", 640)
    result = run_probe(
        config, grabber=FakeGrabber(width=1280, height=720), targets=[GAME], window="arena"
    )
    assert result.status == "PENDING"
    assert "exceeds the 640px cap" in result.reason


def test_dpi_rounding_on_the_width_is_not_a_mismatch() -> None:
    """A 1908px window came back 1910px wide on a Windows desktop at 125%: rounding."""
    taller = Target(
        handle="7",
        process="game",
        title="Arena",
        window_class="Game",
        width=1908,
        height=1000,
    )
    config = Config.defaults()
    config.set("capture.max_width", 1920)
    result = run_probe(
        config, grabber=FakeGrabber(width=1910, height=1001), targets=[taller], window="arena"
    )
    assert result.passed is True
    assert "client area matches the window" in " ".join(result.checks)


def test_a_frame_wider_than_the_client_area_is_still_rejected() -> None:
    """The window frame around the client area is 8-16px: that must not pass as rounding."""
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=660, height=363),
        targets=[GAME],
        window="arena",
    )
    assert result.status == "PENDING"
    assert "wide but the window is" in result.reason


def test_an_aspect_mismatch_is_rejected() -> None:
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=640, height=200),
        targets=[GAME],
        window="arena",
    )
    assert result.status == "PENDING"
    assert "aspect" in result.reason


def test_a_failed_grab_is_pending_with_the_typed_reason() -> None:
    result = run_probe(Config.defaults(), grabber=_FailingGrabber(), targets=[GAME], window="arena")
    assert result.status == "PENDING"
    assert "disappeared" in result.reason


def test_nothing_is_written_without_debug_capture(tmp_path) -> None:
    before = sorted(path.name for path in tmp_path.iterdir())
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=GAME.width, height=GAME.height),
        targets=[GAME],
        window="arena",
        debug_dir=None,
    )
    assert result.passed is True
    assert result.saved_to == ""
    assert sorted(path.name for path in tmp_path.iterdir()) == before


def test_debug_capture_writes_inside_its_own_directory_and_purges_the_previous_run(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "artifacts" / "capture-probe"
    directory.mkdir(parents=True)
    stale = directory / "probe-1.png"
    stale.write_bytes(b"old frame")
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=GAME.width, height=GAME.height),
        targets=[GAME],
        window="arena",
        debug_dir=directory,
    )
    assert result.passed is True
    assert result.saved_to.startswith(str(directory.resolve()))
    assert stale.exists() is False
    assert Path(result.saved_to).read_bytes().startswith(b"\x89PNG")


def test_the_fake_enumerator_offers_a_confirmable_window() -> None:
    candidates, notes = candidates_of(FakeEnumerator().list())
    processes = {candidate.target.process for candidate in candidates}
    assert "fakegame.exe" in processes
    assert "launcher.exe" in processes
    assert not notes
    result = run_probe(
        Config.defaults(),
        grabber=FakeGrabber(width=1280, height=720),
        targets=FakeEnumerator().list(),
        window="practice",
    )
    assert result.passed is True
    assert result.window == "fakegame.exe"


class _StaticGrabber(_ExplodingGrabber):
    """Return one frame the test built, whatever it is."""

    def __init__(self, frame) -> None:
        self.frame = frame

    def grab(self):
        """Return the prepared frame."""
        return self.frame
