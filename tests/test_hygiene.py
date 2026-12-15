"""The hygiene gate must catch what it claims to catch, and pass on the tree.

This file is listed in the gate's explicit exception set because it has to contain
sample strings that look like violations.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check-hygiene.py"

VIOLATIONS = [
    "http://192.168.1.20:8080/v1",
    "host: 10.4.4.9",
    "gateway at 172.20.0.3",
    "see fd12:3456:789a::1 for details",
    "connect to devbox.local",
    "backup runs on nas.lan",
    "/home/somebody/projects/coachhud",
    r"C:\Users\somebody\AppData\Roaming",
    "token ghp_0123456789abcdefghijABCDEF",
    "glpat-abcdefghij1234",
    "AKIAIOSFODNN7EXAMPLE",
    "xoxb-1234567890-abcdefghij",
    "sk-proj-abcdefghijklmnop1234",
    "-----BEGIN RSA PRIVATE KEY-----",
    "we call SendInput here",
    "then keybd_event(vk, 0, 0, 0)",
    "SetWindowsHookEx(WH_KEYBOARD_LL, proc, 0, 0)",
    "ReadProcessMemory(h, addr, buf, size, None)",
    "with scapy sniffing on the wire",
    "mitmproxy --mode regular",
    "run it with sudo please",
    "os.startfile(game_path)",
    'subprocess.call(["xdg-open", "steam://rungameid/1"])',
    'password = "Xk9f2LmQ7vB4nR8tZ1"',
    "api_key=Zx8Qw3Er5Ty7Ui9Op1As",
]

CLEAN = [
    "https://blastbeng.github.io/coachhud/",
    "base_url = 'http://127.0.0.1:4000/v1'",
    "data lives in ~/.local/share/coachhud",
    'api_key = ""',
    'api_key_env = "COACH_API_KEY"',
    "max_tokens = 700",
    'tokenizer = "cl100k"',
    "windows-capture>=1.3.0; sys_platform == 'win32'",
    "Placeholder: <litellm-host>",
    "score = 0.92",
]


def _load_gate():
    spec = importlib.util.spec_from_file_location("check_hygiene", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def gate():
    return _load_gate()


@pytest.mark.parametrize("line", VIOLATIONS)
def test_violations_are_flagged(gate, line: str) -> None:
    assert gate.check_line(line), f"not flagged: {line}"


@pytest.mark.parametrize("line", CLEAN)
def test_clean_lines_pass(gate, line: str) -> None:
    assert gate.check_line(line) == [], f"false positive: {line}"


def test_launcher_primitives_are_flagged(gate) -> None:
    for line in ('webbrowser: "steam://rungameid/730"', "Start-Process -FilePath game.exe"):
        assert gate.check_line(line), line
    # The smoke test in the build script is not a game launcher: it runs the artefact.
    assert gate.check_line("Start-Process -FilePath $Exe", "scripts/build-exe.ps1") == []


def test_a_process_spawn_is_only_allowed_in_the_chokepoint(gate) -> None:
    line = "process = subprocess.Popen(args)"
    assert gate.check_line(line) == []
    assert gate.check_line(line, "coachhud/security/spawn.py") == []
    for stripped in (
        "coachhud/llamacpp/server.py",
        "coachhud/llamacpp/device.py",
        "coachhud/delivery/clipboard.py",
        "coachhud/delivery/tts.py",
        "coachhud/pipeline/context.py",
        "coachhud/pipeline/runner.py",
    ):
        flagged = gate.check_line(line, stripped)
        assert any("process spawn outside the chokepoint" in reason for reason in flagged), stripped
    # Outside coachhud/ the dev scripts legitimately run git, pytest and the gates.
    assert gate.check_line(line, "scripts/run_steps.py") == []


@pytest.mark.parametrize(
    "rel",
    [
        ".env",
        ".build.env",
        "config.local.toml",
        "memory.db",
        ".venv/lib/python3.12/site-packages/x.py",
    ],
)
def test_forbidden_paths_are_flagged(gate, rel: str) -> None:
    assert gate.check_path(rel)


def test_repository_is_clean() -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
