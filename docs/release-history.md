# Release history

Every release is a tag `vX.Y.Z` on `main`. The Build workflow compiles the two onedir archives,
smoke-tests each with `--self-test` and `--doctor`, and attaches `coachhud-win64.zip`,
`coachhud-linux-x64.tar.gz` and `SHA256SUMS` to the GitHub release. The changelog is the source of
truth for details: [CHANGELOG.md](https://github.com/blastbeng/coachhud/blob/main/CHANGELOG.md).

| Version | Theme | Highlights |
| --- | --- | --- |
| [1.1.0](https://github.com/blastbeng/coachhud/releases/tag/v1.1.0) | Release hardening | Build, version-guard and Dependabot workflows; local and remote build scripts; the full EN+IT documentation set |
| [1.0.0](https://github.com/blastbeng/coachhud/releases/tag/v1.0.0) | MCP tools and the GUI | stdio/HTTP MCP client with the tool policy engine, the twelve-tab window, theme system and walkthrough |
| [0.7.0](https://github.com/blastbeng/coachhud/releases/tag/v0.7.0) | The ask pipeline | Capture → memory → search → prompt → provider tool loop → delivery, editable system prompt, per-channel templates |
| [0.4.1](https://github.com/blastbeng/coachhud/releases/tag/v0.4.1) | Windows capture compatibility | Capture backend fixes on Windows 10/11 |
| [0.4.0](https://github.com/blastbeng/coachhud/releases/tag/v0.4.0) | Capture and window targeting | Windows and X11 capture, the OBS-style picker, delivery panel and toast, triggers |
| [0.1.0](https://github.com/blastbeng/coachhud/releases/tag/v0.1.0) | Foundations | Package, gate chain, docs site, fair-play contract, configuration core, CLI, `--doctor`, `--self-test` |

## How a release is cut

1. `scripts/bump.py X.Y.Z` updates `pyproject.toml`, `coachhud/__init__.py` and moves the
   `Unreleased` body into a dated CHANGELOG section.
2. `chore(release): vX.Y.Z` is committed and `vX.Y.Z` is tagged and pushed.
3. The tag runs the Build workflow. A preflight step checks `gh release view "vX.Y.Z"` first: a
   release that already exists is skipped, so re-running the workflow never duplicates assets.
4. The Docs workflow is invoked again after publishing, so the release history on the site matches
   the repository.
