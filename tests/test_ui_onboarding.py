"""The first-run walkthrough: fair play, inference, the window, the channel, the tools.

The wizard is fully injected here — a fixed window list, a fake connection test, a key
store that records instead of touching a keyring and an installer that writes no bytes —
so the flow runs offline and writes only into ``tmp_path``.
"""

from __future__ import annotations

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.capture import EnumerationError, Target
from coachhud.config import load
from coachhud.i18n import translator as make_translator
from coachhud.llamacpp.models import DownloadCancelled
from coachhud.ui.form import key_bounds
from coachhud.ui.onboarding import (
    DEFAULT_PROVIDER,
    DELIVERY,
    FAIR_PLAY,
    FIRST_ATTACHMENT,
    INFERENCE,
    LANGUAGE,
    LOCAL_MODEL,
    PROVIDER,
    TOOLS,
    WINDOW,
    OnboardingWizard,
)

GAME = Target(
    handle="hwnd:4242",
    title="Path of Exile 2",
    process="PathOfExileSteam.exe",
    window_class="POEWindow",
    width=2560,
    height=1440,
)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


class Recorder:
    """A key store that records what the wizard tried to keep."""

    def __init__(self) -> None:
        self.saved: list[tuple[str, str]] = []

    def __call__(self, provider_id: str, api_key: str) -> None:
        self.saved.append((provider_id, api_key))


class FakeInstaller:
    """A model installer that records the call and reports progress instead of downloading."""

    def __init__(self, failure: str = "", chunks=((25, 100), (50, 100))) -> None:
        self.calls: list[str] = []
        self.failure = failure
        self.chunks = list(chunks)

    def __call__(self, config, entry, progress, cancel=None) -> object:
        self.calls.append(getattr(entry, "id", "?"))
        for done, total in self.chunks:
            progress(done, total)
        if self.failure:
            raise RuntimeError(self.failure)

        class Record:
            id = getattr(entry, "id", "model")

        return Record()


class BlockingInstaller:
    """An installer that runs until the caller cancels it, like a real transfer."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.stopped = threading.Event()

    def __call__(self, config, entry, progress, cancel=None) -> object:
        self.started.set()
        progress(10, 100)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if cancel is not None and cancel():
                self.stopped.set()
                raise DownloadCancelled("the fake transfer was stopped")
            time.sleep(0.01)
        raise AssertionError("the fake transfer never saw a cancel")


class PacedInstaller:
    """An installer that reports one block, then waits: the line can be read mid-flight."""

    def __init__(self, done: int, total: int) -> None:
        self.done = done
        self.total = total
        self.reported = threading.Event()
        self.release = threading.Event()

    def __call__(self, config, entry, progress, cancel=None) -> object:
        progress(self.done, self.total)
        self.reported.set()
        self.release.wait(10)

        class Record:
            id = getattr(entry, "id", "model")

        return Record()


class TickingClock:
    """A monotonic clock that advances one second per call, so the rate is exact."""

    def __init__(self, start: float = 100.0, step: float = 1.0) -> None:
        self.value = start
        self.step = step

    def __call__(self) -> float:
        self.value += self.step
        return self.value


def plan(total: int = 0, partial: int = 0, detail: str = ""):
    """Return a planner that answers a fixed plan without asking HuggingFace."""
    from coachhud.ui.onboarding import ModelPlan

    return lambda config, entry: ModelPlan(total=total, partial=partial, detail=detail)


def make_wizard(
    tmp_path,
    *,
    targets=(GAME,),
    failure: Exception | None = None,
    tester=None,
    key_store=None,
    installer=None,
    planner=None,
    clock=None,
    **kwargs,
):
    def enumerator():
        if failure is not None:
            raise failure
        return list(targets)

    probe = tester or (lambda provider_id, key: f"{provider_id}: 3 model(s)")
    config = load(tmp_path / "config.toml")
    wizard = OnboardingWizard(
        config,
        enumerator=enumerator,
        tester=probe,
        key_store=key_store or Recorder(),
        installer=installer or FakeInstaller(),
        # The planner is the process boundary of the size line: the tests never ask
        # HuggingFace, and the card always has an answer.
        planner=planner or plan(total=4 * 1024 * 1024 * 1024),
        clock=clock or TickingClock(),
        translator=kwargs.pop("translator", make_translator("en")),
        **kwargs,
    )
    return wizard, config


def walk_to(wizard: OnboardingWizard, index: int) -> None:
    """Advance to ``index``, accepting the notice on the way."""
    wizard.accept_box.setChecked(True)
    if index >= DELIVERY:
        wizard.channels.set_checked([FIRST_ATTACHMENT])
    while wizard.index < index:
        assert wizard.next_page() is True


def show_for_interaction(wizard: OnboardingWizard) -> None:
    """Put the wizard on screen before driving it.

    Qt sizes a page only once the dialog is shown: a page that was never on screen has
    zero-height children, so a synthesized click lands outside the button and does nothing.
    The platform here is offscreen, so nothing actually appears on a display.
    """
    wizard.show()
    QApplication.processEvents()


def test_every_page_scrolls_so_a_longer_locale_cannot_force_the_dialog_taller(
    app, tmp_path
) -> None:
    from PySide6.QtWidgets import QScrollArea

    from coachhud.ui.onboarding import PAGE_COUNT

    wizard, _ = make_wizard(tmp_path, translator=make_translator("en-XA"))
    assert wizard.stack.count() == PAGE_COUNT
    for index in range(PAGE_COUNT):
        assert isinstance(wizard.stack.widget(index), QScrollArea)
    wizard.resize(900, 700)
    show_for_interaction(wizard)
    assert (wizard.width(), wizard.height()) == (900, 700)


def test_the_walkthrough_starts_on_the_fair_play_notice(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.index == FAIR_PLAY
    assert "Step 1 of 7" in wizard.step_label.text()
    assert not wizard.back_button.isEnabled()


def test_it_will_not_leave_the_first_page_until_the_notice_is_accepted(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.next_page() is False
    assert wizard.index == FAIR_PLAY
    assert "Acknowledge the fair-play notice" in wizard.status.text()
    wizard.accept_box.setChecked(True)
    assert wizard.next_page() is True
    assert wizard.index == LANGUAGE


def test_the_notice_states_the_position_plainly(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    text = " ".join(label.text() for label in wizard.findChildren(type(wizard.status)))
    assert "never sends input to the game" in text
    assert "anti-cheat" in text


def test_the_fair_play_body_ships_in_both_languages(app, tmp_path) -> None:
    english, _ = make_wizard(tmp_path)
    italian, _ = make_wizard(tmp_path, translator=make_translator("it"))
    assert italian.accept_box.text() != english.accept_box.text()


def test_the_language_page_offers_the_shipped_catalogs(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, LANGUAGE)
    assert {"en", "it", "de-DE"} <= set(wizard.language_buttons)
    assert wizard.choose_language("it") == "it"
    assert wizard.selected_language() == "it"
    # One button is selected at a time: the grid is a radio, not a set of switches.
    assert sum(button.isChecked() for button in wizard.language_buttons.values()) == 1


def test_the_local_model_is_the_default_and_says_what_it_costs(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, INFERENCE)
    assert wizard.inference == "local"
    assert wizard.local_button.isChecked() is True
    assert wizard.external_button.isChecked() is False
    texts = " ".join(label.text() for label in wizard.local_card.findChildren(type(wizard.status)))
    assert "Two GPUs are recommended" in texts
    assert "frame drops" in texts
    assert wizard.local_card.property("selected") == "true"


def test_the_local_branch_goes_to_the_download_and_the_external_one_to_the_key(
    app, tmp_path
) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, INFERENCE)
    assert wizard.next_page() is True
    assert wizard.index == LOCAL_MODEL
    assert wizard.previous_page() is True
    assert wizard.index == INFERENCE
    wizard.choose_inference("external")
    assert wizard.next_page() is True
    assert wizard.index == PROVIDER
    # The counter is honest about the branch it is walking: the fourth screen of seven.
    assert "Step 4 of 7" in wizard.step_label.text()


def test_the_counter_counts_every_visible_screen_on_both_branches(app, tmp_path) -> None:
    """Both branches show seven screens and the label says so on every one, in order.

    The counter used to read the stack index instead of the visible ordinal, so the local
    branch skipped from 4 to 6 of 8 and the external branch ended at 'Step 8 of 7'.
    """
    for branch in ("local", "external"):
        wizard, _ = make_wizard(tmp_path)
        wizard.accept_box.setChecked(True)
        wizard.choose_inference(branch)
        wizard.channels.set_checked([FIRST_ATTACHMENT])
        seen: list[str] = []
        while True:
            seen.append(wizard.step_label.text())
            if wizard.index == TOOLS:
                break
            assert wizard.next_page() is True
        assert seen == [f"Step {n} of 7" for n in range(1, 8)], f"{branch}: {seen}"


def test_the_model_page_offers_one_download_and_reports_progress(app, tmp_path) -> None:
    installer = FakeInstaller()
    wizard, _config = make_wizard(tmp_path, installer=installer)
    walk_to(wizard, LOCAL_MODEL)
    thread = wizard.download_model()
    assert thread is not None
    thread.wait(5000)
    QApplication.processEvents()
    assert installer.calls == ["ornith-1.5-9b"]
    assert "Installed:" in wizard.install_status.text()
    assert wizard.progress.value() == 100


def test_the_card_states_the_size_before_the_click(app, tmp_path) -> None:
    wizard, _config = make_wizard(tmp_path, planner=plan(total=5 * 1024**3))
    walk_to(wizard, LOCAL_MODEL)

    assert wizard.model_size.text() == "Download size: 5.0 GB."
    assert wizard.model_resume.text() == ""


def test_an_interrupted_download_is_announced_as_a_resume(app, tmp_path) -> None:
    wizard, _config = make_wizard(tmp_path, planner=plan(total=5 * 1024**3, partial=1024**3))
    walk_to(wizard, LOCAL_MODEL)

    assert "resumes from there" in wizard.model_resume.text()
    assert "1.0 GB" in wizard.model_resume.text()


def test_an_unknown_size_is_a_reason_instead_of_a_number(app, tmp_path) -> None:
    def broken(config, entry):
        raise RuntimeError("huggingface is unreachable")

    wizard, _config = make_wizard(tmp_path, planner=broken)
    walk_to(wizard, LOCAL_MODEL)

    assert "unknown right now" in wizard.model_size.text()
    assert "huggingface is unreachable" in wizard.model_size.text()
    # The download is still offered: an unknown size is not a refusal.
    assert wizard.download_button.isEnabled() is True


def test_the_progress_line_reports_bytes_the_rate_and_the_time_left(app, tmp_path) -> None:
    # Two seconds per clock call: 1 GB of 4 GB in two seconds is 512 MB per second and six
    # seconds left, which the line has to say while the transfer is still running.
    clock = TickingClock(step=2.0)
    installer = PacedInstaller(1024**3, 4 * 1024**3)
    wizard, _config = make_wizard(
        tmp_path, installer=installer, planner=plan(total=4 * 1024**3), clock=clock
    )
    walk_to(wizard, LOCAL_MODEL)
    thread = wizard.download_model()
    assert thread is not None
    assert installer.reported.wait(5000)
    QApplication.processEvents()

    status = wizard.install_status.text()
    assert "1.0 GB of 4.0 GB" in status
    assert "25%" in status
    assert "512 MB per second" in status
    assert "0:06 left" in status

    installer.release.set()
    thread.wait(5000)
    QApplication.processEvents()
    assert "Installed:" in wizard.install_status.text()


def test_the_progress_line_reports_the_bytes_when_the_rate_is_not_yet_known(app, tmp_path) -> None:
    from coachhud.ui.onboarding import progress_line

    english = make_translator("en")
    # Under a fifth of a second a rate is noise, so only the bytes are reported.
    assert progress_line(english, 512 * 1024, 4 * 1024**3, 0.05) == "512 kB of 4.0 GB (0%)."
    assert progress_line(english, 512 * 1024, 0, 0.0) == "512 kB downloaded."
    assert progress_line(english, 2 * 1024**3, 0, 10.0) == "2.0 GB downloaded at 205 MB per second."


def test_the_countdown_reads_as_a_clock() -> None:
    from coachhud.ui.onboarding import remaining_time

    assert remaining_time(0) == "0:00"
    assert remaining_time(65) == "1:05"
    assert remaining_time(3725) == "1:02:05"


def test_the_cancel_control_stops_the_transfer_and_keeps_nothing(app, tmp_path) -> None:
    installer = BlockingInstaller()
    wizard, _config = make_wizard(tmp_path, installer=installer)
    walk_to(wizard, LOCAL_MODEL)
    show_for_interaction(wizard)
    thread = wizard.download_model()
    assert thread is not None
    assert installer.started.wait(5000)
    QApplication.processEvents()
    assert wizard.stop_download.isHidden() is False

    QTest.mouseClick(wizard.stop_download, Qt.MouseButton.LeftButton)
    assert installer.stopped.wait(5000)
    thread.wait(5000)
    QApplication.processEvents()

    assert "Download cancelled" in wizard.install_status.text()
    assert wizard.stop_download.isHidden() is True
    assert wizard.download_button.isEnabled() is True
    assert wizard.model_resume.text() == ""
    wizard.close()


def test_cancelling_with_nothing_in_flight_does_nothing(app, tmp_path) -> None:
    wizard, _config = make_wizard(tmp_path)
    walk_to(wizard, LOCAL_MODEL)

    assert wizard.cancel_download() is False
    assert wizard.stop_download.isHidden() is True


def test_closing_the_walkthrough_stops_a_running_download(app, tmp_path) -> None:
    installer = BlockingInstaller()
    wizard, _config = make_wizard(tmp_path, installer=installer)
    walk_to(wizard, LOCAL_MODEL)
    thread = wizard.download_model()
    assert thread is not None
    assert installer.started.wait(5000)

    wizard.reject()

    assert installer.stopped.wait(5000)
    assert thread.isRunning() is False
    assert wizard.result() == 0


def test_a_failed_download_is_reported_and_keeps_the_walkthrough_usable(app, tmp_path) -> None:
    wizard, _config = make_wizard(tmp_path, installer=FakeInstaller("offline"))
    walk_to(wizard, LOCAL_MODEL)
    thread = wizard.download_model()
    assert thread is not None
    thread.wait(5000)
    QApplication.processEvents()
    assert "offline" in wizard.install_status.text()
    assert wizard.download_button.isEnabled() is True
    assert wizard.next_page() is True


def test_the_provider_page_lists_the_catalog_and_warns_about_tier_c(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.provider.count() > 20
    walk_to(wizard, PROVIDER)
    position = wizard.provider.findData("github-copilot")
    assert position >= 0
    wizard.provider.setCurrentIndex(position)
    assert "best effort" in wizard.tier_note.text()
    wizard.provider.setCurrentIndex(wizard.provider.findData("openai"))
    assert wizard.tier_note.text() == ""


def test_the_key_body_names_the_environment_variable(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, PROVIDER)
    wizard.provider.setCurrentIndex(wizard.provider.findData("openai"))
    assert "OPENAI_API_KEY" in wizard.key_body.text()


def test_the_key_is_masked_and_can_be_tested(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, PROVIDER)
    assert wizard.key.echoMode().name == "Password"
    wizard.key.setText("demo-key-not-real")
    assert "3 model(s)" in wizard.test_connection()


def test_the_connection_test_sentence_is_translated_and_pluralised() -> None:
    """The default probe renders through the catalogue, not with `model(s)` glued on."""
    from coachhud import i18n
    from coachhud.ui.onboarding import describe_models

    i18n.use("en")
    try:
        assert describe_models(["gpt-4o"]) == "Connected — 1 model: gpt-4o"
        assert describe_models([]) == "Connected — 0 models: —"
        i18n.use("it")
        assert describe_models(["gpt-4o"]) == "Connesso — 1 modello: gpt-4o"
        assert describe_models(["a", "b"]) == "Connesso — 2 modelli: a, b"
    finally:
        i18n.use("en")


def test_a_failing_connection_test_is_reported_not_raised(app, tmp_path) -> None:
    def boom(provider_id: str, key: str) -> str:
        raise RuntimeError("boom")

    wizard, _ = make_wizard(tmp_path, tester=boom)
    walk_to(wizard, PROVIDER)
    assert "boom" in wizard.test_connection()


def test_the_window_page_lists_the_enumerated_windows(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, WINDOW)
    assert wizard.windows.count() == 1
    assert "PathOfExileSteam.exe" in wizard.windows.item(0).text()
    # Nothing is preselected: attaching is an explicit choice like in OBS.
    assert wizard.selected_target() is None
    wizard.windows.setCurrentRow(0)
    assert wizard.selected_target() == GAME


def test_an_enumeration_error_is_a_message_not_a_crash(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path, failure=EnumerationError("no display"))
    walk_to(wizard, WINDOW)
    assert wizard.windows.count() == 0
    assert "no display" in wizard.window_status.text()
    assert wizard.selected_target() is None


def test_the_delivery_page_requires_one_channel(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, DELIVERY)
    wizard.channels.set_checked([])
    assert wizard.next_page() is False
    assert wizard.index == DELIVERY
    assert "at least one channel" in wizard.status.text()


def test_the_delivery_page_offers_the_cadence_and_writes_what_was_chosen(app, tmp_path) -> None:
    """The first run answers "how often does it talk?" — the brief's coaching cadence step.

    The two numbers are the real keys, not copies: the page opens on the values the
    configuration already holds, and finishing writes what the player left there.
    """
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, DELIVERY)
    assert wizard.interval.value() == config.get("coach.tick_interval_s") == 4
    assert wizard.gap.value() == config.get("coach.advice_min_gap_s") == 45

    # Typed into the spin boxes the way a player would, not assigned to the configuration.
    wizard.interval.setValue(2)
    wizard.gap.setValue(90)
    assert wizard.next_page() is True
    walk_to(wizard, TOOLS)
    assert wizard.finish() is True

    assert config.get("coach.tick_interval_s") == 2
    assert config.get("coach.advice_min_gap_s") == 90


def test_the_cadence_spin_boxes_span_exactly_what_the_config_accepts(app, tmp_path) -> None:
    """The wizard takes its limits from the schema, so it cannot hide or accept a value.

    The numbers used to be typed next to the widget: a wizard narrower than the ``Field``
    hides a legal value, a wider one accepts a value ``require_valid()`` rejects on save.
    """
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, DELIVERY)

    assert (wizard.interval.minimum(), wizard.interval.maximum()) == key_bounds(
        "coach", "tick_interval_s"
    )
    assert (wizard.gap.minimum(), wizard.gap.maximum()) == key_bounds("coach", "advice_min_gap_s")

    # The outermost legal value survives the save: the spin box does not clamp it away.
    interval_low, _ = key_bounds("coach", "tick_interval_s")
    gap_low, _ = key_bounds("coach", "advice_min_gap_s")
    wizard.interval.setValue(interval_low)
    wizard.gap.setValue(gap_low)
    assert wizard.next_page() is True
    walk_to(wizard, TOOLS)
    assert wizard.finish() is True
    assert config.get("coach.tick_interval_s") == interval_low
    assert config.get("coach.advice_min_gap_s") == gap_low


def test_finishing_the_local_branch_needs_no_key_and_writes_the_bundled_model(
    app, tmp_path
) -> None:
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, WINDOW)
    # The player picks the window explicitly on the walkthrough, like in the picker.
    wizard.windows.setCurrentRow(0)
    walk_to(wizard, TOOLS)
    wizard.search.setChecked(True)
    assert wizard.finish() is True
    assert wizard.completed is True

    assert config.get("provider.id") == DEFAULT_PROVIDER == "llamacpp-managed"
    assert config.get("capture.target_process") == "PathOfExileSteam.exe"
    assert config.get("capture.target_hwnd") == 4242
    assert config.get("delivery.channels") == [FIRST_ATTACHMENT]
    assert config.get("search.enabled") is True
    assert config.get("memory.enabled") is True
    assert config.get("mcp.enabled") is False
    assert config.get("app.fair_play_ack") is True
    assert config.get("app.onboarded") is True


def test_finishing_the_external_branch_stores_the_key_outside_the_file(app, tmp_path) -> None:
    store = Recorder()
    wizard, config = make_wizard(tmp_path, key_store=store)
    walk_to(wizard, INFERENCE)
    wizard.choose_inference("external")
    assert wizard.next_page() is True
    wizard.provider.setCurrentIndex(wizard.provider.findData("anthropic"))
    wizard.key.setText("demo-key-anthropic")
    walk_to(wizard, TOOLS)
    assert wizard.finish() is True

    assert config.get("provider.id") == "anthropic"
    assert config.get("provider.api_key_env") == "ANTHROPIC_API_KEY"
    assert config.get("provider.api_key_storage") == "keyring"
    assert store.saved == [("anthropic", "demo-key-anthropic")]
    assert "demo-key-anthropic" not in config.to_toml()


def test_a_missing_keyring_is_reported_and_setup_continues(app, tmp_path) -> None:
    def locked(provider_id: str, api_key: str) -> None:
        raise RuntimeError("no keyring backend")

    wizard, config = make_wizard(tmp_path, key_store=locked)
    walk_to(wizard, INFERENCE)
    wizard.choose_inference("external")
    assert wizard.next_page() is True
    wizard.key.setText("demo-key-not-stored")
    walk_to(wizard, TOOLS)
    assert wizard.finish() is True
    assert "keyring is unavailable" in wizard.status.text()
    assert "demo-key-not-stored" not in config.to_toml()


def test_safe_mode_leaves_the_optional_subsystems_off(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    config.set("app.safe_mode", True)
    walk_to(wizard, TOOLS)
    wizard.search.setChecked(True)
    wizard.memory.setChecked(True)
    wizard.mcp.setChecked(True)
    wizard.finish()
    effective = config.effective()
    assert effective.get("search.enabled") is False
    assert effective.get("memory.enabled") is False
    assert effective.get("mcp.enabled") is False


def test_the_language_choice_is_written(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, LANGUAGE)
    wizard.choose_language("it")
    walk_to(wizard, TOOLS)
    wizard.finish()
    assert config.get("app.language") == "it"


def test_an_invalid_configuration_keeps_the_wizard_open(app, tmp_path) -> None:
    wizard, _config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    wizard.apply_to_config = lambda: (_ for _ in ()).throw(
        __import__("coachhud.config", fromlist=["ConfigError"]).ConfigError("boom")
    )
    assert wizard.finish() is False
    assert wizard.completed is False
    assert "boom" in wizard.status.text()


def test_closing_without_finishing_reports_a_cancellation(app, tmp_path) -> None:
    from coachhud.ui.app import needs_onboarding

    wizard, config = make_wizard(tmp_path)
    wizard.reject()
    assert needs_onboarding(config) is True
    assert make_translator("en").text("onboarding.cancelled") == (
        "The walkthrough was closed before it was completed."
    )


# --------------------------------------------------- search on the built-in tools step
def test_the_tools_step_says_search_is_on_and_still_needs_a_backend(app, tmp_path) -> None:
    """A fresh install is the middle state, and the step says so instead of "on"."""
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)

    message = wizard.search_state.text()
    assert message.startswith("On — needs a backend")
    # The reason is the same string the badge, the ask and --doctor report.
    assert "only keyless engines" in message
    assert not wizard.configure_search.isHidden()
    assert wizard.search_setup.isHidden()


def test_configuring_searxng_in_the_first_run_makes_the_state_ready(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)

    QTest.mouseClick(wizard.configure_search, Qt.MouseButton.LeftButton)
    assert not wizard.search_setup.isHidden()
    QTest.keyClicks(wizard.search_url, "https://search.example.org")

    assert wizard.search_state.text().startswith("On — a backend is configured: searxng")

    assert wizard.finish() is True
    assert config.get("search.searxng_url") == "https://search.example.org"
    assert config.get("search.enabled") is True


def test_the_search_test_button_reports_what_the_chain_did(app, tmp_path) -> None:
    """The tester is the process boundary, so the button is exercised without a network."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    wizard, _ = make_wizard(tmp_path, search_tester=lambda: "search: searxng: 3 hits")
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)
    QTest.mouseClick(wizard.configure_search, Qt.MouseButton.LeftButton)

    QTest.mouseClick(wizard.search_test, Qt.MouseButton.LeftButton)
    assert wizard.search_status.text() == "search: searxng: 3 hits"


def test_a_failing_search_test_is_a_sentence_not_a_crash(app, tmp_path) -> None:
    def broken() -> str:
        raise RuntimeError("the portal refused")

    wizard, _ = make_wizard(tmp_path, search_tester=broken)
    walk_to(wizard, TOOLS)
    wizard.reveal_search_setup()

    detail = wizard.test_search()
    assert detail.startswith("search failed:")
    assert "the portal refused" in wizard.search_status.text()


def test_switching_search_off_on_the_tools_step_says_off(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)

    wizard.search.setChecked(False)
    assert wizard.search_state.text() == "Off — the model answers without the web."

    wizard.search.setChecked(True)
    assert wizard.search_state.text().startswith("On —")


def test_a_configured_searxng_url_is_read_from_its_start(app, tmp_path) -> None:
    """A second run shows the instance the user already configured, from its beginning."""
    from coachhud.config import SCHEMA_VERSION

    url = "https://searx.example.com/search/v1/instance"
    (tmp_path / "config.toml").write_text(
        f'schema_version = {SCHEMA_VERSION}\n[search]\nsearxng_url = "{url}"\n',
        encoding="utf-8",
    )
    wizard, _config = make_wizard(tmp_path)
    assert wizard.search_url.text() == url
    assert wizard.search_url.cursorPosition() == 0


def test_the_tools_step_says_mcp_is_off_until_a_server_exists(app, tmp_path) -> None:
    """MCP ships off, and the step says that instead of only offering a tick box."""
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)

    assert wizard.mcp_state.text() == "Off — the model runs without MCP tools."
    assert wizard.configure_mcp.isHidden()
    assert wizard.mcp_setup.isHidden()


def test_enabling_mcp_without_a_server_says_it_needs_setup(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)

    wizard.mcp.setChecked(True)
    message = wizard.mcp_state.text()
    assert message.startswith("On — needs setup:")
    assert "no [[mcp.servers]] table is configured" in message
    assert not wizard.configure_mcp.isHidden()
    assert wizard.mcp_setup.isHidden()


def test_adding_a_disabled_mcp_server_in_the_first_run_stays_needs_setup(app, tmp_path) -> None:
    """A server is added disabled by default, so the state names the missing enable step."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)

    wizard.mcp.setChecked(True)
    QTest.mouseClick(wizard.configure_mcp, Qt.MouseButton.LeftButton)
    assert not wizard.mcp_setup.isHidden()
    QTest.keyClicks(wizard.mcp_command, "my-tools")
    QTest.keyClicks(wizard.mcp_args, "--stdio, --demo")
    QTest.mouseClick(wizard.mcp_add, Qt.MouseButton.LeftButton)

    assert wizard.mcp_status.text() == "Server my-tools saved."
    assert wizard.mcp_state.text().startswith("On — needs setup:")
    assert "none enabled" in wizard.mcp_state.text()

    assert wizard.finish() is True
    servers = config.get("mcp.servers")
    assert isinstance(servers, list) and len(servers) == 1
    assert servers[0]["id"] == "my-tools"
    assert servers[0]["command"] == "my-tools"
    assert servers[0]["args"] == ["--stdio", "--demo"]
    assert servers[0]["enabled"] is False
    assert config.get("mcp.enabled") is True


def test_enabling_a_server_makes_the_mcp_state_ready_and_writes_it(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)

    wizard.mcp.setChecked(True)
    QTest.mouseClick(wizard.configure_mcp, Qt.MouseButton.LeftButton)
    QTest.keyClicks(wizard.mcp_id, "my-tools")
    QTest.keyClicks(wizard.mcp_command, "my-tools")
    wizard.mcp_enable.setChecked(True)
    QTest.mouseClick(wizard.mcp_add, Qt.MouseButton.LeftButton)

    assert wizard.mcp_state.text() == "On — enabled: my-tools."
    assert wizard.finish() is True
    servers = config.get("mcp.servers")
    assert servers[0]["enabled"] is True
    assert config.get("mcp.enabled") is True


def test_the_mcp_test_button_reports_the_handshake_through_the_injected_tester(
    app, tmp_path
) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    seen: list[tuple[str, str]] = []

    def tester(config, server_id: str) -> str:
        seen.append((str(config.get("mcp.enabled")), server_id))
        return f"{server_id}: stdio handshake ok, 2 tool(s)"

    wizard, _ = make_wizard(tmp_path, mcp_tester=tester)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)
    wizard.mcp.setChecked(True)
    QTest.mouseClick(wizard.configure_mcp, Qt.MouseButton.LeftButton)
    QTest.keyClicks(wizard.mcp_command, "my-tools")
    QTest.mouseClick(wizard.mcp_test, Qt.MouseButton.LeftButton)

    assert wizard.mcp_status.text() == "my-tools: stdio handshake ok, 2 tool(s)"
    assert seen == [("True", "my-tools")]


def test_a_failing_mcp_test_is_a_sentence_not_a_crash(app, tmp_path) -> None:
    def broken(config, server_id: str) -> str:
        raise RuntimeError("the server refused")

    wizard, _ = make_wizard(tmp_path, mcp_tester=broken)
    walk_to(wizard, TOOLS)
    wizard.mcp.setChecked(True)
    wizard.reveal_mcp_setup()
    wizard.mcp_command.setText("my-tools")

    detail = wizard.test_mcp_server()
    assert detail.startswith("failed:")
    assert "the server refused" in wizard.mcp_status.text()


def test_an_invalid_mcp_server_is_reported_with_the_reason(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    wizard.mcp.setChecked(True)
    wizard.reveal_mcp_setup()

    message = wizard.add_mcp_server()
    assert message.startswith("Cannot save the server:")
    assert "required for the stdio transport" in message
    assert wizard.mcp_state.text().startswith("On — needs setup:")


def test_the_mcp_transport_switch_disables_the_fields_of_the_other_transport(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)
    wizard.mcp.setChecked(True)
    wizard.reveal_mcp_setup()

    assert wizard.mcp_command.isEnabled()
    assert not wizard.mcp_url.isEnabled()
    wizard.mcp_transport.setCurrentText("http")
    assert not wizard.mcp_command.isEnabled()
    assert wizard.mcp_url.isEnabled()

    wizard.mcp_url.setText("ftp://not-http")
    assert "http(s) only" in wizard.add_mcp_server()

    wizard.mcp_url.setText("https://<mcp-gateway-url>")
    wizard.mcp_enable.setChecked(True)
    assert wizard.add_mcp_server() == "Server server saved."
    assert wizard.finish() is True
    server = config.get("mcp.servers")[0]
    assert server["transport"] == "http"
    assert server["url"] == "https://<mcp-gateway-url>"
    assert server["command"] == ""
    assert server["args"] == []


def test_switching_mcp_off_hides_the_setup_form_and_says_off(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)
    wizard.mcp.setChecked(True)
    wizard.reveal_mcp_setup()
    assert not wizard.mcp_setup.isHidden()

    wizard.mcp.setChecked(False)
    assert wizard.mcp_state.text() == "Off — the model runs without MCP tools."
    assert wizard.configure_mcp.isHidden()
    assert wizard.mcp_setup.isHidden()


def test_a_configured_mcp_server_is_kept_and_shown_on_a_second_run(app, tmp_path) -> None:
    from coachhud.config import SCHEMA_VERSION

    (tmp_path / "config.toml").write_text(
        f"schema_version = {SCHEMA_VERSION}\n"
        "[mcp]\nenabled = true\n"
        '[[mcp.servers]]\nid = "existing"\ntransport = "stdio"\n'
        'command = "existing-cmd"\nenabled = true\n',
        encoding="utf-8",
    )
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)

    assert wizard.mcp.isChecked()
    assert wizard.mcp_state.text() == "On — enabled: existing."
    assert wizard.finish() is True
    servers = config.get("mcp.servers")
    assert [server["id"] for server in servers] == ["existing"]
    assert servers[0]["command"] == "existing-cmd"


def test_re_adding_a_configured_mcp_server_keeps_its_headers_env_and_tools(app, tmp_path) -> None:
    from coachhud.config import SCHEMA_VERSION

    (tmp_path / "config.toml").write_text(
        f"schema_version = {SCHEMA_VERSION}\n"
        "[mcp]\nenabled = true\n"
        '[[mcp.servers]]\nid = "existing"\ntransport = "http"\n'
        'url = "https://<mcp-gateway-url>"\nenabled = true\n'
        'headers = { Authorization = "Bearer demo" }\n'
        'startup = "manual"\ntimeout_s = 12.0\nnote = "keep me"\n'
        '[mcp.servers.env]\nDEMO = "1"\n'
        '[mcp.servers.tools.echo]\npolicy = "deny"\n',
        encoding="utf-8",
    )
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, TOOLS)
    show_for_interaction(wizard)

    wizard.mcp.setChecked(True)
    QTest.mouseClick(wizard.configure_mcp, Qt.MouseButton.LeftButton)
    QTest.keyClicks(wizard.mcp_id, "existing")
    wizard.mcp_transport.setCurrentText("http")
    QTest.keyClicks(wizard.mcp_url, "https://<mcp-gateway-url>")
    wizard.mcp_enable.setChecked(True)
    QTest.mouseClick(wizard.mcp_add, Qt.MouseButton.LeftButton)

    assert wizard.finish() is True
    servers = config.get("mcp.servers")
    assert [server["id"] for server in servers] == ["existing"]
    server = servers[0]
    assert server["headers"] == {"Authorization": "Bearer demo"}
    assert server["env"] == {"DEMO": "1"}
    assert server["tools"] == {"echo": {"policy": "deny"}}
    assert server["startup"] == "manual"
    assert server["timeout_s"] == 12.0
    assert server["note"] == "keep me"
