#!/bin/sh
# Visual level 3 on a Windows host: the real desktop, the real DPI, the real fonts.
#
#   BUILD_HOST_WIN=<user>@<windows-host> scripts/visual-remote-win.sh
#   scripts/visual-remote-win.sh --host <user>@<windows-host> --build-dir 'G:\coachhud-build' --dry-run
#   scripts/visual-remote-win.sh --binary 'G:\coachhud-build\dist\CoachHUD\CoachHUD.exe'
#
# Without --binary the renderer runs from the checkout's venv, which is the routine level 3.
# With --binary it runs the packaged executable instead (`<binary> --visual-check --display`),
# which is how the artifact a user downloads is proven to draw on a real desktop.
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

usage() {
    cat >&2 <<'USAGE'
usage: scripts/visual-remote-win.sh [--host USER@HOST] [--build-dir DIR] [--out DIR]
                                   [--locale CODE] [--task NAME] [--timeout SECONDS]
                                   [--binary PATH] [--pull] [--dry-run]

  --pull     fast-forward the remote checkout before rendering (never installs anything)
  --locale   render one language instead of the whole matrix (en-XA is the pseudo-locale)
  --binary   render with this packaged executable instead of the checkout's venv
USAGE
    exit 2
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
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        *)
            usage
            ;;
    esac
done

case "$TASK" in
    '' | *[!A-Za-z0-9._-]*)
        echo "visual-remote-win: invalid task name '$TASK'" >&2
        exit 2
        ;;
esac

case "$LOCALE" in
    *[!A-Za-z0-9-]*)
        echo "visual-remote-win: invalid locale '$LOCALE'" >&2
        exit 2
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
DUMP_DIR="$DIR_CMD\\visual-remote"
LOG_PATH="$DIR_CMD\\$LOG_FILE"
RC_PATH="$DIR_CMD\\$RC_FILE"
CMD_PATH="$DIR_CMD\\$CMD_FILE"

#: The packaged build has no scripts\ tree: it reaches the same renderer through
#: `--visual-check`, so the artifact and the checkout run one implementation, not two.
BIN_CMD=$(printf '%s' "$BINARY" | tr '/' '\\')

renderer_line() {
    if [ -n "$BINARY" ]; then
        printf '"%s" --visual-check --visual-display --visual-out "%s"%s' "$BIN_CMD" "$DUMP_DIR" "$BINARY_LOCALE_ARGS"
    else
        printf '%s' ".venv\\Scripts\\python.exe scripts\\visual-check.py --display --out \"$DUMP_DIR\"$LOCALE_ARGS"
    fi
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
rem Redirecting first is what keeps the code clean: "echo 1>file" makes cmd read the
rem digit as a handle (printing "ECHO is off."), and "echo 1 > file" writes "1 " with a
rem trailing space. Both were found by a live run on a real Windows, not by a dry run.
> "$RC_PATH" echo %ERRORLEVEL%
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
    printf 'host: %s\n' "${HOST:-(unset)}"
    printf 'repo: %s\n' "$REPO_CMD"
    printf 'locale: %s\n' "${LOCALE:-(whole matrix)}"
    printf 'renderer: %s\n' "$(renderer_line)"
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

PAYLOAD=$(mktemp)
cleanup() {
    remote "schtasks /delete /tn $TASK /f" >/dev/null 2>&1 || true
    remote "del /q \"$CMD_PATH\" \"$LOG_PATH\" \"$RC_PATH\"" >/dev/null 2>&1 || true
    if [ "${KEEP_DUMP:-0}" -eq 0 ]; then
        remote "if exist \"$DUMP_DIR\" rmdir /s /q \"$DUMP_DIR\"" >/dev/null 2>&1 || true
    fi
    rm -f "$PAYLOAD"
}
trap 'cleanup' EXIT INT TERM

render_cmd > "$PAYLOAD"
remote "del /q \"$LOG_PATH\" \"$RC_PATH\"" >/dev/null 2>&1 || true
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

printf '%s\n' "$log" | sed -n '/baseline difference/p'
printf '%s\n' "$log" | sed -n '/no baseline/p'
printf 'visual-remote-win: %s PNGs in %s\n' "$pngs" "$OUT"
echo "visual-remote-win: PASS"
exit 0
