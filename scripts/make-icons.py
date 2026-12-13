#!/usr/bin/env python3
"""Render the application icons from the shipped theme tokens.

The PNG is the Linux icon and the source of the Windows ``.ico``; every colour
comes from ``coachhud/themes/visual-studio-dark.json``, so the icon follows the
default theme instead of carrying its own palette. The two files are committed —
PyInstaller and the desktop entry read them from ``packaging/icons`` — so run
this script after a token change and commit the result:

    .venv/bin/python scripts/make-icons.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from coachhud.theme import DEFAULT_THEME_ID, THEMES_DIR, Theme, load_theme

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "packaging" / "icons"
PNG = ICONS / "coachhud.png"
ICO = ICONS / "coachhud.ico"

SIZE = 256
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
SUPERSAMPLE = 4


def _rgba(value: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """Turn a ``#RRGGBB`` or ``#RRGGBBAA`` token into a Pillow colour."""
    digits = value.lstrip("#")
    red, green, blue = (int(digits[index : index + 2], 16) for index in (0, 2, 4))
    if len(digits) == 8:
        alpha = round(alpha * int(digits[6:8], 16) / 255)
    return red, green, blue, alpha


def render(theme: Theme) -> Image.Image:
    """Draw the icon at ``SIZE``: a rounded tile with a scope ring and a lens."""
    scale = SUPERSAMPLE
    canvas = SIZE * scale
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def px(value: float) -> float:
        return value * scale

    radius = px(56)
    draw.rounded_rectangle(
        (px(8), px(8), canvas - px(8), canvas - px(8)),
        radius=radius,
        fill=_rgba(theme.color("elevated")),
        outline=_rgba(theme.color("border")),
        width=round(px(4)),
    )

    ring = (px(52), px(52), canvas - px(52), canvas - px(52))
    stroke = round(px(13))
    # Two arcs leave a gap above and below: the ring of a reticle, not a circle.
    draw.arc(ring, start=25, end=155, fill=_rgba(theme.color("accent")), width=stroke)
    draw.arc(ring, start=205, end=335, fill=_rgba(theme.color("accent")), width=stroke)

    centre = canvas / 2
    draw.ellipse(
        (centre - px(26), centre - px(26), centre + px(26), centre + px(26)),
        fill=_rgba(theme.color("accent")),
    )
    draw.ellipse(
        (centre - px(10), centre - px(10), centre + px(10), centre + px(10)),
        fill=_rgba(theme.color("elevated")),
    )

    for x in (px(70), canvas - px(70)):
        draw.line(
            (x, centre - px(7), x, centre + px(7)),
            fill=_rgba(theme.color("text_muted")),
            width=round(px(7)),
        )

    return image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def write(theme: Theme) -> tuple[Path, Path]:
    """Write the committed PNG and the multi-size Windows icon."""
    ICONS.mkdir(parents=True, exist_ok=True)
    image = render(theme)
    image.save(PNG, optimize=True)
    image.save(ICO, sizes=[(size, size) for size in ICO_SIZES])
    return PNG, ICO


def main() -> int:
    theme = load_theme(DEFAULT_THEME_ID, directory=THEMES_DIR)
    png, ico = write(theme)
    print(f"theme: {theme.id}")
    for path in (png, ico):
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
