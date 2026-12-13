#!/bin/sh
# Build the Linux onedir tree and the release tarball inside ./.venv.
#
#   scripts/build-linux.sh
#
# Nothing is installed globally: PyInstaller runs from the project environment and
# the artefacts stay in dist/ (gitignored). The result is smoke-tested with
# `--self-test`, so a tree that cannot start never reaches a release.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PY="$ROOT/.venv/bin/python"
DIST="$ROOT/dist"
TARBALL="$DIST/coachhud-linux-x64.tar.gz"

if [ ! -x "$PY" ]; then
    echo "build-linux: no .venv at $ROOT/.venv — run scripts/dev-env.sh first" >&2
    exit 1
fi

"$PY" "$ROOT/scripts/require-venv.py"

cd "$ROOT"
echo "build-linux: pyinstaller packaging/coachhud.spec"
"$PY" -m PyInstaller --clean --noconfirm --distpath "$DIST" --workpath "$ROOT/build" \
    packaging/coachhud.spec

BIN="$DIST/coachhud/coachhud"
if [ ! -x "$BIN" ]; then
    echo "build-linux: $BIN was not produced" >&2
    exit 1
fi

echo "build-linux: smoke test ($BIN --self-test)"
if ! OUTPUT=$("$BIN" --self-test 2>&1); then
    printf '%s\n' "$OUTPUT"
    echo "build-linux: the packaged binary failed the self-test" >&2
    exit 1
fi
printf '%s\n' "$OUTPUT"
case "$OUTPUT" in
    *"checks passed"*) ;;
    *)
        echo "build-linux: the self-test printed no summary" >&2
        exit 1
        ;;
esac

echo "build-linux: packing $TARBALL"
tar -C "$DIST" -czf "$TARBALL" coachhud
if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$TARBALL" > "$DIST/SHA256SUMS"
    cat "$DIST/SHA256SUMS"
fi
echo "build-linux: ready — $TARBALL"
