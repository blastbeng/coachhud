#!/usr/bin/env python3
"""Render a release body from the CHANGELOG section of one version.

The release page used to be published with ``generate_release_notes: true``, which on a
repository without pull requests produces nothing but a compare link: every release said
"Full Changelog" and not one word about what changed. The body now comes from the CHANGELOG
section that was reviewed in the same commit as the tag, followed by the compare link, so a
release always describes its additions and fixes.

``scripts/run_steps.py`` does not call this; the publish job in ``build.yml`` does, and
``scripts/docs-check.py`` refuses a newest section that is still the bump placeholder.

    scripts/release-notes.py 1.15.0
    scripts/release-notes.py v1.15.0 --out notes.md
    scripts/release-notes.py 1.15.0 --check

Exit codes: ``0`` rendered (or ``--check`` clean), ``1`` an error — a missing section, or a
section that says nothing, which is exactly the release page this exists to prevent.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
DEPS = ROOT / "scripts" / "system-deps.txt"
REPO_URL = "https://github.com/blastbeng/coachhud"
EXIT_OK = 0
EXIT_ERROR = 1

#: What ``scripts/bump.py`` writes when the Unreleased section was empty, and the older
#: phrasing it used before this script existed. Both mean "this tag would publish nothing".
PLACEHOLDERS = (
    "TODO: describe this release",
    "No user-facing changes.",
)

VERSION = re.compile(r"^\d+\.\d+\.\d+$")
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\S+))?\s*$")


def normalise(version: str) -> str:
    """Return ``1.2.3`` from a tag or a bare version, or fail with a clear message."""
    bare = version[1:] if version.startswith("v") else version
    if not VERSION.fullmatch(bare):
        raise ValueError(f"{version!r} is not a release version (expected vX.Y.Z)")
    return bare


def sections(text: str) -> list[tuple[str, list[str]]]:
    """Return every ``## [version]`` section as ``(version, body lines)``, newest first."""
    lines = text.splitlines()
    found: list[tuple[str, list[str]]] = []
    current: str | None = None
    body: list[str] = []
    for line in lines:
        heading = HEADING.match(line)
        if heading is not None:
            if current is not None:
                found.append((current, body))
            current = heading.group("version")
            body = []
            continue
        if current is not None:
            if line.startswith("## "):
                # A section that is not a version (Unreleased is one; anything else is not
                # expected) still ends the previous one.
                found.append((current, body))
                current = None
                body = []
                continue
            body.append(line)
    if current is not None:
        found.append((current, body))
    return [(version, _trim(body)) for version, body in found]


def _trim(lines: list[str]) -> list[str]:
    """Drop the blank lines a section starts and ends with."""
    body = list(lines)
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()
    return body


def body_for(text: str, version: str) -> list[str] | None:
    """Return the CHANGELOG body of ``version``, or None when the section does not exist."""
    for name, body in sections(text):
        if name == version:
            return body
    return None


def previous_version(text: str, version: str) -> str | None:
    """Return the release before ``version`` in the file, for the compare link."""
    names = [name for name, _ in sections(text) if VERSION.fullmatch(name)]
    if version not in names:
        return None
    index = names.index(version)
    return names[index + 1] if index + 1 < len(names) else None


def placeholder(body: list[str]) -> str | None:
    """Return the placeholder that would make this release say nothing, or None.

    Only a bullet that *is* the marker counts. A section may legitimately talk about the
    placeholder — this script's own entry did, and a substring search over the whole body
    then refused the very release that explains it.
    """
    for line in body:
        text = line.strip()
        for prefix in ("- ", "* "):
            if text.startswith(prefix):
                text = text[len(prefix) :].strip()
                break
        for marker in PLACEHOLDERS:
            if text.startswith(marker):
                return marker
    return None


def entries(body: list[str]) -> int:
    """Count the description bullets, which is what a reader skims first."""
    return sum(1 for line in body if line.lstrip().startswith(("- ", "* ")))


def locale_coverage() -> str:
    """Return the exact per-locale coverage line every release page owes its reader.

    The brief asks the release notes to state it, and a hand-written sentence drifts the moment a
    catalogue lands: this reads the catalogs themselves, so a release cannot claim a language it
    does not ship or hide one it does. The tiers come from ``coachhud.i18n`` and nowhere else.
    """
    if str(ROOT) not in sys.path:  # a checkout run without an editable install
        sys.path.insert(0, str(ROOT))
    from coachhud.i18n import (
        PSEUDO_LOCALE,
        TIER_1,
        TIER_2,
        TIER_3,
        available_languages,
        coverage,
    )

    shipped = [code for code in available_languages() if code != PSEUDO_LOCALE]
    measured = ", ".join(f"`{code}` {coverage(code).ratio * 100:.0f}%" for code in shipped)
    pending = [code for code in (*TIER_1, *TIER_2, *TIER_3) if code not in shipped]
    line = f"**Language coverage**: {measured}"
    if pending:
        gaps = ", ".join(f"`{code}`" for code in pending)
        line += f". Not shipped yet: {gaps}"
    return line + ".\n"


def runtime_libraries(manifest: Path | None = None) -> tuple[str, ...]:
    """Return the packages a packaged Linux build loads at runtime, from the one manifest.

    The brief asks the release notes to state the runtime system libraries, and the manifest
    is where those packages are already named: the Qt runtime, X11 and Wayland headings are
    what the GUI and the capture backends link against, while the gates section (Xvfb,
    x11-utils) and the optional group are test and convenience tools a user never needs.
    Reading the manifest instead of keeping a second list is what stops the two drifting.
    """
    path = manifest or DEPS
    if not path.is_file():
        return ()
    packages: list[str] = []
    runtime = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# ---"):
            heading = line.lstrip("#- ").strip().lower()
            runtime = not any(word in heading for word in ("gate", "test", "optional"))
            continue
        if line.startswith("#"):
            if "group:" in line and "optional" in line:
                runtime = False
            continue
        if runtime:
            name = line.split("#", 1)[0].strip()
            if name:
                packages.append(name)
    return tuple(packages)


def runtime_line(manifest: Path | None = None) -> str:
    """Return the release-note line naming the Linux runtime libraries, or '' when none."""
    packages = runtime_libraries(manifest)
    if not packages:
        return ""
    listed = ", ".join(f"`{name}`" for name in packages)
    return (
        f"**Linux runtime libraries**: {listed} — the Qt, X11 and Wayland libraries the packaged\n"
        "build loads at runtime. `make deps` installs them once and "
        "`docs/development/system-dependencies.md` lists the Fedora and Arch equivalents.\n"
    )


def render(text: str, version: str) -> str:
    """Return the release body for ``version``: the CHANGELOG section plus its compare link."""
    body = body_for(text, version)
    if body is None:
        raise ValueError(f"CHANGELOG.md has no section for {version}")
    reason = placeholder(body)
    if reason is not None:
        raise ValueError(
            f"the {version} section still says {reason!r}: a release must describe what changed"
        )
    if entries(body) == 0:
        raise ValueError(f"the {version} section lists no changes")
    previous = previous_version(text, version)
    compare = (
        f"**Full Changelog**: {REPO_URL}/compare/v{previous}...v{version}"
        if previous
        else f"**Release**: {REPO_URL}/releases/tag/v{version}"
    )
    runtime = runtime_line()
    tail = [runtime] if runtime else []
    return "\n".join([*body, "", "---", "", *tail, locale_coverage(), compare]) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Print (or write) the release body and return the exit code the gates expect."""
    parser = argparse.ArgumentParser(description="Render a release body from the CHANGELOG")
    parser.add_argument("version", help="the version or tag, v1.2.3 or 1.2.3")
    parser.add_argument("--out", type=Path, help="write the body here instead of stdout")
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate only: 0 when the section describes the release, 1 when it does not",
    )
    parser.add_argument("--changelog", type=Path, default=CHANGELOG, help="the file to read")
    args = parser.parse_args(argv)

    try:
        version = normalise(args.version)
    except ValueError as error:
        print(f"release-notes: {error}", file=sys.stderr)
        return EXIT_ERROR

    if not args.changelog.is_file():
        print(f"release-notes: no CHANGELOG at {args.changelog}", file=sys.stderr)
        return EXIT_ERROR

    text = args.changelog.read_text(encoding="utf-8")
    try:
        body = render(text, version)
    except ValueError as error:
        print(f"release-notes: {error}", file=sys.stderr)
        return EXIT_ERROR

    if args.check:
        print(
            f"release-notes: {version} describes {entries(body_for(text, version) or [])} change(s)"
        )
        return EXIT_OK

    if args.out is not None:
        args.out.write_text(body, encoding="utf-8")
        print(f"release-notes: {version} -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(body)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
