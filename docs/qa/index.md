# Quality assurance: what is proved, and how to read it

CoachHUD is proved in layers, and each layer answers a different question. This page is the
map: which gate answers what, where its evidence lives, and which part of the product no
machine here can prove at all.

The short version: the automated gates run in GitHub Actions on every push, the manual pass
runs on a real desktop, and the session report quotes a line from each.

## The layers

| Layer | Question it answers | Where it runs |
| --- | --- | --- |
| `run_steps.py` chain | Does the project build, lint, translate, self-test, doctor, render and document itself? | GitHub Actions, `ci.yml` |
| `tests/qa/capabilities.yaml` | Is every user-visible capability proved by a test that exists? | `ci.yml`, `test` and `qa` jobs |
| `tests/qa/test_qa_reachability.py` | Can every screen be reached by keyboard, and is any enabled button a no-op? | `ci.yml`, `test` and `qa` jobs |
| `tests/qa/test_qa_strings.py` | Does every visible string come from a translated key, and does that key exist? | `ci.yml`, `test` and `qa` jobs |
| `scripts/visual-check.py` | Do the surfaces paint, with contrast and without tofu, in every shipped locale? | `ci.yml`, `app` job and Windows `test` (offscreen) plus `test-x11` (level 2 under Xvfb); level 3 on a real desktop |
| `scripts/qa-walk.py` | Does the whole user flow work when the widgets are actually driven? | `ci.yml`, `qa` job (offscreen) and `test-x11` (level 2 under Xvfb); level 3 on a real desktop |
| `tests/qa/manual.yaml` | What needs a real desktop, a screen reader or speakers? | A real desktop, once per session |

## The capability inventory

`tests/qa/capabilities.yaml` is the product's own ledger. Every entry is one capability a
user can observe, with the milestone that shipped it, the tests that prove it, and a state:

- `works` — a test names it and that test passes;
- `partial` — some of it works, and a GitHub issue names the missing part;
- `broken` — it exists and does not work, tracked by an issue;
- `missing` — it does not exist, tracked by an issue.

The gate fails when an entry has no proving test, when a named test does not exist, when a
walkthrough step was renamed, or when a state that is not `works` has no issue number. So the
inventory cannot drift into a wish list: it is either true or red.

The report line is counted from the same file:

```
qa: <n> capabilities, <w> works, <p> partial, <b> broken, <m> missing
```

`scripts/qa-walk.py` writes its own evidence next to it — one PNG per step and
`artifacts/qa/walk.json` — and `artifacts/` is never committed.

## The string gate

Rendering correctly is not translating. A label built from a literal looks perfect in
English and ships that English sentence in every locale, and a pixel comparison per locale
would call it consistent. The gate closes that from the source: no widget text, tooltip,
title, tab label or placeholder may be a prose literal, and every key the code asks for must
exist in the English catalogue. Both directions are read from the AST, so a literal in a
comment or a docstring is not a false positive.

## The manual pass

Some things a runner cannot prove and this page cannot fake: real DPI scaling, an overlay
over a running game, audible speech, the portal's consent dialog, a screen reader, the
minimum window size, and the cadence of advice over a live title. They are recorded in
`tests/qa/manual.yaml`, one entry per item:

| Item | What it checks |
| --- | --- |
| `dpi_scaling` | 100%, 125% and 150%: text not clipped, overlay aligned to the window, picker readable |
| `overlay_over_a_window` | Readable over a bright scene, no flicker, clicks reach the window below |
| `audible_tts` | Speech in the interface language, and instant mute |
| `portal_consent` | The portal dialog accepted once and remembered, the refusal explained in plain words |
| `screen_reader` | Navigation of the main window and the settings without a pointer |
| `minimum_size` | Resize to the minimum and back: no truncated control, no overlapping label |
| `real_gameplay_cadence` | Advice when the scene changes, silence when it does not, legible and useful |

Each entry has one of three states:

- `pass` — checked on the booted host in its interactive session, and it worked;
- `fail` — checked and broken: a defect, fixed with a regression test;
- `pending` — not checked this session, and `reason` quotes one of the shared PENDING
  strings verbatim: `no game available`, `other-os: down`, `no model installed` or
  `no footage available`.

The session report quotes `manual: <k>/7 pass`. An item that is not `pass` stays visible as
not `pass`: it is never quietly dropped, and `tests/qa/test_qa_manual.py` fails when a
pending reason is invented prose instead of one of those four strings.

`scripts/manual-pass.py` gathers the machine-checkable evidence for these items inside the
logged-in session — `scripts/visual-remote-win.sh --manual` and
`scripts/visual-remote-linux.sh --manual` schedule it in the same interactive round as the renderer
and the walk — and writes `manual-pass.json` plus its evidence into the pulled-back
`artifacts/manual/remote-<os>-<timestamp>/` directory. On Windows the evidence is the screenshots,
the SAPI WAV files and the UI Automation dump; on Linux it is the AT-SPI tree
(`atspi-tree.json`), the espeak-ng WAV files, the screenshot portal round-trip and, on X11, the
overlay's XShape input shape proving clicks pass through (on Wayland the panel's own rendering is
measured and the placement stays with the compositor). The Linux round opens one synthetic `xterm`
when it is installed and kills it on every exit path. The YAML record is updated from that run,
never from memory.

## The layout gate

`minimum_size` used to be manual in full. The half of it that breaks first does not need a
display: a minimum size smaller than what the pages ask for makes every page scroll
sideways, and a minimum wider than the screen puts the right-hand controls out of reach.
`tests/qa/test_qa_layout.py` renders the whole settings dialog offscreen, at its own minimum
size, in every shipped locale, and fails when a metric says the user cannot see the
controls — a page that scrolls sideways in the reference language, a caption or button
narrower than the text it draws, or a dialog minimum wider than a 1024-wide laptop screen.
What stays manual is the part a runner cannot answer: real DPI, real fonts and the
compositor.

## Reading a run

1. Open the `ci.yml` run for the commit you care about and check the per-job conclusions —
   `quality`, `i18n`, `test` (ubuntu and windows), `test-x11`, `deps-drift`, `docs`, `hygiene`,
   `app`, `qa`, `security` and `all-green`. A local `make check` is a guard against a typo
   on a development machine, never the proof: the chain is the workflow.
2. In the run's artifacts, `artifacts/qa/walk.json` lists every walkthrough step with its
   outcome and its screenshot name, and the level-2 visual render and display walk live in
   the `display-x11` artifact (`artifacts/visual/display` and `artifacts/qa/display`).
3. The capability counts and the manual line come from the two YAML files above; the report
   quotes them, and any `partial`, `broken` or `missing` entry is quoted with its issue
   number.

Anything that is not in one of these layers is not proved, and the report says so instead of
implying it.
