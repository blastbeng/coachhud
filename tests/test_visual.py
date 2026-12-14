"""The visual gate itself: it must render every surface and fail on a blank one.

A gate nobody runs is a promise, not a check: this runs ``scripts/visual-check.py`` the way
``make check`` does and asserts the artefacts are real PNG files of a sensible size.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "visual-check.py"
ARTIFACTS = ROOT / "artifacts" / "visual" / "offscreen"
SURFACES = ("main-window", "picker", "panel", "toast")

pytest.importorskip("PySide6")


def test_the_visual_check_renders_every_surface() -> None:
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "visual-check: OK" in completed.stdout

    from PIL import Image, ImageStat

    for name in SURFACES:
        path = ARTIFACTS / f"{name}.png"
        assert path.exists(), name
        with Image.open(path) as image:
            assert image.width >= 200 and image.height >= 80, f"{name}: {image.size}"
            # Byte size is not a blankness test: a flat dark panel compresses to a few
            # hundred bytes on one platform and a few thousand on another. Pixels are.
            spread = ImageStat.Stat(image.convert("L")).stddev[0]
        assert spread > 3.0, f"{name} looks blank (stddev {spread:.1f})"


def test_the_script_asserts_contrast_through_the_theme_tests() -> None:
    # The script does not duplicate the token contrast rules: tests/test_theme.py owns them,
    # and this pins the link so a change in one is noticed in the other.
    theme_tests = (ROOT / "tests" / "test_theme.py").read_text(encoding="utf-8")
    assert "contrast(" in theme_tests
    script = SCRIPT.read_text(encoding="utf-8")
    assert "MIN_STDDEV" in script
    assert "MAX_DIFF" in script


def _visual_module():
    """Load scripts/visual-check.py as a module, without running its main()."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("coachhud_visual_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_surface_clamped_by_a_small_display_is_reported_as_such() -> None:
    module = _visual_module()
    message = module._size_mismatch_message("main-window", (640, 480), (1240, 920), (640, 480))
    assert "the display is only 640x480" in message
    assert "Xvfb" in message
    assert "do not update the baseline" in message
    assert "--update-baseline if intended" not in message


def test_a_genuine_size_change_still_offers_the_baseline_update() -> None:
    module = _visual_module()
    message = module._size_mismatch_message("main-window", (1100, 900), (1240, 920), (1920, 1080))
    assert message.endswith("rerun with --update-baseline if intended")
    assert "display is only" not in message
