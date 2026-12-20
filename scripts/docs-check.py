#!/usr/bin/env python3
"""Documentation alignment gate: the pages must describe the code as it is.

A stale README, a nav entry pointing at a renamed page or a promise the catalog no
longer keeps is a defect, not a chore. This script makes the obligation mechanical
and runs inside the ``docs`` step of :mod:`run_steps`, so every session — local and
CI — pays the same price for drift.

What it verifies:

* **nav** — every English page under ``docs/`` appears in ``mkdocs.yml``, every nav
  entry exists on disk, and every ``*.it.md`` translation has the English page it
  translates;
* **links** — every relative link and image in every tracked Markdown file resolves
  (external URLs are not fetched: the gate is offline and deterministic);
* **references** — a configuration key named in prose exists in the schema, a CLI
  flag exists in the parser, a ``scripts/…`` path exists in the tree, a ``make``
  target exists in the Makefile, and every shipped theme is documented;
* **flags** — the other direction: every flag the parser accepts is named in a page,
  so a switch nobody wrote down cannot ship;
* **README** — the statements that drift silently: the provider count, the badge
  language count, the language table, the built-in-tool defaults and the release
  asset names;
* **home pages** — the catalogue size the site repeats in its prose and in its
  comparison table, in both units, read against the catalog instead of typed by hand;
* **home mirror** — the two home pages cannot fall behind the README: the capture bullet must
  name the Wayland desktop portal (not the retired `mss` fallback) and the page must carry the
  managed local model, its two-GPU recommendation, the CPU-only case and the offline parity
  guarantee, in both languages;
* **built-in defaults** — a page cannot call web search or memory "opt-in" while the
  schema turns it on by default;
* **vision** — a page cannot promise a text-only mode or claim that a model declaring
  ``vision = "no"`` has its frame dropped: vision is required and a model that cannot see is
  a typed refusal;
* **versions** — ``pyproject``, ``coachhud.__version__``, the newest ``CHANGELOG``
  section and the newest row of the release history all agree;
* **settings screens** — the getting-started walk tells the reader how many settings
  screens exist and names them in order, so the count and the labels are read from
  ``SECTION_KEYS`` and the translated ``tab.*`` strings instead of being typed by hand;
* **schema samples** — a page that shows a ``config.toml`` sample states the schema
  version this release writes, compared against the schema module;
* **jobs** — a page may only name a workflow job that its workflow defines, and the pages
  that tell a reader how to read a run must name every ``ci.yml`` job, so a gate added to
  the workflow cannot go missing from the map;
* **gate chain** — a ``make check`` comment in prose names the real chain of
  ``scripts/run_steps.py::ORDER``, in the real order, so a page cannot promise a shorter chain
  than the one CI runs;
* **generated pages** — delegated to ``gen-config-docs.py --check`` and
  ``gen-provider-docs.py --check``, so there is one renderer per page.

Output is ``path:line:reason`` on stdout. Exit codes follow the project convention:
``0`` clean, ``3`` nothing to check, ``1`` at least one mismatch.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
MKDOCS = ROOT / "mkdocs.yml"

EXIT_CLEAN = 0
EXIT_PROBLEM = 1
EXIT_NOTHING = 3

#: Targets a link may carry and still be checked: only local paths are resolved.
EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "tel:", "ftp://")

#: Markdown that legitimately points at something that is not a repository file.
SKIP_LINK_PREFIXES = ("{", "<", "#")

LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*([^)\s]+)")
REF_DEF_RE = re.compile(r"^\[[^\]]+\]:\s*(\S+)")
BACKTICK_RE = re.compile(r"`([^`\n]+)`")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
SCRIPT_PATH_RE = re.compile(r"\bscripts/[A-Za-z0-9_.\-/]+\.(?:py|sh|ps1|txt)\b")
FLAG_RE = re.compile(r"^--[a-z][a-z0-9-]+$")
LOCALE_ROW_RE = re.compile(r"^\|\s*`([a-z]{2}(?:-[A-Za-z0-9]+)?)`\s*\|", re.MULTILINE)

#: Number words the prose may use for the interface-catalogue count, in English and Italian.
#: The stale claim that prompted the check was spelled "Eight interface catalogues".
NUMBER_WORDS: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "uno": 1,
    "due": 2,
    "tre": 3,
    "quattro": 4,
    "cinque": 5,
    "sei": 6,
    "sette": 7,
    "otto": 8,
    "nove": 9,
    "dieci": 10,
    "undici": 11,
    "dodici": 12,
    "tredici": 13,
    "quattordici": 14,
    "quindici": 15,
    "sedici": 16,
    "diciassette": 17,
    "diciotto": 18,
    "diciannove": 19,
    "venti": 20,
}


def _claim_number(token: str) -> int | None:
    """Return the integer a count claim spells, or None for an unknown word."""
    lowered = token.lower()
    if lowered.isdigit():
        return int(lowered)
    return NUMBER_WORDS.get(lowered)


#: A backticked token ending with one of these names a file, never a config key.
FILE_SUFFIXES = (
    ".db",
    ".json",
    ".toml",
    ".md",
    ".py",
    ".sh",
    ".ps1",
    ".png",
    ".jpg",
    ".log",
    ".txt",
    ".yml",
    ".yaml",
    ".exe",
    ".gguf",
    ".part",
)

#: Programs whose flags this gate can verify: only the app's own parser is known here.
APP_COMMANDS = {"coachhud", "coachhud.exe"}


@dataclass(frozen=True)
class Problem:
    """One actionable mismatch, rendered as ``path:line:reason``."""

    path: str
    line: int
    reason: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}:{self.reason}"


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _tracked_markdown() -> list[Path]:
    """Return every Markdown file the project tracks, README and CHANGELOG included."""
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z", "*.md"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:  # pragma: no cover - git is always present in this project
        completed = None

    if completed is not None and completed.returncode == 0 and completed.stdout:
        paths = [ROOT / name for name in completed.stdout.split("\0") if name]
        return sorted(path for path in paths if path.is_file())
    return sorted(ROOT.rglob("*.md"))


def _english_pages() -> list[Path]:
    """Pages the site publishes in English: everything under docs/ except translations."""
    pages = [
        path
        for path in DOCS.rglob("*.md")
        if not path.name.endswith(".it.md") and "assets" not in path.parts
    ]
    return sorted(pages)


def _translation_pages() -> list[Path]:
    return sorted(DOCS.rglob("*.it.md"))


def _nav_entries() -> tuple[list[str], list[Problem]]:
    """Return the nav paths, flattened, plus a problem per malformed entry."""
    try:
        import yaml
    except ImportError:  # pragma: no cover - PyYAML ships with mkdocs
        return [], [Problem("mkdocs.yml", 0, "PyYAML is missing: install the dev extra")]

    data = yaml.safe_load(MKDOCS.read_text(encoding="utf-8")) or {}
    nav = data.get("nav") or []
    entries: list[str] = []
    problems: list[Problem] = []

    def walk(node: object) -> None:
        if isinstance(node, str):
            entries.append(node)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)

    walk(nav)
    if not entries:
        problems.append(Problem("mkdocs.yml", 0, "no nav entries found"))
    return entries, problems


def check_nav() -> list[Problem]:
    """Every shipped page is in the nav, every nav entry exists, every IT page has its EN one."""
    problems: list[Problem] = []
    entries, problems = _nav_entries()
    listed = {entry.strip() for entry in entries}

    for entry in sorted(listed):
        if not (DOCS / entry).is_file():
            problems.append(Problem("mkdocs.yml", 0, f"nav entry does not exist: docs/{entry}"))

    for page in _english_pages():
        relative = page.relative_to(DOCS).as_posix()
        if relative not in listed:
            problems.append(Problem(_relative(page), 1, "page is not in the mkdocs nav"))

    for page in _translation_pages():
        source = page.with_name(page.name[: -len(".it.md")] + ".md")
        if not source.is_file():
            problems.append(Problem(_relative(page), 1, "translation has no English page"))
    return problems


def _is_local_target(target: str) -> bool:
    if not target or target.startswith(EXTERNAL_PREFIXES):
        return False
    return not target.startswith(SKIP_LINK_PREFIXES)


def check_links() -> list[Problem]:
    """Every relative link and image in every tracked Markdown file resolves."""
    problems: list[Problem] = []
    for page in _tracked_markdown():
        text = page.read_text(encoding="utf-8", errors="replace")
        in_fence = False
        for number, line in enumerate(text.splitlines(), start=1):
            if FENCE_RE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            targets = [match.group(1) for match in LINK_RE.finditer(line)]
            definition = REF_DEF_RE.match(line)
            if definition:
                targets.append(definition.group(1))
            for raw in targets:
                target = raw.strip()
                if not _is_local_target(target):
                    continue
                path_part = target.split("#", 1)[0].split("?", 1)[0]
                if not path_part:
                    continue
                if path_part.startswith("/"):
                    resolved = DOCS / path_part.lstrip("/")
                else:
                    resolved = page.parent / path_part
                if not resolved.exists():
                    problems.append(
                        Problem(_relative(page), number, f"link does not resolve: {target}")
                    )
    return problems


def _config_paths() -> set[str]:
    """Every dotted configuration path the schema knows, one entry per field.

    A nested table (``coach.learning``) contributes its sub-keys as well, so a page that
    documents ``coach.learning.enabled`` is checked against the schema like any other key.
    """
    from coachhud.config.schema import PROFILE_FIELDS, SECTIONS, TOP_LEVEL_KEYS

    def add(fields, prefix: str) -> None:
        for field in fields:
            paths.add(f"{prefix}{field.name}")
            if field.kind == "table" and field.fields:
                add(field.fields, f"{prefix}{field.name}.")

    paths: set[str] = set(TOP_LEVEL_KEYS)
    for section in SECTIONS:
        add(section.fields, f"{section.name}.")
    for field in PROFILE_FIELDS:
        paths.add(f"profiles.{field.name}")
        if field.kind == "table" and field.fields:
            add(field.fields, f"profiles.{field.name}.")
    return paths


def _catalog_keys() -> set[str]:
    """Every interface string key, so a page may quote a catalogue key without a false hit.

    ``mcp.saved`` starts with a real configuration section and is not one: the prose that
    documents the interface vocabulary names catalogue keys, and the two namespaces overlap.
    """
    from coachhud.i18n import load_catalog

    return set(load_catalog("en"))


def _capability_ids() -> set[str]:
    """Every capability id from the QA inventory, so a page may quote one.

    ``delivery.overlay_anchoring`` starts with a real configuration section and is not a
    setting: the inventory in ``tests/qa/capabilities.yaml`` is the vocabulary the report
    and the changelog quote, and it is one more namespace overlapping the settings.
    """
    import yaml

    inventory = ROOT / "tests" / "qa" / "capabilities.yaml"
    if not inventory.is_file():
        return set()
    payload = yaml.safe_load(inventory.read_text(encoding="utf-8")) or []
    if not isinstance(payload, list):
        return set()
    return {
        str(entry["id"]).strip() for entry in payload if isinstance(entry, dict) and entry.get("id")
    }


def _cli_flags() -> set[str]:
    from coachhud.cli import build_parser

    flags: set[str] = {"--help", "-h"}
    # argparse keeps every accepted option string on the actions it built
    for action in build_parser()._actions:
        flags.update(option for option in action.option_strings if option.startswith("-"))
    return flags


def _code_reference(token: str) -> bool:
    """True when ``token`` is a module path plus an attribute, not a configuration key.

    ``capture.grabbers.DEFAULT_MAX_WIDTH`` starts with a real section name and is a
    constant: the first segments name a module that exists inside the package.
    """
    parts = [part for part in token.split(".") if part]
    for end in range(2, len(parts)):
        module = ROOT / "coachhud" / Path(*parts[:end])
        if module.with_suffix(".py").is_file() or module.is_dir():
            return True
    return False


def _documented_config_keys(text: str) -> list[tuple[int, str]]:
    """Backticked dotted tokens that start with a real section, with their line numbers.

    An assignment (``app.language=it``) names its key before the ``=``; a wildcard
    (``search.*``) and a placeholder (``profiles.<name>.game``) are trimmed to the
    part that can be checked against the schema.
    """
    found: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in BACKTICK_RE.finditer(line):
            token = match.group(1).strip()
            # A backticked assignment may put spaces around the ``=``: trim it before the
            # whitespace check so ``delivery.tts_engine = provider`` is still checked.
            if "=" in token:
                token = token.split("=", 1)[0].strip()
            if " " in token or "." not in token:
                continue
            if token.lower().endswith(FILE_SUFFIXES):
                continue
            if _code_reference(token):
                continue
            found.append((number, token))
    return found


def _config_key_exists(token: str, paths: set[str]) -> bool:
    """True when ``token`` (possibly a wildcard or a placeholder) names a real key.

    Three shapes are legitimate in prose: the exact key, a family prefix
    (``delivery.toast_*`` or ``search.*``), and a key with a dynamic segment in the
    middle (``profiles.<name>.game``, ``tts.voices.de-DE``).
    """
    wildcard = "*" in token
    candidate = token.replace("*", "").rstrip(".")
    if not candidate:
        return False
    stripped = ".".join(part for part in candidate.split(".") if not part.startswith("<"))
    for path in paths:
        if candidate == path or candidate.startswith(path + "."):
            return True
        if stripped and (stripped == path or stripped.startswith(path + ".")):
            return True
        if path.startswith(candidate + "."):
            return True
        if wildcard and stripped and path.startswith(stripped):
            return True
    return False


def _current_text(page: Path) -> str:
    """The part of a page that promises something about the code as it is today.

    The CHANGELOG is an archive: an old section naming a key that a later release
    renamed is history, not drift. Only its unreleased and newest released sections
    are held to the current schema.
    """
    text = page.read_text(encoding="utf-8", errors="replace")
    if page.name != "CHANGELOG.md":
        return text
    lines = text.splitlines()
    seen = 0
    for index, line in enumerate(lines):
        if line.startswith("## ["):
            seen += 1
            if seen == 3:
                return "\n".join(lines[:index])
    return text


def _code_snippets(text: str) -> list[tuple[int, str]]:
    """Everything written as code: backticked spans and fenced-block lines."""
    snippets: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            snippets.append((number, line.strip()))
            continue
        for match in BACKTICK_RE.finditer(line):
            snippets.append((number, match.group(1).strip()))
    return snippets


def check_prose_references() -> list[Problem]:
    """A key, flag, script, make target or theme named in code has to exist."""
    problems: list[Problem] = []
    config_paths = _config_paths()
    sections = {path.split(".", 1)[0] for path in config_paths}
    catalog_keys = _catalog_keys()
    capability_ids = _capability_ids()
    cli_flags = _cli_flags()
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    make_targets = set(re.findall(r"^([a-zA-Z][a-zA-Z0-9_-]*):", makefile, re.MULTILINE))
    themes = [path.stem for path in sorted((ROOT / "coachhud" / "themes").glob("*.json"))]

    for page in _tracked_markdown():
        text = _current_text(page)
        relative = _relative(page)

        for number, token in _documented_config_keys(text):
            if token.split(".", 1)[0] not in sections:
                continue
            if token in catalog_keys or token in capability_ids:
                continue
            if not _config_key_exists(token, config_paths):
                problems.append(
                    Problem(relative, number, f"configuration key does not exist: {token}")
                )

        for number, snippet in _code_snippets(text):
            for match in SCRIPT_PATH_RE.finditer(snippet):
                if not (ROOT / match.group(0)).exists():
                    problems.append(
                        Problem(relative, number, f"script does not exist: {match.group(0)}")
                    )

            words = snippet.split()
            if not words:
                continue
            program = words[0].split("/")[-1]
            if program in APP_COMMANDS:
                for word in words[1:]:
                    flag = word.split("=", 1)[0]
                    if FLAG_RE.match(flag) and flag not in cli_flags:
                        problems.append(
                            Problem(relative, number, f"CLI flag does not exist: {flag}")
                        )
            elif program == "make":
                for word in words[1:]:
                    if word.startswith("-"):
                        continue
                    if word not in make_targets:
                        problems.append(
                            Problem(relative, number, f"make target does not exist: {word}")
                        )
                    break

    docs_text = "\n".join(
        page.read_text(encoding="utf-8", errors="replace") for page in _tracked_markdown()
    )
    for theme in themes:
        if theme not in docs_text:
            problems.append(
                Problem("docs/theming/index.md", 1, f"shipped theme undocumented: {theme}")
            )
    return problems


#: Flags the parser must offer but no page has to name: they are the parser's own output.
UNDOCUMENTED_FLAGS_ALLOWED = frozenset({"--help", "-h"})


def check_cli_flags() -> list[Problem]:
    """Every flag the parser accepts is named in a page, not only the ones prose happens to use.

    ``references`` already fails a flag a page *invents*. The other direction is the one a
    reader feels: a switch the parser accepts and no page mentions is invisible, so a
    recovery path like ``--safe-mode`` exists in the product and nowhere in the manual.
    """
    problems: list[Problem] = []
    flags = _cli_flags()
    docs_text = "\n".join(_current_text(page) for page in _tracked_markdown())
    for flag in sorted(flags - UNDOCUMENTED_FLAGS_ALLOWED):
        if flag not in docs_text:
            problems.append(Problem("docs/getting-started.md", 1, f"CLI flag undocumented: {flag}"))
    return problems


def _theme_files() -> list[str]:
    return sorted(path.name for path in (ROOT / "coachhud" / "themes").glob("*.json"))


def _release_history_versions() -> list[str]:
    text = (DOCS / "release-history.md").read_text(encoding="utf-8", errors="replace")
    return re.findall(r"releases/tag/v(\d+\.\d+\.\d+)", text)


def check_versions() -> list[Problem]:
    """pyproject, the package, the CHANGELOG and the release history name the same version."""
    problems: list[Problem] = []
    with (ROOT / "pyproject.toml").open("rb") as handle:
        pyproject_version = tomllib.load(handle)["project"]["version"]

    sys.path.insert(0, str(ROOT))
    import coachhud

    package_version = coachhud.__version__
    if pyproject_version != package_version:
        problems.append(
            Problem(
                "pyproject.toml",
                7,
                f"version {pyproject_version} != coachhud.__version__ {package_version}",
            )
        )

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8", errors="replace")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    if not released:
        problems.append(Problem("CHANGELOG.md", 1, "no released section"))
    elif released[0] != package_version:
        problems.append(
            Problem("CHANGELOG.md", 1, f"newest entry {released[0]} != {package_version}")
        )

    for name in ("release-history.md", "release-history.it.md"):
        page = DOCS / name
        if not page.is_file():
            problems.append(Problem(_relative(page), 1, "release history page is missing"))
            continue
        versions = (
            _release_history_versions()
            if name.endswith("release-history.md")
            else re.findall(
                r"releases/tag/v(\d+\.\d+\.\d+)", page.read_text(encoding="utf-8", errors="replace")
            )
        )
        if package_version not in versions:
            problems.append(
                Problem(_relative(page), 1, f"no row for the current version {package_version}")
            )
    return problems


def check_release_notes() -> list[Problem]:
    """The newest CHANGELOG section describes the release, because it becomes its page.

    ``scripts/release-notes.py`` renders the GitHub release body from that section, so a
    section that still carries the bump placeholder — or lists nothing — publishes a release
    that says nothing at all.
    """
    problems: list[Problem] = []
    changelog = ROOT / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8", errors="replace")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", text, flags=re.MULTILINE)
    if not released:
        return [Problem("CHANGELOG.md", 1, "no released section to describe")]

    sys.path.insert(0, str(ROOT / "scripts"))
    from importlib import import_module

    release_notes = import_module("release-notes")

    newest = released[0]
    body = release_notes.body_for(text, newest)
    if not body:
        return [Problem("CHANGELOG.md", 1, f"the {newest} section is empty")]
    reason = release_notes.placeholder(body)
    if reason is not None:
        problems.append(
            Problem(
                "CHANGELOG.md",
                1,
                f"the {newest} section still says {reason!r}: describe the release before "
                "tagging, the release page is generated from it",
            )
        )
    elif release_notes.entries(body) == 0:
        problems.append(Problem("CHANGELOG.md", 1, f"the {newest} section lists no changes"))
    return problems


def check_home_counts() -> list[Problem]:
    """The home pages repeat the catalogue size, so they are read against it.

    ``README.md`` was checked from the day the gate existed; the two home pages typed the
    same number by hand and had been claiming 44 providers over a catalog of 45 for two
    releases, because nothing read them. The count is a claim about the product, so every
    page that makes it is compared with the catalog it describes.
    """
    sys.path.insert(0, str(ROOT))
    from coachhud.catalog import load_catalog

    catalog_size = len(load_catalog())
    problems: list[Problem] = []
    for name in ("docs/index.md", "docs/index.it.md"):
        page = ROOT / name
        if not page.exists():
            problems.append(Problem(name, 1, "the home page is missing"))
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r"\b(\d+)\s+providers?\b", text):
            if int(match.group(1)) == catalog_size:
                continue
            number = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    name,
                    number,
                    f"claims {match.group(1)} providers, catalog has {catalog_size}",
                )
            )
    # The interface catalogue count drifted the same way: README and both home pages still
    # said "Eight interface catalogues" after the CJK, Thai, Polish and Turkish catalogues
    # shipped. Read it from the package, never from a list in the gate.
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    shipped = len([code for code in available_languages() if code != PSEUDO_LOCALE])
    words = "|".join(NUMBER_WORDS)
    for name, pattern in (
        ("README.md", rf"\b(\d+|{words})\s+interface\s+catalogues\b"),
        ("docs/index.md", rf"\b(\d+|{words})\s+interface\s+catalogues\b"),
        ("docs/index.it.md", rf"\b(\d+|{words})\s+cataloghi\s+d'interfaccia\b"),
    ):
        page = ROOT / name
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            claimed = _claim_number(match.group(1))
            if claimed is None or claimed == shipped:
                continue
            number = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    name,
                    number,
                    f"claims {match.group(1)} interface catalogues, {shipped} ship",
                )
            )
    # Getting started spells the same count in the other unit ("44 catalog entries" /
    # "44 voci di catalogo") and typed it by hand for two releases after the catalog grew.
    for name, unit in (
        ("docs/getting-started.md", "entries"),
        ("docs/getting-started.it.md", "voci"),
    ):
        page = ROOT / name
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        pattern = (
            r"\b(\d+)\s+catalog\s+entries\b"
            if unit == "entries"
            else r"\b(\d+)\s+voci\s+di\s+catalogo\b"
        )
        for match in re.finditer(pattern, text):
            if int(match.group(1)) == catalog_size:
                continue
            number = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    name,
                    number,
                    f"claims {match.group(1)} catalog entries, catalog has {catalog_size}",
                )
            )
    return problems


#: Capture claims the home pages used to repeat after the README moved on: `mss` is the X11
#: backend and the fallback is the Wayland portal, never `mss` as a missing-library fallback.
STALE_CAPTURE_CLAIMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("docs/index.md", re.compile(r"`mss`\s+as\s+the\s+fallback", re.IGNORECASE)),
    ("docs/index.it.md", re.compile(r"`mss`\s+come\s+ripiego", re.IGNORECASE)),
)

#: What a home page must carry now that the README documents the bundled model: the Wayland
#: portal capture path, the managed local model, the GPU policy and offline parity.
HOME_MIRROR_CLAIMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "docs/index.md",
        (
            r"Wayland",
            r"portal",
            r"llama-(?:server|cpp)",
            r"Two GPUs are recommended",
            r"CPU-only",
            r"Offline parity",
        ),
    ),
    (
        "docs/index.it.md",
        (
            r"Wayland",
            r"portale",
            r"llama-(?:server|cpp)",
            r"Due GPU sono consigliate",
            r"solo CPU",
            r"Parità offline",
        ),
    ),
)


def check_home_mirror() -> list[Problem]:
    """The home pages must mirror the README on capture and the bundled local model.

    The capture bullet and the local-model section were updated in ``README.md`` and left
    stale on both home pages: ``mss`` was still called the missing-library fallback and the
    bundled provider, the GPU policy and offline parity were absent. Those are product
    claims, so a gate reads them back instead of trusting the next editor.
    """
    problems: list[Problem] = []
    for name, pattern in STALE_CAPTURE_CLAIMS:
        page = ROOT / name
        if not page.exists():
            problems.append(Problem(name, 1, "the home page is missing"))
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            line = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    name,
                    line,
                    f"says {match.group(0)!r}; the capture fallback is the Wayland desktop portal",
                )
            )
    for name, patterns in HOME_MIRROR_CLAIMS:
        page = ROOT / name
        if not page.exists():
            problems.append(Problem(name, 1, "the home page is missing"))
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        for pattern in patterns:
            if re.search(pattern, text, re.IGNORECASE):
                continue
            problems.append(
                Problem(
                    name, 1, f"the home page does not state the {pattern!r} claim the README makes"
                )
            )
    return problems


#: Wording that calls a built-in tool opt-in, which is false while the schema enables it.
#: The home pages called web search and memory "opt-in" after the factory defaults flipped to on.
OPT_IN_PHRASES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("search.enabled", re.compile(r"opt-in\s+web\s+search|ricerca\s+web\s+opzionale", re.I)),
    ("memory.enabled", re.compile(r"opt-in\s+local\s+memory|memoria\s+locale\s+opzionale", re.I)),
    (
        "memory.autocapture",
        re.compile(
            r"`memory\.autocapture`[^.\n]*(?:if\s+you\s+turned\s+it\s+on|se\s+l'hai\s+attivato)",
            re.I,
        ),
    ),
)


def check_builtin_default_claims() -> list[Problem]:
    """The pages cannot call a tool opt-in while the schema turns it on by default."""
    sys.path.insert(0, str(ROOT))
    from coachhud.config.schema import defaults

    settings = defaults()
    problems: list[Problem] = []
    for relative in (
        "README.md",
        "docs/index.md",
        "docs/index.it.md",
        "docs/getting-started.md",
        "docs/getting-started.it.md",
        "docs/troubleshooting.md",
        "docs/troubleshooting.it.md",
    ):
        page = ROOT / relative
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        for key, pattern in OPT_IN_PHRASES:
            section, field = key.split(".")
            if not settings[section][field]:
                continue  # the schema agrees it is off, so the page may say so
            for match in pattern.finditer(text):
                line = text[: match.start()].count("\n") + 1
                problems.append(
                    Problem(
                        relative,
                        line,
                        f"says {match.group(0)!r} while {key} defaults to true",
                    )
                )
    return problems


#: Claims that describe a text-only or frame-dropping fallback the contract forbids. Vision is
#: required in every entry point; ``vision = "no"`` is a typed refusal before the request.
TEXT_ONLY_CLAIMS = (
    re.compile(r"^#{1,6}\s+Text-only requests\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^#{1,6}\s+Richieste solo testo\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"frame is dropped|drops the frame", re.IGNORECASE),
    re.compile(r"frame viene scartato|scarta il frame", re.IGNORECASE),
)


def check_vision_claims() -> list[Problem]:
    """No page may promise a text-only path or a frame drop for a model that cannot see."""
    problems: list[Problem] = []
    for page in _tracked_markdown():
        if page.name == "CHANGELOG.md":
            continue  # the archive quotes the wording of its own release
        text = page.read_text(encoding="utf-8", errors="replace")
        for pattern in TEXT_ONLY_CLAIMS:
            for match in pattern.finditer(text):
                line = text[: match.start()].count("\n") + 1
                problems.append(
                    Problem(
                        _relative(page),
                        line,
                        f"says {match.group(0).strip()!r}; vision is required and a model that "
                        "cannot see is a typed refusal, never a text-only fallback",
                    )
                )
    return problems


def _readme_statements() -> list[Problem]:
    """The README claims that drift silently: counts, table, defaults and assets."""
    problems: list[Problem] = []
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8", errors="replace")

    sys.path.insert(0, str(ROOT))
    from coachhud.catalog import load_catalog
    from coachhud.config.schema import defaults
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    catalog_size = len(load_catalog())
    for match in re.finditer(r"\b(\d+)\s+providers\b", text):
        if int(match.group(1)) != catalog_size:
            number = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    "README.md",
                    number,
                    f"claims {match.group(1)} providers, catalog has {catalog_size}",
                )
            )

    shipped = [code for code in available_languages() if code != PSEUDO_LOCALE]
    badge = re.search(r"interface-(\d+)%20languages", text)
    if badge and int(badge.group(1)) != len(shipped):
        number = text[: badge.start()].count("\n") + 1
        problems.append(
            Problem(
                "README.md", number, f"badge claims {badge.group(1)} languages, {len(shipped)} ship"
            )
        )

    languages = re.search(r"^## Languages\s*$(.*?)^## ", text, flags=re.MULTILINE | re.DOTALL)
    if not languages:
        problems.append(Problem("README.md", 1, "no Languages section"))
    else:
        listed = sorted(set(LOCALE_ROW_RE.findall(languages.group(1))))
        if listed != sorted(shipped):
            problems.append(
                Problem(
                    "README.md",
                    text[: languages.start()].count("\n") + 1,
                    f"language table {listed} != shipped {sorted(shipped)}",
                )
            )

    settings = defaults()
    defaults_rows = [
        ("search.enabled", True, "Web search"),
        ("memory.enabled", True, "Local memory"),
        ("mcp.enabled", False, "MCP"),
    ]
    for key, expected, label in defaults_rows:
        section, field = key.split(".")
        actual = settings[section][field]
        if actual != expected:
            problems.append(
                Problem(
                    "coachhud/config/schema.py",
                    1,
                    f"the README states the {label} default, the schema says {key}={actual}",
                )
            )

    build = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    for asset in ("coachhud-win64.zip", "coachhud-linux-x64.tar.gz", "SHA256SUMS"):
        if asset in text and asset not in build:
            number = text[: text.index(asset)].count("\n") + 1
            problems.append(
                Problem("README.md", number, f"asset not produced by build.yml: {asset}")
            )
    return problems


#: The sentence a walkthrough uses to introduce the settings screens, per docs language.
SETTINGS_SCREEN_SENTENCE_RE = {
    "docs/getting-started.md": re.compile(r"(\d+)\s+settings\s+screens\b"),
    "docs/getting-started.it.md": re.compile(r"(\d+)\s+schermate\s+di\s+impostazioni\b"),
}


def check_settings_screens() -> list[Problem]:
    """The walk names every settings screen, in the order the dialog builds them.

    The count and the labels are a property of ``SECTION_KEYS`` and of the translated
    ``tab.*`` strings, so a page that spells them out by hand is a second source of
    truth that drifts the moment a tab is added. The page states a number and one bold
    label per screen; both are compared here against the code and the catalogues.
    """
    problems: list[Problem] = []
    sys.path.insert(0, str(ROOT))
    from coachhud.i18n import load_catalog
    from coachhud.ui.sections import SECTION_KEYS

    for relative, sentence in SETTINGS_SCREEN_SENTENCE_RE.items():
        page = ROOT / relative
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        match = sentence.search(text)
        if not match:
            problems.append(
                Problem(relative, 1, "no sentence introduces the settings screens any more")
            )
            continue
        line = text[: match.start()].count("\n") + 1
        if int(match.group(1)) != len(SECTION_KEYS):
            problems.append(
                Problem(
                    relative,
                    line,
                    f"claims {match.group(1)} settings screens, the dialog builds "
                    f"{len(SECTION_KEYS)}",
                )
            )

        expected = list(
            load_catalog("it" if relative.endswith(".it.md") else "en").get(f"tab.{key}", "")
            for key in SECTION_KEYS
        )
        # The labels live in the em-dash clause right after the sentence; the other
        # clauses of the same paragraph name buttons, not screens.
        paragraph = text[match.end() :].split("\n\n", 1)[0]
        clauses = paragraph.split("—")
        clause = max(clauses, key=lambda part: part.count("**"))
        found = [label.strip() for label in re.findall(r"\*\*([^*]+)\*\*", clause)]
        if found != expected:
            problems.append(
                Problem(
                    relative,
                    line,
                    f"lists the settings screens as {found}, the dialog builds {expected}",
                )
            )
    return problems


def check_generated() -> list[Problem]:
    """The two generated pages are current: one renderer per page, delegated with --check."""
    problems: list[Problem] = []
    for script, target in (
        ("gen-config-docs.py", "docs/configuration/reference.md"),
        ("gen-provider-docs.py", "docs/providers/index.md"),
    ):
        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / script), "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            problems.append(Problem(target, 1, f"generated page is stale: run scripts/{script}"))
    return problems


#: A sample configuration in prose names the schema version this release writes.
SCHEMA_SAMPLE_RE = re.compile(r"^\s*schema_version\s*=\s*(\d+)\s*$", flags=re.MULTILINE)


def check_schema_samples() -> list[Problem]:
    """A page showing a ``config.toml`` sample states the version the app writes now.

    The shape of the file is sample prose in ``docs/configuration``, and it went three
    schema versions stale while the loader kept migrating what it found — a reader was
    told to expect a file the current release never writes. The value is not taste: it is
    :data:`coachhud.config.schema.SCHEMA_VERSION`, so it is compared, not trusted.
    """
    problems: list[Problem] = []
    sys.path.insert(0, str(ROOT))
    from coachhud.config.schema import SCHEMA_VERSION

    for path in _tracked_markdown():
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in SCHEMA_SAMPLE_RE.finditer(text):
            if int(match.group(1)) == SCHEMA_VERSION:
                continue
            line = text[: match.start()].count("\n") + 1
            problems.append(
                Problem(
                    _relative(path),
                    line,
                    f"the sample says schema_version = {match.group(1)}, this release writes "
                    f"{SCHEMA_VERSION}",
                )
            )
    return problems


WORKFLOWS_DIR = ROOT / ".github" / "workflows"

#: A job id is read at its own indentation under ``jobs:``, never from prose.
WORKFLOW_JOB_RE = re.compile(r"^  ([a-z][a-z0-9_-]*):\s*$")

#: A page quoting a workflow job: the name sits next to the word job or jobs.
JOB_MENTION_RES = (
    re.compile(r"`([a-z0-9-]+)`(?: and `([a-z0-9-]+)`)? jobs?\b"),
    re.compile(r"\bjobs? `([a-z0-9-]+)`(?: and `([a-z0-9-]+)`)?"),
)

#: The page — and its translation — that lists the jobs a run reports, read against the
#: workflow so a job added to `ci.yml` cannot be missing from the map.
JOB_LIST_PAGES = ("docs/qa/index.md", "docs/qa/index.it.md")


def _workflow_jobs() -> dict[str, list[str]]:
    """Return the job ids of every workflow, read from the workflow files themselves."""
    out: dict[str, list[str]] = {}
    for workflow in sorted(WORKFLOWS_DIR.glob("*.y*ml")):
        jobs: list[str] = []
        inside = False
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if line == "jobs:":
                inside = True
                continue
            if inside and line and not line.startswith(" "):
                inside = False
            if inside:
                match = WORKFLOW_JOB_RE.match(line)
                if match:
                    jobs.append(match.group(1))
        out[workflow.relative_to(ROOT).as_posix()] = jobs
    return out


def check_workflow_jobs() -> list[Problem]:
    """A page may only name a job its workflow defines, and the map names every `ci.yml` job.

    The two pages that tell a reader how to read a run are also compared the other way: a job
    the workflow runs but the page forgets is a gate nobody is pointed at.
    """
    problems: list[Problem] = []
    workflows = _workflow_jobs()
    known = {job for jobs in workflows.values() for job in jobs}
    ci_jobs = set(workflows.get(".github/workflows/ci.yml", []))
    if not known:
        return problems

    for path in _tracked_markdown():
        if path.name == "CHANGELOG.md":
            continue  # the archive quotes the workflow of its own day
        text = path.read_text(encoding="utf-8", errors="replace")
        for regex in JOB_MENTION_RES:
            for match in regex.finditer(text):
                for name in match.groups():
                    if name and name not in known:
                        line = text[: match.start()].count("\n") + 1
                        problems.append(
                            Problem(
                                _relative(path),
                                line,
                                f"names the job {name!r}, no workflow defines it",
                            )
                        )

    for relative in JOB_LIST_PAGES:
        page = ROOT / relative
        if not page.exists():
            continue
        text = page.read_text(encoding="utf-8", errors="replace")
        missing = sorted(job for job in ci_jobs if f"`{job}`" not in text)
        if missing:
            problems.append(
                Problem(
                    relative,
                    1,
                    f"the run-reading list omits the ci.yml job(s): {', '.join(missing)}",
                )
            )
    return problems


STAGE_ARROW = "→"


def _stage_order() -> list[str]:
    """Read the authoritative chain from ``scripts/run_steps.py`` instead of typing it."""
    source = ROOT / "scripts" / "run_steps.py"
    if not source.exists():
        return []
    match = re.search(
        r"^ORDER\s*=\s*\[(.*?)\]",
        source.read_text(encoding="utf-8", errors="replace"),
        re.MULTILINE | re.DOTALL,
    )
    if not match:
        return []
    return re.findall(r"\"([a-z][a-z0-9_-]*)\"", match.group(1))


def check_gate_chain() -> list[Problem]:
    """A ``make check`` comment in prose lists the real chain, in the real order.

    The chain lives in :data:`run_steps.ORDER`. A page that promises a shorter or reordered
    chain is describing a gate that does not exist, or hiding one that does.
    """
    problems: list[Problem] = []
    order = _stage_order()
    if not order:
        return [
            Problem("scripts/run_steps.py", 0, "ORDER is missing: cannot verify the gate chain")
        ]
    expected = f" {' → '.join(order)}"
    for path in _tracked_markdown():
        if path.name == "CHANGELOG.md":
            continue  # the archive quotes the chain of its own day
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            if "make check" not in line or "#" not in line:
                continue
            comment = line.split("#", 1)[1].strip()
            if STAGE_ARROW not in comment:
                continue
            if comment != expected.strip():
                problems.append(
                    Problem(
                        _relative(path),
                        number,
                        f"the make check chain is {expected.strip()!r}, not {comment!r}",
                    )
                )
    return problems


CHECKS = {
    "nav": check_nav,
    "links": check_links,
    "references": check_prose_references,
    "flags": check_cli_flags,
    "home": check_home_counts,
    "mirror": check_home_mirror,
    "defaults": check_builtin_default_claims,
    "vision": check_vision_claims,
    "readme": _readme_statements,
    "versions": check_versions,
    "notes": check_release_notes,
    "screens": check_settings_screens,
    "schema": check_schema_samples,
    "jobs": check_workflow_jobs,
    "chain": check_gate_chain,
    "generated": check_generated,
}


def main(argv: list[str] | None = None) -> int:
    """Run every check and return the exit code the gates expect."""
    parser = argparse.ArgumentParser(description="CoachHUD documentation alignment gate")
    parser.add_argument(
        "--check", action="store_true", help="the default: report and fail on drift"
    )
    parser.add_argument("--only", choices=sorted(CHECKS), help="run a single check")
    args = parser.parse_args(argv)

    pages = _tracked_markdown()
    if not pages:
        print("docs-check: no tracked Markdown to check", file=sys.stderr)
        return EXIT_NOTHING

    selected = [args.only] if args.only else list(CHECKS)
    problems: list[Problem] = []
    for name in selected:
        problems.extend(CHECKS[name]())

    for problem in problems:
        print(problem)
    print(f"docs-check: {len(pages)} page(s), {len(selected)} check(s), {len(problems)} problem(s)")
    return EXIT_PROBLEM if problems else EXIT_CLEAN


if __name__ == "__main__":
    raise SystemExit(main())
