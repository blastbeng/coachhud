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

### Notes

- This release is a scaffold: capture, providers, overlay, search, memory and MCP
  arrive in the following milestones. The fair-play rules in `docs/fair-play.md`
  already describe what the finished product will and will not do.

[Unreleased]: https://github.com/blastbeng/coachhud/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/blastbeng/coachhud/releases/tag/v0.1.0
