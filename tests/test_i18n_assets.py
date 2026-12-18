"""The generated Qt catalogues and the coverage gate: both are build artifacts.

``scripts/gen-ts.py`` compiles the JSON catalogue into ``i18n/qt/<code>.qm`` and
``scripts/i18n-status.py`` is the coverage gate. Neither may drift from what is
committed, so both are run here exactly as the gate runs them.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEN_TS = ROOT / "scripts" / "gen-ts.py"
STATUS = ROOT / "scripts" / "i18n-status.py"
QT_DIR = ROOT / "coachhud" / "i18n" / "qt"


@pytest.fixture(scope="module")
def generator():
    spec = importlib.util.spec_from_file_location("gen_ts", GEN_TS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(script: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _load_status():
    """Import the coverage gate by path: its filename has a hyphen, its rules do not."""

    spec = importlib.util.spec_from_file_location("i18n_status", STATUS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_compiled_catalogues_are_committed() -> None:
    for code in ("en", "it"):
        assert (QT_DIR / f"{code}.ts").is_file(), "run python scripts/gen-ts.py"
        assert (QT_DIR / f"{code}.qm").is_file(), "run python scripts/gen-ts.py"


def test_generated_catalogues_are_current() -> None:
    completed = _run(GEN_TS, "--check")

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_every_english_key_becomes_one_message(generator) -> None:
    from coachhud.i18n import load_catalog

    source = load_catalog("en")
    text = generator.render("it", source, load_catalog("it"))

    for key in source:
        assert f"<source>{key}</source>" in text
    assert text.count("<message>") == len(source)
    assert 'type="unfinished"' not in text


def test_an_untranslated_key_is_marked_unfinished(generator) -> None:
    text = generator.render("it", {"a": "A", "b": "B"}, {"a": "A it"})

    assert '<translation type="unfinished"></translation>' in text


def test_the_coverage_gate_is_green() -> None:
    completed = _run(STATUS, "--check")

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "0 below target" in completed.stdout


def test_the_coverage_gate_reports_every_brief_locale_as_shipped() -> None:
    completed = _run(STATUS)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PENDING" not in completed.stdout
    assert "14 shipped, 0 pending, 0 below target" in completed.stdout
    for code in ("ja-JP", "ko-KR", "th-TH", "zh-CN", "pl-PL", "tr-TR"):
        assert code in completed.stdout


def test_the_coverage_gate_marks_a_brief_locale_without_catalog_as_pending(
    monkeypatch, capsys
) -> None:
    """The PENDING half stays alive: a tier locale that stops shipping is named, not hidden."""
    module = _load_status()
    shipped = tuple(code for code in module.available_languages() if code not in module.TIER_2)
    monkeypatch.setattr(module, "available_languages", lambda directory=None: shipped)

    assert module.main([]) == 0
    output = capsys.readouterr().out
    assert (
        "PENDING 4 locale(s) from the brief do not ship yet: ja-JP, ko-KR, th-TH, zh-CN" in output
    )


def test_the_unused_key_scan_sees_literals_fstrings_and_concatenation(tmp_path: Path) -> None:
    # A key reaches the translator in three shapes; a scan that missed one of them would
    # report a live string as dead weight and teach everyone to ignore the warning.
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "mod.py").write_text(
        'text("used.literal")\ntext(f"tab.{name}")\ntext("box." + name)\n',
        encoding="utf-8",
    )
    module = _load_status()
    literals, prefixes = module.source_strings(package)

    assert "used.literal" in literals
    assert {"tab.", "box."} <= prefixes
    dead = module.unused_keys(
        ["used.literal", "tab.one", "box.two", "loose.key"], literals, prefixes
    )
    assert dead == ["loose.key"]


def test_a_plural_sibling_is_used_when_its_base_key_is() -> None:
    module = _load_status()

    dead = module.unused_keys(
        ["mcp.saved", "mcp.saved_one", "mcp.saved_few", "mcp.saved_many"],
        {"mcp.saved"},
        set(),
    )

    assert dead == []


def test_an_unused_key_is_a_warning_and_the_gate_stays_green(monkeypatch, capsys) -> None:
    # The contract makes dead translations a warning, never a red gate: the scan is
    # static, so a key built in a way it cannot see must not fail a release.
    module = _load_status()
    monkeypatch.setattr(module, "available_languages", lambda directory=None: ("en",))
    monkeypatch.setattr(
        module, "load_catalog", lambda code, directory=None: {"used.key": "U", "dead.key": "D"}
    )
    monkeypatch.setattr(module, "source_strings", lambda root: ({"used.key"}, set()))

    assert module.main(["--check"]) == 0
    printed = capsys.readouterr().out
    assert "warning: 1 key(s) no code references: dead.key" in printed
    assert "0 below target" in printed


def test_a_short_locale_fails_the_gate(tmp_path: Path, monkeypatch) -> None:
    # The script reads the package catalogues, so the check is exercised through its own
    # module rather than by editing the shipped files.
    import json

    spec = importlib.util.spec_from_file_location("i18n_status", STATUS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    english = tmp_path / "en.json"
    italian = tmp_path / "it.json"
    english.write_text(json.dumps({"a": "A", "b": "B"}), encoding="utf-8")
    italian.write_text(json.dumps({"a": "A"}), encoding="utf-8")
    monkeypatch.setattr(module, "coverage", module.coverage)
    from coachhud.i18n import coverage as real_coverage

    monkeypatch.setattr(
        module, "coverage", lambda code, directory=None: real_coverage(code, tmp_path)
    )
    monkeypatch.setattr(module, "available_languages", lambda directory=None: ("en", "it"))

    assert module.main(["--check"]) == 1
