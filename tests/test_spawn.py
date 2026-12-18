"""The spawn chokepoint: one module may start a child, and the allowlist is short.

The architecture rule is mechanical — ``coachhud/security/spawn.py`` is the only module
under ``coachhud/`` allowed to import :mod:`subprocess` — and these tests are what make
it true, together with the hygiene gate that flags a spawn call anywhere else. The
helpers themselves are exercised with the running interpreter as the child, so nothing
here needs a display, a network or a GPU.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

from coachhud.security import spawn

PACKAGE = Path(__file__).resolve().parents[1] / "coachhud"
CHOKEPOINT = PACKAGE / "security" / "spawn.py"


@pytest.fixture(autouse=True)
def _allow_the_test_interpreter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests use the running interpreter as a harmless child; the app allowlist stays narrow."""
    monkeypatch.setitem(
        spawn.HELPER_PROGRAMS, "test", frozenset({os.path.basename(sys.executable).lower()})
    )


def _modules_importing_subprocess() -> list[str]:
    """Return every module under the package that imports :mod:`subprocess`."""
    found: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "subprocess" for a in node.names):
                found.append(str(path.relative_to(PACKAGE.parent)))
                break
            if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                found.append(str(path.relative_to(PACKAGE.parent)))
                break
    return found


def test_only_the_chokepoint_imports_subprocess() -> None:
    assert _modules_importing_subprocess() == [str(CHOKEPOINT.relative_to(PACKAGE.parent))]


def test_the_allowlist_is_the_documented_one() -> None:
    assert spawn.ALLOWED_CHILDREN[:2] == ("llama-server", "nvidia-smi")
    assert "clipboard helper" in spawn.ALLOWED_CHILDREN
    assert "speech engine" in spawn.ALLOWED_CHILDREN
    assert "audio player" in spawn.ALLOWED_CHILDREN
    assert "mcp server" in spawn.ALLOWED_CHILDREN


def test_run_refuses_a_program_outside_the_allowlist() -> None:
    with pytest.raises(spawn.SpawnDenied):
        spawn.run(["definitely-not-an-allowed-helper", "--version"], timeout=5)


def test_start_server_refuses_a_program_that_is_not_llama_server() -> None:
    with pytest.raises(spawn.SpawnDenied):
        spawn.start_server([sys.executable, "-c", "print('no')"])


def test_start_speaker_and_player_enforce_their_own_allowlist() -> None:
    with pytest.raises(spawn.SpawnDenied):
        spawn.start_speaker([sys.executable, "-c", "print('no')"], None)
    with pytest.raises(spawn.SpawnDenied):
        spawn.start_player([sys.executable, "-c", "print('no')"])


def test_an_mcp_command_must_come_from_the_users_configuration() -> None:
    spawn.allow_mcp_commands([])
    with pytest.raises(spawn.SpawnDenied):
        spawn.start_mcp_server([sys.executable, "-c", "print('no')"])

    spawn.allow_mcp_commands([sys.executable])
    process = spawn.start_mcp_server([sys.executable, "-c", "print('ready')"])
    try:
        assert process.stdout is not None
        assert process.stdout.readline().decode("utf-8").strip() == "ready"
    finally:
        spawn.stop_process(process)
    assert process.poll() is not None


def test_run_returns_the_output_of_the_helper() -> None:
    completed = spawn.run([sys.executable, "-c", "print('ready')"], timeout=30)
    assert completed.ok
    assert completed.out().strip() == "ready"
    assert completed.err() == ""
    assert completed.argv[0] == sys.executable


def test_run_hands_the_payload_to_the_helper_and_never_inherits_stdin() -> None:
    script = "import sys; sys.stdout.write(sys.stdin.read().upper())"
    completed = spawn.run([sys.executable, "-c", script], payload=b"last answer", timeout=30)
    assert completed.ok
    assert completed.out() == "LAST ANSWER"

    # Without a payload the child gets an empty stdin instead of ours: a helper that
    # would read until EOF must not be able to wait forever.
    reading = spawn.run(
        [sys.executable, "-c", "import sys; print(len(sys.stdin.read()))"], timeout=30
    )
    assert reading.out().strip() == "0"


def test_a_helper_that_never_answers_is_a_timeout_not_a_hang() -> None:
    with pytest.raises(spawn.HELPER_ERRORS):
        spawn.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.2)


def test_a_failing_helper_reports_its_stderr() -> None:
    completed = spawn.run(
        [sys.executable, "-c", "import sys; sys.stderr.write('no display'); raise SystemExit(2)"],
        timeout=30,
    )
    assert not completed.ok
    assert completed.returncode == 2
    assert completed.err() == "no display"


def test_reap_ignores_an_impossible_pid() -> None:
    assert spawn.reap(0) is False
    assert spawn.reap(-1) is False


def test_a_low_priority_child_is_niced_before_it_runs() -> None:
    # The coexistence preset wants the game to keep the scheduler's attention; on POSIX
    # that is the nice wrapper, applied by the kernel before the child starts.
    if sys.platform == "win32":  # pragma: no cover - the prefix does not exist there
        pytest.skip("POSIX spelling of low priority")
    command = spawn.prioritised(["/bin/true", "--flag"], True)
    assert command[1:3] == ["-n", str(spawn.LOW_PRIORITY_NICE)]
    assert command[-2:] == ["/bin/true", "--flag"]


def test_a_normal_child_is_left_exactly_as_the_caller_built_it() -> None:
    assert spawn.prioritised(["/bin/true"], False) == ["/bin/true"]


def test_a_machine_without_nice_still_starts_the_server() -> None:
    # A server at normal priority is a working product; refusing to start because a
    # coreutils binary is missing is not.
    from unittest import mock

    with mock.patch.object(spawn.shutil, "which", return_value=None):
        assert spawn.prioritised(["llama-server"], True) == ["llama-server"]


def test_a_windows_mcp_command_resolves_its_script_wrapper() -> None:
    from unittest import mock

    def which(name: str) -> str | None:
        return r"C:\nodejs\npx.cmd" if name == "npx.cmd" else None

    with mock.patch.object(spawn.shutil, "which", side_effect=which):
        assert spawn._resolve_windows_command("npx") == r"C:\nodejs\npx.cmd"


def test_an_unresolvable_windows_mcp_command_stays_as_configured() -> None:
    from unittest import mock

    with mock.patch.object(spawn.shutil, "which", return_value=None):
        assert spawn._resolve_windows_command("missing-server") == "missing-server"
