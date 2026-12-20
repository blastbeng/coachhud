# Release history

Every release is a tag `vX.Y.Z` on `main`. The Build workflow compiles the two onedir archives,
smoke-tests each with `--self-test` and `--doctor`, and attaches `coachhud-win64.zip`,
`coachhud-linux-x64.tar.gz` and `SHA256SUMS` to the GitHub release. The changelog is the source of
truth for details: [CHANGELOG.md](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md).

| Version | Theme | Highlights |
| --- | --- | --- |
| [1.50.3](https://github.com/blastbeng/coachhud/releases/tag/v1.50.3) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.50.2](https://github.com/blastbeng/coachhud/releases/tag/v1.50.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.50.1](https://github.com/blastbeng/coachhud/releases/tag/v1.50.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.50.0](https://github.com/blastbeng/coachhud/releases/tag/v1.50.0) | Doctor | `--doctor` prints the resolved answer language and the layer that chose it, with tests and the troubleshooting page |
| [1.49.0](https://github.com/blastbeng/coachhud/releases/tag/v1.49.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.48.2](https://github.com/blastbeng/coachhud/releases/tag/v1.48.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.48.1](https://github.com/blastbeng/coachhud/releases/tag/v1.48.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.48.0](https://github.com/blastbeng/coachhud/releases/tag/v1.48.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.47.0](https://github.com/blastbeng/coachhud/releases/tag/v1.47.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.46.0](https://github.com/blastbeng/coachhud/releases/tag/v1.46.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.45.5](https://github.com/blastbeng/coachhud/releases/tag/v1.45.5) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.45.4](https://github.com/blastbeng/coachhud/releases/tag/v1.45.4) | Testing and build | The self-test runs in throwaway directories and closes every store; Windows signing stays best-effort |
| [1.45.3](https://github.com/blastbeng/coachhud/releases/tag/v1.45.3) | Capture config | The no-op client-area-only capture toggle is removed and old configurations migrate cleanly |
| [1.45.2](https://github.com/blastbeng/coachhud/releases/tag/v1.45.2) | Delivery | Toasts get their own background opacity setting, documented next to their font settings |
| [1.45.1](https://github.com/blastbeng/coachhud/releases/tag/v1.45.1) | Delivery | Toasts take their own font family and size settings, falling back to the panel when empty or 0 |
| [1.45.0](https://github.com/blastbeng/coachhud/releases/tag/v1.45.0) | Coaching | Debounced tick changes and a visible-text change gate under the pixel threshold (#110, #111) |
| [1.44.7](https://github.com/blastbeng/coachhud/releases/tag/v1.44.7) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.6](https://github.com/blastbeng/coachhud/releases/tag/v1.44.6) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.5](https://github.com/blastbeng/coachhud/releases/tag/v1.44.5) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.4](https://github.com/blastbeng/coachhud/releases/tag/v1.44.4) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.3](https://github.com/blastbeng/coachhud/releases/tag/v1.44.3) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.2](https://github.com/blastbeng/coachhud/releases/tag/v1.44.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.1](https://github.com/blastbeng/coachhud/releases/tag/v1.44.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.44.0](https://github.com/blastbeng/coachhud/releases/tag/v1.44.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.43.1](https://github.com/blastbeng/coachhud/releases/tag/v1.43.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.43.0](https://github.com/blastbeng/coachhud/releases/tag/v1.43.0) | Accessibility | Per-profile voice and speech rate overrides on the Voice page, stored in `[profiles.<name>.tts]` and resolved before the per-language voice map |
| [1.42.2](https://github.com/blastbeng/coachhud/releases/tag/v1.42.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.42.1](https://github.com/blastbeng/coachhud/releases/tag/v1.42.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.42.0](https://github.com/blastbeng/coachhud/releases/tag/v1.42.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.41.1](https://github.com/blastbeng/coachhud/releases/tag/v1.41.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.41.0](https://github.com/blastbeng/coachhud/releases/tag/v1.41.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.40.1](https://github.com/blastbeng/coachhud/releases/tag/v1.40.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.40.0](https://github.com/blastbeng/coachhud/releases/tag/v1.40.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.5](https://github.com/blastbeng/coachhud/releases/tag/v1.39.5) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.4](https://github.com/blastbeng/coachhud/releases/tag/v1.39.4) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.3](https://github.com/blastbeng/coachhud/releases/tag/v1.39.3) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.2](https://github.com/blastbeng/coachhud/releases/tag/v1.39.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.1](https://github.com/blastbeng/coachhud/releases/tag/v1.39.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.39.0](https://github.com/blastbeng/coachhud/releases/tag/v1.39.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.38.2](https://github.com/blastbeng/coachhud/releases/tag/v1.38.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.38.1](https://github.com/blastbeng/coachhud/releases/tag/v1.38.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.38.0](https://github.com/blastbeng/coachhud/releases/tag/v1.38.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.37.1](https://github.com/blastbeng/coachhud/releases/tag/v1.37.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.37.0](https://github.com/blastbeng/coachhud/releases/tag/v1.37.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.36.1](https://github.com/blastbeng/coachhud/releases/tag/v1.36.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.36.0](https://github.com/blastbeng/coachhud/releases/tag/v1.36.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.35.1](https://github.com/blastbeng/coachhud/releases/tag/v1.35.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.35.0](https://github.com/blastbeng/coachhud/releases/tag/v1.35.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.34.0](https://github.com/blastbeng/coachhud/releases/tag/v1.34.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.33.0](https://github.com/blastbeng/coachhud/releases/tag/v1.33.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.32.0](https://github.com/blastbeng/coachhud/releases/tag/v1.32.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.31.0](https://github.com/blastbeng/coachhud/releases/tag/v1.31.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.30.1](https://github.com/blastbeng/coachhud/releases/tag/v1.30.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.30.0](https://github.com/blastbeng/coachhud/releases/tag/v1.30.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.29.0](https://github.com/blastbeng/coachhud/releases/tag/v1.29.0) | Coaching | The accelerator exists on Linux, through `XGrabKey` on X11 or the desktop's `GlobalShortcuts` portal on Wayland; the voice starts with the first sentence instead of the last; a channel can be kept quiet for the coach while an ask still uses it; the capture probe's allowlist and consent are controls on the Capture page |
| [1.28.0](https://github.com/blastbeng/coachhud/releases/tag/v1.28.0) | Coaching | Privacy masks drawn with the mouse on the Capture page and counted by `--doctor`; `triggers.stop_hotkey` silences the voice from behind the game; the ask box corrects the last advisory into a learned fact; the first run gives search a SearXNG backend instead of promising one |
| [1.27.0](https://github.com/blastbeng/coachhud/releases/tag/v1.27.0) | Quality | The voice can be auditioned from the Voice tab; `coachhud --profiles rename` carries a profile's knowledge to its new id; a usage error is exit 1; a source-level string gate and a tracked manual pass |
| [1.26.0](https://github.com/blastbeng/coachhud/releases/tag/v1.26.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.25.0](https://github.com/blastbeng/coachhud/releases/tag/v1.25.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.24.0](https://github.com/blastbeng/coachhud/releases/tag/v1.24.0) | Learning | The correction has a face: correct a stored advice in the History panel and "What the coach learned" lists, edits and forgets the facts; a provider declares whether it can speak, and the docs gate no longer mistakes a module constant for a config key |
| [1.23.0](https://github.com/blastbeng/coachhud/releases/tag/v1.23.0) | Coaching | Learned facts: scoped per game and per session, carried by `{{learned}}`, an advice that contradicts one is suppressed, `coachhud --learned` prints them |
| [1.22.0](https://github.com/blastbeng/coachhud/releases/tag/v1.22.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.21.1](https://github.com/blastbeng/coachhud/releases/tag/v1.21.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.21.0](https://github.com/blastbeng/coachhud/releases/tag/v1.21.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.20.2](https://github.com/blastbeng/coachhud/releases/tag/v1.20.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.20.1](https://github.com/blastbeng/coachhud/releases/tag/v1.20.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.20.0](https://github.com/blastbeng/coachhud/releases/tag/v1.20.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.19.0](https://github.com/blastbeng/coachhud/releases/tag/v1.19.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.18.0](https://github.com/blastbeng/coachhud/releases/tag/v1.18.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.17.2](https://github.com/blastbeng/coachhud/releases/tag/v1.17.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.17.1](https://github.com/blastbeng/coachhud/releases/tag/v1.17.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.17.0](https://github.com/blastbeng/coachhud/releases/tag/v1.17.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.16.0](https://github.com/blastbeng/coachhud/releases/tag/v1.16.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.15.1](https://github.com/blastbeng/coachhud/releases/tag/v1.15.1) | The release page says what changed | `scripts/release-notes.py` renders the GitHub release body from the tagged CHANGELOG section and appends the compare link; `build.yml` publishes it with `body_path` and `generate_release_notes` off, `docs-check` fails while the newest section is still the `bump.py` placeholder or lists no bullets, and all 25 earlier pages were rewritten from the same source — a release can no longer be an empty "Full Changelog" |
| [1.15.0](https://github.com/blastbeng/coachhud/releases/tag/v1.15.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.14.0](https://github.com/blastbeng/coachhud/releases/tag/v1.14.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.13.1](https://github.com/blastbeng/coachhud/releases/tag/v1.13.1) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.13.0](https://github.com/blastbeng/coachhud/releases/tag/v1.13.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.12.0](https://github.com/blastbeng/coachhud/releases/tag/v1.12.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.11.0](https://github.com/blastbeng/coachhud/releases/tag/v1.11.0) | The voice says it is speaking | The answer header shows a `Speaking…` pill and enables `Stop speaking` while the answer is read; the button ends this utterance and the next answer speaks again, which keeps it distinct from the persistent mute, and the indicator turns off by itself when the answer ends. Stopping a cloud-spoken answer now really silences the player, which used to keep talking after the file was deleted. The window owns the delivery router it hands to the pipeline, so the button stops the same voice the ask speaks through; a disabled ghost button is dimmed instead of looking pressable, and the remote harness reads one dotenv chosen by `COACHHUD_BUILD_ENV`, so a developer's local host can no longer turn the offline gate red |
| [1.10.0](https://github.com/blastbeng/coachhud/releases/tag/v1.10.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.9.0](https://github.com/blastbeng/coachhud/releases/tag/v1.9.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.8.0](https://github.com/blastbeng/coachhud/releases/tag/v1.8.0) | A count is a plural, not a bracket | Five interface strings stopped reading `tool(s)`: a counted sentence is a base key plus the plural forms its language needs, chosen by the CLDR categories, and `i18n-status --check` refuses a catalogue that lacks one — which also exposed a generator that dropped every Russian form from the compiled catalogue the window actually reads. The visual gate renders one language with `--locale` and fails on tofu, comparing each character against the box an unmapped codepoint paints |
| [1.7.0](https://github.com/blastbeng/coachhud/releases/tag/v1.7.0) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.6.0](https://github.com/blastbeng/coachhud/releases/tag/v1.6.0) | The pages check themselves | `scripts/docs-check.py` joins the `docs` step: every page in the nav, every relative link, every configuration key, CLI flag, `scripts/…` path and `make` target quoted in code, the README counts and defaults, and the version rows are compared with the schema, the catalog and the workflows. Its first run caught the README counting 44 providers against a catalog of 45 |
| [1.5.2](https://github.com/blastbeng/coachhud/releases/tag/v1.5.2) | Maintenance | See the [CHANGELOG](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md) |
| [1.5.1](https://github.com/blastbeng/coachhud/releases/tag/v1.5.1) | A broken store says so | The memory badge and `--doctor` open the database read-only instead of trusting the folder: a corrupted or unreadable `memory.db` is `needs setup` with the file in the tooltip, and the doctor line names the database it reads. Absence is still normal — the file is created on the first write |
| [1.5.0](https://github.com/blastbeng/coachhud/releases/tag/v1.5.0) | The badge tells the truth | The top bar says what a tool can do — `on`, `needs setup` with the missing piece in the tooltip, or `off` — from one resolver that the ask notes and `--doctor` read too; and `scripts/check.ps1` keeps its verdict when its output is redirected under PowerShell 5.1 |
| [1.4.2](https://github.com/blastbeng/coachhud/releases/tag/v1.4.2) | The release row writes itself | `scripts/bump.py` adds the row to this table and to the Italian page, because the workflow test fails when a version in the CHANGELOG has no tag link here — the old procedure made that a red gate exactly while a release was being cut |
| [1.4.1](https://github.com/blastbeng/coachhud/releases/tag/v1.4.1) | The probe tells the truth | `coachhud --capture-probe` exits `3` when the probe is PENDING — no candidate window, no consent, exclusive fullscreen, a denied portal — as the capture docs already promised, so an automated run can tell a skipped probe from a validated one instead of reading both as success |
| [1.4.0](https://github.com/blastbeng/coachhud/releases/tag/v1.4.0) | The local model, on its own screen | Settings → Model → Local model installs `llama-server` with the digest taken from the release metadata, browses and downloads weights from Hugging Face with the licence as the button, shows the GPUs, and starts the server — and selecting the bundled provider no longer asks for an API key |
| [1.3.0](https://github.com/blastbeng/coachhud/releases/tag/v1.3.0) | The window, the first run and the log | The daily window is one job with the settings behind one button, the `coachhud-dark` palette, a first run that preselects the bundled local model and states its GPU cost, and an in-app log instead of a console window |
| [1.2.1](https://github.com/blastbeng/coachhud/releases/tag/v1.2.1) | Release history | The v1.2.0 row, the procedure that names it, and nothing else |
| [1.2.0](https://github.com/blastbeng/coachhud/releases/tag/v1.2.0) | Visual level 3, for real | `scripts/visual-remote-win.sh` and `-linux.sh` render the surfaces inside the logged-in session on each OS, so the strongest visual check is executed instead of promised; `scripts/release-check.py` makes the release decision deterministic |
| [1.1.0](https://github.com/blastbeng/coachhud/releases/tag/v1.1.0) | Release hardening | Build, version-guard and Dependabot workflows; local and remote build scripts; the full EN+IT documentation set |
| [1.0.0](https://github.com/blastbeng/coachhud/releases/tag/v1.0.0) | MCP tools and the GUI | stdio/HTTP MCP client with the tool policy engine, the twelve-tab window, theme system and walkthrough |
| [0.7.0](https://github.com/blastbeng/coachhud/releases/tag/v0.7.0) | The ask pipeline | Capture → memory → search → prompt → provider tool loop → delivery, editable system prompt, per-channel templates |
| [0.4.1](https://github.com/blastbeng/coachhud/releases/tag/v0.4.1) | Windows capture compatibility | Capture backend fixes on Windows 10/11 |
| [0.4.0](https://github.com/blastbeng/coachhud/releases/tag/v0.4.0) | Capture and window targeting | Windows and X11 capture, the OBS-style picker, delivery panel and toast, triggers |
| [0.1.0](https://github.com/blastbeng/coachhud/releases/tag/v0.1.0) | Foundations | Package, gate chain, docs site, fair-play contract, configuration core, CLI, `--doctor`, `--self-test` |

## How a release is cut

1. `scripts/release-check.py` says whether a release is due: the last tag, the commits since it
   and the version the rule computes (`feat:` bumps the minor, anything else the patch; before
   1.0.0 even a `!` stays in `0.x.y`, and 1.0.0 is cut only with `--finalize 1.0.0`). It exits `0`
   due, `3` not due and `1` on error, and it is never part of `make check`.
2. `scripts/bump.py X.Y.Z` updates `pyproject.toml`, `coachhud/__init__.py`, moves the
   `Unreleased` body into a dated CHANGELOG section and adds the row to this page and to
   `release-history.it.md`.
3. That row is mechanical on purpose: a test asserts every version in the CHANGELOG has its tag
   linked here, so leaving it to a human means a red gate at the worst possible moment. The text
   `bump.py` writes says "see the changelog"; the theme and the highlights are edited by hand
   before the commit.
4. The release page is the CHANGELOG section, never a bare compare link.
   `scripts/release-notes.py X.Y.Z` renders the body from that section and appends the compare link;
   the Build workflow writes it to `release-notes.md` and publishes with `body_path`, with
   `generate_release_notes` turned off. GitHub's generated notes on this repository produced nothing
   but "Full Changelog", so no release could say what it added. A section that still carries the
   placeholder `bump.py` writes, or that lists no bullets, makes the script exit `1`, and
   `scripts/docs-check.py` refuses the newest section while it is in that state: a release without a
   description cannot be tagged.
5. `chore(release): vX.Y.Z` is committed and `vX.Y.Z` is tagged and pushed.
6. The tag runs the Build workflow. A preflight step checks `gh release view "vX.Y.Z"` first: a
   published release that already carries all three assets is skipped, so re-running the workflow
   never duplicates assets; a tag or draft missing an asset is a failed publish and is rebuilt.
7. The Docs workflow is invoked again after publishing, so the release history on the site matches
   the repository.
8. An older release whose page is still a compare link is repaired from the same source:
   `scripts/release-notes.py X.Y.Z --out notes.md` then
   `gh release edit vX.Y.Z --notes-file notes.md`, which is how every page published before this
   rule was rewritten.
