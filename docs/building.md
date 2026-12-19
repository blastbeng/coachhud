# Building the binaries

CoachHUD ships as a **onedir** tree built with PyInstaller: `CoachHUD.exe` on Windows and
`coachhud` on Linux, each with its own interpreter and its own copy of the package data. There is
no installer and no elevation prompt — unzip, run, done. Both build scripts use the single
`.venv` at the repository root; nothing is installed globally.

## What ends up inside

- the package: provider catalog TOMLs, themes, the default prompt and the i18n catalogs;
- `sqlite-vec` with its `vec0.so` extension, so the local memory store works out of the box;
- the MCP client transports (`stdio`, `sse`, `streamable_http`);
- Qt: only the modules the interface imports.

The console is kept on the executable on purpose: `--doctor`, `--providers`, `--mcp`,
`--self-test` and `--visual-check` are documented ways to inspect a build, and a windowed process
would print them nowhere. The GUI needs no terminal.

## Which interpreter

`requires-python` is 3.12 and newer, and CI builds the spec on 3.12, 3.13 and 3.14 for both
platforms: the archives in a release come from 3.12, the other two prove that an interpreter bump
still yields a tree that starts. A missing wheel for the newest Python therefore fails a build job
instead of surfacing on release day.

The spec does not trust the standard PyInstaller hooks for the extension modules' private
libraries. It resolves what `_ctypes`, `_sqlite3`, `_ssl`, `_hashlib`, `_lzma` and friends
actually import, and bundles whatever ships inside the interpreter's own prefix. On a python.org
interpreter that is `DLLs`; under conda the same files live in `Library\bin`, and the standard
hooks miss them — the executable then starts and dies with `DLL load failed while importing
_ctypes`. System DLLs are never copied: they stay on the system.

## Linux

```sh
scripts/dev-env.sh          # once: the .venv, dev and packaging extras
scripts/build-linux.sh
```

The script runs PyInstaller against `packaging/coachhud.spec`, then executes
`dist/coachhud/coachhud --self-test` and refuses to pack when a check fails. On success it writes
`dist/coachhud-linux-x64.tar.gz` and a `SHA256SUMS` next to it:

```sh
tar -xf dist/coachhud-linux-x64.tar.gz
./coachhud/coachhud
```

An onedir tree is about 230 MB, the tarball about 90 MB; Qt is most of it. That is the cost of a
self-contained build with no system dependencies.

## Windows

```powershell
pwsh scripts/dev-env.ps1     # once
pwsh scripts/build-exe.ps1
```

The same spec, the same gate: the script builds `dist\CoachHUD\CoachHUD.exe`, runs it with
`--self-test`, and on a zero exit code packs `dist\coachhud-win64.zip` with its `SHA256SUMS`.
Extract it anywhere outside `Program Files` and run `CoachHUD.exe`.

Signing is best-effort and never a gate. The Windows job of `build.yml` signs
`dist\CoachHUD\CoachHUD.exe` with `signtool` when the repository secrets
`WINDOWS_SIGNING_PFX_BASE64` (a base64 `.pfx`) and `WINDOWS_SIGNING_PFX_PASSWORD` are
configured; without them, or when `signtool` is missing or fails, the step prints a line and
the unsigned archive still ships. Local builds stay unsigned.

## Local and remote builds

`scripts/build-local.sh` builds for the machine you are on: Linux runs `build-linux.sh`, Git Bash
on Windows runs `build-exe.ps1`. On macOS it stops with a clear message, because there is no macOS
release target.

Building the binary on a real host of either OS is one script with three targets:

```sh
BUILD_HOST=<windows-host> scripts/build-remote.sh win   --ref main
BUILD_HOST_LINUX=<linux-host> scripts/build-remote.sh linux --ref main
scripts/build-remote.sh auto --ref main
```

The host comes from the environment (`BUILD_HOST_WIN`, `BUILD_HOST_LINUX`, or `BUILD_HOST`, which
either role accepts), `.build.env` or `~/.config/coachhud/build.env` — both gitignored — and never
enters the repository. `auto` exists because the two hosts are one dual-boot machine: it probes both,
sequentially and with short timeouts, and builds on the one that answers. No host up is
`SKIP: no host up`, exit 3, `REMOTE: pending`; both answering is `AMBIGUOUS`, exit 1, and nothing is
chosen — one machine cannot be booted twice. A refused credential or a closed port means the other OS
is booted, which is that same reported skip and never an error.

The two rounds keep everything under the build directory — the checkout, the `.venv`, the artefacts
and the logs — and upload a payload that is deleted on every exit path:

- **Windows** (`G:\coachhud-build`, `%TEMP%\coachhud-build` when the `G:` drive is missing) runs
  `scripts/check.ps1`, `build-exe.ps1` and the packaged `--self-test`/`--doctor`, then collects
  `coachhud-win64.zip` and `SHA256SUMS` into `dist/remote-win64/`.
- **Linux** (`$HOME/coachhud-build`) adopts or creates the workspace, builds its own `.venv`,
  installs `-e ".[dev,packaging]"` there, runs `scripts/run_steps.py all`, `scripts/build-linux.sh`
  and `dist/coachhud/coachhud --doctor`, then collects `coachhud-linux-x64.tar.gz` and `SHA256SUMS`
  into `dist/remote-linux-x64/`.

An unreachable host is a reported skip — `SKIP: host unreachable`, exit 3, `REMOTE: pending` — never
a silent success. `--dry-run` prints the host and the exact payload without uploading anything, which
is how the whole shape is tested offline.

The Linux payload checks the interpreter before anything else and refuses to install one: a host with
only Python 3.11 prints `SKIP: Python 3.12+ is required; …`, `REMOTE: pending`, exit 3, because
installing packages on the test machine is out of bounds.

Set `COACHHUD_BUILD_ENV` to point the scripts at one specific dotenv instead of the two default
locations, or to the empty string to read none: an automated run uses that to keep a developer's
local `.build.env` from changing its result.

Two things the script does not assume about a stock Windows host. It copies the payload over and
runs it with `powershell -File` instead of streaming it into `powershell -Command -`, because Windows
PowerShell 5.1 answers a piped script with `ReadLine method not supported` and executes nothing;
and it uses `pwsh` for `check.ps1`/`build-exe.ps1` only when PowerShell 7 is already installed. It
also refuses to build a workspace left behind by an interrupted run — it adopts it — and it checks
the interpreter before anything else: a host with only Python 3.11 prints
`SKIP: Python 3.12+ is required; this host has 3.11.9 …`, `REMOTE: pending`, exit 3. Installing an
interpreter on the Windows machine is out of bounds, so the round is reported pending and the same
code is still verified by the Windows job in CI.

## The smoke test

`--self-test` is deterministic, headless and offline: schema defaults and round-trip, migrations,
safe mode, the online-profile guard, the echo provider, the fake grabber, the picker model, the
triggers, the delivery channels, redaction, the prompt gate, the pipeline, search, memory and MCP
fakes, and the offline doctor. It pins itself to throwaway config and data directories for the run,
so it never touches the user's `~/.config/coachhud` or `~/.local/share/coachhud`. It is the same
check the gate runs from source, so a build that starts is a build that works.

```sh
dist/coachhud/coachhud --self-test   # 22/22 checks passed
dist/coachhud/coachhud --doctor
dist/coachhud/coachhud --visual-check --visual-out /tmp/coachhud-visual
```

`--visual-check` renders the same surfaces the gate renders — the window, the settings dialog,
the local model page, the walkthrough, the picker, the overlay panel and the toast — straight from
the packaged build, because the renderer lives in the package (`coachhud/visual/gate.py`) rather
than in `scripts/`. On a build machine that is the quickest way to see the artifact draw; on a real
desktop it is what level 3 runs, through `scripts/visual-remote-*.sh --binary`. A packaged build
never rewrites the reference images: `--update-baseline` stays a checkout-only action.

## Icons

The icon is painted from the shipped theme tokens, so it follows the default theme (`coachhud-dark`) instead of
carrying its own palette. Regenerate the committed files after a token change:

```sh
.venv/bin/python scripts/make-icons.py
```

That writes `packaging/icons/coachhud.png` (256 × 256) and `packaging/icons/coachhud.ico`
(16 → 256). A test fails when the committed PNG no longer matches what the generator produces.

## Artefacts are never committed

`dist/` and `build/` are gitignored, and the release workflow builds them from a tag instead of
storing binaries in the repository. The build runs inside the project environment only: if
`scripts/require-venv.py` fails, the script stops before PyInstaller starts.
