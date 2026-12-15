#!/bin/sh
# Build and verify the Windows binary on a separate Windows host over SSH.
#
#   BUILD_HOST=<windows-host> scripts/build-remote.sh win [--ref main]
#
# The host never enters the repository: it comes from BUILD_HOST, ./.build.env
# or ~/.config/coachhud/build.env (all gitignored). An unreachable host is a
# reported SKIP, never a silent failure: exit code 3 and "REMOTE: pending".
#
# The remote work happens through scripts/build-remote.ps1, streamed over ssh
# and executed there: checkout, dedicated .venv, check.ps1, build-exe.ps1 and
# the --self-test / --doctor smoke tests. Artefacts are collected into
# dist/remote-win64/ (gitignored).
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
REF=main

usage() {
    echo "usage: scripts/build-remote.sh win [--ref REF]" >&2
    exit 2
}

[ "${1:-}" = "win" ] || usage
shift
while [ "$#" -gt 0 ]; do
    case "$1" in
        --ref)
            [ "$#" -ge 2 ] || usage
            REF=$2
            shift 2
            ;;
        *)
            usage
            ;;
    esac
done

case "$REF" in
    *[!A-Za-z0-9._/-]*)
        echo "build-remote: invalid ref '$REF'" >&2
        exit 2
        ;;
esac

read_host() {
    # Read BUILD_HOST=... from a dotenv-style file, without sourcing it.
    sed -n 's/^[[:space:]]*BUILD_HOST[[:space:]]*=[[:space:]]*//p' "$1" \
        | tail -n 1 \
        | tr -d '\r' \
        | sed 's/^"//; s/"$//; s/^'\''//; s/'\''$//'
}

HOST=${BUILD_HOST:-}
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
        HOST=$(read_host "$candidate")
        [ -n "$HOST" ] && break
    done <<EOF
$(dotenv_files)
EOF
fi

if [ -z "$HOST" ]; then
    echo "SKIP: BUILD_HOST is not set (env, .build.env or ~/.config/coachhud/build.env)" >&2
    echo "REMOTE: pending" >&2
    exit 3
fi

if ! ssh -o BatchMode=yes -o ConnectTimeout=5 "$HOST" "echo ok" >/dev/null 2>&1; then
    echo "SKIP: host unreachable" >&2
    echo "REMOTE: pending" >&2
    exit 3
fi

SCRIPT=$(mktemp)
LOG=$(mktemp)
REMOTE_SCRIPT="coachhud-build-remote-$$.ps1"
cleanup() {
    rm -f "$SCRIPT" "$LOG"
    ssh -o BatchMode=yes -o ConnectTimeout=5 "$HOST" "del /q $REMOTE_SCRIPT" >/dev/null 2>&1 || true
}
trap cleanup EXIT

sed "s|@@REF@@|$REF|g" "$ROOT/scripts/build-remote.ps1" > "$SCRIPT"

echo "build-remote: $HOST ref $REF"
# The payload is copied and run with -File, not streamed into `powershell -Command -`:
# Windows PowerShell 5.1 answers a piped script with "ReadLine method not supported"
# and never executes it, so streaming works only on a host that has PowerShell 7.
scp -q -o BatchMode=yes -o ConnectTimeout=10 "$SCRIPT" "$HOST:$REMOTE_SCRIPT"
status=0
ssh -o BatchMode=yes "$HOST" \
    "powershell -NoProfile -ExecutionPolicy Bypass -File $REMOTE_SCRIPT" > "$LOG" 2>&1 || status=$?
cat "$LOG"
if [ "$status" -eq 3 ]; then
    # The host answered and said why it cannot run the suite (a missing interpreter, for
    # example). That is a PENDING check, not a broken build.
    echo "REMOTE: pending" >&2
    exit 3
fi
if [ "$status" -ne 0 ]; then
    echo "build-remote: the remote build failed (exit $status)" >&2
    exit "$status"
fi

REMOTE_DIST=$(sed -n 's/^COACHHUD_ARTIFACTS=//p' "$LOG" | tr -d '\r' | tail -n 1)
if [ -z "$REMOTE_DIST" ]; then
    echo "build-remote: the remote build printed no artefact path" >&2
    exit 1
fi

REMOTE_DIST_POSIX=$(printf '%s' "$REMOTE_DIST" | tr '\\' '/')
DEST="$ROOT/dist/remote-win64"
mkdir -p "$DEST"

echo "build-remote: collecting from $REMOTE_DIST_POSIX"
for asset in coachhud-win64.zip SHA256SUMS; do
    if scp -q "$HOST:$REMOTE_DIST_POSIX/$asset" "$DEST/$asset"; then
        echo "  -> $DEST/$asset"
    else
        echo "build-remote: could not collect $asset" >&2
        exit 1
    fi
done

echo "build-remote: Windows build verified on $HOST"
