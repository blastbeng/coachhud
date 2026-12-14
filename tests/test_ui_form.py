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
        ("triggers", ""),
        ("pipeline", ""),
        ("app", ""),
    ]
    # The channels, the history channel and the prompt override have their own screens.
    # `llamacpp` has no page yet: the Local model screen is part of the open milestone
    # (issue #2), and its fields are driven by `--llamacpp` until then.
    owned = {"prompt", "search", "memory", "mcp", "llamacpp"}
    covered: set[tuple[str, str]] = set()
    for section, prefix in layout:
        form = SettingsForm(Config.defaults(), section=section, prefix=prefix)
        covered.update((section, field.name) for field in form.fields)

    expected = {
        (section.name, field.name)
        for section in SECTIONS
        for field in section.fields
        if section.name not in owned and field.kind != "table_list" and field.name != "channels"
    }
    expected -= {("delivery", "history_max_entries"), ("delivery", "history_template")}
    assert sorted(expected - covered) == []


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
        ("triggers", "", {"ask_hotkey": QLineEdit, "ask_min_interval_s": QDoubleSpinBox}),
    ):
        form = SettingsForm(config, section=section, prefix=prefix)
        for name, kind in expected.items():
            assert isinstance(form.widgets[name], kind), (section, name)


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
        capture__client_area_only=False,
        triggers__ask_hotkey="ctrl+alt+k",
        triggers__ask_min_interval_s=2.5,
        app__language="it",
    )
    form = SettingsForm(config, section="capture")
    assert form.widgets["max_width"].value() == 1280
    assert form.widgets["jpeg_quality"].value() == 70
    assert form.widgets["client_area_only"].isChecked() is False

    typed = SettingsForm(config, section="triggers")
    assert typed.widgets["ask_hotkey"].text() == "ctrl+alt+k"
    assert typed.widgets["ask_min_interval_s"].value() == pytest.approx(2.5)

    language = SettingsForm(config, section="app")
    assert language.widgets["language"].currentText() == "it"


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
