# Windows entry point for the same gate chain used by `make check` and CI.
# Everything runs inside <repo>\.venv: no global interpreter, no global install.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    Write-Error "No .venv found at $Root\.venv - run: pwsh scripts/dev-env.ps1"
    exit 1
}

& $Python (Join-Path $Root "scripts\run_steps.py") all
exit $LASTEXITCODE
