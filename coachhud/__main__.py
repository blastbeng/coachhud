"""Entry point for ``coachhud`` and ``python -m coachhud``.

The full command line (``--ask``, ``--capture``, ``--doctor``, ``--self-test`` and
friends) lands with the first functional milestone; this scaffold only knows
``--version`` and a friendly default so packaging can be smoke-tested.
"""

from __future__ import annotations

import sys

from coachhud import APP_NAME, __version__

USAGE = f"""\
{APP_NAME} {__version__} — a read-only desktop gaming coach.

Usage:
  coachhud --version    print the version and exit

This is the foundations build: the window picker, the provider catalog and the
overlay arrive in the next milestones.
"""


def main(argv: list[str] | None = None) -> int:
    """Run the command line interface and return a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--version"], ["-V"]):
        print(f"{APP_NAME} {__version__}")
        return 0
    if args in (["--help"], ["-h"]):
        print(USAGE, end="")
        return 0
    sys.stdout.write(USAGE)
    return 0


if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())
