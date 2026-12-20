"""Doctor: offline by default, never pretends, exits 0 unless something failed."""

from __future__ import annotations

import pytest

from coachhud import doctor
from coachhud.config import Config
from coachhud.doctor import _pending_expiry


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


def test_the_delivery_line_names_the_voice_of_the_answer_language() -> None:
    """A voice resolved per language is only honest if the doctor says which one it is."""
    config = Config.defaults()
    config.set("delivery.channels", ["panel", "tts"])
    config.set("delivery.tts_voices", {"it": "Alice"})
    config.set("app.answer_language", "it-IT")

    _, output = _lines(config)

    delivery = next(line for line in output if "channels:" in line)
    assert "voice: Alice for it-IT" in delivery
    assert "base language" in delivery


def test_the_language_line_names_the_effective_answer_language_and_its_source() -> None:
    """The chain profile -> app.answer_language -> interface is printed, not left to guesswork."""
    config = Config.defaults()
    _, output = _lines(config)
    language = next(line for line in output if line.startswith("PASS language:"))
    assert "English (en) from interface language (app.language)" in language
    assert "interface: en" in language

    config.set("app.answer_language", "it-IT")
    _, output = _lines(config)
    language = next(line for line in output if line.startswith("PASS language:"))
    assert "Italian (it-IT) from app.answer_language" in language

    config.set("profiles.default.answer_language", "ja-JP")
    _, output = _lines(config)
    language = next(line for line in output if line.startswith("PASS language:"))
    assert "Japanese (ja-JP) from profile default override" in language
    assert "profiles.default.answer_language" in language
    assert "interface: en" in language


def test_the_delivery_line_resolves_the_surface_themes() -> None:
    """The doctor says which theme each delivery surface ends up with, fallback included."""
    config = Config.defaults()
    config.set("delivery.channels", ["panel", "toast"])

    _, output = _lines(config)
    delivery = next(line for line in output if "channels:" in line)
    assert "panel theme follows the app" in delivery
    assert "toast theme follows the app" in delivery

    config.set("delivery.panel_theme", "high-contrast")
    config.set("delivery.toast_theme", "gone-in-a-new-release")
    _, output = _lines(config)
    delivery = next(line for line in output if "channels:" in line)
    assert "panel theme: high-contrast" in delivery
    assert "toast theme: coachhud-dark" in delivery
    assert "gone-in-a-new-release" in delivery


def test_missing_config_is_a_warning_not_a_failure(tmp_path) -> None:
    config = Config.defaults()
    config.source_path = tmp_path / "absent.toml"
    code, output = _lines(config)
    assert code == 0
    assert any(line.startswith("WARN config") for line in output)


def test_the_probe_is_a_skip_until_it_is_acknowledged() -> None:
    code, output = _lines(Config.defaults())
    assert code == 0
    assert any(line.startswith("SKIP probe: not acknowledged") for line in output)


def test_an_acknowledged_probe_reports_its_scope(tmp_path) -> None:
    config = Config.defaults()
    config.set("capture.probe_consent", True)
    config.set("capture.probe_allowlist", ["fakegame.exe", "Arena"])
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("PASS probe:"))
    assert "allowlist: fakegame.exe, Arena" in line
    assert "never sent" in line


def test_the_built_in_tools_ship_on_and_mcp_does_not() -> None:
    code, output = _lines(Config.defaults())
    assert code == 0
    # Search ships on and is honest on a fresh install: the keyless engines answer a bot
    # challenge, so the line is needs-setup and the asks continue without the tool.
    assert any(line.startswith("WARN search: needs setup") for line in output)
    assert any(line.startswith("PASS memory") for line in output)
    assert any(line.startswith("SKIP mcp: disabled") for line in output)


def test_disabling_a_built_in_tool_is_a_skip_with_the_reason(tmp_path) -> None:
    config = Config.defaults()
    config.set("search.enabled", False)
    config.set("memory.enabled", False)
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    _, output = _lines(config)
    assert any(line.startswith("SKIP search: disabled in the config") for line in output)
    assert any(line.startswith("SKIP memory: disabled in the config") for line in output)


def test_enabled_search_reports_why_the_chain_cannot_answer(monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = Config.defaults()
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if "search: needs setup" in line)
    # The reason names the missing piece, so the fix is one line away in the report.
    assert "keyless engines" in line
    assert "search.searxng_url" in line


def test_search_chain_without_any_usable_provider_needs_setup(monkeypatch) -> None:
    monkeypatch.delenv("COACH_SEARXNG_URL", raising=False)
    config = Config.defaults()
    config.data["search"]["chain"] = ["searxng"]
    config.require_valid()
    # A tool that ships on but has no backend is a setup gap, not a broken install:
    # the warning names it and the request keeps working without search.
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("WARN search"))
    assert "needs setup" in line
    assert "asks continue without search" in line


def test_an_empty_search_chain_is_a_warning_too() -> None:
    config = Config.defaults()
    config.set("search.chain", [])
    code, output = _lines(config)
    assert code == 0
    assert any("needs setup: search.chain is empty" in line for line in output)


def test_live_with_echo_is_a_clean_skip() -> None:
    code, output = _lines(Config.defaults(), live=True, vision=True)
    assert code == 0
    assert any(line.startswith("SKIP provider live") for line in output)
    assert any("offline by design" in line for line in output)


def test_live_probes_leave_a_reasoning_model_room_to_finish(monkeypatch) -> None:
    """Eight tokens truncates a thinking model before its answer; probes use a real budget."""
    from coachhud import doctor
    from coachhud.providers import Completion, ProviderRequestError, Usage

    seen: list[dict] = []

    class ReasoningProvider:
        id = "openai"
        model = "reasoning-model"

        def list_models(self):
            return ["reasoning-model"]

        def complete(self, messages, images=None, tools=None, params=None):
            seen.append(dict(params or {}))
            limit = int((params or {}).get("max_tokens", 0) or 0)
            minimum = doctor.VISION_PROBE_MAX_TOKENS if images else doctor.PROBE_MAX_TOKENS
            if limit < minimum:
                raise ProviderRequestError("the model hit max_tokens while reasoning")
            return Completion(text="OK", usage=Usage(10, 2), latency_ms=1, model="reasoning-model")

    monkeypatch.setattr(doctor, "create_provider", lambda _config: ReasoningProvider())
    config = Config.defaults()
    config.data["provider"]["id"] = "openai"
    config.set("provider.api_key_storage", "plaintext")
    config.set("provider.api_key", "test-key-not-real")

    results = doctor._check_live(config, vision=True)

    assert [item.status for item in results if item.name.startswith("provider live")] == [
        doctor.PASS,
        doctor.PASS,
        doctor.PASS,
    ]
    assert seen[0]["max_tokens"] >= doctor.PROBE_MAX_TOKENS
    assert seen[1]["max_tokens"] >= doctor.VISION_PROBE_MAX_TOKENS


def test_live_provider_on_the_bundled_model_uses_the_local_runtime(monkeypatch) -> None:
    """The managed provider needs no user key and must not be skipped as key-missing."""
    from coachhud import doctor
    from coachhud.llamacpp import runtime
    from coachhud.providers import Completion, Usage

    calls: list[str] = []

    class LocalProvider:
        id = "llamacpp-managed"
        model = "ornith-1.5-9b"

        def list_models(self):
            return ["ornith-1.5-9b"]

        def complete(self, messages, images=None, tools=None, params=None):
            calls.append("image" if images else "text")
            return Completion(text="OK", usage=Usage(10, 2), latency_ms=1, model="ornith")

    monkeypatch.setattr(runtime, "is_managed", lambda _config: True)
    monkeypatch.setattr(runtime, "local_provider", lambda _config: LocalProvider())
    config = Config.defaults()
    config.data["provider"]["id"] = "llamacpp-managed"
    config.set("provider.model", "ornith-1.5-9b")

    results = doctor._check_live(config, vision=True)

    live = [item for item in results if item.name.startswith("provider live")]
    assert [item.status for item in live] == [doctor.PASS, doctor.PASS, doctor.PASS]
    assert calls == ["text", "image"]


def test_live_search_with_only_keyless_engines_is_a_clean_skip() -> None:
    config = Config.defaults()
    code, output = _lines(config, live=True, search=True)
    assert code == 0
    assert any(line.startswith("SKIP search live: needs setup") for line in output)


def test_live_optional_probes_are_skipped_when_disabled(tmp_path) -> None:
    config = Config.defaults()
    for key in ("search.enabled", "memory.enabled", "mcp.enabled"):
        config.set(key, False)
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    code, output = _lines(config, live=True, search=True, memory=True, mcp=True)
    assert code == 0
    assert any(line.startswith("SKIP search live: disabled") for line in output)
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


def test_enabled_memory_reports_its_store(tmp_path) -> None:
    config = Config.defaults()
    config.data["memory"]["enabled"] = True
    config.data["memory"]["db_path"] = str(tmp_path / "memory.db")
    config.require_valid()
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("PASS memory"))
    assert "backend sqlite" in line
    # The path is printed so a user can find or delete the file; a home path is redacted.
    assert "memory.db" in line
    assert "0 entries" in line
    assert "local hashing" in line
    assert not (tmp_path / "memory.db").exists(), "the offline doctor created a database"


def test_learning_reports_what_was_learned_without_creating_a_store(tmp_path) -> None:
    config = Config.defaults()
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.require_valid()
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("PASS learning"))
    assert "nothing learned yet" in line
    # A doctor run on a machine that never corrected anything leaves no file behind.
    assert not (tmp_path / "learning.db").exists()

    from coachhud.memory import FactStore

    store = FactStore(config)
    store.correct_ownership("minions", "mine")
    store.close()
    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("PASS learning"))
    assert "1 game fact(s)" in line
    assert "--learned" in line


def test_learning_off_is_skipped_and_says_why(tmp_path) -> None:
    config = Config.defaults()
    config.set("coach.learning.enabled", False)
    config.require_valid()
    code, output = _lines(config)
    assert code == 0
    assert any(
        line.startswith("SKIP learning: disabled") and "coach.learning.enabled" in line
        for line in output
    )


def test_a_corrupt_memory_database_fails_the_doctor(tmp_path) -> None:
    database = tmp_path / "memory.db"
    database.write_bytes(b"\x00 this is not a database")
    config = Config.defaults()
    config.data["memory"]["enabled"] = True
    config.data["memory"]["db_path"] = str(database)
    config.require_valid()
    code, output = _lines(config)
    assert code == 1
    line = next(line for line in output if line.startswith("FAIL memory"))
    assert "memory.db" in line
    assert "cannot read" in line


def test_an_unconfirmed_ttl_is_a_warning_with_the_count(tmp_path) -> None:
    """The upgrade path in --doctor: the count is named, nothing is deleted, no FAIL."""
    from coachhud.memory import MemoryStore

    config = Config.defaults()
    config.data["memory"]["enabled"] = True
    config.data["memory"]["db_path"] = str(tmp_path / "memory.db")
    config.data["memory"]["ttl_days"] = 30
    config.data["memory"]["ttl_confirmed"] = False
    config.require_valid()
    clock = [1_700_000_000.0]
    store = MemoryStore(config, clock=lambda: clock[0])
    store.remember("an old summary")
    store.close()

    # The entry carries a 2023 timestamp, so the 30-day limit covers it: the count is what
    # the doctor has to name, and nothing has been deleted to produce it.
    pending = _pending_expiry(config, tmp_path / "memory.db")
    assert pending == 1

    code, output = _lines(config)
    assert code == 0
    line = next(line for line in output if line.startswith("WARN memory"))
    assert "not confirmed" in line
    assert "1 older entries" in line
    assert "coachhud --set memory.ttl_confirmed=true" in line


def test_memory_with_provider_embeddings_and_echo_fails(tmp_path) -> None:
    config = Config.defaults()
    config.data["memory"]["enabled"] = True
    config.data["memory"]["embeddings"] = "provider"
    config.data["memory"]["db_path"] = str(tmp_path / "memory.db")
    config.require_valid()
    code, output = _lines(config)
    assert code == 1
    line = next(line for line in output if line.startswith("FAIL memory"))
    assert "does not declare embeddings" in line


def test_memory_live_round_trip(tmp_path) -> None:
    config = Config.defaults()
    config.data["memory"]["enabled"] = True
    config.data["memory"]["db_path"] = str(tmp_path / "memory.db")
    config.require_valid()
    code, output = _lines(config, live=True, memory=True)
    assert code == 0
    line = next(line for line in output if line.startswith("PASS memory live"))
    assert "round trip" in line
    assert "stored, recalled" in line


def test_memory_live_is_skipped_when_disabled(tmp_path) -> None:
    config = Config.defaults()
    config.set("memory.enabled", False)
    config.set("memory.db_path", str(tmp_path / "memory.db"))
    code, output = _lines(config, live=True, memory=True)
    assert code == 0
    assert any(line.startswith("SKIP memory live: disabled") for line in output)


def test_live_llamacpp_resolves_what_the_default_entry_would_download(
    monkeypatch, tmp_path
) -> None:
    from coachhud.llamacpp import HfFile, ModelManager, RepoPlan

    plan = RepoPlan(
        repo="ornith-ai/Ornith-1.5-9B-GGUF",
        shards=(HfFile(path="Ornith-1.5-9B-Q4_K_M.gguf", size=5 * 1024**3),),
        projector=HfFile(path="mmproj-Ornith-1.5-9B-BF16.gguf", size=900 * 1024**2),
    )
    monkeypatch.setattr(ModelManager, "plan", lambda self, repo, *, prefer="": plan, raising=True)
    config = Config.defaults()
    config.set("llamacpp.models_dir", str(tmp_path / "models"))

    code, output = _lines(config, live=True, llamacpp=True)

    assert code == 0
    line = next(line for line in output if line.startswith("PASS llamacpp live"))
    assert "ornith-1.5-9b" in line
    assert "Ornith-1.5-9B-GGUF" in line
    assert "not downloaded yet" in line
    assert "--llamacpp add --llamacpp-repo ornith-ai/Ornith-1.5-9B-GGUF" in line


def test_live_llamacpp_without_huggingface_is_a_skip_not_a_failure(monkeypatch, tmp_path) -> None:
    from coachhud.llamacpp import ModelManager

    def unreachable(self, repo: str, *, prefer: str = ""):
        raise OSError("connection refused")

    monkeypatch.setattr(ModelManager, "plan", unreachable, raising=True)
    config = Config.defaults()
    config.set("llamacpp.models_dir", str(tmp_path / "models"))

    code, output = _lines(config, live=True, llamacpp=True)

    assert code == 0
    assert any(
        line.startswith("SKIP llamacpp live: needs setup: HuggingFace did not answer")
        for line in output
    )
    assert "exit 0" in next(line for line in output if line.startswith("SKIP llamacpp live"))


def test_the_coach_line_says_safe_mode_paused_it_instead_of_blaming_the_player() -> None:
    """Safe mode holds the loop, and ``--doctor`` asks the same question the indicator does.

    The effective configuration forces ``coach.enabled`` off under safe mode, so the line
    used to read ``off (switched off by the player)`` for a switch nobody had touched while
    the window said ``Paused: safe-mode``: two surfaces, two answers, one of them a lie.
    """
    config = Config.defaults()
    config.set("app.safe_mode", True)

    code, output = _lines(config)
    line = next(item for item in output if "coach:" in item)
    assert line.startswith("WARN coach:")
    assert "paused: safe-mode" in line
    assert "switched off by the player" not in line
    assert "waits for an attached window" not in line
    assert code == 0

    # The same line as the CLI builds it: the safe-mode overlay switches the coach off
    # inside ``effective()``, and the reason must still be the pause, not the player.
    effective = config.effective()
    assert effective.get("coach.enabled") is False
    from coachhud.triggers import describe_triggers

    assert "paused: safe-mode" in describe_triggers(effective)

    # Without safe mode the same config keeps the old, true sentence.
    plain = Config.defaults()
    plain.set("coach.enabled", False)
    _, plain_output = _lines(plain)
    assert "off (switched off by the player)" in next(
        item for item in plain_output if "coach:" in item
    )


def test_the_tool_lines_name_safe_mode_instead_of_a_key_that_still_says_true() -> None:
    """Safe mode switches search and memory off inside ``effective()``; the file did not.

    The doctor is handed the effective tree, so the old sentence blamed a key the user had
    left at ``true``. The reason in force is the one printed, and only when it is in force.
    """
    config = Config.defaults()
    _, output = _lines(config)
    assert "safe mode" not in next(item for item in output if item.startswith("WARN search:"))
    assert "safe mode" not in next(item for item in output if item.startswith("PASS memory:"))

    config.set("app.safe_mode", True)
    _, safe = _lines(config)
    assert next(item for item in safe if item.startswith("SKIP search:")) == (
        "SKIP search: disabled (safe mode forces it off)"
    )
    assert next(item for item in safe if item.startswith("SKIP memory:")) == (
        "SKIP memory: disabled (safe mode forces it off)"
    )

    # A tool the file really disabled keeps the key in the reason: nothing forced it.
    plain = Config.defaults()
    plain.set("search.enabled", False)
    plain.set("memory.enabled", False)
    _, plain_output = _lines(plain)
    assert next(item for item in plain_output if item.startswith("SKIP search:")) == (
        "SKIP search: disabled in the config (search.enabled = false)"
    )
    assert next(item for item in plain_output if item.startswith("SKIP memory:")) == (
        "SKIP memory: disabled in the config (memory.enabled = false)"
    )


def test_the_mcp_line_names_safe_mode_only_when_it_is_the_reason() -> None:
    _, output = _lines(Config.defaults())
    line = next(line for line in output if line.startswith("SKIP mcp:"))
    assert "safe mode" not in line

    config = Config.defaults()
    config.set("app.safe_mode", True)
    _, safe = _lines(config)
    assert "safe mode forces it off" in next(line for line in safe if line.startswith("SKIP mcp:"))


# ------------------------------------------------ the live vision check (real frames)
class RecordingVisionProvider:
    """A provider that records the exact request the doctor built."""

    id = "recording"
    model = "recording-1"
    text_only = False

    def __init__(self, text: str = "Open the map and follow the quest marker.") -> None:
        self.text = text
        self.calls: list[dict] = []

    def complete(self, messages, images=None, tools=None, params=None):
        from coachhud.providers import Completion, Usage

        self.calls.append({"messages": [dict(m) for m in messages], "images": list(images or [])})
        return Completion(text=self.text, usage=Usage(120, 20), latency_ms=5, model="recording-1")


def _frame_file(tmp_path, name: str = "shot.png", colour=(12, 200, 40)):
    from PIL import Image

    path = tmp_path / name
    Image.new("RGB", (320, 180), colour).save(path)
    return path


def test_a_real_frame_goes_through_the_shipped_coach_prompt(tmp_path) -> None:
    from coachhud.doctor import _check_frames

    frame = _frame_file(tmp_path)
    provider = RecordingVisionProvider("Path of Exile 2, you are in the Clearfell.")

    results = _check_frames(provider, Config.defaults(), [frame], "path of exile")

    assert len(results) == 1
    assert results[0].status == doctor.PASS
    assert "320x180" in results[0].detail
    # The prompt is the product's own: the untrusted rules and the answer contract.
    system = provider.calls[0]["messages"][0]["content"]
    assert "UNTRUSTED" in system
    assert "not visible" in system
    assert provider.calls[0]["images"] and provider.calls[0]["images"][0][:2] == b"\xff\xd8"


def test_without_an_expectation_the_answer_is_shown_not_asserted(tmp_path) -> None:
    from coachhud.doctor import _check_frames

    provider = RecordingVisionProvider("Left, past the arch.")
    results = _check_frames(provider, Config.defaults(), [_frame_file(tmp_path)], "")

    assert results[0].status == doctor.WARN
    assert "Left, past the arch." in results[0].detail
    assert "nothing was asserted" in results[0].detail


def test_a_wrong_answer_fails_the_frame_check(tmp_path) -> None:
    from coachhud.doctor import _check_frames

    provider = RecordingVisionProvider("I cannot tell which game this is.")
    results = _check_frames(provider, Config.defaults(), [_frame_file(tmp_path)], "Path of Exile")

    assert results[0].status == doctor.FAIL
    assert "does not contain" in results[0].detail


def test_a_missing_frame_file_is_an_actionable_failure(tmp_path) -> None:
    from coachhud.doctor import _check_frames

    results = _check_frames(
        RecordingVisionProvider(), Config.defaults(), [tmp_path / "gone.png"], ""
    )

    assert results[0].status == doctor.FAIL
    assert "does not exist" in results[0].detail


def test_a_text_file_is_not_a_screenshot(tmp_path) -> None:
    from coachhud.doctor import _check_frames

    path = tmp_path / "notes.txt"
    path.write_text("not an image", encoding="utf-8")
    results = _check_frames(RecordingVisionProvider(), Config.defaults(), [path], "")

    assert results[0].status == doctor.FAIL
    assert "not an image" in results[0].detail


def test_an_attached_window_that_is_not_visible_is_not_a_pass() -> None:
    """A stored identity over zero matching windows is the ``target lost`` pause, not a PASS.

    The doctor used to print ``PASS windows: 0 attachable window(s); attached: class Foo``:
    green over nothing to capture. The loop is in its typed pause at that moment, so the
    line has to say so instead of claiming the coach is ready.
    """
    from coachhud.doctor import _check_windows

    config = Config.defaults()
    config.set("capture.backend", "fake")
    config.set("capture.target_class", "FakeGameWindow")
    attached = _check_windows(config)

    assert attached.status == doctor.PASS
    assert "attached: class FakeGameWindow" in attached.detail

    config.set("capture.target_class", "WindowThatIsNotOpen")
    lost = _check_windows(config)

    assert lost.status == doctor.WARN
    assert "attached: class WindowThatIsNotOpen" in lost.detail
    assert "target lost or minimised" in lost.detail
    assert "Capture page" in lost.detail


def test_an_empty_identity_still_reports_the_window_count_as_a_pass() -> None:
    """Nothing attached is a working state: the user simply has not picked a window yet."""
    from coachhud.doctor import _check_windows

    config = Config.defaults()
    config.set("capture.backend", "fake")
    result = _check_windows(config)

    assert result.status == doctor.PASS
    assert "attached" not in result.detail


def test_the_delivery_line_names_the_overlay_path_it_really_uses() -> None:
    """A frameless window is a promise; the doctor says so instead of implying anchoring."""
    from coachhud.delivery.transport import overlay_transport

    config = Config.defaults()
    config.set("delivery.channels", ["panel"])

    _, output = _lines(config)

    delivery = next(line for line in output if "channels:" in line)
    assert f"overlay: {overlay_transport()}" in delivery
