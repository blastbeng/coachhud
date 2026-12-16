"""One exit-code convention for every script: `0` pass, `3` pending, `1` everything else.

The brief names those three codes and nothing more, because a caller has to be able to
read a script's verdict without parsing its prose. `argparse` answers `2` on its own for a
bad argument and several harness scripts copied that number, so the tree was split between
two conventions — the newer harness pair answered `1` for the same mistake. A usage error
is an error, so it leaves through `1` everywhere, and this gate keeps a new script from
reintroducing the fourth code.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from coachhud.cli import EXIT_GATE_FAILED, EXIT_OK, EXIT_PENDING, EXIT_USAGE, main

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

#: `exit 2` in a shell script, `return 2` in a Python one, `exit 2` in PowerShell.
FOURTH_CODE = re.compile(r"(?<!\d)(?:exit|return)\s+2(?!\d)")


def _scripts() -> list[Path]:
    return sorted(
        path
        for path in SCRIPTS.iterdir()
        if path.is_file() and path.suffix in {".sh", ".ps1", ".py"}
    )


def test_the_fourth_exit_code_is_gone_from_every_script() -> None:
    offenders: list[str] = []
    for path in _scripts():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if FOURTH_CODE.search(line):
                offenders.append(f"{path.relative_to(ROOT)}:{number}:{line.strip()}")
    assert not offenders, "a script answers 2, which the project does not use:\n" + "\n".join(
        offenders
    )


def test_the_cli_keeps_the_three_codes() -> None:
    assert (EXIT_OK, EXIT_GATE_FAILED, EXIT_PENDING) == (0, 1, 3)
    assert EXIT_USAGE == EXIT_GATE_FAILED


@pytest.mark.parametrize("argv", (["--frobnicate"], ["--locale"]))
def test_a_bad_argument_leaves_through_the_error_code(argv: list[str]) -> None:
    """`argparse` would exit 2 on its own; the parser remaps it to the project's error."""
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == EXIT_GATE_FAILED


def test_the_usage_text_still_names_the_program(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--frobnicate"])
    captured = capsys.readouterr()
    assert "usage: coachhud" in captured.err
    assert "unrecognized arguments" in captured.err
