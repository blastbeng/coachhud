"""The entry point works without a display: version, help and the plain call."""

from __future__ import annotations

import pytest

from coachhud import __version__
from coachhud.__main__ import main


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_version_flag(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([flag]) == 0
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_flag(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([flag]) == 0
    assert "Usage:" in capsys.readouterr().out


def test_no_arguments_prints_usage_and_succeeds(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "CoachHUD" in output
    assert __version__ in output
