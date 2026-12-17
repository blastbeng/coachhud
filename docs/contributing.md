# Contributing

Contributions are welcome, provided they respect the two contracts of this project: the
[fair-play rules](fair-play.md) and the untrusted-content rules. Both are enforced
mechanically, so a change that breaks them fails a gate instead of starting a debate.

## Set up the environment

Exactly one Python environment exists per checkout: `.venv` at the repository root. Never install
globally, never use `--user`, never change system packages.

```sh
scripts/dev-env.sh          # Linux
pwsh scripts/dev-env.ps1    # Windows
```

Every command goes through the project interpreter. `make check` exports `PY=./.venv/bin/python`
and runs the same chain as CI:

```sh
make check                  # system packages → lint → test → self-test → doctor
                            # → config round-trip → generated docs → hygiene
                            # → qa walkthrough → visual check → docs alignment → mkdocs --strict
make deps                   # Linux: install the system libraries the first gate checks
```

On Windows use `pwsh scripts/check.ps1`: it calls the same `scripts/run_steps.py`, so local and CI
cannot drift. A red gate is fixed at the cause; `xfail` and skipped tests to make CI pass are not
accepted. Redirecting its output is supported — `powershell -File scripts\check.ps1 *> out.log` and
`& .\scripts\check.ps1 | Tee-Object -FilePath check.log` end in the same verdict as a console run,
because the chain's own stderr (the Qt font note, mkdocs INFO) is folded into text instead of being
turned into a PowerShell error.

`make check` covers the offscreen visual gate (level 1). The two display levels are separate and
need a real machine: `scripts/visual-check.py --display` locally, and
`scripts/visual-remote-win.sh` / `scripts/visual-remote-linux.sh` on a host, through the logged-in
session. See [Remote visual test](development/remote-visual-test.md) for why a bare SSH invocation
renders nothing and which PENDING reasons are allowed.

## Tests are offline

Unit tests and CI never contact a provider, a search engine, Chroma or an MCP server. The project
ships an echo provider, fake HTTP servers, saved search fixtures, a deterministic embedding
fallback and a fake stdio MCP server for exactly this reason. Live checks are manual and
documented with placeholders; `--doctor --live` is the only command allowed to claim a subsystem
verified.

When you add a feature, add the test that would catch its regression — and extend an existing
equivalent test instead of adding a near-duplicate.

## Code conventions

- Python 3.12+, formatted and linted with `ruff` (`make format` applies both).
- No new runtime dependency without a reason written in the CHANGELOG; everything runtime goes in
  `[project.dependencies]`, dev tooling in `[dev]` or `[packaging]`.
- Configuration is data, not code: a provider is a TOML file plus a golden test, and generated
  docs (`gen-config-docs.py`, `gen-provider-docs.py`) are regenerated, never hand-edited.
- No hardcoded colours: the interface is token-driven from `coachhud/themes/`.
- A child process is started only through `coachhud/security/spawn.py`. No other module under
  `coachhud/` imports `subprocess`, the allowlist in that file is the complete list of helpers the
  app may run — the managed `llama-server`, `nvidia-smi`, the clipboard helper, the speech engine,
  the audio player and the reaper for a stale server — and a new caller adds a function there or it
  does not spawn. `tests/test_spawn.py` fails when a module bypasses the chokepoint and
  `scripts/check-hygiene.py` fails on a spawn call anywhere else.
- Public content passes `scripts/check-hygiene.py`: no private IPs, hostnames, user paths, keys,
  input-synthesis or process-tampering symbols, no elevation request — and no committed model
  weight (`*.gguf`, `*.part`), no llama.cpp binary, no build or gate artefact (`artifacts/`,
  `dist/`, `site/`) and not one frame of `replay-corpus/`, which is third-party footage.
- Every script answers with one of three exit codes: `0` pass / due, `3` pending / skipped / not
  due with the reason on stderr, `1` everything else, a mistyped flag included. `argparse` would
  answer `2` on its own; `coachhud/cli.py` remaps it, and `tests/test_exit_codes.py` fails when a
  script reintroduces the fourth code.

## Documentation

Every page exists in English and Italian (`page.md` and `page.it.md`), except the two generated
reference pages. English is the default; Italian is a real translation of the same content, not a
stub. `mkdocs build --strict` is a blocking gate, so a nav entry without a page fails, and
`scripts/docs-check.py` runs just before it: every page is in the nav, every relative link
resolves, every key, flag, script and `make` target named in code exists, and the README claims
— provider count, language table, built-in-tool defaults, release asset names — are compared
with the schema, the catalog and the workflows instead of being trusted. The check runs in both
directions for flags: one a page invents fails, and so does one the parser accepts that no page
names.

Update the CHANGELOG under `## [Unreleased]` with what changed and why. Version numbers are
bumped with `scripts/bump.py X.Y.Z`, which keeps pyproject, the package and the CHANGELOG in step.

## Commits and pull requests

- Conventional Commits in English: `feat(mcp): tool policy engine`, `fix(theme): overlay
  contrast`, `docs(search): …`.
- One topic per commit, no unrelated refactors, no build artefacts or logs.
- A pull request states what changed, how it was verified and which gates ran. Screenshots help
  for interface changes.
- Never force-push a shared branch and never rewrite history.

## Reporting a bug

Open an issue with the OS, the app version, the capture backend, the game and the output of
`coachhud --doctor` (and `--doctor --live` when you have a key). Never paste an API key, a
screenshot containing personal data or a full log without checking the redaction.

## What will be refused

Any change that adds input synthesis, process hooking or injection, network interception, game
memory or file parsing, hidden-information inference, an anti-cheat bypass or a "stealth" claim.
Those are not features of this product and are not negotiable. See [Fair play](fair-play.md).
