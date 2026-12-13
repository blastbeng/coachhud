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
if [ -z "$HOST" ]; then
    for candidate in "$ROOT/.build.env" "$HOME/.config/coachhud/build.env"; do
        [ -f "$candidate" ] || continue
        HOST=$(read_host "$candidate")
        [ -n "$HOST" ] && break
    done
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
trap 'rm -f "$SCRIPT" "$LOG"' EXIT

sed "s|@@REF@@|$REF|g" "$ROOT/scripts/build-remote.ps1" > "$SCRIPT"

echo "build-remote: $HOST ref $REF"
status=0
ssh -o BatchMode=yes "$HOST" \
    "powershell -NoProfile -ExecutionPolicy Bypass -Command -" < "$SCRIPT" > "$LOG" 2>&1 || status=$?
cat "$LOG"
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
