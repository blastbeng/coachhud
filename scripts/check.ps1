# Windows entry point for the same gate chain used by `make check` and CI.
# Everything runs inside <repo>\.venv: no global interpreter, no global install.

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Chain = Join-Path $Root "scripts\run_steps.py"

if (-not (Test-Path $Python)) {
    Write-Error "No .venv found at $Root\.venv - run: pwsh scripts/dev-env.ps1"
    exit 1
}

# Child stderr is progress, not a failure. `run_steps.py` legitimately writes there (Qt's
# QFontDatabase note, mkdocs INFO lines), and Windows PowerShell 5.1 turns every line a
# native program writes to stderr into an ErrorRecord: with a fatal preference the chain
# died mid-run the moment the caller merged or captured the streams
# (`powershell -File scripts\check.ps1 *> out.log`, `& .\scripts\check.ps1 | Tee-Object`),
# typically at the `visual` step, and reported a red gate that did not exist.
# The call folds both streams into plain text itself, with a non-fatal preference, so a
# redirected run ends exactly where a console run ends and the exit code is the verdict.
$ErrorActionPreference = "Continue"
& $Python $Chain all 2>&1 | ForEach-Object { "$_" }
$Code = $LASTEXITCODE
$ErrorActionPreference = "Stop"
exit $Code
