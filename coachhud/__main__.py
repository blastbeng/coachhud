"""Entry point for ``coachhud`` and ``python -m coachhud``."""

from __future__ import annotations

from coachhud.cli import main

if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())
