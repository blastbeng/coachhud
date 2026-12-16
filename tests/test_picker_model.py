"""Picker state without Qt: filtering, selection and the highlight rectangle."""

from __future__ import annotations

from coachhud.capture import FakeEnumerator
from coachhud.capture.targets import Target
from coachhud.picker import PickerModel


def _model() -> PickerModel:
    return PickerModel(FakeEnumerator().list())


def test_every_window_is_listed_by_default() -> None:
    model = _model()
    assert len(model.visible()) == 3
    assert "3 of 3" in model.summary()


def test_filter_matches_title_process_class_and_handle() -> None:
    model = _model()
    model.set_filter("launcher")
    assert [target.handle for target in model.visible()] == ["fake:1002"]
    model.set_filter("FakeChat")
    assert [target.handle for target in model.visible()] == ["fake:1003"]
    model.set_filter("fake:1001")
    assert [target.handle for target in model.visible()] == ["fake:1001"]


def test_filter_is_case_insensitive() -> None:
    model = _model()
    model.set_filter("PRACTICE arena")
    assert len(model.visible()) == 1


def test_selection_returns_the_highlight_box() -> None:
    model = _model()
    assert model.select("fake:1001") is True
    assert model.highlight_box() == {"left": 0, "top": 0, "width": 1280, "height": 720}
    assert model.selected().handle == "fake:1001"
    assert "selected: Fake Game" in model.summary()


def test_unknown_handle_is_not_selected() -> None:
    model = _model()
    assert model.select("nope") is False
    assert model.selected() is None
    assert model.highlight_box() is None


def test_refresh_keeps_a_selection_that_still_exists() -> None:
    model = _model()
    model.select("fake:1002")
    targets = FakeEnumerator().list()
    model.set_targets(targets)
    assert model.selected().handle == "fake:1002"


def test_refresh_drops_a_selection_that_is_gone() -> None:
    model = _model()
    model.select("fake:1002")
    model.set_targets(FakeEnumerator().list()[:1])
    assert model.selected() is None


def test_select_first_visible_follows_the_filter() -> None:
    model = _model()
    model.set_filter("chat")
    target = model.select_first_visible()
    assert target is not None and target.handle == "fake:1003"
    model.set_filter("nothing-matches")
    assert model.select_first_visible() is None
    assert model.selected() is None


def test_identity_of_the_selection_is_what_the_picker_stores() -> None:
    model = _model()
    model.select("fake:1001")
    identity = model.identity()
    assert identity is not None
    assert identity.process == "fakegame.exe"
    assert identity.handle == "fake:1001"
    assert identity.handle == "fake:1001"


def test_this_apps_own_windows_are_hidden_from_the_list() -> None:
    """Attaching CoachHUD to itself would coach its own overlay; the picker drops it."""
    own = [
        Target(handle="hwnd:1", title="CoachHUD", process="CoachHUD.exe"),
        Target(handle="hwnd:2", title="Preview — CoachHUD", process="other.exe"),
    ]
    model = PickerModel([*FakeEnumerator().list(), *own])
    listed = {target.handle for target in model.targets}
    assert "hwnd:1" not in listed and "hwnd:2" not in listed
    assert model.hidden_own == 2
    assert "2 hidden: this app" in model.summary()


def test_a_refresh_with_no_own_windows_reports_nothing_hidden() -> None:
    model = PickerModel([*FakeEnumerator().list(), Target(handle="hwnd:9", process="coachhud.exe")])
    assert model.hidden_own == 1
    model.set_targets(FakeEnumerator().list())
    assert model.hidden_own == 0
    assert "hidden" not in model.summary()
