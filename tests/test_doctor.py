"""Doctor: offline by default, never pretends, exits 0 unless something failed."""

from __future__ import annotations

import pytest

from coachhud import doctor
from coachhud.config import Config


@pytest.fixture(autouse=True)
def _isolated_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(doctor, "config_dir", lambda: tmp_path / "cfg")
    monkeypatch.setattr(doctor, "data_dir", lambda: tmp_path / "data")


def _lines(config: Config, **kwargs) -> tuple[int, list[str]]:
    output: list[str] = []
    code = doctor.run(config, stream=output.append, **kwargs)
    return code, output


def test_offline_doctor_has_no_failure() -> None:
    code, output = _lines(Config.defaults())
    assert code == 0
    assert any(line.startswith("PASS provider: echo/echo-1") for line in output)
    assert any(line.startswith("PASS config dir") for line in output)
    assert "0 FAIL" in output[-1]


def test_missing_config_is_a_warning_not_a_failure(tmp_path) -> None:
    config = Config.defaults()
    config.source_path = tmp_path / "absent.toml"
    code, output = _lines(config)
    assert code == 0
    assert any(line.startswith("WARN config") for line in output)


def test_optional_subsystems_report_skip() -> None:
    _, output = _lines(Config.defaults())
    for name in ("search", "memory", "mcp"):
        assert any(line.startswith(f"SKIP {name}: disabled") for line in output)


def test_enabled_optional_subsystem_still_reports_skip() -> None:
    config = Config.defaults()
    config.data["search"]["enabled"] = True
    _, output = _lines(config)
    assert any(line.startswith("SKIP search: enabled") for line in output)


def test_live_with_echo_is_a_clean_skip() -> None:
    code, output = _lines(Config.defaults(), live=True, vision=True)
    assert code == 0
    assert any(line.startswith("SKIP provider live") for line in output)
    assert any("offline by design" in line for line in output)


def test_live_optional_probes_are_skipped_until_their_milestone() -> None:
    code, output = _lines(Config.defaults(), live=True, search=True, memory=True, mcp=True)
    assert code == 0
    assert any(line.startswith("SKIP search live") for line in output)
    assert any(line.startswith("SKIP memory live") for line in output)
    assert any(line.startswith("SKIP mcp live") for line in output)


def test_catalog_provider_without_a_key_is_a_warning(monkeypatch) -> None:
    monkeypatch.delenv("COACH_API_KEY", raising=False)
    config = Config.defaults()
    config.data["provider"]["id"] = "litellm-hybrid"
    code, output = _lines(config)
    assert code == 0
    assert any(line.startswith("WARN provider: litellm-hybrid") for line in output)
    assert any("no API key" in line for line in output)


def test_unknown_provider_is_reported_as_skip() -> None:
    config = Config.defaults()
    config.data["provider"]["id"] = "does-not-exist"
    _, output = _lines(config)
    assert any(line.startswith("SKIP provider:") for line in output)
