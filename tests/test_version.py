"""Version consistency: package, pyproject and the newest CHANGELOG entry agree."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import coachhud

ROOT = Path(__file__).resolve().parents[1]


def _pyproject() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", coachhud.__version__), coachhud.__version__


def test_pyproject_version_matches_package() -> None:
    assert _pyproject()["project"]["version"] == coachhud.__version__


def test_changelog_has_an_entry_for_this_version() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{coachhud.__version__}]" in changelog
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert released, "no released section in CHANGELOG.md"
    assert released[0] == coachhud.__version__, "newest CHANGELOG entry is not the current version"


def test_project_metadata_is_complete() -> None:
    project = _pyproject()["project"]
    assert project["license"]["text"] == "MIT"
    assert project["requires-python"].startswith(">=3.12")
    assert any(dep.lower().startswith("pyside6") for dep in project["dependencies"])
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
