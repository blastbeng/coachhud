#!/bin/sh
# One video window on a real desktop, with the coach watching it.
#
#   scripts/footage-live-linux.sh --file ./replay-corpus/arpg/poe2/source.mp4 --seconds 600
#   scripts/footage-live-linux.sh --url https://example.invalid/clip.mp4 --player mpv
#   scripts/footage-live-linux.sh --file clip.mkv --no-app
#
# This is one of the six harness scripts the brief allows to open a window, and it opens
# exactly one: a local player (mpv, vlc or ffplay) on a file or an http(s) URL the operator
# provided. Never a game, never a store or launcher URI, never a browser, and never a
# download — the harness contains no fetch tool. The window is killed on every exit path,
# including a signal and an error, so the desktop is left exactly as it was found.
#
# Why it exists: the live pass can run on footage instead of on a running title. A recorded
# gameplay video playing on screen exercises the real capture path, the real overlay and the
# real engine, which a fixture in a test cannot. The operator attaches the window from the
# picker — the app never attaches itself and never launches anything.
#
# Exit codes: 0 PASS, 3 PENDING with an enumerated reason (`no footage available`,
# `no interactive session`), 1 setup error (no player installed, unreadable file, a URL that
# is not http/https). `no footage available` and `no interactive session` are the brief's
# own vocabulary for this mechanism, printed verbatim.
#
# Over SSH there is no display, so `--session` re-launches this same script inside the
# logged-in desktop through `systemd-run --user --scope` and reads the verdict from
# `<out>/session.rc` and `<out>/session.log`. That is what makes the pass startable without
# a person typing in the desktop session; a caller that is already inside one runs directly.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/${0##*/}
PY=${COACHHUD_PY:-$ROOT/.venv/bin/python}

#: The declared player binaries, and nothing else. The harness starts one of these three
#: with a fixed argv built here, never "whatever it is given".
PLAYERS="mpv vlc ffplay"

FILE=
URL=
SECONDS_ON_SCREEN=600
PLAYER=auto
#: Never the product name in the title: is_own_window drops any window titled CoachHUD,
#: and the picker would refuse to attach the very footage this harness opened.
TITLE="Gameplay footage"
LAUNCH_APP=1
OUT=
DRY_RUN=0
SESSION=0
ENUMERATE_TIMEOUT=15

usage() {
    cat >&2 <<'USAGE'
usage: scripts/footage-live-linux.sh --file PATH | --url URL [options]

  --file PATH        the video to put on screen (mp4, mkv, webm, ...); never downloaded
  --url URL          an http(s) URL a player may stream; any other scheme is a setup error
  --seconds N        how long the footage stays on screen, and the coach watches (default 600)
  --player NAME      mpv, vlc, ffplay or auto (default auto: the first one installed)
  --title TEXT       window title, so the picker list is unambiguous (default "Gameplay footage")
  --no-app           do not start CoachHUD; only put the footage on screen
  --out DIR          write footage.json (player, source, seconds, window state) into DIR
  --session          re-launch inside the logged-in desktop, then read its verdict into
                     DIR (session.log, session.rc); a no-op when a display is already there
  --dry-run          print what would run and exit 0
USAGE
    exit 1
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --file)
            [ "$#" -ge 2 ] || usage
            FILE=$2
            shift 2
            ;;
        --url)
            [ "$#" -ge 2 ] || usage
            URL=$2
            shift 2
            ;;
        --seconds)
            [ "$#" -ge 2 ] || usage
            SECONDS_ON_SCREEN=$2
            shift 2
            ;;
        --player)
            [ "$#" -ge 2 ] || usage
            PLAYER=$2
            shift 2
            ;;
        --title)
            [ "$#" -ge 2 ] || usage
            TITLE=$2
            shift 2
            ;;
        --no-app)
            LAUNCH_APP=0
            shift
            ;;
        --out)
            [ "$#" -ge 2 ] || usage
            OUT=$2
            shift 2
            ;;
        --session)
            SESSION=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h | --help) usage ;;
        *)
            echo "footage-live: unknown argument '$1'" >&2
            usage
            ;;
    esac
done

pending() {
    echo "footage-live: PENDING ($1)" >&2
    exit 3
}

# --- exactly one source, and it has to be real ---------------------------------
if [ -n "$FILE" ] && [ -n "$URL" ]; then
    echo "footage-live: --file and --url are exclusive: one window, one source" >&2
    exit 1
fi
if [ -z "$FILE" ] && [ -z "$URL" ]; then
    pending "no footage available"
fi
if [ -n "$FILE" ] && [ ! -f "$FILE" ]; then
    echo "footage-live: no such file: $FILE" >&2
    exit 1
fi
if [ -n "$URL" ]; then
    case "$URL" in
        http://* | https://*) ;;
        *)
            echo "footage-live: only http(s) URLs are accepted, got '${URL%%:*}:'" >&2
            echo "footage-live: a file://, store:// or launcher URI is not footage this harness opens" >&2
            exit 1
            ;;
    esac
fi
case "$SECONDS_ON_SCREEN" in
    '' | *[!0-9]*)
        echo "footage-live: --seconds takes a whole number of seconds" >&2
        exit 1
        ;;
esac

SOURCE=${FILE:-$URL}
SOURCE_KIND=file
if [ -n "$URL" ]; then
    SOURCE_KIND=url
fi

# --- the player: auto picks the first of the three that is installed ------------
if [ "$PLAYER" = auto ]; then
    for candidate in $PLAYERS; do
        if command -v "$candidate" >/dev/null 2>&1; then
            PLAYER=$candidate
            break
        fi
    done
fi
case " $PLAYERS " in
    *" $PLAYER "*) ;;
    *)
        if [ "$PLAYER" = auto ]; then
            echo "footage-live: no player installed; install one of: $PLAYERS" >&2
        else
            echo "footage-live: '$PLAYER' is not one of the declared players ($PLAYERS)" >&2
        fi
        echo "footage-live: nothing is installed by this script and nothing is downloaded" >&2
        exit 1
        ;;
esac
if ! command -v "$PLAYER" >/dev/null 2>&1; then
    echo "footage-live: $PLAYER is not installed; install one of: $PLAYERS" >&2
    echo "footage-live: nothing is installed by this script and nothing is downloaded" >&2
    exit 1
fi

if [ "$DRY_RUN" = 1 ]; then
    echo "footage-live: would start $PLAYER on $SOURCE_KIND '$SOURCE'"
    echo "footage-live: window title: $TITLE"
    echo "footage-live: seconds on screen: $SECONDS_ON_SCREEN"
    echo "footage-live: coach: $([ "$LAUNCH_APP" = 1 ] && echo "start CoachHUD" || echo "not started")"
    if [ "$SESSION" = 1 ] && [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
        echo "footage-live: no display here, so it would re-launch inside the logged-in desktop"
    fi
    exit 0
fi

# --- --session: hand the pass to the logged-in desktop, then read its verdict ---------
#
# An SSH login has no DISPLAY and no session bus, so the window cannot exist there and
# `no interactive session` was, until now, the end of the road: this was the one harness
# pair no session-less caller could start. logind knows where the desktop is even when SSH
# does not, so its variables are read for the logged-in user and handed to
# `systemd-run --user --scope` — the same mechanism probe-remote-linux.sh and
# visual-remote-linux.sh already use. The verdict comes back as `<out>/session.rc` plus
# `<out>/session.log`, so a caller reads a file and an exit code, not a terminal.
enter_session() {
    verdict_dir=$OUT
    if [ -n "$verdict_dir" ]; then
        if ! mkdir -p "$verdict_dir" 2>/dev/null; then
            echo "footage-live: cannot create $verdict_dir" >&2
            exit 1
        fi
    else
        verdict_dir=$(mktemp -d "${TMPDIR:-/tmp}/coachhud-footage-session.XXXXXX") || exit 1
    fi

    # A PENDING from here still leaves its code on disk: the caller reads the folder, and a
    # missing file would look like a crash rather than a reasoned skip.
    session_pending() {
        printf '3\n' >"$verdict_dir/session.rc"
        pending "$1"
    }

    # The guard is an environment variable, so the re-launched pass never re-launches again:
    # two scopes would mean two windows, and this harness opens exactly one.
    if [ "${COACHHUD_FOOTAGE_IN_SESSION:-}" = 1 ]; then
        session_pending "no interactive session"
    fi
    command -v systemd-run >/dev/null 2>&1 || session_pending "no interactive session"
    command -v loginctl >/dev/null 2>&1 || session_pending "no interactive session"

    runtime=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
    # logind lists several sessions for one user: the manager session systemd --user creates
    # has no seat and no display, so picking the first one by number found the wrong one and
    # reported "no interactive session" on a machine with a live desktop. The graphical
    # session is the one with a seat.
    sessions=$(loginctl list-sessions --no-legend 2>/dev/null |
        awk -v u="$(id -un)" '$3 == u { print $1 }')
    session=
    for candidate in $sessions; do
        if [ "$(loginctl show-session "$candidate" -p Class --value 2>/dev/null)" = user ] &&
            [ -n "$(loginctl show-session "$candidate" -p Seat --value 2>/dev/null)" ]; then
            session=$candidate
            break
        fi
    done
    [ -n "$session" ] || session_pending "no interactive session"
    active=$(loginctl show-session "$session" -p Active --value 2>/dev/null || echo no)
    session_type=$(loginctl show-session "$session" -p Type --value 2>/dev/null || echo unknown)
    # logind reports `Display` as a bare number; DISPLAY needs the colon. GNOME on Wayland
    # leaves it empty on the session object and only the user object carries it.
    display=$(loginctl show-session "$session" -p Display --value 2>/dev/null || echo '')
    [ -n "$display" ] || display=$(loginctl show-user "$(id -un)" -p Display --value 2>/dev/null || echo '')
    case "$display" in
        '' | *:*) ;;
        *) display=":$display" ;;
    esac
    wayland=$(loginctl show-session "$session" -p WaylandDisplay --value 2>/dev/null || echo '')
    if [ -z "$wayland" ] && [ -S "$runtime/wayland-0" ]; then
        wayland=wayland-0
    fi
    if [ "$active" != yes ] || { [ -z "$display" ] && [ -z "$wayland" ]; }; then
        session_pending "no interactive session"
    fi

    # The payload interpolates nothing: every value arrives in the environment, so a path
    # with spaces or a quote in a title can never become shell code on the other side.
    payload=${TMPDIR:-/tmp}/coachhud-footage-session-$$.sh
    rm -f "$payload"
    cat >"$payload" <<'PAYLOAD'
#!/bin/sh
# generated by scripts/footage-live-linux.sh -- removed after the run
set -eu
helper=${COACH_FOOTAGE_HELPER:?}
set -- --seconds "${COACH_FOOTAGE_SECONDS:?}" --player "${COACH_FOOTAGE_PLAYER:?}" \
    --title "${COACH_FOOTAGE_TITLE:?}" --out "${COACH_FOOTAGE_OUT:?}"
if [ -n "${COACH_FOOTAGE_FILE:-}" ]; then
    set -- --file "$COACH_FOOTAGE_FILE" "$@"
fi
if [ -n "${COACH_FOOTAGE_URL:-}" ]; then
    set -- --url "$COACH_FOOTAGE_URL" "$@"
fi
if [ "${COACH_FOOTAGE_APP:-1}" != 1 ]; then
    set -- "$@" --no-app
fi
COACHHUD_FOOTAGE_IN_SESSION=1
export COACHHUD_FOOTAGE_IN_SESSION
# Run through `sh`, not through the file's mode: a checkout can lose the executable bit and
# a session pass must not fail on that.
exec sh "$helper" "$@"
PAYLOAD

    # The session's own variables go on the command line: `systemd-run --scope` execs the
    # command itself, so what it inherits is what the player sees, and the user manager's
    # environment is not guaranteed to carry a display on a graphical login.
    session_env="XDG_RUNTIME_DIR=$runtime DBUS_SESSION_BUS_ADDRESS=unix:path=$runtime/bus"
    if [ -n "$display" ]; then
        session_env="$session_env DISPLAY=$display"
    fi
    if [ -n "$wayland" ]; then
        session_env="$session_env WAYLAND_DISPLAY=$wayland"
    fi
    if [ -n "$session_type" ]; then
        session_env="$session_env XDG_SESSION_TYPE=$session_type"
    fi

    timeout_s=$((SECONDS_ON_SCREEN + 180))
    echo "footage-live: re-launching inside the desktop (session $session, $session_type)"
    rc=0
    # shellcheck disable=SC2086
    env $session_env \
        COACH_FOOTAGE_HELPER="$SELF" \
        COACH_FOOTAGE_FILE="$FILE" \
        COACH_FOOTAGE_URL="$URL" \
        COACH_FOOTAGE_SECONDS="$SECONDS_ON_SCREEN" \
        COACH_FOOTAGE_PLAYER="$PLAYER" \
        COACH_FOOTAGE_TITLE="$TITLE" \
        COACH_FOOTAGE_APP="$LAUNCH_APP" \
        COACH_FOOTAGE_OUT="$verdict_dir" \
        timeout "$timeout_s" systemd-run --user --scope --quiet --collect sh "$payload" \
        >"$verdict_dir/session.log" 2>&1 || rc=$?
    rm -f "$payload"
    printf '%s\n' "$rc" >"$verdict_dir/session.rc"

    if [ "$rc" = 0 ]; then
        echo "footage-live: session PASS (log: $verdict_dir/session.log)"
        exit 0
    fi
    if [ "$rc" = 3 ]; then
        reason=$(sed -n 's/^footage-live: PENDING (\(.*\))$/\1/p' "$verdict_dir/session.log" | tail -n 1)
        [ -n "$reason" ] || reason="no interactive session"
        pending "$reason"
    fi
    if [ "$rc" = 124 ]; then
        echo "footage-live: the session pass did not finish in ${timeout_s}s" >&2
    fi
    tail -n 20 "$verdict_dir/session.log" >&2 2>/dev/null || true
    echo "footage-live: the session pass failed (exit $rc); see $verdict_dir/session.log" >&2
    exit 1
}

# --- the session: no display means no window, and that is PENDING, not a failure ----
if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
    if [ "$SESSION" = 1 ]; then
        enter_session
    fi
    pending "no interactive session"
fi

# A looped clip keeps the screen moving: a frozen frame is honest silence from the coach,
# but it is not what this pass is measuring. The argv is built here, quoted, so a title
# with spaces stays one argument.
case "$PLAYER" in
    mpv) set -- "--loop=inf" "--no-terminal" "--really-quiet" "--title=$TITLE" ;;
    vlc) set -- "--loop" "--quiet" "--no-video-title-show" ;;
    ffplay) set -- "-loop" "0" "-autoexit" "-loglevel" "error" "-window_title" "$TITLE" ;;
esac

if [ -n "$OUT" ]; then
    if ! mkdir -p "$OUT" 2>/dev/null; then
        echo "footage-live: cannot create $OUT" >&2
        exit 1
    fi
fi
log=/dev/null
if [ -n "$OUT" ]; then
    log=$OUT/player.log
fi

player_pid=
app_pid=

# --- cleanup on every path, including a signal --------------------------------
signal_tree() {
    # $1 signal, $2 the pid of a process this script started — the only kind it kills.
    #
    # A group kill needs a real kill(1): the POSIX shell builtin reads a leading minus as a
    # signal number (`dash: Illegal option -2`), so `kill -TERM -$pid` silently does nothing
    # and the window outlives the run. /bin/kill takes `--`, and pkill covers its children
    # when the group is unavailable. Both are best effort; neither can hurt a stranger.
    sig=$1
    pid=$2
    [ -n "$pid" ] || return 0
    if [ -x /bin/kill ] && /bin/kill -s "$sig" -- "-$pid" 2>/dev/null; then
        return 0
    fi
    kill -s "$sig" "$pid" 2>/dev/null || true
    if command -v pkill >/dev/null 2>&1; then
        pkill -"$sig" -P "$pid" 2>/dev/null || true
    fi
}

stop_tree() {
    pid=$1
    [ -n "$pid" ] || return 0
    signal_tree TERM "$pid"
    waited=0
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 15 ]; do
        sleep 0.2 2>/dev/null || sleep 1
        waited=$((waited + 1))
    done
    signal_tree KILL "$pid"
}

cleanup() {
    status=$?
    trap - EXIT
    stop_tree "${app_pid:-}"
    stop_tree "${player_pid:-}"
    app_pid=
    player_pid=
    exit "$status"
}
# A signal stops everything the same way an error does, but it is not a PASS: the window
# was up for less than the session asked for, and the caller has to be able to tell.
interrupted() {
    echo "footage-live: interrupted after ${elapsed:-0}s of ${SECONDS_ON_SCREEN}s" >&2
    exit 1
}
trap cleanup EXIT
trap interrupted INT TERM HUP

# --- one window, one fixed argv ----------------------------------------------
# The player is started through a one-line sh that writes its own pid and then execs the
# player, so the pid we hold is the pid we must kill (a bare `setsid cmd &` may fork, and
# `$!` would then name a process that has already exited). `setsid` where available puts it
# in its own group, so the whole tree is one kill away.
pidfile=${TMPDIR:-/tmp}/coachhud-footage-$$.pid
rm -f "$pidfile"
if command -v setsid >/dev/null 2>&1; then
    setsid sh -c 'echo $$ > "$0"; exec "$@"' "$pidfile" "$PLAYER" "$@" "$SOURCE" \
        >"$log" 2>&1 &
else
    sh -c 'echo $$ > "$0"; exec "$@"' "$pidfile" "$PLAYER" "$@" "$SOURCE" \
        >"$log" 2>&1 &
fi
player_pid=$!
waited=0
while [ ! -s "$pidfile" ] && [ "$waited" -lt 30 ]; do
    sleep 0.1 2>/dev/null || sleep 1
    waited=$((waited + 1))
done
if [ -s "$pidfile" ]; then
    player_pid=$(cat "$pidfile")
fi
rm -f "$pidfile"

# The product's own enumeration is the evidence that a window exists: no extra tool, and
# the same list the picker shows. It is best effort — a Wayland compositor may not expose
# another application's window at all, and the region path is what the operator picks then.
enumerated=0
waited=0
while [ "$waited" -lt "$ENUMERATE_TIMEOUT" ]; do
    if ! kill -0 "$player_pid" 2>/dev/null; then
        echo "footage-live: $PLAYER exited immediately; see $log" >&2
        exit 1
    fi
    if "$PY" -m coachhud --list-windows 2>/dev/null | grep -Fq -- "$TITLE"; then
        enumerated=1
        break
    fi
    sleep 1
    waited=$((waited + 1))
done

if [ "$enumerated" = 1 ]; then
    echo "footage-live: '$TITLE' is on screen and attachable from the picker"
else
    echo "footage-live: '$TITLE' is on screen; this session does not enumerate it (best effort),"
    echo "footage-live: so pick its region in the picker"
fi

if [ "$LAUNCH_APP" = 1 ]; then
    if [ -x "$PY" ]; then
        "$PY" -m coachhud >"${OUT:+$OUT/app.log}" 2>&1 &
        app_pid=$!
        echo "footage-live: CoachHUD is running; attach '$TITLE' and let it coach"
    else
        echo "footage-live: no interpreter at $PY, so only the footage is on screen" >&2
    fi
fi

echo "footage-live: watching for ${SECONDS_ON_SCREEN}s (Ctrl-C stops everything)"

remaining=$SECONDS_ON_SCREEN
elapsed=0
while [ "$remaining" -gt 0 ]; do
    if ! kill -0 "$player_pid" 2>/dev/null; then
        echo "footage-live: the player ended before the session did (${remaining}s left)" >&2
        if [ -z "$OUT" ]; then
            echo "footage-live: rerun with --out DIR to keep the player log" >&2
        fi
        exit 1
    fi
    sleep 1
    remaining=$((remaining - 1))
    elapsed=$((elapsed + 1))
done

if [ -n "$OUT" ]; then
    printf '{\n  "player": "%s",\n  "source": "%s",\n  "source_kind": "%s",\n  "title": "%s",\n  "seconds": %s,\n  "enumerated": %s,\n  "app_started": %s\n}\n' \
        "$PLAYER" "$SOURCE" "$SOURCE_KIND" "$TITLE" "$SECONDS_ON_SCREEN" \
        "$([ "$enumerated" = 1 ] && echo true || echo false)" \
        "$([ "$LAUNCH_APP" = 1 ] && echo true || echo false)" >"$OUT/footage.json"
fi

echo "footage-live: PASS (player: $PLAYER, window: $TITLE, ${SECONDS_ON_SCREEN}s)"
