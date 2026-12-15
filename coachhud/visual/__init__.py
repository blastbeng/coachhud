"""The visual gate, inside the package so the frozen binary renders the same surfaces.

One renderer, two front doors: ``scripts/visual-check.py`` from a checkout and
``coachhud --visual-check`` from the packaged build. Both call :func:`coachhud.visual.gate.main`,
so there is no second implementation to drift, and the PNGs, the baselines and the tofu check
are the same code path whichever binary produced them.

The renderer is not imported by the window: it pulls the sample content and Qt when it runs,
and nothing the player does needs it. Read the paths from :mod:`coachhud.visual.gate` itself,
which is where ``--out`` rebinds them; a copy here would go stale after the first run.
"""

from __future__ import annotations

from coachhud.visual.gate import main as main
from coachhud.visual.gate import repository_root as repository_root

__all__ = ["main", "repository_root"]
