"""Overlay geometry: anchors, safe margins, monitor bounds and stacking.

Everything here is pure arithmetic on logical pixels, so the placement rules are
tested without a display. Qt positions windows in logical pixels and scales them
with the monitor's device pixel ratio, so a 24 px margin stays 24 logical pixels
(36 physical pixels on a 150% screen) and the font size is expressed in points.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

ANCHORS: tuple[str, ...] = (
    "top-left",
    "top-right",
    "bottom-left",
    "bottom-right",
    "top-center",
    "bottom-center",
)

CORNERS: tuple[str, ...] = ANCHORS


class PlacementError(ValueError):
    """The requested anchor is not one this build understands."""


@dataclass(frozen=True)
class Rect:
    """A rectangle in logical pixels."""

    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    def to_dict(self) -> dict[str, int]:
        """Return the rectangle in the shape Qt and the tests consume."""
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}


def _check_anchor(anchor: str) -> None:
    if anchor not in ANCHORS:
        raise PlacementError(f"unknown anchor {anchor!r} (allowed: {', '.join(ANCHORS)})")


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def place(
    size: tuple[int, int],
    monitor: Rect,
    anchor: str,
    margin: int = 0,
    offset: tuple[int, int] | None = None,
) -> Rect:
    """Place a ``size`` box on ``monitor`` at ``anchor``, keeping a safe margin.

    ``offset`` is the explicit ``(x, y)`` the user configured; a negative component
    follows the anchor instead. The result always fits inside the monitor.
    """
    _check_anchor(anchor)
    available_width = max(1, monitor.width - 2 * margin)
    available_height = max(1, monitor.height - 2 * margin)
    width = max(1, min(size[0], available_width))
    height = max(1, min(size[1], available_height))

    left = monitor.x + margin
    right = monitor.x + monitor.width - margin - width
    top = monitor.y + margin
    bottom = monitor.y + monitor.height - margin - height
    centre = monitor.x + (monitor.width - width) // 2

    x, y = {
        "top-left": (left, top),
        "top-center": (centre, top),
        "top-right": (right, top),
        "bottom-left": (left, bottom),
        "bottom-center": (centre, bottom),
        "bottom-right": (right, bottom),
    }[anchor]

    if offset is not None:
        offset_x, offset_y = offset
        if offset_x >= 0:
            x = monitor.x + offset_x
        if offset_y >= 0:
            y = monitor.y + offset_y

    x = _clamp(x, monitor.x, monitor.right - width)
    y = _clamp(y, monitor.y, monitor.bottom - height)
    return Rect(x, y, width, height)


def stack_positions(
    sizes: Iterable[tuple[int, int]],
    monitor: Rect,
    corner: str,
    margin: int = 0,
    gap: int = 8,
) -> list[Rect]:
    """Stack one box per size, growing away from ``corner``.

    The newest box sits nearest the corner; older ones move towards the opposite
    edge. Boxes that no longer fit stay off-list, so the caller can drop them.
    """
    _check_anchor(corner)
    placed: list[Rect] = []
    cursor: int | None = None
    from_bottom = corner.startswith("bottom")
    for width, height in sizes:
        anchor_rect = place((width, height), monitor, corner, margin)
        if cursor is None:
            y = anchor_rect.y
        else:
            y = cursor - gap - height if from_bottom else cursor + gap
        if y < monitor.y + margin or y + height > monitor.bottom - margin:
            break
        placed.append(Rect(anchor_rect.x, y, anchor_rect.width, height))
        cursor = y if from_bottom else y + height
    return placed


__all__ = [
    "ANCHORS",
    "CORNERS",
    "PlacementError",
    "Rect",
    "place",
    "stack_positions",
]
