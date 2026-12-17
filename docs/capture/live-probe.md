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
  at a ban appeal;
- windows that belong to an `online` profile — matched by its game name, or by the stored capture
  identity when the active profile is `online` — because an `online` profile is excluded from
  every automated validation, allowlist or not.

`capture.probe_allowlist` narrows the list further: put process names or title substrings in
it and only matching windows are offered. Leaving it empty offers every ordinary application
window that passed the filters above, and the choice is still yours.

The Window page holds that allowlist as a list you add to and remove from with the mouse, and
it refuses an entry that is a path (`/usr/bin/xterm`, `C:\Windows\notepad.exe`) or a wildcard
(`note*`): those would be stored and then match nothing for the rest of the profile's life. An
entry with a colon is fine — game titles use them. A hand-written `config.toml` goes through
the same rule, and an allowlist that survives with no usable entry stays a filter that offers
nothing rather than widening to every window on its own.

`probe.synthetic_targets` is the other side of the same filter: the declared synthetic windows
the test harness may open so capture can be validated with no game running. Its default is
`notepad` on Windows and `xterm` on Linux — those two names are the whole list the harness is
allowed to create — and the probe offers a window owned by one of them whether the allowlist
is empty or not. Matching is on the process name, never on the title, and every safety filter
above still wins: an anti-cheat window, an `online` profile's window, CoachHUD's own window and
a shell window are never offered, declared or not.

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

## The same probe on a Windows host, over SSH

A Windows box reached through SSH is not a desktop: `sshd` runs its children in **session 0**,
which has no interactive window station, so a process started that way sees no windows and the
probe can only report `PENDING (no candidate window)`. The repository therefore carries the
helper that does it properly:

```sh
BUILD_HOST_WIN=<user>@<windows-host> scripts/probe-remote-win.sh
scripts/probe-remote-win.sh --host <user>@<windows-host> --window mspaint.exe --match Paint
scripts/probe-remote-win.sh  # --dry-run right after the host line
```

What it does, in order: checks the host answers, checks there is a checkout with a `.venv`
under `WIN_BUILD_DIR` (`G:\coachhud-build` by default), copies a one-shot `.cmd` there,
creates a task with `/it` so it runs **inside your own desktop session**, runs it, waits for the
report, prints it, and then deletes the task, the `.cmd` and the test window on every exit path.

The test window is `notepad.exe` by default; `--window`/`--match` change the process that is
opened and the substring the probe uses to find it. Nothing is installed, nothing is elevated,
and no game is ever started: the script opens a plain application window, probes that, and
closes it.

Exit codes: `0` PASS, `3` PENDING (host down, no report, or the probe itself pending), `1` setup
error with the exact reason. The host and the user are **never** in the repository: they come
from `--host`, `BUILD_HOST_WIN`/`BUILD_HOST`, `./.build.env` or `~/.config/coachhud/build.env`,
all gitignored — the same convention as `scripts/build-remote.sh`.

Set `COACHHUD_BUILD_ENV` to point the scripts at one specific dotenv instead of the two default
locations, or to the empty string to read none: an automated run uses that to keep a developer's
local `.build.env` from changing its result.

The last run on a real Windows 11 desktop, verbatim — that machine still had the old
`capture.max_width = 1280` (today's default is 1920, which keeps small HUD text
readable):

```
  frame: 1280x682 from windows_capture
  not blank: pixel deviation 13.1
  width 1280 <= 1280 cap
  client area matches the window (1908x1017)
  pipeline: frame accepted, echo answer returned
capture-probe: PASS (window: Notepad.exe)
```

## The same probe on a Linux host, over SSH

An SSH login on Linux is not a desktop either: there is no `DBUS_SESSION_BUS_ADDRESS`, no
`XDG_RUNTIME_DIR` and no `DISPLAY`/`WAYLAND_DISPLAY`, so the process sees no window and cannot
reach the portals. `scripts/probe-remote-linux.sh` enters the session instead of giving up:

```sh
BUILD_HOST_LINUX=<user>@<linux-host> scripts/probe-remote-linux.sh
scripts/probe-remote-linux.sh --host <user>@<linux-host> --window xterm --match xterm
scripts/probe-remote-linux.sh --dry-run   # show both payloads, run nothing
```

What it does, in order: checks the host answers, checks the checkout and its `.venv` under
`LINUX_BUILD_DIR` (`$HOME/coachhud-build` by default, resolved on the host itself), asks logind
for your graphical session (`loginctl show-session … -p Active -p Type -p Display -p
WaylandDisplay`), copies two payloads there, and runs the probe inside your own user scope with
`systemd-run --user --scope`, which is where the display actually lives.

The synthetic window follows the session. On **X11** it opens exactly one `xterm`, waits until
the app's own enumeration sees it, probes that window, and kills it again on every exit path —
errors included. On **Wayland** no window is opened and none is needed: the compositor does not
expose other applications' windows, so the target is the portal screen source (`portal:screen`)
and the region is the one the configuration already chose. It is a terminal, never a game;
nothing is installed, nothing is elevated, no launcher URI is used.

Exit codes: `0` PASS, `3` PENDING, `1` setup error. PENDING is printed verbatim as
`probe-remote-linux: PENDING (<reason>)`, with one of `other-os: down`,
`no interactive session`, `no venv at BUILD_DIR`, `portal denied`, `probe pending` — and the
probe's own report is printed above it, so the reason a human needs is never lost. A host
without `xterm` is a setup error with the hint, not a PENDING.

On a host with no logged-in desktop — the usual state of a build box — the honest answer is one
line, and the payloads are removed on the way out:

```
probe-remote-linux: PENDING (no interactive session)
```

## Turn it on once

The first run prints a one-paragraph notice, because reading a window is a real action. Record
that you read it with:

```sh
coachhud --set capture.probe_consent=true
```

The Window page stores the same flag when you confirm a probe there, and it writes it at once
rather than on the next Save: the run that granted the consent is the run that records it. The
same page shows the state in words, offers **Withdraw consent** in one click, and writes the
withdrawal the same way — the next probe shows the notice again. Consent is an acknowledgement,
not a licence to capture by itself: every run still needs a window you named.
`coachhud --doctor` reports the acknowledgement and the allowlist it would apply, so a support
question about a probe starts from the same line you already have.
