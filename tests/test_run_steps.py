"""The gate chain's environment: headless by default, isolated always, with fonts on Windows.

`scripts/run_steps.py` is the single executor, so the rules that make a gate deterministic
live in one function. These tests pin them: the Qt platform is a default and not an
assignment, the two CoachHUD directories are a throwaway folder, and the offscreen plugin
on Windows is pointed at the system fonts — without which the wheel ships no font
directory, every render is textless and every character looks like a missing glyph.

The last test guards the guard: the suite's own isolation baseline is taken when
``tests/conftest.py`` is imported, so a run that collects nothing cannot accuse the tests of
writing into the user's folders.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def run_steps():
    spec = importlib.util.spec_from_file_location(
        "coachhud_run_steps", ROOT / "scripts" / "run_steps.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fresh_conftest():
    """Execute ``tests/conftest.py`` again, as a suite that has not run a test yet."""
    spec = importlib.util.spec_from_file_location(
        "coachhud_conftest", ROOT / "tests" / "conftest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_qt_platform_is_only_a_default(run_steps, monkeypatch) -> None:
    """`visual-check.py --display` must not be rendered offscreen by the chain."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
    assert run_steps._environment()["QT_QPA_PLATFORM"] == "xcb"

    monkeypatch.delenv("QT_QPA_PLATFORM")
    assert run_steps._environment()["QT_QPA_PLATFORM"] == "offscreen"


def test_the_data_folders_are_a_throwaway_directory(run_steps, tmp_path) -> None:
    environment = run_steps._environment(home=tmp_path)

    assert environment["COACHHUD_HOME"] == str(tmp_path / "data")
    assert environment["COACHHUD_CONFIG_HOME"] == str(tmp_path / "config")
    assert "COACHHUD_CONFIG" not in environment


def test_the_offscreen_plugin_gets_the_system_fonts_on_windows(run_steps, monkeypatch) -> None:
    monkeypatch.delenv("QT_QPA_FONTDIR", raising=False)
    monkeypatch.setenv("WINDIR", r"C:\Windows")
    monkeypatch.setattr(run_steps.sys, "platform", "win32")

    environment = run_steps._environment()

    assert Path(environment["QT_QPA_FONTDIR"]) == Path(r"C:\Windows") / "Fonts"


def test_an_explicit_font_directory_is_kept(run_steps, monkeypatch) -> None:
    monkeypatch.setenv("QT_QPA_FONTDIR", "/opt/fonts")
    monkeypatch.setattr(run_steps.sys, "platform", "win32")

    assert run_steps._environment()["QT_QPA_FONTDIR"] == "/opt/fonts"


class _Session:
    """The two attributes ``pytest_sessionfinish`` reads."""

    exitstatus = 0


def test_a_run_that_collects_nothing_does_not_accuse_the_suite(capsys) -> None:
    """``pytest --collect-only``, a mistyped path or a ``-k`` that selects nothing.

    The baseline is taken when ``conftest.py`` is imported. Taking it inside the fixture
    instead left it empty on such a run, and every real file then counted as a change.
    """
    conftest = _fresh_conftest()
    assert set(conftest._BEFORE) == {str(path) for path in conftest.REAL_DIRS}

    session = _Session()
    conftest.pytest_sessionfinish(session, 5)

    assert "wrote into the real CoachHUD directories" not in capsys.readouterr().out
    assert session.exitstatus == 0
