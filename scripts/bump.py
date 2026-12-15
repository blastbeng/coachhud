#!/usr/bin/env python3
"""Bump the project version in one command.

Updates the places that must always agree — ``pyproject.toml``,
``coachhud/__init__.py``, ``CHANGELOG.md`` and the release table in
``docs/release-history.md`` (plus its Italian twin) — and is idempotent: running
it twice with the same version changes nothing the second time.

The release table is mechanical on purpose: ``tests/test_workflows.py`` fails
when a released version is missing from it, so leaving the row to a human means
a red gate at the worst possible moment. The row it writes says "see the
changelog"; edit the theme and the highlights afterwards.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"
PACKAGE_INIT = ROOT / "coachhud" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"
RELEASE_HISTORY = ROOT / "docs" / "release-history.md"
RELEASE_HISTORY_IT = ROOT / "docs" / "release-history.it.md"
REPO_URL = "https://github.com/blastbeng/coachhud"

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def parse_version(text: str) -> tuple[int, int, int]:
    """Parse ``X.Y.Z`` into a comparable tuple."""
    if not SEMVER.fullmatch(text):
        raise ValueError(f"{text!r} is not a semantic version (expected X.Y.Z)")
    major, minor, patch = text.split(".")
    return int(major), int(minor), int(patch)


def read_version(text: str) -> str:
    """Return the version declared in a pyproject string."""
    match = re.search(r'^version = "([^"]+)"', text, flags=re.MULTILINE)
    if match is None:
        raise ValueError("no version line in pyproject.toml")
    return match.group(1)


def bump_pyproject(text: str, version: str) -> str:
    """Replace the ``[project]`` version line."""
    updated, count = re.subn(
        r'^version = "[^"]+"', f'version = "{version}"', text, count=1, flags=re.MULTILINE
    )
    if count != 1:
        raise ValueError("no version line in pyproject.toml")
    return updated


def bump_package(text: str, version: str) -> str:
    """Replace ``__version__`` in the package."""
    updated, count = re.subn(
        r'^__version__ = "[^"]+"',
        f'__version__ = "{version}"',
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError("no __version__ assignment in coachhud/__init__.py")
    return updated


def bump_changelog(text: str, version: str, date: str) -> str:
    """Move the Unreleased body into a dated section and refresh the links."""
    if f"## [{version}]" in text:
        return text

    lines = text.splitlines()
    try:
        unreleased = lines.index("## [Unreleased]")
    except ValueError as exc:
        raise ValueError("CHANGELOG.md has no '## [Unreleased]' section") from exc

    end = next(
        (index for index in range(unreleased + 1, len(lines)) if lines[index].startswith("## [")),
        len(lines),
    )
    body = lines[unreleased + 1 : end]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    if not body:
        # Not a silent placeholder: the release body is rendered from this section by
        # scripts/release-notes.py, so anything still carrying this line cannot be tagged
        # (`--check` fails, and docs-check refuses the newest section while it says this).
        body = [
            "### Changed",
            "",
            "- TODO: describe this release before tagging — the release page is generated "
            "from this section.",
        ]

    # The body moves out of Unreleased: keep the header, drop the old body.
    section = ["", f"## [{version}] - {date}", "", *body]
    result = "\n".join([*lines[: unreleased + 1], *section, "", *lines[end:]]) + "\n"

    # The Unreleased compare link must start from the new tag, and the new tag
    # needs its own reference.
    compare = re.compile(r"^\[Unreleased\]: (\S+)/compare/v[^.]+\.[^.]+\.[^.]+\.\.\.HEAD$", re.M)
    result = compare.sub(f"[Unreleased]: {REPO_URL}/compare/v{version}...HEAD", result)
    tag_line = f"[{version}]: {REPO_URL}/releases/tag/v{version}"
    if tag_line not in result:
        result = re.sub(
            r"^(\[Unreleased\]: .*)$",
            rf"\1\n{tag_line}",
            result,
            count=1,
            flags=re.MULTILINE,
        )
    return result


def bump_release_history(text: str, version: str, *, italian: bool = False) -> str:
    """Add a row for ``version`` to the release table, once, newest first."""
    tag = f"{REPO_URL}/releases/tag/v{version}"
    if tag in text:
        return text

    lines = text.splitlines()
    separator = next(
        (
            index
            for index, line in enumerate(lines)
            if re.fullmatch(r"\|(\s*-{3,}\s*\|)+", line.strip())
        ),
        None,
    )
    if separator is None:
        raise ValueError("no release table in the release history")
    theme, summary = (
        ("Manutenzione", "Vedi il [CHANGELOG]")
        if italian
        else ("Maintenance", "See the [CHANGELOG]")
    )
    row = f"| [{version}]({tag}) | {theme} | {summary}({REPO_URL}/blob/main/CHANGELOG.md) |"
    return "\n".join([*lines[: separator + 1], row, *lines[separator + 1 :]]) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Apply the bump to the three files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="new version, X.Y.Z")
    parser.add_argument(
        "--date",
        default=dt.date.today().isoformat(),
        help="release date for the CHANGELOG section (default: today)",
    )
    args = parser.parse_args(argv)

    try:
        target = parse_version(args.version)
    except ValueError as exc:
        print(f"bump: {exc}", file=sys.stderr)
        return 2

    pyproject_text = PYPROJECT.read_text(encoding="utf-8")
    current = read_version(pyproject_text)
    if target <= parse_version(current):
        print(
            f"bump: {args.version} is not newer than the current {current}",
            file=sys.stderr,
        )
        return 2

    PYPROJECT.write_text(
        bump_pyproject(pyproject_text, args.version), encoding="utf-8", newline="\n"
    )
    PACKAGE_INIT.write_text(
        bump_package(PACKAGE_INIT.read_text(encoding="utf-8"), args.version),
        encoding="utf-8",
        newline="\n",
    )
    CHANGELOG.write_text(
        bump_changelog(CHANGELOG.read_text(encoding="utf-8"), args.version, args.date),
        encoding="utf-8",
        newline="\n",
    )
    for path, italian in ((RELEASE_HISTORY, False), (RELEASE_HISTORY_IT, True)):
        if not path.exists():
            continue
        path.write_text(
            bump_release_history(path.read_text(encoding="utf-8"), args.version, italian=italian),
            encoding="utf-8",
            newline="\n",
        )
    print(f"bump: {current} -> {args.version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
