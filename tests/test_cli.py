"""The command line works without a display and without credentials."""

from __future__ import annotations

import pytest

from coachhud import __version__
from coachhud.cli import EXIT_OK, EXIT_USAGE, main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == EXIT_OK
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_prints_usage_and_exits_zero(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([flag])
    assert exit_info.value.code == EXIT_OK
    output = capsys.readouterr().out
    assert "usage: coachhud" in output
    assert "--doctor" in output


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    output = capsys.readouterr().out
    assert "usage: coachhud" in output
    assert "providers in this build: echo" in output


def test_dump_config_prints_the_effective_tree(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = tmp_path / "config.toml"
    assert main(["--config", str(config_path), "--dump-config"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "schema_version = 1" in output
    assert "[provider]" in output
    assert 'id = "echo"' in output
    # Printing must not create the file behind the user's back.
    assert not config_path.exists()


def test_dump_config_is_stable(tmp_path) -> None:
    from coachhud.config import load

    path = tmp_path / "config.toml"
    config = load(path)
    assert config.to_toml() == load(path).to_toml()


def test_set_writes_an_atomic_file(tmp_path) -> None:
    path = tmp_path / "config.toml"
    code = main(
        [
            "--config",
            str(path),
            "--set",
            "provider.max_tokens=900",
            "--set",
            "app.language=it",
        ]
    )
    assert code == EXIT_OK
    written = path.read_text(encoding="utf-8")
    assert "max_tokens = 900" in written
    assert 'language = "it"' in written


@pytest.mark.parametrize(
    "assignment",
    ["provider.max_tokens=999999", "app.language=de", "nope.value=1", "provider.max_tokens"],
)
def test_invalid_set_is_a_usage_error(
    tmp_path, assignment: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "config.toml"
    assert main(["--config", str(path), "--set", assignment]) == EXIT_USAGE
    assert capsys.readouterr().err
    assert not path.exists()


def test_unknown_profile_is_a_usage_error(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "config.toml"), "--profile", "nope"]) == EXIT_USAGE
    assert "does not exist" in capsys.readouterr().err


def test_broken_toml_is_a_usage_error(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "config.toml"
    path.write_text("this is not = = toml", encoding="utf-8")
    assert main(["--config", str(path), "--dump-config"]) == EXIT_USAGE
    assert "invalid TOML" in capsys.readouterr().err


def test_safe_mode_forces_optional_subsystems_off(tmp_path, capsys) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        "schema_version = 1\n[search]\nenabled = true\n[memory]\nenabled = true\n[mcp]\nenabled = true\n",
        encoding="utf-8",
    )
    assert main(["--config", str(path), "--safe-mode", "--dump-config"]) == EXIT_OK
    output = capsys.readouterr().out
    lines = output.splitlines()
    assert sum(1 for line in lines if line == "enabled = false") == 3


def test_doctor_runs_offline(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr("coachhud.doctor.config_dir", lambda: tmp_path / "cfg")
    monkeypatch.setattr("coachhud.doctor.data_dir", lambda: tmp_path / "data")
    assert main(["--config", str(tmp_path / "config.toml"), "--doctor"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "doctor" in output
    assert "echo/echo-1" in output
    assert " 0 FAIL" in output


def test_self_test_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--self-test"]) == EXIT_OK
    assert "checks passed" in capsys.readouterr().out


def test_live_without_doctor_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--live"]) == EXIT_USAGE
    assert "--doctor" in capsys.readouterr().err


def test_providers_prints_the_capability_matrix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--providers"]) == EXIT_OK
    output = capsys.readouterr().out
    header = output.splitlines()[0]
    for column in ("id", "tier", "vision", "embeddings", "state"):
        assert column in header
    assert "openai" in output
    assert "deepseek" in output
    assert "github-copilot" in output
