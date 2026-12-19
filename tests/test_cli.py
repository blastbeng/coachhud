"""The command line works without a display and without credentials."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from coachhud import __version__
from coachhud.cli import EXIT_GATE_FAILED, EXIT_OK, EXIT_PENDING, EXIT_USAGE, main
from coachhud.config import Config
from coachhud.config.schema import SCHEMA_VERSION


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


def test_the_help_states_the_coach_and_not_only_the_question_box(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--help` is the first thing a stranger reads, so it states the main feature.

    It used to open with "ask a vision model", which describes a question box with a
    window attached: the brief says a build where the player must ask every time is not
    this product. The question box is named as the optional path it is.
    """
    with pytest.raises(SystemExit):
        main(["--help"])
    output = capsys.readouterr().out
    assert "the coach watches it and pushes the next move on its own" in output
    assert "question box is there when you want to ask" in output
    assert "ask a vision model" not in output


def test_the_package_description_states_what_the_app_does() -> None:
    """PyPI and `pip show` repeat it, so it cannot describe a different product."""
    data = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    text = data["project"]["description"]
    assert "coaches you on its own" in text
    assert "asks a model for advice" not in text


def test_no_arguments_prints_help_without_a_display(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COACHHUD_NO_GUI", "1")
    assert main([]) == EXIT_OK
    captured = capsys.readouterr()
    assert "usage: coachhud" in captured.out
    assert "providers in this build: echo" in captured.out
    assert "disabled by COACHHUD_NO_GUI" in captured.err


def test_an_explicit_gui_request_without_a_display_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COACHHUD_NO_GUI", "1")
    assert main(["--gui"]) == EXIT_USAGE
    assert "disabled by COACHHUD_NO_GUI" in capsys.readouterr().err


def test_dump_theme_prints_every_token(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    from coachhud.theme import TOKEN_NAMES

    assert main(["--config", str(tmp_path / "config.toml"), "--dump-theme"]) == EXIT_OK
    output = capsys.readouterr().out
    assert output.startswith("id: coachhud-dark")
    for name in TOKEN_NAMES:
        assert f"{name}: #" in output


def test_dump_theme_names_the_theme_of_each_surface(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = tmp_path / "config.toml"
    assert main(["--config", str(config_path), "--dump-theme"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "panel: follows app.theme (coachhud-dark)" in output
    assert "toast: follows app.theme (coachhud-dark)" in output

    config_path.write_text(
        'schema_version = 3\n\n[delivery]\nchannels = ["panel"]\n'
        'panel_theme = "high-contrast"\ntoast_theme = "not-a-theme"\n',
        encoding="utf-8",
    )
    assert main(["--config", str(config_path), "--dump-theme"]) == EXIT_OK
    captured = capsys.readouterr()
    assert "panel: high-contrast (High Contrast)" in captured.out
    assert "toast: coachhud-dark" in captured.out
    assert "toast theme fallback" in captured.err


def test_dump_config_prints_the_effective_tree(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    config_path = tmp_path / "config.toml"
    assert main(["--config", str(config_path), "--dump-config"]) == EXIT_OK
    output = capsys.readouterr().out
    assert f"schema_version = {SCHEMA_VERSION}" in output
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


def test_a_dump_asked_for_with_set_shows_the_value_it_just_wrote(tmp_path, capsys) -> None:
    """`--set` used to return before the dump ran, so a flag given in the same run vanished.

    The two belong together: setting a key and seeing the effective tree is one question,
    and a flag that is accepted by the parser and then ignored is the silent no-op the
    command line refuses everywhere else.
    """
    path = tmp_path / "config.toml"
    code = main(["--config", str(path), "--set", "provider.max_tokens=900", "--dump-config"])
    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "configuration written to" in output
    assert "max_tokens = 900" in output


def test_a_dump_theme_asked_for_with_set_shows_the_theme(tmp_path, capsys) -> None:
    path = tmp_path / "config.toml"
    code = main(["--config", str(path), "--set", "app.theme=high-contrast", "--dump-theme"])
    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "configuration written to" in output
    assert "high-contrast" in output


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
        "schema_version = 1\n"
        "[coach]\nenabled = true\n"
        "[search]\nenabled = true\n"
        "[memory]\nenabled = true\n"
        "[mcp]\nenabled = true\n",
        encoding="utf-8",
    )
    assert main(["--config", str(path), "--safe-mode", "--dump-config"]) == EXIT_OK
    output = capsys.readouterr().out
    dumped = tomllib.loads(output)
    # Safe mode is a promise about what runs, not a hint: the three third-party tool
    # families and the coaching loop are off for this run, whatever the file says. The
    # sections are named one by one, so a subsystem that stops being forced off — or a
    # new one that is silently added — fails here instead of drifting.
    assert dumped["app"]["safe_mode"] is True
    for section in ("coach", "search", "memory", "mcp"):
        assert dumped[section]["enabled"] is False, f"safe mode left {section} enabled"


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


def test_self_test_never_touches_the_users_config_or_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The contract forbids `--self-test` from touching the real app directories.

    The checks build real history, memory and learned-fact stores, so they used to write
    into whatever ``COACHHUD_HOME`` / ``COACHHUD_CONFIG_HOME`` named — the user's own
    folders outside the gate chain. The run now pins itself to a throwaway directory and
    restores the environment afterwards.
    """
    from coachhud.config.paths import config_dir, data_dir

    data = tmp_path / "real-data"
    config = tmp_path / "real-config"
    data.mkdir()
    config.mkdir()
    marker = config / "config.toml"
    marker.write_text("malformed [[[", encoding="utf-8")
    monkeypatch.setenv("COACHHUD_HOME", str(data))
    monkeypatch.setenv("COACHHUD_CONFIG_HOME", str(config))
    monkeypatch.delenv("COACHHUD_CONFIG", raising=False)

    assert main(["--self-test"]) == EXIT_OK

    assert "checks passed" in capsys.readouterr().out
    assert list(data.iterdir()) == []
    assert [entry.name for entry in config.iterdir()] == ["config.toml"]
    assert marker.read_text(encoding="utf-8") == "malformed [[["
    assert data_dir() == data
    assert config_dir() == config


def test_live_without_doctor_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--live"]) == EXIT_USAGE
    assert "--doctor" in capsys.readouterr().err


def test_ask_prints_the_answer_without_a_window(tmp_path, monkeypatch, capsys) -> None:
    if __import__("sys").platform == "win32":
        pytest.skip("the identity probe needs a config folder")
    monkeypatch.setattr(
        "coachhud.pipeline.log.default_request_log_path",
        lambda: tmp_path / "data" / "requests.jsonl",
    )
    code = main(["--config", str(tmp_path / "config.toml"), "--ask", "where do I stand?"])
    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "where do I stand?" in output
    assert "no frame" in output


def test_ask_options_without_ask_are_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--ask-clipboard"]) == EXIT_USAGE
    assert "--ask" in capsys.readouterr().err


def test_the_ask_command_offers_no_text_only_switch() -> None:
    """Vision is required in every entry point: there is no text-only mode to opt into."""
    from coachhud.cli import build_parser

    with pytest.raises(SystemExit):
        build_parser().parse_args(["--ask-no-frame"])


def test_prompt_override_round_trip(tmp_path, capsys) -> None:
    from coachhud.prompts import default_prompt_text

    path = tmp_path / "config.toml"
    prompt = tmp_path / "prompt.md"
    prompt.write_text(default_prompt_text() + "\nExtra: answer in one line.\n", encoding="utf-8")

    assert main(["--config", str(path), "--prompt-set", str(prompt)]) == EXIT_OK
    assert "override saved" in capsys.readouterr().out

    assert main(["--config", str(path), "--prompt-diff"]) == EXIT_OK
    assert "Extra: answer in one line." in capsys.readouterr().out

    assert main(["--config", str(path), "--prompt"]) == EXIT_OK
    assert "global override" in capsys.readouterr().out

    assert main(["--config", str(path), "--prompt-reset"]) == EXIT_OK
    assert main(["--config", str(path), "--prompt"]) == EXIT_OK
    assert "shipped default" in capsys.readouterr().out


def test_invalid_prompt_file_is_refused(tmp_path, capsys) -> None:
    from coachhud.cli import EXIT_GATE_FAILED

    path = tmp_path / "config.toml"
    prompt = tmp_path / "bad.md"
    prompt.write_text("Answer with {{secret_variable}}", encoding="utf-8")
    assert main(["--config", str(path), "--prompt-set", str(prompt)]) == EXIT_GATE_FAILED
    assert "secret_variable" in capsys.readouterr().err
    assert not path.exists()


def test_providers_prints_the_capability_matrix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--providers"]) == EXIT_OK
    output = capsys.readouterr().out
    header = output.splitlines()[0]
    for column in ("id", "tier", "vision", "embeddings", "state"):
        assert column in header
    assert "openai" in output
    assert "deepseek" in output
    assert "github-copilot" in output


def test_i18n_status_prints_the_coverage(capsys) -> None:
    from coachhud.cli import main
    from coachhud.i18n import available_languages, tier_of

    assert main(["--i18n-status"]) == 0
    output = capsys.readouterr().out
    # The exact numbers change with every new string; the coverage does not.
    assert "en (tier 1): " in output and "= 100%" in output
    for code in available_languages():
        assert f"{code} (tier {tier_of(code)}): " in output, code
    assert "0 below target" in output


def test_locale_overrides_the_interface_language_for_one_run(capsys) -> None:
    from coachhud.cli import main

    assert main(["--locale", "it", "--dump-config"]) == 0
    assert 'language = "it"' in capsys.readouterr().out


def test_the_pseudo_locale_is_accepted_on_the_command_line(capsys) -> None:
    from coachhud.cli import main

    assert main(["--locale", "en-XA", "--dump-config"]) == 0
    assert 'language = "en-XA"' in capsys.readouterr().out


def _fake_capture_config(tmp_path: Path) -> str:
    """A saved configuration that captures a synthetic window, so the test needs no screen."""
    config = Config.defaults()
    config.set("capture.backend", "fake")
    return str(config.save(tmp_path / "config.toml"))


def test_capture_writes_no_image_on_the_product_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The contract allows no exception: `--capture` reports a frame and keeps nothing.

    A `--capture-save PATH` switch used to exist, which let the app write an image to any
    path the user typed. The NON-GOALS clause says no image is written in the product path
    and bounds the harness exception to `artifacts/`, so the arbitrary path is gone and this
    test is what keeps it gone.
    """
    monkeypatch.chdir(tmp_path)
    assert main(["--config", _fake_capture_config(tmp_path), "--capture"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "capture:" in output
    assert not (tmp_path / "artifacts").exists()
    assert list(tmp_path.rglob("*.png")) == []


def test_debug_capture_keeps_one_frame_inside_the_bounded_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--capture --debug-capture` keeps exactly one PNG, in its own folder, purged per run."""
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "artifacts" / "capture"
    directory.mkdir(parents=True)
    stale = directory / "capture-1.png"
    stale.write_bytes(b"previous run")

    assert main(["--config", _fake_capture_config(tmp_path), "--capture", "--debug-capture"]) == (
        EXIT_OK
    )
    output = capsys.readouterr().out
    kept = sorted(directory.glob("*.png"))
    assert len(kept) == 1, "a debug run keeps the last frame, never a pile"
    assert kept[0].name.startswith("capture-")
    assert kept[0].read_bytes().startswith(b"\x89PNG")
    assert stale.exists() is False
    assert str(kept[0]) in output


def test_capture_save_is_refused_and_points_at_the_bounded_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An old invocation still gets a sentence with the replacement, not argparse's exit 2."""
    monkeypatch.chdir(tmp_path)
    code = main(
        ["--config", _fake_capture_config(tmp_path), "--capture", "--capture-save", "frame.png"]
    )
    assert code == EXIT_USAGE
    error = capsys.readouterr().err
    assert "--capture-save was removed" in error
    assert "--capture --debug-capture" in error
    assert not (tmp_path / "frame.png").exists()


def test_debug_capture_needs_a_command_that_captures(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COACHHUD_NO_GUI", "1")
    assert main(["--debug-capture"]) == EXIT_USAGE
    assert "--debug-capture only applies" in capsys.readouterr().err


def test_the_frame_flags_offer_only_the_bounded_debug_path() -> None:
    """`--help` cannot advertise a frame dump: the flag is gone and the help names the folder."""
    from coachhud.cli import build_parser

    actions = build_parser()._actions
    flags = {option for action in actions for option in action.option_strings}
    assert "--capture-save" not in flags
    (action,) = [item for item in actions if "--debug-capture" in item.option_strings]
    assert "--capture" in action.help
    assert "--capture-probe" in action.help
    assert "artifacts/" in action.help


def test_an_unknown_locale_is_a_usage_error(capsys) -> None:
    from coachhud.cli import EXIT_USAGE, main

    assert main(["--locale", "xx-YY", "--dump-config"]) == EXIT_USAGE
    assert "unknown locale" in capsys.readouterr().err


def test_a_pending_capture_probe_exits_three(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """PENDING is not an error, but it is not a pass either: the convention is exit 3."""
    from coachhud.capture.probe import ProbeResult
    from coachhud.cli import EXIT_PENDING, main

    monkeypatch.setattr(
        "coachhud.capture.probe.run_probe",
        lambda *args, **kwargs: ProbeResult(status="PENDING", reason="no candidate window"),
    )
    assert main(["--capture-probe"]) == EXIT_PENDING
    assert "capture-probe: PENDING (no candidate window)" in capsys.readouterr().out


def test_a_passing_capture_probe_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.capture.probe import ProbeResult
    from coachhud.cli import EXIT_OK, main

    monkeypatch.setattr(
        "coachhud.capture.probe.run_probe",
        lambda *args, **kwargs: ProbeResult(status="PASS", window="fakegame.exe"),
    )
    assert main(["--capture-probe", "--probe-window", "fake"]) == EXIT_OK
    assert "capture-probe: PASS (window: fakegame.exe)" in capsys.readouterr().out


def test_the_ticks_flag_says_it_counts_advisories_and_serves_both_verbs() -> None:
    """``--ticks`` was documented as a tick count and as a ``--coach``-only flag.

    It is neither: the number is the advisories to collect, and ``--replay`` reads it too
    (``cli._replay_run``). A help line that says "with --coach" sends a reader who wants a
    short replay to the wrong mental model — the tick count in ``report.json`` is far
    larger than the number typed, which reads as a bug in the loop.
    """
    from coachhud.cli import build_parser

    (action,) = [action for action in build_parser()._actions if "--ticks" in action.option_strings]
    assert "advisories" in action.help
    assert "--replay" in action.help


def test_the_probe_flag_says_a_handle_works_like_a_title_substring() -> None:
    """``--probe-window`` takes a handle or a substring, and the help has to say so.

    The probe matches the native handle first and only then a substring of the title,
    process or class, and the candidate list prints the handle in its first column: a
    help screen that offers only a substring hides the easier of the two.
    """
    from coachhud.cli import build_parser

    (action,) = [
        action for action in build_parser()._actions if "--probe-window" in action.option_strings
    ]
    assert action.metavar == "HANDLE_OR_TITLE"
    assert "handle" in action.help
    assert "substring" in action.help


def test_list_windows_hides_this_apps_own_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The listing feeds capture.target_process, so it obeys the same rule as the picker."""
    from coachhud.capture.targets import Target
    from coachhud.cli import EXIT_OK, main

    windows = [
        Target(
            handle="fake:1001", title="Fake Game", process="fakegame.exe", width=1280, height=720
        ),
        Target(handle="hwnd:9", title="CoachHUD", process="CoachHUD.exe", width=900, height=600),
    ]
    monkeypatch.setattr("coachhud.cli.enumerate_windows", lambda *args, **kwargs: list(windows))
    assert main(["--config", str(tmp_path / "config.toml"), "--list-windows"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "fakegame.exe" in output
    assert "hwnd:9" not in output
    assert "1 window hidden: this app" in output


def test_llamacpp_id_is_accepted_when_adding_a_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.cli import main

    seen: list[object] = []
    monkeypatch.setattr(
        "coachhud.cli._llamacpp_action",
        lambda config, args: seen.append(args) or EXIT_OK,
    )

    code = main(
        [
            "--config",
            str(tmp_path / "config.toml"),
            "--llamacpp",
            "add",
            "--llamacpp-repo",
            "owner/model-GGUF",
            "--llamacpp-id",
            "mine",
        ]
    )

    assert code == EXIT_OK
    assert seen and seen[0].llamacpp_id == "mine"
    assert "applies with" not in capsys.readouterr().err


def test_llamacpp_status_names_the_coexistence_preset_on_one_gpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One GPU prints the preset's real numbers: the sentence used to be all there was."""
    from coachhud.llamacpp.device import Device, DevicesReport

    single = DevicesReport(
        devices=(Device(index=0, name="RTX 3060", total_mb=12288, free_mb=9000),)
    )
    monkeypatch.setattr("coachhud.llamacpp.enumerate_devices", lambda: single)

    assert main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "status"]) == EXIT_OK
    output = capsys.readouterr().out
    assert "preset: 20 GPU layers" in output
    assert "4096 context" in output


def test_llamacpp_status_names_no_preset_on_two_gpus(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.device import Device, DevicesReport

    two = DevicesReport(
        devices=(
            Device(index=0, name="RTX 4090", total_mb=24564, free_mb=23456),
            Device(index=1, name="RTX 3060", total_mb=12288, free_mb=11000),
        )
    )
    monkeypatch.setattr("coachhud.llamacpp.enumerate_devices", lambda: two)

    assert main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "status"]) == EXIT_OK
    assert "preset:" not in capsys.readouterr().out


class _SearchHit:
    """Just enough of ``HfModel`` for the search branch."""

    def __init__(self, identifier: str, downloads: int = 10) -> None:
        self.id = identifier
        self.downloads = downloads

    def describe(self) -> str:
        return self.id


class _SearchClient:
    def __init__(self, hits: list[_SearchHit]) -> None:
        self._hits = hits

    def search(self, query: str, limit: int = 10) -> list[_SearchHit]:
        return self._hits


def _policy_cli(monkeypatch: pytest.MonkeyPatch, plans: dict[str, object]) -> None:
    """Make ``--llamacpp search`` answer offline with fixed plans and a fixed machine."""
    from coachhud.llamacpp import ModelError
    from coachhud.llamacpp.device import DevicesReport

    class _Models:
        def __init__(self, config) -> None:
            self.config = config

        def client(self) -> _SearchClient:
            return _SearchClient([_SearchHit(repo) for repo in plans])

        def plan(self, repo: str):
            plan = plans[repo]
            if isinstance(plan, str):
                raise ModelError(plan)
            return plan

    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _Models)
    monkeypatch.setattr(
        "coachhud.llamacpp.policy.enumerate_devices", lambda: DevicesReport(devices=())
    )
    monkeypatch.setattr("coachhud.llamacpp.policy.total_ram_mb", lambda: 65536)


def test_llamacpp_search_offers_only_models_that_see_and_fit(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.models import HfFile, RepoPlan

    projector = HfFile("mmproj-f16.gguf", size=900 * 1024 * 1024)
    _policy_cli(
        monkeypatch,
        {
            "owner/vision-small-GGUF": RepoPlan(
                repo="owner/vision-small-GGUF",
                shards=(HfFile("model-Q4_K_M.gguf", size=5 * 1024**3),),
                projector=projector,
            ),
            "owner/vision-huge-GGUF": RepoPlan(
                repo="owner/vision-huge-GGUF",
                shards=(HfFile("model-Q8_0.gguf", size=60 * 1024**3),),
                projector=projector,
            ),
            "owner/text-only-GGUF": RepoPlan(
                repo="owner/text-only-GGUF",
                shards=(HfFile("model-Q4_K_M.gguf", size=5 * 1024**3),),
            ),
            "owner/no-gguf": "the repository has no GGUF",
        },
    )

    code = main(
        ["--config", str(tmp_path / "config.toml"), "--llamacpp", "search", "--llamacpp-query", "x"]
    )

    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "owner/vision-small-GGUF" in output.split("search:", 1)[0]
    assert "search: 1 installable, 1 listed read-only, 2 hidden" in output
    assert "hidden owner/vision-huge-GGUF: oversized" in output
    assert "owner/text-only-GGUF\n  text-only: no mmproj" in output
    assert "hidden owner/no-gguf: no-gguf" in output


def test_an_entry_that_is_not_installed_has_no_vision_verdict_yet(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``text-only`` is decided by the projector on disk, not by an absent download."""

    class _Models:
        def __init__(self, config) -> None:
            self.config = config

        def status(self) -> dict[str, object]:
            return {
                "root": str(tmp_path / "models"),
                "entries": [
                    {"id": "ornith-1.5-9b", "installed": False, "vision": False},
                    {
                        "id": "text-only-entry",
                        "installed": True,
                        "vision": False,
                        "quant": "Q4_K_M",
                    },
                ],
                "installed": [],
                "ready": True,
                "reason": "",
            }

    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _Models)

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "models"])

    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "  ornith-1.5-9b: not installed\n" in output
    assert "ornith-1.5-9b: not installed, text-only" not in output
    assert "text-only-entry: installed, text-only" in output


# ---------------------------------------------------- how --llamacpp takes its words
def test_the_documented_verb_forms_are_one_parser_not_a_list_of_choices() -> None:
    """``--llamacpp models add <repo>`` used to be ``unrecognized arguments: add``."""
    from coachhud.cli import _fold_llamacpp_words, build_parser

    def fold(argv):
        return _fold_llamacpp_words(build_parser().parse_args(argv))

    cases = [
        (["--llamacpp"], ("status", "")),
        (["--llamacpp", "status"], ("status", "")),
        (["--llamacpp", "models"], ("models", "")),
        (["--llamacpp", "install"], ("install", "")),
        (["--llamacpp", "update"], ("update", "")),
        (["--llamacpp", "models", "add", "owner/model-GGUF"], ("add", "")),
        (["--llamacpp", "models", "search", "qwen vision"], ("search", "")),
        (["--llamacpp", "models", "rm", "ornith"], ("rm", "")),
        (["--llamacpp", "models", "check"], ("models-check", "")),
        (["--llamacpp", "models", "check", "ornith"], ("models-check", "")),
        (["--llamacpp", "models", "update"], ("models-update", "")),
        (["--llamacpp", "models", "cleanup", "ornith"], ("models-cleanup", "")),
        (["--llamacpp", "add", "owner/model"], ("add", "")),
        (["--llamacpp", "search", "qwen"], ("search", "")),
        (["--llamacpp", "rm", "ornith"], ("rm", "")),
    ]
    for argv, expected in cases:
        assert fold(argv)[0] == expected[0], argv

    args = build_parser().parse_args(["--llamacpp", "models", "add", "owner/model-GGUF"])
    assert _fold_llamacpp_words(args) == ("add", "")
    assert args.llamacpp_repo == "owner/model-GGUF"

    args = build_parser().parse_args(["--llamacpp", "models", "search", "qwen vision"])
    assert _fold_llamacpp_words(args) == ("search", "")
    assert args.llamacpp_query == "qwen vision"

    args = build_parser().parse_args(["--llamacpp", "rm", "ornith"])
    assert _fold_llamacpp_words(args) == ("rm", "")
    assert args.llamacpp_id == "ornith"

    args = build_parser().parse_args(["--llamacpp", "models", "cleanup", "ornith"])
    assert _fold_llamacpp_words(args) == ("models-cleanup", "")
    assert args.llamacpp_id == "ornith"

    args = build_parser().parse_args(["--llamacpp", "models", "check", "--llamacpp-id", "ornith"])
    assert _fold_llamacpp_words(args) == ("models-check", "")
    assert args.llamacpp_id == "ornith"

    action, error = _fold_llamacpp_words(
        build_parser().parse_args(["--llamacpp", "models", "check", "a", "b"])
    )
    assert action is None
    assert "at most one value" in error

    action, error = _fold_llamacpp_words(
        build_parser().parse_args(["--llamacpp", "models", "cleanup", "a", "--llamacpp-id", "b"])
    )
    assert action is None
    assert "already given" in error


def test_a_word_form_without_its_value_says_which_flag_to_use() -> None:
    from coachhud.cli import _fold_llamacpp_words, build_parser

    action, error = _fold_llamacpp_words(build_parser().parse_args(["--llamacpp", "models", "add"]))
    assert action is None
    assert "--llamacpp-repo" in error

    action, error = _fold_llamacpp_words(
        build_parser().parse_args(["--llamacpp", "models", "add", "a", "b"])
    )
    assert action is None
    assert "one value" in error

    action, error = _fold_llamacpp_words(build_parser().parse_args(["--llamacpp", "bogus"]))
    assert action is None
    assert "unknown --llamacpp action" in error


def test_doctor_still_hears_a_bare_llamacpp_flag() -> None:
    """``nargs='*'`` makes a bare flag an empty list: ``--doctor --llamacpp`` still counts."""
    from coachhud.cli import _fold_llamacpp_words, build_parser

    assert _fold_llamacpp_words(build_parser().parse_args(["--doctor"])) == (None, "")
    assert _fold_llamacpp_words(build_parser().parse_args(["--doctor", "--llamacpp"])) == (
        "status",
        "",
    )


def test_the_verb_form_reaches_the_action_with_its_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[object] = []
    monkeypatch.setattr(
        "coachhud.cli._llamacpp_action", lambda config, args: seen.append(args) or EXIT_OK
    )

    code = main(
        [
            "--config",
            str(tmp_path / "config.toml"),
            "--llamacpp",
            "models",
            "add",
            "owner/model-GGUF",
        ]
    )

    assert code == EXIT_OK
    assert seen and seen[0].llamacpp == "add"
    assert seen[0].llamacpp_repo == "owner/model-GGUF"
    assert capsys.readouterr().err == ""


class _UpdateModels:
    """Just enough of ``ModelManager`` for the check/update branches."""

    updates: tuple[object, ...] = ()

    def __init__(self, config) -> None:
        self.config = config

    def records(self):
        from coachhud.llamacpp.models import ModelRecord

        return (
            ModelRecord(
                id="ornith-1.5-9b",
                repo="ornith-ai/Ornith-1.5-9B",
                files=(("w.gguf", 5 * 1024 * 1024),),
            ),
        )

    def record(self, identifier: str):
        return next((item for item in self.records() if item.id == identifier), None)

    def check_update(self, identifier: str):
        return self.updates[0]

    def check_updates(self):
        return self.updates


class _UpdateServer:
    running = False

    def __init__(self, config, binary=None) -> None:
        self.config = config

    def status(self):
        from coachhud.llamacpp.server import ServerState

        return ServerState(running=self.running, pid=7 if self.running else 0, port=9999)


def test_llamacpp_models_check_reports_a_due_update_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.models import ModelUpdate

    _UpdateModels.updates = (
        ModelUpdate(
            id="ornith-1.5-9b",
            state="available",
            installed="a" * 12,
            offered="b" * 12,
            size=50 * 1024 * 1024,
            files=("w-Q4_K_M.gguf", "mmproj-f16.gguf"),
        ),
    )
    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _UpdateModels)

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "models", "check"])

    assert code == EXIT_OK
    output = capsys.readouterr().out
    assert "update: ornith-1.5-9b: update available (50 MB" in output
    assert "changed: w-Q4_K_M.gguf, mmproj-f16.gguf" in output


def test_a_current_model_check_is_pending_not_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.models import ModelUpdate

    _UpdateModels.updates = (
        ModelUpdate(
            id="ornith-1.5-9b",
            state="current",
            installed="a" * 12,
            offered="a" * 12,
        ),
    )
    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _UpdateModels)

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "models", "check"])

    assert code == EXIT_PENDING
    captured = capsys.readouterr()
    assert "ornith-1.5-9b: current" in captured.out
    assert "no model update is available" in captured.err


def test_a_failed_model_check_is_reported_and_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.models import ModelUpdate

    _UpdateModels.updates = (
        ModelUpdate(id="ornith-1.5-9b", state="error", reason="no route to host"),
    )
    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _UpdateModels)

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "models", "check"])

    assert code == EXIT_GATE_FAILED
    assert "no route to host" in capsys.readouterr().out


def test_llamacpp_models_update_refuses_while_the_server_is_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    class _Running(_UpdateServer):
        running = True

    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _UpdateModels)
    monkeypatch.setattr("coachhud.llamacpp.ServerManager", _Running)

    code = main(
        [
            "--config",
            str(tmp_path / "config.toml"),
            "--llamacpp",
            "models",
            "update",
            "--llamacpp-accept-license",
        ]
    )

    assert code == EXIT_GATE_FAILED
    assert "An update never replaces the weights under a live server." in capsys.readouterr().err


def test_llamacpp_models_update_switches_and_keeps_the_previous_weights(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from coachhud.llamacpp.models import ModelRecord, ModelUpdate

    calls: list[dict] = []

    class _Models(_UpdateModels):
        def upgrade(self, identifier: str, *, accept_license=False, progress=None):
            calls.append({"id": identifier, "license": accept_license})
            if progress is not None:
                progress(50, 100)
                progress(100, 100)
            return ModelRecord(
                id=identifier,
                repo="ornith-ai/Ornith-1.5-9B",
                files=(("w.gguf", 6 * 1024 * 1024),),
                revision="new",
            )

        def has_previous(self, identifier: str) -> bool:
            return True

        def previous_bytes(self, identifier: str) -> int:
            return 5 * 1024 * 1024

        def check_update(self, identifier: str):
            return ModelUpdate(id=identifier, state="available", size=100 * 1024 * 1024)

    monkeypatch.setattr("coachhud.llamacpp.ModelManager", _Models)
    monkeypatch.setattr("coachhud.llamacpp.ServerManager", _UpdateServer)

    code = main(
        [
            "--config",
            str(tmp_path / "config.toml"),
            "--llamacpp",
            "models",
            "update",
            "ornith-1.5-9b",
            "--llamacpp-accept-license",
        ]
    )

    assert code == EXIT_OK
    assert calls == [{"id": "ornith-1.5-9b", "license": True}]
    output = capsys.readouterr().out
    assert "updated: ornith-1.5-9b" in output
    assert "models cleanup ornith-1.5-9b" in output


def test_an_unknown_action_is_a_usage_error_before_anything_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[object] = []
    monkeypatch.setattr(
        "coachhud.cli._llamacpp_action", lambda config, args: called.append(args) or EXIT_OK
    )

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "frobnicate"])

    assert code == EXIT_USAGE
    assert called == []
    assert "unknown --llamacpp action" in capsys.readouterr().err


def test_frame_and_expect_without_doctor_are_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--frame", "shot.png"]) == EXIT_USAGE
    assert "--doctor" in capsys.readouterr().err
    assert main(["--expect", "Path of Exile"]) == EXIT_USAGE
    assert "--doctor" in capsys.readouterr().err


def test_doctor_accepts_a_real_frame_and_an_expectation(
    tmp_path, monkeypatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The two flags reach the doctor instead of being dropped by argparse."""
    from coachhud import doctor

    seen: dict = {}

    def recording_run(config, **kwargs):
        seen.update(kwargs)
        return 0

    monkeypatch.setattr(doctor, "run", recording_run)
    frame = tmp_path / "shot.png"
    frame.write_bytes(b"not read by this test")

    code = main(
        ["--doctor", "--live", "--vision", "--frame", str(frame), "--expect", "Path of Exile"]
    )

    assert code == 0
    assert seen["live"] is True and seen["vision"] is True
    assert seen["frames"] == (str(frame),)
    assert seen["expect"] == "Path of Exile"


# ------------------------------------------------- the coaching loop on footage


def _frames(tmp_path, count: int = 6):
    from PIL import Image

    folder = tmp_path / "clip"
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        Image.new("RGB", (160, 90), (index * 30 % 256, 60, 60)).save(folder / f"frame{index}.png")
    return folder


def test_coach_runs_the_loop_headless_and_writes_the_advice_log(tmp_path, capsys) -> None:
    from coachhud.replay import ADVICE_LOG

    out = tmp_path / "out"
    assert main(["--coach", "--ticks", "2", "--replay-out", str(out)]) == EXIT_OK
    printed = capsys.readouterr().out
    assert "advisory(ies)" in printed
    assert (out / ADVICE_LOG).is_file()


def test_replay_plays_a_recording_through_the_same_loop(tmp_path, capsys) -> None:
    folder = _frames(tmp_path)
    out = tmp_path / "out"
    code = main(["--replay", str(folder), "--fps", "1", "--replay-out", str(out)])
    assert code == EXIT_OK
    assert "frame(s)" in capsys.readouterr().out
    assert (out / "report.json").is_file()


def test_a_recording_that_does_not_exist_exits_pending(tmp_path, capsys) -> None:
    from coachhud.cli import EXIT_PENDING

    assert main(["--replay", str(tmp_path / "missing")]) == EXIT_PENDING
    assert "no footage available" in capsys.readouterr().err


def test_fps_and_ticks_are_refused_without_a_run(capsys) -> None:
    assert main(["--fps", "2"]) == EXIT_USAGE
    assert "--fps and --ticks only apply" in capsys.readouterr().err
    assert main(["--replay-out", "/tmp/x"]) == EXIT_USAGE
    assert "--replay-out only applies" in capsys.readouterr().err


def test_replay_and_coach_cannot_run_together(capsys) -> None:
    assert main(["--replay", "/tmp/x", "--coach"]) == EXIT_USAGE
    assert "pick one" in capsys.readouterr().err


# --------------------------------------------------- --llamacpp update is a check first
@pytest.fixture()
def x64(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer as an x64 machine: the pinned builds are published for x64 only.

    A development host and one CI runner can be arm64, and the pinned release publishes no
    build for them. That is a different sentence, and it is tested where it belongs.
    """
    import platform

    monkeypatch.setattr(platform, "machine", lambda: "x86_64")


def archive(path: Path, *, folder: str = "") -> Path:
    """Write an archive that looks like a published llama.cpp asset.

    The extension picks the container, because the release publishes both: the linux
    builds ship as ``.tar.gz`` and the extractor reads the suffix, so a zip called
    ``.tar.gz`` would be a fixture that lies about the asset it stands for.
    """
    import io
    import tarfile
    import zipfile

    path.parent.mkdir(parents=True, exist_ok=True)
    name = f"{folder}/llama-server" if folder else "llama-server"
    payload = b"#!/bin/sh\necho fake llama-server\n"
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "w:gz") as bundle:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            bundle.addfile(info, io.BytesIO(payload))
        return path
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(name, payload.decode())
    return path


def release_payload(served: Path | None = None) -> dict:
    """Return the saved release answer, optionally bound to a local archive."""
    import json

    fixture = Path(__file__).parent / "fixtures" / "llamacpp_release.json"
    payload = json.loads(fixture.read_text(encoding="utf-8"))
    if served is None:
        return payload
    from coachhud.llamacpp.binary import sha256_of

    for asset in payload["assets"]:
        if asset["name"] != "llama-b13269-bin-ubuntu-x64.tar.gz":
            continue
        asset["digest"] = f"sha256:{sha256_of(served)}"
        asset["browser_download_url"] = f"file://{served}"
        asset["size"] = served.stat().st_size
    return payload


def offline_binaries(
    monkeypatch: pytest.MonkeyPatch, tmp_path, payload: dict, calls: list[str] | None = None
) -> None:
    """Bind every ``BinaryManager`` the CLI builds to the saved release and a temp root."""
    from coachhud.llamacpp.binary import BinaryManager
    from coachhud.llamacpp.device import DevicesReport

    def fetch(url: str) -> dict:
        if calls is not None:
            calls.append(url)
        return payload

    class Bound(BinaryManager):
        def __init__(self, config, root=None, **kwargs) -> None:
            super().__init__(
                config,
                root=tmp_path / "llamacpp",
                system=kwargs.pop("system", "linux"),
                release_fetcher=fetch,
            )

    monkeypatch.setattr("coachhud.llamacpp.BinaryManager", Bound)
    monkeypatch.setattr("coachhud.llamacpp.policy.enumerate_devices", lambda: DevicesReport())


def installed_build(tmp_path, tag: str, *, backend: str = "cpu") -> None:
    """Install one build under ``tag``, so the check has something to compare."""
    from coachhud.llamacpp.binary import BinaryManager, resolve_build, sha256_of

    manager = BinaryManager(Config.defaults(), root=tmp_path / "llamacpp", system="linux")
    build = resolve_build(backend, "linux", tag, machine="x86_64")
    bundle = archive(tmp_path / f"{tag}.zip", folder="build")
    manager.install(bundle, build=build, expected_sha256=sha256_of(bundle))


def test_llamacpp_update_reports_the_build_that_is_already_installed(
    monkeypatch: pytest.MonkeyPatch,
    x64: None,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A build that is current exits 3 with one sentence, and downloads nothing."""
    from coachhud.llamacpp import binary as binary_module

    offline_binaries(monkeypatch, tmp_path, release_payload())
    installed_build(tmp_path, binary_module.PINNED_RELEASE)

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "update"])

    assert code == EXIT_PENDING
    assert "nothing to update" in capsys.readouterr().out


def test_llamacpp_update_installs_a_build_that_is_due(
    monkeypatch: pytest.MonkeyPatch,
    x64: None,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The due path: one archive, verified against the release, then installed."""
    from coachhud.llamacpp import binary as binary_module

    served = archive(tmp_path / "llama-b13269-bin-ubuntu-x64.tar.gz", folder="build")
    offline_binaries(monkeypatch, tmp_path, release_payload(served))
    installed_build(tmp_path, "b13000")

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "update"])

    output = capsys.readouterr().out
    assert code == EXIT_OK
    assert f"{binary_module.PINNED_RELEASE}-linux-cpu is available" in output
    assert f"installed: {binary_module.PINNED_RELEASE}-linux-cpu" in output


def test_llamacpp_update_with_the_policy_off_never_reads_the_feed(
    monkeypatch: pytest.MonkeyPatch,
    x64: None,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``off`` is the user saying "do not ask": the command says so and reaches no network."""
    calls: list[str] = []
    offline_binaries(monkeypatch, tmp_path, release_payload(), calls)
    installed_build(tmp_path, "b13000")
    config_path = tmp_path / "config.toml"
    config = Config.defaults()
    config.set("llamacpp.binary_update", "off")
    config.save(config_path)

    code = main(["--config", str(config_path), "--llamacpp", "update"])

    assert calls == []
    assert code == EXIT_PENDING
    assert "off" in capsys.readouterr().out


def test_llamacpp_update_refuses_while_the_model_runs(
    monkeypatch: pytest.MonkeyPatch,
    x64: None,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Nothing replaces the executable a live server has open."""
    from coachhud.llamacpp.binary import BinaryManager

    served = archive(tmp_path / "llama-b13269-bin-ubuntu-x64.tar.gz", folder="build")
    offline_binaries(monkeypatch, tmp_path, release_payload(served))
    installed_build(tmp_path, "b13000")

    class Running:
        """The one thing the guard reads: a server that answers ``running``."""

        running = True

        def describe(self) -> str:
            return "running on 127.0.0.1"

        def status(self) -> Running:
            return self

    monkeypatch.setattr("coachhud.llamacpp.ServerManager", lambda config, binary=None: Running())

    code = main(["--config", str(tmp_path / "config.toml"), "--llamacpp", "update"])

    assert code == EXIT_GATE_FAILED
    assert "stop" in capsys.readouterr().err
    # The build on disk was never replaced.
    still = BinaryManager(Config.defaults(), root=tmp_path / "llamacpp", system="linux")
    assert still.installed().build_id == "b13000-linux-cpu"


# ------------------------------------------------------ how --mcp takes its words
def test_the_documented_mcp_forms_are_one_parser_not_a_list_of_choices() -> None:
    """``--mcp tools <server>`` is the documented shape; it used to be ``unrecognized arguments``."""
    from coachhud.cli import _fold_mcp_words, build_parser

    def fold(argv):
        return _fold_mcp_words(build_parser().parse_args(argv))

    cases = [
        (["--mcp"], ("list", "")),
        (["--mcp", "list"], ("list", "")),
        (["--mcp", "tools"], ("tools", "")),
        (["--mcp", "test"], ("test", "")),
        (["--mcp", "tools", "local"], ("tools", "")),
        (["--mcp", "test", "local"], ("test", "")),
    ]
    for argv, expected in cases:
        assert fold(argv) == expected, argv

    args = build_parser().parse_args(["--mcp", "tools", "local"])
    assert _fold_mcp_words(args) == ("tools", "")
    assert args.mcp_server == "local"

    args = build_parser().parse_args(["--mcp", "test", "local"])
    assert _fold_mcp_words(args) == ("test", "")
    assert args.mcp_server == "local"

    args = build_parser().parse_args(["--mcp", "tools", "--mcp-server", "local"])
    assert _fold_mcp_words(args) == ("tools", "")
    assert args.mcp_server == "local"


def test_an_mcp_word_form_refuses_a_double_or_unknown_value() -> None:
    from coachhud.cli import _fold_mcp_words, build_parser

    action, error = _fold_mcp_words(build_parser().parse_args(["--mcp", "list", "local"]))
    assert action is None
    assert "--mcp list takes no server id" in error

    action, error = _fold_mcp_words(build_parser().parse_args(["--mcp", "tools", "a", "b"]))
    assert action is None
    assert "one server id" in error

    action, error = _fold_mcp_words(
        build_parser().parse_args(["--mcp", "tools", "a", "--mcp-server", "b"])
    )
    assert action is None
    assert "already given" in error

    action, error = _fold_mcp_words(build_parser().parse_args(["--mcp", "bogus"]))
    assert action is None
    assert "unknown --mcp action" in error


def test_doctor_still_hears_a_bare_mcp_flag() -> None:
    """``nargs='*'`` makes a bare flag an empty list: ``--doctor --live --mcp`` still counts."""
    from coachhud.cli import _fold_mcp_words, build_parser

    assert _fold_mcp_words(build_parser().parse_args(["--doctor"])) == (None, "")
    assert _fold_mcp_words(build_parser().parse_args(["--doctor", "--mcp"])) == ("list", "")


def test_the_mcp_word_form_reaches_the_action_with_its_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        "coachhud.cli._mcp_action",
        lambda config, action, server: seen.append((action, server)) or EXIT_OK,
    )

    code = main(["--config", str(tmp_path / "config.toml"), "--mcp", "tools", "local"])

    assert code == EXIT_OK
    assert seen == [("tools", "local")]
    assert capsys.readouterr().err == ""


def test_a_redirected_cp1252_stream_is_switched_to_utf8_before_printing() -> None:
    """Windows pipes inherit cp1252 and --doctor prints '→'; the CLI must not crash on it."""
    from coachhud.cli import _write_utf8_streams

    class _Stream:
        encoding = "cp1252"

        def __init__(self, fail: bool = False) -> None:
            self.fail = fail
            self.calls: list[dict[str, str]] = []

        def reconfigure(self, **options: str) -> None:
            if self.fail:
                raise ValueError("detached")
            self.calls.append(options)

    import sys

    narrow = _Stream()
    already = _Stream()
    already.encoding = "utf-8"
    detached = _Stream(fail=True)
    original_out, original_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = narrow, detached
    try:
        _write_utf8_streams()
    finally:
        sys.stdout, sys.stderr = original_out, original_err
    assert narrow.calls == [{"encoding": "utf-8", "errors": "replace"}]
    assert not detached.calls
    assert already.encoding == "utf-8"
