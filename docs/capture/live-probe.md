# Live capture probe and consent

The gates never touch your screen: every automated check uses the `fake` backend and fixture
frames, so CI is deterministic and no test depends on a game being open. The live probe is the
other half of that promise — the one way to prove that a **real** window, on a **real** desktop,
actually goes through the capture path, without turning that proof into a blocker.

It is opportunistic by design. When it cannot run it says why and nothing else happens; it is
never red, never retried in a loop and never the reason a build fails.

## Nothing is captured without your choice

A probe run with no explicit window captures nothing at all:

- on the command line, `--capture-probe` lists the windows it could read and stops;
- with `--probe-window <substring>` you name the window yourself — a native handle, or a
  substring of the title, process or window class;
- in the Window page, **Probe capture…** asks you to pick one window from the same list.

Choosing the window *is* the consent. Nothing is selected automatically, and the app never
falls back to "the whole screen" when the name does not match.

## The candidate list

Every window on the desktop is not a candidate. The list keeps visible, non-minimized windows
and drops:

- the desktop, panels, docks and shell helpers (`explorer`, `gnome-shell`, `plasmashell`,
  `kwin_*`, `xfce4-panel`, `waybar`, …);
- CoachHUD's own windows, matched by process name and by title;
- windows owned by a known **kernel anti-cheat** process (`EasyAntiCheat.exe`, `BEService.exe`,
  `vgc.exe`, `GameMon64.des`, `xhunter1.sys`, `FACEIT`, `ESEA`, `PunkBuster`, `mhyprot`, …) —
  dropped with one quiet log line, because a probe must never be the reason someone is looking
  at a ban appeal.

`capture.probe_allowlist` narrows the list further: put process names or title substrings in
it and only matching windows are offered. Leaving it empty offers every ordinary application
window that passed the filters above, and the choice is still yours.

Honest limit: the probe sees a window owner, not a loaded driver. A game that never shows an
anti-cheat process cannot be told apart from a game without one at this level, so the fair-play
rules still apply to you: probe a single-player game, and read [Fair play](../fair-play.md).

## What the run does

1. Lists the windows and builds the candidate list described above.
2. Reads exactly one frame of the window you named, through the backend the session uses —
   `windows_capture` on Windows, `mss` on X11, the desktop portal on Wayland.
3. Asserts on that frame:
   - it is not blank (a flat colour means an exclusive-fullscreen, DRM-protected or locked
     window, and the report says so);
   - its width respects `capture.max_width`;
   - it matches the window's client rectangle, by width and by aspect ratio;
4. Pushes the frame through the real pipeline with the **`echo` provider**, on a copy of the
   configuration with delivery, search, memory and MCP switched off. The frame reaches the
   model layer, the answer is generated locally, and nothing leaves the machine.
5. Throws the frame away.

No launch, no foregrounding, no window activation: the probe only attaches to a window that is
already there. There is no launcher code in the app at all, and the hygiene gate fails the
build if one appears.

## Where the frame goes, and how it is deleted

By default nowhere. The frame lives in memory for the length of the run and is discarded. The
only mode that writes an image is `--debug-capture`, which keeps it in
`artifacts/capture-probe/` — gitignored, purged at the start of every run, never attached to a
release:

```sh
coachhud --capture-probe --probe-window Arena --debug-capture
```

## The report

One line, always the same shape:

```
capture-probe: PASS (window: game.exe)
capture-probe: PENDING (no candidate window (nothing visible matches; see --list-windows))
capture-probe: PENDING (no window confirmed — pass --probe-window <title-substring> or use the probe button in the Window page; nothing was captured)
capture-probe: PENDING (blank frame: the window-capture API returned one flat colour …)
capture-probe: PENDING (no candidate matches 'Arena' (candidates: …))
```

`PASS` means a real frame was read from a real window, matched the window it claims to be,
and survived the local pipeline. `PENDING` carries the exact reason, which is the useful part
of an issue report.

## Turn it on once

The first run prints a one-paragraph notice, because reading a window is a real action. Record
that you read it with:

```sh
coachhud --set capture.probe_consent=true
```

The Window page stores the same flag when you confirm a probe there. It is an
acknowledgement, not a licence to capture by itself: every run still needs a window you named.
`coachhud --doctor` reports the acknowledgement and the allowlist it would apply, so a support
question about a probe starts from the same line you already have.
