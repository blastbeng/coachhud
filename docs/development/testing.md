# Testing the application

Three layers prove three different things, and none of them replaces another:

| Layer | What it proves | Where it runs |
| --- | --- | --- |
| `pytest` | one unit, one widget, one contract at a time | `make test`, CI matrix |
| `scripts/visual-check.py` | the pixels: non-blank surfaces, contrast, no tofu, baselines | `make visual`, CI |
| `scripts/qa-walk.py` | the product: a flow driven through the real widgets | `make qa`, CI |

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

The walk never uses the network, never captures a real window and never touches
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
