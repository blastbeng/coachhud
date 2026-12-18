"""scripts/system-deps.sh: the manifest, --check, --list and the install safety rules.

Everything here runs against a fake ``dpkg``/``dpkg-query``/``sudo`` in a temporary
PATH, so the tests are offline, need no root and cannot touch the machine they run on.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "system-deps.sh"
MANIFEST = ROOT / "scripts" / "system-deps.txt"

pytestmark = pytest.mark.skipif(
    platform.system() != "Linux" or shutil.which("sh") is None,
    reason="the manifest names Linux packages; the script is a no-op elsewhere",
)

FAKE_DPKG = """#!/bin/sh
dir=$FAKE_DPKG_DIR
case "$1" in
    -s)
        [ -f "$dir/$2.version" ] && exit 0
        echo "dpkg-query: package '$2' is not installed" >&2
        exit 1
        ;;
    -W)
        [ -f "$dir/$3.version" ] || exit 1
        cat "$dir/$3.version"
        exit 0
        ;;
    --compare-versions)
        # $2 = version, $3 = operator, $4 = minimum
        lowest=$(printf '%s\\n%s\\n' "$2" "$4" | sort -V | head -1)
        [ "$lowest" = "$4" ] && exit 0
        exit 1
        ;;
esac
exit 2
"""

FAKE_SUDO_OK = """#!/bin/sh
[ "$1" = "-n" ] && shift
[ "$1" = "true" ] && exit 0
echo "$@" >>"$FAKE_SUDO_LOG"
for arg in "$@"; do
    case "$arg" in
        -* | env | apt-get | install | update | *=*) continue ;;
        *) echo "99999999.0" >"$FAKE_DPKG_DIR/$arg.version" ;;
    esac
done
exit 0
"""

FAKE_SUDO_LOCKED = """#!/bin/sh
echo "sudo: a password is required" >&2
exit 1
"""

FAKE_SUDO_UPDATE_BROKEN = """#!/bin/sh
[ "$1" = "-n" ] && shift
[ "$1" = "true" ] && exit 0
printf '%s\\n' "$*" >>"$FAKE_SUDO_LOG"
case " $* " in
    *" apt-get update "*)
        echo "E: The repository is no longer signed." >&2
        exit 100
        ;;
esac
if [ "$1" = "env" ]; then
    shift
    while [ "$#" -gt 0 ]; do
        case "$1" in
            *=*) shift ;;
            *) break ;;
        esac
    done
fi
if [ "$1" = "apt-get" ] && [ "$2" = "install" ]; then
    shift 2
    for arg in "$@"; do
        case "$arg" in
            -* | install) continue ;;
            *) echo "99999999.0" >"$FAKE_DPKG_DIR/$arg.version" ;;
        esac
    done
fi
exit 0
"""

FAKE_SUDO_INSTALL_FAILS = """#!/bin/sh
[ "$1" = "-n" ] && shift
[ "$1" = "true" ] && exit 0
printf '%s\\n' "$*" >>"$FAKE_SUDO_LOG"
if [ "$1" = "env" ]; then
    echo "E: Unable to locate package" >&2
    exit 100
fi
exit 0
"""

FAKE_UNAME = """#!/bin/sh
echo "${FAKE_UNAME_VALUE:-Linux}"
"""


def _manifest_entries() -> list[tuple[str, str, str]]:
    entries = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, _, comment = line.partition("#")
        minimum = ""
        match = re.search(r">=([^,\s]+)", comment)
        if match:
            minimum = match.group(1)
        entries.append((name.strip(), minimum, comment.strip()))
    return entries


def _harness(
    tmp_path: Path,
    *,
    installed: dict[str, str],
    sudo: str = FAKE_SUDO_OK,
    refresh: bool = False,
):
    """Build a PATH with fake dpkg, dpkg-query, sudo and uname; return (env, dirs)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    state = tmp_path / "state"
    state.mkdir()

    for name in ("dpkg", "dpkg-query"):
        path = bin_dir / name
        path.write_text(FAKE_DPKG, encoding="utf-8")
        path.chmod(0o755)
    (bin_dir / "sudo").write_text(sudo, encoding="utf-8")
    (bin_dir / "sudo").chmod(0o755)
    (bin_dir / "uname").write_text(FAKE_UNAME, encoding="utf-8")
    (bin_dir / "uname").chmod(0o755)
    if refresh:
        # An old cache timestamp forces the 24h-honest refresh path regardless of the host.
        (bin_dir / "stat").write_text("#!/bin/sh\necho 0\n", encoding="utf-8")
        (bin_dir / "stat").chmod(0o755)

    for package, version in installed.items():
        (state / f"{package}.version").write_text(version, encoding="utf-8")

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FAKE_DPKG_DIR": str(state),
        "FAKE_SUDO_LOG": str(tmp_path / "sudo.log"),
        "SYSTEM_DEPS_MANIFEST": str(MANIFEST),
    }
    return env, state


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        check=False,
    )


def _everything_installed() -> dict[str, str]:
    return {name: "99999999.0" for name, _, _ in _manifest_entries()}


def test_the_manifest_names_valid_packages_with_a_reason() -> None:
    entries = _manifest_entries()
    assert len(entries) >= 10
    names = [name for name, _, _ in entries]
    assert len(names) == len(set(names)), "a package is listed twice"
    for name, minimum, reason in entries:
        assert re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", name), name
        assert reason, f"{name} has no reason"
        assert ">=" in reason, f"{name} states no minimum version"
        if minimum:
            assert re.fullmatch(r"\d[\w.+~:-]*", minimum), (name, minimum)


def test_check_passes_when_every_package_is_present(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed=_everything_installed())
    result = _run(["--check"], env)
    assert result.returncode == 0, result.stderr
    assert "all" in result.stdout and "present" in result.stdout


def test_check_lists_a_missing_package_and_fails(tmp_path: Path) -> None:
    installed = _everything_installed()
    del installed["libxcb-cursor0"]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--check"], env)

    assert result.returncode == 1
    assert "missing: libxcb-cursor0" in result.stdout
    assert ">=0.1.2" in result.stdout
    assert "make deps" in result.stderr


def test_check_reports_an_old_version_as_outdated(tmp_path: Path) -> None:
    installed = _everything_installed()
    installed["libdbus-1-3"] = "1.8.0"
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--check"], env)

    assert result.returncode == 1
    assert "outdated: libdbus-1-3 1.8.0" in result.stdout


def test_list_prints_resolved_versions_and_absent_packages(tmp_path: Path) -> None:
    installed = _everything_installed()
    installed["libgl1"] = "1.7.0-1build1"
    del installed["xvfb"]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--list"], env)

    assert result.returncode == 0
    assert "PACKAGE" in result.stdout
    assert "libgl1" in result.stdout and "1.7.0-1build1" in result.stdout
    assert "(not installed)" in result.stdout


def test_install_refuses_to_hang_when_sudo_needs_a_password(tmp_path: Path) -> None:
    installed = _everything_installed()
    del installed["xdg-desktop-portal"]
    env, _ = _harness(tmp_path, installed=installed, sudo=FAKE_SUDO_LOCKED)

    result = _run(["--install"], env)

    # A package that cannot be installed without a password is PENDING, not an error:
    # the brief names 3 for "skipped / pending, reason on stderr" and says this install
    # path marks the affected checks PENDING instead of failing.
    assert result.returncode == 3
    assert "PENDING" in result.stderr
    assert "xdg-desktop-portal" in result.stderr
    assert "password" in result.stderr
    assert _sudo_calls(tmp_path) == [], "nothing may be executed without non-interactive sudo"


def test_install_only_installs_the_missing_packages_and_verifies_them(tmp_path: Path) -> None:
    installed = _everything_installed()
    del installed["libxcb-xinerama0"]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--install"], env)

    assert result.returncode == 0, result.stderr
    calls = _sudo_calls(tmp_path)
    install = [call for call in calls if "apt-get install" in call]
    assert len(install) == 1, calls
    assert "--no-install-recommends" in install[0]
    assert "libxcb-xinerama0" in install[0]
    assert "libgl1" not in install[0], "only the missing package is named"
    assert "installed libxcb-xinerama0 99999999.0" in result.stdout
    for forbidden in ("upgrade", "dist-upgrade", "autoremove", "purge", " remove"):
        assert all(forbidden not in call for call in calls), forbidden


def test_install_survives_an_unrelated_broken_apt_source(tmp_path: Path) -> None:
    """A runner with an unrelated dead third-party repo still installs from the manifest.

    The refresh is best-effort; the install and the post-install verification decide the
    result, so a broken source that is not ours cannot turn the gate red by itself.
    """
    installed = _everything_installed()
    del installed["libxcb-xinerama0"]
    env, _ = _harness(tmp_path, installed=installed, sudo=FAKE_SUDO_UPDATE_BROKEN, refresh=True)

    result = _run(["--install"], env)

    assert result.returncode == 0, result.stderr
    assert "apt-get update reported an error" in result.stderr
    assert "installed libxcb-xinerama0 99999999.0" in result.stdout


def test_install_still_fails_loudly_when_the_package_cannot_be_installed(
    tmp_path: Path,
) -> None:
    """Tolerating the refresh never hides a real install failure."""
    installed = _everything_installed()
    del installed["libxcb-xinerama0"]
    env, _ = _harness(tmp_path, installed=installed, sudo=FAKE_SUDO_INSTALL_FAILS)

    result = _run(["--install"], env)

    assert result.returncode == 1
    assert "libxcb-xinerama0 is still missing after the install" in result.stderr


def test_a_linux_box_without_dpkg_is_a_report_not_a_failure(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed={})
    # A PATH with the shell tools the script uses but no dpkg at all: this is how a
    # Fedora or Arch machine looks to it.
    tools = ("awk", "cat", "cut", "date", "head", "mktemp", "sort", "stat", "tr", "uname", "wc")
    bin_dir = tmp_path / "bin"
    for name in ("dpkg", "dpkg-query"):
        (bin_dir / name).unlink()
    for name in tools:
        real = shutil.which(name)
        assert real is not None, name
        (bin_dir / name).unlink(missing_ok=True)
        (bin_dir / name).symlink_to(real)
    env["PATH"] = str(bin_dir)

    result = _run(["--check"], env)

    assert result.returncode == 0
    assert "no dpkg" in result.stdout


def test_non_linux_is_not_applicable(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed={})
    env["FAKE_UNAME_VALUE"] = "Darwin"

    result = _run(["--check"], env)

    assert result.returncode == 0
    assert "not applicable on Darwin" in result.stdout


def test_unknown_mode_is_rejected(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed={})
    result = _run(["--frobnicate"], env)
    assert result.returncode == 1
    assert "unknown mode" in result.stderr


def test_the_gate_chain_starts_with_the_system_packages() -> None:
    steps = (ROOT / "scripts" / "run_steps.py").read_text(encoding="utf-8")
    assert '"deps": [' in steps
    order = steps.split("ORDER = ", 1)[1]
    assert order.lstrip("[").startswith('\n    "deps"') or order.lstrip().startswith('["deps"')
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "deps: ##" in makefile
    assert "system-deps.sh --install" in makefile


def test_elevation_lives_only_in_the_dependency_script() -> None:
    source = (ROOT / "scripts" / "check-hygiene.py").read_text(encoding="utf-8")
    assert '"scripts/system-deps.sh"' in source


def _group_names(wanted: str) -> list[str]:
    """Return the package names the manifest assigns to one group."""
    names: list[str] = []
    group = "required"
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            marker = re.match(r"#\s*group\s*:\s*(\w+)", stripped)
            if marker:
                group = marker.group(1)
            continue
        if not stripped:
            continue
        if group == wanted:
            names.append(line.partition("#")[0].strip())
    return names


def test_the_optional_group_holds_the_system_voice() -> None:
    optional = _group_names("optional")
    assert "speech-dispatcher" in optional
    assert "espeak-ng" in optional
    # The optional packages are declared with a reason and a minimum version, like the rest.
    for name, minimum, reason in _manifest_entries():
        if name in optional:
            assert reason and ">=" in reason, name
            assert minimum, name


def test_check_is_green_while_the_optional_group_is_absent(tmp_path: Path) -> None:
    installed = _everything_installed()
    optional = _group_names("optional")
    for name in optional:
        del installed[name]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--check"], env)

    assert result.returncode == 0, result.stderr
    assert "present" in result.stdout
    assert "speech-dispatcher" not in result.stdout


def test_optional_reports_a_missing_voice_and_still_passes(tmp_path: Path) -> None:
    installed = _everything_installed()
    for name in _group_names("optional"):
        del installed[name]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--optional"], env)

    assert result.returncode == 0, result.stderr
    assert "optional: speech-dispatcher (needs >=0.9)" in result.stdout
    assert "optional: espeak-ng" in result.stdout
    assert "the app works without them" in result.stdout


def test_optional_is_quiet_when_the_voice_is_installed(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed=_everything_installed())

    result = _run(["--optional"], env)

    assert result.returncode == 0, result.stderr
    assert "optional system packages: all" in result.stdout
    assert "optional:" not in result.stdout


def test_list_names_the_group_of_every_package(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed=_everything_installed())

    result = _run(["--list"], env)

    assert result.returncode == 0
    assert "GROUP" in result.stdout
    required_row = next(line for line in result.stdout.splitlines() if line.startswith("libgl1 "))
    optional_row = next(
        line for line in result.stdout.splitlines() if line.startswith("speech-dispatcher ")
    )
    assert "required" in required_row
    assert "optional" in optional_row


def _optional_names() -> list[str]:
    """Package names declared under the last ``# group: optional`` marker."""
    group = ""
    names: list[str] = []
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            marker = re.match(r"#\s*group:\s*(\w+)", stripped)
            if marker:
                group = marker.group(1)
            continue
        if not stripped or group != "optional":
            continue
        name = line.partition("#")[0].strip()
        if name:
            names.append(name)
    return names


def test_the_optional_group_declares_the_voice_the_footage_tool_and_the_decoder() -> None:
    """The brief puts `ffmpeg` in the optional group, and the Wayland live path decodes the
    portal's PipeWire node with GStreamer: an undeclared runtime tool is a gap the user finds
    the hard way, so the manifest has to name all of them and `--optional` has to report them.
    """
    optional = _optional_names()
    for name in (
        "speech-dispatcher",
        "espeak-ng",
        "ffmpeg",
        "gstreamer1.0-plugins-base",
        "gstreamer1.0-plugins-good",
        "gstreamer1.0-pipewire",
    ):
        assert name in optional, f"{name} is not declared in the optional group"


def test_optional_mode_reports_the_pipewire_element_and_stays_green(tmp_path: Path) -> None:
    installed = _everything_installed()
    del installed["gstreamer1.0-pipewire"]
    env, _ = _harness(tmp_path, installed=installed)

    result = _run(["--optional"], env)

    # A missing decoder is not a red gate: it is reported, and the exit code stays 0.
    assert result.returncode == 0, result.stderr
    assert "gstreamer1.0-pipewire" in result.stdout
    assert "one screenshot per request" in result.stdout


def test_the_usage_names_the_optional_mode(tmp_path: Path) -> None:
    env, _ = _harness(tmp_path, installed={})

    result = _run(["--help"], env)

    assert result.returncode == 0
    assert "--optional" in result.stdout or "--optional" in result.stderr


def _sudo_calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "sudo.log"
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
