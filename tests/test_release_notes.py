"""The release page is the CHANGELOG section of the tag, and it must say something.

GitHub's generated notes on this repository produced a compare link and nothing else, so
every release page was empty of content. ``scripts/release-notes.py`` renders the body from
the section reviewed in the same commit as the tag, refuses the bump placeholder, and
``scripts/docs-check.py`` fails while the newest section still carries it.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release-notes.py"
CHANGELOG = ROOT / "CHANGELOG.md"

#: The newest released version, read from the file itself: a hard-coded number would rot.
#: ``Unreleased`` is skipped, because it has no tag and therefore no release page.
NEWEST = re.search(r"^## \[(\d+\.\d+\.\d+)\]", CHANGELOG.read_text(encoding="utf-8"), re.M).group(1)


def _load(name: str, path: Path):
    """Import a hyphenated script by path, the way docs-check does."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_the_newest_release_describes_its_changes() -> None:
    completed = _run(NEWEST, "--check")
    assert completed.returncode == 0, completed.stderr
    assert f"release-notes: {NEWEST} describes" in completed.stdout


def test_the_body_is_the_changelog_section_and_a_compare_link() -> None:
    completed = _run(NEWEST)
    assert completed.returncode == 0, completed.stderr
    body = completed.stdout
    notes = _load("release_notes", SCRIPT)
    section = "\n".join(notes.body_for(CHANGELOG.read_text(encoding="utf-8"), NEWEST) or [])
    assert section.splitlines()[0] in body
    assert "/compare/" in body
    assert f"v{NEWEST}" in body


def test_the_body_states_the_exact_coverage_of_every_shipped_language() -> None:
    """The brief asks the release notes for per-locale coverage; it must come from the catalogs.

    A hand-written sentence claims a language the day someone remembers to edit it, so the
    numbers here are compared against ``coachhud.i18n`` instead of against a literal.
    """
    from coachhud.i18n import PSEUDO_LOCALE, TIER_1, TIER_2, TIER_3, available_languages, coverage

    completed = _run(NEWEST)
    assert completed.returncode == 0, completed.stderr
    body = completed.stdout
    assert "**Language coverage**:" in body
    shipped = [code for code in available_languages() if code != PSEUDO_LOCALE]
    for code in shipped:
        assert f"`{code}` {coverage(code).ratio * 100:.0f}%" in body, code
    # A language that does not ship is named as pending, never silently dropped.
    for code in (*TIER_1, *TIER_2, *TIER_3):
        if code not in shipped:
            assert "Not shipped yet:" in body
            assert f"`{code}`" in body.split("Not shipped yet:")[1]


def test_a_tag_without_a_section_is_an_error() -> None:
    """A version that is not in the CHANGELOG cannot have a page: that is a red step."""
    completed = _run("0.0.1")
    assert completed.returncode == 1
    assert "no section for 0.0.1" in completed.stderr


def test_the_bump_placeholder_is_refused(tmp_path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [9.9.9] - 2026-01-01\n\n"
        "### Changed\n\n- TODO: describe this release before tagging.\n",
        encoding="utf-8",
    )
    completed = _run("9.9.9", "--changelog", str(changelog))
    assert completed.returncode == 1
    assert "must describe what changed" in completed.stderr

    completed = _run("9.9.9", "--changelog", str(changelog), "--check")
    assert completed.returncode == 1


def test_a_section_may_talk_about_the_placeholder(tmp_path) -> None:
    """A substring search refused the release that explains the placeholder; a bullet is the test."""
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [9.9.9] - 2026-01-01\n\n### Fixed\n\n"
        "- `bump.py` now writes a marker instead of `No user-facing changes.`, so an empty\n"
        "  release cannot look intentional.\n",
        encoding="utf-8",
    )
    completed = _run("9.9.9", "--changelog", str(changelog), "--check")
    assert completed.returncode == 0, completed.stderr


def test_a_section_without_entries_is_refused(tmp_path) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [9.9.9] - 2026-01-01\n\n### Changed\n\nNothing to report.\n",
        encoding="utf-8",
    )
    completed = _run("9.9.9", "--changelog", str(changelog))
    assert completed.returncode == 1
    assert "lists no changes" in completed.stderr


def test_a_tag_spelling_is_accepted(tmp_path) -> None:
    completed = _run(f"v{NEWEST}", "--check")
    assert completed.returncode == 0, completed.stderr


def test_docs_check_refuses_the_placeholder_as_the_newest_section(tmp_path) -> None:
    """The gate that catches it before a tag exists, wired to the same two functions."""
    docs_check = _load("docs_check", ROOT / "scripts" / "docs-check.py")
    notes = _load("release_notes", SCRIPT)
    text = "## [9.9.9] - 2026-01-01\n\n### Changed\n\n- No user-facing changes.\n"
    body = notes.body_for(text, "9.9.9")
    assert body is not None
    assert notes.placeholder(body) == "No user-facing changes."
    assert "notes" in docs_check.CHECKS


@pytest.mark.parametrize("bad", ("latest", "1.2", "v1.2.3.4", ""))
def test_a_version_that_is_not_a_release_is_refused(bad: str) -> None:
    completed = _run(bad)
    assert completed.returncode == 1
    assert "is not a release version" in completed.stderr


def test_the_body_lists_the_linux_runtime_libraries_from_the_manifest() -> None:
    """The brief asks the release notes to state the runtime system libraries.

    The list comes from ``scripts/system-deps.txt`` — the one manifest — so the release
    page cannot claim a library the installer does not know, nor drop one it needs. The
    gates group (Xvfb, x11-utils) and the optional group are not what a user installs to
    run the app, so they stay out of the line.
    """
    notes = _load("release_notes", SCRIPT)
    runtime = notes.runtime_libraries()
    assert runtime, "the manifest names no runtime package"
    for expected in ("libgl1", "libxcb-cursor0", "libx11-6", "xdg-desktop-portal"):
        assert expected in runtime, expected
    completed = _run(NEWEST)
    assert completed.returncode == 0, completed.stderr
    body = completed.stdout
    assert "**Linux runtime libraries**:" in body
    for package in runtime:
        assert f"`{package}`" in body, package
    assert "`xvfb`" not in body
    assert "`ffmpeg`" not in body


def test_the_limitations_page_names_the_same_runtime_libraries_as_the_release_notes() -> None:
    """The packaged build's runtime libraries live in docs/limitations and in the release notes.

    Both sides are compared against the manifest, so adding a package to ``make deps``
    without naming it on the page and on the release page is a red test.
    """
    notes = _load("release_notes", SCRIPT)
    runtime = notes.runtime_libraries()
    for name in ("limitations.md", "limitations.it.md"):
        page = (ROOT / "docs" / name).read_text(encoding="utf-8")
        for package in runtime:
            assert f"`{package}`" in page, f"{name}: {package}"
        assert "development/system-dependencies.md" in page, name


def test_a_missing_manifest_leaves_the_body_without_the_runtime_line(tmp_path) -> None:
    notes = _load("release_notes", SCRIPT)
    assert notes.runtime_libraries(tmp_path / "absent.txt") == ()
    assert notes.runtime_line(tmp_path / "absent.txt") == ""
