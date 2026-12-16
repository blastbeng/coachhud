"""The provider catalog loads, validates and cannot ship a broken entry."""

from __future__ import annotations

from pathlib import Path

import pytest

from coachhud.catalog import CatalogError, load_catalog, load_toml
from coachhud.catalog.loader import DEFAULT_DIRECTORY, catalog_ids, get_spec

GOOD = """\
id = "{id}"
label = "Example"
family = "openai_compatible"
tier = "A"
base_url = "https://example.invalid/v1"
auth = "api_key"
api_key_env = "EXAMPLE_API_KEY"
docs_url = "https://example.invalid/docs"

[capabilities]
vision = "yes"
streaming = "native"
embeddings = "no"

[[models]]
id = "example-model"
vision = "yes"
"""


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / f"{name}.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_every_bundled_provider_is_valid() -> None:
    catalog = load_catalog()
    assert catalog
    for spec in catalog.values():
        assert spec.id == Path(spec.source).stem
        assert spec.models
        assert spec.default_model
        assert spec.docs_url.startswith("https://")


def test_bundled_catalog_contains_the_expected_families() -> None:
    catalog = load_catalog()
    families = {spec.family for spec in catalog.values()}
    assert {"openai_compatible", "anthropic", "gemini", "bedrock"} <= families


def test_litellm_hybrid_is_the_vision_test_profile() -> None:
    spec = get_spec("litellm-hybrid")
    assert spec.family == "openai_compatible"
    assert spec.vision == "yes"
    assert "hybrid-model" in spec.model_ids()
    assert spec.api_key_env == "COACH_API_KEY"


def test_speech_is_declared_never_assumed() -> None:
    catalog = load_catalog()
    for spec in catalog.values():
        assert spec.tts in {"yes", "no", "unknown"}, spec.id
    assert get_spec("openai").tts == "yes"
    assert get_spec("azure-openai").tts == "yes"
    assert get_spec("groq").tts == "yes"
    assert get_spec("anthropic").tts == "no"
    assert get_spec("litellm").tts == "unknown"


def test_a_bogus_speech_state_is_rejected(tmp_path) -> None:
    body = GOOD.format(id="example").replace(
        'embeddings = "no"', 'embeddings = "no"\ntts = "maybe"', 1
    )
    path = _write(tmp_path, "example", body)
    with pytest.raises(CatalogError) as error:
        load_toml(path)
    assert "capabilities.tts" in str(error.value)


def test_catalog_ids_are_sorted_and_unique() -> None:
    ids = catalog_ids()
    assert list(ids) == sorted(ids)
    assert len(ids) == len(set(ids))


def test_unknown_provider_lists_the_available_ids() -> None:
    with pytest.raises(CatalogError) as error:
        get_spec("does-not-exist")
    assert "does-not-exist" in str(error.value)
    assert "openai" in str(error.value)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ('tier = "A"', "tier"),
        ('family = "openai_compatible"', "family"),
        ('auth = "api_key"', "auth"),
        ('base_url = "https://example.invalid/v1"', "base_url"),
        ('docs_url = "https://example.invalid/docs"', "docs_url"),
        ('id = "example"', "does not match the file name"),
    ],
)
def test_invalid_entries_are_rejected(tmp_path, mutation: str, expected: str) -> None:
    body = GOOD.format(id="example")
    broken = body.replace(mutation, mutation.split(" = ")[0] + ' = "bogus"', 1)
    if mutation.startswith("id"):
        broken = body.replace('id = "example"', 'id = "other"')
    path = _write(tmp_path, "example", broken)
    with pytest.raises(CatalogError) as error:
        load_toml(path)
    assert expected in str(error.value)


def test_missing_required_key_is_rejected(tmp_path) -> None:
    body = GOOD.format(id="example").replace('tier = "A"\n', "")
    path = _write(tmp_path, "example", body)
    with pytest.raises(CatalogError) as error:
        load_toml(path)
    assert "missing required key tier" in str(error.value)


def test_unknown_key_is_rejected(tmp_path) -> None:
    body = GOOD.format(id="example").replace('label = "Example"', 'label = "Example"\nmagic = true')
    path = _write(tmp_path, "example", body)
    with pytest.raises(CatalogError) as error:
        load_toml(path)
    assert "unknown key magic" in str(error.value)


def test_models_are_required(tmp_path) -> None:
    body = GOOD.format(id="example").split("[[models]]")[0]
    path = _write(tmp_path, "example", body)
    with pytest.raises(CatalogError) as error:
        load_toml(path)
    assert "models" in str(error.value)


def test_first_model_becomes_the_default(tmp_path) -> None:
    path = _write(tmp_path, "example", GOOD.format(id="example"))
    spec = load_toml(path)
    assert spec.default_model == "example-model"
    assert spec.model_ids() == ["example-model"]


def test_tier_c_is_off_by_default(tmp_path) -> None:
    body = GOOD.format(id="example").replace('tier = "A"', 'tier = "C"')
    spec = load_toml(_write(tmp_path, "example", body))
    assert spec.off_by_default is True


def test_duplicate_ids_are_rejected(tmp_path) -> None:
    first = GOOD.format(id="example")
    _write(tmp_path, "example", first)
    Path(tmp_path / "example-copy.toml").write_text(first, encoding="utf-8")
    with pytest.raises(CatalogError) as error:
        load_catalog(tmp_path)
    assert "does not match the file name" in str(error.value) or "duplicate" in str(error.value)


def test_default_directory_points_at_the_package() -> None:
    assert DEFAULT_DIRECTORY.name == "providers"
    assert DEFAULT_DIRECTORY.is_dir()


# The shipped catalog is data; this golden set makes an accidental provider
# addition or removal a test failure, exactly like the generated docs page.
EXPECTED_IDS = {
    "alibaba-dashscope",
    "anthropic",
    "anthropic-compatible",
    "atlas-cloud",
    "auggie-sdk",
    "azure-openai",
    "bedrock",
    "cerebras",
    "claude-agent-sdk",
    "clinepass",
    "cursor-sdk",
    "deepseek",
    "gemini",
    "github-copilot",
    "gpustack",
    "groq",
    "litellm",
    "litellm-hybrid",
    "llamacpp",
    "llamacpp-managed",
    "llamaswap",
    "lmstudio",
    "localai",
    "minimax",
    "mistral",
    "moonshot",
    "morse",
    "neuralwatt",
    "ollama",
    "openai",
    "openai-codex-auth",
    "openai-compatible",
    "opencode-free",
    "opencode-go",
    "opencode-zen",
    "openllm",
    "openrouter",
    "perplexity",
    "requesty",
    "synthetic",
    "together",
    "vertex-ai",
    "vllm",
    "xai",
    "zai",
}


def test_bundled_catalog_matches_the_golden_set() -> None:
    assert set(load_catalog()) == EXPECTED_IDS
    assert len(EXPECTED_IDS) >= 40  # the product promises 30+ providers


def test_every_tier_is_populated() -> None:
    catalog = load_catalog().values()
    tiers = {tier: 0 for tier in ("A", "B", "C")}
    for spec in catalog:
        tiers[spec.tier] += 1
    assert all(count for count in tiers.values()), tiers


def test_tier_c_entries_are_off_by_default() -> None:
    for spec in load_catalog().values():
        assert spec.off_by_default is (spec.tier == "C")


def test_local_providers_need_no_key() -> None:
    for provider_id in ("ollama", "lmstudio", "vllm", "localai"):
        spec = get_spec(provider_id)
        assert spec.auth == "none"
        assert spec.api_key_env == ""


def test_text_only_providers_are_flagged() -> None:
    assert get_spec("deepseek").vision == "no"
    assert get_spec("cerebras").vision == "no"
    assert get_spec("perplexity").vision == "no"
    assert get_spec("openai").vision == "yes"
