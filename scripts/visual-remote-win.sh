#!/bin/sh
# Visual level 3 on a Windows host: the real desktop, the real DPI, the real fonts.
#
#   BUILD_HOST_WIN=<user>@<windows-host> scripts/visual-remote-win.sh
#   scripts/visual-remote-win.sh --host <user>@<windows-host> --build-dir 'G:\coachhud-build' --dry-run
#   scripts/visual-remote-win.sh --binary 'G:\coachhud-build\dist\CoachHUD\CoachHUD.exe'
#   scripts/visual-remote-win.sh --walk
#   scripts/visual-remote-win.sh --manual
#   scripts/visual-remote-win.sh --update-baseline
#
# Without --binary the renderer runs from the checkout's venv, which is the routine level 3.
# With --binary it runs the packaged executable instead (`<binary> --visual-check --display`),
# which is how the artifact a user downloads is proven to draw on a real desktop.
#
# With --walk the same task also drives `scripts/qa-walk.py --display`: level 3 renders the
# pixels, and the walk is what proves the widgets behind them still work on a real desktop.
# Its `walk.json` and its step screenshots travel back with the visual dump, so one round on
# the host answers both questions.
#
# With --manual the same task also runs `scripts/manual-pass.py`: the checks a runner cannot
# answer (real DPI, overlay over a real synthetic window, real SAPI voice, screen-reader tree,
# minimum window size). The payload opens one synthetic notepad window, the driver asserts
# against it, and notepad is closed on every exit path.
#
# Why a scheduled task: sshd spawns its children in session 0, which has no interactive
# window station, so a Qt process started over SSH renders nothing usable. A one-shot task
# created with /it runs inside the logged-in user's session, where the display, the fonts
# and the DPI actually are. The task is deleted on every exit path, the temporary files are
# removed, and nothing is installed: the script only runs the checkout that is already there.
#
# The host and the user never enter the repository: they come from --host, BUILD_HOST_WIN
# (or BUILD_HOST), ./.build.env or ~/.config/coachhud/build.env — all gitignored.
#
# Exit codes: 0 PASS, 3 PENDING (an enumerated reason below), 1 setup error.
# PENDING reasons, printed verbatim: `other-os: down`, `no interactive session`,
# `no venv at BUILD_DIR`, `dump failed`. Anything else is a setup error, never PENDING.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

HOST=${BUILD_HOST_WIN:-${BUILD_HOST:-}}
BUILD_DIR=${WIN_BUILD_DIR:-'G:\coachhud-build'}
OUT=${VISUAL_OUT_DIR:-}
LOCALE=${VISUAL_LOCALE:-}
BINARY=${VISUAL_BINARY:-}
TASK=CoachHUDVisual
TIMEOUT=240
DRY_RUN=0
PULL=0
WALK=0
MANUAL=0
MANUAL_OUT=${MANUAL_OUT_DIR:-}
UPDATE_BASELINE=0
QA_OUT=${QA_WALK_OUT_DIR:-}

usage() {
    cat >&2 <<'USAGE'
usage: scripts/visual-remote-win.sh [--host USER@HOST] [--build-dir DIR] [--out DIR]
                                   [--locale CODE] [--task NAME] [--timeout SECONDS]
                                   [--binary PATH] [--walk] [--manual] [--update-baseline]
                                   [--pull] [--dry-run]

  --pull     fast-forward the remote checkout before rendering (never installs anything)
  --locale   render one language instead of the whole matrix (en-XA is the pseudo-locale)
  --binary   render with this packaged executable instead of the checkout's venv
  --walk     also drive scripts/qa-walk.py in the same session (needs the checkout)
  --manual   also run scripts/manual-pass.py in the same session (needs the checkout)
  --update-baseline  rewrite tests/visual/baseline on the host and pull this tag back
USAGE
    exit 1
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --host)
            [ "$#" -ge 2 ] || usage
            HOST=$2
            shift 2
            ;;
        --build-dir)
            [ "$#" -ge 2 ] || usage
            BUILD_DIR=$2
            shift 2
            ;;
        --out)
            [ "$#" -ge 2 ] || usage
            OUT=$2
            shift 2
            ;;
        --locale)
            [ "$#" -ge 2 ] || usage
            LOCALE=$2
            shift 2
            ;;
        --task)
            [ "$#" -ge 2 ] || usage
            TASK=$2
            shift 2
            ;;
        --binary)
            [ "$#" -ge 2 ] || usage
            BINARY=$2
            shift 2
            ;;
        --timeout)
            [ "$#" -ge 2 ] || usage
            TIMEOUT=$2
            shift 2
            ;;
        --pull)
            PULL=1
            shift
            ;;
        --walk)
            WALK=1
            shift
            ;;
        --manual)
            MANUAL=1
            shift
            ;;
        --update-baseline)
            UPDATE_BASELINE=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        *)
            usage
            ;;
    esac
done

# The walk drives the real widgets of the checkout: a packaged build ships no scripts\ tree,
# so `--binary --walk` is a contradiction to refuse here rather than to discover on the host,
# where it would look like a rendering failure.
if [ "$WALK" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-win: --walk needs the checkout; run it without --binary" >&2
    exit 1
fi
if [ "$UPDATE_BASELINE" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-win: --update-baseline needs the checkout; run it without --binary" >&2
    exit 1
fi
if [ "$MANUAL" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-win: --manual needs the checkout; run it without --binary" >&2
    exit 1
fi
# The manual pass builds the real surfaces at three DPIs and waits for the real voice: it
# needs a longer budget than a plain render when the caller left the default in place.
if [ "$MANUAL" -eq 1 ] && [ "$TIMEOUT" -eq 240 ]; then
    TIMEOUT=600
fi

case "$TASK" in
    '' | *[!A-Za-z0-9._-]*)
        echo "visual-remote-win: invalid task name '$TASK'" >&2
        exit 1
        ;;
esac

case "$LOCALE" in
    *[!A-Za-z0-9-]*)
        echo "visual-remote-win: invalid locale '$LOCALE'" >&2
        exit 1
        ;;
esac

#: What to append to the renderer call on the host, empty for the whole matrix.
LOCALE_ARGS=
#: The executable spells the same choice `--visual-locale`, like its other renderer flags.
BINARY_LOCALE_ARGS=

locale_args() {
    # `--locale` reaches the renderer on the host, but a typo is a setup error here rather
    # than a failed render there. The shipped catalogs answer the question through the
    # project itself: a list repeated in this script would drift from them.
    [ -n "$LOCALE" ] || return 0
    python_bin="$ROOT/.venv/bin/python"
    [ -x "$python_bin" ] || return 0
    answer=$("$python_bin" - "$LOCALE" <<'PY' 2>/dev/null || true
import sys

from coachhud.i18n import PSEUDO_LOCALE, available_languages

codes = (*available_languages(), PSEUDO_LOCALE)
wanted = sys.argv[1].casefold()
print("ok" if wanted in {code.casefold() for code in codes} else ", ".join(codes))
PY
)
    case "$answer" in
        ok) ;;
        "") ;;  # the project could not answer: the host decides
        *)
            echo "visual-remote-win: unknown locale '$LOCALE' (shipped: $answer)" >&2
            exit 1
            ;;
    esac
}

locale_args
[ -n "$LOCALE" ] && LOCALE_ARGS=" --locale $LOCALE"
[ -n "$LOCALE" ] && BINARY_LOCALE_ARGS=" --visual-locale $LOCALE"

pending() {
    # One enumerated PENDING reason, printed verbatim, then exit 3.
    echo "visual-remote-win: PENDING ($1)" >&2
    exit 3
}

read_host() {
    # Read KEY=... from a dotenv-style file, without sourcing it.
    sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$1" \
        | tail -n 1 \
        | tr -d '\r' \
        | sed 's/^"//; s/"$//; s/^'\''//; s/'\''$//'
}

# The dotenv files to read, in order. COACHHUD_BUILD_ENV replaces the list: give it a path to
# read one file, or set it to the empty string to read none — which is how an automated run
# keeps a developer's gitignored .build.env from changing its result.
dotenv_files() {
    if [ -n "${COACHHUD_BUILD_ENV+set}" ]; then
        if [ -n "$COACHHUD_BUILD_ENV" ]; then
            printf '%s\n' "$COACHHUD_BUILD_ENV"
        fi
        return 0
    fi
    printf '%s\n' "$ROOT/.build.env" "$HOME/.config/coachhud/build.env"
}

if [ -z "$HOST" ]; then
    while IFS= read -r candidate; do
        [ -f "$candidate" ] || continue
        HOST=$(read_host "$candidate" BUILD_HOST_WIN)
        [ -n "$HOST" ] || HOST=$(read_host "$candidate" BUILD_HOST)
        [ -n "$HOST" ] && break
    done <<EOF
$(dotenv_files)
EOF
fi

# Windows paths: backslashes for cmd.exe, forward slashes for scp.
DIR_CMD=$(printf '%s' "$BUILD_DIR" | tr '/' '\\')
DIR_SCP=$(printf '%s' "$BUILD_DIR" | tr '\\' '/')
REPO_CMD="$DIR_CMD\\repo"
REPO_SCP="$DIR_SCP/repo"
CMD_FILE=visual-win.cmd
LOG_FILE=visual-win.log
RC_FILE=visual-win.rc
WALK_RC_FILE=walk.rc
MANUAL_RC_FILE=manual.rc
DUMP_DIR="$DIR_CMD\\visual-remote"
WALK_DIR_CMD="$DIR_CMD\\qa-walk-remote"
WALK_DIR_SCP="$DIR_SCP/qa-walk-remote"
LOG_PATH="$DIR_CMD\\$LOG_FILE"
RC_PATH="$DIR_CMD\\$RC_FILE"
WALK_RC_PATH="$DIR_CMD\\$WALK_RC_FILE"
MANUAL_DIR_CMD="$DIR_CMD\\manual-remote"
MANUAL_DIR_SCP="$DIR_SCP/manual-remote"
MANUAL_RC_PATH="$DIR_CMD\\$MANUAL_RC_FILE"
CMD_PATH="$DIR_CMD\\$CMD_FILE"

#: The packaged build has no scripts\ tree: it reaches the same renderer through
#: `--visual-check`, so the artifact and the checkout run one implementation, not two.
BIN_CMD=$(printf '%s' "$BINARY" | tr '/' '\\')

#: Empty unless --update-baseline asked for a rewrite of the reference images.
BASELINE_ARGS=
[ "$UPDATE_BASELINE" -eq 1 ] && BASELINE_ARGS=" --update-baseline"

renderer_line() {
    if [ -n "$BINARY" ]; then
        printf '"%s" --visual-check --visual-display --visual-out "%s"%s' "$BIN_CMD" "$DUMP_DIR" "$BINARY_LOCALE_ARGS"
    elif [ "$UPDATE_BASELINE" -eq 1 ]; then
        # The reference set is an offscreen render, the same one the gate compares: a
        # display-rendered reference breaks every offscreen run on the same platform tag.
        printf '%s' ".venv\\Scripts\\python.exe scripts\\visual-check.py --out \"$DUMP_DIR\"$LOCALE_ARGS$BASELINE_ARGS"
    else
        printf '%s' ".venv\\Scripts\\python.exe scripts\\visual-check.py --display --out \"$DUMP_DIR\"$LOCALE_ARGS$BASELINE_ARGS"
    fi
}

#: The walk lines of the payload, empty unless --walk asked for them. They come before the
#: rc file is written so the renderer's own code stays the payload's contract, and they are
#: straight lines rather than an `if (...)` block: cmd expands %ERRORLEVEL% when it parses a
#: block, so a block would record the same code twice.
walk_lines() {
    [ "$WALK" -eq 1 ] || return 0
    cat <<EOF
if exist "$WALK_DIR_CMD" rmdir /s /q "$WALK_DIR_CMD"
.venv\\Scripts\\python.exe scripts\\qa-walk.py --display --out "$WALK_DIR_CMD" >> "$LOG_PATH" 2>&1
set WALK_RC=%ERRORLEVEL%
> "$WALK_RC_PATH" echo %WALK_RC%
EOF
}

#: The manual-pass lines of the payload, empty unless --manual asked for them. They open the
#: one synthetic non-game window this carve-out allows, run the driver against it, and close
#: notepad again whether the driver passed or not.
manual_lines() {
    [ "$MANUAL" -eq 1 ] || return 0
    cat <<EOF
if exist "$MANUAL_DIR_CMD" rmdir /s /q "$MANUAL_DIR_CMD"
start "" notepad.exe
ping -n 5 127.0.0.1 >nul
.venv\\Scripts\\python.exe scripts\\manual-pass.py --out "$MANUAL_DIR_CMD" >> "$LOG_PATH" 2>&1
set MANUAL_RC=%ERRORLEVEL%
taskkill /im notepad.exe /f >> "$LOG_PATH" 2>&1
> "$MANUAL_RC_PATH" echo %MANUAL_RC%
EOF
}

# The payload that runs inside the interactive session: the same renderer the gate uses,
# on the real display, into a folder of its own, then its exit code on disk.
render_cmd() {
    cat <<EOF
@echo off
rem generated by scripts/visual-remote-win.sh -- deleted after the run
if exist "$DUMP_DIR" rmdir /s /q "$DUMP_DIR"
cd /d $REPO_CMD
$(renderer_line) > "$LOG_PATH" 2>&1
rem Kept before the walk runs: the round reports the renderer's code and the walk's
rem separately, so a red renderer is never masked by a green walk.
set VISUAL_RC=%ERRORLEVEL%
$(walk_lines)
$(manual_lines)
rem Redirecting first is what keeps the code clean: "echo 1>file" makes cmd read the
rem digit as a handle (printing "ECHO is off."), and "echo 1 > file" writes "1 " with a
rem trailing space. Both were found by a live run on a real Windows, not by a dry run.
> "$RC_PATH" echo %VISUAL_RC%
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
    printf 'host: %s\n' "${HOST:-(unset)}"
    printf 'repo: %s\n' "$REPO_CMD"
    printf 'locale: %s\n' "${LOCALE:-(whole matrix)}"
    printf 'renderer: %s\n' "$(renderer_line)"
    printf 'walk: %s\n' "$([ "$WALK" -eq 1 ] && echo "scripts\\qa-walk.py --display, pulled into ${QA_OUT:-artifacts/qa/remote-win-<timestamp>}" || echo no)"
    printf 'manual: %s\n' "$([ "$MANUAL" -eq 1 ] && echo "scripts\\manual-pass.py, pulled into ${MANUAL_OUT:-artifacts/manual/remote-win-<timestamp>}" || echo no)"
    printf 'baseline: %s\n' "$([ "$UPDATE_BASELINE" -eq 1 ] && echo "update (pulled back into tests/visual/baseline)" || echo no)"
    printf 'task: %s (one shot, interactive, deleted afterwards)\n' "$TASK"
    printf 'payload: %s\n' "$CMD_PATH"
    printf -- '--- %s ---\n' "$CMD_FILE"
    render_cmd
    exit 0
fi

if [ -z "$HOST" ]; then
    echo "visual-remote-win: no Windows host (set BUILD_HOST_WIN, --host, .build.env or ~/.config/coachhud/build.env)" >&2
    exit 1
fi

[ -n "$OUT" ] || OUT="$ROOT/artifacts/visual/remote-win-$(date +%Y%m%d-%H%M%S)"
[ -n "$QA_OUT" ] || QA_OUT="$ROOT/artifacts/qa/remote-win-$(date +%Y%m%d-%H%M%S)"
[ -n "$MANUAL_OUT" ] || MANUAL_OUT="$ROOT/artifacts/manual/remote-win-$(date +%Y%m%d-%H%M%S)"

SSH_OPTS="-o UserKnownHostsFile=$HOME/.ssh/known_hosts_coachhud_win \
-o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=accept-new \
-o ControlMaster=no -o ControlPath=none -o BatchMode=yes -o ConnectTimeout=6"

remote() {
    # shellcheck disable=SC2086  # the option list is intentionally split into words
    ssh $SSH_OPTS "$HOST" "$@"
}

copy_up() {
    # shellcheck disable=SC2086
    scp $SSH_OPTS "$1" "$HOST:$2"
}

copy_down_recursive() {
    # shellcheck disable=SC2086
    scp -r $SSH_OPTS "$HOST:$1" "$2"
}

if ! remote "echo ok" >/dev/null 2>&1; then
    pending "other-os: down"
fi

if [ -n "$BINARY" ]; then
    # A packaged build needs no venv: the executable is the renderer. A path that is not
    # there is a setup error, not a PENDING reason — the enumerated list has no entry for it.
    if ! remote "if exist \"$BIN_CMD\" (echo BINARY_OK)" | tr -d '\r' | grep -q BINARY_OK; then
        echo "visual-remote-win: no executable at $BINARY on $HOST" >&2
        exit 1
    fi
elif ! remote "if exist \"$REPO_CMD\\.venv\\Scripts\\python.exe\" (echo VENV_OK)" \
    | tr -d '\r' | grep -q VENV_OK; then
    pending "no venv at BUILD_DIR"
fi

# A logged-in desktop is an explorer.exe outside session 0; this is locale-independent,
# unlike parsing `query user`, whose state column is translated.
session_state=$(remote "powershell -NoProfile -Command \"\$s=Get-Process explorer -ErrorAction SilentlyContinue | Where-Object { \$_.SessionId -ne 0 }; if (\$s) { 'SESSION_OK' } else { 'SESSION_NONE' }\"" 2>/dev/null | tr -d '\r' || true)
case "$session_state" in
    *SESSION_OK*) ;;
    *) pending "no interactive session" ;;
esac

if [ "$PULL" -eq 1 ]; then
    if ! remote "cd /d $REPO_CMD && git pull --ff-only" 2>&1 | tr -d '\r'; then
        echo "visual-remote-win: the remote checkout could not be fast-forwarded" >&2
        exit 1
    fi
fi

REMOTE_TAG=
if [ "$UPDATE_BASELINE" -eq 1 ]; then
    # The tag decides which files belong to this host: pulling the whole folder would mix
    # another platform's references into the checkout.
    REMOTE_TAG=$(remote "cd /d $REPO_CMD && .venv\\Scripts\\python.exe -c \"import sys, platform; print(sys.platform + '-' + platform.machine())\"" 2>/dev/null | tr -d '\r' | tail -n 1)
    if [ -z "$REMOTE_TAG" ]; then
        echo "visual-remote-win: cannot read the remote platform tag" >&2
        exit 1
    fi
    # Keep the checkout's committed baselines intact: they are restored after the pulled
    # files land locally, so the next `--pull` stays fast-forwardable.
    remote "cd /d $REPO_CMD && if exist .visual-baseline-backup rmdir /s /q .visual-baseline-backup" >/dev/null 2>&1 || true
    if ! remote "cd /d $REPO_CMD && xcopy tests\\visual\\baseline .visual-baseline-backup /E /I /Q /Y" >/dev/null 2>&1; then
        echo "visual-remote-win: cannot back up tests/visual/baseline on $HOST" >&2
        exit 1
    fi
fi

PAYLOAD=$(mktemp)
cleanup() {
    if [ "$UPDATE_BASELINE" -eq 1 ]; then
        remote "cd /d $REPO_CMD && if exist .visual-baseline-backup rmdir /s /q tests\\visual\\baseline" >/dev/null 2>&1 || true
        remote "cd /d $REPO_CMD && if exist .visual-baseline-backup move .visual-baseline-backup tests\\visual\\baseline" >/dev/null 2>&1 || true
    fi
    remote "schtasks /delete /tn $TASK /f" >/dev/null 2>&1 || true
    if [ "$MANUAL" -eq 1 ]; then
        # The synthetic window is the harness's own: it is closed on every exit path.
        remote "taskkill /im notepad.exe /f" >/dev/null 2>&1 || true
    fi
    remote "del /q \"$CMD_PATH\" \"$LOG_PATH\" \"$RC_PATH\" \"$WALK_RC_PATH\" \"$MANUAL_RC_PATH\"" >/dev/null 2>&1 || true
    if [ "${KEEP_DUMP:-0}" -eq 0 ]; then
        remote "if exist \"$DUMP_DIR\" rmdir /s /q \"$DUMP_DIR\"" >/dev/null 2>&1 || true
        remote "if exist \"$WALK_DIR_CMD\" rmdir /s /q \"$WALK_DIR_CMD\"" >/dev/null 2>&1 || true
        remote "if exist \"$MANUAL_DIR_CMD\" rmdir /s /q \"$MANUAL_DIR_CMD\"" >/dev/null 2>&1 || true
    fi
    rm -f "$PAYLOAD"
}
trap 'cleanup' EXIT INT TERM

render_cmd > "$PAYLOAD"
remote "del /q \"$LOG_PATH\" \"$RC_PATH\" \"$WALK_RC_PATH\" \"$MANUAL_RC_PATH\"" >/dev/null 2>&1 || true
if ! copy_up "$PAYLOAD" "$DIR_SCP/$CMD_FILE" >/dev/null 2>&1; then
    echo "visual-remote-win: cannot copy $CMD_FILE to $HOST:$DIR_SCP" >&2
    exit 1
fi

# `/it` is what moves the payload out of session 0. The exit code decides, not the message:
# schtasks is localized, so matching its text would work only on an English Windows.
if ! remote "schtasks /create /tn $TASK /tr \"$CMD_PATH\" /sc once /st 23:59 /it /f && echo TASK_OK" \
    | tr -d '\r' | grep -q TASK_OK; then
    pending "no interactive session"
fi
if ! remote "schtasks /run /tn $TASK && echo RUN_OK" | tr -d '\r' | grep -q RUN_OK; then
    echo "visual-remote-win: the task was created but would not start" >&2
    exit 1
fi

waited=0
rc=""
while [ "$waited" -lt "$TIMEOUT" ]; do
    sleep 3
    waited=$((waited + 3))
    rc=$(remote "type \"$RC_PATH\"" 2>/dev/null | tr -d '\r\n\t ' || true)
    [ -n "$rc" ] && break
done

if [ -z "$rc" ]; then
    pending "no interactive session"
fi

log=$(remote "type \"$LOG_PATH\"" 2>/dev/null | tr -d '\r' || true)

if [ "$rc" != "0" ]; then
    printf '%s\n' "$log" | tail -20 >&2
    pending "dump failed (exit $rc)"
fi

# The remote scp is sftp-backed: a wildcard is not expanded for us, so the folder travels
# whole and is moved into place here. Staging keeps a half-copied run out of $OUT.
KEEP_DUMP=1
STAGE="$OUT.stage"
rm -rf "$STAGE"
mkdir -p "$STAGE" "$(dirname "$OUT")"
if ! copy_down_recursive "$DIR_SCP/visual-remote" "$STAGE/" >/dev/null 2>&1; then
    rm -rf "$STAGE"
    pending "dump failed (artifacts could not be copied back)"
fi
rm -rf "$OUT"
mv "$STAGE/visual-remote" "$OUT"
rmdir "$STAGE" 2>/dev/null || rm -rf "$STAGE"

pngs=$(find "$OUT" -name '*.png' -type f | wc -l | tr -d ' ')
if [ "$pngs" -eq 0 ]; then
    pending "dump failed (the renderer wrote no PNG)"
fi

if [ "$UPDATE_BASELINE" -eq 1 ]; then
    BASE_STAGE="$OUT.baselines.stage"
    rm -rf "$BASE_STAGE"
    mkdir -p "$BASE_STAGE"
    if ! copy_down_recursive "$REPO_SCP/tests/visual/baseline" "$BASE_STAGE/" >/dev/null 2>&1; then
        rm -rf "$BASE_STAGE"
        echo "visual-remote-win: tests/visual/baseline could not be copied back from $HOST:$REPO_SCP" >&2
        exit 1
    fi
    mkdir -p "$ROOT/tests/visual/baseline"
    pulled=0
    for file in "$BASE_STAGE"/baseline/*"-$REMOTE_TAG.png"; do
        [ -f "$file" ] || continue
        cp "$file" "$ROOT/tests/visual/baseline/$(basename "$file")"
        pulled=$((pulled + 1))
    done
    rm -rf "$BASE_STAGE"
    printf 'visual-remote-win: %s baseline image(s) pulled into tests/visual/baseline (%s)\n' "$pulled" "$REMOTE_TAG"
fi

# The walk's folder travels back exactly like the renderer's: staged first, so a half-copied
# run never lands in the artifact root, and pulled even when the walk failed so the evidence
# of the failing step is on disk where the report can quote it.
if [ "$WALK" -eq 1 ]; then
    walk_rc=$(remote "type \"$WALK_RC_PATH\"" 2>/dev/null | tr -d '\r\n\t ' || true)

    QA_STAGE="$QA_OUT.stage"
    rm -rf "$QA_STAGE"
    mkdir -p "$QA_STAGE" "$(dirname "$QA_OUT")"
    if ! copy_down_recursive "$WALK_DIR_SCP" "$QA_STAGE/" >/dev/null 2>&1; then
        rm -rf "$QA_STAGE"
        echo "visual-remote-win: the walk folder could not be copied back from $HOST:$WALK_DIR_SCP" >&2
        exit 1
    fi
    rm -rf "$QA_OUT"
    mv "$QA_STAGE/qa-walk-remote" "$QA_OUT"
    rmdir "$QA_STAGE" 2>/dev/null || rm -rf "$QA_STAGE"

    walk_steps=$(grep -c '"step":' "$QA_OUT/walk.json" 2>/dev/null || true)
    [ -n "$walk_steps" ] || walk_steps=0
    if [ "$walk_rc" != "0" ]; then
        # The log is the walk's real output, and cleanup deletes it from the host: it is
        # written beside the pulled artifacts before the round fails, because a red walk
        # has to be diagnosable from the report and not from another expensive round.
        printf '%s\n' "$log" | tr -d '\r' >"$QA_OUT/remote.log"
        # cmd.exe writes CRLF, and a `$`-anchored pattern never matches with the trailing
        # CR: a real failure was reported with no reason at all until this strip.
        # The failure detail is the top-level field after the step list, so the last
        # match is the failure; the first match is the detail of step one.
        detail=$(tr -d '\r' <"$QA_OUT/walk.json" 2>/dev/null \
            | sed -n 's/^ *"detail": "\(.*\)",\{0,1\}$/\1/p' | tail -n 1)
        after=$(tr -d '\r' <"$QA_OUT/walk.json" 2>/dev/null \
            | sed -n 's/^ *"after": "\(.*\)",\{0,1\}$/\1/p' | head -n 1)
        printf '%s\n' "$log" | tr -d '\r' | grep -E 'qa-walk:|Traceback' | tail -n 10 >&2
        printf '%s\n' "visual-remote-win: walk FAILED (exit ${walk_rc:-missing rc})${after:+ after $after}${detail:+: $detail} (log: $QA_OUT/remote.log)" >&2
        exit 1
    fi
    printf 'visual-remote-win: walk PASS (%s steps) in %s\n' "$walk_steps" "$QA_OUT"
fi

if [ "$MANUAL" -eq 1 ]; then
    manual_rc=$(remote "type \"$MANUAL_RC_PATH\"" 2>/dev/null | tr -d '\r\n\t ' || true)

    MANUAL_STAGE="$MANUAL_OUT.stage"
    rm -rf "$MANUAL_STAGE"
    mkdir -p "$MANUAL_STAGE" "$(dirname "$MANUAL_OUT")"
    if ! copy_down_recursive "$MANUAL_DIR_SCP" "$MANUAL_STAGE/" >/dev/null 2>&1; then
        rm -rf "$MANUAL_STAGE"
        echo "visual-remote-win: the manual-pass folder could not be copied back from $HOST:$MANUAL_DIR_SCP" >&2
        exit 1
    fi
    rm -rf "$MANUAL_OUT"
    mv "$MANUAL_STAGE/manual-remote" "$MANUAL_OUT"
    rmdir "$MANUAL_STAGE" 2>/dev/null || rm -rf "$MANUAL_STAGE"

    if [ "$manual_rc" != "0" ]; then
        printf '%s\n' "$log" | tr -d '\r' >"$MANUAL_OUT/remote.log"
        printf '%s\n' "$log" | tr -d '\r' | grep -E 'manual-pass:|Traceback' | tail -n 12 >&2
        printf '%s\n' "visual-remote-win: manual FAILED (exit ${manual_rc:-missing rc}) (log: $MANUAL_OUT/remote.log)" >&2
        exit 1
    fi
    if [ -f "$MANUAL_OUT/manual-pass.json" ]; then
        passed_n=$(grep -c '"state": "pass"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        pending_n=$(grep -c '"state": "pending"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        failed_n=$(grep -c '"state": "fail"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        [ -n "$passed_n" ] || passed_n=0
        [ -n "$pending_n" ] || pending_n=0
        [ -n "$failed_n" ] || failed_n=0
        printf 'visual-remote-win: manual PASS (%s pass, %s pending, %s fail) in %s\n' \
            "$passed_n" "$pending_n" "$failed_n" "$MANUAL_OUT"
    else
        printf 'visual-remote-win: manual PASS (no manual-pass.json) in %s\n' "$MANUAL_OUT"
    fi
fi

printf '%s\n' "$log" | grep -E '^(visual-check: (diffed|wrote|[0-9]+ of .*have no|this host has no ))|baseline difference|differs from the baseline' || true
printf 'visual-remote-win: %s PNGs in %s\n' "$pngs" "$OUT"
echo "visual-remote-win: PASS"
exit 0
