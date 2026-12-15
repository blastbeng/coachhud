#!/bin/sh
# Build and verify a release binary on a separate test host over SSH.
#
#   BUILD_HOST=<windows-host> scripts/build-remote.sh win   [--ref main]
#   BUILD_HOST_LINUX=<linux-host> scripts/build-remote.sh linux [--ref main]
#   scripts/build-remote.sh auto [--ref main]
#
# `auto` exists because the two hosts are one dual-boot machine: exactly one OS is up, so
# it probes both, sequentially and with short timeouts, and builds on the one that answers.
# No host up is a reported SKIP (exit 3, "REMOTE: pending"); both up is ambiguous
# (exit 1) and nothing is chosen — a machine cannot be booted twice.
#
# The host never enters the repository: it comes from BUILD_HOST_WIN / BUILD_HOST_LINUX
# (or BUILD_HOST), ./.build.env or ~/.config/coachhud/build.env, all gitignored.
#
# The remote work happens through a payload this script uploads and runs there: checkout,
# dedicated .venv, the gate chain, the build and the --self-test / --doctor smoke tests.
# Artefacts are collected into dist/remote-win64/ or dist/remote-linux-x64/ (gitignored);
# BUILD_REMOTE_DEST moves that folder, which is how the tests keep their own temporary one.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
REF=main
DRY_RUN=0

usage() {
    cat >&2 <<'USAGE'
usage: scripts/build-remote.sh win|linux|auto [--ref REF] [--dry-run]

  win    build coachhud-win64.zip on the Windows host
  linux  build coachhud-linux-x64.tar.gz on the Linux host
  auto   build on whichever of the two hosts is booted (0 built, 3 no host, 1 ambiguous)

  --dry-run  print the host and the payload, upload nothing
USAGE
    exit 2
}

[ "$#" -ge 1 ] || usage
PLATFORM=$1
shift
case "$PLATFORM" in
    win | linux | auto) ;;
    *) usage ;;
esac

while [ "$#" -gt 0 ]; do
    case "$1" in
        --ref)
            [ "$#" -ge 2 ] || usage
            REF=$2
            shift 2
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

case "$REF" in
    *[!A-Za-z0-9._/-]*)
        echo "build-remote: invalid ref '$REF'" >&2
        exit 2
        ;;
esac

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

from_dotenv() {
    # Print the first value found for the given keys in the dotenv files, or nothing.
    while IFS= read -r candidate; do
        [ -f "$candidate" ] || continue
        for key in "$@"; do
            value=$(read_host "$candidate" "$key")
            if [ -n "$value" ]; then
                printf '%s\n' "$value"
                return 0
            fi
        done
    done <<EOF
$(dotenv_files)
EOF
}

#: The two roles share one machine, so BUILD_HOST is accepted for either of them.
windows_host() {
    if [ -n "${BUILD_HOST_WIN:-}" ]; then
        printf '%s\n' "$BUILD_HOST_WIN"
    elif [ -n "${BUILD_HOST:-}" ]; then
        printf '%s\n' "$BUILD_HOST"
    else
        from_dotenv BUILD_HOST_WIN BUILD_HOST
    fi
}

linux_host() {
    if [ -n "${BUILD_HOST_LINUX:-}" ]; then
        printf '%s\n' "$BUILD_HOST_LINUX"
    elif [ -n "${BUILD_HOST:-}" ]; then
        printf '%s\n' "$BUILD_HOST"
    else
        from_dotenv BUILD_HOST_LINUX BUILD_HOST
    fi
}

# A dedicated known_hosts per role: the same address is served by two different OSes, and a
# key learned while Windows was booted must not make the Linux round look like a MITM.
ssh_opts() {
    printf '%s' "-o UserKnownHostsFile=$HOME/.ssh/known_hosts_coachhud_$1 \
-o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=accept-new \
-o ControlMaster=no -o ControlPath=none -o BatchMode=yes -o ConnectTimeout=6"
}

remote() {
    # shellcheck disable=SC2086  # the option list is intentionally split into words
    ssh $(ssh_opts "$1") "$2" "$3"
}

copy_up() {
    # shellcheck disable=SC2086
    scp -q $(ssh_opts "$1") "$3" "$2:$4"
}

copy_down() {
    # shellcheck disable=SC2086
    scp -q $(ssh_opts "$1") "$2:$3" "$4"
}

host_up() {
    # A closed port, a refused credential or a timeout means the other OS is booted.
    [ -n "$1" ] || return 1
    remote "$2" "$1" "echo ok" >/dev/null 2>&1
}

pending_skip() {
    echo "SKIP: $1" >&2
    echo "REMOTE: pending" >&2
    exit 3
}

# --- Windows ---------------------------------------------------------------------------

windows_payload() {
    # The Windows half already exists as its own file; @@REF@@ is filled in here.
    sed "s|@@REF@@|$REF|g" "$ROOT/scripts/build-remote.ps1"
}

run_windows() {
    host=$1
    if [ "$DRY_RUN" -eq 1 ]; then
        printf 'target: win\n'
        printf 'host: %s\n' "${host:-(unset)}"
        printf 'ref: %s\n' "$REF"
        printf -- '--- build-remote.ps1 ---\n'
        windows_payload
        exit 0
    fi

    SCRIPT=$(mktemp)
    LOG=$(mktemp)
    REMOTE_SCRIPT="coachhud-build-remote-$$.ps1"
    cleanup() {
        rm -f "$SCRIPT" "$LOG"
        remote win "$host" "del /q $REMOTE_SCRIPT" >/dev/null 2>&1 || true
    }
    trap cleanup EXIT

    windows_payload > "$SCRIPT"

    echo "build-remote: $host ref $REF"
    # The payload is copied and run with -File, not streamed into `powershell -Command -`:
    # Windows PowerShell 5.1 answers a piped script with "ReadLine method not supported"
    # and never executes it, so streaming works only on a host that has PowerShell 7.
    copy_up win "$host" "$SCRIPT" "$REMOTE_SCRIPT"
    status=0
    remote win "$host" "powershell -NoProfile -ExecutionPolicy Bypass -File $REMOTE_SCRIPT" \
        > "$LOG" 2>&1 || status=$?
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
    DEST=${BUILD_REMOTE_DEST:-"$ROOT/dist/remote-win64"}
    mkdir -p "$DEST"

    echo "build-remote: collecting from $REMOTE_DIST_POSIX"
    for asset in coachhud-win64.zip SHA256SUMS; do
        if copy_down win "$host" "$REMOTE_DIST_POSIX/$asset" "$DEST/$asset"; then
            echo "  -> $DEST/$asset"
        else
            echo "build-remote: could not collect $asset" >&2
            exit 1
        fi
    done

    echo "build-remote: Windows build verified on $host"
}

# --- Linux -----------------------------------------------------------------------------

linux_payload() {
    # The payload runs on the Linux host: checkout, venv, gates, build, smoke tests. The
    # placeholders are filled in by the caller, so nothing here depends on the local shell.
    cat <<'EOF'
#!/bin/sh
# generated by scripts/build-remote.sh -- deleted after the run
set -eu
REPO=@@REPO@@
REF=@@REF@@
REPO_URL=${BUILD_REPO_URL:-https://github.com/blastbeng/coachhud}

mkdir -p "$REPO"
if [ ! -d "$REPO/.git" ]; then
    # A workspace left behind by an interrupted run is adopted, not a fatal error:
    # `git clone` refuses a non-empty directory and nobody should clean up by hand.
    git -C "$REPO" init -q
    git -C "$REPO" remote add origin "$REPO_URL"
fi
git -C "$REPO" fetch --all --prune
git -C "$REPO" checkout "$REF"
git -C "$REPO" pull --ff-only

PY="$REPO/.venv/bin/python"
if [ ! -x "$PY" ]; then
    python3 -m venv "$REPO/.venv"
fi
if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)'; then
    # Installing an interpreter here is out of bounds: the round stays PENDING.
    echo "SKIP: Python 3.12+ is required; this host has $("$PY" -V 2>&1)"
    echo "REMOTE: pending"
    exit 3
fi
"$PY" -m pip install --quiet --upgrade pip
cd "$REPO"
"$PY" -m pip install --quiet -e ".[dev,packaging]"

echo "build-remote: gates"
"$PY" scripts/run_steps.py all

echo "build-remote: build"
sh scripts/build-linux.sh

echo "build-remote: smoke test on the packaged binary"
"$REPO/dist/coachhud/coachhud" --doctor

echo "COACHHUD_ARTIFACTS=$REPO/dist"
EOF
}

run_linux() {
    host=$1
    if [ -n "${LINUX_BUILD_DIR:-}" ]; then
        DEFAULT_DIR=0
        build_dir=$LINUX_BUILD_DIR
    else
        DEFAULT_DIR=1
        build_dir='$HOME/coachhud-build'
    fi
    repo=${LINUX_REPO:-$build_dir}

    if [ "$DRY_RUN" -eq 1 ]; then
        printf 'target: linux\n'
        printf 'host: %s\n' "${host:-(unset)}"
        printf 'repo: %s\n' "$repo"
        printf 'ref: %s\n' "$REF"
        printf -- '--- build-remote-linux.sh ---\n'
        linux_payload | sed "s|@@REPO@@|$repo|g; s|@@REF@@|$REF|g"
        exit 0
    fi

    if [ "$DEFAULT_DIR" -eq 1 ]; then
        remote_home=$(remote linux "$host" 'printf %s "$HOME"' 2>/dev/null | tr -d '\r' || true)
        if [ -z "$remote_home" ]; then
            echo "build-remote: cannot read the remote home directory" >&2
            exit 1
        fi
        build_dir="$remote_home/coachhud-build"
        [ "$repo" = '$HOME/coachhud-build' ] && repo=$build_dir
    fi

    PAYLOAD=$(mktemp)
    LOG=$(mktemp)
    # Outside the checkout on purpose: the hygiene gate scans everything under the repository,
    # and a payload left there by an interrupted run made the next remote `test` step fail with
    # "absolute home path" — a real run found it, no dry run could have.
    REMOTE_PAYLOAD="/tmp/coachhud-build-remote-$$.sh"
    cleanup() {
        remote linux "$host" "rm -f $REMOTE_PAYLOAD" >/dev/null 2>&1 || true
        rm -f "$PAYLOAD" "$LOG"
    }
    trap cleanup EXIT

    linux_payload | sed "s|@@REPO@@|$repo|g; s|@@REF@@|$REF|g" > "$PAYLOAD"

    echo "build-remote: $host ref $REF (linux)"
    copy_up linux "$host" "$PAYLOAD" "$REMOTE_PAYLOAD"
    status=0
    remote linux "$host" "sh $REMOTE_PAYLOAD" > "$LOG" 2>&1 || status=$?
    cat "$LOG"
    if [ "$status" -eq 3 ]; then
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

    DEST=${BUILD_REMOTE_DEST:-"$ROOT/dist/remote-linux-x64"}
    mkdir -p "$DEST"

    echo "build-remote: collecting from $REMOTE_DIST"
    for asset in coachhud-linux-x64.tar.gz SHA256SUMS; do
        if copy_down linux "$host" "$REMOTE_DIST/$asset" "$DEST/$asset"; then
            echo "  -> $DEST/$asset"
        else
            echo "build-remote: could not collect $asset" >&2
            exit 1
        fi
    done

    echo "build-remote: Linux build verified on $host"
}

# --- Dispatch --------------------------------------------------------------------------

case "$PLATFORM" in
    win)
        host=$(windows_host)
        # A dry run renders the payload without a host: that is what makes it testable.
        [ -n "$host" ] || [ "$DRY_RUN" -eq 1 ] ||
            pending_skip "BUILD_HOST_WIN is not set (env, .build.env or ~/.config/coachhud/build.env)"
        if [ "$DRY_RUN" -eq 0 ] && ! host_up "$host" win; then
            pending_skip "host unreachable"
        fi
        run_windows "$host"
        ;;
    linux)
        host=$(linux_host)
        [ -n "$host" ] || [ "$DRY_RUN" -eq 1 ] ||
            pending_skip "BUILD_HOST_LINUX is not set (env, .build.env or ~/.config/coachhud/build.env)"
        if [ "$DRY_RUN" -eq 0 ] && ! host_up "$host" linux; then
            pending_skip "host unreachable"
        fi
        run_linux "$host"
        ;;
    auto)
        win=$(windows_host)
        lin=$(linux_host)
        up_win=0
        up_linux=0
        host_up "$win" win && up_win=1
        host_up "$lin" linux && up_linux=1
        if [ "$up_win" -eq 1 ] && [ "$up_linux" -eq 1 ]; then
            echo "build-remote: AMBIGUOUS — both hosts answered ($win, $lin)" >&2
            echo "build-remote: one machine cannot be booted twice; run 'win' or 'linux' explicitly" >&2
            exit 1
        fi
        if [ "$up_win" -eq 0 ] && [ "$up_linux" -eq 0 ]; then
            pending_skip "no host up"
        fi
        if [ "$up_win" -eq 1 ]; then
            run_windows "$win"
        else
            run_linux "$lin"
        fi
        ;;
esac
