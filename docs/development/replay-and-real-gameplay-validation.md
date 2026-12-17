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
`1/30` s, and the loop asks at the cadence in `coach.tick_interval_s`.

To review the whole corpus in one go, point `--corpus` at its root:

```console
.venv/bin/python scripts/coach-replay.py --corpus ./replay-corpus
```

Every entry is replayed once, each into its own log, and the last line is the review line —
`replay: corpus ./replay-corpus — 7 entr(ies), 6 genre(s) covered (…), 7 advisor(ies) total`.
The walk is done by the harness rather than by a shell loop on purpose: an entry that stopped
being replayed would otherwise stay on disk unseen while the number in the report stayed the
same. A root with no frames is `replay: PENDING (no footage available — …)` and exit code `3`.

The same run is reachable from the binary, which is what a packaged build can do with no
checkout:

```console
coachhud --replay ./replay-corpus/arpg/poe2 --fps 2
coachhud --coach --ticks 5
```

`--coach` ticks the loop against the synthetic `fake` grabber, so the scheduler is exercised
even with no footage at all. `--ticks N` is the number of **advisories** to collect, on `--coach`
and on `--replay` alike: the loop keeps ticking until it has N of them, and stops earlier — with
the pause reason printed — when the frames or the session budget run out, so the tick count in
`report.json` is normally far larger than N. Both accept `--replay-out <dir>` to choose where the log goes
instead of `artifacts/replay/<recording>/`, which is what a run over someone else's sequence
wants: one directory per attempt, nothing overwritten.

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

Reproducible includes the configuration: the default `echo` run is measured against the
**factory defaults**, not against the configuration file of whoever owns the checkout, and it
says so in its first line. Two people replaying the same recording therefore get the same
advice, which is what makes the numbers comparable across sessions. `--provider profile` is
the exception — there the subject is the coach the user configured, so the file on disk is
exactly what has to be loaded.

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
the coach is expected to notice.

That file is not decoration: `coach-replay.py` verifies it before it plays anything, and the line
it prints says so (`replay: corpus fps/duel — … (60 frame(s), sequence verified)`). Every declared
field must be present, `frame_count` must equal the frames actually in the folder, and
`sequence_sha256` must equal the digest of those frames — names and bytes, in playback order, the
same definition the acquisition step wrote. A recording whose frames were replaced or re-extracted
differently is no longer the recording that was scored: the run stops with `corpus metadata: …` and
exit code `1` instead of quoting untraceable footage. A plain folder of stills has no `meta.json`
and needs none; it is a vision smoke test, not a corpus entry.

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

## Footage on a real desktop

The replay proves the loop. It does not prove that the capture path, the overlay and the
engine behave together on a real desktop. When there is no game to open — the host has no
title installed, the game is on the other OS, or the session only needs to re-check a clip
that already proved the product — the two footage helpers put **one video window** on screen
and leave it there while the coach watches it:

```console
scripts/footage-live-linux.sh --file ./replay-corpus/arpg/poe2/source.mp4 --seconds 600
scripts/footage-live-win.ps1  -File .\replay-corpus\arpg\poe2\source.mp4 -Seconds 600
```

They are the last pair of the [harness carve-out](testing.md): one of the six scripts allowed
to open a window, and what they open is a player (`mpv`, `vlc` or `ffplay`) on a file or an
`http(s)` URL the operator provided. Not a game, not a store or launcher URI, not a browser,
and nothing downloaded — the helpers contain no fetch tool at all. The clip is looped so the
screen keeps moving, because a frozen frame produces honest silence and that is not what this
pass measures.

What happens, in order:

1. the helper validates the source (one of file or URL, the file exists, the scheme is
   `http`/`https`) and resolves the player from the declared three, or says which to install;
2. it starts the player with a fixed argument list and a recognizable window title
   (`Gameplay footage` by default, never the app's own name — a title mentioning CoachHUD
   reads as the app's own window and the picker refuses it);
3. it asks the product's own enumeration (`coachhud --list-windows`) whether the window is
   attachable, and reports it — on a Wayland session that cannot enumerate another
   application's window this is best effort, and the picker's region path is used instead;
4. it starts CoachHUD (`--no-app` skips this) so the operator can attach the window from the
   picker — the app never attaches itself and never launches anything;
5. it waits `--seconds`, then `Ctrl-C` or the end of the window stops **everything** it
   started, on every path: a clean end, an error, and a signal. The desktop is left as it was
   found, and no temporary file survives the run.

Exit codes: `0` PASS, `3` PENDING with `no footage available` or `no interactive session`
(the brief's own vocabulary for this mechanism), `1` setup error — no player installed, an
unreadable file, a URL that is not `http(s)`, or a player that exits before the session does.
`--out DIR` writes `footage.json` with the player, the source, the title, the seconds, whether
the window was enumerated and whether the app was started.

### Starting the pass from a session-less shell

Started over SSH, both helpers say `no interactive session` and that is correct: on Linux the
login has no `DISPLAY` and no session bus, on Windows `sshd` spawns in session 0, which has no
window station. To make the pass startable **without a person typing in the desktop session**,
each helper can hand itself over to the logged-in desktop and read the verdict back:

```console
scripts/footage-live-linux.sh --file ./replay-corpus/racing/<slug>/source.webm --seconds 600 --session
scripts/footage-live-win.ps1  -File .\replay-corpus\racing\<slug>\source.webm -Seconds 600 -Session
```

The mechanism is the one the visual and probe scripts already use: `loginctl` reports where the
desktop is and the pass runs through `systemd-run --user --scope` on Linux, while a one-shot
`scheduled task` created with `/it` does the same on Windows. Two properties matter:

- `<out>/session.rc` and `<out>/session.log` are the contract, not the terminal: the caller reads
  a file and an exit code, and the codes are the same `0` / `3` / `1` as above. A PENDING leaves
  its `3` on disk, so a skip never looks like a crash.
- exactly one window is opened. The re-launched pass carries
  `COACHHUD_FOOTAGE_IN_SESSION=1` in its environment, so it never hands itself over a second
  time; on Windows the task and its payload are deleted on every path.

A caller that already sits inside the desktop runs directly: `--session` / `-Session` only takes
effect when there is no display. `--dry-run` describes the handoff and starts nothing.

The scored session then runs exactly as it does with a real title: the operator watches the
coach, corrects one ownership mistake, and the report carries the rubric lines below. The one
difference is the source of the pixels, and that is stated in the report line.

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

A recording published under a free licence is fetched with `curl` instead, which needs no extra and
is the shorter path: ask the MediaWiki API of the hosting wiki for the file derivatives, then take the
smallest transcode that is still readable. This is how the `racing` entry was gathered:

```console
curl -sG 'https://commons.wikimedia.org/w/api.php' \
  --data-urlencode 'action=query' --data-urlencode 'format=json' \
  --data-urlencode 'prop=videoinfo' --data-urlencode 'viprop=derivatives|extmetadata' \
  --data-urlencode 'titles=File:<name>.webm'
curl -o replay-corpus/racing/<slug>/source.webm '<derivative-url>'
ffmpeg -ss 60 -t 120 -i replay-corpus/racing/<slug>/source.webm -vf fps=0.5 \
  replay-corpus/racing/<slug>/frames/%04d.png
```

`meta.json` records the licence line verbatim from the API response, so a reused clip always says who
made it and under which terms it may be kept. The extracted sequence carries its own SHA256 next to the
source's, because re-extracting the same second range with a different `ffmpeg` build is a different
corpus entry and the report must be able to say which one was replayed.
