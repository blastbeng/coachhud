#!/usr/bin/env python3
"""Play a recorded frame sequence through the real coaching loop.

The loop is ``coachhud/triggers`` and the prompt is the shipped one: this script only
chooses the inputs — a recording instead of a window, a counter instead of a timer — and
writes the advice log the rubric is scored from. No display, no portal, no game, no network
(on the default offline provider) and no image written anywhere.

    python scripts/coach-replay.py --frames ./replay-corpus/arpg/poe2
    python scripts/coach-replay.py --frames ./frames --fps 30 --out artifacts/replay/poe2
    python scripts/coach-replay.py --frames ./frames --provider profile   # a real model
    python scripts/coach-replay.py --corpus ./replay-corpus               # every entry, once

``--frames`` accepts a corpus entry (``<genre>/<slug>/`` with the images in ``frames/``) or
any folder of PNG/JPEG stills, which is also how a plain vision smoke test runs on a handful
of images. ``--corpus`` walks a corpus root instead and replays every entry it holds, so the
"n entries, g of 6 genres" line of a review is produced by the harness and not by a shell
loop somebody can forget to update.

The default run is measured against the factory configuration, not the one on this disk: two
people replaying the same recording must get the same advice. ``--provider profile`` is the
exception, because there the point is to judge the coach the user configured.

Exit codes follow the project convention: ``0`` the loop produced advice, ``3`` PENDING with
one of the report's reasons on stderr (``no footage available``, ``no model installed``),
``1`` failure with the reason.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # a checkout run without an editable install
    sys.path.insert(0, str(ROOT))

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_PENDING = 3

#: What a run that produced no advice is told. ``--fps`` is the *recorded* cadence, so a
#: shorter value stretches the same frames over a longer timeline: the lever that buys a
#: clip another tick is *lowering* it, and the other lever is the cooldown between two
#: pieces of advice, never the tick interval the first draft of this line named.
SILENT_HINT = (
    "replay: no advisory — at this cadence the recording is shorter than the cooldown "
    "between two advices (lower --fps for a longer timeline, or lower "
    "coach.advice_min_gap_s)"
)


def build_parser() -> argparse.ArgumentParser:
    """Return the parser for the replay harness."""
    parser = argparse.ArgumentParser(
        prog="coach-replay.py",
        description="Run the CoachHUD coaching loop over a recorded frame sequence.",
    )
    parser.add_argument(
        "--frames",
        metavar="DIR",
        help="recorded frames: a corpus entry, its frames/ folder, or any folder of images",
    )
    parser.add_argument(
        "--corpus",
        metavar="DIR",
        help="a corpus root: replay every <genre>/<slug>/ entry under it, one after the other",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=1.0,
        help="recorded frames per second of footage, which sets the playback speed (default 1)",
    )
    parser.add_argument(
        "--provider",
        choices=("echo", "profile"),
        default="echo",
        help="echo (offline, deterministic) or the configured profile (a real model)",
    )
    parser.add_argument(
        "--out",
        metavar="DIR",
        help="where advice.jsonl and report.json go (default artifacts/replay/<recording>)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="stop after N advisories (default: the whole recording)",
    )
    return parser


def _corpus_line(frames: str) -> str:
    """Return one line naming the corpus entry, when the recording carries its metadata.

    The metadata is not just read, it is verified against the frames on disk: the line says
    so, because "this is the recording the rubric scored" is the only reason a corpus entry
    is worth more than any other folder of stills.
    """
    from coachhud.replay import read_corpus_meta

    payload = read_corpus_meta(frames)
    if payload is None:
        return ""
    title = str(payload.get("title", "") or "").strip()
    genre = str(payload.get("genre", "") or "").strip()
    slug = str(payload.get("slug", "") or "").strip()
    line = f"replay: corpus {genre}/{slug}" + (f" — {title}" if title else "")
    return f"{line} ({payload.get('frame_count')} frame(s), sequence verified)"


def _configuration(offline: bool):
    """Return the configuration this run is measured against.

    A corpus entry is evidence, so the same recording has to produce the same advice on
    every machine: an offline run starts from the factory defaults and its numbers describe
    the shipped loop rather than whoever happens to own the checkout. A run against the real
    profile is the opposite case — ``--provider profile`` means "judge the coach I
    configured" — and only that one reads the on-disk configuration.
    """
    from coachhud.config import Config, load

    if not offline:
        return load(None, None).effective()
    config = Config.defaults()
    config.require_valid()
    return config


def corpus_entries(root: Path) -> list[Path]:
    """Return every recorded entry under ``root``, in a stable order.

    An entry is a folder whose ``frames/`` directory holds pictures — the layout the
    acquisition step writes — and the root itself may be a single entry, so ``--corpus`` on
    one recording means the same as ``--frames`` on it. Discovery lives here, once, because
    the corpus is reviewed by walking it: a hand-typed list of entries is a list that can
    quietly lose one, and "n entries, g of six genres" would then be a claim about the
    command line instead of about the footage.
    """
    from coachhud.capture import ReplayError, frame_paths

    def plays(path: Path) -> bool:
        try:
            return bool(frame_paths(path))
        except (ReplayError, OSError):
            return False

    if not root.is_dir():
        return []
    if plays(root):
        return [root]
    entries: list[Path] = []
    for genre in sorted(item for item in root.iterdir() if item.is_dir()):
        if plays(genre):  # a one-level corpus root: <slug>/frames
            entries.append(genre)
            continue
        entries.extend(slug for slug in sorted(genre.iterdir()) if slug.is_dir() and plays(slug))
    return entries


def _entry_label(entry: Path) -> str:
    """Return ``genre/slug`` for a corpus entry, from its metadata when it has any."""
    from coachhud.replay import read_corpus_meta

    try:
        payload = read_corpus_meta(entry)
    except Exception:  # a broken entry is reported by the play itself, not here
        payload = None
    if payload:
        return f"{payload.get('genre', '')}/{payload.get('slug', '')}".strip("/")
    return f"{entry.parent.name}/{entry.name}"


def main(argv: list[str] | None = None) -> int:
    """Run the replay — one recording, or every entry of a corpus — and print the advice."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if bool(args.frames) == bool(args.corpus):
        parser.error("give exactly one of --frames and --corpus")
    from coachhud.replay import CorpusMetadataError, ReplayUnavailable, run_replay

    offline = args.provider == "echo"
    fps = max(0.001, float(args.fps))
    limit = max(0, int(args.limit))
    out = Path(args.out).expanduser() if args.out else None
    try:
        config = _configuration(offline)
    except Exception as exc:
        print(f"coach-replay: cannot read the configuration: {exc}", file=sys.stderr)
        return EXIT_ERROR

    root = Path(args.corpus).expanduser() if args.corpus else None
    entries = [Path(args.frames).expanduser()] if args.frames else corpus_entries(root)
    if not entries:
        # The report's PENDING vocabulary, verbatim: a corpus with no frames is missing
        # footage, not a broken command, and the session quotes this line.
        print(
            f"replay: PENDING (no footage available — {root} holds no recorded frames)",
            file=sys.stderr,
        )
        return EXIT_PENDING
    print(
        "replay: factory defaults, so this run is the same on every machine"
        if offline
        else "replay: the configured profile, so this run is judged as the user set it up"
    )

    advisories = 0
    genres: dict[str, int] = {}
    for entry in entries:
        # One run per entry, each into its own log: a corpus review reads one clip at a
        # time, and merging the logs would make a repeat in the second look like a repeat
        # in the first.
        label = _entry_label(entry)
        entry_out = out
        if out is not None and len(entries) > 1:
            entry_out = out / label.replace("/", "-")
        try:
            if len(entries) == 1:
                line = _corpus_line(str(entry))
                if line:
                    print(line)
            report = run_replay(config, entry, fps=fps, offline=offline, out=entry_out, limit=limit)
        except CorpusMetadataError as exc:
            # A broken corpus entry is a defect in the bench, not a PENDING: the run would
            # quote footage nobody can trace back, so it stops and names the field.
            print(f"coach-replay: FAIL (corpus metadata: {exc})", file=sys.stderr)
            return EXIT_ERROR
        except ReplayUnavailable as exc:
            print(f"replay: PENDING ({exc})", file=sys.stderr)
            return EXIT_PENDING
        except Exception as exc:
            print(f"replay: FAIL ({type(exc).__name__}: {exc})", file=sys.stderr)
            return EXIT_ERROR

        advisories += len(report.advisories)
        if len(entries) == 1:
            print(report.summary())
        else:
            genres[label.split("/")[0]] = genres.get(label.split("/")[0], 0) + 1
            print(
                f"replay: {label} — {report.ticks} tick(s), {len(report.advisories)} "
                f"advisory(ies), {report.repeats} repeat(s), {report.suppressed} duplicate(s) "
                f"suppressed"
            )

    if len(entries) > 1:
        covered = ", ".join(sorted(genres))
        print(
            f"replay: corpus {root} — {len(entries)} entr(ies), {len(genres)} genre(s) "
            f"covered ({covered}), {advisories} advisor(ies) total"
        )
    if advisories == 0:
        # Silence is a legitimate outcome of this loop (no change, nothing actionable), so it
        # is not a failure. A clip shorter than the cooldown is the usual cause, and saying
        # which lever fixes it is more useful than a green run nobody can explain.
        print(SILENT_HINT, file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
