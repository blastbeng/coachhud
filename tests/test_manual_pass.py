"""The manual-pass driver's pure parts: the arithmetic and the record shape stay testable offline.

The driver itself runs inside the logged-in session of the LAN host, where the real DPI,
the real display and SAPI exist. Everything that decides a verdict — colour contrast,
WAV silence, the item list, the JSON record — is pure Python and is pinned here so a
bad threshold or a renamed item fails on a runner instead of on the expensive round.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import wave
from pathlib import Path

import pytest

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


def test_the_x11_window_id_parses_the_target_handle() -> None:
    assert manual_pass.x11_window_id("x11:0x1a2B") == 0x1A2B
    assert manual_pass.x11_window_id("0x20") == 0x20
    with pytest.raises(ValueError):
        manual_pass.x11_window_id("x11:0xZZ")


def test_espeak_maps_the_locale_to_a_voice_and_renders_a_wav(tmp_path: Path) -> None:
    assert manual_pass.espeak_voice("en-US") == "en-us"
    assert manual_pass.espeak_voice("en-GB") == "en-gb"
    assert manual_pass.espeak_voice("it_IT") == "it"
    assert manual_pass.espeak_voice("de-DE") == "de"
    assert manual_pass.espeak_voice("") == "en"
    wav = tmp_path / "voice.wav"
    assert manual_pass.espeak_command("/usr/bin/espeak-ng", "it-IT", wav, "ciao") == [
        "/usr/bin/espeak-ng",
        "-v",
        "it",
        "-w",
        str(wav),
        "ciao",
    ]


def test_an_image_size_is_measured_after_a_full_decode(tmp_path: Path) -> None:
    from PIL import Image, UnidentifiedImageError

    path = tmp_path / "shot.png"
    Image.new("RGB", (24, 12), (10, 10, 10)).save(path)
    assert manual_pass.image_size(path) == (24, 12)
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    with pytest.raises(UnidentifiedImageError):
        manual_pass.image_size(broken)


def test_the_portal_round_trip_discards_every_screenshot(tmp_path: Path) -> None:
    from PIL import Image

    shots: list[Path] = []
    for index in range(2):
        path = tmp_path / f"shot{index}.png"
        Image.new("RGB", (16, 10), (20, 20, 20)).save(path)
        shots.append(path)

    class FakePortal:
        def __init__(self) -> None:
            self.pending = list(shots)

        def request_screenshot(self) -> Path:
            return self.pending.pop(0)

    discarded: list[Path] = []

    def discard(path: Path) -> bool:
        discarded.append(path)
        path.unlink(missing_ok=True)
        return not path.exists()

    result = manual_pass.portal_roundtrip(FakePortal(), discard)
    assert result == {"screenshots": [[16, 10], [16, 10]], "discarded": 2}
    assert discarded == shots
    assert all(not path.exists() for path in shots)


def test_a_portal_screenshot_that_cannot_be_discarded_is_reported(tmp_path: Path) -> None:
    from PIL import Image

    path = tmp_path / "shot.png"
    Image.new("RGB", (8, 8), (20, 20, 20)).save(path)

    class FakePortal:
        def request_screenshot(self) -> Path:
            return path

    with pytest.raises(RuntimeError) as error:
        manual_pass.portal_roundtrip(FakePortal(), lambda _: False, attempts=1)
    assert "could not be discarded" in str(error.value)


def test_the_portal_refusal_copy_is_actionable() -> None:
    assert manual_pass.refusal_copy_problems() == []


def test_the_atspi_state_word_is_read_by_bit_index() -> None:
    assert manual_pass.atspi_state_bit([1 << 11], manual_pass.ATSPI_STATE_FOCUSABLE)
    assert not manual_pass.atspi_state_bit([1 << 11], manual_pass.ATSPI_STATE_ENABLED)
    # Bits past the first 32-bit word live in the next word.
    assert manual_pass.atspi_state_bit([0, 1], 32)
    assert not manual_pass.atspi_state_bit([0, 1], 31)
    assert not manual_pass.atspi_state_bit(None, manual_pass.ATSPI_STATE_ENABLED)
    assert not manual_pass.atspi_state_bit(["oops"], manual_pass.ATSPI_STATE_ENABLED)


def test_atspi_references_and_children_decode_the_wire_shapes() -> None:
    reference = ("org.a11y.atspi.Registry", "/root")
    assert manual_pass.atspi_reference(list(reference)) == reference
    assert manual_pass.atspi_reference([list(reference)]) == reference
    assert manual_pass.atspi_reference(["only-one-string"]) is None
    body = [[list(reference), ["org.a11y.atspi.Registry:1.2", "/root/second"]]]
    assert manual_pass.atspi_children(body) == [
        reference,
        ("org.a11y.atspi.Registry:1.2", "/root/second"),
    ]


class FakeAtspiBus:
    """A fake accessibility bus with one application of our pid and one stranger."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.states = 1 << manual_pass.ATSPI_STATE_FOCUSABLE | 1 << manual_pass.ATSPI_STATE_ENABLED
        self.names = {
            "/root/app1": "Ask",
            "/root/app1/button": "Send",
            "/root/app1/label": "Question",
        }
        self.roles = {
            "/root/app1": "application",
            "/root/app1/button": "push button",
            "/root/app1/label": "label",
        }

    async def __call__(
        self,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str,
        body: list,
    ):
        if member == "GetDesktop":
            return [["org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root"]]
        if path == "/org/a11y/atspi/accessible/root" and member == "GetChildren":
            return [
                [
                    ["org.a11y.atspi.Registry:1.1", "/root/app1"],
                    ["org.a11y.atspi.Registry:1.2", "/root/other"],
                ]
            ]
        if member == "GetConnectionUnixProcessID":
            return [self.pid if body[0] == "org.a11y.atspi.Registry:1.1" else 9999]
        if member == "Get":
            prop = body[1]
            if prop == "Id":
                # Qt on the real accessibility bus reports a registration counter here,
                # never the process id; this fake keeps that shape so the old filter fails.
                return [43 if path == "/root/app1" else 44]
            if prop == "Name":
                return [self.names.get(path, "")]
        if member == "GetRoleName":
            return [self.roles.get(path, "")]
        if member == "GetState":
            return [[self.states]]
        if member == "GetChildren":
            if path == "/root/app1":
                return [
                    [
                        ["org.a11y.atspi.Registry:1.1", "/root/app1/button"],
                        ["org.a11y.atspi.Registry:1.1", "/root/app1/label"],
                    ]
                ]
            if path == "/root/other":
                return [[["org.a11y.atspi.Registry:1.2", "/root/other/secret"]]]
            return [[]]
        return None


def test_the_atspi_walk_keeps_only_named_controls_of_our_pid() -> None:
    bus = FakeAtspiBus(1234)
    entries = asyncio.run(manual_pass.collect_atspi(bus, 1234))
    assert [entry["name"] for entry in entries] == ["Send", "Question"]
    assert [entry["path"] for entry in entries] == ["/root/app1/button", "/root/app1/label"]
    assert all(entry["focusable"] and entry["enabled"] for entry in entries)
    assert not any("other" in entry["path"] for entry in entries)


def test_the_reader_verdict_names_the_missing_controls() -> None:
    entries = [
        {
            "name": f"Control {index}",
            "type": "push button",
            "focusable": True,
            "enabled": True,
            "path": f"/n{index}",
        }
        for index in range(16)
    ]
    verdict = manual_pass.reader_verdict(entries, {"Ask"}, "AT-SPI")
    assert verdict["problems"] == ["accessible names missing from AT-SPI: ['Ask']"]
    verdict = manual_pass.reader_verdict(
        [*entries, {"name": "Ask", "type": "label", "focusable": False, "enabled": True}],
        {"Ask"},
        "AT-SPI",
    )
    assert verdict["problems"] == []
    assert verdict["missing"] == []
    cramped = manual_pass.reader_verdict(entries[:2], {"Ask"}, "AT-SPI")
    assert any("only 2 named controls" in problem for problem in cramped["problems"])
    assert any("only 2 focusable named controls" in problem for problem in cramped["problems"])


def test_overlay_problems_flags_low_contrast_and_flicker() -> None:
    metrics = {
        "panel_bg": (37, 37, 38),
        "scene": (255, 255, 255),
        "contrast": 10.0,
        "bright_bg": (70, 70, 70),
        "bright_contrast": 8.0,
        "flicker": 0.0,
        "render_flicker": 0.0,
    }
    assert manual_pass.overlay_problems(metrics) == []
    problems = manual_pass.overlay_problems(
        dict(metrics, contrast=2.0, bright_contrast=3.0, flicker=0.2, render_flicker=0.1)
    )
    assert len(problems) == 4
    assert any("overlay text contrast" in problem for problem in problems)
    assert any("bright scene" in problem for problem in problems)
    assert any("screen pixels changed" in problem for problem in problems)
    assert any("render flicker" in problem for problem in problems)
