#!/usr/bin/env python3
"""Public-content and fair-play hygiene gate.

Scans every tracked (or would-be-tracked) file and fails on:

* private IPv4/IPv6 addresses, internal-only hostnames, absolute home paths;
* credential-shaped strings (provider keys, GitHub/GitLab/AWS/Slack tokens,
  private-key blocks) and literal assignments of secrets;
* forbidden files that must never be committed, including model weights, partial
  downloads, build artefacts and the third-party footage of ``replay-corpus/``;
* input-synthesis and process-tampering symbols, network interception tools and
  any elevation request — the parts of the fair-play contract that can be checked
  mechanically.

Output is ``path:line:reason`` (or ``path:reason``) on stdout; exit code 1 means
the tree is not publishable.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Explicit, justified exceptions: these two files must name what they forbid,
# and their tests need sample strings that look like violations.
ALLOWED_SYMBOL_PATHS = {
    "scripts/check-hygiene.py",
    "tests/test_hygiene.py",
    # Holds the AWS documentation example credentials, which are public and must be
    # named to test the SigV4 derivation against the published value.
    "tests/test_awsv4.py",
    # The fair-play denylist: it has to name the symbols it refuses, exactly as this
    # script does, and it contains no call to any of them.
    "coachhud/security/policy.py",
    # The single, declared place where elevation is allowed to exist: it installs the
    # Linux system packages from scripts/system-deps.txt and is never called by a gate.
    "scripts/system-deps.sh",
    # The page and the test that document and simulate that one install path: they have
    # to name the command they describe, and they never run it against the real machine.
    "docs/development/system-dependencies.md",
    "docs/development/system-dependencies.it.md",
    "tests/test_system_deps.py",
}

FORBIDDEN_FILES = {
    ".env",
    ".build.env",
    "config.local.toml",
    "memory.db",
}

FORBIDDEN_DIR_PREFIXES = (
    ".venv/",
    "venv/",
    "build/",
    "dist/",
    "site/",
    "logs/",
    "artifacts/",
    "models/",
    # Third-party gameplay footage: local test data, never published, never attached.
    "replay-corpus/",
)

# Model weights and their partial downloads are large, licensed and never ours to
# publish; a ``.gguf`` in the tree is a forbidden artefact whatever its folder.
FORBIDDEN_SUFFIXES = (".gguf", ".part")

# A hostname token must not be preceded by a path separator: "~/.local/share" is a
# legitimate XDG directory, "workstation.local" is not something we publish.
HOST_TOKEN = r"(?<![\w./~-])[A-Za-z0-9][A-Za-z0-9-]*"

LINE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private IPv4 address (10/8)", re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")),
    (
        "private IPv4 address (172.16/12)",
        re.compile(r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"),
    ),
    ("private IPv4 address (192.168/16)", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
    ("private IPv6 address (fd00::/8)", re.compile(r"\bfd[0-9a-f]{2}:[0-9a-f]{0,4}:")),
    (
        # A trailing config extension is a file name, not a host: the project's own
        # "config.local.toml" must never be mistaken for an internal machine.
        "internal hostname",
        re.compile(
            rf"{HOST_TOKEN}\.(?:local|lan|home|internal|corp|intranet)\b"
            r"(?![(\w-])"  # "Path.home()" is an attribute, not a machine
            r"(?!\.(?:toml|ya?ml|json|ini|cfg|conf|md|py|env))",
            re.I,
        ),
    ),
    ("absolute home path", re.compile(r"/home/(?!user(?:/|\b))[A-Za-z0-9._-]+")),
    (
        "absolute windows user path",
        re.compile(r"[A-Za-z]:\\{1,2}Users\\{1,2}(?!user\b|<user>)[^\\\s]+"),
    ),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}")),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{10,}")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}")),
    ("provider API key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "input-synthesis symbol (fair play)",
        re.compile(r"(?i)\b(?:SendInput|keybd_event|mouse_event|PostMessage|XTest)\b"),
    ),
    (
        "process-tampering symbol (fair play)",
        re.compile(
            r"(?i)\b(?:SetWindowsHookEx|ReadProcessMemory|WriteProcessMemory|CreateRemoteThread"
            r"|VirtualAllocEx|NtReadVirtualMemory|LoadLibrary)\b"
        ),
    ),
    ("network interception (fair play)", re.compile(r"(?i)\b(?:pcap|scapy|mitmproxy)\b")),
    (
        "elevation request",
        re.compile(r"(?i)\b(?:requireAdministrator|runas|sudo)\b"),
    ),
]

#: Launcher primitives: the app has no launcher code at all. The probe attaches to a
#: window that is already open and the server manager spawns one allowlisted binary.
#: A store or launcher URI is never legitimate, in the app or in the harness: it starts
#: something by name through a protocol handler, which is exactly what the product refuses.
LAUNCHER_ALWAYS_RULES = [
    ("launcher primitive (no game launcher)", re.compile(r"(?i)steam://")),
]

LAUNCHER_RULES = [
    ("launcher primitive (no game launcher)", re.compile(r"(?i)\bStart-Process\b")),
    ("launcher primitive (no game launcher)", re.compile(r"\bos\.startfile\b")),
    ("launcher primitive (no game launcher)", re.compile(r"(?i)\bxdg-open\b")),
    # cmd.exe's own launcher: the `start "" <thing>` form, which opens whatever it is given.
    ("launcher primitive (no game launcher)", re.compile(r"(?i)\bstart\s+\"\"")),
]

#: Where the app may spawn a process, and nowhere else. The chokepoint holds the whole
#: allowlist in one place, each entry a helper the product documents with a fixed argv
#: built by the app (never by the model):
#:   * the managed ``llama-server``, whose path comes from the binary manager;
#:   * ``nvidia-smi``, read-only GPU enumeration, run with a fixed argument list;
#:   * the clipboard helper (``xclip``/``wl-copy``/``clip``) on request only;
#:   * the speech engine (``spd-say``/SAPI) and the audio player when TTS is enabled;
#:   * a stale ``llama-server`` left by a crash, reaped by pid;
#:   * a user-configured stdio MCP server, whose command is checked at runtime against
#:     the commands parsed from ``[[mcp.servers]]``.
#: A spawn call in any other module under ``coachhud/`` is a defect, not a style.
SPAWN_ALLOWED_PATHS = {"coachhud/security/spawn.py"}

#: The only files allowed to launch a process by name: the build scripts run the
#: executable they just produced for the smoke test, and the harness group opens one
#: synthetic window (or one video window) on the test machine. Nothing under coachhud/
#: may, and the harness group is a closed list of prefixes, not a "scripts/" blanket.
LAUNCHER_ALLOWED_PATHS = {
    "scripts/build-exe.ps1",
    "scripts/build-remote.ps1",
}

#: The harness group, exactly as the brief names it: the six scripts that may open one
#: non-game window (notepad.exe / xterm) or one video window (mpv / vlc / ffplay on a file
#: or URL the operator provided). Prefixes, so the Windows and Linux pair of each family
#: is covered by one entry and a new name in the family is a deliberate edit here.
LAUNCHER_ALLOWED_PREFIXES = (
    "scripts/probe-remote-",
    "scripts/visual-remote-",
    "scripts/footage-live-",
)


#: Tests that assert on the harness payload string by string: they name what the probe does,
#: which is not doing it. Only the launcher rules are waived for them — a key, an input
#: primitive or a secret in one of these files is still a finding, which the blanket symbol
#: exemption this replaces used to hide.
LAUNCHER_PAYLOAD_PATHS = {"tests/test_remote_probe_script.py"}


def launcher_allowed(rel: str) -> bool:
    """Is this file in the harness carve-out, one of the build scripts, or naming a payload?"""
    if rel in LAUNCHER_ALLOWED_PATHS or rel in LAUNCHER_PAYLOAD_PATHS:
        return True
    return any(rel.startswith(prefix) for prefix in LAUNCHER_ALLOWED_PREFIXES)


SPAWN_RULE = (
    "process spawn outside the chokepoint (coachhud/security/spawn.py only)",
    re.compile(
        r"\b(?:subprocess\.(?:Popen|run|call|check_call|check_output)|os\.(?:system|popen"
        r"|spawn\w*|exec\w*)|Popen\(|ShellExecute)"
    ),
)

SECRET_NAMES = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:password|passwd|secret|api[_-]?key|access[_-]?token"
    r"|auth[_-]?token|private[_-]?key)[A-Za-z0-9_]*)\s*[=:]\s*(.+)"
)

PLACEHOLDER_VALUES = {
    "none",
    "null",
    "true",
    "false",
    "todo",
    "changeme",
    "example",
    "placeholder",
    "redacted",
    "required",
    "optional",
    "public",
    "**",
    "***",
    "****",
    "...",
}

CODE_PREFIXES = (
    "os.",
    "env.",
    "config.",
    "settings.",
    "self.",
    "path(",
    "str(",
    "get_",
    "load",
    "read",
    "await ",
    "field(",
    "default=",
    "config[",
    "settings[",
)


def tracked_files() -> list[str]:
    """Return tracked files plus untracked ones that are not gitignored."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    )
    return sorted({line for line in result.stdout.splitlines() if line})


def read_text(path: Path) -> str | None:
    """Return UTF-8 text for a regular file, or None for binaries and errors."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def _value_token(raw: str) -> str:
    token = raw.strip()
    if token[:1] in {"'", '"'}:
        quote = token[0]
        closing = token.find(quote, 1)
        token = token[1:closing] if closing > 0 else token[1:]
    else:
        token = token.split()[0] if token.split() else ""
    return token.strip().rstrip(",;)]}")


def _is_placeholder(value: str) -> bool:
    lowered = value.lower()
    if lowered in {"", *PLACEHOLDER_VALUES}:
        return True
    if any(char in value for char in "<>{}$@%*"):
        return True
    if lowered.startswith(CODE_PREFIXES) or lowered.startswith(("/", "~", "./", "http")):
        return True
    if value.endswith(("(", "[", "{")) or value.endswith((")", "]", "}")):
        return True
    if re.fullmatch(r"[A-Z][A-Z0-9_]+", value):  # env var name, e.g. COACH_API_KEY
        return True
    return bool(re.fullmatch(r"[\d.]+", value))


def _looks_secret(value: str) -> bool:
    if len(value) < 16:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_\-+/=.]+", value):
        return False
    return bool(re.search(r"\d", value)) and bool(re.search(r"[A-Za-z]", value))


def check_secret_assignment(line: str) -> str | None:
    """Return a reason when the line assigns a literal secret-looking value."""
    for match in SECRET_NAMES.finditer(line):
        name, raw = match.group(1), match.group(2)
        value = _value_token(raw)
        if _is_placeholder(value):
            continue
        if _looks_secret(value):
            return f"literal secret assigned to {name}"
    return None


def check_path(rel: str) -> list[str]:
    """Return reasons why this path itself must not be published."""
    name = rel.rsplit("/", 1)[-1]
    if name in FORBIDDEN_FILES:
        return [f"forbidden file {name}"]
    lowered = name.lower()
    for suffix in FORBIDDEN_SUFFIXES:
        if lowered.endswith(suffix):
            return [f"forbidden model artefact {suffix}"]
    for prefix in FORBIDDEN_DIR_PREFIXES:
        if rel.startswith(prefix):
            return [f"forbidden directory {prefix}"]
    return []


def check_line(line: str, rel: str = "") -> list[str]:
    """Return every rule this single line violates."""
    reasons = [label for label, pattern in LINE_RULES if pattern.search(line)]
    reasons += [label for label, pattern in LAUNCHER_ALWAYS_RULES if pattern.search(line)]
    if not launcher_allowed(rel):
        reasons += [label for label, pattern in LAUNCHER_RULES if pattern.search(line)]
    if rel.startswith("coachhud/") and rel not in SPAWN_ALLOWED_PATHS:
        label, pattern = SPAWN_RULE
        if pattern.search(line):
            reasons.append(label)
    secret = check_secret_assignment(line)
    if secret:
        reasons.append(secret)
    return reasons


def main() -> int:
    """Scan the working tree and report findings; 1 when anything is flagged."""
    findings: list[str] = []
    code = 0

    try:
        files = tracked_files()
    except (OSError, subprocess.CalledProcessError) as exc:  # pragma: no cover - env issue
        print(f"check-hygiene: cannot list files: {exc}", file=sys.stderr)
        return 1

    for rel in files:
        for reason in check_path(rel):
            findings.append(f"{rel}:{reason}")

        if rel in ALLOWED_SYMBOL_PATHS:
            continue

        text = read_text(ROOT / rel)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for reason in check_line(line, rel):
                findings.append(f"{rel}:{lineno}:{reason}")

    if findings:
        for finding in findings:
            print(finding)
        print(f"check-hygiene: FAIL ({len(findings)} finding(s))", file=sys.stderr)
        code = 1
    else:
        print(f"check-hygiene: OK ({len(files)} files)")

    return code


if __name__ == "__main__":
    raise SystemExit(main())
