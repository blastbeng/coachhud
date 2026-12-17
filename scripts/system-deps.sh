#!/bin/sh
# System packages, in one place: check, list or install what scripts/system-deps.txt names.
#
#   scripts/system-deps.sh --check     report what is missing, exit 1 (the gate; never installs)
#   scripts/system-deps.sh --optional  report the optional group only, always exit 0
#   scripts/system-deps.sh --list      print every package with its group and version
#   scripts/system-deps.sh --install   install the missing required ones (local machine, sudo)
#
# Three rules this script follows: it never upgrades, removes or purges anything; it never
# touches Python packages (those live in .venv); and it never waits for a password. When
# `sudo -n true` fails the missing packages are printed and the caller marks the affected
# checks PENDING instead of hanging.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
MANIFEST=${SYSTEM_DEPS_MANIFEST:-$SCRIPT_DIR/system-deps.txt}
TAB=$(printf '\t')

usage() {
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
}

mode=check
want_group=required
case "${1:---check}" in
    --check) mode=check ;;
    --optional)
        mode=optional
        want_group=optional
        ;;
    --install) mode=install ;;
    --list) mode=list ;;
    -h | --help)
        usage
        exit 0
        ;;
    *)
        echo "system-deps: unknown mode '$1' (use --check, --optional, --list or --install)" >&2
        exit 1
        ;;
esac

if [ ! -f "$MANIFEST" ]; then
    echo "system-deps: manifest not found: $MANIFEST" >&2
    exit 1
fi

# The manifest is Linux-only by nature: elsewhere this is a no-op report, not a failure.
if [ "$(uname -s)" != "Linux" ]; then
    echo "system packages: not applicable on $(uname -s)"
    exit 0
fi
if ! command -v dpkg-query >/dev/null 2>&1 || ! command -v dpkg >/dev/null 2>&1; then
    echo "system packages: no dpkg on this distribution; see docs/development/system-dependencies.md"
    exit 0
fi

listing=$(mktemp)
trap 'rm -f "$listing"' EXIT INT TERM

# name <TAB> minimum-version <TAB> reason <TAB> group, from `name  # reason, >=minimum`.
# A `# group: <name>` comment line switches the group of everything below it; the group of a
# package without a marker above it is `required`, which is what the gate covers.
awk -F'#' -v default_group=required '
    BEGIN { group = default_group }
    /^[[:space:]]*$/ { next }
    {
        name = $1
        gsub(/[[:space:]]/, "", name)
    }
    name == "" {
        if ($2 ~ /^[[:space:]]*group[[:space:]]*:/) {
            marker = $2
            sub(/^[[:space:]]*group[[:space:]]*:[[:space:]]*/, "", marker)
            gsub(/[[:space:]]+$/, "", marker)
            group = (marker == "" ? default_group : marker)
        }
        next
    }
    {
        comment = $2
        minimum = ""
        if (match(comment, />=[^,[:space:]]+/)) {
            minimum = substr(comment, RSTART + 2, RLENGTH - 2)
        }
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", comment)
        print name "\t" minimum "\t" comment "\t" group
    }
' "$MANIFEST" >"$listing"

if [ ! -s "$listing" ]; then
    echo "system-deps: the manifest names no package" >&2
    exit 1
fi

installed_version() {
    dpkg-query -W -f='${Version}' "$1" 2>/dev/null || true
}

present() {
    dpkg -s "$1" >/dev/null 2>&1
}

version_ok() {
    # $1 resolved version, $2 minimum from the manifest (empty means "any version")
    if [ -z "$2" ]; then
        return 0
    fi
    dpkg --compare-versions "$1" ge "$2"
}

collect() {
    # Print "name <TAB> minimum <TAB> reason <TAB> state" for everything unusable
    # in the group being asked about.
    while IFS=$TAB read -r name minimum reason group; do
        [ "$group" = "$want_group" ] || continue
        if ! present "$name"; then
            printf '%s\t%s\t%s\tmissing\n' "$name" "$minimum" "$reason"
            continue
        fi
        version=$(installed_version "$name")
        if ! version_ok "$version" "$minimum"; then
            printf '%s\t%s\t%s\t%s\n' "$name" "$minimum" "$reason" "$version"
        fi
    done <"$listing"
}

if [ "$mode" = list ]; then
    printf '%-22s %-26s %-10s %s\n' PACKAGE VERSION GROUP REASON
    while IFS=$TAB read -r name minimum reason group; do
        version=$(installed_version "$name")
        if ! present "$name"; then
            version="(not installed)"
        fi
        printf '%-22s %-26s %-10s %s\n' "$name" "$version" "$group" "$reason"
    done <"$listing"
    exit 0
fi

problems=$(collect)
total=$(awk -F"$TAB" -v want="$want_group" '$4 == want' "$listing" | wc -l | tr -d ' ')
if [ -z "$problems" ]; then
    if [ "$mode" = optional ]; then
        echo "optional system packages: all $total present"
    else
        echo "system packages: all $total present"
    fi
    exit 0
fi

missing_names=$(printf '%s\n' "$problems" | cut -f1 | tr '\n' ' ')
count=$(printf '%s\n' "$problems" | wc -l | tr -d ' ')

if [ "$mode" = optional ]; then
    # A gate must never fail over an optional package: this mode reports and always exits 0.
    printf '%s\n' "$problems" | while IFS=$TAB read -r name minimum reason state; do
        suffix=""
        if [ -n "$minimum" ]; then
            suffix=" (needs >=$minimum)"
        fi
        if [ "$state" = "missing" ]; then
            echo "optional: $name$suffix — $reason"
        else
            echo "optional: $name $state$suffix — $reason"
        fi
    done
    echo "optional system packages: $count not installed — the app works without them: the voice"
    echo "  settings name the system voice, the picker stays on one screenshot per request without"
    echo "  the PipeWire elements, and footage acquisition needs ffmpeg. Install what you want with"
    echo "  your package manager; no gate and no release depends on this group."
    exit 0
fi

if [ "$mode" = check ]; then
    printf '%s\n' "$problems" | while IFS=$TAB read -r name minimum reason state; do
        if [ "$state" = "missing" ]; then
            suffix=""
            if [ -n "$minimum" ]; then
                suffix=" (needs >=$minimum)"
            fi
            echo "missing: $name$suffix — $reason"
        else
            suffix=""
            if [ -n "$minimum" ]; then
                suffix=" (needs >=$minimum)"
            fi
            echo "outdated: $name $state$suffix — $reason"
        fi
    done
    echo "system-deps: $count package(s) missing or too old; run 'make deps' once" >&2
    exit 1
fi

# --- install: explicit, idempotent, never interactive -------------------------
if ! sudo -n true 2>/dev/null; then
    echo "system-deps: sudo needs a password in this session, so nothing is installed." >&2
    echo "system-deps: the gate marks these PENDING; install them yourself when convenient:" >&2
    printf '%s\n' "$problems" | while IFS=$TAB read -r name minimum reason state; do
        printf '    %-22s %s\n' "$name" "$reason" >&2
    done
    echo "PENDING: system packages not installed (non-interactive sudo unavailable)" >&2
    # 3 is the project-wide "skipped / pending, with the reason on stderr" code. This path
    # answers rather than fails: nothing is broken, the packages simply cannot be installed
    # without a password in this session.
    exit 3
fi

cache=/var/cache/apt/pkgcache.bin
refresh=1
if [ -f "$cache" ]; then
    age=$(($(date +%s) - $(stat -c %Y "$cache")))
    if [ "$age" -lt 86400 ]; then
        refresh=0
    fi
fi
if [ "$refresh" -eq 1 ]; then
    echo "system-deps: refreshing the apt cache (older than 24h)"
    # A runner can carry an unrelated third-party source whose InRelease is gone or
    # forbidden; apt-get update then exits 100 even though every Ubuntu mirror worked.
    # The refresh is best-effort: the install below still has to succeed and the
    # post-install verification is what fails loudly when a manifest package cannot
    # be installed.
    if ! sudo -n apt-get update -qq; then
        echo "system-deps: apt-get update reported an error; continuing with the cache" >&2
    fi
fi

echo "system-deps: installing$missing_names"
# shellcheck disable=SC2086 # the package list is whitespace-separated on purpose
if ! sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    $missing_names; then
    echo "system-deps: apt-get install reported an error; verifying what landed" >&2
fi

# Verify, and fail loudly: an install that silently did nothing is worse than none.
failed=0
for name in $missing_names; do
    minimum=$(awk -F"$TAB" -v want="$name" '$1 == want { print $2 }' "$listing")
    version=$(installed_version "$name")
    if ! present "$name"; then
        echo "system-deps: $name is still missing after the install" >&2
        failed=1
    elif ! version_ok "$version" "$minimum"; then
        echo "system-deps: $name is $version, older than the required >=$minimum" >&2
        failed=1
    else
        echo "system-deps: installed $name $version"
    fi
done

if [ "$failed" -ne 0 ]; then
    exit 1
fi
echo "system-deps: done"
