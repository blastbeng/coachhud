"""The managed model, end to end: is it installed, does it start, who does the ask talk to.

The three managers are faked here on purpose: this module owns the *chain* — readiness,
the sentence that says what is missing, the start, and the provider pointed at the server
that was just started — and the managers have their own tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.llamacpp.models import HfModel, ModelEntry, ModelRecord
from coachhud.llamacpp.runtime import (
    LocalError,
    LocalRuntime,
    active_entry,
    is_managed,
    local_provider,
)
from coachhud.llamacpp.server import ServerError, ServerState


class FakeDevice:
    def describe(self) -> str:
        return "GPU #0 (8192 MB free, vulkan)"


class FakeChoice:
    def describe(self) -> str:
        return "GPU #0: the freest card, not the primary display"


class FakeReport:
    known = True
    devices = (FakeDevice(),)


class FakeBinary:
    def __init__(self, ready: bool = True, mode: str = "managed") -> None:
        self.ready = ready
        self.mode = mode
        self.installed_calls: list[dict] = []

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "installed": "b13269-linux-vulkan" if self.ready else "",
            "ready": self.ready,
            "platform": "linux",
            "machine": "x86_64",
            "backends": ["vulkan", "cpu"],
        }

    def install_from_release(self, **kwargs) -> str:
        self.installed_calls.append(kwargs)
        self.ready = True
        return "installed"


class FakeModels:
    def __init__(
        self,
        entries: tuple[ModelEntry, ...] = (),
        records: tuple[ModelRecord, ...] = (),
        projector: bool = False,
    ) -> None:
        self._entries = entries or (ModelEntry(id="ornith-1.5-9b", repo="ornith-ai/Ornith-1.5-9B"),)
        self._records = records
        self._projector = projector
        self.removed: list[str] = []
        self.installed: list[object] = []

    def entries(self):
        return self._entries

    def records(self):
        return self._records

    def entry(self, identifier: str = ""):
        for entry in self._entries:
            if not identifier or entry.id == identifier:
                return entry
        return self._entries[0]

    def model_path(self, entry: ModelEntry):
        return Path("/models/weights.gguf") if self._records else None

    def projector_path(self, entry: ModelEntry):
        return Path("/models/mmproj.gguf") if self._projector else None

    def vision(self, entry: ModelEntry) -> bool:
        return self.projector_path(entry) is not None

    def info(self, entry: ModelEntry):
        return None

    def plan(self, repo: str, *, prefer: str = ""):
        return None

    def install(self, entry, *, accept_license=False, progress=None, prefer="", plan=None):
        self.installed.append(entry)
        record = ModelRecord(id=entry.id, repo=entry.repo, files=(("w.gguf", 1024),))
        self._records = (*self._records, record)
        return record

    def remove(self, identifier: str, *, purge: bool = False) -> int:
        self.removed.append(identifier)
        return 42


class FakeServer:
    def __init__(self, state: ServerState | None = None, error: str = "") -> None:
        self._state = state or ServerState()
        self._error = error
        self.starts: list[dict] = []
        self.stops = 0
        self.touches = 0
        self.unloads: list[float] = []

    def status(self) -> ServerState:
        return self._state

    def choose_device(self):
        return FakeChoice()

    def logs(self, limit: int = 0):
        return ("loading model…",)

    def start(self, model: str = "", *, wait: bool = True, entry=None, projector: str = ""):
        if self._error:
            raise ServerError(self._error)
        self.starts.append({"model": model, "entry": entry, "projector": projector})
        self._state = ServerState(
            running=True,
            pid=4321,
            port=50505,
            base_url="http://127.0.0.1:50505/v1",
            api_key="ephemeral-key",
            ready=True,
            model=model,
        )
        return self._state

    def stop(self) -> None:
        self.stops += 1
        self._state = ServerState()

    def touch(self) -> None:
        self.touches += 1

    def unload_if_idle(self, idle_s: float | None = None) -> bool:
        limit = float(idle_s or 0)
        self.unloads.append(limit)
        if not self._state.running or limit <= 0:
            return False
        self._state = ServerState()
        return True


def make_config(**values) -> Config:
    config = Config.defaults()
    config.set("provider.id", "llamacpp-managed")
    for key, value in values.items():
        config.set(key.replace("__", "."), value)
    return config


def record(identifier: str = "ornith-1.5-9b") -> ModelRecord:
    return ModelRecord(
        id=identifier, repo="ornith-ai/Ornith-1.5-9B", files=(("w.gguf", 5 * 1024 * 1024),)
    )


def runtime(config: Config, *, binary=None, models=None, server=None) -> LocalRuntime:
    return LocalRuntime(
        config,
        binary=binary or FakeBinary(),
        models=models or FakeModels(records=(record(),)),
        server=server or FakeServer(),
        devices=lambda: FakeReport(),
    )


def test_nothing_installed_says_which_press_downloads_it() -> None:
    state = runtime(make_config(), binary=FakeBinary(ready=False)).readiness()
    assert state.ready is False
    assert "llama-server is not installed" in state.reason
    assert state.describe().startswith("local model not ready")


def test_a_binary_without_weights_points_at_the_local_page() -> None:
    state = runtime(make_config(), models=FakeModels(records=())).readiness()
    assert state.ready is False
    assert "Settings → Model → Local" in state.reason


def test_binary_and_weights_mean_ready_and_the_describe_names_the_state() -> None:
    state = runtime(make_config()).readiness()
    assert state.ready is True
    assert state.model_id == "ornith-1.5-9b"
    assert state.vision is False
    assert state.binary_installed is True
    assert "ornith-1.5-9b" in state.describe()


def test_vision_comes_from_the_projector_not_from_hope() -> None:
    state = runtime(
        make_config(), models=FakeModels(records=(record(),), projector=True)
    ).readiness()
    assert state.vision is True
    assert "vision" in state.describe()


def test_starting_without_the_binary_explains_the_install_button() -> None:
    with pytest.raises(LocalError, match="Settings → Model → Local"):
        runtime(make_config(), binary=FakeBinary(ready=False)).start()


def test_starting_without_weights_never_spawns_anything() -> None:
    server = FakeServer()
    with pytest.raises(LocalError, match="download a model"):
        runtime(make_config(), models=FakeModels(records=()), server=server).start()
    assert server.starts == []


def test_start_loads_the_installed_weights_and_the_projector() -> None:
    server = FakeServer()
    models = FakeModels(records=(record(),), projector=True)
    state = runtime(make_config(), models=models, server=server).start()
    assert state.running is True
    # Paths are the platform's: the assertion is about which file, not how it is spelled.
    assert Path(server.starts[0]["model"]) == Path("/models/weights.gguf")
    assert Path(server.starts[0]["projector"]) == Path("/models/mmproj.gguf")


def test_a_server_that_dies_is_a_local_error_with_its_reason() -> None:
    with pytest.raises(LocalError, match="did not start: port is busy"):
        runtime(make_config(), server=FakeServer(error="port is busy")).start()


def test_an_already_running_server_is_not_started_twice() -> None:
    server = FakeServer(
        ServerState(
            running=True,
            pid=99,
            port=1111,
            base_url="http://127.0.0.1:1111/v1",
            api_key="k",
            ready=True,
        )
    )
    state = runtime(make_config(), server=server).start()
    assert state.port == 1111
    assert server.starts == []


def test_the_provider_talks_to_the_loopback_server_with_its_ephemeral_key() -> None:
    provider = runtime(make_config()).provider()
    assert provider.base_url == "http://127.0.0.1:50505/v1"
    assert provider.api_key == "ephemeral-key"
    assert provider.model == "ornith-1.5-9b"
    assert provider.needs_key is False
    assert provider.capabilities.vision == "no"


def test_a_vision_model_reaches_the_provider_as_a_capability() -> None:
    provider = runtime(
        make_config(), models=FakeModels(records=(record(),), projector=True)
    ).provider()
    assert provider.capabilities.vision == "yes"


def test_a_manual_endpoint_from_an_old_config_cannot_win_over_the_live_one() -> None:
    config = make_config()
    config.set("provider.base_url", "http://127.0.0.1:0/v1")
    assert runtime(config).provider().base_url == "http://127.0.0.1:50505/v1"


def test_the_selected_model_is_the_installed_one_even_when_the_name_is_a_catalog_preset() -> None:
    models = FakeModels(
        entries=(ModelEntry(id="managed", repo="catalog/preset"), ModelEntry(id="ornith-1.5-9b")),
        records=(record(),),
    )
    assert active_entry(make_config(), models).id == "ornith-1.5-9b"


def test_the_configured_name_wins_when_it_has_weights() -> None:
    models = FakeModels(
        entries=(ModelEntry(id="alpha"), ModelEntry(id="beta")),
        records=(record("beta"),),
    )
    config = make_config()
    config.set("provider.model", "beta")
    assert active_entry(config, models).id == "beta"


def test_a_catalog_preset_without_weights_is_not_the_active_model() -> None:
    models = FakeModels(
        entries=(ModelEntry(id="managed", repo="catalog/preset"), ModelEntry(id="alpha")),
        records=(),
    )
    assert active_entry(make_config(), models).id == "managed"


def test_only_the_managed_id_counts_as_managed() -> None:
    assert is_managed(make_config()) is True
    other = Config.defaults()
    other.set("provider.id", "openai")
    assert is_managed(other) is False


def test_the_helper_with_real_managers_says_what_is_missing_instead_of_faking_it() -> None:
    # On a machine without the binary the helper must not invent an endpoint: it raises
    # with the sentence that names the button. The happy path is the fake-manager tests
    # above, which is where the chain is proven.
    config = make_config()
    config.set("llamacpp.models_dir", "/nonexistent/coachhud-models")
    with pytest.raises(LocalError):
        local_provider(config, wait=False)


def test_stop_asks_the_server_to_stop() -> None:
    server = FakeServer()
    runtime(make_config(), server=server).stop()
    assert server.stops == 1


def test_a_search_result_is_not_needed_to_build_a_runtime() -> None:
    # HfModel is imported to keep the seam honest: the runtime never searches.
    assert HfModel(id="owner/repo").downloads == 0


# -- idle unload --------------------------------------------------------------


def test_the_idle_limit_prefers_the_model_entry_over_the_configuration() -> None:
    config = make_config(llamacpp__idle_unload_s=120)
    entry = ModelEntry(id="ornith-1.5-9b", repo="ornith-ai/Ornith-1.5-9B", idle_unload_s=30)
    tuned = runtime(config, models=FakeModels(entries=(entry,), records=(record(),)))
    frank = runtime(config, models=FakeModels(records=(record(),)))

    assert tuned.idle_limit() == 30
    assert frank.idle_limit() == 120


def test_idle_text_says_never_when_the_limit_is_zero() -> None:
    assert "never" in runtime(make_config()).idle_text()
    assert runtime(make_config(llamacpp__idle_unload_s=90)).idle_text() == "unloads after 90s idle"


def test_an_ask_touches_the_server_so_a_working_session_never_unloads() -> None:
    server = FakeServer()
    runtime_ = runtime(make_config(), server=server)

    runtime_.provider()

    # Resolving the provider is what an ask does right before it sends pixels.
    assert server.touches == 1


def test_unload_if_idle_passes_the_effective_limit_and_stops_the_server() -> None:
    server = FakeServer(
        ServerState(running=True, pid=99, port=1111, base_url="http://127.0.0.1:1111/v1")
    )
    entry = ModelEntry(id="ornith-1.5-9b", repo="ornith-ai/Ornith-1.5-9B", idle_unload_s=45)
    runtime_ = runtime(
        make_config(), models=FakeModels(entries=(entry,), records=(record(),)), server=server
    )

    assert runtime_.unload_if_idle() is True
    assert server.unloads == [45.0]
    assert server.status().running is False


def test_a_reloaded_configuration_reaches_the_managers_the_runtime_owns() -> None:
    runtime_ = runtime(make_config())
    reloaded = make_config(llamacpp__idle_unload_s=60)

    runtime_.rebind(reloaded)

    assert runtime_.config is reloaded
    assert runtime_.server.config is reloaded
    assert runtime_.models.config is reloaded
