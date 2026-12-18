"""Delivery without a display: templates, geometry, history, channels, router."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.delivery import (
    ERROR,
    SENT,
    SKIPPED,
    Answer,
    ChannelResult,
    ClipboardChannel,
    DeliveryError,
    DeliveryRouter,
    HistoryChannel,
    HistoryStore,
    PlacementError,
    Rect,
    TtsChannel,
    identity_attached,
    place,
    prepare,
    render,
    sanitize,
    stack_positions,
    validate_template,
)
from coachhud.delivery.base import DeliveryReport
from coachhud.delivery.templates import TemplateError, brief
from coachhud.prompts import MODE_ASK, MODE_COACH


def make_config(**overrides: object) -> Config:
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    return config


class FakeChannel:
    """A channel that records every text it was asked to show."""

    def __init__(self, name: str, *, failure: str = "") -> None:
        self.name = name
        self.texts: list[str] = []
        self.hidden = 0
        self.failure = failure
        self.closed = False

    def deliver(self, text: str, answer: Answer, config: Config) -> ChannelResult:
        if self.failure:
            raise DeliveryError(self.failure)
        self.texts.append(text)
        return ChannelResult(self.name, SENT, "recorded")

    def hide(self) -> None:
        self.hidden += 1

    def close(self) -> None:
        self.closed = True


class FakeClipboard:
    name = "fake"

    def __init__(self, failure: str = "") -> None:
        self.texts: list[str] = []
        self.failure = failure

    def copy(self, text: str) -> None:
        if self.failure:
            raise DeliveryError(self.failure)
        self.texts.append(text)


class SlowSpeaker:
    """A voice that blocks until the test releases it."""

    name = "slow"

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.texts: list[str] = []
        self.stopped = 0

    def describe(self) -> str:
        return "slow speaker"

    def speak(self, text: str) -> None:
        self.texts.append(text)
        self.started.set()
        self.release.wait(5.0)

    def stop(self) -> None:
        self.stopped += 1


class FailingSpeaker:
    name = "broken"

    def describe(self) -> str:
        return "broken speaker"

    def speak(self, text: str) -> None:
        raise DeliveryError("no voice installed")

    def stop(self) -> None:
        pass


# --------------------------------------------------------------------- templates
def test_sanitize_flattens_html_and_markdown_links() -> None:
    clean = sanitize("<b>Rotate</b> [guide](https://example.com/a?b=1) <https://example.com/b>")
    assert "Rotate" in clean
    assert "<b>" not in clean
    assert "guide (https://example.com/a?b=1)" in clean
    assert "https://example.com/b" in clean
    assert "](" not in clean


def test_sanitize_drops_control_characters_and_blank_runs() -> None:
    clean = sanitize("one\x00\x07\n\n\n\ntwo")
    assert "\x00" not in clean
    assert clean == "one\n\ntwo"


def test_brief_keeps_the_line_cap_with_a_notice() -> None:
    text = "\n".join(f"line {index}" for index in range(6))
    assert brief(text, 3) == "line 0\nline 1\nline 2\n… (3 more lines not shown)"


def test_brief_truncates_long_text_with_a_notice() -> None:
    text = "x" * 500
    cut = brief(text, None, max_chars=120)
    assert cut.endswith("… (truncated)")
    assert len(cut) < 200


def test_validate_template_accepts_the_documented_variables() -> None:
    validate_template("{{game}} — {{answer}} (#{{channel}}, max {{max_lines}} lines)")


def test_validate_template_rejects_an_unknown_variable() -> None:
    with pytest.raises(TemplateError) as error:
        validate_template("{{game}} {{screenshot}}")
    assert "screenshot" in str(error.value)


def test_validate_template_rejects_broken_syntax_and_empty_templates() -> None:
    with pytest.raises(TemplateError):
        validate_template("{{ answer ")
    with pytest.raises(TemplateError):
        validate_template("   ")


def test_render_fills_the_variables() -> None:
    assert render("{{game}}: {{answer}}", {"game": "Fake", "answer": "Go left"}) == "Fake: Go left"


def test_prepare_applies_channel_template_and_limit() -> None:
    answer = Answer(text="line a\nline b\nline c", game="Fake Game")
    prepared = prepare("{{game}}\n{{answer}}", answer, channel="panel", max_lines=3, max_chars=500)
    assert prepared.startswith("Fake Game\nline a")
    assert "more lines not shown" in prepared


# ----------------------------------------------------------------------- anchors
@pytest.mark.parametrize(
    ("anchor", "x", "y"),
    [
        ("top-left", 20, 20),
        ("top-center", 350, 20),
        ("top-right", 680, 20),
        ("bottom-left", 20, 500),
        ("bottom-center", 350, 500),
        ("bottom-right", 680, 500),
    ],
)
def test_place_follows_every_anchor(anchor: str, x: int, y: int) -> None:
    rect = place((300, 80), Rect(0, 0, 1000, 600), anchor, margin=20)
    assert (rect.x, rect.y) == (x, y)
    assert (rect.width, rect.height) == (300, 80)


def test_place_clamps_to_the_monitor_and_keeps_the_margin() -> None:
    rect = place((900, 700), Rect(100, 50, 1000, 600), "top-left", margin=24)
    assert rect.x == 124
    assert rect.y == 74
    assert rect.right <= 1100 - 24
    assert rect.bottom <= 650 - 24


def test_a_custom_offset_wins_over_the_anchor() -> None:
    rect = place((200, 100), Rect(0, 0, 1000, 600), "top-right", 10, offset=(40, 70))
    assert (rect.x, rect.y) == (40, 70)


def test_an_unknown_anchor_is_refused() -> None:
    with pytest.raises(PlacementError):
        place((10, 10), Rect(0, 0, 100, 100), "middle")


def test_stack_positions_grow_away_from_the_corner() -> None:
    rects = stack_positions(
        [(300, 100), (300, 100), (300, 100)], Rect(0, 0, 1000, 600), "bottom-right", 20, 8
    )
    assert [rect.y for rect in rects] == [480, 372, 264]
    assert all(rect.x == 680 for rect in rects)


def test_stack_positions_drop_boxes_that_do_not_fit() -> None:
    rects = stack_positions([(300, 200)] * 5, Rect(0, 0, 1000, 600), "top-left", 20, 8)
    assert 0 < len(rects) < 5
    assert all(rect.y >= 20 for rect in rects)


def test_a_high_dpi_screen_keeps_the_margin_physically_constant() -> None:
    rect = place((440, 200), Rect(0, 0, 2560, 1440), "top-left", 24)
    assert round(rect.x * 1.5) == 36


# ----------------------------------------------------------------------- history
def test_history_round_trip_and_search(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl", max_entries=10)
    store.append(Answer(text="push mid", question="what now?", game="Fake Game"))
    store.append(Answer(text="recall", question="where is the rune", game="Other Game"))

    assert [record["answer"] for record in store.entries()] == ["recall", "push mid"]
    assert [record["answer"] for record in store.search("MID")] == ["push mid"]
    assert [record["answer"] for record in store.search("rune")] == ["recall"]
    assert len(store.search("")) == 2
    assert store.size_bytes() > 0


def test_history_keeps_the_tool_notes_so_a_skipped_tool_is_still_explained(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl")
    store.append(Answer(text="go left", notes=("search: needs setup",)))
    record = store.entries()[0]
    assert record["notes"] == ["search: needs setup"]
    rebuilt = Answer.from_dict(record)
    assert rebuilt.notes == ("search: needs setup",)


def test_history_keeps_the_advice_id_so_a_correction_can_name_it(tmp_path: Path) -> None:
    """The advisory id is the dedupe fingerprint: one token for prompt, log and history."""
    from coachhud.triggers.policy import fingerprint

    store = HistoryStore(tmp_path / "history.jsonl")
    advice_id = fingerprint("Turn left at the arch.")
    store.append(Answer(text="Turn left at the arch.", fingerprint=advice_id))
    record = store.entries()[0]
    assert record["fingerprint"] == advice_id
    assert Answer.from_dict(record).fingerprint == advice_id


def test_history_trims_to_the_newest_entries(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl", max_entries=2)
    for index in range(5):
        store.append(Answer(text=f"answer {index}"))
    assert [record["answer"] for record in store.entries()] == ["answer 4", "answer 3"]


def test_history_stores_text_only(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl")
    record = store.append(Answer(text="go left", game="Fake Game"), "go left (panel)")
    assert record.keys() == {
        "time",
        "profile",
        "game",
        "mode",
        "provider",
        "model",
        "question",
        "answer",
    }
    assert record["answer"] == "go left (panel)"
    # The entry point is stored with the answer, so the history can mark what the coach
    # pushed apart from what the player asked.
    assert record["mode"] == MODE_ASK


def test_history_redacts_a_secret_the_answer_quoted(tmp_path: Path) -> None:
    """The history is exportable, so it keeps the advice and not a secret it echoed.

    An answer can repeat text the model read off the screen or out of a web result, and
    that text is untrusted: it may carry a key, an e-mail, an internal host, a private
    address or a user home. The runtime redaction the request log applies runs here too,
    before the record touches the disk.
    """
    store = HistoryStore(tmp_path / "history.jsonl")
    # Built the way tests/test_security.py builds them: the hygiene gate scans every tracked
    # file for these shapes, so a test fixture composes them instead of writing them out.
    key = "sk-" + "abcdefghijklmnopqrst"
    mail = "player" + "@example.com"
    host = "media" + ".lan"
    address = "192.168." + "1.29"
    home = "/home/" + "player"
    quoted = (
        f"Copy {key} and mail it to {mail}. "
        f"The lobby host is {host} at {address} and the save sits under {home}/saves."
    )
    record = store.append(Answer(text=quoted, question="what now?", game="Fake Game"), quoted)
    stored = store.entries()[0]["answer"]

    for secret in (key, mail, host, address, home):
        assert secret not in stored, f"{secret} survived into the history file"
    assert "<redacted>" in stored and "<email>" in stored
    assert "<internal-host>" in stored and "<private-ip>" in stored
    # The advice itself is still readable as a sentence, and the returned record is what
    # the file holds, so a caller cannot mistake the two.
    assert stored.startswith("Copy <redacted> and mail it to <email>.")
    assert record["answer"] == stored


def test_history_keeps_ordinary_advice_word_for_word(tmp_path: Path) -> None:
    """Redaction is a secret filter, not a rewrite: plain advice is stored as delivered."""
    store = HistoryStore(tmp_path / "history.jsonl")
    advice = "Turn left at the arch, then take the stairs: the marker is behind the fountain."

    assert store.append(Answer(text=advice, question="where next?"))["answer"] == advice
    assert store.entries()[0]["answer"] == advice


def test_history_survives_a_corrupt_line(tmp_path: Path) -> None:
    path = tmp_path / "history.jsonl"
    path.write_text('{"answer": "kept"}\nnot json\n', encoding="utf-8")
    assert [record["answer"] for record in HistoryStore(path).entries()] == ["kept"]


def test_history_exports_json_and_markdown(tmp_path: Path) -> None:
    store = HistoryStore(tmp_path / "history.jsonl")
    store.append(Answer(text="hold the corner", question="what now?", game="Fake Game"))

    exported = store.export_json(tmp_path / "history.json")
    payload = json.loads(exported.read_text(encoding="utf-8"))
    assert payload[0]["answer"] == "hold the corner"

    markdown = store.export_markdown(tmp_path / "history.md")
    text = markdown.read_text(encoding="utf-8")
    assert "# CoachHUD history" in text
    assert "hold the corner" in text


# ---------------------------------------------------------------------- channels
def test_identity_attached_follows_the_stored_window() -> None:
    assert identity_attached(make_config()) is False
    assert identity_attached(make_config(capture__target_process="fakegame")) is True


def test_clipboard_channel_respects_the_switch() -> None:
    backend = FakeClipboard()
    config = make_config()
    channel = ClipboardChannel(config, backend=backend)

    off = channel.deliver("text", Answer(text="text"), config)
    assert (off.status, backend.texts) == (SKIPPED, [])

    config.set("delivery.clipboard_copy", True)
    on = channel.deliver("text", Answer(text="text"), config)
    assert on.status == SENT
    assert backend.texts == ["text"]


def test_clipboard_channel_reports_a_backend_error() -> None:
    config = make_config(delivery__clipboard_copy=True)
    result = ClipboardChannel(config, backend=FakeClipboard("no helper")).deliver(
        "text", Answer(text="text"), config
    )
    assert (result.status, "no helper" in result.detail) == (ERROR, True)


def test_history_channel_appends_the_answer(tmp_path: Path) -> None:
    config = make_config()
    store = HistoryStore(tmp_path / "history.jsonl")
    result = HistoryChannel(config, store=store).deliver("shown", Answer(text="raw"), config)
    assert result.status == SENT
    assert [record["answer"] for record in store.entries()] == ["shown"]


def test_tts_channel_queues_without_blocking() -> None:
    config = make_config(delivery__tts_enabled=True)
    speaker = SlowSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    try:
        result = channel.deliver("speak this", Answer(text="speak this"), config)
        assert result.status == SENT
        assert speaker.started.wait(2.0), "the voice never started"
        assert channel.wait_idle(0.05) is False, "the worker blocks the caller"
        speaker.release.set()
        assert channel.wait_idle(2.0) is True
        assert speaker.texts == ["speak this"]
    finally:
        speaker.release.set()
        channel.close()


def test_tts_channel_respects_off_and_mute() -> None:
    config = make_config()
    channel = TtsChannel(config, speaker=SlowSpeaker())
    try:
        assert channel.deliver("x", Answer(text="x"), config).status == SKIPPED
        config.set("delivery.tts_enabled", True)
        channel.mute()
        assert channel.deliver("x", Answer(text="x"), config).status == SKIPPED
    finally:
        channel.close()


def test_switching_the_voice_off_stops_the_sentence_being_spoken() -> None:
    config = make_config(delivery__tts_enabled=True)
    speaker = SlowSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    try:
        assert channel.deliver("speak this", Answer(text="speak this"), config).status == SENT
        assert speaker.started.wait(2.0)
        config.set("delivery.tts_enabled", False)
        assert channel.sync_enabled(config) is False
        assert channel.speaking is False
        assert speaker.texts == ["speak this"]
        speaker.release.set()
    finally:
        speaker.release.set()
        channel.close()


def test_tts_channel_records_a_voice_error() -> None:
    config = make_config(delivery__tts_enabled=True)
    channel = TtsChannel(config, speaker=FailingSpeaker())
    try:
        assert channel.deliver("x", Answer(text="x"), config).status == SENT
        assert channel.wait_idle(2.0) is True
        assert channel.last_error == "no voice installed"
    finally:
        channel.close()


# ------------------------------------------------------------------------ router
def test_router_skips_everything_when_no_window_is_attached() -> None:
    config = make_config(delivery__channels="panel, toast")
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: False
    )

    report = router.deliver(Answer(text="advice"))
    assert {result.status for result in report} == {SKIPPED}
    assert panel.texts == [] and toast.texts == []
    assert panel.hidden == 1 and toast.hidden == 1


def test_a_channel_muted_for_the_coach_still_answers_a_question() -> None:
    """Muting the coach is not switching the channel off: the player's ask still uses it."""
    config = make_config(delivery__channels="panel, tts", delivery__coach_muted=["tts"])
    panel = FakeChannel("panel")
    tts = FakeChannel("tts")
    router = DeliveryRouter(config, channels={"panel": panel, "tts": tts}, attached=lambda: True)

    pushed = list(router.deliver(Answer(text="the marker is behind you", mode=MODE_COACH)))
    assert [result.status for result in pushed] == [SENT, SKIPPED]
    assert pushed[1].channel == "tts"
    assert "muted for the coach" in pushed[1].detail
    assert tts.texts == [], "the voice stays quiet on its own"

    asked = router.deliver(Answer(text="yes, that one", question="is that the relic?"))
    assert [result.status for result in asked] == [SENT, SENT]
    assert tts.texts == ["yes, that one"], "the ask still reaches the muted channel"


def test_an_empty_mute_list_lets_the_coach_use_every_active_channel() -> None:
    config = make_config(delivery__channels="panel, toast")
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: True
    )

    report = router.deliver(Answer(text="hold the corner", mode=MODE_COACH))
    assert [result.status for result in report] == [SENT, SENT]
    assert router.coach_muted() == set()


def test_router_delivers_in_the_configured_order() -> None:
    config = make_config(delivery__channels="toast, panel")
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: True
    )

    report = router.deliver(Answer(text="advice", game="Fake Game"))
    assert [result.channel for result in report] == ["toast", "panel"]
    assert panel.texts == ["advice"]
    assert toast.texts == ["advice"]


def test_router_renders_each_channel_template() -> None:
    config = make_config(
        delivery__channels="panel, toast",
        delivery__panel_template="{{game}}: {{answer}}",
        delivery__toast_template="!{{question}}",
    )
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: True
    )
    router.deliver(Answer(text="go left", question="what now?", game="Fake Game"))
    assert panel.texts == ["Fake Game: go left"]
    assert toast.texts == ["!what now?"]


def test_router_reports_a_broken_template_and_keeps_going() -> None:
    config = make_config(
        delivery__channels="panel, toast", delivery__panel_template="{{screenshot}}"
    )
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: True
    )

    report = router.deliver(Answer(text="advice"))
    statuses = {result.channel: result.status for result in report}
    assert statuses == {"panel": ERROR, "toast": SENT}
    assert toast.texts == ["advice"]


def test_router_keeps_going_when_one_channel_fails() -> None:
    config = make_config(delivery__channels="panel, toast")
    router = DeliveryRouter(
        config,
        channels={
            "panel": FakeChannel("panel", failure="display gone"),
            "toast": FakeChannel("toast"),
        },
        attached=lambda: True,
    )
    report = router.deliver(Answer(text="advice"))
    assert {result.channel: result.status for result in report} == {"panel": ERROR, "toast": SENT}
    assert report.ok is False


def test_router_close_releases_every_channel() -> None:
    config = make_config(delivery__channels="panel, toast")
    panel = FakeChannel("panel")
    toast = FakeChannel("toast")
    router = DeliveryRouter(
        config, channels={"panel": panel, "toast": toast}, attached=lambda: True
    )
    router.close()
    assert panel.closed and toast.closed


def test_report_summary_is_printable() -> None:
    report = DeliveryReport(
        (
            ChannelResult("panel", SENT, "top-right"),
            ChannelResult("toast", SKIPPED, "disabled"),
        )
    )
    assert report.summary() == "panel: sent, toast: skipped"
    assert report.by_status(SKIPPED)[0].channel == "toast"


def test_tts_channel_says_one_sentence_that_is_not_an_answer() -> None:
    """The Voice tab's audition goes through the same queue, so stop silences it too."""
    config = make_config(delivery__tts_enabled=True)
    speaker = SlowSpeaker()
    channel = TtsChannel(config, speaker=speaker)
    try:
        result = channel.say("this is the voice", config)
        assert result.status == SENT
        assert speaker.started.wait(2.0)
        speaker.release.set()
        assert channel.wait_idle(2.0) is True
        assert speaker.texts == ["this is the voice"]
    finally:
        speaker.release.set()
        channel.close()


def test_tts_channel_refuses_to_say_anything_while_off_or_muted() -> None:
    config = make_config()
    channel = TtsChannel(config, speaker=SlowSpeaker())
    try:
        off = channel.say("sample", config)
        assert (off.status, "tts_enabled" in off.detail) == (SKIPPED, True)
        config.set("delivery.tts_enabled", True)
        channel.mute()
        assert channel.say("sample", config).status == SKIPPED
    finally:
        channel.close()


# --------------------------------------------------- the interface thread boundary
def _interface_application() -> object:
    """Return the process-wide application, building one that never runs a loop."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_a_delivery_with_no_interface_loop_runs_instead_of_waiting_for_one() -> None:
    """An application that never ran ``exec()`` must not stall a request for the timeout.

    The suite builds a ``QApplication`` and keeps it alive, so the pipeline's worker sees
    one. Posting the delivery into a queue nobody drains made every answer wait the whole
    ``GUI_TIMEOUT_S`` and lose the advice — a coaching tick reported as a ten-second hang.
    The call has to run instead, and the shortness of the timeout here is what proves it:
    a marshalled call would raise ``TimeoutError`` after those tenths of a second.
    """
    from PySide6.QtCore import QThread

    from coachhud.delivery.qtutil import interface_loop_is_running, run_in_gui_thread

    application = _interface_application()
    assert QThread.currentThread().loopLevel() == 0, "this test needs a thread with no loop"
    assert interface_loop_is_running(application) is False

    outcome: list[int] = []
    failure: list[BaseException] = []

    def deliver() -> None:
        try:
            outcome.append(run_in_gui_thread(lambda: 7, timeout=0.2))
        except BaseException as exc:  # handed back here to assert on it
            failure.append(exc)

    thread = threading.Thread(target=deliver)
    thread.start()
    thread.join(5.0)
    assert not thread.is_alive(), "the delivery never returned"
    assert failure == []
    assert outcome == [7]


def test_a_delivery_with_a_running_loop_still_lands_on_the_interface_thread() -> None:
    """The affinity guarantee survives the loop check: a live loop keeps the marshalling.

    Channels own widgets, and a widget belongs to the thread that built it, so the fix for
    the dead-loop case must not turn the interface thread into a pass-through.
    """
    from PySide6.QtCore import QEventLoop, QTimer

    from coachhud.delivery.qtutil import run_in_gui_thread

    _interface_application()
    outcome: list[str] = []
    loop = QEventLoop()

    def worker() -> None:
        try:
            outcome.append(run_in_gui_thread(lambda: threading.current_thread().name))
        finally:
            loop.quit()  # thread-safe by contract: it posts to the running loop

    thread = threading.Thread(target=worker)
    # The worker starts from inside the loop: starting it first would let it post before
    # any loop exists, which is the other case, and the test would prove nothing.
    QTimer.singleShot(0, thread.start)
    QTimer.singleShot(5000, loop.quit)  # a dead worker ends the test, it cannot hang it
    loop.exec()
    thread.join(5.0)

    assert not thread.is_alive()
    assert outcome == [threading.main_thread().name]


def test_the_overlay_transport_names_the_compositor_fallback_on_wayland() -> None:
    """The panel is a frameless window, and on Wayland that is the whole answer."""
    from coachhud.delivery.transport import overlay_transport, wayland_session

    assert wayland_session("wayland")
    assert not wayland_session("x11")

    described = overlay_transport("wayland")
    assert "frameless click-through window" in described
    if not overlay_transport("wayland").startswith("frameless click-through window, anchored"):
        assert "placement decided by the compositor" in described
        assert "layer-shell" in described


def test_the_overlay_transport_says_nothing_about_a_compositor_off_wayland() -> None:
    from coachhud.delivery.transport import overlay_transport

    assert overlay_transport("x11") == "frameless click-through window"


def test_the_layer_shell_probe_answers_a_boolean_and_never_raises() -> None:
    """A half-installed optional extra is a fallback, not a crash on start-up."""
    from coachhud.delivery.transport import layer_shell_available, overlay_transport

    assert isinstance(layer_shell_available(), bool)
    if not layer_shell_available():
        assert "no [layer-shell] binding installed" in overlay_transport("wayland")
