# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-13

### Added

- Project foundations: Python package `coachhud` with a minimal `coachhud --version`
  entry point, MIT license and repository metadata.
- Single, gitignored virtual environment created by `scripts/dev-env.sh` (POSIX) and
  `scripts/dev-env.ps1` (Windows); `scripts/require-venv.py` guards every gate.
- Single test/quality executor `scripts/run_steps.py` (`lint`, `test`, `docs`,
  `hygiene`, `all`) wired to `make check` and `scripts/check.ps1`.
- `scripts/check-hygiene.py`: fails on private IPs and hostnames, key patterns,
  forbidden files, input-synthesis and process-tampering symbols and on any
  elevation request.
- Documentation site (mkdocs-material + mkdocs-static-i18n, English default, Italian
  under `/it/`): home, fair-play notice and support page in both languages.
- GitHub Actions: CI (`quality`, `test` on Linux and Windows, `docs`, `hygiene`,
  `security`, `all-green`) and GitHub Pages deployment; `FUNDING.yml`.

### Added — configuration core

- Declarative configuration schema (`coachhud/config/schema.py`): every key with
  type, default, range, enum choices and description, plus per-profile play
  context (`singleplayer` / `online`).
- Loader with deep merge against the defaults, validation that reports every
  problem at once with its dotted path, schema migrations (version-less files are
  upgraded, files from a newer release are refused) and atomic writes.
- Hot reload: an edited file is picked up on the next check, never applied half-way.
- CLI: `--config`, `--profile`, `--set key=value`, `--dump-config`, `--safe-mode`,
  `--doctor [--live [--vision]] [--search] [--memory] [--mcp]`, `--self-test`,
  `--version`.
- `--doctor`: environment, runtime, config file, writable config and data
  directories, keyring backend, provider, capture backend, delivery channels and
  every optional subsystem, each as PASS / WARN / SKIP / FAIL; offline unless
  `--live`, and `SKIP` with exit 0 when no live provider is configured.
- `--self-test`: ten deterministic headless checks (defaults, round-trip,
  migrations, typed `--set`, validation, safe mode, online profile, echo provider,
  fake grabber, doctor) usable on a packaged binary without a display.
- Offline `echo` provider with the shared provider contract
  (`Completion`, `ToolCall`, `Usage`, typed errors) and a registry ready for the
  family adapters.
- `fake` capture backend producing deterministic synthetic frames, with the
  `Frame` / `Grabber` contract and honest `CaptureUnavailable` for real backends
  that are not wired yet.
- Gate chain extended: `--self-test`, `--doctor`, config round-trip and generated
  docs now run inside `make check` and CI.
- `scripts/gen-config-docs.py` generates `docs/configuration/reference.md` (and
  fails `--check` when stale); `scripts/bump.py` updates pyproject, package and
  CHANGELOG in one idempotent command.
- Documentation: getting-started and configuration pages in English and Italian.

### Notes

- This release is the foundation plus the configuration core: real capture,
  providers, overlay, search, memory and MCP arrive in the following milestones.
  The fair-play rules in `docs/fair-play.md` already describe what the finished
  product will and will not do, and `--doctor` never claims more than it checked.

[Unreleased]: https://github.com/blastbeng/coachhud/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.1.0
