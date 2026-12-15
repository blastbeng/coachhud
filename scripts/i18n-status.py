#!/usr/bin/env python3
"""Report translation coverage per locale, and fail when a shipped one is short.

A locale that is offered but 90% translated is worse than one that is not offered: the
gate here is the rule from the brief, applied to the catalogues that exist. Tier 1 has
to be complete, Tier 2 at least 95%, Tier 3 is best effort.

The locales the brief lists but that do not ship yet are printed as PENDING rather than
as failures: they are missing translations, not broken ones, and the release notes have
to state exactly that. The day a catalogue appears, this gate holds it to its tier.

    python scripts/i18n-status.py            # report
    python scripts/i18n-status.py --check    # exit 1 when a shipped locale is short
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coachhud.i18n import (  # noqa: E402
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
    print(f"i18n-status: {len(shipped)} shipped, {len(pending)} pending, {failing} below target")
    if args.check and failing:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
