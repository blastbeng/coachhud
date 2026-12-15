# Replay and real gameplay validation

Fixtures prove the loop runs. They do not prove the advice is worth reading. This page is how
the coach is judged on footage that already existed — a gameplay video, a screen recording, a
folder of stills — deterministically, in seconds, with no game open.

Two levels, and they answer different questions:

| Level | Runs where | Answers |
| --- | --- | --- |
| Replay of a recorded sequence | anywhere, including CI and this machine | did the loop, the prompt and the capture path still produce the same advice on footage that once proved the product? |
| Live session on real play | the booted LAN host, inside its interactive session | is the advice relevant, correct, continuous, actionable and calm? |

## The replay harness

`scripts/coach-replay.py` plays a recording through the **real** coaching loop: the same
pipeline, the same prompt, the same scheduler and the same delivery decision. Only the process
boundary changes — a recording instead of a window, a counter instead of a timer, the offline
`echo` provider instead of a paid model.

```console
.venv/bin/python scripts/coach-replay.py --frames ./replay-corpus/arpg/poe2
.venv/bin/python scripts/coach-replay.py --frames ./frames --fps 30 --out artifacts/replay/poe2
.venv/bin/python scripts/coach-replay.py --frames ./frames --provider profile
```

`--frames` accepts a corpus entry (`<genre>/<slug>/` with the images in `frames/`) or any
folder of PNG/JPEG stills, which is also how a vision smoke test runs on a handful of images.
`--fps` is the playback speed of the footage: a five-minute 30 fps recording is 9000 frames of
`1/30` s, and the loop asks at the cadence in `triggers.continuous_interval_s`.

The same run is reachable from the binary, which is what a packaged build can do with no
checkout:

```console
coachhud --replay ./replay-corpus/arpg/poe2 --fps 2
coachhud --coach --ticks 5
```

`--coach` ticks the loop against the synthetic `fake` grabber, so the scheduler is exercised
even with no footage at all.

### What a run writes

Everything lands in `artifacts/replay/<recording>/` (gitignored, never published):

| File | Content |
| --- | --- |
| `advice.jsonl` | one line per advisory: the frame, the advice, its fingerprint, the fingerprint of the advice it repeats when it repeats one, the latency, the notes, and the **full prompt** the model saw |
| `report.json` | frames, fps, footage duration, ticks, advisories, continuity references, repeats, loop state |
| `history.jsonl` | the continuity store of this run only, so two runs of one recording cannot contaminate each other |
| `requests.jsonl` | the pipeline's request log for this run |

The full prompt is in the log on purpose: "the second advice built on the first" is then an
assertion — the first answer appears inside the second prompt — instead of an impression.

A replay is offline and reproducible. Search, memory and MCP are off for every ask, the
continuity store is empty at the start, and the frame timestamps are `n / fps`, never the wall
clock. `repeats` and `continuity_references` in `report.json` are the two numbers a change to
the prompt or the coaching policy has to move.

### Exit codes

`0` the loop ran and produced advice, `3` PENDING with a reason from the report vocabulary
(`no footage available`, `no model installed`), `1` failure with the reason on stderr. A run
that produced no advisory at all is not a failure — silence is a legitimate outcome of this
loop — and it says so.

## The replay corpus

Real footage is gathered once and reused forever, at the repository root, gitignored and never
purged by a run:

```text
replay-corpus/
  arpg/
    poe2/
      frames/
        0001.png
        0002.png
      meta.json
```

`meta.json` carries `title`, `genre`, `slug`, `source_url`, a licence or terms note, the capture
date, the resolution, the fps, the SHA256 of the source and of the extracted sequence, and what
the coach is expected to notice. `coach-replay.py` prints the entry it is about to play when
that file is present.

Rules that do not move:

- list the corpus before acquiring anything and reuse what is there;
- acquire new footage only for a genre or a scenario it does not cover;
- the app never downloads anything — a person or the harness does, and only from a source whose
  terms permit it (public gameplay, a game's press kit, a creator's explicit permission), never
  a paywalled or DRM source;
- no frame, clip or frame-bearing log from the corpus is committed, attached to an issue or a
  pull request, published on the site, packaged in a release or used as a visual baseline;
- the recordings are deleted on request and never redistributed;
- corpus footage is always treated as `singleplayer`: a frame of an `online` profile never goes
  to a remote model without the explicit opt-in.

Genre coverage accumulates across sessions: ARPG/HUD-dense, first-person shooter, racing,
turn-based tactics or board/puzzle, RPG with dialogue and quest log, platformer or
action-adventure. A dense HUD, a fast action scene, a text-heavy dialogue and a static board are
the four cases that break a coach, so each one must exist. A genre with no footage is reported
as a gap, never skipped silently.

## Scoring a live session

The live pass runs on the booted LAN host inside its interactive session: a single-player title
is opened **by the operator**, attached from the picker (the app never launches it), and played
for at least ten minutes with the real engine — a cloud profile or the bundled `llama.cpp`. Every
advisory is logged with its frame, latency, fingerprint and the continuity it used.

One line per item, in the report:

| Item | Target |
| --- | --- |
| relevance: the advice concerns what is on screen | at least 4 of 5 advisories |
| correctness: no wrong ownership, no invented UI or quest step | zero defects |
| continuity: later advice builds on earlier advice | zero verbatim repeats |
| learning: after one correction the mistake does not come back | zero recurrences |
| actionability: one to three concrete next actions | at least 4 of 5 |
| calm: silence on a static, menu or pause screen | zero unsolicited advisories |
| latency: tick to advice, and change to first advice | measured and reported |
| no spoilers, no general knowledge beyond the visible scene | zero |

Every failed item becomes a defect with a regression test. A live pass can be PENDING only for
`no game available`, `other-os: down`, `no model installed` or `no footage available` — the same
list everywhere in this project.

## Acquisition

Extracting a video into frames uses `ffmpeg` from the optional group of
`scripts/system-deps.txt`:

```console
ffmpeg -i session.mp4 -vf fps=1 replay-corpus/arpg/poe2/frames/%04d.png
```

Downloading footage, when the source permits it, uses `yt-dlp` from the `[media]` extra of
`pyproject.toml`, installed inside the project environment like any other declared dependency —
never globally, never as a distro package.
