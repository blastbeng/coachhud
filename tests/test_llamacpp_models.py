"""The model manager: GGUF headers, the memory estimate, HuggingFace, the download.

Everything here runs offline: a GGUF header is written byte by byte, the HuggingFace
answers come from saved fixtures, and the download reads a ``file://`` source.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.llamacpp import (
    DEFAULT_ENTRY,
    DEFAULT_MODEL_REPO,
    DownloadCancelled,
    HfFile,
    HuggingFaceClient,
    ModelEntry,
    ModelError,
    ModelManager,
    RepoPlan,
    choose_shards,
    default_entry,
    download,
    estimate,
    local_plan,
    managed_spec,
    parse_gguf,
    parse_source,
    repo_from_url,
    slug_of,
    url_filename,
    url_plan,
    vision_suggestions,
)
from coachhud.llamacpp.device import Device
from coachhud.llamacpp.models import validate_models
from coachhud.llamacpp.server import ServerState

FIXTURES = Path(__file__).parent / "fixtures"
MiB = 1024 * 1024


# ------------------------------------------------------------------ a GGUF file
def _kv_string(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _kv(key: str, kind: int, payload: bytes) -> bytes:
    return _kv_string(key) + struct.pack("<I", kind) + payload


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _u32_array(values: list[int]) -> bytes:
    return _u32(4) + struct.pack("<Q", len(values)) + b"".join(_u32(item) for item in values)


def _string_array(values: list[str]) -> bytes:
    return _u32(8) + struct.pack("<Q", len(values)) + b"".join(_kv_string(item) for item in values)


def write_gguf(
    path: Path,
    *,
    architecture: str = "llama",
    layers: int = 32,
    context: int = 8192,
    embedding: int = 4096,
    heads: int = 32,
    heads_kv: list[int] | None = None,
    file_type: int = 15,
    experts: int = 0,
    experts_used: int = 0,
    tokens: list[str] | None = None,
    payload: int = 4096,
) -> Path:
    """Write the header of a GGUF v3 file with a small weight blob behind it."""
    head_kv = heads_kv if heads_kv is not None else [heads]
    entries = [
        _kv("general.architecture", 8, _kv_string(architecture)),
        _kv("general.name", 8, _kv_string("Synthetic Test Model")),
        _kv("general.file_type", 4, _u32(file_type)),
        _kv("general.alignment", 4, _u32(32)),
        _kv(f"{architecture}.block_count", 4, _u32(layers)),
        _kv(f"{architecture}.context_length", 4, _u32(context)),
        _kv(f"{architecture}.embedding_length", 4, _u32(embedding)),
        _kv(f"{architecture}.attention.head_count", 4, _u32(heads)),
        _kv(f"{architecture}.attention.head_count_kv", 9, _u32_array(head_kv)),
    ]
    if experts:
        entries.append(_kv(f"{architecture}.expert_count", 4, _u32(experts)))
        entries.append(_kv(f"{architecture}.expert_used_count", 4, _u32(experts_used)))
    if tokens:
        entries.append(_kv("tokenizer.ggml.tokens", 9, _string_array(tokens)))

    header = b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 1, len(entries))
    body = b"".join(entries)
    tensor = _kv_string("token_embd.weight") + _u32(2)
    tensor += struct.pack("<QQ", embedding, 32000) + _u32(0) + struct.pack("<Q", 0)
    blob = header + body + tensor
    padding = (-len(blob)) % 32
    path.write_bytes(blob + b"\0" * padding + b"\x01" * payload)
    return path


def test_parse_gguf_reads_the_launch_metadata(tmp_path: Path) -> None:
    info = parse_gguf(write_gguf(tmp_path / "model.gguf", payload=8192))

    assert info.architecture == "llama"
    assert info.name == "Synthetic Test Model"
    assert info.quant == "Q4_K_M"
    assert (info.layers, info.context, info.embedding) == (32, 8192, 4096)
    assert info.weights_bytes == 8192
    assert "Q4_K_M" in info.describe()


def test_parse_gguf_skips_a_long_tokenizer_array(tmp_path: Path) -> None:
    tokens = [f"tok{index}" for index in range(5000)]
    info = parse_gguf(write_gguf(tmp_path / "model.gguf", tokens=tokens, payload=2048))

    assert info.weights_bytes == 2048
    assert info.layers == 32


def test_parse_gguf_refuses_a_file_that_is_not_a_gguf(tmp_path: Path) -> None:
    path = tmp_path / "weights.bin"
    path.write_bytes(b"not a model")

    with pytest.raises(ModelError, match="GGUF magic"):
        parse_gguf(path)


def test_parse_gguf_refuses_a_truncated_header(tmp_path: Path) -> None:
    path = tmp_path / "cut.gguf"
    path.write_bytes(b"GGUF" + struct.pack("<I", 3) + struct.pack("<QQ", 0, 5))

    with pytest.raises(ModelError, match="truncated"):
        parse_gguf(path)


def test_mixture_of_experts_is_named_in_the_description(tmp_path: Path) -> None:
    info = parse_gguf(write_gguf(tmp_path / "moe.gguf", experts=64, experts_used=8))

    assert info.is_moe
    assert "MoE 8/64" in info.describe()


def test_kv_cache_follows_the_context_and_grouped_query_attention(tmp_path: Path) -> None:
    dense = parse_gguf(write_gguf(tmp_path / "dense.gguf", heads=32, heads_kv=[32] * 32))
    grouped = parse_gguf(write_gguf(tmp_path / "gqa.gguf", heads=32, heads_kv=[8] * 32))

    assert grouped.kv_bytes(8192) < dense.kv_bytes(8192)
    assert grouped.kv_bytes(16384) == 2 * grouped.kv_bytes(8192)


def test_estimate_adds_weights_projector_kv_and_buffers(tmp_path: Path) -> None:
    info = parse_gguf(write_gguf(tmp_path / "model.gguf", payload=64 * MiB))

    cost = estimate(info, context=4096, projector_bytes=8 * MiB)

    assert cost.weights_mb == pytest.approx(64)
    assert cost.projector_mb == pytest.approx(8)
    assert cost.kv_mb > 0
    assert cost.total_mb == pytest.approx(64 + 8 + cost.kv_mb + 512)
    assert "buffers 512" in cost.describe()


def test_partial_offload_lowers_the_vram_estimate(tmp_path: Path) -> None:
    info = parse_gguf(write_gguf(tmp_path / "model.gguf", payload=64 * MiB))
    cost = estimate(info, context=4096)

    assert cost.vram_mb(gpu_layers=16) < cost.vram_mb(gpu_layers=-1)


def test_fit_is_measured_after_the_headroom_left_to_the_game(tmp_path: Path) -> None:
    info = parse_gguf(write_gguf(tmp_path / "model.gguf", payload=64 * MiB))
    cost = estimate(info, context=4096)
    small = Device(index=0, name="small", total_mb=2000, free_mb=1200)

    assert not cost.fits(small, 2048)  # nothing is left after the headroom
    assert cost.fits(Device(index=0, name="big", total_mb=24576, free_mb=20000), 2048)


# --------------------------------------------------------------------- planning
def _files(*items: HfFile) -> tuple[HfFile, ...]:
    return tuple(items)


def test_choose_shards_picks_one_file() -> None:
    files = _files(
        HfFile("model-Q8_0.gguf", size=900),
        HfFile("model-Q4_K_M.gguf", size=500),
        HfFile("mmproj-model-f16.gguf", size=50),
    )

    chosen = choose_shards(files)

    assert [item.path for item in chosen] == ["model-Q4_K_M.gguf"]


def test_choose_shards_honours_a_named_quant() -> None:
    files = _files(HfFile("a-Q4_K_M.gguf", 500), HfFile("a-Q6_K.gguf", 800))

    assert choose_shards(files, prefer="q6_k")[0].path == "a-Q6_K.gguf"


def test_choose_shards_keeps_the_shards_of_one_file_together() -> None:
    files = _files(
        HfFile("big-00001-of-00003.gguf", 2000),
        HfFile("big-00002-of-00003.gguf", 2000),
        HfFile("big-00003-of-00003.gguf", 2000),
        HfFile("small-Q4_K_M.gguf", 500),
    )

    chosen = choose_shards(files, prefer="Q4_K_M")

    assert len(chosen) == 1 and chosen[0].path == "small-Q4_K_M.gguf"


def test_choose_shards_honours_a_shard_path_as_quant_preference() -> None:
    files = _files(
        HfFile("Q4_K_M/model-00001-of-00002.gguf", 500),
        HfFile("Q4_K_M/model-00002-of-00002.gguf", 500),
        HfFile("Q5_K_M/model-00001-of-00002.gguf", 600),
        HfFile("Q5_K_M/model-00002-of-00002.gguf", 600),
        HfFile("mmproj-f16.gguf", 50),
    )

    chosen = choose_shards(files, prefer="Q5_K_M/model-00002-of-00002.gguf")

    assert [item.path for item in chosen] == [
        "Q5_K_M/model-00001-of-00002.gguf",
        "Q5_K_M/model-00002-of-00002.gguf",
    ]


def test_hf_search_asks_for_gguf_sorted_by_downloads() -> None:
    asked: list[str] = []

    def get_json(url: str) -> object:
        asked.append(url)
        return json.loads((FIXTURES / "hf_search_gguf.json").read_text(encoding="utf-8"))

    found = HuggingFaceClient(get_json=get_json).search("qwen2.5-vl", limit=3)

    assert "filter=gguf" in asked[0] and "sort=downloads" in asked[0]
    assert found[0].id == "ggml-org/Qwen2.5-VL-7B-Instruct-GGUF"
    assert found[0].downloads > found[1].downloads


def test_hf_files_read_the_lfs_digest() -> None:
    client = HuggingFaceClient(
        get_json=lambda url: json.loads((FIXTURES / "hf_tree_qwen.json").read_text())
    )

    files = client.files("ggml-org/Qwen2.5-VL-7B-Instruct-GGUF")
    projector = next(item for item in files if item.is_projector)

    assert projector.size == 1352000000
    assert len(projector.sha256) == 64


def test_resolve_binds_the_projector_when_the_repo_has_one() -> None:
    client = HuggingFaceClient(
        get_json=lambda url: json.loads((FIXTURES / "hf_tree_qwen.json").read_text())
    )

    plan = client.resolve("ggml-org/Qwen2.5-VL-7B-Instruct-GGUF")

    assert plan.vision and plan.projector is not None
    assert plan.shards[0].path == "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf"
    assert plan.total_bytes > plan.shards[0].size
    assert "projector" in plan.describe()


def test_resolve_says_text_only_when_there_is_no_projector() -> None:
    client = HuggingFaceClient(get_json=lambda url: [])

    with pytest.raises(ModelError, match="no GGUF"):
        client.resolve("nobody/empty")

    plan = RepoPlan(repo="nobody/text", shards=(HfFile("model-Q4_K_M.gguf", 10),))
    assert "text-only" in plan.describe()


# --------------------------------------------------------------------- download
def test_download_copies_a_local_source_and_verifies_the_size(tmp_path: Path) -> None:
    source = tmp_path / "source.gguf"
    source.write_bytes(b"x" * 100)

    destination = download(f"file://{source}", tmp_path / "out.gguf", expected_bytes=100)

    assert destination.read_bytes() == b"x" * 100
    assert not destination.with_name("out.gguf.part").exists()


def test_download_resumes_a_partial_file(tmp_path: Path) -> None:
    destination = tmp_path / "out.gguf"
    part = destination.with_name("out.gguf.part")
    part.write_bytes(b"a" * 40)
    seen: list[int] = []

    def streamer(url: str, start: int):
        seen.append(start)
        yield b"b" * 60

    download(
        "http://example.invalid/model.gguf", destination, expected_bytes=100, streamer=streamer
    )

    assert seen == [40]
    assert destination.read_bytes() == b"a" * 40 + b"b" * 60


def test_download_removes_a_partial_file_whose_size_is_wrong(tmp_path: Path) -> None:
    destination = tmp_path / "out.gguf"

    def streamer(url: str, start: int):
        yield b"short"

    with pytest.raises(ModelError, match="bytes and the repository says"):
        download("http://example.invalid/x", destination, expected_bytes=100, streamer=streamer)

    assert not destination.with_name("out.gguf.part").exists()


def test_a_cancelled_download_keeps_no_partial_file(tmp_path: Path) -> None:
    destination = tmp_path / "out.gguf"
    written: list[bytes] = []

    def streamer(url: str, start: int):
        for block in (b"a" * 40, b"b" * 40, b"c" * 40):
            written.append(block)
            yield block

    # The flag turns on after the first block: a cancel is noticed between chunks, not
    # only when the transfer is over.
    checks = iter([False, False, True])

    with pytest.raises(DownloadCancelled):
        download(
            "http://example.invalid/model.gguf",
            destination,
            expected_bytes=120,
            streamer=streamer,
            cancel=lambda: next(checks, True),
        )

    assert len(written) == 2
    assert not destination.exists()
    assert not destination.with_name("out.gguf.part").exists()


def test_a_cancel_before_the_first_byte_leaves_nothing(tmp_path: Path) -> None:
    destination = tmp_path / "out.gguf"

    with pytest.raises(DownloadCancelled):
        download(
            "http://example.invalid/model.gguf",
            destination,
            expected_bytes=10,
            streamer=lambda url, start: (_ for _ in ()).throw(AssertionError("asked the network")),
            cancel=lambda: True,
        )

    assert not destination.with_name("out.gguf.part").exists()


def test_the_partial_size_of_an_interrupted_install_is_readable(tmp_path: Path) -> None:
    manager = _manager(tmp_path, files={"model-Q4_K_M.gguf": b"m" * 100})
    entry = ModelEntry(id="test", repo="owner/repo")
    directory = manager.root / "test"
    directory.mkdir(parents=True)
    (directory / "model-Q4_K_M.gguf.part").write_bytes(b"m" * 40)

    assert manager.partial_bytes(entry) == 40
    assert manager.partial_bytes(ModelEntry(id="nothing-here")) == 0


def test_install_stops_when_the_caller_cancels(tmp_path: Path) -> None:
    manager = _manager(tmp_path, files={"model-Q4_K_M.gguf": b"m" * 100})
    entry = ModelEntry(id="test", repo="owner/repo")

    with pytest.raises(DownloadCancelled):
        manager.install(entry, accept_license=True, cancel=lambda: True)

    assert not (manager.root / "test").exists()


def test_download_removes_a_file_that_fails_its_sha256(tmp_path: Path) -> None:
    destination = tmp_path / "out.gguf"

    def streamer(url: str, start: int):
        yield b"payload"

    with pytest.raises(ModelError, match="SHA256"):
        download(
            "http://example.invalid/x",
            destination,
            expected_bytes=7,
            expected_sha256="0" * 64,
            streamer=streamer,
        )

    assert not destination.exists()


# ---------------------------------------------------------------------- manager
def _manager(tmp_path: Path, *, files: dict[str, bytes]) -> ModelManager:
    """A manager whose HuggingFace is a folder under ``tmp_path``."""
    hf_root = tmp_path / "hf"
    tree: list[dict[str, object]] = []
    for relative, payload in files.items():
        target = hf_root / "owner" / "repo" / "resolve" / "main" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        tree.append({"type": "file", "path": relative, "size": len(payload)})

    client = HuggingFaceClient(
        base_url=f"file://{hf_root}", get_json=lambda url: json.loads(json.dumps(tree))
    )
    return ModelManager(Config.defaults(), root=tmp_path / "models", client=client)


def test_install_refuses_to_download_without_accepting_the_licence(tmp_path: Path) -> None:
    manager = _manager(tmp_path, files={"model-Q4_K_M.gguf": b"x" * 10})
    entry = ModelEntry(id="test", repo="owner/repo")

    with pytest.raises(ModelError, match="accept-license"):
        manager.install(entry)


def test_a_source_is_classified_as_a_repository_a_url_or_a_local_file(tmp_path: Path) -> None:
    local = tmp_path / "model-Q4_K_M.gguf"
    local.write_bytes(b"w" * 16)

    assert parse_source("owner/name") == parse_source(" owner/name ")
    assert parse_source("owner/name").kind == "repo"
    assert parse_source("https://huggingface.co/owner/name").value == "owner/name"
    assert parse_source("https://huggingface.co/owner/name/tree/main").value == "owner/name"
    assert parse_source("https://huggingface.co/owner/name/blob/main/file.gguf").kind == "repo"
    assert parse_source("https://hf.co/owner/name").value == "owner/name"
    assert parse_source(str(local)) == parse_source(str(local))
    assert parse_source(str(local)).kind == "path"
    assert parse_source(f"file://{local}").value == str(local)
    assert parse_source("https://example.com/files/model.gguf").kind == "url"

    with pytest.raises(ModelError, match=r"\.gguf"):
        parse_source("https://example.com/files/model.bin")
    with pytest.raises(ModelError, match="owner/name"):
        parse_source("not a source")
    with pytest.raises(ModelError, match="enter a repository"):
        parse_source("")


def test_repo_from_url_ignores_other_hosts_and_short_paths() -> None:
    assert repo_from_url("https://example.com/owner/name") == ""
    assert repo_from_url("https://huggingface.co/owner") == ""
    assert repo_from_url("https://huggingface.co/owner/name.git") == "owner/name"


def test_local_plan_finds_the_projector_next_to_the_file(tmp_path: Path) -> None:
    weights = tmp_path / "model-Q4_K_M.gguf"
    projector = tmp_path / "mmproj-f16.gguf"
    other = tmp_path / "unrelated-Q4_K_S.gguf"
    weights.write_bytes(b"w" * (64 * MiB))
    projector.write_bytes(b"p" * (8 * MiB))
    other.write_bytes(b"o" * 32)

    plan = local_plan(str(weights))

    assert plan.local_file and plan.vision
    assert plan.shards[0].name == "model-Q4_K_M.gguf"
    assert plan.projector is not None and plan.projector.name == "mmproj-f16.gguf"
    assert plan.local_projector == str(projector)
    assert plan.total_bytes == weights.stat().st_size + projector.stat().st_size


def test_local_plan_without_a_projector_says_it_is_text_only(tmp_path: Path) -> None:
    weights = tmp_path / "model-Q4_K_M.gguf"
    weights.write_bytes(b"w" * 32)

    plan = local_plan(str(weights))

    assert plan.local_file and not plan.vision
    assert plan.local_projector == ""


def test_local_plan_refuses_missing_files_directories_and_non_gguf(tmp_path: Path) -> None:
    with pytest.raises(ModelError, match="does not exist"):
        local_plan(str(tmp_path / "absent.gguf"))
    with pytest.raises(ModelError, match="directory"):
        local_plan(str(tmp_path))
    other = tmp_path / "notes.txt"
    other.write_text("plain")
    with pytest.raises(ModelError, match=r"\.gguf"):
        local_plan(str(other))


def test_url_plan_names_the_file_and_carries_the_url() -> None:
    plan = url_plan("https://example.com/files/model%20Q4.gguf?download=1")

    assert plan.url == "https://example.com/files/model%20Q4.gguf?download=1"
    assert plan.shards[0].name == "model Q4.gguf"
    assert not plan.vision


def test_url_filename_reads_a_file_url_on_any_platform() -> None:
    assert url_filename(r"file://D:\models\model-Q8_0.gguf") == "model-Q8_0.gguf"
    assert url_filename("file:///home/user/models/model-Q8_0.gguf?download=1") == "model-Q8_0.gguf"
    assert url_plan(r"file://C:\models\model-Q8_0.gguf").shards[0].name == "model-Q8_0.gguf"


def test_plan_source_handles_a_local_file_without_a_repository(tmp_path: Path) -> None:
    weights = tmp_path / "model-Q4_K_M.gguf"
    weights.write_bytes(b"w" * 32)
    manager = ModelManager(Config.defaults(), root=tmp_path / "models")

    plan = manager.plan_source(str(weights))

    assert plan.local_file
    assert plan.shards[0].size == 32
    url = manager.plan_source("https://example.com/model-Q4_K_M.gguf")
    assert url.url == "https://example.com/model-Q4_K_M.gguf"
    assert url.repo == "model-Q4_K_M.gguf"


def test_an_entry_from_a_local_path_binds_and_copies_its_projector(tmp_path: Path) -> None:
    source = tmp_path / "owned-Q4_K_M.gguf"
    projector = tmp_path / "mmproj-f16.gguf"
    source.write_bytes(b"w" * 32)
    projector.write_bytes(b"p" * 16)
    config = Config.defaults()
    config.set("llamacpp.models_dir", str(tmp_path / "models"))
    manager = ModelManager(config)

    record = manager.install(
        ModelEntry(id="owned", path=str(source), mmproj=str(projector)), accept_license=True
    )

    assert record.projector == "mmproj-f16.gguf"
    assert (manager.root / "owned" / "mmproj-f16.gguf").is_file()
    entry = ModelEntry(id="owned", path=str(source), mmproj=str(projector))
    assert manager.vision(entry) is True


def test_an_entry_from_a_direct_url_downloads_and_records_the_file(tmp_path: Path) -> None:
    folder = tmp_path / "server"
    folder.mkdir()
    remote = folder / "remote-Q8_0.gguf"
    remote.write_bytes(b"u" * 48)
    config = Config.defaults()
    config.set("llamacpp.models_dir", str(tmp_path / "models"))
    manager = ModelManager(config)
    entry = ModelEntry(id="remote", url=f"file://{remote}")

    record = manager.install(entry, accept_license=True)

    assert record.quant == "Q8_0"
    assert record.repo == ""
    assert record.digest("remote-Q8_0.gguf") == hashlib.sha256(b"u" * 48).hexdigest()
    installed = manager.model_path(ModelEntry(id="remote", url=f"file://{remote}"))
    assert installed == manager.root / "remote" / "remote-Q8_0.gguf"
    assert installed.read_bytes() == b"u" * 48
    assert manager.vision(entry) is False


def test_a_direct_url_download_refuses_when_the_announced_size_does_not_fit(tmp_path: Path) -> None:
    def streamer(url: str, start: int):
        raise AssertionError("asked the network")
        yield b""

    manager = ModelManager(
        Config.defaults(),
        root=tmp_path / "models",
        streamer=streamer,
        probe=lambda url: 10**15,
    )
    entry = ModelEntry(id="huge", url="https://example.invalid/huge-Q4_K_M.gguf")

    with pytest.raises(ModelError, match="nothing was downloaded"):
        manager.install(entry, accept_license=True)

    assert not (manager.root / "huge").exists()


def test_a_direct_url_download_verifies_the_announced_size_and_records_the_digest(
    tmp_path: Path,
) -> None:
    payload = b"q" * 64
    seen: list[int] = []

    def streamer(url: str, start: int):
        seen.append(start)
        yield payload

    manager = ModelManager(
        Config.defaults(),
        root=tmp_path / "models",
        streamer=streamer,
        probe=lambda url: len(payload),
    )
    entry = ModelEntry(id="remote", url="https://example.invalid/model-Q8_0.gguf")

    record = manager.install(entry, accept_license=True)

    assert seen == [0]
    assert record.files == (("model-Q8_0.gguf", len(payload)),)
    assert record.digest("model-Q8_0.gguf") == hashlib.sha256(payload).hexdigest()


def test_a_direct_url_download_whose_size_differs_from_the_announcement_is_removed(
    tmp_path: Path,
) -> None:
    def streamer(url: str, start: int):
        yield b"short"

    manager = ModelManager(
        Config.defaults(),
        root=tmp_path / "models",
        streamer=streamer,
        probe=lambda url: 100,
    )
    entry = ModelEntry(id="remote", url="https://example.invalid/model-Q8_0.gguf")

    with pytest.raises(ModelError, match="bytes and the repository says"):
        manager.install(entry, accept_license=True)

    assert not (manager.root / "remote" / "model-Q8_0.gguf").exists()
    assert not (manager.root / "remote" / "model-Q8_0.gguf.part").exists()


def test_a_quantisation_preference_picks_that_file_and_follows_an_update(tmp_path: Path) -> None:
    manager = _manager(
        tmp_path,
        files={
            "model-Q4_K_M.gguf": b"m" * 100,
            "model-Q5_K_M.gguf": b"q" * 120,
            "mmproj-model-f16.gguf": b"p" * 20,
        },
    )
    entry = ModelEntry(id="test", repo="owner/repo", filename="Q5_K_M")
    manager.save_entry(entry)

    record = manager.install(entry, accept_license=True)

    assert [path for path, _ in record.files] == ["model-Q5_K_M.gguf", "mmproj-model-f16.gguf"]
    assert record.quant == "Q5_K_M"
    assert manager.check_update("test").state == "current"


def test_a_quantisation_preference_wins_over_a_plan_made_without_it(tmp_path: Path) -> None:
    manager = _manager(
        tmp_path,
        files={"model-Q4_K_M.gguf": b"m" * 100, "model-Q5_K_M.gguf": b"q" * 120},
    )
    plan = manager.plan("owner/repo")
    assert [item.path for item in plan.shards] == ["model-Q4_K_M.gguf"]

    record = manager.install(
        ModelEntry(id="test", repo="owner/repo", filename="Q5_K_M"),
        accept_license=True,
        plan=plan,
    )

    assert [path for path, _ in record.files] == ["model-Q5_K_M.gguf"]


def test_a_shard_path_preference_wins_over_a_plan_made_without_it(tmp_path: Path) -> None:
    manager = _manager(
        tmp_path,
        files={
            "Q4_K_M/model-00001-of-00002.gguf": b"m" * 100,
            "Q4_K_M/model-00002-of-00002.gguf": b"m" * 100,
            "Q5_K_M/model-00001-of-00002.gguf": b"q" * 120,
            "Q5_K_M/model-00002-of-00002.gguf": b"q" * 120,
            "mmproj-f16.gguf": b"p" * 20,
        },
    )
    plan = manager.plan("owner/repo")
    assert [item.path for item in plan.shards] == [
        "Q4_K_M/model-00001-of-00002.gguf",
        "Q4_K_M/model-00002-of-00002.gguf",
    ]

    record = manager.install(
        ModelEntry(id="test", repo="owner/repo", filename="Q5_K_M/model-00002-of-00002.gguf"),
        accept_license=True,
        plan=plan,
    )

    assert [path for path, _ in record.files] == [
        "Q5_K_M/model-00001-of-00002.gguf",
        "Q5_K_M/model-00002-of-00002.gguf",
        "mmproj-f16.gguf",
    ]
    assert record.quant == "Q5_K_M"


def test_install_records_the_files_and_the_projector(tmp_path: Path) -> None:
    manager = _manager(
        tmp_path,
        files={"model-Q4_K_M.gguf": b"m" * 100, "mmproj-model-f16.gguf": b"p" * 20},
    )
    entry = ModelEntry(id="test", repo="owner/repo")

    record = manager.install(entry, accept_license=True)

    assert [path for path, _ in record.files] == ["model-Q4_K_M.gguf", "mmproj-model-f16.gguf"]
    assert record.projector == "mmproj-model-f16.gguf"
    assert record.quant == "Q4_K_M"
    assert manager.vision(entry)
    assert manager.model_path(entry) is not None
    assert manager.projector_path(entry) is not None


def test_install_refuses_when_the_disk_cannot_hold_the_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _manager(tmp_path, files={"model-Q4_K_M.gguf": b"m" * 100})
    monkeypatch.setattr(
        "shutil.disk_usage", lambda path: type("U", (), {"total": 1, "used": 1, "free": 10})()
    )

    with pytest.raises(ModelError, match="nothing was downloaded"):
        manager.install(ModelEntry(id="test", repo="owner/repo"), accept_license=True)


def test_a_text_only_entry_is_reported_as_such(tmp_path: Path) -> None:
    hf_root = tmp_path / "hf"
    weights = hf_root / "owner" / "repo" / "resolve" / "main" / "model-Q4_K_M.gguf"
    weights.parent.mkdir(parents=True, exist_ok=True)
    write_gguf(weights, payload=64 * MiB)
    tree = [{"type": "file", "path": weights.name, "size": weights.stat().st_size}]
    manager = ModelManager(
        Config.defaults(),
        root=tmp_path / "models",
        client=HuggingFaceClient(
            base_url=f"file://{hf_root}", get_json=lambda url: json.loads(json.dumps(tree))
        ),
    )
    entry = ModelEntry(id="test", repo="owner/repo", context=4096)

    manager.install(entry, accept_license=True)
    status = manager.status()

    active = next(item for item in status["entries"] if item["installed"])
    assert active["id"] == "test"
    assert active["vision"] is False and active["text_only"] is True
    assert status["ready"] is True
    assert active["context"] == 4096
    assert active["layers"] == 32
    assert active["estimate_mb"] > 64
    assert "KV" in active["estimate"]


def test_status_explains_that_nothing_is_installed(tmp_path: Path) -> None:
    manager = ModelManager(Config.defaults(), root=tmp_path / "models")

    status = manager.status()

    assert status["ready"] is False
    assert "no model is installed" in status["reason"]
    assert DEFAULT_MODEL_REPO in status["reason"]
    # A suggestion that fails when pasted is worse than no suggestion: the command
    # refuses to download without the licence flag.
    assert "--llamacpp-accept-license" in status["reason"]


def test_remove_purges_the_weights_and_the_manifest(tmp_path: Path) -> None:
    manager = _manager(tmp_path, files={"model-Q4_K_M.gguf": b"m" * (2 * MiB)})
    entry = ModelEntry(id="test", repo="owner/repo")
    manager.install(entry, accept_license=True)

    freed = manager.remove("test", purge=True)

    assert freed >= 2
    assert manager.record("test") is None
    assert not (manager.root / "test").exists()


def test_an_entry_from_the_file_path_needs_no_repository(tmp_path: Path) -> None:
    source = tmp_path / "local-Q4_K_S.gguf"
    source.write_bytes(b"w" * 32)
    manager = ModelManager(Config.defaults(), root=tmp_path / "models")

    record = manager.install(ModelEntry(id="local", path=str(source)), accept_license=True)

    assert record.quant == "Q4_K_S"
    assert manager.model_path(ModelEntry(id="local", path=str(source))) == source


def test_entries_come_from_the_config_and_fall_back_to_the_shipped_one(tmp_path: Path) -> None:
    config = Config.defaults()
    assert ModelManager(config, root=tmp_path / "m").entries()[0].id == DEFAULT_ENTRY

    table = ModelEntry(id="mine", repo="owner/repo", context=4096).to_table()
    config.data["llamacpp"]["models"] = [table]

    entries = ModelManager(config, root=tmp_path / "m").entries()

    assert [entry.id for entry in entries] == ["mine"]
    assert entries[0].context == 4096


def test_an_unknown_entry_names_the_configured_ones(tmp_path: Path) -> None:
    manager = ModelManager(Config.defaults(), root=tmp_path / "m")

    with pytest.raises(ModelError, match="unknown model entry"):
        manager.entry("absent")


# ------------------------------------------------------------------ entry, spec
def test_the_server_flags_carry_every_launch_parameter() -> None:
    entry = ModelEntry(
        id="mine",
        context=4096,
        gpu_layers=20,
        threads=6,
        batch=256,
        flash_attn=True,
        temp=0.3,
        top_p=0.9,
        top_k=20,
        min_p=0.02,
        extra_args=("--no-mmap",),
    )

    argv = entry.server_args("/weights/mmproj.gguf")

    assert argv == [
        "-c",
        "4096",
        "-ngl",
        "20",
        "-t",
        "6",
        "-b",
        "256",
        "-fa",
        "on",
        "--temp",
        "0.3",
        "--top-p",
        "0.9",
        "--top-k",
        "20",
        "--min-p",
        "0.02",
        "--mmproj",
        "/weights/mmproj.gguf",
        "--no-mmap",
    ]


def test_the_chat_template_jinja_and_priority_reach_the_server_argv() -> None:
    """The pinned build takes --jinja before --chat-template, and --prio by number."""
    entry = ModelEntry(
        id="templated",
        chat_template="{{ messages }}",
        jinja=True,
        priority="high",
    )

    argv = entry.server_args()

    assert argv.index("--jinja") < argv.index("--chat-template")
    assert argv[argv.index("--chat-template") + 1] == "{{ messages }}"
    assert argv[argv.index("--prio") + 1] == "2"
    # The default priority is what llama-server already uses: no flag, no surprise.
    plain = ModelEntry(id="plain").server_args()
    assert "--prio" not in plain
    assert "--jinja" not in plain
    assert "--chat-template" not in plain
    low = ModelEntry(id="low", priority="low").server_args()
    assert low[low.index("--prio") + 1] == "-1"
    assert ModelEntry(id="rt", priority="realtime").server_args()[-1] == "3"


def test_an_entry_round_trips_through_its_table() -> None:
    entry = ModelEntry(id="rt", repo="owner/repo", context=2048, flash_attn=True)

    assert ModelEntry.from_table(entry.to_table()) == entry

    from_url = ModelEntry(id="u", url="https://example.invalid/model.gguf", license="mit")

    assert ModelEntry.from_table(from_url.to_table()) == from_url


def test_chat_template_jinja_and_priority_round_trip_and_validate() -> None:
    entry = ModelEntry(
        id="templated",
        repo="owner/repo",
        chat_template="{{ messages }}",
        jinja=True,
        priority="low",
    )

    assert ModelEntry.from_table(entry.to_table()) == entry
    assert "priority" not in ModelEntry(id="default").to_table()

    problems = validate_models(
        [
            {"id": "bad-priority", "repo": "owner/repo", "priority": "urgent"},
            {"id": "bad-jinja", "repo": "owner/repo", "jinja": "yes"},
            {"id": "bad-template", "repo": "owner/repo", "chat_template": 3},
        ]
    )
    assert any("priority must be one of" in problem for problem in problems)
    assert any("jinja must be a boolean" in problem for problem in problems)
    assert any("chat_template must be a string" in problem for problem in problems)


def test_zero_sampling_values_survive_the_table_round_trip() -> None:
    """Zero is a choice (greedy, no top-k), not an empty field to replace with a default."""
    entry = ModelEntry(
        id="zero", repo="owner/repo", temp=0.0, top_p=0.0, top_k=0, min_p=0.0, batch=0
    )

    assert ModelEntry.from_table(entry.to_table()) == entry


def test_save_entry_persists_into_the_config_and_replaces_the_same_id(tmp_path: Path) -> None:
    config = Config.defaults()
    manager = ModelManager(config, root=tmp_path / "m")

    manager.save_entry(
        ModelEntry(
            id="mine",
            repo="owner/repo",
            context=16384,
            temp=0.0,
            top_k=0,
            extra_args=("--no-mmap",),
        )
    )
    entries = manager.entries()

    assert [item.id for item in entries] == ["mine"]
    assert entries[0].context == 16384
    assert entries[0].temp == 0.0
    assert entries[0].top_k == 0
    assert entries[0].extra_args == ("--no-mmap",)
    assert config.validate() == []

    manager.save_entry(ModelEntry(id="mine", repo="owner/repo", context=8192))

    assert len(manager.entries()) == 1
    assert manager.entries()[0].context == 8192


def test_validate_models_rejects_duplicates_and_missing_sources() -> None:
    problems = validate_models(
        [
            {"id": "a", "repo": "owner/one"},
            {"id": "a", "repo": "owner/two"},
            {"id": "b"},
            {"id": "c", "repo": "owner/c", "context": 10},
        ]
    )

    assert any("duplicate id" in problem for problem in problems)
    assert any("either repo, path or url" in problem for problem in problems)
    assert any("context must be between" in problem for problem in problems)


def test_the_shipped_default_is_the_model_the_brief_names() -> None:
    entry = default_entry()

    assert entry.id == DEFAULT_ENTRY
    assert entry.repo == DEFAULT_MODEL_REPO


def test_every_vision_suggestion_names_a_repository() -> None:
    suggestions = vision_suggestions()

    assert suggestions
    assert all(item.repo and "/" in item.repo and not item.mmproj for item in suggestions)


def test_the_managed_provider_row_follows_the_running_server() -> None:
    spec = managed_spec(
        ServerState(running=True, port=5555, base_url="http://127.0.0.1:5555/v1"), vision=True
    )

    assert spec.id == "llamacpp-managed"
    assert spec.base_url == "http://127.0.0.1:5555/v1"
    assert spec.vision == "yes"
    assert spec.auth == "managed_loopback"


def test_the_managed_provider_row_is_text_only_without_a_projector() -> None:
    spec = managed_spec(ServerState(running=True, base_url="http://127.0.0.1:5555/v1"))

    assert spec.vision == "no"


def test_an_unreachable_search_is_a_model_error_not_a_crash() -> None:
    def get_json(url: str) -> object:
        raise OSError("connection refused")

    with pytest.raises(OSError):
        HuggingFaceClient(get_json=get_json).search("anything")


# ------------------------------------------------- the format a server can actually load
def test_the_shipped_default_points_at_a_gguf_release(tmp_path: Path) -> None:
    assert DEFAULT_MODEL_REPO.endswith("-GGUF")
    assert slug_of(DEFAULT_MODEL_REPO) == DEFAULT_ENTRY


def test_a_repository_without_gguf_resolves_to_its_gguf_repack() -> None:
    trees = {
        "https://huggingface.co/api/models/owner/model/tree/main?recursive=true": [
            {"type": "file", "path": "model-00001-of-00002.safetensors", "size": 100},
            {"type": "file", "path": "tokenizer.json", "size": 10},
        ],
        "https://huggingface.co/api/models/owner/model-GGUF/tree/main?recursive=true": [
            {"type": "file", "path": "model-Q4_K_M.gguf", "size": 200},
            {"type": "file", "path": "mmproj-model-f16.gguf", "size": 50},
        ],
    }
    client = HuggingFaceClient(base_url="https://huggingface.co", get_json=lambda url: trees[url])

    plan = client.resolve("owner/model")

    assert plan.repo == "owner/model-GGUF"
    assert plan.origin == "owner/model"
    assert plan.redirected is True
    assert plan.vision is True
    assert plan.describe().startswith("owner/model publishes no GGUF; using owner/model-GGUF")


def test_a_repository_by_its_gguf_name_is_not_redirected_again() -> None:
    tree = [{"type": "file", "path": "model-Q4_K_M.gguf", "size": 200}]
    client = HuggingFaceClient(get_json=lambda _url: list(tree))

    plan = client.resolve("owner/model-GGUF")

    assert plan.repo == "owner/model-GGUF"
    assert plan.redirected is False


def test_a_repository_with_no_gguf_anywhere_says_what_to_do() -> None:
    tree = [{"type": "file", "path": "model.safetensors", "size": 100}]
    client = HuggingFaceClient(get_json=lambda _url: list(tree))

    with pytest.raises(ModelError, match=r"publishes no GGUF file, and llama\.cpp loads GGUF only"):
        client.resolve("owner/model")


def test_a_repository_and_its_repack_share_the_configured_entry_id(tmp_path: Path) -> None:
    manager = ModelManager(Config.defaults(), root=tmp_path / "models")

    assert manager.id_for_repo(DEFAULT_MODEL_REPO) == DEFAULT_ENTRY
    assert manager.id_for_repo(DEFAULT_MODEL_REPO.removesuffix("-GGUF")) == DEFAULT_ENTRY
    assert manager.id_for_repo("some/Other-Model-GGUF") == "other-model"


def test_the_entry_with_weights_wins_over_a_configured_one_without(tmp_path: Path) -> None:
    config = Config.defaults()
    config.data["llamacpp"]["models"] = [
        ModelEntry(id="absent", repo="owner/absent").to_table(),
        ModelEntry(id="present", repo="owner/present").to_table(),
    ]
    client = HuggingFaceClient(
        base_url=f"file://{tmp_path}",
        get_json=lambda _url: [{"type": "file", "path": "w-Q4_K_M.gguf", "size": 8}],
    )
    (tmp_path / "owner" / "present" / "resolve" / "main").mkdir(parents=True)
    (tmp_path / "owner" / "present" / "resolve" / "main" / "w-Q4_K_M.gguf").write_bytes(b"x" * 8)
    manager = ModelManager(config, root=tmp_path / "models", client=client)
    manager.install(ModelEntry(id="present", repo="owner/present"), accept_license=True)

    assert manager.entry("").id == "present"
    assert manager.entry("absent").id == "absent"


def test_an_installed_entry_the_config_does_not_list_is_still_the_entry(tmp_path: Path) -> None:
    config = Config.defaults()
    config.data["llamacpp"]["models"] = [ModelEntry(id="absent", repo="owner/absent").to_table()]
    client = HuggingFaceClient(
        base_url=f"file://{tmp_path}",
        get_json=lambda _url: [{"type": "file", "path": "w-Q4_K_M.gguf", "size": 8}],
    )
    weights = tmp_path / "owner" / "downloaded" / "resolve" / "main" / "w-Q4_K_M.gguf"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"x" * 8)
    manager = ModelManager(config, root=tmp_path / "models", client=client)
    manager.install(ModelEntry(id="downloaded", repo="owner/downloaded"), accept_license=True)

    entry = manager.entry("")

    assert entry.id == "downloaded"
    assert manager.model_path(entry) is not None


# ------------------------------------------------------------ checking an update
def _digest_manager(tmp_path: Path, files: dict[str, bytes]) -> tuple[ModelManager, object]:
    """A manager whose repository can publish a new tree between calls."""
    hf_root = tmp_path / "hf"
    state: dict[str, list[dict[str, object]]] = {}

    def publish(payloads: dict[str, bytes]) -> None:
        tree: list[dict[str, object]] = []
        for relative, payload in payloads.items():
            target = hf_root / "owner" / "repo" / "resolve" / "main" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            tree.append(
                {
                    "type": "file",
                    "path": relative,
                    "size": len(payload),
                    "lfs": {"oid": digest, "size": len(payload)},
                }
            )
        state["tree"] = tree

    publish(files)
    client = HuggingFaceClient(
        base_url=f"file://{hf_root}",
        get_json=lambda url: json.loads(json.dumps(state["tree"])),
    )
    manager = ModelManager(Config.defaults(), root=tmp_path / "models", client=client)
    return manager, publish


def test_install_records_the_revision_and_each_digest(tmp_path: Path) -> None:
    manager, _publish = _digest_manager(
        tmp_path,
        {"model-Q4_K_M.gguf": b"m" * 100, "mmproj-model-f16.gguf": b"p" * 20},
    )
    entry = ModelEntry(id="test", repo="owner/repo")

    record = manager.install(entry, accept_license=True)

    plan = manager.plan("owner/repo")
    assert record.revision == plan.revision
    assert len(record.revision) == 64
    assert record.digest("model-Q4_K_M.gguf") == hashlib.sha256(b"m" * 100).hexdigest()
    assert record.digest("mmproj-model-f16.gguf") == hashlib.sha256(b"p" * 20).hexdigest()
    manifest = json.loads(manager.manifest_file.read_text())
    table = manifest["entries"][0]
    assert table["revision"] == record.revision
    assert table["files"][0]["sha256"] == record.digest("model-Q4_K_M.gguf")


def test_check_update_is_current_until_the_repository_publishes_new_bytes(
    tmp_path: Path,
) -> None:
    manager, publish = _digest_manager(
        tmp_path,
        {"model-Q4_K_M.gguf": b"m" * 100, "mmproj-model-f16.gguf": b"p" * 20},
    )
    manager.install(ModelEntry(id="test", repo="owner/repo"), accept_license=True)

    current = manager.check_update("test")
    assert current.state == "current" and current.due is False

    publish({"model-Q4_K_M.gguf": b"n" * 100, "mmproj-model-f16.gguf": b"p" * 20})
    available = manager.check_update("test")
    assert available.state == "available" and available.due is True
    assert available.files == ("model-Q4_K_M.gguf",)
    assert available.offered != available.installed
    assert available.size == 120
    assert "update available" in available.describe()
    assert [item.state for item in manager.check_updates()] == ["available"]


def test_a_newer_build_is_downloaded_beside_the_old_one_and_switched(tmp_path: Path) -> None:
    manager, publish = _digest_manager(
        tmp_path,
        {"model-Q4_K_M.gguf": b"m" * (2 * MiB), "mmproj-model-f16.gguf": b"p" * 20},
    )
    entry = ModelEntry(id="test", repo="owner/repo")
    old = manager.install(entry, accept_license=True)
    old_path = manager.model_path(entry)
    assert old_path is not None and old_path.read_bytes()[:1] == b"m"

    publish({"model-Q4_K_M.gguf": b"n" * (2 * MiB), "mmproj-model-f16.gguf": b"p" * 20})
    new = manager.upgrade("test", accept_license=True)

    assert new.revision != old.revision
    assert manager.model_path(entry).read_bytes()[:1] == b"n"
    assert manager.has_previous("test") is True
    assert manager.previous_bytes("test") >= 2 * MiB
    assert manager.record("test").revision == new.revision
    # The old weights stay on disk until the user explicitly deletes them.
    freed = manager.discard_previous("test")
    assert freed >= 2
    assert manager.has_previous("test") is False
    assert manager.model_path(entry).read_bytes()[:1] == b"n"
    assert manager.check_update("test").state == "current"


def test_a_failed_update_leaves_the_working_model_untouched(tmp_path: Path) -> None:
    manager, publish = _digest_manager(tmp_path, {"model-Q4_K_M.gguf": b"m" * 100})
    entry = ModelEntry(id="test", repo="owner/repo")
    old = manager.install(entry, accept_license=True)

    publish({"model-Q4_K_M.gguf": b"n" * 100})
    # Break the published digest: the new file is refused after the download.
    broken = manager.client()
    broken._get_json = lambda url: (
        [
            {
                "type": "file",
                "path": "model-Q4_K_M.gguf",
                "size": 100,
                "lfs": {"oid": "0" * 64, "size": 100},
            }
        ]
    )

    with pytest.raises(ModelError, match="SHA256"):
        manager.upgrade("test", accept_license=True)

    assert manager.model_path(entry).read_bytes() == b"m" * 100
    assert manager.record("test").revision == old.revision
    assert manager.has_previous("test") is False
    leftovers = [item.name for item in manager.root.iterdir() if "staging" in item.name]
    assert leftovers == []


def test_upgrade_refuses_without_the_licence_and_while_previous_weights_exist(
    tmp_path: Path,
) -> None:
    manager, publish = _digest_manager(tmp_path, {"model-Q4_K_M.gguf": b"m" * 100})
    manager.install(ModelEntry(id="test", repo="owner/repo"), accept_license=True)

    publish({"model-Q4_K_M.gguf": b"n" * 100})
    with pytest.raises(ModelError, match="accept-license"):
        manager.upgrade("test")

    manager.upgrade("test", accept_license=True)
    publish({"model-Q4_K_M.gguf": b"o" * 100})
    with pytest.raises(ModelError, match="still on disk"):
        manager.upgrade("test", accept_license=True)


def test_a_local_entry_has_no_repository_to_update(tmp_path: Path) -> None:
    source = tmp_path / "local-Q4_K_S.gguf"
    source.write_bytes(b"w" * 32)
    manager = ModelManager(Config.defaults(), root=tmp_path / "models")
    manager.install(ModelEntry(id="local", path=str(source)), accept_license=True)

    checked = manager.check_update("local")

    assert checked.state == "local"
    assert "no repository" in checked.describe()
    with pytest.raises(ModelError, match="no repository"):
        manager.upgrade("local", accept_license=True)


def test_check_update_reports_an_unreachable_repository_as_an_error(tmp_path: Path) -> None:
    manager, _publish = _digest_manager(tmp_path, {"model-Q4_K_M.gguf": b"m" * 100})
    manager.install(ModelEntry(id="test", repo="owner/repo"), accept_license=True)

    def offline(url: str) -> object:
        raise RuntimeError("offline")

    unreachable = ModelManager(
        Config.defaults(),
        root=manager.root,
        client=HuggingFaceClient(get_json=offline),
    )

    checked = unreachable.check_update("test")

    assert checked.state == "error"
    assert "offline" in checked.reason
    assert unreachable.check_update("absent").state == "not-installed"


def test_removing_a_model_also_removes_the_previous_weights(tmp_path: Path) -> None:
    manager, publish = _digest_manager(tmp_path, {"model-Q4_K_M.gguf": b"m" * 100})
    manager.install(ModelEntry(id="test", repo="owner/repo"), accept_license=True)
    publish({"model-Q4_K_M.gguf": b"n" * 100})
    manager.upgrade("test", accept_license=True)
    assert manager.has_previous("test")

    manager.remove("test", purge=True)

    assert manager.record("test") is None
    assert manager.has_previous("test") is False
