"""The frame tracker: identity and geometry of what moved, across ticks.

The change signal says *whether* the screen moved. This module says *what* moved, and
whether it is the same thing the previous tick showed. It is deliberately small,
deterministic and pixel-only:

* the frame is reduced to a coarse grid of mean colours;
* a cell whose colour moved beyond :data:`CELL_DELTA` is foreground;
* adjacent foreground cells are clustered into one blob;
* a blob is matched to an existing track by the distance between centroids.

That is the whole of the ``observed-by-app`` source of a learned fact: identity and
geometry — this region has been the same object since it appeared, it sits low and
central where most games keep the player, it moved left. The tracker never names
anything: the model turns a track into "the boss" or "the chest", and keeping "the same
object" meaning the same thing from one tick to the next is what the tracker is for.

It is a bounded cost by construction: 16x16 cells per tick, three tracks in the prompt,
a track forgotten after :data:`TRACK_TTL_S`, and no frame kept anywhere.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Iterable
from dataclasses import dataclass

from PIL import Image

#: Cells per side of the coarse grid the tracker works on. 24x24 is 576 mean colours per
#: tick: enough to keep two different regions apart and to see a small object move, far too
#: coarse to be a screenshot.
GRID = 24
#: Per-channel difference under which a cell counts as unchanged. Compression noise, a
#: blinking cursor and an antialiased edge must not spawn a track.
CELL_DELTA = 16
#: A cell cluster smaller than this is a spark, not an object.
MIN_CELLS = 2
#: How far (in cells) a blob may move between two ticks and still be the same object.
MATCH_CELLS = 3.5
#: Two blobs closer than this are one object that moved: frame differencing leaves the
#: cells it vacated and the cells it now occupies as two pieces of the same motion.
MERGE_CELLS = 3.0
#: How long a track survives without being matched again, in seconds of loop time.
TRACK_TTL_S = 20.0
#: Matched ticks before a track is worth a learned fact: one flash is not an object.
PROMOTE_HITS = 3
#: How long a region must have been in view before it is worth a learned fact, in seconds.
#: Three ticks of a two-frame flash is still a flash.
PROMOTE_AFTER_S = 6.0
#: Regions one sitting may turn into facts. A game throws hundreds of blobs at the tracker
#: in a minute; a learned block of twelve lines is useful, a thousand is silence.
MAX_PROMOTIONS = 24
#: Tracks described in one prompt block, strongest first.
MAX_LINES = 3
#: The band of the frame where nearly every third-person and top-down game keeps the
#: player's character. The tracker says "where the player usually is", never "you".
PLAYER_BAND = 0.68
PLAYER_SPREAD = 0.28

#: One track's printable text is short on purpose: it is continuity, not a transcript.
LINE_CHARS = 120


@dataclass(frozen=True)
class Tracked:
    """One region the tracker has kept across ticks: identity, position, age, motion."""

    id: int
    first_seen: float
    last_seen: float
    hits: int
    x: float
    y: float
    cells: int
    moved: float

    @property
    def age(self) -> float:
        """Return how long this region has been followed, in seconds."""
        return max(0.0, self.last_seen - self.first_seen)

    @property
    def near_player(self) -> bool:
        """Return True when the region sits where games almost always keep the player."""
        return self.y >= PLAYER_BAND and abs(self.x - 0.5) <= PLAYER_SPREAD


def _elapsed(seconds: float) -> str:
    """Return a compact duration: ``0.4s``, ``12s``, ``3min``."""
    value = max(0.0, float(seconds))
    if value < 1:
        return f"{value:.1f}s"
    if value < 120:
        return f"{int(value)}s"
    return f"{value / 60:.0f}min"


def position_words(x: float, y: float) -> str:
    """Return where a region is on the frame, in words a reader can act on."""
    column = "left" if x < 1 / 3 else ("right" if x > 2 / 3 else "centre")
    row = "upper" if y < 1 / 3 else ("lower" if y > 2 / 3 else "middle")
    if column == "centre" and row == "middle":
        return "the centre"
    if column == "centre":
        return f"the {row} centre"
    if row == "middle":
        return f"the {column}"
    return f"the {row} {column}"


def describe(track: Tracked, now: float) -> str:
    """Return one line about a track: id, place, age and motion since the last tick."""
    where = position_words(track.x, track.y)
    parts = [f"#{track.id} {where}"]
    if track.near_player:
        parts.append("where the player usually is")
    parts.append("just appeared" if track.hits <= 1 else f"seen for {_elapsed(track.age)}")
    if track.moved >= 2.0:
        parts.append(f"moved {round(track.moved)} cell(s) since the previous frame")
    elif track.moved >= 0.5:
        parts.append("drifting")
    else:
        parts.append("holding its place")
    return ", ".join(parts)[:LINE_CHARS]


def grid_of(image: Image.Image, size: int = GRID) -> tuple[tuple[int, int, int], ...]:
    """Return the coarse grid of mean colours of one frame."""
    small = image.convert("RGB").resize((size, size), Image.Resampling.BOX)
    data = small.tobytes()
    return tuple(
        (data[index], data[index + 1], data[index + 2]) for index in range(0, len(data), 3)
    )


def _foreground(
    previous: tuple[tuple[int, int, int], ...] | None,
    current: tuple[tuple[int, int, int], ...],
    delta: int = CELL_DELTA,
) -> list[bool]:
    """Return the mask of cells that moved beyond ``delta`` since the previous frame."""
    if previous is None or len(previous) != len(current):
        # The first frame of a sitting has no "before": nothing has moved yet, and a
        # fresh frame is not an object appearing.
        return [False] * len(current)
    return [
        max(abs(after[0] - before[0]), abs(after[1] - before[1]), abs(after[2] - before[2]))
        >= delta
        for before, after in zip(previous, current, strict=False)
    ]


def _clusters(mask: list[bool], size: int = GRID) -> list[tuple[int, float, float]]:
    """Return ``(cells, x, y)`` for each 4-connected cluster of foreground cells."""
    seen = [False] * len(mask)
    found: list[tuple[int, float, float]] = []
    for start in range(len(mask)):
        if not mask[start] or seen[start]:
            continue
        stack = [start]
        seen[start] = True
        members: list[int] = []
        while stack:
            index = stack.pop()
            members.append(index)
            row, column = divmod(index, size)
            for neighbour_row, neighbour_column in (
                (row - 1, column),
                (row + 1, column),
                (row, column - 1),
                (row, column + 1),
            ):
                if not (0 <= neighbour_row < size and 0 <= neighbour_column < size):
                    continue
                other = neighbour_row * size + neighbour_column
                if mask[other] and not seen[other]:
                    seen[other] = True
                    stack.append(other)
        rows = [index // size for index in members]
        columns = [index % size for index in members]
        # Cell centres in 0..1, so a position means the same thing at any resolution.
        x = (sum(columns) / len(columns) + 0.5) / size
        y = (sum(rows) / len(rows) + 0.5) / size
        found.append((len(members), x, y))
    return found


def _merge(
    blobs: list[tuple[int, float, float]], size: int, merge_cells: float
) -> list[tuple[int, float, float]]:
    """Join the blobs that are one object seen twice: where it was and where it is."""
    merged = list(blobs)
    changed = True
    while changed:
        changed = False
        best: tuple[int, int, float] | None = None
        for first in range(len(merged)):
            for second in range(first + 1, len(merged)):
                distance = (
                    math.hypot(
                        merged[first][1] - merged[second][1],
                        merged[first][2] - merged[second][2],
                    )
                    * size
                )
                if best is None or distance < best[2]:
                    best = (first, second, distance)
        if best is None or best[2] > merge_cells:
            continue
        first, second, _ = best
        count_one, x_one, y_one = merged[first]
        count_two, x_two, y_two = merged[second]
        total = count_one + count_two
        merged[first] = (
            total,
            (x_one * count_one + x_two * count_two) / total,
            (y_one * count_one + y_two * count_two) / total,
        )
        del merged[second]
        changed = True
    return merged


class FrameTracker:
    """Keep the identity of the moving regions of a frame across the ticks of a sitting."""

    def __init__(
        self,
        *,
        grid: int = GRID,
        cell_delta: int = CELL_DELTA,
        min_cells: int = MIN_CELLS,
        match_cells: float = MATCH_CELLS,
        merge_cells: float = MERGE_CELLS,
        ttl_s: float = TRACK_TTL_S,
        promote_hits: int = PROMOTE_HITS,
        promote_after_s: float = PROMOTE_AFTER_S,
        max_promotions: int = MAX_PROMOTIONS,
    ) -> None:
        self.grid = max(4, int(grid))
        self.cell_delta = max(1, int(cell_delta))
        self.min_cells = max(1, int(min_cells))
        self.match_cells = max(0.0, float(match_cells))
        self.merge_cells = max(0.0, float(merge_cells))
        self.ttl_s = max(0.0, float(ttl_s))
        self.promote_hits = max(1, int(promote_hits))
        self.promote_after_s = max(0.0, float(promote_after_s))
        self.max_promotions = max(0, int(max_promotions))
        self._previous: tuple[tuple[int, int, int], ...] | None = None
        self._tracks: dict[int, Tracked] = {}
        self._next_id = 1
        self._promoted: set[int] = set()
        self._lock = threading.Lock()

    # -- reading one frame -----------------------------------------------------

    def update(self, image: Image.Image, now: float) -> tuple[Tracked, ...]:
        """Read one frame and return the tracks matched in it, strongest first."""
        cells = grid_of(image, self.grid)
        with self._lock:
            mask = _foreground(self._previous, cells, self.cell_delta)
            self._previous = cells
            blobs = sorted(
                (
                    blob
                    for blob in _merge(_clusters(mask, self.grid), self.grid, self.merge_cells)
                    if blob[0] >= self.min_cells
                ),
                key=lambda blob: blob[0],
                reverse=True,
            )
            matched: list[Tracked] = []
            taken: set[int] = set()
            for count, x, y in blobs:
                track = self._nearest(x, y, taken)
                if track is None:
                    track = Tracked(
                        id=self._next_id,
                        first_seen=now,
                        last_seen=now,
                        hits=1,
                        x=x,
                        y=y,
                        cells=count,
                        moved=0.0,
                    )
                    self._next_id += 1
                else:
                    track = Tracked(
                        id=track.id,
                        first_seen=track.first_seen,
                        last_seen=now,
                        hits=track.hits + 1,
                        x=x,
                        y=y,
                        cells=count,
                        moved=math.hypot(x - track.x, y - track.y) * self.grid,
                    )
                self._tracks[track.id] = track
                taken.add(track.id)
                matched.append(track)
            self._prune(now)
            return tuple(sorted(matched, key=lambda track: track.cells, reverse=True))

    def _nearest(self, x: float, y: float, taken: set[int]) -> Tracked | None:
        """Return the closest live track within :attr:`match_cells`, or ``None``."""
        best: Tracked | None = None
        best_distance = self.match_cells
        for track in self._tracks.values():
            if track.id in taken:
                continue
            distance = math.hypot(x - track.x, y - track.y) * self.grid
            if distance <= best_distance:
                best = track
                best_distance = distance
        return best

    def _prune(self, now: float) -> None:
        """Forget the tracks that were not matched for longer than the TTL."""
        stale = [track.id for track in self._tracks.values() if now - track.last_seen > self.ttl_s]
        for track_id in stale:
            self._tracks.pop(track_id, None)
            self._promoted.discard(track_id)

    # -- what the prompt and the learner read ----------------------------------

    def lines(self, now: float | None = None, limit: int = MAX_LINES) -> list[str]:
        """Return the printable lines about the live tracks, strongest first."""
        at = 0.0 if now is None else now
        with self._lock:
            live = sorted(
                self._tracks.values(),
                key=lambda track: (track.cells, track.hits),
                reverse=True,
            )
            return [describe(track, at) for track in live[: max(0, int(limit))]]

    def promotable(self, now: float | None = None) -> tuple[Tracked, ...]:
        """Return the tracks that earned a learned fact and have not had one yet.

        Three conditions keep the learned store from filling with noise: the region must have
        been matched :attr:`promote_hits` times, it must have been in view for
        :attr:`promote_after_s` and not merely blinked, and the sitting may promote at most
        :attr:`max_promotions` regions. A scene that keeps throwing new blobs at the tracker
        is not a scene the coach learned anything durable about.
        """
        at = 0.0 if now is None else now
        with self._lock:
            chosen: list[Tracked] = []
            room = self.max_promotions - len(self._promoted)
            if room <= 0:
                return ()
            for track in sorted(
                self._tracks.values(),
                key=lambda track: (track.cells, track.hits),
                reverse=True,
            ):
                if len(chosen) >= room:
                    break
                if track.id in self._promoted or track.hits < self.promote_hits:
                    continue
                if at - track.first_seen < self.promote_after_s:
                    continue
                self._promoted.add(track.id)
                chosen.append(track)
            return tuple(chosen)

    def live(self) -> tuple[Tracked, ...]:
        """Return every live track, strongest first."""
        with self._lock:
            return tuple(
                sorted(
                    self._tracks.values(),
                    key=lambda track: (track.cells, track.hits),
                    reverse=True,
                )
            )

    def reset(self) -> None:
        """Forget every track: a new target or a new sitting starts from nothing."""
        with self._lock:
            self._previous = None
            self._tracks.clear()
            self._promoted.clear()
            self._next_id = 1


def fact_key(track: Tracked) -> str:
    """Return the learned-fact key of one track: identity, and nothing about its label."""
    return f"entity.tracked:{track.id}"


def fact_value(track: Tracked) -> str:
    """Return the learned-fact value of one track: where it holds, and for how long."""
    return f"{position_words(track.x, track.y)}, the same region since it appeared"


def fact_evidence(track: Tracked) -> str:
    """Return the evidence line: what the tracker saw, in plain words."""
    return f"the tracker kept it in view for {track.hits} frames"


def as_lines(tracks: Iterable[Tracked], now: float) -> list[str]:
    """Return printable lines for ``tracks``, in the order they arrive."""
    return [describe(track, now) for track in tracks]


__all__ = [
    "FrameTracker",
    "Tracked",
    "as_lines",
    "describe",
    "fact_evidence",
    "fact_key",
    "fact_value",
    "grid_of",
    "position_words",
]
