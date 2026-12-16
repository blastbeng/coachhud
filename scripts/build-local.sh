#!/bin/sh
# Build the release artefacts for the machine you are on, inside ./.venv.
#
#   scripts/build-local.sh
#
# Linux and the Windows shells that can run POSIX scripts (Git Bash / MSYS2)
# are supported; the heavy lifting stays in build-linux.sh / build-exe.ps1, so
# there is never a second, drifting copy of the build. On Windows prefer
# build-remote.sh win to build on a real Windows host.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

case "$(uname -s)" in
    Linux*)
        exec sh "$ROOT/scripts/build-linux.sh"
        ;;
    MINGW* | MSYS* | CYGWIN*)
        if ! command -v pwsh >/dev/null 2>&1; then
            echo "build-local: pwsh is required on Windows (install PowerShell 7)" >&2
            exit 1
        fi
        exec pwsh -NoProfile -File "$ROOT/scripts/build-exe.ps1"
        ;;
    Darwin*)
        echo "build-local: macOS is not a supported release target" >&2
        exit 1
        ;;
    *)
        echo "build-local: unsupported platform $(uname -s)" >&2
        exit 1
        ;;
esac
