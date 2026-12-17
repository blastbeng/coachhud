"""The manual-pass driver's pure parts: the arithmetic and the record shape stay testable offline.

The driver itself runs inside the logged-in session of the LAN host, where the real DPI,
the real display and SAPI exist. Everything that decides a verdict — colour contrast,
WAV silence, the item list, the JSON record — is pure Python and is pinned here so a
bad threshold or a renamed item fails on a runner instead of on the expensive round.
"""

from __future__ import annotations

import importlib.util
import json
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts" / "manual-pass.py"
MANUAL = ROOT / "tests" / "qa" / "manual.yaml"


def _load():
    spec = importlib.util.spec_from_file_location("manual_pass", MODULE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


manual_pass = _load()


def _write_wav(path: Path, samples: list[int], rate: int = 8000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(
            b"".join(sample.to_bytes(2, "little", signed=True) for sample in samples)
        )


def test_the_driver_covers_exactly_the_recorded_items() -> None:
    import yaml

    payload = yaml.safe_load(MANUAL.read_text(encoding="utf-8"))
    recorded = [entry["id"] for entry in payload["items"]]
    assert list(manual_pass.ITEM_IDS) == recorded


def test_contrast_matches_the_wcag_boundaries() -> None:
    white, black = (255, 255, 255), (0, 0, 0)
    assert manual_pass.contrast_ratio(white, black) == 21.0
    assert manual_pass.contrast_ratio(white, white) == 1.0
    # The dark theme's text over its surface clears AA for body text.
    ratio = manual_pass.contrast_ratio((255, 255, 255), (37, 37, 38))
    assert ratio >= 4.5


def test_a_hex_token_parses_with_or_without_alpha() -> None:
    assert manual_pass.parse_hex("#CCCCCC") == (204, 204, 204)
    assert manual_pass.parse_hex("#00000033") == (0, 0, 0)


def test_wav_stats_sees_signal_and_silence(tmp_path: Path) -> None:
    loud = tmp_path / "loud.wav"
    _write_wav(loud, [12000, -12000] * 4000)
    stats = manual_pass.wav_stats(loud)
    assert abs(stats["seconds"] - 1.0) < 0.01
    assert stats["rms"] > 40

    silent = tmp_path / "silent.wav"
    _write_wav(silent, [0] * 4000)
    assert manual_pass.wav_stats(silent)["rms"] == 0


def test_a_pending_item_carries_its_verbatim_reason() -> None:
    record = manual_pass._item("portal_consent", "pending", reason="other-os: down")
    assert record["state"] == "pending"
    assert record["reason"] == "other-os: down"


def test_the_uia_query_writes_to_a_file_instead_of_a_pipe(tmp_path: Path) -> None:
    """A deep Qt tree overflows a pipe and PowerShell blocks writing it while we wait."""
    script = tmp_path / "_uia.ps1"
    manual_pass._uia_script(script)
    text = script.read_text(encoding="utf-8")
    assert "[string]$OutPath" in text
    assert "[System.IO.File]::WriteAllText($OutPath" in text
    assert "ConvertTo-Json" in text


def test_the_report_shape_is_plain_json(tmp_path: Path) -> None:
    items = [
        manual_pass._item("dpi_scaling", "pass", detail="ok"),
        manual_pass._item("portal_consent", "pending", reason="other-os: down"),
    ]
    report = {"host": "win32-AMD64", "date": "2026-12-17", "items": items}
    encoded = json.dumps(report)
    decoded = json.loads(encoded)
    assert [entry["state"] for entry in decoded["items"]] == ["pass", "pending"]
