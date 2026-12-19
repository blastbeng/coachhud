"""The Local model page: the four things a user must be able to do without a CLI.

Install the engine, see the weights, download a model from HuggingFace with the licence
as an explicit tick, and switch provider to what was downloaded. Every manager is faked:
the page is the subject, and the downloads themselves are tested elsewhere.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.i18n import translator as make_translator
from coachhud.llamacpp.binary import Update
from coachhud.llamacpp.device import Device, DevicesReport
from coachhud.llamacpp.models import (
    HfFile,
    HfModel,
    ModelEntry,
    ModelRecord,
    ModelUpdate,
    RepoPlan,
    local_plan,
    parse_source,
    url_plan,
)
from coachhud.llamacpp.server import ServerState
from coachhud.ui.local_model_page import LocalModelPage, megabytes, slug_of


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


class FakeBinary:
    def __init__(
        self,
        ready: bool = False,
        mode: str = "managed",
        *,
        policy: str = "notify",
        offer: Update | None = None,
        previous: str = "",
    ) -> None:
        self.ready = ready
        self.mode = mode
        self.policy = policy
        self.offer = offer or Update(state="")
        self.previous = previous
        self.calls: list[dict] = []
        self.checks: list[dict] = []
        self.rollbacks = 0

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "installed": "b13269-linux-vulkan" if self.ready else "",
            "ready": self.ready,
            "platform": "linux",
            "machine": "x86_64",
            "backends": ["vulkan", "cpu"],
            "external": "/opt/llama-server",
            "previous": self.previous,
        }

    def update_policy(self) -> str:
        return self.policy

    def check_update(self, **kwargs) -> Update:
        self.checks.append(kwargs)
        return self.offer

    def rollback(self):
        self.rollbacks += 1
        self.ready = bool(self.previous)
        self.previous, installed = "", self.previous

        class Rolled:
            build_id = installed or "b13000-linux-vulkan"

            def describe(self) -> str:
                return f"{self.build_id} is current"

        return Rolled()

    def install_from_release(self, **kwargs):
        self.calls.append(kwargs)
        self.ready = True

        class Installed:
            def describe(self) -> str:
                return "b13269-linux-vulkan installed"

        return Installed()


class FakeModels:
    def __init__(self, records: tuple[ModelRecord, ...] = (), projector: bool = False) -> None:
        self._records = list(records)
        self._projector = projector
        self.installed: list[ModelEntry] = []
        self.removed: list[str] = []
        self.plans: list[str] = []
        #: Repositories the fake describes differently, so the policy has something to judge.
        self.text_only: set[str] = set()
        self.huge: set[str] = set()
        self.updates: dict[str, ModelUpdate] = {}
        self.checks = 0
        self.upgraded: list[str] = []
        self.previous: set[str] = set()
        self.discarded: list[str] = []
        self.saved: list[ModelEntry] = []
        self.shards: tuple[HfFile, ...] = ()

    def entries(self):
        return (ModelEntry(id="ornith-1.5-9b", repo="ornith-ai/Ornith-1.5-9B"),)

    def records(self):
        return tuple(self._records)

    def id_for_repo(self, repo: str) -> str:
        return slug_of(repo)

    def entry(self, identifier: str = ""):
        if identifier and self._records:
            for item in self._records:
                if item.id == identifier:
                    return ModelEntry(id=item.id, repo=item.repo)
        if self._records:
            return ModelEntry(id=self._records[0].id, repo=self._records[0].repo)
        return ModelEntry(id="ornith-1.5-9b", repo="ornith-ai/Ornith-1.5-9B")

    def model_path(self, entry):
        from pathlib import Path

        return Path("/models/w.gguf") if self._records else None

    def projector_path(self, entry):
        from pathlib import Path

        return Path("/models/mmproj.gguf") if self._projector else None

    def vision(self, entry) -> bool:
        return self._projector

    def info(self, entry):
        return None

    def plan(self, repo: str, *, prefer: str = ""):
        self.plans.append(repo)
        weights = 18 * 1024 if repo in self.huge else 4 * 1024
        shards = self.shards or (HfFile(path="w-Q4_K_M.gguf", size=weights * 1024 * 1024),)
        return RepoPlan(
            repo=repo,
            shards=shards,
            projector=None
            if repo in self.text_only
            else HfFile(path="mmproj-f16.gguf", size=600 * 1024 * 1024),
        )

    def plan_source(self, source: str, *, prefer: str = ""):
        parsed = parse_source(source)
        if parsed.kind == "repo":
            return self.plan(parsed.value, prefer=prefer)
        if parsed.kind == "path":
            return local_plan(parsed.value)
        return url_plan(parsed.value)

    def install(self, entry, *, accept_license=False, progress=None, prefer="", plan=None):
        assert accept_license is True
        self.installed.append(entry)
        added = ModelRecord(id=entry.id, repo=entry.repo, files=(("w.gguf", 1024),))
        self._records.append(added)
        if progress is not None:
            progress(50, 100)
            progress(100, 100)
        return added

    def remove(self, identifier: str, *, purge: bool = False) -> int:
        self.removed.append(identifier)
        self._records = [item for item in self._records if item.id != identifier]
        return 512

    def check_updates(self):
        self.checks += 1
        return tuple(self.updates.values())

    def check_update(self, identifier: str):
        return self.updates.get(
            identifier, ModelUpdate(id=identifier, state="current", installed="a" * 12)
        )

    def upgrade(self, identifier: str, *, accept_license=False, progress=None, cancel=None):
        assert accept_license is True
        self.upgraded.append(identifier)
        if progress is not None:
            progress(50, 100)
            progress(100, 100)
        self.previous.add(identifier)
        self.updates.pop(identifier, None)
        for index, item in enumerate(self._records):
            if item.id == identifier:
                self._records[index] = ModelRecord(
                    id=item.id,
                    repo=item.repo,
                    files=(("w.gguf", 6 * 2**20),),
                    digests=(("w.gguf", "b" * 64),),
                    revision="b" * 64,
                    projector=item.projector,
                    context=item.context,
                    quant=item.quant,
                )
                return self._records[index]
        return ModelRecord(
            id=identifier,
            repo="ornith-ai/Ornith-1.5-9B",
            files=(("w.gguf", 6 * 2**20),),
        )

    def has_previous(self, identifier: str) -> bool:
        return identifier in self.previous

    def previous_bytes(self, identifier: str) -> int:
        return 5 * 2**20 if identifier in self.previous else 0

    def discard_previous(self, identifier: str) -> int:
        self.discarded.append(identifier)
        if identifier not in self.previous:
            return 0
        self.previous.remove(identifier)
        return 5

    def save_entry(self, entry: ModelEntry) -> None:
        self.saved.append(entry)


class FakeServer:
    def __init__(self, state: ServerState | None = None) -> None:
        self._state = state or ServerState()
        self.starts: list[str] = []
        self.stops = 0

    def status(self) -> ServerState:
        return self._state

    def choose_device(self):
        class Choice:
            def describe(self) -> str:
                return "GPU #0"

        return Choice()

    def logs(self, limit: int = 0):
        return ("ggml_vulkan: found 1 device",)

    def start(self, model: str = "", *, wait: bool = True, entry=None, projector: str = ""):
        self.starts.append(model)
        self._state = ServerState(
            running=True, pid=1, port=9999, base_url="http://127.0.0.1:9999/v1", ready=True
        )
        return self._state

    def stop(self) -> None:
        self.stops += 1
        self._state = ServerState()


class FakeHf:
    def __init__(self, models: tuple[HfModel, ...] | None = None) -> None:
        self._models = models or (
            HfModel(id="Qwen/Qwen3-VL-8B-Instruct-GGUF", downloads=123456),
            HfModel(id="ornith-ai/Ornith-1.5-9B-GGUF", downloads=1000),
        )
        self.queries: list[str] = []

    def search(self, query: str, *, limit: int = 10):
        self.queries.append(query)
        return self._models


def devices(count: int = 2, vendor: str = "nvidia") -> DevicesReport:
    found = tuple(
        Device(
            index=index,
            name=f"GPU {index}",
            total_mb=12288,
            free_mb=12000,
            backend=vendor,
        )
        for index in range(count)
    )
    return DevicesReport(devices=found)


def make_page(
    tmp_path,
    *,
    records=(),
    projector=False,
    binary_ready=False,
    devices_count=2,
    ram_mb=32768,
    vendor="nvidia",
    policy="notify",
    offer=None,
    previous="",
    server=None,
):
    config = Config.defaults()
    config.set("llamacpp.models_dir", str(tmp_path / "models"))
    binary = FakeBinary(ready=binary_ready, policy=policy, offer=offer, previous=previous)
    models = FakeModels(records=records, projector=projector)
    server = server or FakeServer()
    page = LocalModelPage(
        config,
        translator=make_translator("en"),
        model_manager_factory=lambda: models,
        binary_manager_factory=lambda: binary,
        server_manager_factory=lambda: server,
        hf_client_factory=lambda: FakeHf(),
        devices_factory=lambda: devices(devices_count, vendor),
        ram_factory=lambda: ram_mb,
        confirm=lambda _title, _question: True,
    )
    return page, config, binary, models, server


def record(identifier: str = "ornith-1.5-9b") -> ModelRecord:
    return ModelRecord(
        id=identifier, repo="ornith-ai/Ornith-1.5-9B", files=(("w.gguf", 5 * 2**20),)
    )


def pump(ms: int = 3000, condition=None) -> None:
    """Deliver the queued signals a worker emits, until it has nothing more to say."""
    import time

    deadline = time.monotonic() + ms / 1000
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition is not None and condition():
            QApplication.processEvents()
            return
        time.sleep(0.002)


def wait(worker) -> None:
    assert worker is not None, "the action never started"
    worker.wait(5000)
    pump(500)


def search_and_inspect(page) -> None:
    """Search, then wait until the verdict of the automatic inspection is in."""
    wait(page.search())
    pump(3000, lambda: page._plan is not None)


def test_the_page_says_the_engine_is_missing_and_offers_the_download(app, tmp_path) -> None:
    page, _config, binary, _models, _server = make_page(tmp_path)
    assert "not installed" in page.binary_label.text()
    assert page.install_binary_button.isEnabled() is True
    worker = page.install_binary()
    wait(worker)
    # The cards decide the build: an NVIDIA machine downloads CUDA, not whatever the
    # configuration happens to say.
    assert binary.calls and binary.calls[0]["backend"] == "cuda"
    assert "b13269-linux-vulkan" in page.binary_label.text()
    assert page.install_binary_button.isEnabled() is False


def test_the_models_table_shows_what_is_on_disk_and_what_is_not(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path, records=(record(),))
    assert page.models_table.rowCount() == 1
    assert page.models_table.item(0, 0).text() == "ornith-1.5-9b"
    assert page.models_table.item(0, 4).text() == "installed"
    assert page.models_table.item(0, 3).text() == "text only"
    assert page.vision_note.isHidden() is False


def test_a_vision_model_hides_the_text_only_warning(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(
        tmp_path, records=(record(),), projector=True
    )
    assert page.models_table.item(0, 3).text() == "vision"
    assert page.vision_note.isHidden() is True


def test_searching_fills_the_results_and_inspects_the_first_one(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    page.query.setText("qwen3 vl")
    search_and_inspect(page)
    assert models.plans[0] == "Qwen/Qwen3-VL-8B-Instruct-GGUF"
    assert page.results.rowCount() == 2
    assert page.verdict.isHidden() is False
    assert "sees the screen" in page.verdict_state.text()
    detail = page.verdict_detail.text()
    assert "4.6 GB" in detail  # 4 GB of weights plus the 600 MB projector
    assert "mmproj-f16.gguf" in detail


def test_every_result_row_says_its_verdict_and_the_numbers_behind_it(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path)
    page.query.setText("qwen3 vl")
    wait(page.search())
    assert page.results.rowCount() == 2
    assert page.results.item(0, 2).text() == "fits"
    assert "MB at 8192 ctx" in page.results.item(0, 3).text()
    assert page.results.item(0, 1).text() == "123,456"


def test_a_text_only_repository_is_listed_with_its_reason_and_no_switch(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    models.text_only.add("ornith-ai/Ornith-1.5-9B-GGUF")
    page.query.setText("qwen3 vl")
    wait(page.search())
    # Listed read-only with the reason: there is no hatch for a model that cannot see,
    # because vision is required in this product.
    assert page.results.rowCount() == 2
    assert page.results.item(1, 2).text() == "text only"
    assert "no mmproj" in page.results.item(1, 3).text()
    assert not hasattr(page, "show_text_only")
    assert "2 listed · 0 hidden" in page.search_status.text()


def test_a_model_that_does_not_fit_is_hidden_until_the_switch_is_ticked(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    models.huge.add("ornith-ai/Ornith-1.5-9B-GGUF")
    page.query.setText("qwen3 vl")
    wait(page.search())
    assert page.results.rowCount() == 1
    QTest.mouseClick(page.show_oversized, Qt.MouseButton.LeftButton)
    assert page.results.rowCount() == 2
    assert page.results.item(1, 2).text() == "does not fit"
    assert "VRAM" in page.results.item(1, 3).text()


def test_the_verdict_card_compares_the_estimate_with_the_budget(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path)
    page.query.setText("qwen3 vl")
    search_and_inspect(page)
    assert "5.8 GB" in page.verdict_fit.text()  # the estimate, buffers and KV included
    assert "9.7 GB" in page.verdict_fit.text()  # 12000 MB free minus the 2048 MB headroom


def test_a_cpu_only_machine_judges_against_the_ram_and_says_it_is_slow(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path, devices_count=0, ram_mb=16384)
    page.query.setText("qwen3 vl")
    wait(page.search())
    assert page.results.rowCount() == 2  # 16 GB of RAM minus the reserve still fits 5.8 GB
    assert page.search_hint.isHidden() is False
    assert "slow" in page.search_hint.text()
    search_and_inspect(page)
    assert "RAM" in page.verdict_fit.text()


def test_an_unknown_ram_budget_is_declared_instead_of_guessed(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path, devices_count=0, ram_mb=0)
    page.query.setText("qwen3 vl")
    search_and_inspect(page)
    assert page.results.rowCount() == 2
    assert "does not report how much memory" in page.verdict_fit.text()


def test_a_text_only_repository_cannot_be_downloaded_even_with_the_licence_tick(
    app, tmp_path
) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    models.text_only.add("Qwen/Qwen3-VL-8B-Instruct-GGUF")
    page.query.setText("qwen3 vl")
    search_and_inspect(page)
    assert "text only" in page.verdict_state.text()
    page.license.setChecked(True)
    assert page.download_button.isEnabled() is False
    assert page.download() is None
    assert models.installed == []


def inspect_source_text(page, text: str) -> None:
    """Type a source and wait for the worker that judges it."""
    page.source.setText(text)
    worker = page.inspect_source()
    wait(worker)
    pump(3000, lambda: page._plan is not None)


def test_a_repository_typed_by_hand_is_planned_and_installed(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    inspect_source_text(page, "Qwen/Qwen3-VL-8B-Instruct-GGUF")
    assert models.plans[-1] == "Qwen/Qwen3-VL-8B-Instruct-GGUF"
    assert "sees the screen" in page.verdict_state.text()
    page.license.setChecked(True)
    assert page.download_button.isEnabled() is True
    wait(page.download())
    assert [entry.id for entry in models.installed] == ["qwen3-vl-8b-instruct"]
    assert models.installed[0].repo == "Qwen/Qwen3-VL-8B-Instruct-GGUF"


def test_a_hugging_face_link_resolves_to_its_repository(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    inspect_source_text(page, "https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF/tree/main")
    assert models.plans[-1] == "Qwen/Qwen3-VL-8B-Instruct-GGUF"
    assert page.verdict_title.text() == "Qwen/Qwen3-VL-8B-Instruct-GGUF"


def test_a_local_gguf_file_binds_the_projector_beside_it(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    folder = tmp_path / "owned"
    folder.mkdir()
    weights = folder / "model-Q4_K_M.gguf"
    projector = folder / "mmproj-f16.gguf"
    weights.write_bytes(b"w" * (4 * 1024 * 1024))
    projector.write_bytes(b"p" * (512 * 1024))
    inspect_source_text(page, str(weights))
    assert "sees the screen" in page.verdict_state.text()
    assert projector.name in page.verdict_detail.text()
    page.license.setChecked(True)
    wait(page.download())
    assert models.installed[0].id == "model-q4_k_m"
    assert models.installed[0].path == str(weights)
    assert models.installed[0].mmproj == str(projector)


def test_a_local_file_without_a_projector_stays_read_only(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    weights = tmp_path / "lonely-Q4_K_M.gguf"
    weights.write_bytes(b"w" * 1024)
    inspect_source_text(page, str(weights))
    assert "text only" in page.verdict_state.text()
    assert "no mmproj next to the file" in page.verdict_reason.text()
    page.license.setChecked(True)
    assert page.download_button.isEnabled() is False
    assert page.download() is None
    assert models.installed == []


def test_a_direct_url_is_inspected_and_a_text_only_url_cannot_be_downloaded(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    inspect_source_text(page, "https://example.com/models/tiny-Q4_K_M.gguf")
    assert page.verdict_title.text() == "https://example.com/models/tiny-Q4_K_M.gguf"
    assert "text only" in page.verdict_state.text()
    page.license.setChecked(True)
    assert page.download_button.isEnabled() is False
    assert page.download() is None
    assert models.installed == []


def test_a_source_that_is_not_a_repository_url_or_path_says_so(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path)
    page.source.setText("not a source")
    worker = page.inspect_source()
    wait(worker)
    pump(1000, lambda: "owner/name" in page.search_status.text())
    assert "owner/name" in page.search_status.text()


def test_an_empty_source_asks_for_one_before_inspecting(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path)
    page.source.setText("")
    assert page.inspect_source() is None
    assert page.search_status.text() == "Paste a repository, a URL or a .gguf path first"


def test_the_download_button_needs_the_licence_tick(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    page.query.setText("qwen")
    search_and_inspect(page)
    assert page.download_button.isEnabled() is False
    assert page.download() is None  # no consent, no download
    page.license.setChecked(True)
    assert page.download_button.isEnabled() is True
    wait(page.download())
    assert [entry.id for entry in models.installed] == ["qwen3-vl-8b-instruct"]


def test_a_download_switches_the_provider_to_the_new_model(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path)
    page.query.setText("qwen")
    search_and_inspect(page)
    page.license.setChecked(True)
    wait(page.download())
    assert config.get("provider.id") == "llamacpp-managed"
    assert config.get("provider.model") == "qwen3-vl-8b-instruct"
    assert config.get("provider.api_key") == ""


def test_use_selected_points_the_app_at_the_row(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path, records=(record(),))
    page.models_table.selectRow(0)
    assert page.use_selected() is True
    assert config.get("provider.model") == "ornith-1.5-9b"
    assert config.get("provider.base_url") == ""


def test_removing_asks_first_and_then_frees_the_space(app, tmp_path) -> None:
    page, config, _binary, models, _server = make_page(tmp_path, records=(record(),))
    config.set("provider.model", "ornith-1.5-9b")
    page.models_table.selectRow(0)
    assert page.remove_selected() is True
    assert models.removed == ["ornith-1.5-9b"]
    assert config.get("provider.model") == ""
    assert "512" in page.search_status.text()


def test_a_refused_confirmation_deletes_nothing(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path, records=(record(),))
    page._confirm = lambda _title, _question: False
    page.models_table.selectRow(0)
    assert page.remove_selected() is False
    assert models.removed == []


def test_the_device_choice_is_written_to_the_configuration(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path)
    index = page.policy.findData("manual")
    page.policy.setCurrentIndex(index)
    page.device_index.setValue(1)
    page.headroom.setValue(4096)
    assert config.get("llamacpp.device_policy") == "manual"
    assert config.get("llamacpp.device_index") == 1
    assert config.get("llamacpp.vram_headroom_mb") == 4096
    assert page.device_index.isEnabled() is True


def test_auto_mode_ignores_the_index(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path)
    page.policy.setCurrentIndex(page.policy.findData("manual"))
    page.device_index.setValue(1)
    page.policy.setCurrentIndex(page.policy.findData("auto"))
    assert config.get("llamacpp.device_index") == -1


def test_one_gpu_is_mentioned_once_and_never_blocks(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path, devices_count=1)
    assert page.coexistence_note.isHidden() is False
    assert "frame drops" in page.coexistence_note.text()
    assert page.start_button.isEnabled() is True


def test_the_single_gpu_notice_is_dismissed_until_the_user_asks_for_it_again(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path, devices_count=1)
    assert page.coexistence_dismiss_button.isHidden() is False
    assert page.coexistence_restore_button.isHidden() is True

    QTest.mouseClick(page.coexistence_dismiss_button, Qt.MouseButton.LeftButton)

    assert config.get("llamacpp.coexistence_notice") is False
    assert page.coexistence_note.isHidden() is True
    assert page.coexistence_dismiss_button.isHidden() is True
    assert page.coexistence_restore_button.isHidden() is False

    page.refresh()
    assert page.coexistence_note.isHidden() is True

    QTest.mouseClick(page.coexistence_restore_button, Qt.MouseButton.LeftButton)

    assert config.get("llamacpp.coexistence_notice") is True
    assert page.coexistence_note.isHidden() is False
    assert page.coexistence_dismiss_button.isHidden() is False
    assert page.coexistence_restore_button.isHidden() is True

    other, _config2, _b, _m, _s = make_page(tmp_path, devices_count=2)
    assert other.coexistence_note.isHidden() is True
    assert other.coexistence_restore_button.isHidden() is True


def test_starting_and_stopping_the_server_shows_the_state(app, tmp_path) -> None:
    page, _config, _binary, _models, server = make_page(tmp_path, records=(record(),))
    wait(page.start_server())
    from pathlib import Path

    assert [Path(item) for item in server.starts] == [Path("/models/w.gguf")]
    assert page.stop_button.isEnabled() is True
    assert "9999" in page.server_state.text()
    page.stop_server()
    assert server.stops == 1
    assert page.start_button.isEnabled() is True


def test_the_page_reports_a_failed_download_as_a_sentence(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    page.query.setText("qwen")
    search_and_inspect(page)
    page.license.setChecked(True)

    def boom(*_args, **_kwargs):
        raise OSError("the disk is full")

    models.install = boom
    wait(page.download())
    assert "the disk is full" in page.search_status.text()


def test_an_external_binary_hides_the_download_button(app, tmp_path) -> None:
    page, _config, binary, _models, _server = make_page(tmp_path)
    binary.mode = "external"
    bin_status = binary.status
    binary.status = lambda: {**bin_status(), "mode": "external", "ready": True}
    page.refresh()
    assert page.install_binary_button.isHidden() is True
    assert "/opt/llama-server" in page.binary_label.text()


def test_the_provider_page_shows_no_key_and_no_endpoint_for_the_bundled_model(
    app, tmp_path
) -> None:
    from coachhud.ui.provider_settings import ProviderSettings

    config = Config.defaults()
    config.set("provider.id", "llamacpp-managed")
    page = ProviderSettings(config, translator=make_translator("en"))
    assert page.local_box.isHidden() is False
    assert page.key_row.isHidden() is True
    assert page.endpoint_row.isHidden() is True
    assert page.problems() == []
    assert page.test_button.isEnabled() is True


def test_switching_to_a_cloud_provider_asks_for_the_key_again(app, tmp_path) -> None:
    from coachhud.ui.provider_settings import ProviderSettings

    config = Config.defaults()
    config.set("provider.id", "llamacpp-managed")
    page = ProviderSettings(config, translator=make_translator("en"))
    page.picker.select("openai")
    assert page.local_box.isHidden() is True
    assert page.key_row.isHidden() is False
    assert page.endpoint_row.isHidden() is False


def test_the_bundled_provider_is_saved_without_clearing_the_chosen_model(app, tmp_path) -> None:
    from coachhud.ui.provider_settings import ProviderSettings

    config = Config.defaults()
    config.set("provider.id", "llamacpp-managed")
    config.set("provider.model", "qwen3-vl-8b-instruct")
    page = ProviderSettings(config, translator=make_translator("en"))
    saved = page.apply_to_config(Config.from_dict(config.effective().to_dict()))
    assert saved.get("provider.model") == "qwen3-vl-8b-instruct"
    assert saved.get("provider.api_key") == ""


def test_the_local_page_is_a_settings_section(app, tmp_path) -> None:
    from coachhud.config import load
    from coachhud.ui.main_window import MainWindow
    from coachhud.ui.settings_dialog import SECTION_KEYS

    window = MainWindow(
        load(tmp_path / "config.toml"), window_state=lambda: None, trigger_threaded=False
    )
    assert "local_model" in SECTION_KEYS
    assert window.tab_titles()[SECTION_KEYS.index("local_model")] == "Local model"
    assert window.settings_dialog.open_section("local_model") is True
    assert window.settings_dialog.current_page() is window.local_model_page


def test_the_provider_card_opens_the_local_screen(app, tmp_path) -> None:
    from coachhud.config import load
    from coachhud.ui.main_window import MainWindow

    window = MainWindow(
        load(tmp_path / "config.toml"), window_state=lambda: None, trigger_threaded=False
    )
    window.provider_settings.open_local.emit()
    assert window.settings_dialog.current_key() == "local_model"


def test_the_managed_provider_is_resolved_per_ask_not_cached(app, tmp_path) -> None:
    from coachhud.config import load
    from coachhud.ui.main_window import MainWindow

    window = MainWindow(
        load(tmp_path / "config.toml"), window_state=lambda: None, trigger_threaded=False
    )
    window.config.set("provider.id", "llamacpp-managed")
    factory = window._provider_factory()
    assert callable(factory)
    window.config.set("provider.id", "openai")
    assert window._provider_factory() is None


def test_sizes_read_as_a_person_writes_them() -> None:
    assert megabytes(512) == "512 MB"
    assert megabytes(4096) == "4.0 GB"


def test_a_repository_becomes_a_readable_entry_id() -> None:
    assert slug_of("Qwen/Qwen3-VL-8B-Instruct-GGUF") == "qwen3-vl-8b-instruct"
    assert slug_of("owner/some model") == "some-model"


# ------------------------------------------------------- which build the cards run
def backends(page) -> list[str]:
    return [page.backend.itemData(index) for index in range(page.backend.count())]


def test_an_nvidia_machine_downloads_cuda_and_can_still_pick_vulkan(app, tmp_path) -> None:
    """The option the product promises: CUDA by default on NVIDIA, Vulkan one click away."""
    page, config, _binary, _models, _server = make_page(tmp_path)

    assert backends(page) == ["auto", "cuda", "vulkan"]
    assert page.backend.currentData() == "auto"
    assert "CUDA" in page.backend.itemText(1)
    assert "cuda" in page.backend_note.text()

    page.backend.setCurrentIndex(page.backend.findData("vulkan"))

    assert config.get("llamacpp.backend") == "vulkan"
    assert "vulkan" in page.backend_note.text()


def test_an_amd_machine_never_offers_cuda(app, tmp_path) -> None:
    """CUDA cannot run an AMD card: offering it would be a download that ends in no device."""
    page, _config, _binary, _models, _server = make_page(tmp_path, vendor="amd")

    assert backends(page) == ["auto", "vulkan"]
    assert page.backend_note.text() != ""


def test_a_machine_with_no_gpu_offers_the_cpu_build(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(tmp_path, devices_count=0)

    assert backends(page) == ["auto", "cpu"]
    assert "cpu" in page.backend_note.text()


def test_a_hand_written_cuda_on_an_amd_machine_stays_visible_and_is_explained(
    app, tmp_path
) -> None:
    """The picker must not silently rewrite a configuration: it says why it is not used."""
    page, config, binary, _models, _server = make_page(tmp_path, vendor="amd")
    config.set("llamacpp.backend", "cuda")

    page.refresh()

    assert "cuda" in backends(page)
    assert page.backend.currentData() == "cuda"
    assert "cannot run" in page.backend_note.text()

    wait(page.install_binary())
    assert binary.calls[-1]["backend"] == "vulkan"


def test_the_download_button_uses_the_resolved_build(app, tmp_path) -> None:
    page, config, binary, _models, _server = make_page(tmp_path)
    config.set("llamacpp.backend", "auto")

    wait(page.install_binary())

    assert page.resolved_backend()[0] == "cuda"
    assert binary.calls[-1]["backend"] == "cuda"


def test_the_coexistence_preset_is_offered_only_with_one_gpu(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    page, config, _binary, _models, _server = make_page(tmp_path, devices_count=1)
    assert page.coexistence_box.isHidden() is False
    assert page.coexistence_box.isChecked() is True
    assert "300" in page.coexistence_note.text(), page.coexistence_note.text()

    QTest.mouseClick(page.coexistence_box, Qt.MouseButton.LeftButton)
    assert page.coexistence_box.isChecked() is False
    assert config.get("llamacpp.coexistence") is False

    other, _config2, _b, _m, _s = make_page(tmp_path, devices_count=2)
    assert other.coexistence_box.isHidden() is True


# ------------------------------------------- the update check and one-click rollback


def offer_due(size: int = 50 * 2**20) -> Update:
    """The offer a check returns when the published build is newer than this one."""
    return Update(
        state="available",
        installed="b13000-linux-vulkan",
        offered="b13269-linux-vulkan",
        tag="b13269",
        size=size,
    )


def test_the_check_states_the_offer_and_only_then_offers_the_update(app, tmp_path) -> None:
    """Notify never downloads on its own: one sentence and one button the user presses."""
    page, _config, binary, _models, _server = make_page(
        tmp_path, binary_ready=True, offer=offer_due()
    )
    assert page.update_binary_button.isHidden() is True

    wait(page.check_binary_update())

    assert binary.checks, "the check never reached the release feed"
    assert page.offer.due is True
    note = page.update_binary_note.text()
    assert "b13269-linux-vulkan" in note and "50 MB" in note
    assert page.update_binary_button.isHidden() is False
    assert page.update_binary_button.isEnabled() is True
    # Notify stopped at the sentence: nothing was downloaded behind the user's back.
    assert binary.calls == []


def test_the_check_button_is_disabled_when_the_policy_is_off_and_says_why(app, tmp_path) -> None:
    """``off`` is the user saying "do not ask", so the control says it in one sentence."""
    page, _config, binary, _models, _server = make_page(tmp_path, binary_ready=True, policy="off")

    assert page.check_binary_button.isHidden() is False
    assert page.check_binary_button.isEnabled() is False
    assert page.update_binary_note.isHidden() is False
    assert "llamacpp.binary_update" in page.update_binary_note.text()
    assert binary.checks == []


def test_auto_updates_by_itself_only_while_no_model_is_running(app, tmp_path) -> None:
    page, _config, binary, _models, _server = make_page(
        tmp_path, binary_ready=True, policy="auto", offer=offer_due()
    )

    wait(page.check_binary_update())
    pump(3000, lambda: bool(binary.calls))

    assert binary.calls, "auto did not install the due build"
    # The cards decide the build here too: an NVIDIA machine takes CUDA.
    assert binary.calls[-1]["backend"] == "cuda"


def test_auto_waits_with_the_sentence_that_names_the_running_model(app, tmp_path) -> None:
    """An update never replaces the executable a live server has open."""
    from coachhud.llamacpp.server import ServerState

    running = FakeServer(ServerState(running=True, pid=7, port=9999))
    page, _config, binary, _models, _server = make_page(
        tmp_path, binary_ready=True, policy="auto", offer=offer_due(), server=running
    )

    wait(page.check_binary_update())
    assert binary.calls == []
    assert page.update_binary_button.isHidden() is False
    assert "running" in page.update_binary_note.text()


def test_rollback_is_one_click_and_says_which_build_is_current_again(app, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    page, _config, binary, _models, _server = make_page(
        tmp_path, binary_ready=True, previous="b13000-linux-vulkan"
    )
    assert page.rollback_binary_button.isHidden() is False

    QTest.mouseClick(page.rollback_binary_button, Qt.MouseButton.LeftButton)

    assert binary.rollbacks == 1
    assert "b13000-linux-vulkan" in page.binary_note.text()
    # The previous build is gone from the disk, so the button goes with it.
    assert page.rollback_binary_button.isHidden() is True


def test_a_check_that_cannot_reach_the_feed_is_a_sentence_not_a_crash(app, tmp_path) -> None:
    page, _config, _binary, _models, _server = make_page(
        tmp_path,
        binary_ready=True,
        offer=Update(state="error", reason="no route to host"),
    )

    wait(page.check_binary_update())

    assert page.update_binary_note.isHidden() is False
    assert "no route to host" in page.update_binary_note.text()
    assert page.update_binary_button.isHidden() is True


def model_update(identifier: str = "ornith-1.5-9b") -> ModelUpdate:
    return ModelUpdate(
        id=identifier,
        state="available",
        installed="a" * 12,
        offered="b" * 12,
        size=50 * 2**20,
        files=("w.gguf", "mmproj-f16.gguf"),
    )


def test_checking_a_model_update_states_the_offer_and_marks_the_row(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(
        tmp_path, records=(record(),), projector=True
    )
    models.updates["ornith-1.5-9b"] = model_update()

    page.models_table.selectRow(0)
    QTest.mouseClick(page.check_updates_button, Qt.MouseButton.LeftButton)
    pump(3000, lambda: bool(page._model_updates))

    assert models.checks == 1
    assert "50 MB" in page.model_update_note.text()
    row_state = page.models_table.item(0, 4).text()
    assert "update available" in row_state
    assert page.update_model_button.isEnabled() is True
    assert "Update available" in page.model_update_note.text()


def test_updating_a_model_switches_it_and_keeps_the_old_weights_for_cleanup(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(
        tmp_path, records=(record(),), projector=True
    )
    models.updates["ornith-1.5-9b"] = model_update()
    page.models_table.selectRow(0)
    QTest.mouseClick(page.check_updates_button, Qt.MouseButton.LeftButton)
    pump(3000, lambda: bool(page._model_updates))

    QTest.mouseClick(page.update_model_button, Qt.MouseButton.LeftButton)
    # Wait on the rendered end state, not on the fake's bookkeeping: ``upgraded`` is filled by
    # the worker thread, the note and the button by the callbacks that run after it on the UI
    # thread, so a predicate on the first one loses the race whenever the runner is slow.
    pump(
        3000,
        lambda: (
            "updated to the new build" in page.model_update_note.text()
            and page.remove_previous_button.isEnabled()
        ),
    )

    assert models.upgraded == ["ornith-1.5-9b"]
    assert "updated to the new build" in page.model_update_note.text()
    assert page.remove_previous_button.isEnabled() is True

    page.models_table.selectRow(0)
    QTest.mouseClick(page.remove_previous_button, Qt.MouseButton.LeftButton)

    assert models.discarded == ["ornith-1.5-9b"]
    assert "5 MB freed" in page.model_update_note.text()
    assert page.remove_previous_button.isEnabled() is False


def test_updating_a_model_is_refused_while_the_server_is_running(app, tmp_path) -> None:
    from coachhud.llamacpp.server import ServerState

    running = FakeServer(ServerState(running=True, pid=7, port=9999))
    page, _config, _binary, models, _server = make_page(
        tmp_path, records=(record(),), projector=True, server=running
    )
    models.updates["ornith-1.5-9b"] = model_update()
    page.models_table.selectRow(0)
    QTest.mouseClick(page.check_updates_button, Qt.MouseButton.LeftButton)
    pump(3000, lambda: bool(page._model_updates))

    QTest.mouseClick(page.update_model_button, Qt.MouseButton.LeftButton)

    assert models.upgraded == []
    assert "Stop the server first" in page.model_update_note.text()


def test_a_current_model_says_so_instead_of_offering_a_download(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(
        tmp_path, records=(record(),), projector=True
    )
    models.updates["ornith-1.5-9b"] = ModelUpdate(
        id="ornith-1.5-9b", state="current", installed="a" * 12, offered="a" * 12
    )
    page.models_table.selectRow(0)
    QTest.mouseClick(page.check_updates_button, Qt.MouseButton.LeftButton)
    pump(3000, lambda: bool(page._model_updates))

    assert "is current" in page.model_update_note.text()
    assert "update available" not in page.models_table.item(0, 4).text()


def test_the_runtime_rows_are_editable_and_live_in_the_configuration(app, tmp_path) -> None:
    """The port and the extra arguments used to have no control at all."""
    page, config, _binary, _models, _server = make_page(tmp_path)

    page.runtime_form.widgets["port"].setValue(8123)
    page.runtime_form.widgets["extra_args"].setText("--flash-attn, --parallel 2")
    page.runtime_form.widgets["reasoning"].setCurrentIndex(
        page.runtime_form.widgets["reasoning"].findData("on")
    )

    assert config.get("llamacpp.port") == 8123
    assert config.get("llamacpp.extra_args") == ["--flash-attn", "--parallel 2"]
    assert config.get("llamacpp.reasoning") == "on"


def test_an_external_binary_is_configured_from_the_window(app, tmp_path) -> None:
    """``llamacpp.binary_mode`` and ``binary_path`` were files-only settings."""
    page, config, _binary, _models, _server = make_page(tmp_path)

    page.binary_form.choose("binary_mode", "external")
    page.binary_form.widgets["binary_path"].setText("/usr/local/bin/llama-server")

    assert config.get("llamacpp.binary_mode") == "external"
    assert config.get("llamacpp.binary_path") == "/usr/local/bin/llama-server"


def test_the_runtime_rows_travel_with_a_save(app, tmp_path) -> None:
    """Save collects every page: the rows typed here have to reach the tree it writes."""
    page, _config, _binary, _models, _server = make_page(tmp_path)
    page.runtime_form.widgets["startup_timeout_s"].setValue(90)

    target = Config.defaults()
    page.apply_to_config(target)

    assert target.get("llamacpp.startup_timeout_s") == 90


def test_a_reloaded_configuration_shows_the_runtime_rows(app, tmp_path) -> None:
    """Opening the page again shows what the file says, not the factory defaults."""
    page, config, _binary, _models, _server = make_page(tmp_path)
    config.set("llamacpp.port", 8787)
    config.set("llamacpp.binary_mode", "external")

    page.load_from_config()

    assert page.runtime_form.widgets["port"].value() == 8787
    assert page.binary_form.widgets["binary_mode"].currentData() == "external"


def test_per_model_settings_edit_the_selected_entry_and_save(app, tmp_path) -> None:
    """Every launch parameter of ModelEntry is reachable from the Local model page."""
    page, _config, _binary, models, _server = make_page(tmp_path, records=(record(),))
    assert page.entry_model.text() == "Settings for ornith-1.5-9b"
    assert page.save_entry_button.isEnabled() is True

    page.entry_quant.setText("Q5_K_M")
    page.entry_mmproj.setText("mmproj-f16.gguf")
    page.entry_chat_template.setText("{{ messages }}")
    page.entry_context.setValue(16384)
    page.entry_gpu_layers.setValue(20)
    page.entry_threads.setValue(8)
    page.entry_batch.setValue(1024)
    QTest.mouseClick(page.entry_flash, Qt.MouseButton.LeftButton)
    QTest.mouseClick(page.entry_jinja, Qt.MouseButton.LeftButton)
    page.entry_priority.setCurrentIndex(page.entry_priority.findData("high"))
    page.entry_temp.setValue(0.0)
    page.entry_top_p.setValue(0.9)
    page.entry_top_k.setValue(0)
    page.entry_min_p.setValue(0.1)
    page.entry_idle.setValue(300)
    page.entry_extra.setText("--no-mmap --cache-type-k q8_0")
    QTest.mouseClick(page.save_entry_button, Qt.MouseButton.LeftButton)

    assert models.saved and models.saved[-1].id == "ornith-1.5-9b"
    saved = models.saved[-1]
    assert saved.filename == "Q5_K_M"
    assert saved.mmproj == "mmproj-f16.gguf"
    assert saved.context == 16384
    assert saved.gpu_layers == 20
    assert saved.threads == 8
    assert saved.batch == 1024
    assert saved.flash_attn is True
    assert saved.chat_template == "{{ messages }}"
    assert saved.jinja is True
    assert saved.priority == "high"
    assert saved.temp == 0.0
    assert saved.top_p == 0.9
    assert saved.top_k == 0
    assert saved.min_p == 0.1
    assert saved.idle_unload_s == 300
    assert saved.extra_args == ("--no-mmap", "--cache-type-k", "q8_0")
    assert "ornith-1.5-9b settings saved" in page.entry_status.text()
    # Editing the form after a save clears the stale confirmation.
    QTest.mouseClick(page.entry_flash, Qt.MouseButton.LeftButton)
    assert page.entry_status.text() == ""


def test_the_entry_editor_is_disarmed_when_no_model_is_selected(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path, records=(record(),))
    page.models_table.clearSelection()

    assert page.save_entry_button.isEnabled() is False
    assert page.entry_context.isEnabled() is False
    assert page.save_entry() is False
    assert models.saved == []


def test_the_models_table_travels_with_a_save(app, tmp_path) -> None:
    page, config, _binary, _models, _server = make_page(tmp_path)
    config.section("llamacpp")["models"] = [
        ModelEntry(id="mine", repo="owner/repo", context=4096).to_table()
    ]

    target = Config.defaults()
    page.apply_to_config(target)

    assert target.get("llamacpp.models")[0]["context"] == 4096


def test_the_chosen_quantisation_reaches_the_entry_being_downloaded(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    page.query.setText("qwen3 vl")
    search_and_inspect(page)
    page.quant.setCurrentText("Q5_K_M")
    page.license.setChecked(True)
    wait(page.download())

    assert models.installed and models.installed[-1].filename == "Q5_K_M"


def test_a_multi_shard_quantisation_is_offered_as_one_choice(app, tmp_path) -> None:
    page, _config, _binary, models, _server = make_page(tmp_path)
    models.shards = (
        HfFile(path="Q5_K_M/model-00001-of-00002.gguf", size=3 * 1024 * 1024 * 1024),
        HfFile(path="Q5_K_M/model-00002-of-00002.gguf", size=2 * 1024 * 1024 * 1024),
    )
    page.query.setText("qwen3 vl")
    search_and_inspect(page)

    assert page.quant.count() == 1
    assert page.quant.currentText() == "Q5_K_M/model"

    page.license.setChecked(True)
    wait(page.download())

    assert models.installed and models.installed[-1].filename == "Q5_K_M/model"
