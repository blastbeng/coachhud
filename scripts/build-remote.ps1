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
        Write-Warning "build-remote: G: is not available - falling back to $BuildDir"
    }
}

$LogDir = Join-Path $BuildDir "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir ("build-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
Start-Transcript -Path $Log | Out-Null

try {
    Write-Host "build-remote: workspace $BuildDir (ref $Ref)"
    if (-not (Test-Path (Join-Path $BuildDir ".git"))) {
        # A workspace left behind by an interrupted run is adopted, not a fatal error:
        # `git clone` refuses a non-empty directory, and the operator never has to clean
        # up by hand before the next build.
        New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
        git -C $BuildDir init
        if ($LASTEXITCODE -ne 0) { throw "git init failed" }
        git -C $BuildDir remote add origin $RepoUrl
        if ($LASTEXITCODE -ne 0) { throw "git remote add failed" }
    }
    git -C $BuildDir fetch --all --prune
    if ($LASTEXITCODE -ne 0) { throw "git fetch failed" }
    git -C $BuildDir checkout $Ref
    if ($LASTEXITCODE -ne 0) { throw "git checkout $Ref failed" }
    git -C $BuildDir pull --ff-only
    if ($LASTEXITCODE -ne 0) { throw "git pull failed" }

    $Python = Join-Path $BuildDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) {
        # Prefer an explicit 3.12/3.13 launcher when the host has one; the interpreter is
        # never installed here, only chosen from what is already there.
        $Launcher = "python"
        $LauncherArgs = @()
        if (Get-Command py -ErrorAction SilentlyContinue) {
            foreach ($wanted in @("-3.13", "-3.12")) {
                & py $wanted -c "import sys" 2>$null
                if ($LASTEXITCODE -eq 0) {
                    $Launcher = "py"
                    $LauncherArgs = @($wanted)
                    break
                }
            }
        }
        & $Launcher $LauncherArgs -m venv (Join-Path $BuildDir ".venv")
        if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
    }
    $Found = (& $Python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])").Trim()
    & $Python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
    if ($LASTEXITCODE -ne 0) {
        # A stock Windows host often has 3.11 only, and installing an interpreter here is
        # out of bounds: the round stays PENDING instead of failing or working around it.
        Write-Output "SKIP: Python 3.12+ is required; this host has $Found and no interpreter is installed remotely"
        Write-Output "REMOTE: pending"
        exit 3
    }
    Write-Host "build-remote: interpreter $Found"
    & $Python -m pip install --quiet --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
    & $Python -m pip install --quiet -e ($BuildDir + "[dev,packaging]")
    if ($LASTEXITCODE -ne 0) { throw "dependency install failed" }

    Push-Location $BuildDir
    try {
        # Windows PowerShell 5.1 is the default on a stock Windows host and runs both scripts;
        # PowerShell 7 is used when it happens to be installed. Nothing is installed here.
        $ShellExe = "powershell"
        if (Get-Command pwsh -ErrorAction SilentlyContinue) { $ShellExe = "pwsh" }
        Write-Host "build-remote: gate shell $ShellExe"

        & $ShellExe -NoProfile -ExecutionPolicy Bypass -File "scripts\check.ps1"
        if ($LASTEXITCODE -ne 0) { throw "check.ps1 failed" }

        & $ShellExe -NoProfile -ExecutionPolicy Bypass -File "scripts\build-exe.ps1"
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
