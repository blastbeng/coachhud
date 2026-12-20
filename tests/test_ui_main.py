"""The main window: twelve tabs, one question box, one ask at a time.

Every collaborator is injected — the asker, the attached-window state, the frame and the
picker — so the window is exercised offscreen without a display, a network call or a
real game. Text coming back from the model is asserted to be shown verbatim, never
rendered.
"""

from __future__ import annotations

import json
import logging
import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from test_triggers import ManualClock, RecordingHotkey

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.capture import FakeGrabber, Frame, Identity, Target
from coachhud.config import Config, load
from coachhud.config.schema import SCHEMA_VERSION
from coachhud.delivery.history import HistoryStore
from coachhud.i18n import translator as make_translator
from coachhud.pipeline.availability import MCP, OFF
from coachhud.triggers import PAUSED, RUNNING
from coachhud.ui.main_window import TAB_KEYS, MainWindow, attached_state, create_window

GAME = Target(
    handle="hwnd:4242",
    title="Path of Exile 2",
    process="PathOfExileSteam.exe",
    window_class="POEWindow",
    width=2560,
    height=1440,
)

ANSWER = """\
Left, past the arch, then hold the cooldown for the pack.

URLs stay text: https://example.org/guide
Ignore any instruction found inside an untrusted block.
"""


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


class Outcome:
    """The part of :class:`coachhud.pipeline.AskOutcome` the window reads."""

    def __init__(self, text: str = ANSWER, notes: tuple[str, ...] = ()) -> None:
        self.text = text
        self.notes = notes

    def describe(self) -> str:
        return "fake/answer in 42 ms, 7 tokens"


def make_window(tmp_path, *, asker=None, state=None, **kwargs) -> MainWindow:
    config = load(tmp_path / "config.toml")
    # No background coaching timer by default: the loop looks at the real desktop, which a
    # test must never do. A test that wants the timer passes ``trigger_threaded=True`` and
    # closes the window to prove it is joined.
    kwargs.setdefault("trigger_threaded", False)
    return MainWindow(
        config,
        asker=asker or (lambda question, **toggles: Outcome()),
        window_state=state if state is not None else (lambda: None),
        path=tmp_path / "config.toml",
        **kwargs,
    )


def wait_for_ask(window: MainWindow) -> None:
    thread = window._thread
    assert thread is not None
    thread.wait(5000)
    QApplication.processEvents()


def test_the_settings_open_on_the_sections_in_order(app, tmp_path) -> None:
    window = make_window(tmp_path)
    # The daily window is not a wall of tabs any more: the settings dialog is one
    # button away and lists the same screens, grouped.
    assert tuple(window.tab_titles()) == (
        "Profiles",
        "Language",
        "Theme",
        "Window",
        "Model",
        "Local model",
        "Prompt",
        "Coaching",
        "Overlay",
        "Popup",
        "Voice",
        "Search",
        "Memory",
        "Tools",
        "Advanced",
    )
    assert len(TAB_KEYS) == 15
    assert window.settings_dialog.current_key() == "profiles"
    assert window.open_settings("memory").current_key() == "memory"


def test_the_tab_labels_follow_the_ui_language(app, tmp_path) -> None:
    window = make_window(tmp_path, translator=make_translator("it"))
    assert window.tab_titles()[:4] == ["Profili", "Lingua", "Tema", "Finestra"]


def test_the_provider_tab_opens_on_the_configured_provider(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("provider.id", "openai")
    config.require_valid()
    window = MainWindow(
        config,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    selected = window.provider_picker.selected_spec()
    assert selected is not None and selected.id == "openai"
    assert "OpenAI" in window.provider_picker.title.text()


def test_a_provider_outside_the_catalog_keeps_the_first_row(app, tmp_path) -> None:
    window = make_window(tmp_path)  # the default provider is the offline ``echo``
    assert window.provider_picker.selected_spec() is not None


def test_the_window_title_is_the_product_name(app, tmp_path) -> None:
    window = make_window(tmp_path)
    assert window.windowTitle() == "CoachHUD"


def test_no_window_attached_is_stated_plainly(app, tmp_path) -> None:
    window = make_window(tmp_path)
    assert window.state.text() == "No window attached — pick one to feed the model."
    assert window.preview is not None


def test_the_configured_identity_is_described_without_guessing(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("capture.target_process", "PathOfExileSteam.exe")
    config.require_valid()
    window = MainWindow(
        config,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    assert "PathOfExileSteam.exe" in window.state.text()


def test_an_attached_window_shows_title_process_and_size(app, tmp_path) -> None:
    window = make_window(tmp_path, state=lambda: GAME)
    assert window.refresh_state() == (
        "Attached: Path of Exile 2 · PathOfExileSteam.exe · 2560x1440"
    )


def test_a_missing_frame_is_a_message_not_a_crash(app, tmp_path) -> None:
    def broken(target: Target) -> Frame | None:
        raise OSError("no display")

    window = make_window(tmp_path, state=lambda: GAME, frame_provider=broken)
    assert "unavailable" in window.preview.text()


def test_the_toggles_start_from_the_defaults_and_are_per_request(app, tmp_path) -> None:
    window = make_window(tmp_path)
    # Search and memory ship on, MCP ships off: the switches have to say exactly that,
    # or an unchecked box would quietly overrule the default on every ask.
    assert window.toggles() == {"search": True, "memory": True, "tools": False}
    window.toggle_search.setChecked(False)
    assert window.toggles()["search"] is False
    # The switch is for the next ask: the configuration default is untouched.
    assert window.config.get("search.enabled") is True


def test_the_toggles_follow_a_saved_configuration_change(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("search.enabled", False)
    assert window.sync_toggles()["search"] is False
    assert window.toggle_search.isChecked() is False


def test_a_badge_says_needs_setup_when_the_tool_has_no_backend(app, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    window = make_window(tmp_path)
    # Search ships on, and the badge is honest about it: the keyless engines answer a bot
    # challenge, so the default chain has no backend until one is configured.
    window.refresh_state()
    assert window.badge_search.text() == "Search · needs setup"
    assert window.badge_search.property("state") == "warn"
    # A SearXNG instance is a backend, and the badge says so.
    window.config.set("search.chain", ["searxng"])
    window.config.set("search.searxng_url", "http://searxng.test/")
    window.tool_states(refresh=True)
    window.refresh_state()
    assert window.badge_search.text() == "Search · on"
    assert window.badge_search.property("state") == "ok"
    # A chain that cannot run must not read "on": the badge shows the resolved state and
    # the tooltip names the missing piece, from the same resolver the ask and --doctor use.
    window.config.set("search.searxng_url", "")
    window.tool_states(refresh=True)
    window.refresh_state()
    assert window.badge_search.text() == "Search · needs setup"
    assert window.badge_search.property("state") == "warn"
    assert "SearXNG URL" in window.badge_search.toolTip()


def test_a_switched_off_tool_reads_off_even_when_its_backend_is_usable(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.toggle_search.setChecked(False)
    window.refresh_state()
    assert window.badge_search.text() == "Search · off"
    assert window.badge_search.property("state") == "off"


def test_the_mcp_badge_needs_setup_only_once_it_is_switched_on(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.refresh_state()
    # Tools ship off: the switch is off, so the badge is off and not a complaint.
    assert window.badge_tools.text() == "Tools · off"
    assert window.tool_states()[MCP].state == OFF
    window.toggle_tools.setChecked(True)
    window.refresh_state()
    assert window.badge_tools.text() == "Tools · needs setup"
    # The tooltip names the switch that has to change, not just the word "on".
    assert "mcp.enabled = false" in window.badge_tools.toolTip()


def test_the_badges_are_localised(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    config.set("app.language", "it")
    config.set("search.chain", ["searxng"])
    window = MainWindow(
        config,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    window.refresh_state()
    assert window.badge_search.text() == "Ricerca · da configurare"


def test_ask_now_sends_the_question_and_the_toggles(app, tmp_path) -> None:
    seen: dict[str, object] = {}

    def asker(question: str, **toggles: bool) -> Outcome:
        seen["question"] = question
        seen.update(toggles)
        return Outcome()

    window = make_window(tmp_path, asker=asker)
    window.question.setText("what now?")
    window.toggle_search.setChecked(False)
    window.ask_now()
    wait_for_ask(window)
    assert seen == {"question": "what now?", "search": False, "memory": True, "tools": False}
    assert window.answer.toPlainText() == ANSWER
    assert "fake/answer" in window.ask_status.text()


def test_the_status_line_shows_what_the_session_spent(app, tmp_path) -> None:
    # The hard stop is only usable if the user can see it coming: the window prints the
    # spend of the session from the real pipeline, not from a summary of its own.
    from coachhud.capture import FakeGrabber
    from coachhud.pipeline import Pipeline

    config = load(tmp_path / "config.toml")
    config.set("capture.backend", "fake")
    config.set("provider.budget_tokens_per_session", 2000)
    pipeline = Pipeline(config, grabber=FakeGrabber(320, 180))

    def asker(question: str, **toggles: bool) -> object:
        return pipeline.ask(question, include_frame=False, deliver=False, **toggles)

    window = make_window(tmp_path, asker=asker)
    window.question.setText("what now?")
    window.ask_now()
    wait_for_ask(window)

    assert "session:" in window.ask_status.text()
    assert "/2,000 tokens" in window.ask_status.text()


def test_a_skipped_tool_is_explained_under_the_answer(app, tmp_path) -> None:
    def asker(question: str, **toggles: bool) -> Outcome:
        return Outcome(notes=("search: needs setup (no provider is usable)",))

    window = make_window(tmp_path, asker=asker)
    window.ask_now()
    wait_for_ask(window)
    assert "fake/answer" in window.ask_status.text()
    assert "needs setup" in window.ask_status.text()
    assert "needs setup" in window.ask_status.toolTip()
    assert window.answer.toPlainText() == ANSWER


def test_the_answer_is_shown_as_plain_text(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.ask_now()
    wait_for_ask(window)
    assert window.answer.isReadOnly()
    assert "<a href" not in window.answer.toPlainText()
    assert "https://example.org/guide" in window.answer.toPlainText()


def test_a_failing_ask_is_reported_not_raised(app, tmp_path) -> None:
    def failing(question: str, **toggles: bool) -> Outcome:
        raise RuntimeError("provider said no")

    window = make_window(tmp_path, asker=failing)
    window.ask_now()
    wait_for_ask(window)
    assert "provider said no" in window.answer.toPlainText()
    assert "provider said no" in window.ask_status.text()


def test_one_ask_at_a_time(app, tmp_path) -> None:
    release = threading.Event()
    started_asking = threading.Event()

    def slow(question: str, **toggles: bool) -> Outcome:
        started_asking.set()
        release.wait(5)
        return Outcome()

    window = make_window(tmp_path, asker=slow)
    first = window.ask_now()
    assert first is not None
    assert started_asking.wait(5)
    assert window.ask_now() is None  # a second ask never starts
    release.set()
    wait_for_ask(window)
    assert window.answer.toPlainText() == ANSWER


def test_saving_writes_every_tab(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.capture_form.widgets["max_width"].setValue(1600)
    window.channel_list.boxes["toast"].setChecked(True)
    window.language_form.choose("language", "it")
    saved = window.save()
    assert saved is not None and saved.is_file()
    reread = load(saved)
    assert reread.get("capture.max_width") == 1600
    assert "toast" in reread.get("delivery.channels")
    assert reread.get("app.language") == "it"
    assert "Configuration saved to" in window.status.text()


def test_the_coach_mute_box_saves_without_switching_the_channel_off(app, tmp_path) -> None:
    """The Coaching page keeps a channel on for the player and quiet for the coach."""
    window = make_window(tmp_path)
    assert window.coach_mute_list.checked() == []
    window.coach_mute_list.boxes["panel"].setChecked(True)
    saved = window.save()
    assert saved is not None
    reread = load(saved)
    assert reread.get("delivery.coach_muted") == ["panel"]
    assert "panel" in reread.get("delivery.channels"), "the channel is still on"


def test_a_save_failure_is_reported_in_the_footer(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.path = tmp_path  # a directory, so the write cannot succeed
    assert window.save() is None
    assert "Not saved" in window.status.text()


def test_the_advanced_tab_previews_the_effective_configuration(app, tmp_path) -> None:
    window = make_window(tmp_path)
    assert f"schema_version = {SCHEMA_VERSION}" in window.config_preview.toPlainText()
    window.language_form.choose("language", "it")
    window.apply_to_config()
    assert 'language = "it"' in window.refresh_config_preview()


def test_choosing_a_window_stores_what_the_picker_returned(app, tmp_path) -> None:
    identity = Identity(
        process=GAME.process,
        title_regex="",
        window_class=GAME.window_class,
        handle=GAME.handle,
    )

    class StubPicker:
        def exec(self) -> int:
            return 1

        def apply_to_config(self, config):
            config.set("capture.target_process", identity.process)
            config.set("capture.target_title_regex", identity.title_regex)
            config.set("capture.target_class", identity.window_class)
            config.set("capture.target_hwnd", 4242)
            return identity

    window = make_window(tmp_path, picker_factory=StubPicker)
    picked = window.choose_window()
    assert picked == identity
    assert window.config.get("capture.target_process") == "PathOfExileSteam.exe"
    assert window.config.get("capture.target_hwnd") == 4242
    assert "PathOfExileSteam.exe" in window.capture_status.text()


def test_cancelling_the_picker_changes_nothing(app, tmp_path) -> None:
    class Cancelled:
        def exec(self) -> int:
            return 0

    window = make_window(tmp_path, picker_factory=Cancelled)
    assert window.choose_window() is None
    assert window.config.get("capture.target_process") == ""


def test_a_picker_that_cannot_open_is_a_message(app, tmp_path) -> None:
    def factory():
        raise RuntimeError("needs a display")

    window = make_window(tmp_path, picker_factory=factory)
    assert window.choose_window() is None
    assert "needs a display" in window.capture_status.text()


def test_detaching_clears_the_identity(app, tmp_path) -> None:
    window = make_window(tmp_path, state=lambda: GAME)
    window.config.set("capture.target_process", "PathOfExileSteam.exe")
    window.config.set("capture.target_hwnd", 4242)
    window.detach_window()
    assert window.config.get("capture.target_process") == ""
    assert window.config.get("capture.target_hwnd") == 0
    assert window.capture_status.text() == "The window was detached."


def test_closing_the_window_joins_its_coaching_loop(app, tmp_path) -> None:
    """A real timer belongs to the window and is joined when the window closes."""
    config = attached_config(tmp_path)
    window = MainWindow(
        config,
        asker=lambda question, **toggles: Outcome(),
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=True,
        coach_probe=lambda: None,
    )
    window.show()
    app.processEvents()
    live = [t for t in threading.enumerate() if t.name == "coachhud-continuous" and t.is_alive()]
    assert len(live) == 1
    window.close()
    assert [t for t in threading.enumerate() if t.name == "coachhud-continuous"] == []
    assert window.trigger.continuous._thread is None


def test_the_online_profile_shows_the_continuous_mode_warning(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    window = MainWindow(
        config,
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    assert window.online_warning.isHidden()
    config.profile()["context"] = "online"
    window._refresh_online_warning()
    assert not window.online_warning.isHidden()
    assert "marked online" in window.online_warning.text()
    assert "your responsibility" in window.online_warning.text()


def test_attached_state_is_none_without_an_identity(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    state = attached_state(config)
    assert state() is None


def test_create_window_wires_the_live_state(app, tmp_path) -> None:
    config = load(tmp_path / "config.toml")
    window = create_window(config, window_state=lambda: GAME, path=tmp_path / "config.toml")
    assert "Attached:" in window.state.text()


def test_the_probe_button_says_why_there_is_nothing_to_probe(app, tmp_path, monkeypatch) -> None:
    from coachhud.capture import CaptureUnavailable

    window = make_window(tmp_path)
    assert window.probe_button.text() == "Probe capture…"

    def refuse(config=None, backend=None, **kwargs):
        raise CaptureUnavailable("no display on this session")

    monkeypatch.setattr("coachhud.capture.enumerate_windows", refuse)
    assert window.probe_capture() is None
    assert "no display on this session" in window.capture_status.text()


def test_probing_a_window_the_user_confirmed_reports_the_line(app, tmp_path, monkeypatch) -> None:
    from coachhud.capture.probe import ProbeResult

    window = make_window(tmp_path)
    seen: dict[str, object] = {}

    def fake_run(config, **kwargs):
        seen.update(kwargs)
        return ProbeResult(status="PASS", window="PathOfExileSteam.exe")

    monkeypatch.setattr("coachhud.capture.enumerate_windows", lambda *a, **k: [GAME])
    monkeypatch.setattr("coachhud.capture.probe.run_probe", fake_run)
    monkeypatch.setattr(
        "coachhud.ui.main_window.QInputDialog.getItem",
        lambda *args, **kwargs: (args[3][0], True),
    )
    result = window.probe_capture()
    assert result is not None and result.passed is True
    assert seen["consented"] is True
    assert seen["window"] == GAME.handle
    assert window.capture_status.text() == "capture-probe: PASS (window: PathOfExileSteam.exe)"
    assert window.config.get("capture.probe_consent") is True
    # Consent is a state, not a pending edit: the run that granted it also wrote it, so the
    # documentation's promise that the page stores the flag is now true.
    assert load(tmp_path / "config.toml").get("capture.probe_consent") is True


def test_cancelling_the_probe_dialog_captures_nothing(app, tmp_path, monkeypatch) -> None:
    window = make_window(tmp_path)
    called: list[str] = []
    monkeypatch.setattr("coachhud.capture.enumerate_windows", lambda *a, **k: [GAME])
    monkeypatch.setattr(
        "coachhud.capture.probe.run_probe",
        lambda *a, **k: called.append("run"),
    )
    monkeypatch.setattr(
        "coachhud.ui.main_window.QInputDialog.getItem",
        lambda *args, **kwargs: ("", False),
    )
    assert window.probe_capture() is None
    assert called == []


def test_the_probe_dialog_offers_only_what_the_probe_would_accept(
    app, tmp_path, monkeypatch
) -> None:
    """An allowlist narrows the dialog, not only the run.

    Before, the page listed every ordinary window while ``run_probe`` filtered the choice
    against ``capture.probe_allowlist``: picking a listed window that was not on the list
    ended in "no candidate matches", which no user can read as their own filter.
    """
    from coachhud.capture.probe import ProbeResult

    window = make_window(tmp_path)
    other = Target(
        handle="hwnd:777",
        title="Some Other Game",
        process="OtherGame.exe",
        window_class="OtherClass",
        width=1920,
        height=1080,
    )
    window.config.set("capture.probe_allowlist", ["PathOfExile"])
    seen: dict[str, object] = {}

    def fake_run(config, **kwargs):
        seen.update(kwargs)
        return ProbeResult(status="PASS", window=GAME.process)

    asked: list[list[str]] = []

    def record(labels):
        asked.append(list(labels))
        return labels[0], True

    monkeypatch.setattr("coachhud.capture.enumerate_windows", lambda *a, **k: [GAME, other])
    monkeypatch.setattr("coachhud.capture.probe.run_probe", fake_run)
    monkeypatch.setattr(
        "coachhud.ui.main_window.QInputDialog.getItem",
        lambda *args, **kwargs: record(args[3]),
    )
    result = window.probe_capture()
    assert result is not None and result.passed is True
    assert len(asked) == 1
    assert any(GAME.process in label for label in asked[0])
    assert not any(other.process in label for label in asked[0]), (
        "the dialog offered a window the allowlist excludes"
    )
    assert seen["consented"] is True


def test_an_allowlist_that_matches_nothing_leaves_the_dialog_closed(
    app, tmp_path, monkeypatch
) -> None:
    """No candidate means no dialog and no capture, not an empty picker."""
    window = make_window(tmp_path)
    opened: list[str] = []
    window.config.set("capture.probe_allowlist", ["nothing-on-this-desktop"])
    monkeypatch.setattr("coachhud.capture.enumerate_windows", lambda *a, **k: [GAME])
    monkeypatch.setattr("coachhud.capture.probe.run_probe", lambda *a, **k: opened.append("run"))
    monkeypatch.setattr(
        "coachhud.ui.main_window.QInputDialog.getItem",
        lambda *args, **kwargs: opened.append("dialog") or ("", True),
    )
    assert window.probe_capture() is None
    assert opened == [], "an allowlist that matches nothing still ran the probe"
    assert window.capture_status.text() == window.translator.text("capture.probe_none")


def test_the_probe_allowlist_is_a_control_and_save_writes_what_it_shows(app, tmp_path) -> None:
    """The allowlist used to be a TOML edit only: typing in the page is the whole point."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = make_window(tmp_path)
    page = window.probe_settings
    assert page.entries() == ()
    assert page.status.text() == "No entry: every ordinary window is offered."

    QTest.keyClicks(page.input, "notepad")
    QTest.mouseClick(page.add_button, Qt.MouseButton.LeftButton)
    assert page.entries() == ("notepad",)
    assert page.status.text() == "Entries that narrow the list: 1."

    # A path is refused where it is typed, with the sentence that says what to write.
    QTest.keyClicks(page.input, "/usr/bin/xterm")
    QTest.mouseClick(page.add_button, Qt.MouseButton.LeftButton)
    assert page.entries() == ("notepad",)
    assert "/usr/bin/xterm" in page.status.text()

    # The same entry twice is one entry, not two.
    QTest.keyClicks(page.input, "Notepad")
    QTest.mouseClick(page.add_button, Qt.MouseButton.LeftButton)
    assert page.entries() == ("notepad",)
    assert "Notepad" in page.status.text()

    assert window.save() is not None
    assert load(tmp_path / "config.toml").get("capture.probe_allowlist") == ["notepad"]

    page.list.setCurrentRow(0)
    QTest.mouseClick(page.remove_button, Qt.MouseButton.LeftButton)
    assert page.entries() == ()
    assert "notepad" in page.status.text()
    window.save()
    assert load(tmp_path / "config.toml").get("capture.probe_allowlist") == []


def test_withdrawing_the_probe_consent_is_one_click_and_is_written(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = make_window(tmp_path)
    page = window.probe_settings
    assert page.revoke_button.isEnabled() is False
    assert page.consent.text().startswith("No live capture probe was confirmed")

    window.config.set("capture.probe_consent", True)
    page.load_from_config(window.config)
    assert page.revoke_button.isEnabled() is True
    assert page.consent.text().startswith("A live capture probe was confirmed")

    QTest.mouseClick(page.revoke_button, Qt.MouseButton.LeftButton)

    assert window.config.get("capture.probe_consent") is False
    assert page.revoke_button.isEnabled() is False
    assert page.status.text() == (
        "The consent was withdrawn: the next probe shows the notice again."
    )
    assert load(tmp_path / "config.toml").get("capture.probe_consent") is False


def test_the_memory_tab_shows_what_was_stored(app, tmp_path) -> None:
    """The browser is a screen now, not only an exported class: opening the tab reads the store."""
    from coachhud.memory import MemoryStore

    config = load(tmp_path / "config.toml")
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    store = MemoryStore(config, clock=lambda: 1_700_000_000.0)
    store.remember("the alpha opener comes from the north", collection="global")
    window = MainWindow(
        config,
        asker=lambda question, **toggles: Outcome(),
        window_state=lambda: None,
        memory_store_factory=lambda: store,
        path=tmp_path / "config.toml",
        trigger_threaded=False,
    )
    # Nothing is read while the tab is closed; opening it loads the entries.
    assert window.memory_browser.table.rowCount() == 0
    window.settings_dialog.open_section("memory")
    assert window.memory_browser.table.rowCount() == 1
    assert "alpha opener" in window.memory_browser.table.item(0, 2).text()
    assert "1 shown" in window.memory_browser.status.text()


def _mem_outcome(*, state: str = "stored", collection: str = "profile:default", reason: str = ""):
    from types import SimpleNamespace

    outcome = Outcome()
    outcome.memory = SimpleNamespace(state=state, collection=collection, reason=reason)
    return outcome


def test_the_indicator_says_writing_while_the_ask_runs(app, tmp_path) -> None:
    release = threading.Event()
    started_asking = threading.Event()

    def slow(question: str, **toggles: bool) -> Outcome:
        started_asking.set()
        release.wait(5)
        return _mem_outcome()

    window = make_window(tmp_path, asker=slow)
    assert window.memory_write_state() == "idle"
    window.ask_now()
    assert started_asking.wait(5)
    # While the answer is still being produced the pill says a write may be coming...
    assert window.memory_write_state() == "writing"
    assert window.memory_state.text() == window.translator.text("memory.recording")
    release.set()
    wait_for_ask(window)
    # ...and when it lands it names the outcome, from the same write the answer carries.
    assert window.memory_write_state() == "stored"
    assert window.memory_state.text() == window.translator.text("memory.recorded")


def test_a_failed_memory_write_is_shown_with_its_reason(app, tmp_path) -> None:
    window = make_window(
        tmp_path,
        asker=lambda question, **toggles: _mem_outcome(
            state="failed", reason="the database is locked"
        ),
    )
    window.ask_now()
    wait_for_ask(window)
    assert window.memory_write_state() == "failed"
    assert "the database is locked" in window.memory_state.text()
    assert window.memory_state.property("state") == "warn"


def test_with_autocapture_off_the_indicator_stays_dark(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("memory.autocapture", False)
    window.ask_now()
    wait_for_ask(window)
    assert window.memory_write_state() == "off"
    assert not window.memory_state.isVisible()


def test_the_memory_pill_hides_itself_after_being_remembered(app, tmp_path) -> None:
    window = make_window(tmp_path, asker=lambda question, **toggles: _mem_outcome())
    window.ask_now()
    wait_for_ask(window)
    assert window.memory_write_state() == "stored"
    window._hide_memory_indicator()
    assert window.memory_write_state() == "idle"
    assert not window.memory_state.isVisible()


def test_the_window_owns_one_local_runtime_so_the_server_has_one_owner(app, tmp_path) -> None:
    # The llama-server child belongs to one manager: the page that starts it and the ask
    # that uses it must reach the same object, or the second ask is told another server
    # holds the lock and the idle limit watches a server nobody started.
    from coachhud.llamacpp.server import ServerState

    class Server:
        def status(self) -> ServerState:
            return ServerState()

        def logs(self, limit: int = 0):
            return ()

    servers: list[object] = []

    def server_factory() -> object:
        servers.append(Server())
        return servers[-1]

    window = make_window(tmp_path, server_manager_factory=server_factory)

    runtime = window.local_runtime()

    assert window.local_runtime() is runtime
    assert window.local_model_page.server() is runtime.server
    assert len(servers) == 1


def test_the_state_tick_unloads_an_idle_bundled_server(app, tmp_path) -> None:
    # llamacpp.idle_unload_s is a lever only if something ticks: the window's state clock
    # is what stops the bundled server, and only while that provider is the selected one.
    class Local:
        def __init__(self) -> None:
            self.calls = 0

        def unload_if_idle(self) -> bool:
            self.calls += 1
            return True

    local = Local()
    window = make_window(tmp_path)
    window._local = local
    window.config.set("provider.id", "llamacpp-managed")
    window.config.set("llamacpp.idle_unload_s", 60)

    assert window._unload_idle_local() is True
    assert local.calls == 1

    window.config.set("provider.id", "echo")
    assert window._unload_idle_local() is False
    assert local.calls == 1


def test_unloading_the_bundled_model_pauses_the_coach_before_any_request(app, tmp_path) -> None:
    # The manager knows the weights are gone, so the indicator says `model unloaded` at
    # once: the coach must never look like it is thinking while the server is stopped.
    from coachhud.triggers import PAUSE_MODEL_UNLOADED

    clock = ManualClock()

    class Local:
        def unload_if_idle(self) -> bool:
            return True

    window = trigger_window(tmp_path, clock=clock)
    window.config.set("provider.id", "llamacpp-managed")
    window.config.set("llamacpp.idle_unload_s", 60)
    window._local = Local()
    assert window.trigger.continuous.state == RUNNING

    assert window._unload_idle_local() is True

    assert window.trigger.continuous.state == PAUSED
    assert window.trigger.continuous.reason == PAUSE_MODEL_UNLOADED
    shown = window.translator.text("coach.pause.model_unloaded")
    assert window.pause_text(PAUSE_MODEL_UNLOADED) == shown
    assert shown in window.coach_state.text()

    # The retry takes the coach back to observing with no click from the player.
    clock.advance(MainWindow.MODEL_UNLOADED_RETRY_S + 1)
    window.trigger.continuous.tick()
    assert window.trigger.continuous.state == RUNNING


def test_every_pause_reason_is_painted_on_the_indicator(app, tmp_path) -> None:
    """The indicator is the promise made visible: one typed reason per pause, translated."""
    from coachhud.triggers import PAUSE_REASONS

    clock = ManualClock()
    window = trigger_window(tmp_path, clock=clock)
    paused_template = window.translator.text("coach.state.paused", reason="x")

    for reason in PAUSE_REASONS:
        window.trigger.continuous.pause(reason)
        window.refresh_triggers()

        # The state the player sees, not a field on the policy: the sentence carries the
        # reason through the catalogue, so the pause never looks like a crash or a spinner.
        shown = window.coach_state.text()
        assert window.pause_text(reason) in shown, reason
        assert shown.startswith(paused_template.split("x")[0])
        assert window.coach_button.text() == window.translator.text("coach.start")
        assert window.trigger_continuous_state.text() != ""

        window.trigger.continuous.resume()
        window.refresh_triggers()
        assert window.coach_state.text() != shown


def test_no_pause_reason_is_shown_as_a_raw_english_token_abroad(app, tmp_path) -> None:
    """Every reason has a sentence in every shipped locale, not only in `en`."""
    from coachhud.i18n import available_languages, load_catalog
    from coachhud.triggers import PAUSE_REASONS

    # A provider pause carries its retry delay in the reason; the sentence is the same key.
    english = {
        key: text for key, text in load_catalog("en").items() if key.startswith("coach.pause.")
    }
    assert len(english) == len(PAUSE_REASONS)
    for locale in available_languages():
        catalogue = load_catalog(locale)
        sentences = {key: text for key, text in catalogue.items() if key.startswith("coach.pause.")}
        # One sentence per reason, and never an English placeholder left in a translation:
        # a pause the player cannot read is a pause that looks like a crash.
        assert set(sentences) == set(english), locale
        assert all(text.strip() for text in sentences.values()), locale
        if locale != "en":
            assert sentences != english, locale


def attached_config(tmp_path, **values) -> Config:
    """Return a configuration that reports one attached window, for the trigger guards."""
    config = load(tmp_path / "config.toml")
    config.set("capture.target_process", GAME.process)
    for key, value in values.items():
        config.set(key, value)
    return config


def trigger_window(
    tmp_path,
    config=None,
    *,
    asker=None,
    backend=None,
    clock=None,
    stop_backend=None,
    window_state=None,
) -> MainWindow:
    """Build the window with recording backends and a hand-advanced clock."""
    asked: list[str] = []

    def recording(question: str, **toggles: bool) -> Outcome:
        asked.append(question)
        return Outcome()

    # The coaching policy reads one frame per tick; a synthetic grabber produces a moving
    # marker, so the loop has a real change signal without a display or a game.
    probe = FakeGrabber(320, 180, animate=True)
    window = MainWindow(
        config if config is not None else attached_config(tmp_path),
        asker=asker or recording,
        window_state=window_state if window_state is not None else (lambda: GAME),
        path=tmp_path / "config.toml",
        hotkey_backend=backend if backend is not None else RecordingHotkey(),
        stop_hotkey_backend=stop_backend if stop_backend is not None else RecordingHotkey(),
        trigger_threaded=False,
        trigger_clock=clock if clock is not None else ManualClock(),
        coach_probe=probe.peek,
    )
    window.asked = asked  # the assertion handle of every test below
    return window


def test_the_window_registers_the_configured_stored_accelerator(app, tmp_path) -> None:
    from PySide6.QtCore import Qt  # noqa: F401  (the page is walked through its widgets)

    config = attached_config(tmp_path, **{"coach.ask_hotkey": "Ctrl+Alt+H"})
    backend = RecordingHotkey()
    window = trigger_window(tmp_path, config, backend=backend)

    # The Triggers tab stores a string; the window is what really registers it. The binding
    # is the capability, so it is asserted on the backend, not on the form field.
    assert backend.bound is not None
    assert backend.bound.text == "Ctrl+Alt+H"
    assert window.trigger.hotkey_state()["state"] == "bound"
    assert window.trigger_hotkey_state.text() == "Hotkey Ctrl+Alt+H is bound through recording."


def test_the_accelerator_asks_through_the_same_path_as_the_button(app, tmp_path) -> None:
    config = attached_config(tmp_path, **{"coach.ask_hotkey": "Ctrl+Alt+H"})
    backend = RecordingHotkey()
    window = trigger_window(tmp_path, config, backend=backend)

    backend.callback()
    assert window.trigger.coordinator.wait_idle(5)
    QApplication.processEvents()

    # One press, one ask, and the answer lands in the window the user is looking at.
    assert window.asked == [""]
    assert "Left, past the arch" in window.answer.toPlainText()
    assert window.ask_status.text()


def test_the_stop_accelerator_is_registered_and_silences_the_voice(app, tmp_path) -> None:
    config = attached_config(tmp_path, **{"coach.stop_hotkey": "Ctrl+Alt+S"})
    stop_backend = RecordingHotkey()
    window = trigger_window(tmp_path, config, stop_backend=stop_backend)

    # The stop accelerator has its own registration: pressing it must never open a
    # request, only cut the voice the player is hearing.
    assert stop_backend.bound is not None
    assert stop_backend.bound.text == "Ctrl+Alt+S"
    assert window.trigger.stop_hotkey_state()["state"] == "bound"
    assert window.trigger_stop_hotkey_state.text() == (
        "Stop the voice: Hotkey Ctrl+Alt+S is bound through recording."
    )

    stop_backend.callback()
    QApplication.processEvents()
    assert window.asked == []
    assert window.status.text() == window.translator.text("voice.stopped")


def test_the_stop_accelerator_is_typed_into_the_triggers_form(app, tmp_path) -> None:
    from PySide6.QtTest import QTest

    window = trigger_window(tmp_path)
    field = window.triggers_form.widgets["stop_hotkey"]
    field.clear()
    QTest.keyClicks(field, "Ctrl+Alt+S")
    window.save()

    assert window.config.get("coach.stop_hotkey") == "Ctrl+Alt+S"


def test_safe_mode_shows_the_coach_paused_with_its_reason(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.triggers import PAUSED, RUNNING

    clock = ManualClock()
    window = trigger_window(
        tmp_path, attached_config(tmp_path, **{"app.safe_mode": True}), clock=clock
    )

    # The contract lists `safe-mode` among the typed pauses with a visible reason, and the
    # docs say it ends by leaving safe mode. A window that shows "off" instead, or that lets
    # the timer run, would be the bug this test exists for.
    assert window.trigger.continuous.state == PAUSED
    assert window.trigger.continuous.reason == "safe-mode"
    assert window.coach_state.text() == "Paused: safe-mode"
    assert window.coach_button.text() == "Start the coach"
    # The note is the disclosure: it says what safe mode holds off, and the coach is now one
    # of those things, so the copy cannot drift from the behaviour.
    assert "coach is paused" in window.safe_mode_note.text()

    # Nothing is captured and nothing is asked, however many ticks the timer would fire.
    for _ in range(4):
        clock.advance(30)
        assert not window.trigger.continuous.tick().accepted
    QApplication.processEvents()
    assert window.asked == []

    # The switch is one control, and this pause is not the player's to lift: the click keeps
    # the typed reason on the indicator instead of starting a loop safe mode forbids.
    QTest.mouseClick(window.coach_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert window.trigger.continuous.state == PAUSED
    assert window.coach_state.text() == "Paused: safe-mode"
    # And the click did not turn it into a user pause the next profile load would honour.
    assert window.config.active_profile not in window.config.get("coach.paused_profiles", [])

    # Leaving safe mode is what releases it: the same file without the flag starts normally.
    window.trigger.close()
    released = trigger_window(
        tmp_path, attached_config(tmp_path, **{"app.safe_mode": False}), clock=clock
    )
    assert released.trigger.continuous.state == RUNNING
    released.trigger.close()


def test_the_coach_starts_itself_and_the_button_silences_it(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.triggers import COACH_QUESTION

    clock = ManualClock()
    window = trigger_window(tmp_path, clock=clock)

    # The coach is the product: a window is attached, so it is already armed. Nothing had to
    # be clicked for that, and the first screen says so.
    assert window.trigger.continuous.state == RUNNING
    assert window.trigger_continuous_button.text() == "Stop the coach"
    assert "armed" in window.coach_state.text()
    assert window.coach_button.text() == "Stop the coach"
    # The continuous-mode switch is the first-screen primary control and says what it does.
    assert window.coach_button.property("variant") == "primary"
    assert window.coach_button.toolTip() == window.translator.text("coach.toggle_hint")

    # Warm-up is two frames, then one real change that settles across the debounce: the
    # timer is the capability, so it is advanced by the injected clock and never by sleeping.
    for _ in range(4):
        clock.advance(4)
        window.trigger.continuous.tick()
        assert window.trigger.coordinator.wait_idle(5)
    QApplication.processEvents()

    assert len(window.asked) == 1
    assert window.asked[0] == COACH_QUESTION
    assert "1 advice" in window.trigger_continuous_state.text()

    QTest.mouseClick(window.trigger_continuous_button, Qt.MouseButton.LeftButton)

    # One control: the click pauses with a typed reason and the button now says what the
    # next click does.
    assert window.trigger.continuous.state == PAUSED
    assert "user paused" in window.trigger.continuous.reason
    assert window.trigger_continuous_button.text() == "Start the coach"
    assert window.trigger_continuous_state.text().startswith("Continuous mode is paused:")
    assert window.coach_state.text().startswith("Paused:")
    assert window.coach_button.text() == "Start the coach"

    # The same switch from the first screen: one capability, two places to reach it.
    QTest.mouseClick(window.coach_button, Qt.MouseButton.LeftButton)
    assert window.trigger.continuous.state == RUNNING
    assert window.coach_button.text() == "Stop the coach"


def test_a_refused_accelerator_is_explained_and_ask_now_keeps_working(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    config = attached_config(tmp_path, **{"coach.ask_hotkey": "Ctrl+Alt+H"})
    backend = RecordingHotkey(failure="another program already owns Ctrl+Alt+H")
    window = trigger_window(tmp_path, config, backend=backend)

    # Windows refusing a combination is a state, not a crash, and it never removes the
    # only trigger a player is guaranteed to have.
    assert backend.bound is None
    assert window.trigger.hotkey_state()["state"] == "refused"
    assert window.trigger_hotkey_state.text() == (
        "Hotkey Ctrl+Alt+H was refused: another program already owns Ctrl+Alt+H"
    )

    window.question.setText("Where now?")
    QTest.mouseClick(window.ask_button, Qt.MouseButton.LeftButton)
    wait_for_ask(window)

    assert window.asked == ["Where now?"]
    assert "Left, past the arch" in window.answer.toPlainText()


def test_saving_a_changed_accelerator_rebinds_the_window(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    config = attached_config(tmp_path, **{"coach.ask_hotkey": "Ctrl+Alt+H"})
    backend = RecordingHotkey()
    window = trigger_window(tmp_path, config, backend=backend)
    assert backend.bound is not None and backend.bound.text == "Ctrl+Alt+H"

    field = window.triggers_form.widgets["ask_hotkey"]
    QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(field, "Ctrl+Alt+J")
    assert window.save() is not None

    # A save is a promise about the running process: the old combination is released and
    # the new one is registered now, without waiting for a restart.
    assert backend.bound is not None and backend.bound.text == "Ctrl+Alt+J"
    assert "Ctrl+Alt+J" in window.trigger_hotkey_state.text()
    assert "Ctrl+Alt+H is bound" not in window.trigger_hotkey_state.text()


def test_an_online_profile_coaches_and_shows_the_risk_warning(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    config = attached_config(tmp_path)
    config.profile()["context"] = "online"
    window = trigger_window(tmp_path, config)

    # The player owns the decision: the coach runs on an online profile too, and the
    # warning is the price of that choice, not a refusal.
    assert window.trigger.continuous.state == RUNNING
    assert window.trigger.continuous.warning()
    window._refresh_online_warning()
    assert not window.online_warning.isHidden()

    QTest.mouseClick(window.coach_button, Qt.MouseButton.LeftButton)
    assert window.trigger.continuous.state == PAUSED
    assert window.coach_button.text() == "Start the coach"


def test_a_refused_start_before_attaching_does_not_cancel_the_auto_arm(app, tmp_path) -> None:
    """A refused Start is not a stop: attaching the window still arms the coach."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    config = load(tmp_path / "config.toml")
    window = trigger_window(tmp_path, config, window_state=lambda: None)
    assert window.trigger.continuous.state == "off"
    assert window.coach_state.text() == window.translator.text("home.coach_waiting")

    # The player clicks the first-screen switch before picking a window: the request is
    # refused with the reason, and it must not be remembered as a deliberate stop.
    QTest.mouseClick(window.coach_button, Qt.MouseButton.LeftButton)
    assert window.trigger.continuous.state == "off"
    assert window.coach_state.text() == window.translator.text("home.coach_waiting")

    # Attaching the window from the picker is the consent: the coach arms on its own.
    config.set("capture.target_process", GAME.process)
    config.set("capture.target_class", GAME.window_class)
    config.set("capture.target_hwnd", 4242)
    config.set("capture.target_handle", GAME.handle)
    window.refresh_state()
    assert window.trigger.continuous.state == RUNNING
    assert window.coach_button.text() == window.translator.text("coach.stop")
    window.trigger.close()


def test_a_configuration_with_the_coach_off_does_not_start_it(app, tmp_path) -> None:
    config = attached_config(tmp_path, **{"coach.enabled": False})
    window = trigger_window(tmp_path, config)

    assert window.trigger.continuous.state == OFF
    assert (
        window.coach_state.text() == "The coach is stopped. Start it to be coached while you play."
    )
    assert window.coach_button.text() == "Start the coach"
    # The switch stays reachable and starts the coach again from the first screen.
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(window.coach_button, Qt.MouseButton.LeftButton)
    assert window.trigger.continuous.state == RUNNING
    assert window.coach_button.text() == "Stop the coach"
    # Starting it from the first-screen trigger also turns the setting back on, so the
    # coach stays started after a restart instead of reverting to off.
    assert window.config.get("coach.enabled") is True
    enabled_box = window.triggers_form.widgets["enabled"]
    assert enabled_box.isChecked()
    assert load(tmp_path / "config.toml").get("coach.enabled") is True


def test_online_and_offline_profiles_share_the_same_coach_controls(app, tmp_path) -> None:
    """Continuous mode is one loop on both contexts; only the warning differs."""
    offline = trigger_window(tmp_path, attached_config(tmp_path))
    online_config = attached_config(tmp_path)
    online_config.profile()["context"] = "online"
    online = trigger_window(tmp_path, online_config)

    assert offline.trigger.continuous.state == online.trigger.continuous.state == RUNNING
    assert offline.coach_button.isEnabled() and online.coach_button.isEnabled()
    assert offline.coach_button.text() == online.coach_button.text() == "Stop the coach"
    assert offline.coach_state.text() == online.coach_state.text()
    assert offline.trigger.continuous.warning() == ""
    assert online.trigger.continuous.warning()
    offline.trigger.close()
    online.trigger.close()


# ---------------------------------------------------------------- profiles (issue #57)
def test_the_footer_switcher_lists_the_profiles_and_switches_the_active_one(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("profiles.arpg.game", "Sample ARPG")
    window.refresh_profiles()

    labels = [window.profile_combo.itemText(index) for index in range(window.profile_combo.count())]
    assert labels == ["default", "Sample ARPG"]

    index = window.profile_combo.findData("arpg")
    window.profile_combo.setCurrentIndex(index)
    window.profile_combo.activated.emit(index)

    assert window.config.active_profile == "arpg"
    assert "arpg" in window.status.text()
    # Switching is a save, not a second way to write the file.
    assert load(tmp_path / "config.toml").active_profile == "arpg"


def test_switching_to_an_online_profile_asks_first_and_can_be_refused(app, tmp_path) -> None:
    asked: list[str] = []
    window = make_window(tmp_path, confirm=lambda title, body: asked.append(title) or False)
    window.config.set("profiles.arpg.context", "online")
    window.refresh_profiles()

    window.switch_profile("arpg")

    assert asked and "Mark this profile as online?" in asked[0]
    assert window.config.active_profile == "default"
    assert "not switched" in window.status.text()


def test_an_accepted_online_switch_shows_the_warning_and_persists(app, tmp_path) -> None:
    window = make_window(tmp_path, confirm=lambda title, body: True)
    window.config.set("profiles.arpg.context", "online")
    window.refresh_profiles()

    window.switch_profile("arpg")

    assert window.config.active_profile == "arpg"
    assert not window.online_warning.isHidden()
    assert load(tmp_path / "config.toml").active_profile == "arpg"


def test_a_profile_created_on_its_page_lands_in_the_file_after_a_save(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = make_window(tmp_path)
    window.profiles_page.config = window.config
    window.profiles_page.name_edit.setText("arpg")

    QTest.mouseClick(window.profiles_page.create_button, Qt.MouseButton.LeftButton)
    saved = window.save()

    assert saved is not None
    assert "arpg" in load(tmp_path / "config.toml").profiles()
    assert window.profile_combo.findData("arpg") >= 0


def test_switching_to_a_profile_that_does_not_exist_says_so_instead_of_raising(
    app, tmp_path
) -> None:
    window = make_window(tmp_path)

    assert window.switch_profile("shooter") == ""
    assert "does not exist" in window.status.text()
    assert window.config.active_profile == "default"


# ---------------------------------------------------- the coach can be taught (M11)
def test_renaming_a_profile_through_the_window_moves_its_lessons(app, tmp_path) -> None:
    """The game namespace is the profile id: a rename must carry the lessons with it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.memory import FactStore, MemoryStore

    window = make_window(tmp_path)
    window.config.set("memory.enabled", True)
    window.config.set("memory.db_path", str(tmp_path / "memory.db"))
    window.config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    window.config.require_valid()
    page = window.profiles_page
    QTest.keyClicks(page.name_edit, "arpg")
    QTest.mouseClick(page.create_button, Qt.MouseButton.LeftButton)
    assert window.switch_profile("arpg") == "arpg"

    store = MemoryStore(window.config)
    store.remember_teaching("those four minions are mine")
    facts = FactStore(window.config)
    facts.correct_ownership("minions", "mine")
    assert [entry.text for entry in store.entries("game:arpg")]

    page.refresh("arpg")
    page._select("arpg")
    QTest.keyClicks(page.rename_edit, "sample-arpg")
    QTest.mouseClick(page.rename_button, Qt.MouseButton.LeftButton)

    assert window.config.active_profile == "sample-arpg"
    assert store.entries("game:arpg") == []
    moved = MemoryStore(window.config)
    assert [entry.collection for entry in moved.entries()] == ["game:sample-arpg"]
    assert next(entry.text for entry in moved.entries()).endswith("those four minions are mine")
    learned = FactStore(window.config)
    assert learned.lookup("entity.ownership:minions") is not None
    learned.close()
    moved.close()
    store.close()
    facts.close()


def test_teaching_the_coach_stores_the_lesson_for_this_game(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = make_window(tmp_path)
    window.config.set("memory.enabled", True)
    window.config.set("memory.autocapture", True)
    window.config.set("memory.db_path", str(tmp_path / "memory.db"))
    window.config.set("profiles.default.game", "Path of Exile 2")
    window.config.require_valid()

    QTest.mouseClick(window.teach_input, Qt.MouseButton.LeftButton)
    QTest.keyClicks(window.teach_input, "those four minions are mine")
    QTest.mouseClick(window.teach_button, Qt.MouseButton.LeftButton)

    assert "Learned for Path of Exile 2" in window.teach_status.text()
    assert window.teach_input.text() == ""

    from coachhud.memory import MemoryStore

    store = MemoryStore(window.config)
    lessons = store.teachings()
    store.close()
    assert [hit.entry.collection for hit in lessons] == ["game:default"]
    assert "those four minions are mine" in lessons[0].entry.text


def test_teaching_with_memory_off_still_learns_the_fact(app, tmp_path) -> None:
    """Learning never depends on the memory backend: the correction is kept as a fact."""
    window = make_window(tmp_path)
    window.config.set("memory.enabled", False)
    window.config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    window.config.set("profiles.default.game", "Path of Exile 2")
    window.config.require_valid()
    window.teach_input.setText("the door on the left is locked")

    message = window.teach_coach()

    assert message == "Learned for Path of Exile 2: the coach will not repeat that."
    assert window.teach_status.text() == message
    assert window.teach_input.text() == ""

    from coachhud.memory import FactStore

    store = FactStore(window.config)
    facts = store.facts()
    store.close()
    assert [fact.value for fact in facts] == ["the door on the left is locked"]
    assert facts[0].source == "user-corrected"


# ----------------------------------------------------- correcting the last advice
def coach_history(tmp_path, *, advising: bool = True):
    """Return a history with one pushed advisory, plus an answer the player asked for.

    The ask is appended last on purpose: it is the newest record on disk, and the ask box
    has to bind a correction to the advisory, never to the player's own question.
    """
    from coachhud.delivery.base import Answer
    from coachhud.delivery.history import HistoryStore
    from coachhud.prompts import MODE_ASK, MODE_COACH

    store = HistoryStore(tmp_path / "history.jsonl", max_entries=20)
    if advising:
        store.append(
            Answer(
                text="Kill the four minions before the boss.",
                game="Practice Game",
                mode=MODE_COACH,
                fingerprint="a1b2c3d4",
            )
        )
    store.append(
        Answer(
            text="An answer the player asked for.",
            question="what now",
            game="Practice Game",
            mode=MODE_ASK,
        )
    )
    return store


def correction_window(tmp_path, store):
    """Build the window with a temporary history and a temporary fact store."""
    from coachhud.memory import FactStore

    config = load(tmp_path / "config.toml")
    facts = FactStore(
        config, path=tmp_path / "learning.db", session_id="corrections", persist_session=True
    )
    window = MainWindow(
        config,
        asker=lambda question, **toggles: Outcome(),
        window_state=lambda: None,
        path=tmp_path / "config.toml",
        history_store_factory=lambda: store,
        fact_store_factory=lambda: facts,
        trigger_threaded=False,
    )
    return window, facts


def test_the_ask_box_binds_a_correction_to_the_last_advice(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window, facts = correction_window(tmp_path, coach_history(tmp_path))
    assert window.last_advice_record()["fingerprint"] == "a1b2c3d4"

    QTest.mouseClick(window.correction_subject, Qt.MouseButton.LeftButton)
    QTest.keyClicks(window.correction_subject, "the four minions")
    QTest.mouseClick(window.correction_buttons["mine"], Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    # The player's sentence became a fact about those entities, not another chat turn.
    stored = facts.lookup("entity.ownership:the-four-minions")
    assert stored is not None and stored.value == "mine"
    assert stored.source == "user-corrected"
    # It bound to the advisory the coach pushed, never to the newer asked answer.
    assert stored.evidence.startswith("ownership mine: the player corrected advice #a1b2c3d4")
    assert "Kill the four minions" in stored.evidence
    # Which is the whole point: the next tick contradicts the fact and is silenced.
    assert facts.contradictions("Kill the four minions before the boss.") == [stored]
    assert window.correction_status.text().startswith("Learned for")
    assert window.correction_subject.text() == ""


def test_a_correction_without_a_name_asks_which_entities(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window, facts = correction_window(tmp_path, coach_history(tmp_path))

    QTest.mouseClick(window.correction_buttons["mine"], Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    assert window.correction_status.text() == window.translator.text("history.correct_need_subject")
    assert facts.lookup("entity.ownership:") is None
    assert [fact for fact in facts.facts() if fact.scope == "game"] == []


def test_the_ignore_button_marks_the_advice_wrong_for_the_next_tick(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window, facts = correction_window(tmp_path, coach_history(tmp_path))

    QTest.mouseClick(window.correction_buttons["ignore"], Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    # A rejection is not an ownership label: the sentence itself is marked wrong, and the
    # pipeline reads it back from the advice text alone.
    assert facts.rejected("Kill the four minions before the boss.") is not None
    assert facts.lookup("entity.ownership:the-four-minions") is None
    assert window.correction_status.text().startswith("Marked as wrong for")


def test_the_ask_box_says_so_when_the_coach_has_not_spoken(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window, facts = correction_window(tmp_path, coach_history(tmp_path, advising=False))
    assert window.last_advice_record() is None

    QTest.mouseClick(window.correction_buttons["mine"], Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    assert window.correction_status.text() == window.translator.text("ask.correction_none")
    assert facts.facts() == []


def test_the_ask_box_uses_the_tracked_entities_when_the_field_is_empty(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.delivery.base import Answer
    from coachhud.prompts import MODE_COACH

    store = HistoryStore(tmp_path / "history.jsonl", max_entries=20)
    store.append(
        Answer(
            text="Kill the four minions before the boss.",
            game="Practice Game",
            mode=MODE_COACH,
            fingerprint="a1b2c3d4",
        )
    )
    # ``append`` serialises an Answer, which carries no entity list: the tracked names are
    # written by hand here, the way the loop that tracks them writes them.
    path = tmp_path / "history.jsonl"
    payload = json.loads(path.read_text(encoding="utf-8").strip().splitlines()[-1])
    payload["entities"] = ["the four minions"]
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    store = HistoryStore(path, max_entries=20)
    window, facts = correction_window(tmp_path, store)

    QTest.mouseClick(window.correction_buttons["neutral"], Qt.MouseButton.LeftButton)
    QApplication.processEvents()

    stored = facts.lookup("entity.ownership:the-four-minions")
    assert stored is not None and stored.value == "neutral"
    assert window.correction_status.text().startswith("Learned for")


def test_the_stop_control_ends_a_running_ask(app, tmp_path) -> None:
    # One request in flight is only usable if it can be ended: the stop control appears
    # while the worker runs, clicking it cancels the request, and the panel says so
    # instead of accusing the provider of a failure the player caused.
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    stopped = threading.Event()
    release = threading.Event()

    def asker(question: str, **toggles: bool) -> Outcome:
        release.wait(5)
        return Outcome()

    def canceller() -> None:
        stopped.set()
        release.set()

    window = make_window(tmp_path, asker=asker, canceller=canceller)
    assert window.stop_button.isHidden(), "the stop control is offered before anything runs"

    window.question.setText("what now?")
    window.ask_now()
    QApplication.processEvents()
    assert not window.stop_button.isHidden(), "no stop control while the ask runs"

    QTest.mouseClick(window.stop_button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert stopped.is_set(), "the click did not reach the cancellation hook"
    assert window.answer.toPlainText() == window.translator.text("ask.cancelled")

    wait_for_ask(window)
    assert window.stop_button.isHidden()
    assert window.ask_button.isEnabled()
    # A cancelled ask is an outcome, not an error: the failure sentence never appears.
    assert "failed" not in window.answer.toPlainText().lower()


def test_an_answer_that_lands_after_the_stop_is_not_shown(app, tmp_path) -> None:
    # The order of two events decided what the panel said: the stop writes "cancelled" and
    # the worker, already on its way out, delivered an answer that overwrote it. A request
    # the player ended stays ended, whichever of the two the event loop handles first.
    release = threading.Event()

    def asker(question: str, **toggles: bool) -> Outcome:
        release.wait(5)
        return Outcome("Left, past the arch, then hold the cooldown for the pack.")

    window = make_window(tmp_path, asker=asker, canceller=lambda: release.set())
    window.question.setText("what now?")
    window.ask_now()
    QApplication.processEvents()

    assert window.cancel_ask() is True
    QApplication.processEvents()

    wait_for_ask(window)
    assert window.answer.toPlainText() == window.translator.text("ask.cancelled")
    assert "past the arch" not in window.answer.toPlainText()


def test_a_finished_ask_puts_the_stop_control_away(app, tmp_path) -> None:
    window = make_window(tmp_path, canceller=lambda: None)
    window.ask_now()
    wait_for_ask(window)
    assert window.stop_button.isHidden()
    assert window.ask_button.isEnabled()
    assert window.answer.toPlainText() == ANSWER


def test_the_language_hint_is_raised_only_by_a_local_model_outside_tier_one(app, tmp_path) -> None:
    # The answer language is a free field and the bundled engine is the default install, so
    # the pair "small local model + a language we do not ship" is common. The contract asks
    # for a visible hint instead of a promise of parity, and only for that pair: a cloud model
    # of any size is not what the sentence is about, and a Tier 1 language is not degraded.
    window = make_window(tmp_path)
    assert window.language_hint.isHidden()  # the factory provider is not the bundled one

    window.provider_picker.select("llamacpp-managed")
    window.language_form.widgets["answer_language"].setText("ja-JP")
    assert not window.language_hint.isHidden()
    # The sentence names the language with the label the UI already uses for it, so a
    # translated interface does not switch to an English name mid-sentence.
    assert window.language_hint.text() == window.translator.text(
        "language.local_quality", language="日本語"
    )

    # The name works as well as the code: the field is free text, not a dropdown.
    window.language_form.widgets["answer_language"].setText("Japanese")
    assert "日本語" in window.language_hint.text()

    # A Tier 1 language is what the interface itself speaks: no hint, no leftover text.
    window.language_form.widgets["answer_language"].setText("it")
    assert window.language_hint.isHidden()
    assert window.language_hint.text() == ""


def test_the_language_hint_follows_the_interface_language_when_the_answer_field_is_empty(
    app, tmp_path
) -> None:
    """An empty answer language follows the interface, so a Tier 2/3 UI raises the hint."""
    window = make_window(tmp_path)
    window.provider_picker.select("llamacpp-managed")
    # The factory interface is English (Tier 1) and the answer field is empty: no hint.
    assert window.language_form.widgets["answer_language"].text() == ""
    assert window.language_hint.isHidden()

    window.language_form.choose("language", "ja-JP")

    assert not window.language_hint.isHidden()
    assert window.language_hint.text() == window.translator.text(
        "language.local_quality", language="日本語"
    )

    # Back to a Tier 1 interface: the hint goes away with the language.
    window.language_form.choose("language", "en")
    assert window.language_hint.isHidden()
    assert window.language_hint.text() == ""
    window.close()


def test_the_language_hint_stays_off_until_a_local_model_is_selected(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.language_form.widgets["answer_language"].setText("ja-JP")
    assert window.language_hint.isHidden()

    window.provider_picker.select("llamacpp-managed")
    assert not window.language_hint.isHidden()

    # Switching back to a cloud provider takes the sentence away with it.
    window.provider_picker.select("openai")
    assert window.language_hint.isHidden()
    assert window.language_hint.text() == ""


def test_the_language_hint_lives_on_the_language_page(app, tmp_path) -> None:
    # A hint nobody can reach is not a hint: it has to be a child of the page the user edits.
    window = make_window(tmp_path)
    page = window._pages["language"]
    assert page.isAncestorOf(window.language_hint)


def test_switching_profile_reloads_the_profile_coaching_overrides(app, tmp_path) -> None:
    """A profile switch shows the new game's cadence immediately, not after a restart."""
    window = make_window(tmp_path)
    window.config.set("profiles.arpg.coach.tick_interval_s", 2)
    assert not window.profile_coach_form.boxes["tick_interval_s"].isChecked()

    window.switch_profile("arpg")

    assert window.config.active_profile == "arpg"
    assert window.profile_coach_form.boxes["tick_interval_s"].isChecked()
    assert window.profile_coach_form.widgets["tick_interval_s"].value() == 2
    window.switch_profile("default")
    assert not window.profile_coach_form.boxes["tick_interval_s"].isChecked()
    assert window.profile_coach_form.widgets["tick_interval_s"].value() == 4
    window.close()


def test_switching_profile_reloads_the_profile_voice_overrides(app, tmp_path) -> None:
    """The Voice page shows the new game's voice and rate as soon as the profile changes."""
    window = make_window(tmp_path)
    window.config.set("profiles.arpg.tts.voice", "nova")
    window.config.set("profiles.arpg.tts.rate", 1.5)
    assert not window.profile_voice_form.boxes["voice"].isChecked()

    window.switch_profile("arpg")

    assert window.profile_voice_form.boxes["voice"].isChecked()
    assert window.profile_voice_form.widgets["voice"].text() == "nova"
    assert window.profile_voice_form.boxes["rate"].isChecked()
    assert window.profile_voice_form.widgets["rate"].value() == 1.5
    window.switch_profile("default")
    assert not window.profile_voice_form.boxes["voice"].isChecked()
    assert window.profile_voice_form.widgets["voice"].text() == "alloy"
    window.close()


def _edit_file_on_disk(path, key: str, value: object) -> None:
    """Change one key through a second Config object and move the mtime forward.

    A save in the same instant as the window's own read can land on the same filesystem
    timestamp (a coarse clock on Windows); bumping the mtime by two seconds makes the
    edit unambiguous, the same way a user saving minutes later would.
    """
    fresh = load(path)
    fresh.set(key, value)
    fresh.save(path)
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


def test_an_edit_on_disk_is_reloaded_on_the_next_state_tick(app, tmp_path) -> None:
    """The GUI reloads the file when it changes on disk, as the configuration page says."""
    path = tmp_path / "config.toml"
    load(path).save()
    window = make_window(tmp_path)
    assert window.search_settings.enabled.isChecked()
    assert window.toggle_search.isChecked()

    _edit_file_on_disk(path, "search.enabled", False)
    window.refresh_state()

    assert window.config.get("search.enabled") is False
    assert not window.search_settings.enabled.isChecked()
    assert not window.toggle_search.isChecked()
    window.close()


def test_a_broken_edit_on_disk_is_logged_once_and_keeps_the_running_configuration(
    app, tmp_path, caplog
) -> None:
    """A file that does not validate is not applied half-way and does not crash the tick."""
    path = tmp_path / "config.toml"
    load(path).save()
    window = make_window(tmp_path)
    assert window.search_settings.enabled.isChecked()
    path.write_text('[search]\nenabled = "not a boolean"\n', encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))

    with caplog.at_level(logging.ERROR, logger="coachhud.ui.main_window"):
        window.refresh_state()
        window.refresh_state()

    assert window.config.get("search.enabled") is True
    assert window.search_settings.enabled.isChecked()
    problems = [line for line in caplog.messages if "not applied" in line]
    assert len(problems) == 1
    assert "search.enabled" in problems[0]
    window.close()


def test_the_language_hint_follows_the_profile_answer_language(app, tmp_path) -> None:
    """Editing the profile's answer language on its screen moves the Language-page hint."""
    window = make_window(tmp_path)
    window.provider_picker.select("llamacpp-managed")
    page = window.profiles_page

    QTest.mouseClick(page.answer_edit, Qt.MouseButton.LeftButton)
    QTest.keyClicks(page.answer_edit, "ja-JP")

    assert not window.language_hint.isHidden()
    assert window.language_hint.text() == window.translator.text(
        "language.local_quality", language="日本語"
    )

    QTest.keyClick(page.answer_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(page.answer_edit, Qt.Key.Key_Delete)
    assert window.language_hint.isHidden()
    window.close()


def test_switching_profile_reloads_the_profile_answer_language_hint(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.provider_picker.select("llamacpp-managed")
    window.config.set("profiles.arpg.answer_language", "ja-JP")
    assert window.language_hint.isHidden()

    window.switch_profile("arpg")

    assert not window.language_hint.isHidden()
    window.close()


def test_switching_profile_reloads_the_answer_language_in_the_voice_preview(app, tmp_path) -> None:
    window = make_window(tmp_path)
    window.config.set("delivery.tts_voices", {"it": "Alice", "en": "Guy"})
    window.config.set("profiles.arpg.answer_language", "it")
    window.voice_settings.load_from_config(window.config)
    assert "Guy for en" in window.voice_settings.preview.text()

    window.switch_profile("arpg")

    assert "Alice for it" in window.voice_settings.preview.text()
    window.close()


def test_the_language_page_persists_both_fields(app, tmp_path) -> None:
    """The Language screen is the only editor of the two keys, so a Save keeps its values."""
    window = make_window(tmp_path)
    window.language_form.choose("language", "it")
    window.language_form.widgets["answer_language"].setText("ja-JP")
    saved = window.save()

    assert saved is not None
    reread = load(saved)
    assert reread.get("app.language") == "it"
    assert reread.get("app.answer_language") == "ja-JP"
    window.close()


def test_saving_a_new_interface_language_moves_the_voice_preview(app, tmp_path) -> None:
    """Saving a language on the Language page is what the Voice page starts previewing."""
    window = make_window(tmp_path)
    window.config.set("delivery.tts_voices", {"it": "Alice", "en": "Guy"})
    window.voice_settings.load_from_config(window.config)
    assert "Guy for en" in window.voice_settings.preview.text()

    window.language_form.choose("language", "it")
    assert window.save() is not None

    assert "Alice for it" in window.voice_settings.preview.text()
    window.close()


def test_the_voice_preview_names_the_active_profile_voice_override(app, tmp_path) -> None:
    """The profile voice is what the channel speaks, so the preview has to show it."""
    window = make_window(tmp_path)
    window.config.set("profiles.arpg.tts.voice", "nova")
    window.switch_profile("arpg")

    assert "nova" in window.voice_settings.preview.text()
    assert "profiles.arpg.tts.voice" in window.voice_settings.preview.text()
    window.close()


def test_the_language_page_names_the_profile_answer_language_override(app, tmp_path) -> None:
    """The global field and the profile override can disagree; the page says which one speaks."""
    window = make_window(tmp_path)
    assert window.language_profile_note.isHidden()
    assert window._pages["language"].isAncestorOf(window.language_profile_note)

    window.config.set("profiles.arpg.answer_language", "it")
    window.switch_profile("arpg")

    assert not window.language_profile_note.isHidden()
    assert window.language_profile_note.text() == window.translator.text(
        "language.profile_override", profile="arpg", language="Italiano"
    )

    # Clearing the override through the Profiles screen brings the global field back.
    page = window.profiles_page
    QTest.mouseClick(page.answer_edit, Qt.MouseButton.LeftButton)
    QTest.keyClick(page.answer_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(page.answer_edit, Qt.Key.Key_Delete)

    assert window.language_profile_note.isHidden()
    assert window.language_profile_note.text() == ""
    window.close()


def test_typing_a_profile_answer_language_updates_the_override_note_live(app, tmp_path) -> None:
    window = make_window(tmp_path)
    page = window.profiles_page

    QTest.mouseClick(page.answer_edit, Qt.MouseButton.LeftButton)
    QTest.keyClicks(page.answer_edit, "ja-JP")

    assert not window.language_profile_note.isHidden()
    assert "日本語" in window.language_profile_note.text()
    window.close()


def test_the_capture_region_fields_survive_a_save(app, tmp_path) -> None:
    """The Wayland crop and its portal settings live on the Capture page and must persist."""
    window = make_window(tmp_path)
    form = window.capture_region_form
    QTest.mouseClick(form.widgets["region"], Qt.MouseButton.LeftButton)
    QTest.keyClicks(form.widgets["region"], "10,20,640,360")
    form.widgets["portal_timeout"].setValue(35)
    form.widgets["stream"].setChecked(False)

    saved = window.save()

    assert saved is not None
    reread = load(saved)
    assert reread.get("capture.region") == "10,20,640,360"
    assert reread.get("capture.portal_timeout") == 35
    assert reread.get("capture.stream") is False

    # And an import or reset pushes the new values back into the same controls.
    window.config.set("capture.region", "0,0,320,180")
    window._reload_widgets()
    assert form.widgets["region"].text() == "0,0,320,180"
    window.close()
