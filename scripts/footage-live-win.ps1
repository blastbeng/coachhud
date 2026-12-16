<#
.SYNOPSIS
  One video window on a real desktop, with the coach watching it.

.DESCRIPTION
  scripts\footage-live-win.ps1 -File .\replay-corpus\arpg\poe2\source.mp4 -Seconds 600
  scripts\footage-live-win.ps1 -Url https://example.invalid/clip.mp4 -Player mpv
  scripts\footage-live-win.ps1 -File clip.mkv -NoApp

  This is one of the six harness scripts the brief allows to open a window, and it opens
  exactly one: a local player (mpv, vlc or ffplay) on a file or an http(s) URL the operator
  provided. Never a game, never a store or launcher URI, never a browser, and never a
  download - this script contains no fetch cmdlet. The window is stopped on every exit
  path, including an error and Ctrl-C, so the desktop is left exactly as it was found.

  Why it exists: the live pass can run on footage instead of on a running title. A recorded
  gameplay video playing on screen exercises the real Windows capture path (Windows
  Graphics Capture through the same grabber the product uses), the real overlay and the real
  engine, which a fixture in a test cannot. The operator attaches the window from the
  picker - the app never attaches itself and never launches anything.

  Exit codes: 0 PASS, 3 PENDING with an enumerated reason ('no footage available',
  'no interactive session'), 1 setup error (no player installed, unreadable file, a URL
  that is not http/https). The two PENDING reasons are the brief's own vocabulary for this
  mechanism, printed verbatim.
#>
[CmdletBinding()]
param(
    [string]$File,
    [string]$Url,
    [int]$Seconds = 600,
    [string]$Player = 'auto',
    [string]$Title = 'CoachHUD footage',
    [switch]$NoApp,
    [string]$Out,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

# The declared player binaries, and nothing else: the harness starts one of these three
# with a fixed argument list built here, never "whatever it is given".
$DeclaredPlayers = @('mpv', 'vlc', 'ffplay')
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Py = if ($env:COACHHUD_PY) { $env:COACHHUD_PY } else { Join-Path $Root '.venv\Scripts\python.exe' }

function Write-Pending([string]$Reason) {
    [Console]::Error.WriteLine("footage-live: PENDING ($Reason)")
    exit 3
}

function Fail([string]$Message) {
    [Console]::Error.WriteLine("footage-live: $Message")
    exit 1
}

# --- exactly one source, and it has to be real ---------------------------------
if ($File -and $Url) { Fail 'the -File and -Url parameters are exclusive: one window, one source' }
if (-not $File -and -not $Url) { Write-Pending 'no footage available' }
if ($File -and -not (Test-Path -LiteralPath $File -PathType Leaf)) { Fail "no such file: $File" }
if ($Url -and $Url -notmatch '^https?://') {
    Fail "only http(s) URLs are accepted; a file, store or launcher URI is not footage this harness opens"
}
if ($Seconds -le 0) { Fail '-Seconds must be a positive whole number of seconds' }

$Source = if ($File) { (Resolve-Path -LiteralPath $File).Path } else { $Url }
$SourceKind = if ($File) { 'file' } else { 'url' }

# --- the player: auto picks the first of the three that is installed ------------
if ($Player -eq 'auto') {
    foreach ($candidate in $DeclaredPlayers) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) { $Player = $candidate; break }
    }
}
if ($DeclaredPlayers -notcontains $Player) {
    Fail "'$Player' is not one of the declared players ($($DeclaredPlayers -join ', '))"
}
$PlayerPath = (Get-Command $Player -ErrorAction SilentlyContinue)
if (-not $PlayerPath) {
    Fail "$Player is not installed; install one of: $($DeclaredPlayers -join ', ') (this script installs nothing and downloads nothing)"
}

# --- the session: session 0 has no window station, so a window there is invisible -----
if ((Get-Process -Id $PID).SessionId -eq 0) { Write-Pending 'no interactive session' }

# A looped clip keeps the screen moving: a frozen frame is honest silence from the coach,
# but it is not what this pass is measuring.
$PlayArgs = switch ($Player) {
    'mpv' { @('--loop=inf', '--no-terminal', '--really-quiet', "--title=$Title") }
    'vlc' { @('--loop', '--quiet', '--no-video-title-show') }
    'ffplay' { @('-loop', '0', '-autoexit', '-loglevel', 'error', '-window_title', $Title) }
}

if ($DryRun) {
    Write-Host "footage-live: would start $Player on $SourceKind '$Source'"
    Write-Host "footage-live: window title: $Title"
    Write-Host "footage-live: seconds on screen: $Seconds"
    Write-Host "footage-live: coach: $(if ($NoApp) { 'not started' } else { 'start CoachHUD' })"
    exit 0
}

if ($Out -and -not (Test-Path -LiteralPath $Out)) {
    New-Item -ItemType Directory -Path $Out -Force | Out-Null
}
$PlayerLog = if ($Out) { Join-Path $Out 'player.log' } else { $null }
$AppLog = if ($Out) { Join-Path $Out 'app.log' } else { $null }

$PlayerProc = $null
$AppProc = $null

try {
    # --- one window, one fixed argument list --------------------------------
    $startArgs = @{
        FilePath     = $PlayerPath.Source
        ArgumentList = ($PlayArgs + $Source)
        PassThru     = $true
    }
    if ($PlayerLog) {
        $startArgs.RedirectStandardOutput = $PlayerLog
        $startArgs.RedirectStandardError = $PlayerLog
    }
    $PlayerProc = Start-Process @startArgs

    # The product's own enumeration is the evidence that a window exists: no extra tool, and
    # the same list the picker shows. Best effort on purpose - a compositor or an exclusive
    # fullscreen title may not expose a window, and the operator picks the region then.
    $Enumerated = $false
    $Waited = 0
    while ($Waited -lt 15) {
        if ($PlayerProc.HasExited) { Fail "$Player exited immediately; see $PlayerLog" }
        $listed = & $Py -m coachhud --list-windows 2>$null
        if ($listed -match [regex]::Escape($Title)) { $Enumerated = $true; break }
        Start-Sleep -Seconds 1
        $Waited++
    }

    if ($Enumerated) {
        Write-Host "footage-live: '$Title' is on screen and attachable from the picker"
    }
    else {
        Write-Host "footage-live: '$Title' is on screen; this session does not enumerate it (best effort),"
        Write-Host 'footage-live: so pick its region in the picker'
    }

    if (-not $NoApp) {
        if (Test-Path -LiteralPath $Py) {
            $appArgs = @{ FilePath = $Py; ArgumentList = @('-m', 'coachhud'); PassThru = $true }
            if ($AppLog) {
                $appArgs.RedirectStandardOutput = $AppLog
                $appArgs.RedirectStandardError = $AppLog
            }
            $AppProc = Start-Process @appArgs
            Write-Host "footage-live: CoachHUD is running; attach '$Title' and let it coach"
        }
        else {
            [Console]::Error.WriteLine("footage-live: no interpreter at $Py, so only the footage is on screen")
        }
    }

    Write-Host "footage-live: watching for ${Seconds}s (Ctrl-C stops everything)"

    # Second by second, so a Ctrl-C is honoured immediately instead of after ten minutes.
    $Remaining = $Seconds
    while ($Remaining -gt 0) {
        if ($PlayerProc.HasExited) {
            Fail "the player ended before the session did (${Remaining}s left)"
        }
        Start-Sleep -Seconds 1
        $Remaining--
    }

    if ($Out) {
        $report = [ordered]@{
            player       = $Player
            source       = $Source
            source_kind  = $SourceKind
            title        = $Title
            seconds      = $Seconds
            enumerated   = $Enumerated
            app_started  = (-not $NoApp)
        }
        ($report | ConvertTo-Json) | Set-Content -LiteralPath (Join-Path $Out 'footage.json') -Encoding utf8
    }

    Write-Host "footage-live: PASS (player: $Player, window: $Title, ${Seconds}s)"
    exit 0
}
finally {
    # Every exit path, a signal included: the child tree this script started goes away.
    # `/T` is the whole tree, because a player forks its own decoder and window children.
    foreach ($proc in @($AppProc, $PlayerProc)) {
        if ($null -eq $proc) { continue }
        try { & taskkill /PID $proc.Id /T /F 2>$null | Out-Null } catch { }
        try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch { }
    }
}
