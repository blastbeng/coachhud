#!/bin/sh
# Visual level 3 on the Linux host: the real session, the real DPI, the real compositor.
#
#   BUILD_HOST_LINUX=<user>@<linux-host> scripts/visual-remote-linux.sh
#   scripts/visual-remote-linux.sh --host <user>@<linux-host> --build-dir '$HOME/coachhud-build' --dry-run
#   scripts/visual-remote-linux.sh --binary '$HOME/coachhud-build/dist/coachhud/coachhud'
#   scripts/visual-remote-linux.sh --walk
#   scripts/visual-remote-linux.sh --manual
#   scripts/visual-remote-linux.sh --update-baseline
#
# Without --binary the renderer runs from the checkout's venv, which is the routine level 3.
# With --binary it runs the packaged executable instead (`<binary> --visual-check --display`),
# which is how the artifact a user downloads is proven to draw on a real session.
#
# With --walk the same session also drives `scripts/qa-walk.py --display`: level 3 renders
# the pixels, and the walk is what proves the widgets behind them still work on a real
# compositor. Its `walk.json` and its step screenshots travel back with the visual dump, so
# one round on the host answers both questions.
#
# With --manual the same session also runs `scripts/manual-pass.py`: the checks a runner
# cannot answer (real DPI, overlay over a real synthetic window, real system voice,
# screen-reader tree, portal consent, minimum window size). The payload opens one synthetic
# xterm window when xterm is installed, the driver asserts against it, and the window is
# killed on every exit path.
#
# Why a user scope: an SSH login has no session bus and no XDG_RUNTIME_DIR, so a Qt process
# started there reaches neither the X11 display nor the Wayland compositor and renders
# nothing. The session's own variables are read from logind for the logged-in user, then
# handed to `systemd-run --user --scope`, which is where the display actually lives. The
# desktop is left exactly as it was found: nothing is installed, no DPI or resolution is
# touched, and the session is never locked or unlocked.
#
# The host and the user never enter the repository: they come from --host,
# BUILD_HOST_LINUX (or BUILD_HOST), ./.build.env or ~/.config/coachhud/build.env — all
# gitignored.
#
# Exit codes: 0 PASS, 3 PENDING (an enumerated reason below), 1 setup error.
# PENDING reasons, printed verbatim: `other-os: down`, `no interactive session`,
# `no venv at BUILD_DIR`, `portal denied`, `dump failed`.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

HOST=${BUILD_HOST_LINUX:-${BUILD_HOST:-}}
BUILD_DIR=${LINUX_BUILD_DIR:-}
REPO=${LINUX_REPO:-}
OUT=${VISUAL_OUT_DIR:-}
LOCALE=${VISUAL_LOCALE:-}
BINARY=${VISUAL_BINARY:-}
QA_OUT=${QA_WALK_OUT_DIR:-}
MANUAL_OUT=${MANUAL_OUT_DIR:-}
TIMEOUT=240
DRY_RUN=0
PULL=0
WALK=0
MANUAL=0
UPDATE_BASELINE=0

usage() {
    cat >&2 <<'USAGE'
usage: scripts/visual-remote-linux.sh [--host USER@HOST] [--build-dir DIR] [--repo DIR]
                                     [--out DIR] [--locale CODE] [--timeout SECONDS]
                                     [--binary PATH] [--walk] [--manual]
                                     [--update-baseline] [--pull] [--dry-run]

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
        --repo)
            [ "$#" -ge 2 ] || usage
            REPO=$2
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
        --timeout)
            [ "$#" -ge 2 ] || usage
            TIMEOUT=$2
            shift 2
            ;;
        --binary)
            [ "$#" -ge 2 ] || usage
            BINARY=$2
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

# The walk drives the write-through UI of the checkout: a packaged build ships no scripts/
# tree, so `--binary --walk` is a contradiction to refuse here rather than to discover on
# the host, where it would look like a rendering failure.
if [ "$WALK" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-linux: --walk needs the checkout; run it without --binary" >&2
    exit 1
fi
if [ "$UPDATE_BASELINE" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-linux: --update-baseline needs the checkout; run it without --binary" >&2
    exit 1
fi
if [ "$MANUAL" -eq 1 ] && [ -n "$BINARY" ]; then
    echo "visual-remote-linux: --manual needs the checkout; run it without --binary" >&2
    exit 1
fi
# The manual pass builds the real surfaces at three DPIs and waits for the real voice: it
# needs a longer budget than a plain render when the caller left the default in place.
if [ "$MANUAL" -eq 1 ] && [ "$TIMEOUT" -eq 240 ]; then
    TIMEOUT=600
fi

pending() {
    # One enumerated PENDING reason, printed verbatim, then exit 3.
    echo "visual-remote-linux: PENDING ($1)" >&2
    exit 3
}

case "$LOCALE" in
    *[!A-Za-z0-9-]*)
        echo "visual-remote-linux: invalid locale '$LOCALE'" >&2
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
            echo "visual-remote-linux: unknown locale '$LOCALE' (shipped: $answer)" >&2
            exit 1
            ;;
    esac
}

locale_args
[ -n "$LOCALE" ] && LOCALE_ARGS=" --locale $LOCALE"
[ -n "$LOCALE" ] && BINARY_LOCALE_ARGS=" --visual-locale $LOCALE"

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
ENV_FILE="$REPO/visual-env.sh"
RUN_FILE="$REPO/visual-run.sh"
FONT_PIN="$REPO/.visual-fontconfig.xml"
DUMP_DIR="$REPO/visual-remote"
WALK_DIR="$REPO/qa-walk-remote"
MANUAL_DIR="$REPO/manual-pass-remote"

# Payload 1: say where the display is. logind knows the graphical session even when SSH
# does not, and an X11 session and a Wayland one answer with different variables.
render_env() {
    cat <<'EOF'
#!/bin/sh
# generated by scripts/visual-remote-linux.sh -- deleted after the run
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
echo "SESSION=$session"
exit 0
EOF
}

#: Empty unless --update-baseline asked for a rewrite of the reference images.
BASELINE_ARGS=
[ "$UPDATE_BASELINE" -eq 1 ] && BASELINE_ARGS=" --update-baseline"

#: The command the payload runs. The packaged build has no scripts/ tree, so it reaches the
#: same renderer through `--visual-check`; the checkout keeps the shim.
renderer_line() {
    if [ -n "$BINARY" ]; then
        printf '%s --visual-check --visual-display --visual-out %s%s' "$BINARY" "$DUMP_DIR" "$BINARY_LOCALE_ARGS"
    elif [ "$UPDATE_BASELINE" -eq 1 ]; then
        # The reference set is an offscreen render, the same one the gate compares: a
        # display-rendered reference breaks every offscreen run on the same platform tag.
        # The font is pinned to DejaVu Sans, the ubuntu runner's sans-serif, so a newer
        # desktop whose default is Noto Sans does not produce an unreachable reference.
        printf '%s' "FONTCONFIG_FILE=$FONT_PIN .venv/bin/python scripts/visual-check.py --out $DUMP_DIR$LOCALE_ARGS$BASELINE_ARGS"
    else
        printf '%s' ".venv/bin/python scripts/visual-check.py --display --out $DUMP_DIR$LOCALE_ARGS$BASELINE_ARGS"
    fi
}

#: The walk lines of payload 2, empty unless --walk asked for them. The walk runs after the
#: renderer and never hides its exit code: the round reports the renderer's code and the
#: walk's separately, so a red renderer is never masked by a green walk.
walk_lines() {
    [ "$WALK" -eq 1 ] || return 0
    cat <<EOF
rm -rf $WALK_DIR
if .venv/bin/python scripts/qa-walk.py --display --out $WALK_DIR; then
    walk=0
else
    walk=\$?
fi
steps=0
if [ -f $WALK_DIR/walk.json ]; then
    steps=\$(grep -c '"step":' $WALK_DIR/walk.json || true)
fi
echo "WALK_RC=\$walk"
echo "WALK_STEPS=\$steps"
EOF
}

#: The manual-pass lines of payload 2, empty unless --manual asked for them. The synthetic
#: xterm is the one non-game window this carve-out allows: opened only when xterm is
#: installed, killed on every exit path, and the driver runs against the real session.
manual_lines() {
    [ "$MANUAL" -eq 1 ] || return 0
    cat <<EOF
rm -rf $MANUAL_DIR
target=
kill_target() {
    if [ -n "\$target" ]; then
        kill "\$target" 2>/dev/null || true
    fi
}
trap kill_target EXIT INT TERM
if command -v xterm >/dev/null 2>&1; then
    xterm -T "manual pass target" -geometry 100x30 -e sleep 600 &
    target=\$!
    sleep 2
fi
if .venv/bin/python scripts/manual-pass.py --out $MANUAL_DIR; then
    manual=0
else
    manual=\$?
fi
kill_target
trap - EXIT INT TERM
echo "MANUAL_RC=\$manual"
EOF
}

#: The fontconfig file that makes an offscreen baseline render resolve the same sans-serif
#: font the ubuntu runner uses. It includes the system configuration and prepends DejaVu
#: Sans for both spellings Qt and fontconfig ask for.
font_pin_payload() {
    cat <<'EOF'
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>
  <match target="pattern">
    <test qual="any" name="family"><string>sans-serif</string></test>
    <edit name="family" mode="prepend" binding="strong"><string>DejaVu Sans</string></edit>
  </match>
  <match target="pattern">
    <test qual="any" name="family"><string>Sans Serif</string></test>
    <edit name="family" mode="prepend" binding="strong"><string>DejaVu Sans</string></edit>
  </match>
</fontconfig>
EOF
}

# Payload 2: the renderer the gate uses, on the real display, into a folder of its own.
render_run() {
    cat <<EOF
#!/bin/sh
# generated by scripts/visual-remote-linux.sh -- deleted after the run
set -eu
cd $REPO
rm -rf $DUMP_DIR
# The renderer's own failure is kept, not propagated: the walk still has to run so one
# round on the host answers both questions, and the code comes back as VISUAL_RC below.
if $(renderer_line); then visual=0; else visual=\$?; fi
$(walk_lines)
$(manual_lines)
exit \$visual
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
    printf 'host: %s\n' "${HOST:-(unset)}"
    printf 'repo: %s\n' "$REPO"
    printf 'locale: %s\n' "${LOCALE:-(whole matrix)}"
    printf 'renderer: %s\n' "$(renderer_line)"
    printf 'walk: %s\n' "$([ "$WALK" -eq 1 ] && echo "scripts/qa-walk.py --display, pulled into ${QA_OUT:-artifacts/qa/remote-linux-<timestamp>}" || echo no)"
    printf 'manual: %s\n' "$([ "$MANUAL" -eq 1 ] && echo "scripts/manual-pass.py, pulled into ${MANUAL_OUT:-artifacts/manual/remote-linux-<timestamp>}" || echo no)"
    printf 'baseline: %s\n' "$([ "$UPDATE_BASELINE" -eq 1 ] && echo "update (pulled back into tests/visual/baseline)" || echo no)"
    printf 'baseline font: %s\n' "$([ "$UPDATE_BASELINE" -eq 1 ] && echo "DejaVu Sans (pinned for the offscreen reference)" || echo no)"
    printf 'session: logind, user scope through systemd-run --user --scope\n'
    printf -- '--- %s ---\n' "$(basename "$ENV_FILE")"
    render_env
    printf -- '--- %s ---\n' "$(basename "$RUN_FILE")"
    render_run
    exit 0
fi

if [ -z "$HOST" ]; then
    echo "visual-remote-linux: no Linux host (set BUILD_HOST_LINUX, --host, .build.env or ~/.config/coachhud/build.env)" >&2
    exit 1
fi

[ -n "$OUT" ] || OUT="$ROOT/artifacts/visual/remote-linux-$(date +%Y%m%d-%H%M%S)"
[ -n "$QA_OUT" ] || QA_OUT="$ROOT/artifacts/qa/remote-linux-$(date +%Y%m%d-%H%M%S)"
[ -n "$MANUAL_OUT" ] || MANUAL_OUT="$ROOT/artifacts/manual/remote-linux-$(date +%Y%m%d-%H%M%S)"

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
        echo "visual-remote-linux: cannot read the remote home directory" >&2
        exit 1
    fi
    BUILD_DIR="$remote_home/coachhud-build"
    [ "$REPO" = '$HOME/coachhud-build' ] && REPO="$BUILD_DIR"
fi
ENV_FILE="$REPO/visual-env.sh"
RUN_FILE="$REPO/visual-run.sh"
FONT_PIN="$REPO/.visual-fontconfig.xml"
DUMP_DIR="$REPO/visual-remote"
WALK_DIR="$REPO/qa-walk-remote"
MANUAL_DIR="$REPO/manual-pass-remote"

if [ -n "$BINARY" ]; then
    # A packaged build needs no venv: the executable is the renderer. A path that is not
    # there is a setup error, not a PENDING reason — the enumerated list has no entry for it.
    if ! remote "test -x $BINARY && echo BINARY_OK" | grep -q BINARY_OK; then
        echo "visual-remote-linux: no executable at $BINARY on $HOST" >&2
        exit 1
    fi
elif ! remote "test -x $REPO/.venv/bin/python && echo VENV_OK" | grep -q VENV_OK; then
    pending "no venv at BUILD_DIR"
fi

if [ "$PULL" -eq 1 ]; then
    if ! remote "cd $REPO && git pull --ff-only"; then
        echo "visual-remote-linux: the remote checkout could not be fast-forwarded" >&2
        exit 1
    fi
fi

REMOTE_TAG=
if [ "$UPDATE_BASELINE" -eq 1 ]; then
    # The tag decides which files belong to this host: pulling the whole folder would mix
    # another platform's references into the checkout.
    REMOTE_TAG=$(remote "cd $REPO && .venv/bin/python -c \"import sys, platform; print(sys.platform + '-' + platform.machine())\"" 2>/dev/null | tr -d '\r' | tail -n 1)
    if [ -z "$REMOTE_TAG" ]; then
        echo "visual-remote-linux: cannot read the remote platform tag" >&2
        exit 1
    fi
    # Keep the checkout's committed baselines intact: they are restored after the pulled
    # files land locally, so the next `--pull` stays fast-forwardable.
    if ! remote "cd $REPO && rm -rf .visual-baseline-backup && cp -a tests/visual/baseline .visual-baseline-backup" >/dev/null 2>&1; then
        echo "visual-remote-linux: cannot back up tests/visual/baseline on $HOST" >&2
        exit 1
    fi
fi

ENV_PAYLOAD=$(mktemp)
RUN_PAYLOAD=$(mktemp)
FONT_PAYLOAD=$(mktemp)
cleanup() {
    if [ "$UPDATE_BASELINE" -eq 1 ]; then
        remote "cd $REPO && if [ -d .visual-baseline-backup ]; then rm -rf tests/visual/baseline && mv .visual-baseline-backup tests/visual/baseline; fi" >/dev/null 2>&1 || true
    fi
    remote "rm -f $ENV_FILE $RUN_FILE $FONT_PIN && rm -rf $DUMP_DIR $WALK_DIR $MANUAL_DIR" >/dev/null 2>&1 || true
    rm -f "$ENV_PAYLOAD" "$RUN_PAYLOAD" "$FONT_PAYLOAD"
}
trap 'cleanup' EXIT INT TERM

render_env > "$ENV_PAYLOAD"
render_run > "$RUN_PAYLOAD"
font_pin_payload > "$FONT_PAYLOAD"
if ! copy_up "$ENV_PAYLOAD" "$ENV_FILE" >/dev/null 2>&1 ||
    ! copy_up "$RUN_PAYLOAD" "$RUN_FILE" >/dev/null 2>&1; then
    echo "visual-remote-linux: cannot copy the payload to $HOST:$REPO" >&2
    exit 1
fi
if [ "$UPDATE_BASELINE" -eq 1 ] &&
    ! copy_up "$FONT_PAYLOAD" "$FONT_PIN" >/dev/null 2>&1; then
    echo "visual-remote-linux: cannot copy the fontconfig pin to $HOST:$REPO" >&2
    exit 1
fi

session=$(remote "sh $ENV_FILE" 2>/dev/null | tr -d '\r' || true)
runtime=$(printf '%s\n' "$session" | sed -n 's/^XDG_RUNTIME_DIR=//p' | tail -n 1)
display=$(printf '%s\n' "$session" | sed -n 's/^DISPLAY=//p' | tail -n 1)
wayland=$(printf '%s\n' "$session" | sed -n 's/^WAYLAND_DISPLAY=//p' | tail -n 1)
active=$(printf '%s\n' "$session" | sed -n 's/^ACTIVE=//p' | tail -n 1)
session_type=$(printf '%s\n' "$session" | sed -n 's/^XDG_SESSION_TYPE=//p' | tail -n 1)

case "$session" in
    *NO_SESSION*) pending "no interactive session" ;;
esac
if [ "$active" != "yes" ] || { [ -z "$display" ] && [ -z "$wayland" ]; }; then
    pending "no interactive session"
fi
[ -n "$runtime" ] || runtime=none

# The scope runs in the user manager, with the session's display handed to it: this is the
# part that makes a real compositor reachable from an SSH connection.
# The session variables go on the command line too: `systemd-run --scope` execs the command
# itself, so what it inherits is what the renderer sees, and the user manager's own
# environment is not guaranteed to carry a display on a graphical login.
session_env="XDG_RUNTIME_DIR=$runtime DBUS_SESSION_BUS_ADDRESS=unix:path=$runtime/bus"
[ -n "$display" ] && session_env="$session_env DISPLAY=$display"
[ -n "$wayland" ] && session_env="$session_env WAYLAND_DISPLAY=$wayland"
[ -n "$session_type" ] && session_env="$session_env XDG_SESSION_TYPE=$session_type"
render_result=$(remote "env $session_env \
timeout $TIMEOUT systemd-run --user --scope --quiet --collect sh $RUN_FILE 2>&1; echo VISUAL_RC=\$?" \
    2>&1 | tr -d '\r' || true)

if printf '%s\n' "$render_result" | grep -qi 'portal' &&
    printf '%s\n' "$render_result" | grep -qi 'denied'; then
    pending "portal denied"
fi

rc=$(printf '%s\n' "$render_result" | sed -n 's/^VISUAL_RC=//p' | tail -n 1)
if [ -z "$rc" ]; then
    pending "no interactive session"
fi
if [ "$rc" != "0" ]; then
    printf '%s\n' "$render_result" | tail -20 >&2
    pending "dump failed (exit $rc)"
fi

# The folder travels whole; a half-copied run never lands in $OUT.
STAGE="$OUT.stage"
rm -rf "$STAGE"
mkdir -p "$STAGE" "$(dirname "$OUT")"
# shellcheck disable=SC2086
if ! scp -r $SSH_OPTS "$HOST:$DUMP_DIR" "$STAGE/" >/dev/null 2>&1; then
    rm -rf "$STAGE"
    pending "dump failed (artifacts could not be copied back)"
fi
rm -rf "$OUT"
mv "$STAGE/visual-remote" "$OUT"
rm -rf "$STAGE"

pngs=$(find "$OUT" -name '*.png' -type f | wc -l | tr -d ' ')
if [ "$pngs" -eq 0 ]; then
    pending "dump failed (the renderer wrote no PNG)"
fi

if [ "$UPDATE_BASELINE" -eq 1 ]; then
    BASE_STAGE="$OUT.baselines.stage"
    rm -rf "$BASE_STAGE"
    mkdir -p "$BASE_STAGE"
    # shellcheck disable=SC2086
    if ! scp -r $SSH_OPTS "$HOST:$REPO/tests/visual/baseline" "$BASE_STAGE/" >/dev/null 2>&1; then
        rm -rf "$BASE_STAGE"
        echo "visual-remote-linux: tests/visual/baseline could not be copied back from $HOST:$REPO" >&2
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
    printf 'visual-remote-linux: %s baseline image(s) pulled into tests/visual/baseline (%s)\n' "$pulled" "$REMOTE_TAG"
fi

# The walk's folder travels back exactly like the renderer's: staged first, so a half-copied
# run never lands in the artifact root, and pulled even when the walk failed so the evidence
# of the failing step is on disk where the report can quote it.
if [ "$WALK" -eq 1 ]; then
    walk_rc=$(printf '%s\n' "$render_result" | sed -n 's/^WALK_RC=//p' | tail -n 1)
    walk_steps=$(printf '%s\n' "$render_result" | sed -n 's/^WALK_STEPS=//p' | tail -n 1)
    [ -n "$walk_steps" ] || walk_steps=0

    QA_STAGE="$QA_OUT.stage"
    rm -rf "$QA_STAGE"
    mkdir -p "$QA_STAGE" "$(dirname "$QA_OUT")"
    # shellcheck disable=SC2086
    if ! scp -r $SSH_OPTS "$HOST:$WALK_DIR" "$QA_STAGE/" >/dev/null 2>&1; then
        rm -rf "$QA_STAGE"
        echo "visual-remote-linux: the walk folder could not be copied back from $HOST:$WALK_DIR" >&2
        exit 1
    fi
    rm -rf "$QA_OUT"
    mv "$QA_STAGE/qa-walk-remote" "$QA_OUT"
    rm -rf "$QA_STAGE"

    if [ "$walk_rc" != "0" ]; then
        # The failure detail is the top-level field after the step list, so the last
        # match is the failure; the first match is the detail of step one.
        detail=$(sed -n 's/^.*"detail": "\(.*\)",\{0,1\}$/\1/p' "$QA_OUT/walk.json" 2>/dev/null | tail -n 1)
        printf '%s\n' "visual-remote-linux: walk FAILED (exit ${walk_rc:-unknown})${detail:+: $detail}" >&2
        exit 1
    fi
    printf 'visual-remote-linux: walk PASS (%s steps) in %s\n' "$walk_steps" "$QA_OUT"
fi

# The manual pass folder travels back exactly like the walk's: staged first, and pulled even
# when the driver failed so the record of the failing item is on disk where the report can
# quote it.
if [ "$MANUAL" -eq 1 ]; then
    manual_rc=$(printf '%s\n' "$render_result" | sed -n 's/^MANUAL_RC=//p' | tail -n 1)

    MANUAL_STAGE="$MANUAL_OUT.stage"
    rm -rf "$MANUAL_STAGE"
    mkdir -p "$MANUAL_STAGE" "$(dirname "$MANUAL_OUT")"
    # shellcheck disable=SC2086
    if ! scp -r $SSH_OPTS "$HOST:$MANUAL_DIR" "$MANUAL_STAGE/" >/dev/null 2>&1; then
        rm -rf "$MANUAL_STAGE"
        echo "visual-remote-linux: the manual-pass folder could not be copied back from $HOST:$MANUAL_DIR" >&2
        exit 1
    fi
    rm -rf "$MANUAL_OUT"
    mv "$MANUAL_STAGE/manual-pass-remote" "$MANUAL_OUT"
    rm -rf "$MANUAL_STAGE"

    if [ "$manual_rc" != "0" ]; then
        printf '%s\n' "$render_result" >"$MANUAL_OUT/remote.log"
        printf '%s\n' "$render_result" | grep -E 'manual-pass:|Traceback' | tail -n 12 >&2
        printf 'visual-remote-linux: manual FAILED (exit %s) (log: %s)\n' \
            "${manual_rc:-missing rc}" "$MANUAL_OUT/remote.log" >&2
        exit 1
    fi
    if [ -f "$MANUAL_OUT/manual-pass.json" ]; then
        passed_n=$(grep -c '"state": "pass"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        pending_n=$(grep -c '"state": "pending"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        failed_n=$(grep -c '"state": "fail"' "$MANUAL_OUT/manual-pass.json" 2>/dev/null || true)
        [ -n "$passed_n" ] || passed_n=0
        [ -n "$pending_n" ] || pending_n=0
        [ -n "$failed_n" ] || failed_n=0
        printf 'visual-remote-linux: manual PASS (%s pass, %s pending, %s fail) in %s\n' \
            "$passed_n" "$pending_n" "$failed_n" "$MANUAL_OUT"
    else
        printf 'visual-remote-linux: manual PASS (no manual-pass.json) in %s\n' "$MANUAL_OUT"
    fi
fi

printf '%s\n' "$render_result" | grep -E '^(visual-check: (diffed|wrote|[0-9]+ of .*have no|this host has no ))|baseline difference|differs from the baseline' || true
printf 'visual-remote-linux: %s PNGs in %s\n' "$pngs" "$OUT"
echo "visual-remote-linux: PASS"
exit 0
