# Remote half of scripts/build-remote.sh win: executed on the Windows host
# through `ssh ... powershell -Command -`, never copied into the user profile.
#
# It keeps everything under BUILD_DIR: the checkout, the virtual environment,
# the artefacts and the logs. G: is preferred; when the drive is missing the
# script falls back to %TEMP% and says so instead of failing silently or
# defaulting to C:.
#
# @@REF@@ is substituted by build-remote.sh before the script is streamed.
$ErrorActionPreference = "Stop"

$Ref = "@@REF@@"
$RepoUrl = if ($env:BUILD_REPO_URL) { $env:BUILD_REPO_URL } else { "https://github.com/blastbeng/coachhud" }
$BuildDir = $env:BUILD_DIR

if (-not $BuildDir) {
    if (Test-Path "G:\") {
        $BuildDir = "G:\coachhud-build"
    } else {
        $BuildDir = Join-Path $env:TEMP "coachhud-build"
        Write-Warning "build-remote: G: is not available — falling back to $BuildDir"
    }
}

$LogDir = Join-Path $BuildDir "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir ("build-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
Start-Transcript -Path $Log | Out-Null

try {
    Write-Host "build-remote: workspace $BuildDir (ref $Ref)"
    if (Test-Path (Join-Path $BuildDir ".git")) {
        git -C $BuildDir fetch --all --prune
        if ($LASTEXITCODE -ne 0) { throw "git fetch failed" }
        git -C $BuildDir checkout $Ref
        if ($LASTEXITCODE -ne 0) { throw "git checkout $Ref failed" }
        git -C $BuildDir pull --ff-only
        if ($LASTEXITCODE -ne 0) { throw "git pull failed" }
    } else {
        git clone --branch $Ref $RepoUrl $BuildDir
        if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
    }

    $Python = Join-Path $BuildDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) {
        python -m venv (Join-Path $BuildDir ".venv")
        if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
    }
    & $Python -m pip install --quiet --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
    & $Python -m pip install --quiet -e ($BuildDir + "[dev,packaging]")
    if ($LASTEXITCODE -ne 0) { throw "dependency install failed" }

    Push-Location $BuildDir
    try {
        & pwsh -NoProfile -File "scripts\check.ps1"
        if ($LASTEXITCODE -ne 0) { throw "check.ps1 failed" }

        & pwsh -NoProfile -File "scripts\build-exe.ps1"
        if ($LASTEXITCODE -ne 0) { throw "build-exe.ps1 failed" }

        $Exe = Join-Path $BuildDir "dist\CoachHUD\CoachHUD.exe"
        & $Exe --self-test
        if ($LASTEXITCODE -ne 0) { throw "the packaged binary failed --self-test" }
        & $Exe --doctor
        if ($LASTEXITCODE -ne 0) { throw "the packaged binary failed --doctor" }
    } finally {
        Pop-Location
    }

    Write-Output ("COACHHUD_ARTIFACTS=" + (Join-Path $BuildDir "dist"))
    Write-Output ("COACHHUD_LOG=" + $Log)
} finally {
    Stop-Transcript | Out-Null
}
