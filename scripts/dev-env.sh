#!/bin/sh
# Create (or refresh) the single, gitignored virtual environment of this repo.
#
# Nothing is installed globally: every command below targets ./.venv.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENV="$ROOT/.venv"
PYTHON_BIN=${PYTHON_BIN:-python3}

if [ -n "${VIRTUAL_ENV:-}" ] && [ "${VIRTUAL_ENV%/}" != "$VENV" ]; then
    echo "dev-env: a different environment is active (${VIRTUAL_ENV}); leave it first" >&2
    exit 1
fi

if [ ! -x "$VENV/bin/python" ]; then
    echo "dev-env: creating $VENV with $PYTHON_BIN"
    "$PYTHON_BIN" -m venv "$VENV"
fi

echo "dev-env: installing project plus dev, packaging and media extras into $VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$ROOT/requirements-dev.txt"

"$VENV/bin/python" "$ROOT/scripts/require-venv.py"
echo "dev-env: ready. Run 'make check' or $VENV/bin/python scripts/run_steps.py all"
