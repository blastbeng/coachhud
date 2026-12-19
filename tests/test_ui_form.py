"""Schema-driven forms: every key reachable from the GUI, every kind editable.

The point of building the tabs from ``coachhud.config.schema`` is that a key cannot be
forgotten: the test walks every section, asserts that each non-server-list field has a
widget, and that the value round-trips through the widget unchanged. Qt is skipped
only where the runtime libraries are missing, exactly like the other UI modules.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QLineEdit,
        QSpinBox,
    )
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config, load
from coachhud.config.schema import CHANNELS, SECTIONS, SECTIONS_BY_NAME
from coachhud.i18n import translator as make_translator
from coachhud.ui.form import (
    INT_LIMIT,
    ChannelList,
    SettingsForm,
    fields_for,
    label_for,
)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_config(tmp_path, **values: object) -> Config:
    config = load(tmp_path / "config.toml")
    for path, value in values.items():
        config.set(path.replace("__", "."), value)
    config.require_valid()
    return config


def test_every_section_and_prefix_is_covered(app) -> None:
    """The window build must leave no plain field without an editor somewhere."""
    layout = [
        ("provider", ""),
        ("capture", ""),
        ("delivery", "panel_"),
        ("delivery", "toast_"),
        ("delivery", "tts_"),
        ("delivery", "clipboard_"),
        ("coach", ""),
        ("coach.learning", ""),
        ("pipeline", ""),
        ("app", ""),
    ]
    # The channels, the history channel and the prompt override have their own screens.
    # `llamacpp` has no page yet: the Local model screen is part of the open milestone
    # (issue #2), and its fields are driven by `--llamacpp` until then.
    # `probe` holds the harness's declared synthetic windows: nothing on any page edits them,
    # because a box there would duplicate the probe allowlist the Window page already owns.
    owned = {"prompt", "search", "memory", "mcp", "llamacpp", "probe"}
    covered: set[tuple[str, str]] = set()
    for section, prefix in layout:
        form = SettingsForm(Config.defaults(), section=section, prefix=prefix)
        covered.update((section, field.name) for field in form.fields)

    expected = {
        (section.name, field.name)
        for section in SECTIONS
        for field in section.fields
        if section.name not in owned
        and field.kind not in {"table_list", "map_str", "table"}
        # The two channel lists are checklists, not typed lines: `ChannelList` owns both,
        # one for the active channels and one for the channels the coach keeps quiet.
        and field.name not in {"channels", "coach_muted"}
    }
    expected -= {("delivery", "history_max_entries"), ("delivery", "history_template")}
    assert sorted(expected - covered) == []


def test_every_map_of_strings_is_owned_by_a_dedicated_screen(app) -> None:
    """A table is never a text box: every ``map_str`` key belongs to its own panel."""
    from coachhud.ui.voice_settings import VoiceSettings

    tables = {
        (section.name, field.name)
        for section in SECTIONS
        for field in section.fields
        if field.kind == "map_str"
    }
    # A table that a user edits needs a screen of its own, and this assertion is the place
    # where that decision gets made instead of a generic line edit appearing.
    # `provider.vision_probed` is the one exception and it is not a knob: it is the cache
    # the activation probe writes (``provider:model`` → yes/no), so a screen to edit it would
    # be a screen for state nobody should type. Its own gate is the probe test suite.
    assert tables == {("delivery", "tts_voices"), ("provider", "vision_probed")}

    config = Config.defaults()
    config.set("delivery.tts_voices", {"it": "Alice"})
    panel = VoiceSettings(config)
    panel.apply_to_config(config)
    assert config.get("delivery.tts_voices") == {"it": "Alice"}


def test_the_channels_list_is_a_checklist_not_a_text_field(app) -> None:
    form = SettingsForm(Config.defaults(), section="delivery", prefix="panel_")
    assert "channels" not in form.widgets
    listed = fields_for("mcp")
    assert all(field.kind != "table_list" for field in listed)


def test_each_kind_gets_its_own_widget(app) -> None:
    config = Config.defaults()
    for section, prefix, expected in (
        ("app", "", {"language": QComboBox, "safe_mode": QCheckBox}),
        ("capture", "", {"max_width": QSpinBox, "jpeg_quality": QSpinBox}),
        ("coach", "", {"ask_hotkey": QLineEdit, "ask_min_interval_s": QDoubleSpinBox}),
    ):
        form = SettingsForm(config, section=section, prefix=prefix)
        for name, kind in expected.items():
            assert isinstance(form.widgets[name], kind), (section, name)


def test_a_form_only_list_naming_a_removed_key_fails_loudly(app) -> None:
    """A screen that asks for a key the schema no longer declares is a bug, not a no-op.

    ``capture.client_area_only`` was removed in schema 8; a form still naming it would
    silently render nothing and leave the window quietly missing a control.
    """
    with pytest.raises(KeyError) as error:
        SettingsForm(Config.defaults(), section="capture", only=("backend", "client_area_only"))
    assert "client_area_only" in str(error.value)


def test_every_widget_has_a_label_and_a_tooltip(app) -> None:
    form = SettingsForm(Config.defaults(), section="capture")
    for field in form.fields:
        widget = form.widgets[field.name]
        assert widget.accessibleName() == label_for(field)
        assert widget.toolTip().startswith(field.doc[:20])


def test_values_round_trip_through_the_widgets(app, tmp_path) -> None:
    config = make_config(
        tmp_path,
        capture__max_width=1280,
        capture__jpeg_quality=70,
        capture__stream=False,
        coach__ask_hotkey="ctrl+alt+k",
        coach__ask_min_interval_s=2.5,
        app__language="it",
    )
    form = SettingsForm(config, section="capture")
    assert form.widgets["max_width"].value() == 1280
    assert form.widgets["jpeg_quality"].value() == 70
    assert form.widgets["stream"].isChecked() is False

    typed = SettingsForm(config, section="coach")
    assert typed.widgets["ask_hotkey"].text() == "ctrl+alt+k"
    assert typed.widgets["ask_min_interval_s"].value() == pytest.approx(2.5)

    language = SettingsForm(config, section="app")
    assert language.widgets["language"].currentData() == "it"


def test_applying_a_form_writes_only_its_own_section(app, tmp_path) -> None:
    config = make_config(tmp_path, capture__max_width=1280)
    form = SettingsForm(config, section="capture")
    form.widgets["max_width"].setValue(1920)
    form.widgets["jpeg_quality"].setValue(85)
    touched = form.apply_to_config()
    assert touched is config
    assert config.get("capture.max_width") == 1920
    assert config.get("capture.jpeg_quality") == 85
    assert config.get("app.theme") == make_config(tmp_path).get("app.theme")


def test_a_skipped_key_has_no_widget(app) -> None:
    form = SettingsForm(Config.defaults(), section="provider", skip=("id",))
    assert "id" not in form.widgets
    assert "model" in form.widgets


def test_a_prefix_keeps_only_the_surface_fields(app) -> None:
    form = SettingsForm(Config.defaults(), section="delivery", prefix="toast_")
    assert form.fields
    assert all(field.name.startswith("toast_") for field in form.fields)
    assert all(not field.name.startswith("panel_") for field in form.fields)


def test_a_list_is_edited_as_comma_separated_text(app, tmp_path) -> None:
    config = make_config(tmp_path, memory__collections=["global", "session"])
    form = SettingsForm(config, section="memory")
    assert form.widgets["collections"].text() == "global, session"
    form.widgets["collections"].setText("global, session, profile:poe2")
    form.apply_to_config()
    assert config.get("memory.collections") == ["global", "session", "profile:poe2"]


def test_an_integer_cannot_leave_its_range(app) -> None:
    form = SettingsForm(Config.defaults(), section="capture")
    spin = form.widgets["jpeg_quality"]
    spin.setValue(10_000)
    assert spin.value() == spin.maximum()
    spin.setValue(-5)
    assert spin.value() == spin.minimum()
    assert spin.maximum() < INT_LIMIT or spin.maximum() == INT_LIMIT


def test_an_unknown_section_is_a_programming_error() -> None:
    with pytest.raises(KeyError):
        fields_for("nope")


def test_labels_drop_the_surface_prefix_and_capitalise(app) -> None:
    fields = {field.name: field for field in SECTIONS_BY_NAME["delivery"].fields}
    assert label_for(fields["panel_auto_hide_s"], "panel_") == "Auto hide s"
    assert label_for(fields["channels"]) == "Channels"


def test_an_acronym_in_a_key_reads_as_an_acronym_not_a_capitalised_word() -> None:
    every = {field.name: field for section in SECTIONS_BY_NAME.values() for field in section.fields}
    assert label_for(every["api_key"]) == "API key"
    assert label_for(every["db_path"]) == "DB path"
    assert label_for(every["tts_enabled"]) == "TTS enabled"
    assert label_for(every["vram_headroom_mb"]) == "VRAM headroom MB"
    # A unit is not an acronym: the seconds suffix and the milliseconds suffix stay lower case.
    assert label_for(every["panel_auto_hide_s"], "panel_") == "Auto hide s"
    assert label_for(every["panel_fade_in_ms"], "panel_") == "Fade in ms"


def test_the_channel_list_loads_and_writes_the_configuration(app, tmp_path) -> None:
    config = make_config(tmp_path, delivery__channels=["panel", "clipboard"])
    widget = ChannelList(config, translator=make_translator("en"))
    assert widget.checked() == ["panel", "clipboard"]
    assert widget.title.text() == "Delivery channels"
    widget.boxes["toast"].setChecked(True)
    widget.boxes["panel"].setChecked(False)
    widget.apply_to_config()
    assert config.get("delivery.channels") == ["toast", "clipboard"]
    assert set(widget.boxes) == set(CHANNELS)


def test_the_same_list_serves_the_channels_the_coach_keeps_quiet(app, tmp_path) -> None:
    """One control, two lists: the coach's own silence is not the same as a channel off."""
    config = make_config(tmp_path, delivery__channels=["panel", "tts"])
    widget = ChannelList(
        config,
        translator=make_translator("en"),
        path="delivery.coach_muted",
        title_key="channels.coach_muted_title",
    )
    assert widget.checked() == [], "the coach speaks on every channel by default"
    assert widget.title.text() == "Coach: keep these channels quiet"

    widget.boxes["tts"].setChecked(True)
    widget.apply_to_config()

    assert config.get("delivery.coach_muted") == ["tts"]
    assert config.get("delivery.channels") == ["panel", "tts"], "the channel stays enabled"


def test_the_channel_list_keeps_the_canonical_order(app) -> None:
    widget = ChannelList(Config.defaults(), translator=make_translator("en"))
    widget.set_checked(["clipboard", "panel"])
    assert widget.checked() == ["panel", "clipboard"]


def test_the_italian_labels_are_used_when_asked(app) -> None:
    widget = ChannelList(Config.defaults(), translator=make_translator("it"))
    assert widget.title.text() == "Canali di consegna"


def test_describe_counts_the_fields(app) -> None:
    form = SettingsForm(Config.defaults(), section="app")
    assert form.describe() == f"app: {len(form.fields)} setting(s)"


def test_a_language_choice_shows_its_code_and_its_coverage(app) -> None:
    form = SettingsForm(Config.defaults(), section="app")
    combo = form.widgets["language"]
    labels = [combo.itemText(index) for index in range(combo.count())]
    # The picker answers the question the settings page would otherwise raise: which
    # languages exist, and how complete each one is.
    assert labels[0].startswith("English (en) · 100%")
    assert any(label.startswith("Deutsch (de-DE) · 100%") for label in labels)
    assert any("Pseudo-locale" in label for label in labels)


def test_other_choices_keep_showing_their_raw_value(app) -> None:
    field = {item.name: item for item in SECTIONS_BY_NAME["capture"].fields}["backend"]
    form = SettingsForm(Config.defaults(), section="capture")
    combo = form.widgets["backend"]
    assert [combo.itemText(index) for index in range(combo.count())] == list(field.choices)
    assert [combo.itemData(index) for index in range(combo.count())] == list(field.choices)


def test_choosing_by_value_writes_the_value_and_not_the_label(app, tmp_path) -> None:
    config = make_config(tmp_path)
    form = SettingsForm(config, section="app")
    form.choose("language", "ru-RU")
    form.apply_to_config()
    assert config.get("app.language") == "ru-RU"
    with pytest.raises(KeyError):
        form.choose("language", "xx-XX")
    with pytest.raises(TypeError):
        form.choose("answer_language", "it")


def test_a_surface_theme_is_a_picker_and_not_a_text_box(app, tmp_path) -> None:
    from coachhud.theme import available_theme_ids

    config = make_config(tmp_path, delivery__panel_theme="high-contrast")
    form = SettingsForm(config, section="delivery", prefix="panel_")
    widget = form.widgets["panel_theme"]
    assert isinstance(widget, QComboBox)
    assert widget.currentData() == "high-contrast"
    # The empty row is what "follow the app" means: a text box could not offer it, and
    # without it the only way back to the shared palette would be clearing a field.
    assert widget.itemData(0) == ""
    offered = [widget.itemData(index) for index in range(widget.count())]
    assert set(available_theme_ids()) <= set(offered)


def test_the_theme_picker_writes_the_chosen_id_and_can_clear_it(app, tmp_path) -> None:
    config = make_config(tmp_path)
    form = SettingsForm(config, section="delivery", prefix="toast_")
    form.choose("toast_theme", "high-contrast")
    form.apply_to_config()
    assert config.get("delivery.toast_theme") == "high-contrast"
    form.choose("toast_theme", "")
    form.apply_to_config()
    assert config.get("delivery.toast_theme") == ""


def test_a_url_box_is_left_read_from_its_start(app) -> None:
    """``show_from_start`` fills the box and scrolls it to the beginning of the value.

    ``QLineEdit.setText`` leaves the caret at the end, so a URL wider than the field paints
    its tail: the right characters, read as a broken address.
    """
    from coachhud.ui.form import show_from_start

    field = QLineEdit()
    show_from_start(field, "https://api.openai.com/v1")
    assert field.text() == "https://api.openai.com/v1"
    assert field.cursorPosition() == 0


def test_a_schema_field_wider_than_its_box_is_read_from_its_start(app, tmp_path) -> None:
    """Every section fills through the helper, so no form can paint a value from its tail.

    ``capture.target_title_regex`` is the widest plain field the window builds: a regex the
    user types is longer than the box it lives in, and reading it from the end showed the
    middle of the pattern with the anchors cut off.
    """
    pattern = "^Path of Exile 2.*- (DirectX12|Vulkan) - [0-9]+x[0-9]+$"
    config = make_config(tmp_path, capture__target_title_regex=pattern)
    form = SettingsForm(config, section="capture", only=("target_title_regex",))
    field = form.widgets["target_title_regex"]
    assert field.text() == pattern
    assert field.cursorPosition() == 0
    form.deleteLater()


def test_a_profile_coach_override_is_written_only_when_ticked(app, tmp_path) -> None:
    """The per-profile cadence layer is driven by the real widgets, not by a shortcut."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.ui.form import ProfileCoachForm

    config = make_config(tmp_path)
    form = ProfileCoachForm(config)
    form.show()
    app.processEvents()
    box = form.boxes["tick_interval_s"]
    spin = form.widgets["tick_interval_s"]
    assert not box.isChecked()
    assert not spin.isEnabled()
    assert config.get("profiles.default.coach") == {}

    QTest.mouseClick(box, Qt.MouseButton.LeftButton)
    assert box.isChecked()
    assert spin.isEnabled()
    before = spin.value()
    QTest.keyClick(spin, Qt.Key.Key_Up)
    assert spin.value() == min(before + 1, spin.maximum())
    form.apply_to_config()
    assert config.get("profiles.default.coach.tick_interval_s") == spin.value()
    assert config.get("coach.tick_interval_s") == 4
    config.require_valid()

    # Unticking removes the override instead of freezing the inherited value.
    QTest.mouseClick(box, Qt.MouseButton.LeftButton)
    assert not box.isChecked()
    assert not spin.isEnabled()
    form.apply_to_config()
    assert config.profile_coach() == {}
    assert config.coach_value("tick_interval_s") == 4
    form.deleteLater()


def test_the_profile_coach_form_shows_an_override_and_inherits_for_the_default(
    app, tmp_path
) -> None:
    from coachhud.ui.form import ProfileCoachForm

    config = make_config(tmp_path)
    config.set("profiles.arpg.game", "Sample ARPG")
    config.set("profiles.arpg.coach.tick_interval_s", 2)
    config.activate_profile("arpg")
    form = ProfileCoachForm(config)
    assert form.boxes["tick_interval_s"].isChecked()
    assert form.widgets["tick_interval_s"].value() == 2
    assert form.widgets["tick_interval_s"].isEnabled()
    assert not form.boxes["advice_min_gap_s"].isChecked()
    assert form.widgets["advice_min_gap_s"].value() == 45
    assert not form.widgets["advice_min_gap_s"].isEnabled()

    config.activate_profile("default")
    form.load_from_config(config)
    assert not form.boxes["tick_interval_s"].isChecked()
    assert form.widgets["tick_interval_s"].value() == 4
    assert not form.widgets["tick_interval_s"].isEnabled()
    form.deleteLater()


def test_a_profile_voice_override_is_written_only_when_ticked(app, tmp_path) -> None:
    """Voice and rate are edited through the real widgets and stored only when ticked."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from coachhud.ui.form import ProfileVoiceForm

    config = make_config(tmp_path)
    form = ProfileVoiceForm(config)
    form.show()
    app.processEvents()
    voice_box = form.boxes["voice"]
    voice_edit = form.widgets["voice"]
    rate_box = form.boxes["rate"]
    rate_spin = form.widgets["rate"]
    assert not voice_box.isChecked() and not voice_edit.isEnabled()
    assert not rate_box.isChecked() and not rate_spin.isEnabled()
    assert config.profile_tts() == {}

    def click(box) -> None:
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(8, box.height() // 2))

    click(voice_box)
    assert voice_box.isChecked()
    voice_edit.clear()
    QTest.keyClicks(voice_edit, "nova")
    click(rate_box)
    assert rate_box.isChecked()
    assert rate_spin.isEnabled()
    before = rate_spin.value()
    for _ in range(5):
        QTest.keyClick(rate_spin, Qt.Key.Key_Up)
    assert rate_spin.value() == min(before + 5 * rate_spin.singleStep(), rate_spin.maximum())
    form.apply_to_config()
    assert config.profile_tts() == {"voice": "nova", "rate": rate_spin.value()}
    assert config.get("delivery.tts_voice") == "alloy"
    assert config.get("delivery.tts_rate") == 1.0
    config.require_valid()

    # Unticking removes the override instead of freezing the inherited value.
    click(voice_box)
    form.apply_to_config()
    assert config.profile_tts() == {"rate": rate_spin.value()}
    click(rate_box)
    form.apply_to_config()
    assert config.profile_tts() == {}
    form.deleteLater()


def test_the_profile_voice_form_shows_an_override_and_inherits_for_the_default(
    app, tmp_path
) -> None:
    from coachhud.ui.form import ProfileVoiceForm

    config = make_config(tmp_path)
    config.set("profiles.arpg.game", "Sample ARPG")
    config.set("profiles.arpg.tts.voice", "nova")
    config.set("profiles.arpg.tts.rate", 1.5)
    config.activate_profile("arpg")
    form = ProfileVoiceForm(config)
    assert form.boxes["voice"].isChecked()
    assert form.widgets["voice"].text() == "nova"
    assert form.widgets["voice"].isEnabled()
    assert form.boxes["rate"].isChecked()
    assert form.widgets["rate"].value() == 1.5
    assert form.widgets["rate"].isEnabled()

    config.activate_profile("default")
    form.load_from_config(config)
    assert not form.boxes["voice"].isChecked()
    assert form.widgets["voice"].text() == "alloy"
    assert not form.widgets["voice"].isEnabled()
    assert not form.boxes["rate"].isChecked()
    assert form.widgets["rate"].value() == 1.0
    assert not form.widgets["rate"].isEnabled()
    form.deleteLater()


def test_the_profile_voice_controls_are_operable_from_the_keyboard_alone(app, tmp_path) -> None:
    """TTS is the low-vision path: Space ticks a row and the keyboard sets both values."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from coachhud.ui.form import ProfileVoiceForm

    config = make_config(tmp_path)
    form = ProfileVoiceForm(config)
    form.show()
    app.processEvents()
    voice_box = form.boxes["voice"]
    rate_box = form.boxes["rate"]
    voice_edit = form.widgets["voice"]
    rate_spin = form.widgets["rate"]

    voice_box.setFocus()
    QTest.keyClick(voice_box, Qt.Key.Key_Space)
    assert voice_box.isChecked()
    assert voice_edit.isEnabled()
    voice_edit.setFocus()
    QTest.keyClick(voice_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(voice_edit, Qt.Key.Key_Backspace)
    QTest.keyClicks(voice_edit, "nova")
    assert voice_edit.text() == "nova"

    rate_box.setFocus()
    QTest.keyClick(rate_box, Qt.Key.Key_Space)
    assert rate_box.isChecked()
    rate_spin.setFocus()
    before = rate_spin.value()
    QTest.keyClick(rate_spin, Qt.Key.Key_Up)
    assert rate_spin.value() > before

    form.apply_to_config()
    assert config.profile_tts() == {"voice": "nova", "rate": rate_spin.value()}
    form.deleteLater()
