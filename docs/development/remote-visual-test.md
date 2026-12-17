# Remote visual test (level 3)

The offscreen visual gate renders the widgets in CI, and that is the level that blocks a
merge. It is not the same thing as *seeing the application on a real desktop*: the
compositor, the DPI scaling, the installed fonts and the font hinting are the machine's,
not the code's. Level 3 is the only check that exercises them, so it runs on a real
machine, in the logged-in session, with the same renderer the gate uses.

This page describes how it is done. It is part of the job: a PENDING report has to name
one of the reasons listed below, and "I could not reach a display over SSH" is not one of
them.

## Why a plain SSH invocation renders nothing

- **Windows.** `sshd` starts its children in session 0. Session 0 has no interactive
  window station, so a Qt process there creates windows nobody can see and grabs an empty
  surface. The application is not broken; it is simply in the wrong session.
- **Linux.** An SSH login has no `DBUS_SESSION_BUS_ADDRESS`, no `XDG_RUNTIME_DIR` and no
  `DISPLAY`/`WAYLAND_DISPLAY`. Qt cannot connect to the compositor, and without the session
  bus the desktop portals answer nothing.

Both are solved by *entering the logged-in session*, never by declaring the OS unsupported.

## Windows: a one-shot interactive task

`scripts/visual-remote-win.sh` runs from the development machine:

1. reads the host from `--host`, `BUILD_HOST_WIN` (or `BUILD_HOST`), `./.build.env` or
   `~/.config/coachhud/build.env` — all gitignored, so no host ever enters the repository;
2. checks that the checkout and its `.venv` exist in the build directory; the virtual
   environment has to be Python 3.12 or newer, because `pip` refuses the project on anything
   older and the script then reports `no venv at BUILD_DIR` instead of guessing;
3. checks that a desktop is actually logged in (an `explorer.exe` outside session 0);
4. copies a `.cmd` payload into the build directory and schedules it with
   `schtasks /create /tn <name> /tr <cmd> /sc once /st 23:59 /it /f`, then `schtasks /run`;
5. polls the exit code the payload wrote to disk — `schtasks`'s own message is localized, the
   exit code is not;
6. deletes the task, the payload and the temporary files on every exit path, and pulls the
   PNGs back into `artifacts/visual/remote-win-<timestamp>/` (gitignored).

Set `COACHHUD_BUILD_ENV` to point the scripts at one specific dotenv instead of the two default
locations, or to the empty string to read none: an automated run uses that to keep a developer's
local `.build.env` from changing its result.

```console
$ BUILD_HOST_WIN=<user>@<windows-host> scripts/visual-remote-win.sh
main-window: baseline difference 1.55 (tolerance 8.0)
toast: baseline difference 13.67 (tolerance 8.0)
toast: toast: differs from the baseline by 13.67 (a real display, reported not failed)
visual-remote-win: 32 PNGs in artifacts/visual/remote-win-20261214-201121
visual-remote-win: PASS
```

## The packaged build renders too

Level 3 that only ever ran from the checkout proved that the *checkout* draws correctly. The
artifact a user downloads is a frozen tree with no `scripts/` directory, so the renderer lives in
the package as `coachhud/visual/gate.py`: `scripts/visual-check.py` is a shim over it and
`coachhud --visual-check` is the same entry point from the binary. One renderer, two front doors.

Both helpers therefore take `--binary`:

```console
# the venv in the checkout: the routine run
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh

# the artifact a user downloads: what the release is smoked against
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh \
      --binary '$HOME/coachhud-build/dist/coachhud/coachhud'
$ scripts/visual-remote-win.sh --host <user>@<windows-host> \
      --binary 'D:\builds\dist\CoachHUD\CoachHUD.exe'
```

With `--binary` the payload runs `<binary> --visual-check --display --out <dir>` instead of the
venv interpreter, and the preflight checks that the executable exists rather than that the venv
does. Everything else is unchanged: same session mechanism, same exit codes, same artifact
pull-back, and `--update-baseline` is never passed to a packaged build — it renders and checks,
it never rewrites the reference images.

## Linux: the user's own scope

`scripts/visual-remote-linux.sh` does the same job with the mechanism that Linux has:

1. reads the host the same way, from `BUILD_HOST_LINUX` or the same files;
2. resolves the remote `$HOME` on the host itself instead of guessing a path;
3. asks logind for the user's graphical session (`loginctl list-sessions`,
   `loginctl show-session … -p Active -p Type -p Display -p WaylandDisplay`), so Wayland and
   X11 are both handled by what the session actually is. One user has several sessions — the
   manager session that `systemd --user` creates has no seat and no display — so the script
   picks the session that owns a seat, falls back to the user object for `Display` (GNOME on
   Wayland publishes it only there, as a bare number that needs its colon), and takes
   `wayland-0` from the runtime directory when logind has no `WaylandDisplay`;
4. runs the renderer through `systemd-run --user --scope` with `XDG_RUNTIME_DIR` and
   `DBUS_SESSION_BUS_ADDRESS` set for that user, which is what makes the compositor
   reachable from SSH;
5. copies the folder back into `artifacts/visual/remote-linux-<timestamp>/` and removes the
   payload and the temporary folder on the host.

## What is a gate and what is a report

The baseline PNGs are rendered **offscreen**. On a real desktop the panel is taller, the
toast differs, and the numbers move: that is the machine's fonts and DPI, and it is why
level 3 is a report and never a gate. `scripts/visual-check.py --display` therefore prints
a size mismatch and a pixel difference as *reported, not failed*, and keeps failing only on
the intrinsic checks — a blank surface, an impossible size, a glyph the font does not have.

Only level 1 (offscreen, in CI) can block a merge.

## Where a baseline comes from

A baseline is keyed `{surface}-{locale}-{platform_tag}.png`, where the tag is
`{sys.platform}-{machine}` (`linux-aarch64`, `win32-AMD64`, `linux-x86_64`). Fonts, DPI and font
hinting belong to the architecture, so a render is only ever diffed on the host that produced the
reference: a host with no baseline for its tag compares nothing and passes on the intrinsic checks
alone. That is correct, and the run now says so in one line instead of hiding it:

```console
visual-check: diffed 30 of 30 image(s) against linux-aarch64
visual-check: OK
```

```console
visual-check: 30 of 30 image(s) have no win32-AMD64 baseline, so they were checked for
blankness, contrast and tofu only — no diff ran
visual-check: this host has no win32-AMD64 baseline yet: render one with --update-baseline on the
reference desktop and commit it (docs/development/remote-visual-test.md)
```

The rules for the folder:

- only `en`, `it` and the pseudo-locale `en-XA` are diffed — a shipped translation is asserted, never
  compared, so adding a language costs no image;
- the set is produced with `scripts/visual-check.py --update-baseline` **offscreen** on the reference
  desktop at 1920×1080 and 100% scaling, then committed under `tests/visual/baseline/`;
- a host that owns a platform tag produces its own set through the helper, which is the documented
  refresh path: `scripts/visual-remote-win.sh --update-baseline` and
  `scripts/visual-remote-linux.sh --update-baseline` run the checkout renderer **offscreen** with
  `--update-baseline` on the host that owns the tag, copy back only the files matching that tag
  into `tests/visual/baseline/`, and restore the remote checkout afterwards so its next `--pull`
  stays fast-forwardable. It is deliberately offscreen: the reference set is the offscreen render
  the gate compares, and a display-rendered reference would break every offscreen run on the same
  platform tag. A packaged `--binary` run renders and checks, never rewrites references, so the
  flag is refused with it. On Linux that offscreen render pins `DejaVu Sans` through a temporary
  fontconfig file, which is the ubuntu runner's sans-serif: a newer desktop whose default is Noto
  Sans would otherwise write a reference no offscreen run on the runner can match;
- the folder is checked, not eyeballed: only the three diffed locales, only PNGs sitting directly in
  it, and the whole set under 12 MiB. A stray dump copied in is red;
- regenerating an image needs a justification in the commit message, because changing a reference
  silently retires the regression it was guarding;
- a run that writes baselines prints `wrote N baseline image(s) for <tag>` and must be reviewed as a
  diff of images, not merged unseen.

So a level-3 round on a host that has its own baselines reports real numbers, and the helpers print
the renderer's summary rather than only the skip:

```console
$ scripts/visual-remote-linux.sh --update-baseline
visual-remote-linux: 30 baseline image(s) pulled into tests/visual/baseline (linux-x86_64)
visual-check: wrote 30 baseline image(s) for linux-x86_64
visual-remote-linux: 90 PNGs in artifacts/visual/remote-linux-<timestamp>
visual-remote-linux: PASS
```

```console
$ scripts/visual-remote-linux.sh
visual-check: diffed 30 of 30 image(s) against linux-x86_64
visual-remote-linux: 90 PNGs in artifacts/visual/remote-linux-<timestamp>
visual-remote-linux: PASS
```

A tag appears the same way on the host that owns it: the Windows set is produced the next time that
OS is booted, and until then a Windows level-3 run says plainly that it diffed nothing.

## One language at a time

The default run renders the whole matrix: every shipped locale, then the pseudo-locale. That is
the right thing for a session that changed layout, but it is seven times the work when the
question is a single language — a German label that overflows, a Russian plural that reads
wrong. Both helpers take `--locale`, and it reaches the renderer on the host:

```console
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh --locale de-DE
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --locale ru-RU
```

The code is checked locally before anything is uploaded, against the shipped catalogs through
`coachhud.i18n` itself rather than a list repeated in a shell script: a typo is
`unknown locale 'xx-XX' (shipped: …)`, exit 1, and never a `dump failed` on the host. Without
`--locale` the run says `locale: (whole matrix)` and renders everything.

## The scripted walk rides in the same round

Level 3 proves the pixels. It does not prove that the widgets behind them still work: a renderer
draws fixed sample content, so a button that lost its handler or a tab that no longer constructs
renders perfectly. `scripts/qa-walk.py` is what closes that gap, and reaching a dual-boot host twice
for two questions is waste, so both helpers take `--walk`:

```console
$ BUILD_HOST_LINUX=<linux-host> scripts/visual-remote-linux.sh --walk
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --walk
```

The walk runs inside the same session, after the renderer, on the same display: `--display` there
means the real compositor, so the widgets are built by the real platform plugin and not by the
offscreen one. It arrives on the host as one more line of the payload — `systemd-run --user --scope`
on Linux, the one-shot `schtasks` task on Windows — and its artifacts (`walk.json` plus one
screenshot per step) travel back into `artifacts/qa/remote-<os>-<timestamp>/`.

Two rules make the round readable instead of ambiguous:

- the renderer's exit code is captured **before** the walk runs and stays the payload's contract, so
  a red renderer is never reported as a green walk and vice versa. Linux keeps it in `visual` and
  exits with it; Windows captures `%ERRORLEVEL%` into `VISUAL_RC` and writes that to the `.rc` file;
- a walk that does not exit `0` fails the round with `walk FAILED (exit N: <detail>)` and exit 1,
  naming the step that broke. The artifacts are pulled back anyway, because the failing step's
  screenshot is the evidence.

`--walk` needs the checkout — a packaged build ships no `scripts/` tree — so `--walk --binary` is
refused locally with exit 1 before anything is uploaded. A routine render never pays for the walk:
without the flag the payload does not mention `qa-walk.py` at all.

## The manual pass rides in the same round

The pixels and the widgets can both be green while the things a runner structurally cannot see are
still broken: real DPI scaling, an overlay over a real window, audible speech, a screen reader, the
compositor's own minimum size. `scripts/manual-pass.py` is the driver for those entries of
`tests/qa/manual.yaml`, and both `scripts/visual-remote-win.sh --manual` and
`scripts/visual-remote-linux.sh --manual` schedule it in the same interactive round as the renderer
and the walk:

```console
$ scripts/visual-remote-win.sh --host <user>@<windows-host> --manual
$ scripts/visual-remote-linux.sh --host <user>@<linux-host> --manual
```

Inside the logged-in session it builds the real widgets on the real display and writes one JSON
record plus its evidence — on Windows into `<BUILD_DIR>\manual-remote`, on Linux into
`<REPO>/manual-pass-remote` inside the user scope — and the Linux round pulls it back as
`artifacts/manual/remote-linux-<timestamp>/`. Each item is `pass`, `fail` or `pending` with a
reason from the shared vocabulary — `portal consent` is `other-os: down` on Windows and exercises
the real screenshot portal on Linux, while `real gameplay cadence` is always `no game available` —
and the round exits `0` when no item failed, `1` when one did, `3` when there is no real display or
no Qt runtime.

On Windows the overlay check raises its synthetic Notepad target topmost without activating it,
shows the panel and asserts that the foreground window did not change, measures contrast over a
bright scene, flicker and the panel's click-through style, then closes the window and restores the
desktop. On Linux the same round opens one synthetic `xterm` when it is installed and kills it on
every exit path: on X11 the driver checks the input focus, the window flags and the overlay's
XShape input shape (zero input rectangles means clicks reach the window below), and on Wayland it
measures the panel's own rendering and leaves placement to the compositor. The Linux evidence is
the AT-SPI tree (`atspi-tree.json`), the espeak-ng WAV files, the screenshot portal round-trip and
the overlay grabs. The driver needs the checkout (a packaged build ships no `scripts/` tree), so
`--manual --binary` is refused locally like `--walk --binary` on both operating systems. Its
artifacts travel back into `artifacts/manual/remote-<os>-<timestamp>/`; a failing manual item fails
the round with `manual FAILED (exit N)` and the log is pulled back as evidence.

## Exit codes and PENDING reasons

Both scripts follow the project convention: `0` PASS, `3` PENDING, `1` a setup error.

PENDING is allowed only for these reasons, printed verbatim:

| Reason | What it means |
| --- | --- |
| `other-os: down` | Dual boot: that OS is not the one running on the host right now |
| `no interactive session` | Nobody is logged in, the session is locked, or the task would not start in it |
| `no venv at BUILD_DIR` | The checkout is there but not installed: run the remote build first |
| `portal denied` | The compositor refused the session, so the renderer could not run |
| `dump failed` | The renderer ran and failed: the last 20 log lines are printed on stderr |

A missing host, a failed copy or a checkout that will not fast-forward is a setup error
(`1`), never a PENDING.

## The capture probe goes through the same door

`scripts/probe-remote-win.sh` and `scripts/probe-remote-linux.sh` belong to the same harness
group and solve the same problem: the live capture probe has to run in the session, not in the
SSH login. On Windows that is the one-shot interactive task; on Linux it is the logind lookup
plus `systemd-run --user --scope`. The Linux probe opens one `xterm` as its synthetic target on
X11 (the Linux entry of `probe.synthetic_targets`) and uses the portal screen source on Wayland,
closes the window on every exit path, and
removes its payloads on the host. Its PENDING reasons and exit codes are documented in
[the live probe](../capture/live-probe.md#the-same-probe-on-a-linux-host-over-ssh).

## What the scripts never do

They never install anything, never change DPI or resolution, never lock or unlock the
session, never launch or foreground a game, and never leave a task, a payload or a window
behind. The desktop is left exactly as it was found.
