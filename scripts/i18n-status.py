#!/usr/bin/env python3
"""Report translation coverage per locale, and fail when a shipped one is short.

A locale that is offered but 90% translated is worse than one that is not offered: the
gate here is the rule from the brief, applied to the catalogues that exist. Tier 1 has
to be complete, Tier 2 at least 95%, Tier 3 is best effort.

The locales the brief lists but that do not ship yet are printed as PENDING rather than
as failures: they are missing translations, not broken ones, and the release notes have
to state exactly that. The day a catalogue appears, this gate holds it to its tier.

The other half of the rule is a warning, never a failure: a key that no code asks for is
translated dead weight, so it is listed with its name and the gate stays green. The scan
reads the package with the AST, so it sees literals, f-strings, concatenation and the
plural siblings of a key that is used.

    python scripts/i18n-status.py            # report, plus the unused-key warning
    python scripts/i18n-status.py --check    # exit 1 when a shipped locale is short
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coachhud.i18n import (  # noqa: E402
    DEFAULT_LANGUAGE,
    PSEUDO_LOCALE,
    TIER_1,
    TIER_2,
    TIER_3,
    available_languages,
    coverage,
    load_catalog,
    plural_problems,
    tier_of,
)

TIERS = {1: TIER_1, 2: TIER_2, 3: TIER_3}

#: The sibling suffixes a pluralised key carries. ``mcp.saved_one`` is used the moment
#: ``mcp.saved`` is, because ``tr()`` picks the form from the count.
PLURAL_SUFFIXES = ("_zero", "_one", "_two", "_few", "_many", "_other")

#: Where the scan looks: the package is what shows text, so it is the only authority.
SOURCE_ROOT = ROOT / "coachhud"


def source_strings(root: Path) -> tuple[set[str], set[str]]:
    """Return the string literals and the dynamic prefixes the source can hand to ``tr()``.

    A key reaches the translator in three shapes, and all of them are read here: a plain
    literal (``text("home.answer")``), an f-string (``text(f"tab.{key}")``) and a
    concatenation (``"tab." + key``). The head of the two dynamic shapes becomes a
    prefix, so a key built at runtime is never reported as unused.
    """
    literals: set[str] = set()
    prefixes: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):  # pragma: no cover - a broken file is the lint gate's
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                literals.add(node.value)
            elif isinstance(node, ast.JoinedStr) and node.values:
                head = node.values[0]
                if isinstance(head, ast.Constant) and isinstance(head.value, str):
                    prefixes.add(head.value)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                head = node.left
                if isinstance(head, ast.Constant) and isinstance(head.value, str):
                    prefixes.add(head.value)
    prefixes.discard("")
    return literals, prefixes


def unused_keys(keys: object, literals: set[str], prefixes: set[str]) -> list[str]:
    """Return the keys of a catalog that nothing in the source can ask for."""

    def referenced(key: str) -> bool:
        if key in literals:
            return True
        for suffix in PLURAL_SUFFIXES:
            if key.endswith(suffix) and key[: -len(suffix)] in literals:
                return True
        return any(key.startswith(prefix) for prefix in prefixes)

    return [key for key in keys if not referenced(key)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CoachHUD translation coverage")
    parser.add_argument("--check", action="store_true", help="exit 1 when a locale is short")
    args = parser.parse_args(argv)

    shipped = [code for code in available_languages() if code != PSEUDO_LOCALE]
    shipped.sort(key=lambda code: (tier_of(code), code != "en", code))
    failing = 0
    for code in shipped:
        report = coverage(code)
        # A pluralised string is only shipped when the forms its language needs are there:
        # a Russian catalog with ``key_one`` and nothing else reads "5 сервер" to a player.
        plurals = plural_problems(load_catalog(code), code)
        status = "ok" if report.passes and not plurals else "SHORT"
        print(f"{status:<5} {report.describe()}")
        if not report.passes:
            failing += 1
        for problem in plurals:
            print(f"      missing plural form: {problem}")
            failing += 1

    pending = [code for tier, codes in TIERS.items() for code in codes if code not in shipped]
    if pending:
        print(
            f"PENDING {len(pending)} locale(s) from the brief do not ship yet: {', '.join(pending)}"
        )

    # The unused half of the rule: translated text nobody can see is worse than a missing
    # string, because it is paid for on every review and never noticed. It warns, and the
    # gate stays green — only a short shipped locale is red.
    literals, prefixes = source_strings(SOURCE_ROOT)
    dead = unused_keys(load_catalog(DEFAULT_LANGUAGE), literals, prefixes)
    if dead:
        print(f"warning: {len(dead)} key(s) no code references: {', '.join(dead)}")

    print(f"i18n-status: {len(shipped)} shipped, {len(pending)} pending, {failing} below target")
    if args.check and failing:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
