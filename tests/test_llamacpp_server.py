"""The server manager: argv, lock, readiness, restart, unload, reaping.

The process is a real one when it matters — ``tests/fixtures/fake_llama_server.py``
implements ``/health`` and ``/v1/models`` with the standard library — and a stand-in
object when the lifecycle is what is being asserted. No model, no GPU, no network.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from coachhud.config import Config
from coachhud.llamacpp.binary import BinaryError, BinaryManager
from coachhud.llamacpp.device import Device, DevicesReport
from coachhud.llamacpp.server import ServerError, ServerManager, ServerState
from coachhud.security import spawn

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "fixtures" / "fake_llama_server.py"
LINUX_X64 = DevicesReport(devices=(Device(index=0, name="gpu", total_mb=24576, free_mb=20000),))


class FakeProcess:
    """The smallest thing ``Popen`` looks like, so the lifecycle is testable."""

    _next_pid = 4242

    def __init__(self) -> None:
        FakeProcess._next_pid += 1
        self.pid = FakeProcess._next_pid
        self.returncode: int | None = None
        self.terminated = False
        self.stdout: list[str] = ["llama_model_loader: loaded\n"]
        self.argv: list[str] = []

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def kill(self) -> None:
        self.terminated = True
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode or 0


def external_config(tmp_path: Path, *, extra: list[str] | None = None) -> Config:
    """A configuration whose binary is a path that exists: spawning is faked anyway."""
    binary = tmp_path / "llama-server"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    config = Config.defaults()
    config.set("llamacpp.binary_mode", "external")
    config.set("llamacpp.binary_path", str(binary))
    config.set("llamacpp.startup_timeout_s", 10)
    if extra:
        config.set("llamacpp.extra_args", extra)
    config.require_valid()
    return config


def make_manager(tmp_path: Path, **kwargs: Any) -> ServerManager:
    config = kwargs.pop("config", None) or external_config(tmp_path)
    return ServerManager(config, root=tmp_path / "llamacpp", **kwargs)


def test_the_command_stays_on_loopback_with_an_ephemeral_key(tmp_path: Path) -> None:
    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    manager.choose_device = lambda: __import__(  # type: ignore[assignment]
        "coachhud.llamacpp.device", fromlist=["choose_device"]
    ).choose_device(LINUX_X64)
    argv = manager.command("/models/x.gguf")
    assert argv[1:3] == ["--host", "127.0.0.1"]
    assert "--api-key" in argv
    key = argv[argv.index("--api-key") + 1]
    assert len(key) >= 16
    assert argv[argv.index("-m") + 1] == "/models/x.gguf"
    # The GPU is a real one here, so the layers are offloaded; the device *name* needs the
    # binary's own listing, which this stub cannot produce, and is covered further down.
    assert argv[argv.index("-ngl") + 1] == "99"


def test_thinking_is_off_by_default_and_can_be_turned_on(tmp_path: Path) -> None:
    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    argv = manager.command()
    assert argv[argv.index("--reasoning") + 1] == "off"
    config = external_config(tmp_path)
    config.set("llamacpp.reasoning", "on")
    loud = ServerManager(config, root=tmp_path / "llamacpp", probe=lambda url, timeout: True)
    assert loud.command()[loud.command().index("--reasoning") + 1] == "on"


def test_an_unknown_reasoning_mode_falls_back_to_off(tmp_path: Path) -> None:
    # The configuration validates the value, but an old file or a hand edit can still carry
    # anything: a mode nobody recognises must not become an argv the server refuses.
    class Chatty:
        def get(self, path: str, default: Any = None) -> Any:
            return "chatty"

    manager = ServerManager(Chatty(), binary=BinaryManager(Chatty(), root=tmp_path))  # type: ignore[arg-type]
    assert manager.reasoning_mode() == "off"


def test_every_start_gets_a_new_key(tmp_path: Path) -> None:
    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    first = manager.command()[manager.command().index("--api-key") + 1]
    second = manager.command()[manager.command().index("--api-key") + 1]
    assert first != second


def test_the_ephemeral_key_never_looks_like_a_flag(tmp_path: Path) -> None:
    # A urlsafe token can start with "-", and "--api-key -W1I9…" makes the server's
    # argparse swallow the next token as a flag: the server never becomes ready.
    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    for _ in range(200):
        key = manager.command()[manager.command().index("--api-key") + 1]
        assert key[0].isalnum(), key
        assert key.replace("_", "").isalnum(), key


def test_start_reports_the_state_and_the_ring_buffer(tmp_path: Path) -> None:
    process = FakeProcess()

    def spawner(argv: list[str]) -> FakeProcess:
        process.argv = list(argv)
        return process

    manager = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=spawner, sleep=lambda seconds: None
    )
    state = manager.start()
    assert state.running is True
    assert state.ready is True
    assert state.base_url.startswith("http://127.0.0.1:")
    assert state.api_key and state.api_key not in "".join(manager.logs())
    assert process.argv[1:3] == ["--host", "127.0.0.1"]
    assert any("started:" in line for line in manager.logs())

    manager.stop()
    assert process.terminated is True
    assert manager.status().running is False
    assert not manager.lock_file.exists()


def test_a_second_manager_is_told_which_process_holds_the_lock(tmp_path: Path) -> None:
    manager = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=lambda argv: FakeProcess()
    )
    manager.start()
    other = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=lambda argv: FakeProcess()
    )
    # The lock names this process, which is alive: a real conflict, not a stale file.
    manager.lock_file.write_text(str(__import__("os").getpid()), encoding="utf-8")
    with pytest.raises(ServerError) as error:
        other.start()
    assert "another CoachHUD server" in str(error.value)
    manager.stop()


def test_a_stale_lock_is_cleaned_not_reported(tmp_path: Path) -> None:
    manager = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=lambda argv: FakeProcess()
    )
    manager.lock_file.parent.mkdir(parents=True, exist_ok=True)
    manager.lock_file.write_text("999999", encoding="utf-8")  # a pid that cannot exist
    assert manager.reap_orphan() is False
    assert not manager.lock_file.exists()
    manager.start()
    assert manager.state.running is True
    manager.stop()


def test_a_missing_binary_is_a_typed_error_and_no_lock_is_left(tmp_path: Path) -> None:
    config = Config.defaults()
    manager = make_manager(tmp_path, config=config, probe=lambda url, timeout: True)
    with pytest.raises(BinaryError):
        manager.start()
    assert not manager.lock_file.exists()


def test_a_process_that_exits_before_ready_is_reported(tmp_path: Path) -> None:
    process = FakeProcess()
    process.returncode = 3

    manager = make_manager(
        tmp_path,
        probe=lambda url, timeout: False,
        spawner=lambda argv: process,
        clock=_clock([0.0, 0.1, 0.2, 0.3, 100.0]),
        sleep=lambda seconds: None,
    )
    state = manager.start()
    assert state.running is True
    assert state.ready is False
    assert any("exited before it became ready" in line for line in manager.logs())
    status = manager.status()
    assert status.running is False
    assert "exited" in status.last_error


def test_ensure_running_restarts_with_a_cap(tmp_path: Path) -> None:
    processes: list[FakeProcess] = []

    def spawner(argv: list[str]) -> FakeProcess:
        process = FakeProcess()
        processes.append(process)
        return process

    manager = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=spawner, sleep=lambda seconds: None
    )
    manager.start()
    processes[0].returncode = 1  # it crashes on its own
    restarted = manager.ensure_running()
    assert restarted.running is True
    assert restarted.restarts == 1
    manager.stop()

    for _ in range(3):
        manager._state = ServerState(running=False, restarts=3, last_error="boom")
        with pytest.raises(ServerError) as error:
            manager.ensure_running()
        assert "not restarting it again" in str(error.value)


def test_idle_unload_stops_the_server(tmp_path: Path) -> None:
    now = {"value": 0.0}
    manager = make_manager(
        tmp_path,
        probe=lambda url, timeout: True,
        spawner=lambda argv: FakeProcess(),
        clock=lambda: now["value"],
        sleep=lambda seconds: None,
    )
    manager.start()
    manager.touch()
    now["value"] = 5.0
    assert manager.unload_if_idle(30) is False
    now["value"] = 31.0
    assert manager.unload_if_idle(30) is True
    assert manager.status().running is False
    assert any("unloading" in line for line in manager.logs())


def test_zero_idle_never_unloads(tmp_path: Path) -> None:
    manager = make_manager(
        tmp_path, probe=lambda url, timeout: True, spawner=lambda argv: FakeProcess()
    )
    manager.start()
    assert manager.unload_if_idle(0) is False
    manager.stop()


def test_the_device_choice_follows_the_configuration(tmp_path: Path) -> None:
    config = external_config(tmp_path)
    config.set("llamacpp.device_policy", "manual")
    config.set("llamacpp.device_index", 1)
    manager = ServerManager(config, root=tmp_path / "llamacpp")
    manager.__dict__["_report"] = LINUX_X64
    import coachhud.llamacpp.server as server_module

    original = server_module.enumerate_devices
    server_module.enumerate_devices = lambda: LINUX_X64
    try:
        two = DevicesReport(
            devices=(
                Device(index=0, name="a", total_mb=24576, free_mb=20000),
                Device(index=1, name="b", total_mb=12288, free_mb=11000),
            )
        )
        server_module.enumerate_devices = lambda: two
        choice = manager.choose_device()
    finally:
        server_module.enumerate_devices = original
    assert choice.indices == (1,)


# ------------------------------------------------------------- the real process
def real_manager(
    tmp_path: Path, *, extra: list[str] | None = None, timeout: int = 20
) -> ServerManager:
    """A manager whose spawner launches the stdlib fake instead of a real binary."""
    config = external_config(tmp_path, extra=extra)
    config.set("llamacpp.startup_timeout_s", timeout)
    config.set("llamacpp.port", 0)

    def spawner(argv: list[str]) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [sys.executable, str(FAKE), *argv[1:]],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

    return ServerManager(config, root=tmp_path / "llamacpp", spawner=spawner)


def test_the_fake_server_answers_health_and_is_reaped(tmp_path: Path) -> None:
    manager = real_manager(tmp_path)
    state = manager.start()
    try:
        assert state.ready is True, manager.logs()
        assert state.port > 0
        assert state.base_url == f"http://127.0.0.1:{state.port}/v1"
        assert any("listening on" in line for line in manager.logs())
    finally:
        manager.stop()
    assert manager.status().running is False
    assert not manager.lock_file.exists()


def test_a_loading_server_is_not_ready_immediately(tmp_path: Path) -> None:
    manager = real_manager(tmp_path, extra=["--slow", "3"])
    state = manager.start()
    try:
        # Three 503s first: the readiness wait has to survive them, then succeed.
        assert state.ready is True, manager.logs()
    finally:
        manager.stop()


def test_the_fake_server_can_fail_to_start(tmp_path: Path) -> None:
    manager = real_manager(tmp_path, extra=["--fail"], timeout=5)
    started = time.monotonic()
    state = manager.start()
    manager.stop()
    assert state.ready is False
    assert time.monotonic() - started < 15
    assert any("exited" in line for line in manager.logs())


def _clock(values: list[float]):
    """A deterministic clock: the readiness loop consumes one value per poll."""
    state = {"index": 0}

    def read() -> float:
        index = min(state["index"], len(values) - 1)
        state["index"] += 1
        return values[index]

    return read


# ------------------------------------------------------- the GPU is really used
#: What ``llama-server --list-devices`` printed on the machine this was found on: the
#: names are the binary's own, and they are what ``--device`` accepts.
LISTING = """Available devices:
  Vulkan0: NVIDIA GeForce RTX 3060 (12113 MiB, 11345 MiB free)
  Vulkan1: AMD Radeon RX 7800 XT (16368 MiB, 15408 MiB free)
"""


def gpu_manager(tmp_path: Path, *, listing: str = LISTING) -> ServerManager:
    """A manager whose binary "lists" fixed devices instead of spawning anything."""
    from coachhud.llamacpp.server import parse_devices

    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    manager.list_devices = lambda: parse_devices(listing)  # type: ignore[assignment]
    return manager


def test_the_device_is_pinned_with_the_name_the_binary_lists(tmp_path: Path) -> None:
    """``--device 0`` made the server print its usage and exit: it wants ``Vulkan0``."""
    from coachhud.llamacpp.device import Choice

    manager = gpu_manager(tmp_path)
    choice = Choice(
        devices=(Device(index=0, name="NVIDIA GeForce RTX 3060", total_mb=12288, free_mb=12113),),
        indices=(0,),
    )

    argv = manager.command("/models/x.gguf", choice=choice)

    assert argv[argv.index("--device") + 1] == "Vulkan0"


def test_the_layers_are_offloaded_so_the_gpu_does_the_work(tmp_path: Path) -> None:
    """Naming a device does not move the weights: ``-ngl`` is what does."""
    from coachhud.llamacpp.device import Choice
    from coachhud.llamacpp.models import ModelEntry

    manager = gpu_manager(tmp_path)
    choice = Choice(
        devices=(Device(index=0, name="NVIDIA GeForce RTX 3060", total_mb=1, free_mb=1),),
        indices=(0,),
    )

    argv = manager.command("/models/x.gguf", choice=choice)
    assert argv[argv.index("-ngl") + 1] == "99"

    quiet = manager.command(
        "/models/x.gguf", choice=choice, entry=ModelEntry(id="m", gpu_layers=12)
    )
    assert quiet[quiet.index("-ngl") + 1] == "12"
    assert quiet.count("-ngl") == 1


def test_a_cpu_only_choice_offloads_nothing(tmp_path: Path) -> None:
    from coachhud.llamacpp.device import Choice

    manager = gpu_manager(tmp_path)
    argv = manager.command("/models/x.gguf", choice=Choice(cpu_only=True))

    assert "--device" not in argv
    assert "-ngl" not in argv


def test_a_device_the_binary_does_not_list_leaves_the_flag_out(tmp_path: Path) -> None:
    """A wrong name is worse than no name: the server then takes its default card."""
    from coachhud.llamacpp.device import Choice

    manager = gpu_manager(tmp_path, listing="")
    choice = Choice(
        devices=(Device(index=7, name="Unknown Card", total_mb=1, free_mb=1),), indices=(7,)
    )

    argv = manager.command("/models/x.gguf", choice=choice)

    assert "--device" not in argv
    assert argv[argv.index("-ngl") + 1] == "99"


def test_the_listing_is_parsed_into_names_and_descriptions() -> None:
    from coachhud.llamacpp.server import ServerDevice, parse_devices

    devices = parse_devices(LISTING + "not a device line\n")

    assert [device.name for device in devices] == ["Vulkan0", "Vulkan1"]
    assert devices[0] == ServerDevice(name="Vulkan0", label="NVIDIA GeForce RTX 3060")


def test_two_gpus_get_both_names_and_the_split(tmp_path: Path) -> None:
    from coachhud.llamacpp.device import Choice

    manager = gpu_manager(tmp_path)
    choice = Choice(
        devices=(
            Device(index=0, name="NVIDIA GeForce RTX 3060", total_mb=12288, free_mb=12113),
            Device(index=1, name="AMD Radeon RX 7800 XT", total_mb=16368, free_mb=15408),
        ),
        indices=(0, 1),
        tensor_split=(0.45, 0.55),
    )

    argv = manager.command("/models/x.gguf", choice=choice)

    assert argv[argv.index("--device") + 1] == "Vulkan0,Vulkan1"
    assert argv[argv.index("--tensor-split") + 1] == "0.45,0.55"


# ------------------------------------------------------- the coexistence preset
def _single_gpu_choice() -> Any:
    from coachhud.llamacpp.device import choose_device

    return choose_device(LINUX_X64)


def _two_gpu_choice() -> Any:
    from coachhud.llamacpp.device import choose_device

    both = DevicesReport(
        devices=(
            Device(index=0, name="gpu", total_mb=24576, free_mb=20000, primary_display=True),
            Device(index=1, name="gpu", total_mb=24576, free_mb=24000),
        )
    )
    return choose_device(both)


def test_one_gpu_start_reduces_layers_and_context(tmp_path: Path) -> None:
    from coachhud.llamacpp.device import COEXISTENCE
    from coachhud.llamacpp.models import ModelEntry

    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    argv = manager.command(
        "/models/x.gguf",
        choice=_single_gpu_choice(),
        entry=ModelEntry(id="m", context=8192, gpu_layers=-1),
    )
    assert argv[argv.index("-c") + 1] == str(COEXISTENCE.context)
    assert argv[argv.index("-ngl") + 1] == str(COEXISTENCE.gpu_layers)
    # One -ngl, not two: the preset entry is the only one that speaks about layers.
    assert argv.count("-ngl") == 1
    # The per-entry --prio is capped to low alongside the OS-level nicing, so a high
    # priority chosen in the editor cannot raise the child above the preset.
    assert argv[argv.index("--prio") + 1] == "-1"


def test_two_gpus_get_no_preset_at_all(tmp_path: Path) -> None:
    from coachhud.llamacpp.models import ModelEntry

    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    argv = manager.command(
        "/models/x.gguf",
        choice=_two_gpu_choice(),
        entry=ModelEntry(id="m", context=8192, gpu_layers=-1),
    )
    assert argv[argv.index("-c") + 1] == "8192"
    assert argv[argv.index("-ngl") + 1] == "99"


def test_the_preset_can_be_switched_off_by_the_user(tmp_path: Path) -> None:
    from coachhud.llamacpp.models import ModelEntry

    config = external_config(tmp_path)
    config.set("llamacpp.coexistence", False)
    manager = ServerManager(config, root=tmp_path / "llamacpp", probe=lambda url, timeout: True)
    argv = manager.command(
        "/models/x.gguf",
        choice=_single_gpu_choice(),
        entry=ModelEntry(id="m", context=8192, gpu_layers=-1),
    )
    assert argv[argv.index("-c") + 1] == "8192"
    assert manager.coexistence(_single_gpu_choice()) is None


def test_a_single_gpu_start_asks_for_a_low_priority_child(tmp_path: Path) -> None:
    from unittest import mock

    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    # ``start`` chooses the device itself, so the choice is injected through the manager.
    manager.choose_device = _single_gpu_choice  # type: ignore[assignment]
    process = FakeProcess()
    with mock.patch.object(spawn, "start_server", return_value=process) as started:
        manager.start()
    assert started.call_args.kwargs.get("low_priority") is True


def test_two_gpus_start_the_server_at_normal_priority(tmp_path: Path) -> None:
    from unittest import mock

    manager = make_manager(tmp_path, probe=lambda url, timeout: True)
    manager.choose_device = _two_gpu_choice  # type: ignore[assignment]
    process = FakeProcess()
    with mock.patch.object(spawn, "start_server", return_value=process) as started:
        manager.start()
    assert started.call_args.kwargs.get("low_priority") is False
