# Build CoachHUD.exe (PyInstaller onedir) inside <repo>\.venv and smoke-test it.
#
#   pwsh scripts/build-exe.ps1
#
# Nothing is installed globally: PyInstaller runs from the project environment and
# the artefacts stay in dist\ (gitignored). The console is kept on the executable
# so --doctor, --providers and --mcp still print; started as a GUI the app detaches it,
# because the whole log lives in the window and in <data>\logs\coachhud.log. The result
# is checked with --self-test before it is zipped.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Dist = Join-Path $Root "dist"
$Exe = Join-Path $Dist "CoachHUD\CoachHUD.exe"
$Zip = Join-Path $Dist "coachhud-win64.zip"

if (-not (Test-Path $Python)) {
    Write-Error "No .venv found at $Root\.venv - run: pwsh scripts/dev-env.ps1"
    exit 1
}

& $Python (Join-Path $Root "scripts\require-venv.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Push-Location $Root
try {
    Write-Host "build-exe: pyinstaller packaging\coachhud.spec"
    & $Python -m PyInstaller --clean --noconfirm --distpath $Dist --workpath (Join-Path $Root "build") packaging\coachhud.spec
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

if (-not (Test-Path $Exe)) {
    Write-Error "build-exe: $Exe was not produced"
    exit 1
}

Write-Host "build-exe: smoke test ($Exe --self-test)"
$process = Start-Process -FilePath $Exe -ArgumentList "--self-test" -Wait -PassThru -NoNewWindow
if ($process.ExitCode -ne 0) {
    Write-Error "build-exe: the packaged binary failed the self-test (exit $($process.ExitCode))"
    exit $process.ExitCode
}

Write-Host "build-exe: packing $Zip"
if (Test-Path $Zip) { Remove-Item $Zip -Force }
Compress-Archive -Path (Join-Path $Dist "CoachHUD\*") -DestinationPath $Zip
Get-FileHash $Zip -Algorithm SHA256 | ForEach-Object {
    "$($_.Hash.ToLower())  coachhud-win64.zip" | Set-Content (Join-Path $Dist "SHA256SUMS")
}
Get-Content (Join-Path $Dist "SHA256SUMS")

Write-Host "build-exe: ready - $Zip"
