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

  Over SSH a process lands in session 0, which has no window station, so -Session re-launches
  this same script inside the logged-in desktop through a one-shot scheduled task created with
  /it, then reads the verdict from <Out>\session.rc and <Out>\session.log. That is what makes
  the pass startable without a person typing in the desktop session; a caller already inside
  one runs directly.
#>
[CmdletBinding()]
param(
    [string]$File,
    [string]$Url,
    [int]$Seconds = 600,
    [string]$Player = 'auto',
    [string]$Title = 'Gameplay footage',
    [switch]$NoApp,
    [string]$Out,
    [switch]$Session,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

# The declared player binaries, and nothing else: the harness starts one of these three
# with a fixed argument list built here, never "whatever it is given".
$DeclaredPlayers = @('mpv', 'vlc', 'ffplay')
$HelperPath = $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent (Split-Path -Parent $HelperPath)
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

# --- -Session: hand the pass to the logged-in desktop, then read its verdict ----------
#
# sshd spawns its children in session 0, so a window opened there is invisible: refusing was
# correct, but it left this harness pair with no way to be started from a session-less caller.
# A one-shot scheduled task created with /it runs inside the logged-in user's session - the
# same mechanism visual-remote-win.sh and probe-remote-win.sh use - and the verdict comes back
# as <Out>\session.rc plus <Out>\session.log, so a caller reads a file and an exit code rather
# than a terminal. The task and the payload are removed on every path.
function Enter-Session {
    # The guard is an environment variable, so a re-launched pass never re-launches again:
    # two tasks would mean two windows, and this harness opens exactly one.
    if ($env:COACHHUD_FOOTAGE_IN_SESSION -eq '1') { Write-Pending 'no interactive session' }

    $VerdictDir = if ($Out) { $Out } else { Join-Path $env:TEMP ('coachhud-footage-session-' + [guid]::NewGuid().ToString('N')) }
    if (-not (Test-Path -LiteralPath $VerdictDir)) {
        New-Item -ItemType Directory -Path $VerdictDir -Force | Out-Null
    }
    $SessionLog = Join-Path $VerdictDir 'session.log'
    $SessionRc = Join-Path $VerdictDir 'session.rc'
    $TaskName = 'CoachHUDFootage'
    $TimeoutSeconds = $Seconds + 180

    # Every value crosses into the payload as a PowerShell literal, so a path or a title with
    # a space, a quote or a backslash stays one argument on the other side.
    function ConvertTo-Literal([string]$Value) { "'" + ($Value -replace "'", "''") + "'" }

    $inner = @("'-Seconds'", (ConvertTo-Literal "$Seconds"), "'-Player'", (ConvertTo-Literal $Player),
        "'-Title'", (ConvertTo-Literal $Title), "'-Out'", (ConvertTo-Literal $VerdictDir))
    if ($File) { $inner = @("'-File'", (ConvertTo-Literal $Source)) + $inner }
    if ($Url) { $inner = @("'-Url'", (ConvertTo-Literal $Source)) + $inner }
    if ($NoApp) { $inner += "'-NoApp'" }

    $payload = Join-Path $env:TEMP ('coachhud-footage-session-' + $PID + '.ps1')
    $payloadText = @(
        '# generated by scripts\footage-live-win.ps1 -- deleted after the run'
        ('$env:COACHHUD_FOOTAGE_IN_SESSION = ' + (ConvertTo-Literal '1'))
        ('$inner = @(' + ($inner -join ', ') + ')')
        ('$log = ' + (ConvertTo-Literal $SessionLog))
        '$code = 1'
        'try {'
        ('    & ' + (ConvertTo-Literal $HelperPath) + ' @inner *> $log')
        '    $code = $LASTEXITCODE'
        '} catch {'
        '    ($_ | Out-String) | Add-Content -LiteralPath $log'
        '}'
        ('Set-Content -LiteralPath ' + (ConvertTo-Literal $SessionRc) + ' -Value $code -Encoding ascii')
        'exit $code'
    ) -join "`r`n"
    Set-Content -LiteralPath $payload -Value $payloadText -Encoding utf8

    # schtasks is localized, so its text is never matched: only its exit code is.
    $taskCommand = "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$payload`""
    try {
        & schtasks /create /tn $TaskName /tr $taskCommand /sc once /st 23:59 /it /f 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail 'a one-shot interactive task cannot be created; is a desktop user logged in?' }
        & schtasks /run /tn $TaskName 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "the task $TaskName could not be started" }

        Write-Host "footage-live: re-launching inside the desktop (task $TaskName)"
        $code = $null
        $waited = 0
        while ($waited -lt $TimeoutSeconds) {
            if (Test-Path -LiteralPath $SessionRc) {
                $text = (Get-Content -LiteralPath $SessionRc -Raw -ErrorAction SilentlyContinue)
                if ($null -ne $text -and $text.Trim() -ne '') { $code = [int]$text.Trim(); break }
            }
            Start-Sleep -Seconds 3
            $waited += 3
        }
    }
    finally {
        & schtasks /delete /tn $TaskName /f 2>$null | Out-Null
        Remove-Item -LiteralPath $payload -Force -ErrorAction SilentlyContinue
    }

    if ($null -eq $code) { Fail "the session pass did not finish in ${TimeoutSeconds}s; see $SessionLog" }
    if ($code -eq 0) { Write-Host "footage-live: session PASS (log: $SessionLog)"; exit 0 }
    if ($code -eq 3) {
        $matched = Select-String -LiteralPath $SessionLog -Pattern '^footage-live: PENDING \((.*)\)$' -ErrorAction SilentlyContinue |
            Select-Object -Last 1
        $reason = if ($matched) { $matched.Matches[0].Groups[1].Value } else { 'no interactive session' }
        Write-Pending $reason
    }
    Get-Content -LiteralPath $SessionLog -Tail 20 -ErrorAction SilentlyContinue |
        ForEach-Object { [Console]::Error.WriteLine($_) }
    Fail "the session pass failed (exit $code); see $SessionLog"
}

# A dry run describes the plan and touches nothing, a session relaunch included.
if ($DryRun) {
    Write-Host "footage-live: would start $Player on $SourceKind '$Source'"
    Write-Host "footage-live: window title: $Title"
    Write-Host "footage-live: seconds on screen: $Seconds"
    Write-Host "footage-live: coach: $(if ($NoApp) { 'not started' } else { 'start CoachHUD' })"
    if ($Session -and (Get-Process -Id $PID).SessionId -eq 0) {
        Write-Host 'footage-live: session 0 here, so it would re-launch inside the logged-in desktop'
    }
    exit 0
}

# --- the session: session 0 has no window station, so a window there is invisible -----
if ((Get-Process -Id $PID).SessionId -eq 0) {
    if ($Session) { Enter-Session }
    Write-Pending 'no interactive session'
}

# A looped clip keeps the screen moving: a frozen frame is honest silence from the coach,
# but it is not what this pass is measuring.
$PlayArgs = switch ($Player) {
    'mpv' { @('--loop=inf', '--no-terminal', '--really-quiet', "--title=$Title") }
    'vlc' { @('--loop', '--quiet', '--no-video-title-show') }
    'ffplay' { @('-loop', '0', '-autoexit', '-loglevel', 'error', '-window_title', $Title) }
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
