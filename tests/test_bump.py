"""bump.py updates the three version places and is idempotent."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "bump.py"

CHANGELOG = """\
# Changelog

## [Unreleased]

### Added

- Something new.

## [0.1.0] - 2026-01-01

### Added

- First.

[Unreleased]: https://github.com/blastbeng/coachhud/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.1.0
"""


@pytest.fixture(scope="module")
def bump():
    spec = importlib.util.spec_from_file_location("bump", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_version(bump) -> None:
    assert bump.parse_version("1.2.3") == (1, 2, 3)
    with pytest.raises(ValueError):
        bump.parse_version("1.2")
    with pytest.raises(ValueError):
        bump.parse_version("v1.2.3")


def test_bump_pyproject(bump) -> None:
    text = '[project]\nname = "coachhud"\nversion = "0.1.0"\n'
    assert 'version = "0.2.0"' in bump.bump_pyproject(text, "0.2.0")


def test_bump_package(bump) -> None:
    text = '__version__ = "0.1.0"\nAPP_NAME = "CoachHUD"\n'
    assert '__version__ = "0.2.0"' in bump.bump_package(text, "0.2.0")


def test_changelog_moves_the_unreleased_body(bump) -> None:
    updated = bump.bump_changelog(CHANGELOG, "0.2.0", "2026-02-02")
    assert "## [0.2.0] - 2026-02-02" in updated
    assert "- Something new." in updated
    # The body moved: it appears once, inside the new section, not twice.
    assert updated.count("- Something new.") == 1
    assert updated.index("## [Unreleased]") < updated.index("## [0.2.0]")
    assert "compare/v0.2.0...HEAD" in updated
    assert "releases/tag/v0.2.0" in updated
    assert updated.count("## [Unreleased]") == 1


def test_changelog_bump_is_idempotent(bump) -> None:
    once = bump.bump_changelog(CHANGELOG, "0.2.0", "2026-02-02")
    twice = bump.bump_changelog(once, "0.2.0", "2026-02-02")
    assert once == twice


def test_changelog_without_unreleased_is_an_error(bump) -> None:
    with pytest.raises(ValueError):
        bump.bump_changelog("# Changelog\n", "0.2.0", "2026-02-02")


HISTORY = """\
# Release history

| Version | Theme | Highlights |
| --- | --- | --- |
| [0.1.0](https://github.com/blastbeng/coachhud/releases/tag/v0.1.0) | First | The first one |
"""


def test_release_history_gets_a_row_for_the_new_version(bump) -> None:
    updated = bump.bump_release_history(HISTORY, "0.2.0")
    assert "releases/tag/v0.2.0" in updated
    # The newest row goes under the header, above the previous release.
    assert updated.index("v0.2.0") < updated.index("v0.1.0")
    assert updated.count("| --- | --- | --- |") == 1


def test_release_history_row_is_idempotent(bump) -> None:
    once = bump.bump_release_history(HISTORY, "0.2.0")
    twice = bump.bump_release_history(once, "0.2.0")
    assert once == twice


def test_release_history_row_follows_the_language(bump) -> None:
    assert "Vedi il [CHANGELOG]" in bump.bump_release_history(HISTORY, "0.2.0", italian=True)
    assert "See the [CHANGELOG]" in bump.bump_release_history(HISTORY, "0.2.0")


def test_release_history_without_a_table_is_an_error(bump) -> None:
    with pytest.raises(ValueError):
        bump.bump_release_history("# Release history\n", "0.2.0")
