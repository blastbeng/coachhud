"""The documentation screenshots are the renderer's, and each names a screen that exists.

The brief keeps the curated images in ``docs/assets/screenshots`` and forbids a second rendering
module, so the settings pages come from ``scripts/visual-check.py --screenshots``. Two ways that
arrangement rots silently, and both are asserted here: a name in the map that no longer matches a
settings section (the render would print a warning and write nothing), and an image the map writes
that no page links (a gallery nobody reads, with the page still showing the retired one).
"""

from __future__ import annotations

from pathlib import Path

from coachhud.ui.sections import SECTION_KEYS
from coachhud.visual import gate

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "assets" / "screenshots"


def test_every_rendered_screenshot_names_a_settings_section() -> None:
    """A section key that no longer exists would render a warning instead of an image."""
    unknown = {
        name: section
        for name, section in gate.DOC_SCREENSHOTS.items()
        if section not in SECTION_KEYS
    }
    assert not unknown, f"the settings dialog has no such section: {unknown}"


def test_the_app_window_screenshot_is_not_a_settings_section() -> None:
    """The daily window belongs to the renderer's other path, not to the settings map."""
    assert gate.APP_WINDOW_SCREENSHOT not in gate.DOC_SCREENSHOTS


def test_every_rendered_screenshot_is_shipped_and_linked() -> None:
    """An image the renderer writes but no page shows is a stale page with extra bytes."""
    pages = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]
    texts = {page: page.read_text(encoding="utf-8") for page in pages if page.is_file()}
    rendered = (*gate.DOC_SCREENSHOTS, gate.APP_WINDOW_SCREENSHOT)
    for name in rendered:
        image = SCREENSHOTS / f"{name}.png"
        assert image.is_file(), f"{image.relative_to(ROOT)} is not shipped"
        linked = [page for page, text in texts.items() if image.name in text]
        assert linked, f"no page links {image.name}: it would never be seen"
