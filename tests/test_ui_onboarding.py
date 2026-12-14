"""The first-run walkthrough: the fair-play gate, the steps, and what it writes.

The wizard is fully injected here — a fixed window list, a fake connection test and a
key store that records instead of touching a keyring — so the flow runs offline and
writes only into ``tmp_path``.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.capture import EnumerationError, Target
from coachhud.config import load
from coachhud.i18n import translator as make_translator
from coachhud.ui.onboarding import DEFAULT_PROVIDER, FIRST_ATTACHMENT, OnboardingWizard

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


def make_wizard(
    tmp_path, *, targets=(GAME,), failure: Exception | None = None, tester=None, **kwargs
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
        key_store=kwargs.pop("key_store", Recorder()),
        translator=kwargs.pop("translator", make_translator("en")),
        **kwargs,
    )
    return wizard, config


def walk_to(wizard: OnboardingWizard, index: int) -> None:
    """Advance to ``index``, accepting the notice on the way."""
    wizard.accept_box.setChecked(True)
    if index >= 4:
        wizard.channels.set_checked([FIRST_ATTACHMENT])
    while wizard.index < index:
        assert wizard.next_page() is True


def test_the_walkthrough_starts_on_the_fair_play_notice(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.index == 0
    assert "Step 1 of 6" in wizard.step_label.text()
    assert not wizard.back_button.isEnabled()


def test_it_will_not_leave_the_first_page_until_the_notice_is_accepted(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.next_page() is False
    assert wizard.index == 0
    assert "Acknowledge the fair-play notice" in wizard.status.text()
    wizard.accept_box.setChecked(True)
    assert wizard.next_page() is True
    assert wizard.index == 1


def test_the_notice_states_the_position_plainly(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    text = " ".join(label.text() for label in wizard.findChildren(type(wizard.status)))
    assert "never sends input to the game" in text
    assert "anti-cheat" in text


def test_the_fair_play_body_ships_in_both_languages(app, tmp_path) -> None:
    english, _ = make_wizard(tmp_path)
    italian, _ = make_wizard(tmp_path, translator=make_translator("it"))
    assert "read-only" not in english.status.text()  # the status is empty, not a claim
    assert italian.accept_box.text() != english.accept_box.text()


def test_back_and_forward_walk_the_six_pages(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, 5)
    assert wizard.index == 5
    assert wizard.next_button.text() == "Finish"
    assert wizard.previous_page() is True
    assert wizard.index == 4
    assert wizard.previous_page() is True
    assert wizard.index == 3


def test_the_provider_page_lists_the_catalog_and_warns_about_tier_c(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    assert wizard.provider.count() > 20
    walk_to(wizard, 1)
    position = wizard.provider.findData("github-copilot")
    assert position >= 0
    wizard.provider.setCurrentIndex(position)
    assert "best effort" in wizard.tier_note.text()
    wizard.provider.setCurrentIndex(wizard.provider.findData("openai"))
    assert wizard.tier_note.text() == ""


def test_the_key_body_names_the_environment_variable(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, 1)
    wizard.provider.setCurrentIndex(wizard.provider.findData("openai"))
    assert "OPENAI_API_KEY" in wizard.key_body.text()


def test_the_key_is_masked_and_can_be_tested(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, 2)
    assert wizard.key.echoMode().name == "Password"
    wizard.key.setText("demo-key-not-real")
    assert "3 model(s)" in wizard.test_connection()


def test_a_failing_connection_test_is_reported_not_raised(app, tmp_path) -> None:
    def boom(provider_id: str, key: str) -> str:
        raise RuntimeError("boom")

    wizard, _ = make_wizard(tmp_path, tester=boom)
    walk_to(wizard, 2)
    assert "boom" in wizard.test_connection()


def test_the_window_page_lists_the_enumerated_windows(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, 3)
    assert wizard.windows.count() == 1
    assert "PathOfExileSteam.exe" in wizard.windows.item(0).text()
    assert wizard.selected_target() == GAME


def test_an_enumeration_error_is_a_message_not_a_crash(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path, failure=EnumerationError("no display"))
    walk_to(wizard, 3)
    assert wizard.windows.count() == 0
    assert "no display" in wizard.window_status.text()
    assert wizard.selected_target() is None


def test_the_delivery_page_requires_one_channel(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    walk_to(wizard, 4)
    wizard.channels.set_checked([])
    assert wizard.next_page() is False
    assert wizard.index == 4
    assert "at least one channel" in wizard.status.text()


def test_finishing_writes_the_whole_answer_set(app, tmp_path) -> None:
    store = Recorder()
    wizard, config = make_wizard(tmp_path, key_store=store)
    walk_to(wizard, 1)
    wizard.provider.setCurrentIndex(wizard.provider.findData("anthropic"))
    walk_to(wizard, 2)
    wizard.key.setText("demo-key-anthropic")
    walk_to(wizard, 5)
    wizard.search.setChecked(True)
    assert wizard.finish() is True
    assert wizard.completed is True

    assert config.get("provider.id") == "anthropic"
    assert config.get("provider.api_key_env") == "ANTHROPIC_API_KEY"
    assert config.get("provider.api_key_storage") == "keyring"
    assert config.get("capture.target_process") == "PathOfExileSteam.exe"
    assert config.get("capture.target_hwnd") == 4242
    assert config.get("delivery.channels") == [FIRST_ATTACHMENT]
    assert config.get("search.enabled") is True
    assert config.get("memory.enabled") is True
    assert config.get("mcp.enabled") is False
    assert config.get("app.fair_play_ack") is True
    assert config.get("app.onboarded") is True
    assert store.saved == [("anthropic", "demo-key-anthropic")]


def test_the_key_never_reaches_the_configuration_file(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, 2)
    wizard.key.setText("demo-key-stays-out-of-the-file")
    walk_to(wizard, 5)
    wizard.finish()
    dumped = config.to_toml()
    assert "demo-key-stays-out-of-the-file" not in dumped


def test_a_missing_keyring_is_reported_and_setup_continues(app, tmp_path) -> None:
    def locked(provider_id: str, api_key: str) -> None:
        raise RuntimeError("no keyring backend")

    wizard, config = make_wizard(tmp_path, key_store=locked)
    walk_to(wizard, 2)
    wizard.key.setText("demo-key-not-stored")
    walk_to(wizard, 5)
    assert wizard.finish() is True
    assert "keyring is unavailable" in wizard.status.text()
    # Nothing was stored, and the key text never reaches the file.
    assert "demo-key-not-stored" not in config.to_toml()


def test_safe_mode_leaves_the_optional_subsystems_off(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    config.set("app.safe_mode", True)
    walk_to(wizard, 5)
    wizard.search.setChecked(True)
    wizard.memory.setChecked(True)
    wizard.mcp.setChecked(True)
    wizard.finish()
    # The walkthrough cannot re-enable what safe mode forces off, and the effective
    # configuration is what the pipeline reads.
    effective = config.effective()
    assert effective.get("search.enabled") is False
    assert effective.get("memory.enabled") is False
    assert effective.get("mcp.enabled") is False


def test_the_language_choice_is_written(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    wizard.language.setCurrentIndex(wizard.language.findData("it"))
    walk_to(wizard, 5)
    wizard.finish()
    assert config.get("app.language") == "it"


def test_a_fresh_configuration_defaults_to_a_provider_in_the_catalog(app, tmp_path) -> None:
    wizard, _ = make_wizard(tmp_path)
    # The default provider is ``echo``, which is not in the catalog: open on a real row.
    assert wizard.provider.currentData() == DEFAULT_PROVIDER


def test_an_invalid_configuration_keeps_the_wizard_open(app, tmp_path) -> None:
    wizard, config = make_wizard(tmp_path)
    walk_to(wizard, 5)
    config.data["provider"]["id"] = "echo"  # not in the catalog: require_valid fails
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
