#!/usr/bin/env python3
"""Public-content and fair-play hygiene gate.

Scans every tracked (or would-be-tracked) file and fails on:

* private IPv4/IPv6 addresses, internal-only hostnames, absolute home paths;
* credential-shaped strings (provider keys, GitHub/GitLab/AWS/Slack tokens,
  private-key blocks) and literal assignments of secrets;
* forbidden files that must never be committed;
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
)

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
    for prefix in FORBIDDEN_DIR_PREFIXES:
        if rel.startswith(prefix):
            return [f"forbidden directory {prefix}"]
    return []


def check_line(line: str) -> list[str]:
    """Return every rule this single line violates."""
    reasons = [label for label, pattern in LINE_RULES if pattern.search(line)]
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
        return 2

    for rel in files:
        for reason in check_path(rel):
            findings.append(f"{rel}:{reason}")

        if rel in ALLOWED_SYMBOL_PATHS:
            continue

        text = read_text(ROOT / rel)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for reason in check_line(line):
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
