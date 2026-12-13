"""Window enumeration: deterministic fakes, filtering and honest refusals."""

from __future__ import annotations

import pytest

from coachhud.capture import (
    FakeEnumerator,
    Target,
    create_enumerator,
    enumerate_windows,
    filter_targets,
)
from coachhud.config import Config


def test_fake_enumerator_is_deterministic() -> None:
    first = FakeEnumerator().list()
    second = FakeEnumerator().list()
    assert first == second
    assert [target.handle for target in first] == ["fake:1001", "fake:1002", "fake:1003"]


def test_fake_enumerator_reports_its_limits() -> None:
    enumerator = FakeEnumerator()
    assert enumerator.available() is True
    assert "3 deterministic windows" in enumerator.describe()


def test_target_describe_marks_minimized_windows() -> None:
    target = FakeEnumerator().list()[-1]
    assert target.minimized is True
    assert target.describe().endswith("(minimized)")


def test_filter_drops_minimized_and_tiny_windows() -> None:
    targets = [
        Target(handle="a", width=1280, height=720),
        Target(handle="b", width=800, height=600, minimized=True),
        Target(handle="c", width=100, height=100),
        Target(handle="d", width=640, height=480),
    ]
    assert [target.handle for target in filter_targets(targets)] == ["a", "d"]
    assert [target.handle for target in filter_targets(targets, include_minimized=True)] == [
        "a",
        "b",
        "d",
    ]


def test_fake_backend_is_used_for_enumeration_and_filtering() -> None:
    config = Config.defaults()
    targets = enumerate_windows(config, backend="fake")
    assert [target.process for target in targets] == ["fakegame.exe", "launcher.exe"]


def test_enumerator_follows_the_capture_backend() -> None:
    config = Config.defaults()
    config.data["capture"]["backend"] = "fake"
    assert isinstance(create_enumerator(config), FakeEnumerator)


def test_target_round_trips_as_data() -> None:
    target = FakeEnumerator().list()[0]
    data = target.to_dict()
    assert data["handle"] == target.handle
    assert data["width"] == target.width
    assert target.size == (target.width, target.height)


@pytest.mark.parametrize("backend", ["windows_capture", "mss"])
def test_real_enumerators_explain_a_headless_session(monkeypatch, backend: str) -> None:
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    enumerator = create_enumerator(Config.defaults(), backend=backend)
    if enumerator.available():
        pytest.skip("this machine has a real display")
    with pytest.raises(Exception) as error:
        enumerate_windows(Config.defaults(), backend=backend)
    assert "display" in str(error.value).lower() or "windows" in str(error.value).lower()
