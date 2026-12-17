#!/bin/sh
# Live capture probe on a Linux host, over SSH, inside the user's own session.
#
#   BUILD_HOST_LINUX=<user>@<linux-host> scripts/probe-remote-linux.sh
#   scripts/probe-remote-linux.sh --host <user>@<linux-host> --dry-run
#
# Why a user scope: an SSH login has no session bus and no XDG_RUNTIME_DIR, so a
# process started there reaches neither the X11 display nor the Wayland compositor
# and sees no window at all. The session's own variables are read from logind for the
# logged-in user, then handed to `systemd-run --user --scope`, which is where the
# display actually lives.
#
# The synthetic target: on X11 the probe needs one ordinary window to read. This
# script opens exactly one `xterm` inside that session, with a title that does not
# mention CoachHUD (a window titled with the app's name is filtered out as its own), and
# closes it on every exit path including errors. It is a terminal, never a game, it
# launches no store client and no launcher URI, and nothing is installed. On Wayland
# no window is opened: the compositor does not expose other applications' windows, so
# the probe reads the screen source the portal offers (`portal:screen`) and the region
# is the one the configuration already chose.
#
# The host and the user never enter the repository: they come from --host,
# BUILD_HOST_LINUX (or BUILD_HOST), ./.build.env or ~/.config/coachhud/build.env —
# all gitignored.
#
# Exit codes: 0 PASS, 3 PENDING (an enumerated reason below, or the probe's own
# verdict), 1 setup error.
# PENDING reasons, printed verbatim: `other-os: down`, `no interactive session`,
# `no venv at BUILD_DIR`, `portal denied`, `probe pending` (the probe's own line is
# printed above it). Anything else is exit 1.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

HOST=${BUILD_HOST_LINUX:-${BUILD_HOST:-}}
BUILD_DIR=${LINUX_BUILD_DIR:-}
REPO=${LINUX_REPO:-}
WINDOW=xterm
MATCH=
TIMEOUT=120
DRY_RUN=0
PULL=0

usage() {
    cat >&2 <<'USAGE'
usage: scripts/probe-remote-linux.sh [--host USER@HOST] [--build-dir DIR] [--repo DIR]
                                    [--window CMD] [--match SUBSTRING] [--timeout SECONDS]
                                    [--pull] [--dry-run]

  --window  the synthetic target opened on X11 (default xterm; never a game)
  --match   the substring the probe looks for (default: xterm on X11, portal:screen on Wayland)
  --pull    fast-forward the remote checkout before probing (never installs anything)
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
        --repo)
            [ "$#" -ge 2 ] || usage
            REPO=$2
            shift 2
            ;;
        --window)
            [ "$#" -ge 2 ] || usage
            WINDOW=$2
            shift 2
            ;;
        --match)
            [ "$#" -ge 2 ] || usage
            MATCH=$2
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

pending() {
    # One enumerated PENDING reason, printed verbatim, then exit 3.
    echo "probe-remote-linux: PENDING ($1)" >&2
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
        HOST=$(read_host "$candidate" BUILD_HOST_LINUX)
        [ -n "$HOST" ] || HOST=$(read_host "$candidate" BUILD_HOST)
        [ -n "$HOST" ] && break
    done <<EOF
$(dotenv_files)
EOF
fi

# The default build directory is the remote user's home, which only the remote shell knows:
# it is resolved after the first connection, never guessed here.
if [ -n "$BUILD_DIR" ]; then
    DEFAULT_DIR=0
else
    DEFAULT_DIR=1
    BUILD_DIR='$HOME/coachhud-build'
fi
[ -n "$REPO" ] || REPO="$BUILD_DIR"
ENV_FILE="$REPO/probe-env.sh"
RUN_FILE="$REPO/probe-run.sh"

# Payload 1: say where the display is. logind knows the graphical session even when SSH
# does not, and an X11 session and a Wayland one answer with different variables.
render_env() {
    cat <<'EOF'
#!/bin/sh
# generated by scripts/probe-remote-linux.sh -- deleted after the run
uid=$(id -u)
runtime=${XDG_RUNTIME_DIR:-/run/user/$uid}
# logind lists several sessions for one user: the manager session that systemd --user
# creates has no seat and no display, so picking the first session by number found the
# wrong one and the run claimed "no interactive session" on a machine with a live desktop.
# The graphical session is the one with a seat; fall back to any session only when none has.
sessions=$(loginctl list-sessions --no-legend 2>/dev/null | awk -v u="$(id -un)" '$3 == u { print $1 }')
session=
for candidate in $sessions; do
    if [ "$(loginctl show-session "$candidate" -p Class --value 2>/dev/null)" = user ] &&
        [ -n "$(loginctl show-session "$candidate" -p Seat --value 2>/dev/null)" ]; then
        session=$candidate
        break
    fi
done
[ -n "$session" ] || session=$(printf '%s\n' "$sessions" | head -n 1)
if [ -z "$session" ]; then
    echo NO_SESSION
    exit 0
fi
active=$(loginctl show-session "$session" -p Active --value 2>/dev/null || echo no)
type=$(loginctl show-session "$session" -p Type --value 2>/dev/null || echo unknown)
# logind reports `Display` as a bare number; DISPLAY needs the colon, and a value that
# already carries one is left alone.
# A graphical session does not always publish `Display` on the session object: GNOME on
# Wayland leaves it empty and only the user object carries it, so fall back to that.
display=$(loginctl show-session "$session" -p Display --value 2>/dev/null || echo '')
[ -n "$display" ] || display=$(loginctl show-user "$(id -un)" -p Display --value 2>/dev/null || echo '')
case "$display" in
    '' | *:*) ;;
    *) display=":$display" ;;
esac
echo "XDG_RUNTIME_DIR=$runtime"
echo "DBUS_SESSION_BUS_ADDRESS=unix:path=$runtime/bus"
echo "XDG_SESSION_TYPE=$type"
echo "DISPLAY=$display"
wayland=$(loginctl show-session "$session" -p WaylandDisplay --value 2>/dev/null || echo '')
# Same on the Wayland side: when logind has no value, the socket in the runtime directory
# is the compositor's own name for itself.
if [ -z "$wayland" ] && [ -S "$runtime/wayland-0" ]; then
    wayland=wayland-0
fi
[ -n "$wayland" ] && echo "WAYLAND_DISPLAY=$wayland"
echo "ACTIVE=$active"
exit 0
EOF
}

# Payload 2: the probe itself, in that session. Everything it needs arrives in the
# environment, so no value is ever interpolated into shell code.
render_run() {
    cat <<'EOF'
#!/bin/sh
# generated by scripts/probe-remote-linux.sh -- deleted after the run
set -eu
repo=${COACH_REPO:?}
match=${COACH_MATCH:?}
window=${COACH_WINDOW:-xterm}
open_window=${COACH_OPEN_WINDOW:-1}
report=$repo/probe-linux.txt
cd "$repo"
rm -f "$report"

pid=
close_window() {
    # The synthetic window is closed on every exit path, errors included.
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        pid=
    fi
}
trap close_window EXIT INT TERM

if [ "$open_window" = 1 ]; then
    if ! command -v "$window" >/dev/null 2>&1; then
        echo "PROBE_SETUP=no $window on the host: install it, or pass --window"
        exit 1
    fi
    # Never the product name in the title: is_own_window drops any window titled
    # CoachHUD, because the app run from source has a python process name.
    "$window" -T "capture probe $match" -geometry 100x30 -e sleep 600 &
    pid=$!
    # Wait until the product's own enumeration sees it, then never longer than 15s.
    waited=0
    while [ "$waited" -lt 15 ]; do
        if .venv/bin/python -m coachhud --capture-probe 2>/dev/null | grep -qi -- "$match"; then
            break
        fi
        sleep 1
        waited=$((waited + 1))
    done
fi

rc=0
.venv/bin/python -m coachhud --capture-probe --probe-window "$match" >"$report" 2>&1 || rc=$?
cat "$report"
close_window
echo "PROBE_RC=$rc"
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
    printf 'host: %s\n' "${HOST:-(unset)}"
    printf 'repo: %s\n' "$REPO"
    printf 'session: logind, user scope through systemd-run --user --scope\n'
    printf 'target: %s on X11, portal:screen on Wayland (no window to open there)\n' "$WINDOW"
    printf -- '--- %s ---\n' "$(basename "$ENV_FILE")"
    render_env
    printf -- '--- %s ---\n' "$(basename "$RUN_FILE")"
    render_run
    exit 0
fi

if [ -z "$HOST" ]; then
    echo "SKIP: no Linux host (set BUILD_HOST_LINUX, --host, .build.env or ~/.config/coachhud/build.env)" >&2
    echo "PROBE: pending" >&2
    exit 3
fi

SSH_OPTS="-o UserKnownHostsFile=$HOME/.ssh/known_hosts_coachhud_linux \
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

if ! remote "echo ok" >/dev/null 2>&1; then
    pending "other-os: down"
fi

if [ "$DEFAULT_DIR" -eq 1 ]; then
    remote_home=$(remote 'printf %s "$HOME"' 2>/dev/null | tr -d '\r' || true)
    if [ -z "$remote_home" ]; then
        echo "probe-remote-linux: cannot read the remote home directory" >&2
        exit 1
    fi
    BUILD_DIR="$remote_home/coachhud-build"
    [ "$REPO" = '$HOME/coachhud-build' ] && REPO="$BUILD_DIR"
fi
ENV_FILE="$REPO/probe-env.sh"
RUN_FILE="$REPO/probe-run.sh"

if ! remote "test -x $REPO/.venv/bin/python && echo VENV_OK" | grep -q VENV_OK; then
    pending "no venv at BUILD_DIR"
fi

if [ "$PULL" -eq 1 ]; then
    if ! remote "cd $REPO && git pull --ff-only"; then
        echo "probe-remote-linux: the remote checkout could not be fast-forwarded" >&2
        exit 1
    fi
fi

ENV_PAYLOAD=$(mktemp)
RUN_PAYLOAD=$(mktemp)
cleanup() {
    remote "rm -f $ENV_FILE $RUN_FILE $REPO/probe-linux.txt" >/dev/null 2>&1 || true
    rm -f "$ENV_PAYLOAD" "$RUN_PAYLOAD"
}
trap 'cleanup' EXIT INT TERM

render_env >"$ENV_PAYLOAD"
render_run >"$RUN_PAYLOAD"
if ! copy_up "$ENV_PAYLOAD" "$ENV_FILE" >/dev/null 2>&1 ||
    ! copy_up "$RUN_PAYLOAD" "$RUN_FILE" >/dev/null 2>&1; then
    echo "probe-remote-linux: cannot copy the payload to $HOST:$REPO" >&2
    exit 1
fi

session=$(remote "sh $ENV_FILE" 2>/dev/null | tr -d '\r' || true)
runtime=$(printf '%s\n' "$session" | sed -n 's/^XDG_RUNTIME_DIR=//p' | tail -n 1)
session_type=$(printf '%s\n' "$session" | sed -n 's/^XDG_SESSION_TYPE=//p' | tail -n 1)
display=$(printf '%s\n' "$session" | sed -n 's/^DISPLAY=//p' | tail -n 1)
wayland=$(printf '%s\n' "$session" | sed -n 's/^WAYLAND_DISPLAY=//p' | tail -n 1)
active=$(printf '%s\n' "$session" | sed -n 's/^ACTIVE=//p' | tail -n 1)

case "$session" in
    *NO_SESSION*) pending "no interactive session" ;;
esac
if [ "$active" != "yes" ] || { [ -z "$display" ] && [ -z "$wayland" ]; }; then
    pending "no interactive session"
fi
[ -n "$runtime" ] || runtime=none

# The session type decides the target, and it is the session's answer, not a guess.
open_window=1
if [ "$session_type" = "wayland" ] || { [ -n "$wayland" ] && [ -z "$display" ]; }; then
    open_window=0
fi
if [ -z "$MATCH" ]; then
    if [ "$open_window" -eq 1 ]; then
        MATCH=$WINDOW
    else
        MATCH=portal:screen
    fi
fi

# The scope runs in the user manager, with the session's display handed to it: this is the
# part that makes a real compositor reachable from an SSH connection. The session variables
# go on the command line because `systemd-run --scope` execs the command itself — what it
# inherits is what the probe sees, and the user manager's environment is not guaranteed to
# carry a display on a Wayland login.
session_env="XDG_RUNTIME_DIR=$runtime DBUS_SESSION_BUS_ADDRESS=unix:path=$runtime/bus"
[ -n "$display" ] && session_env="$session_env DISPLAY=$display"
[ -n "$wayland" ] && session_env="$session_env WAYLAND_DISPLAY=$wayland"
[ -n "$session_type" ] && session_env="$session_env XDG_SESSION_TYPE=$session_type"
result=$(remote "env $session_env \
COACH_REPO=$REPO COACH_MATCH=$MATCH COACH_WINDOW=$WINDOW COACH_OPEN_WINDOW=$open_window \
timeout $TIMEOUT systemd-run --user --scope --quiet --collect sh $RUN_FILE 2>&1; echo PROBE_RC=\$?" \
    2>&1 | tr -d '\r' || true)

if printf '%s\n' "$result" | grep -q PROBE_SETUP=; then
    printf '%s\n' "$result" | sed -n 's/^PROBE_SETUP=//p' | tail -n 1 >&2
    exit 1
fi
if printf '%s\n' "$result" | grep -qi 'portal' && printf '%s\n' "$result" | grep -qi 'denied'; then
    pending "portal denied"
fi

rc=$(printf '%s\n' "$result" | sed -n 's/^PROBE_RC=//p' | tail -n 1)
if [ -z "$rc" ]; then
    pending "no interactive session"
fi

# The report is the useful part: the probe's own lines, printed as it wrote them.
printf '%s\n' "$result" | grep -v -e '^PROBE_RC=' -e '^PROBE_SETUP=' || true

case "$rc" in
    0)
        case "$result" in
            *"capture-probe: PASS"*)
                echo "probe-remote-linux: PASS"
                exit 0
                ;;
        esac
        echo "probe-remote-linux: the probe exited 0 without a PASS line" >&2
        exit 1
        ;;
    3)
        pending "probe pending"
        ;;
    *)
        echo "probe-remote-linux: the probe failed (exit $rc); its report is above" >&2
        exit 1
        ;;
esac
