#!/usr/bin/env python3
"""Run the visual gate from a checkout; the renderer itself lives in the package.

This file is a shim and nothing else: the surfaces, the checks, the baselines and the tofu
comparison are ``coachhud/visual/gate.py``, which the packaged binary reaches through
``coachhud --visual-check``. Two front doors, one renderer — the project keeps a single place
where contrast, baselines and glyph coverage are decided.

    python scripts/visual-check.py                    # the gate: offscreen, every locale
    python scripts/visual-check.py --display           # level 2, on the running display
    python scripts/visual-check.py --locale de-DE      # one language
    python scripts/visual-check.py --out /tmp/visual   # a different artifact root
    python scripts/visual-check.py --update-baseline   # rewrite the reference images

Exit codes follow the project convention: 0 pass, 1 failure with the reason on stderr.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # a checkout run without an editable install
    sys.path.insert(0, str(ROOT))

from coachhud.visual import main  # noqa: E402  (the path above must come first)

if __name__ == "__main__":
    raise SystemExit(main())
