"""`make help` advertises exactly the chain `run_steps.py` runs, and nothing else.

The help text is the only place a contributor learns which gates exist, so it drifting
from the executor is a defect: it used to hide `i18n` (whose target name contains
digits, which the grep filter excluded) and it had no `config` target at all.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = ROOT / "Makefile"

#: The stages `make check` runs, in order, as `run_steps.py` declares them.
CHAIN = (
    "deps",
    "i18n",
    "lint",
    "test",
    "selftest",
    "doctor",
    "config",
    "gendocs",
    "hygiene",
    "qa",
    "visual",
    "docs",
)


def _makefile() -> str:
    return MAKEFILE.read_text(encoding="utf-8")


def test_every_stage_of_the_chain_has_a_documented_target() -> None:
    text = _makefile()
    missing = [stage for stage in CHAIN if f"\n{stage}: ##" not in text]
    assert not missing, f"`make help` hides: {missing}"


def test_the_help_filter_accepts_a_target_with_digits() -> None:
    """`i18n` was invisible because the grep pattern was letters, `_` and `-` only."""
    text = _makefile()
    match = re.search(r"grep -E '(\^[^']+?)'", text)
    assert match, "the help recipe no longer greps for targets"
    pattern = re.compile(match.group(1).replace("\\:", ":"))
    assert pattern.match("i18n: ## translation coverage"), (
        "a digit in a target name is filtered out"
    )
    assert pattern.match("config: ## config round-trip")
    assert not pattern.match("  note: ## indented, not a target")


def test_the_chain_stages_are_the_ones_the_executor_knows() -> None:
    source = (ROOT / "scripts" / "run_steps.py").read_text(encoding="utf-8")
    order = source.split("ORDER = ", 1)[1].split("]", 1)[0]
    declared = re.findall(r'"(\w+)"', order)
    assert tuple(declared) == CHAIN


def test_the_makefile_exports_the_project_interpreter() -> None:
    text = _makefile()
    assert "export PY ?= ./.venv/bin/python" in text
    assert "PY=$(PY)" in text
