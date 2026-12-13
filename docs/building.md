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

The console is kept on the executable on purpose: `--doctor`, `--providers`, `--mcp` and
`--self-test` are documented ways to inspect a build, and a windowed process would print them
nowhere. The GUI needs no terminal.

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

## The smoke test

`--self-test` is deterministic, headless and offline: schema defaults and round-trip, migrations,
safe mode, the online-profile guard, the echo provider, the fake grabber, the picker model, the
triggers, the delivery channels, redaction, the prompt gate, the pipeline, search, memory and MCP
fakes, and the offline doctor. It is the same check the gate runs from source, so a build that
starts is a build that works.

```sh
dist/coachhud/coachhud --self-test   # 19/19 checks passed
dist/coachhud/coachhud --doctor
```

## Icons

The icon is painted from the shipped theme tokens, so it follows `visual-studio-dark` instead of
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
