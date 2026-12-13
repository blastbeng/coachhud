# Create (or refresh) the single, gitignored virtual environment of this repo.
#
# Nothing is installed globally: every command below targets .\.venv.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"

if ($env:VIRTUAL_ENV -and ($env:VIRTUAL_ENV.TrimEnd('\') -ne $Venv.TrimEnd('\'))) {
    Write-Error "dev-env: a different environment is active ($env:VIRTUAL_ENV); leave it first"
    exit 1
}

if (-not (Test-Path $VenvPy)) {
    $Launcher = "python"
    if (Get-Command py -ErrorAction SilentlyContinue) { $Launcher = "py -3.12" }
    Write-Host "dev-env: creating $Venv with $Launcher"
    & $Launcher.Trim() -Arguments "-m","venv",$Venv
    if ($LASTEXITCODE -ne 0) {
        & python -m venv $Venv
    }
}

Write-Host "dev-env: installing project plus dev and packaging extras into $Venv"
& $VenvPy -m pip install --quiet --upgrade pip
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $VenvPy -m pip install --quiet -r (Join-Path $Root "requirements-dev.txt")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& $VenvPy (Join-Path $Root "scripts\require-venv.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "dev-env: ready. Run 'pwsh scripts/check.ps1'"
