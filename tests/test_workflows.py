"""CI, release and build-script drift guards.

These are text-level checks on purpose: the workflows and scripts are the contract
between the repository, GitHub Actions and a Windows host, and a silent edit there
must fail a test instead of a release.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"
BUILD = WORKFLOWS / "build.yml"
VERSION_GUARD = WORKFLOWS / "version-guard.yml"
DEPENDABOT = ROOT / ".github" / "dependabot.yml"
BUILD_LOCAL = ROOT / "scripts" / "build-local.sh"
CHECK_PS1 = ROOT / "scripts" / "check.ps1"
BUILD_REMOTE = ROOT / "scripts" / "build-remote.sh"
BUILD_REMOTE_PS1 = ROOT / "scripts" / "build-remote.ps1"
MKDOCS = ROOT / "mkdocs.yml"
DOCS = ROOT / "docs"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_every_runner_job_has_a_timeout() -> None:
    for workflow in (CI, BUILD, VERSION_GUARD):
        text = _text(workflow)
        runners = text.count("runs-on:")
        assert runners > 0, workflow.name
        assert text.count("timeout-minutes:") >= runners, workflow.name


def test_ci_runs_the_app_and_qa_jobs_and_gates_merge_on_all_green() -> None:
    text = _text(CI)
    assert "name: app (--self-test, --doctor, config round-trip)" in text
    assert "run_steps.py selftest doctor config" in text
    # The walkthrough and the capability gates are part of the merge gate, not a local ritual.
    assert "name: qa (walkthrough + capability gates)" in text
    assert "run_steps.py qa" in text
    assert "pytest tests/qa" in text
    assert (
        "needs: [quality, i18n, test, test-x11, app, qa, docs, hygiene, deps-drift, security]"
        in text
    )
    assert "cancel-in-progress: true" in text


def test_ci_covers_the_x11_backend_and_the_system_package_manifest() -> None:
    text = _text(CI)
    # The X11 path must not rot while the developer machine runs Wayland.
    assert "test-x11 (Xvfb, mss backend)" in text
    assert "tests/test_capture_x11_live.py" in text
    # The accelerator's real grab is proved on a real server too, not only against a fake lib.
    assert "tests/test_triggers_x11_live.py" in text
    assert 'xvfb-run -a -s "-screen 0 1280x800x24"' in text
    # Level 2: the real renderer and the scripted walk on a virtual X display, driven
    # directly so the offscreen default of the chain cannot hide the display path.
    assert "QT_QPA_PLATFORM: xcb" in text
    assert 'DISPLAY: ":99"' in text
    assert 'xvfb-run -n 99 -s "-screen 0 1920x1080x24"' in text
    assert "scripts/visual-check.py --display" in text
    assert "scripts/qa-walk.py --display" in text
    # Level 1 runs on both operating systems: the Windows matrix cell runs the same
    # offscreen gate as the Linux `app` job, with fonts from the system font folder.
    assert "Visual check on Windows (level 1, offscreen)" in text
    assert "if: runner.os == 'Windows' && matrix.python == env.PYTHON_VERSION" in text
    # One manifest, installed by the same script a developer runs, then re-checked.
    assert "deps-drift (system packages)" in text
    assert "scripts/system-deps.sh --install" in text
    assert "scripts/system-deps.sh --check" in text


def test_windows_runner_installs_the_script_fonts_the_tofu_gate_checks() -> None:
    text = _text(CI)
    # A GitHub Windows Server image carries no Japanese or Simplified Chinese faces by
    # default, and the visual gate must verify every shipped locale there too. Windows
    # Features on Demand hung on Windows Update, so the runner fetches the pinned Noto
    # CJK OTF faces into the system font folder the offscreen font database reads.
    assert "raw.githubusercontent.com/notofonts/noto-cjk/$commit" in text
    assert "f8d157532fbfaeda587e826d4cd5b21a49186f7c" in text
    assert "NotoSansCJKjp-Regular.otf" in text
    assert "NotoSansCJKsc-Regular.otf" in text
    assert "Join-Path $env:WINDIR 'Fonts'" in text
    assert text.index("NotoSansCJKsc-Regular.otf") < text.index("pytest (headless)")


def test_ci_runs_the_suite_on_every_supported_interpreter() -> None:
    text = _text(CI)
    # The build matrix proves the spec compiles on 3.14; the suite has to prove the
    # code runs there, or `requires-python` is a claim nobody checks.
    assert 'python: ["3.12", "3.13", "3.14"]' in text
    assert "python-version: ${{ matrix.python }}" in text


def test_ci_has_a_weekly_security_run() -> None:
    text = _text(CI)
    assert "schedule:" in text
    assert "cron:" in text
    # The tag may be bumped by Dependabot: the action, not its version, is the contract.
    assert "github/codeql-action/init@" in text
    assert "github/codeql-action/analyze@" in text


def test_build_workflow_builds_both_platforms_and_publishes_the_assets() -> None:
    text = _text(BUILD)
    assert 'tags: ["v*"]' in text or '- "v*"' in text
    assert "ubuntu-latest" in text
    assert "windows-latest" in text
    assert "scripts/build-linux.sh" in text
    assert "scripts/build-exe.ps1" in text
    assert "softprops/action-gh-release@" in text
    # The release page is the CHANGELOG section, never GitHub's generated notes: on a
    # repository whose commits are not pull requests those produced a compare link and
    # nothing else, so every release said nothing about what changed.
    assert "generate_release_notes: false" in text
    assert "body_path: release-notes.md" in text
    assert "scripts/release-notes.py" in text
    assert "fail_on_unmatched_files: true" in text
    for asset in ("coachhud-win64.zip", "coachhud-linux-x64.tar.gz", "SHA256SUMS"):
        assert asset in text
    assert "--self-test" in text
    assert "--doctor" in text


def test_build_workflow_proves_every_supported_interpreter() -> None:
    text = _text(BUILD)
    # 3.12 produces the archives; 3.13 and 3.14 only have to prove the spec still yields
    # a tree that starts, so a wheel that does not exist yet is a red build job instead
    # of a broken release.
    assert 'python: ["3.12", "3.13", "3.14"]' in text
    assert "python-version: ${{ matrix.python }}" in text
    assert "if: matrix.python == env.PYTHON_VERSION" in text
    assert "pyinstaller-${{ runner.os }}-${{ matrix.python }}-" in text


def test_windows_signing_is_best_effort_and_never_a_gate() -> None:
    text = _text(BUILD)
    # The contract asks for best-effort signing on Windows, continue-on-error and never a
    # gate: without a configured certificate, or when signtool fails, the unsigned tree
    # still ships and the build stays green.
    title = "Sign the Windows binary (best-effort)"
    assert title in text
    step = text.split(title, 1)[1].split("- name:", 1)[0]
    assert "if: runner.os == 'Windows'" in step
    assert "continue-on-error: true" in step
    assert "secrets.WINDOWS_SIGNING_PFX_BASE64" in step
    assert "secrets.WINDOWS_SIGNING_PFX_PASSWORD" in step
    assert "shipping the unsigned binary" in step
    assert "signtool.exe" in step
    assert "exit 0" in step
    # The secret never gets echoed, and the temporary key file is always removed.
    assert "Remove-Item -Force" in step
    # Signing happens after the build and before the smoke test and the upload.
    assert text.index("Build the onedir tree") < text.index(title)
    assert text.index(title) < text.index("Smoke test the packaged binary")


def test_build_workflow_is_idempotent_on_an_existing_release() -> None:
    text = _text(BUILD)
    assert 'gh release view "v$VERSION"' in text
    assert "needs.preflight.outputs.released != 'true'" in text
    # Skipping requires the published release to carry all three assets, not merely to
    # exist: a tag or draft without them is a failed publish and must be rebuilt.
    preflight = text.split("  build:", 1)[0]
    assert "gh release view \"v$VERSION\" --json assets --jq '.assets[].name'" in preflight
    assert 'ASSETS="coachhud-win64.zip coachhud-linux-x64.tar.gz SHA256SUMS"' in preflight
    assert "gh release view \"v$VERSION\" --json isDraft --jq '.isDraft'" in preflight
    assert 'echo "released=false" >> "$GITHUB_OUTPUT"' in preflight
    # The tag build must not cancel itself: cancel-in-progress is off for tags.
    assert "!startsWith(github.ref, 'refs/tags/')" in text


def test_build_workflow_confirms_the_three_assets_and_retries_a_failed_upload() -> None:
    text = _text(BUILD)
    # v1.35.0 was published by a manual rerun: the action uploaded once, timed out, and
    # left a draft release with two of the three assets. The gate is the confirmation
    # step now, so a transient failure is repaired inside the same run.
    assert "continue-on-error: true" in text
    assert "Confirm every asset landed, and re-upload what did not" in text
    assert "for attempt in 1 2 3 4" in text
    assert "gh release view \"v$VERSION\" --json assets --jq '.assets[].name'" in text
    assert 'gh release upload "v$VERSION" "dist/$asset" --clobber' in text
    # A release the action failed to create is created here, and the draft flag is
    # cleared only once the assets are complete.
    assert 'gh release create "v$VERSION"' in text
    assert 'gh release edit "v$VERSION" --draft=false' in text
    # The three expected assets are one list, quoted by the contract itself.
    assert 'ASSETS="coachhud-win64.zip coachhud-linux-x64.tar.gz SHA256SUMS"' in text


def test_build_workflow_redeploys_the_site_after_a_release() -> None:
    text = _text(BUILD)
    # Dispatched on main: the github-pages environment only accepts the default branch.
    assert "gh workflow run pages.yml --ref main" in text
    assert "actions: write" in text
    assert "workflow_call:" in _text(WORKFLOWS / "pages.yml")


def test_version_guard_compares_the_three_places() -> None:
    text = _text(VERSION_GUARD)
    assert "pyproject.toml" in text
    assert "__version__" in text
    assert "CHANGELOG.md" in text
    assert "released[0]" in text


def test_dependabot_groups_both_ecosystems() -> None:
    text = _text(DEPENDABOT)
    assert "package-ecosystem: github-actions" in text
    assert "package-ecosystem: pip" in text
    assert text.count("groups:") == 2
    assert "open-pull-requests-limit:" in text
    assert "interval: weekly" in text


def test_build_scripts_stay_inside_the_project_environment() -> None:
    local = _text(BUILD_LOCAL)
    assert "build-linux.sh" in local
    assert "build-exe.ps1" in local

    remote = _text(BUILD_REMOTE)
    assert os.access(BUILD_REMOTE, os.X_OK)
    assert "BatchMode=yes" in remote
    # Both rounds report an unreachable host the same way: the message is built by
    # pending_skip, which is also what prints the REMOTE: pending line and exits 3.
    assert 'pending_skip "host unreachable"' in remote
    assert "exit 3" in remote
    assert "REMOTE: pending" in remote
    assert "build-remote.ps1" in remote
    # One script, three targets, and a dry run that renders both payloads offline.
    assert "win | linux | auto" in remote
    assert "scripts/build-linux.sh" in remote
    assert "--dry-run" in remote

    ps1 = _text(BUILD_REMOTE_PS1)
    assert "require-venv" not in ps1  # check.ps1 is the gate owner
    assert "scripts\\check.ps1" in ps1
    assert "scripts\\build-exe.ps1" in ps1
    assert '"G:\\coachhud-build"' in ps1
    assert 'Join-Path $env:TEMP "coachhud-build"' in ps1
    assert "--self-test" in ps1
    assert "--doctor" in ps1


def test_check_ps1_survives_the_chain_progress_output_when_redirected() -> None:
    # Windows PowerShell 5.1 raises NativeCommandError for every stderr line of a native
    # program, and `run_steps.py` writes real progress there (Qt's QFontDatabase note,
    # mkdocs INFO). With a fatal preference `check.ps1 *> out.log` died at the visual step
    # and reported a red gate that did not exist. The chain call folds both streams itself,
    # with a non-fatal preference, and leaves the exit code as the only verdict.
    lines = _text(CHECK_PS1).splitlines()
    call = next(i for i, line in enumerate(lines) if line.lstrip().startswith("& $Python"))
    assert "2>&1" in lines[call], lines[call]
    assert 'ForEach-Object { "$_" }' in lines[call], lines[call]
    assert lines[call - 1].strip() == '$ErrorActionPreference = "Continue"'
    assert lines[call + 1].strip() == "$Code = $LASTEXITCODE"
    assert lines[call + 2].strip() == '$ErrorActionPreference = "Stop"'
    assert lines[call + 3].strip() == "exit $Code"


def test_build_remote_docs_keep_the_host_out_of_the_repository() -> None:
    # Elevation is already covered by check-hygiene; here the host must stay a placeholder.
    assert "<windows-host>" in _text(DOCS / "building.md")
    assert "<windows-host>" in _text(DOCS / "building.it.md")


def test_every_documentation_page_has_an_italian_twin() -> None:
    generated = {
        "docs/configuration/reference.md",
        "docs/providers/index.md",
    }
    for page in DOCS.rglob("*.md"):
        if page.name.endswith(".it.md"):
            continue
        relative = page.relative_to(ROOT).as_posix()
        if relative in generated:
            continue
        twin = page.with_name(page.stem + ".it.md")
        assert twin.exists(), f"{relative} has no Italian twin"


def test_nav_contains_only_existing_pages_and_every_page_is_listed() -> None:
    text = _text(MKDOCS)
    nav_files = re.findall(r"^\s*-\s+[^:]+:\s+(\S+\.md)\s*$", text, flags=re.MULTILINE)
    assert nav_files, "mkdocs.yml has no nav entries"

    for entry in nav_files:
        assert (DOCS / entry).exists(), f"nav entry {entry} has no page"

    listed = set(nav_files)
    pages = {
        page.relative_to(DOCS).as_posix()
        for page in DOCS.rglob("*.md")
        if not page.name.endswith(".it.md")
    }
    missing = pages - listed
    assert not missing, f"documentation pages missing from nav: {sorted(missing)}"


def test_release_history_covers_every_released_version() -> None:
    changelog = _text(ROOT / "CHANGELOG.md")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert released
    history = _text(DOCS / "release-history.md")
    for version in released:
        assert f"/releases/tag/v{version}" in history, f"release history misses {version}"
