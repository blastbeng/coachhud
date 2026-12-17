# Testing the application

Three layers prove three different things, and none of them replaces another:

| Layer | What it proves | Where it runs |
| --- | --- | --- |
| `pytest` | one unit, one widget, one contract at a time | `make test`, CI matrix |
| `scripts/visual-check.py` | the pixels: non-blank surfaces, contrast, no tofu, baselines | `make visual`, CI |
| `scripts/qa-walk.py` | the product: a flow driven through the real widgets | `make qa`, CI |

## The visual gate

`scripts/visual-check.py` is the only renderer of the project, and it renders the real
widgets — the main window, the settings dialog, the local model page, the walkthrough, the
picker, the panel and the toast — once per shipped locale and once for the pseudo-locale.

The rendering code itself lives in the package, as `coachhud/visual/gate.py`: the script is a
shim over `coachhud.visual`, and `coachhud --visual-check` runs the same entry point. That is
what lets the packaged binary render the surfaces it has to draw, without a second
implementation that could drift from the one CI gates.

```sh
python scripts/visual-check.py                            # the gate: offscreen, every locale
python scripts/visual-check.py --locale de-DE             # one language, for a layout check
python scripts/visual-check.py --display                  # level 2, on the running display
python scripts/visual-check.py --out /tmp/visual          # a different artifact root
python scripts/visual-check.py --update-baseline          # rewrite the reference images
python scripts/visual-check.py --screenshots DIR           # re-shoot the documentation images

coachhud --visual-check                                   # the same render, from the binary
coachhud --visual-check --visual-display --visual-out DIR  # on a real session, into DIR
coachhud --visual-check --visual-locale de-DE              # one language
```

`--screenshots DIR` is the other half of the same idea: the curated images under
`docs/assets/screenshots/` come from this renderer too, never from a second script and never from
a mockup. It renders the settings pages — the provider card and the theme picker with the token
editor — and the daily window with a sample attach, an advisory and the coaching bar, with the
shipped default configuration, so a page cannot show a palette, a layout or a control the app no
longer ships. The daily window is drawn over a synthetic sample frame, never over a real session;
the overlay stays a photograph of a real session, because the panel over a running game cannot be
staged.

`--update-baseline` stays a checkout-only action: a packaged build never rewrites the reference
images, it only renders and checks. Outside a checkout the renderer anchors its artifacts to the
working directory, because a frozen tree has no `pyproject.toml` to find the repository from.

It fails a surface that is blank or the wrong size, a character of a shipped catalogue
that paints the missing-glyph box, a pseudo render identical to English, and a render that
drifts from its reference image. The reference images are
`tests/visual/baseline/{surface}-{locale}-{platform}.png` and exist for `en`, `it` and
`en-XA` only: every other locale is asserted and never diffed, so the folder stays small.
`--update-baseline` needs a justification in the commit message, and never from a render
the display clamped.

The main window is rendered twice: idle, and while the voice is speaking. The speaking
surface drives the real `TtsChannel` over a speaker that stays busy and asks the window to
paint its own `refresh_speech`, so the "speaking" pill and the Stop button are compared
against a reference image instead of being trusted to the timer.

A reference image is only meaningful for the machine and Qt build that rendered it, so
the repository keeps the Linux offscreen set with which the project is developed. Windows
has no reference image: the one that existed had been rendered by a CI runner whose
offscreen plugin had no fonts, so it recorded a textless render rather than the product.
Windows is verified by the level-3 run on a real session, which asserts every surface,
reports its size and never diffs against a stale image.

## The scripted walkthrough

`scripts/qa-walk.py` starts the real application — the walkthrough, the main window, the
picker, the settings dialog — with the offline boundary fakes: the `echo` provider, the
`fake` capture backend, an empty search chain and a throwaway `COACHHUD_HOME`. It then
performs the user flow the way a user does:

- every action is a synthesized event on the widget that owns it: `QTest.mouseClick` on
  the check box indicator, the option card, the tree row, the button; `QTest.keyClicks`
  and `QTest.keyClick` for typing, arrow navigation, Enter and Escape;
- every assertion is on what the user gets: the page the wizard moved to, the answer in
  the window, the text on the overlay panel, the rows in the memory browser, the
  application stylesheet after a theme change, the configuration file after a save;
- no step calls a service to produce the state it then asserts.

The coaching loop is not switched off for the walk: attaching a window arms it for real,
exactly as it does for the player. The walk scripts the *frames* instead — the grabber is a
process boundary like the provider — and holds the screen still until the coaching steps ask
for a change, so "no visual change, no advice" is true by construction while the advisory
that does arrive is produced by the real loop, through the one pipeline, onto the panel. The
three steps that follow prove what the product promises: `shell.coach_armed` (the attach
armed the coach and it has asked nothing yet), `shell.coach_advice` (one changed frame gives
one advisory, and the prompt of the second tick carries the first advisory) and
`shell.coach_pause` (one click pauses with its typed reason, nothing is captured and nothing
is asked while paused, one click resumes and clears the remembered pause). Two more steps prove the automatic half:
`shell.coach_provider_pause` makes the model unreachable at the boundary — the walk clicks
nothing — and asserts that the coach pauses with its own typed reason instead of breaking the
loop, and `shell.coach_provider_resume` asserts that after the backoff the loop is watching
again by itself, with no click and no stale reason on the bar.

```sh
make qa                                  # offscreen, artifacts/qa/
python scripts/qa-walk.py --display      # level 2, on the running display
python scripts/qa-walk.py --out /tmp/qa  # a different artifact root
```

Each step writes `artifacts/qa/walk/<step>.png` and one record to
`artifacts/qa/walk.json` with the step name, what it proved and whether it was driven by
the mouse or by the keyboard — which is how "the app is usable without a pointer" is
proved rather than claimed. Exit codes follow the rest of the project: `0` pass, `3`
skipped because a real dependency is absent (no Qt runtime), `1` a named step failed.

The walk never reaches the network (the bundled-engine step talks to the stdlib
`llama-server` stub on a loopback port), never captures a real window and never touches
`~/.config/coachhud` or `~/.local/share/coachhud`.

## The capability inventory

`tests/qa/capabilities.yaml` is the ledger of user-visible capabilities: one entry per
capability with its milestone, its state (`works`, `partial`, `broken`, `missing`) and the
tests that prove it. `tests/qa/test_qa_capabilities.py` keeps it honest:

- every entry is well formed and its id is unique;
- every proving test exists — a pytest node is resolved against the file's own syntax
  tree and a walk step against the names `scripts/qa-walk.py` records, so renaming a test
  turns the inventory red instead of leaving a stale claim;
- anything that is not `works` names the GitHub issue tracking it.

The gate prints `qa: <n> capabilities, <w> works, <p> partial, <b> broken, <m> missing`,
which is the line a session report quotes.

## Reachability and dead controls

`tests/qa/test_qa_reachability.py` covers what one flow cannot:

- every settings section the navigation advertises is constructible, and every one is
  reachable with the arrow keys alone;
- no enabled button is a no-op: it has a receiver on `clicked`/`toggled`, or it is one of
  the three per-request switches whose *state* the ask reads;
- the window's own action buttons are clicked and asserted on their effect — the
  clipboard, the log panel, the configuration preview.

## What automation cannot prove

A short manual pass runs at least once per session on the booted OS: DPI scaling at
100/125/150 %, the overlay read over a bright scene, audible TTS and instant mute, the
portal consent dialog, screen-reader navigation, and the minimum window size. Each item is
reported `pass`, `fail` or `PENDING (<reason>)`; a `fail` is a defect, not a note.

## The loop on real footage

`scripts/coach-replay.py --frames <dir>` (or `coachhud --replay <dir>`, `coachhud --coach
--ticks N`) plays a recording through the real coaching loop and writes the advice log with the
prompts, the timings and the fingerprints. It is not part of the blocking chain: it is how a
change to the prompt, the coaching policy or the capture path is measured. See
[Replay and real gameplay validation](replay-and-real-gameplay-validation.md).

When there is no game to open, the footage helpers (`scripts/footage-live-linux.sh`,
`scripts/footage-live-win.ps1`) put one video window on the real desktop and let the coach
watch it — see [Footage on a real desktop](replay-and-real-gameplay-validation.md).
