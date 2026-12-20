"""The documentation alignment gate has to work, not just exist.

Two kinds of proof: the unit tests below drive each check against a miniature tree so a
regression in the gate itself is caught, and one test runs the real script over the real
repository, because a gate that is green only on fixtures proves nothing.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "docs-check.py"


@pytest.fixture(scope="module")
def docs_check():
    spec = importlib.util.spec_from_file_location("docs_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # The dataclass in the script resolves its annotations through sys.modules.
    sys.modules["docs_check"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path, monkeypatch, docs_check):
    """A miniature checkout: docs/, mkdocs.yml, Makefile and README, nothing else."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "mkdocs.yml").write_text("nav:\n  - Home: index.md\n", encoding="utf-8")
    (tmp_path / "docs" / "index.md").write_text("# Home\n", encoding="utf-8")
    (tmp_path / "Makefile").write_text("check:\n\t@true\n", encoding="utf-8")
    monkeypatch.setattr(docs_check, "ROOT", tmp_path)
    monkeypatch.setattr(docs_check, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(docs_check, "MKDOCS", tmp_path / "mkdocs.yml")
    return tmp_path


def test_repository_is_aligned() -> None:
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "0 problem(s)" in completed.stdout


def test_nav_reports_a_page_that_the_site_does_not_publish(docs_check, tree) -> None:
    (tree / "docs" / "orphan.md").write_text("# Orphan\n", encoding="utf-8")
    problems = docs_check.check_nav()
    assert any("not in the mkdocs nav" in problem.reason for problem in problems)
    assert any(problem.path == "docs/orphan.md" for problem in problems)


def test_nav_reports_an_entry_without_a_page(docs_check, tree) -> None:
    (tree / "mkdocs.yml").write_text(
        "nav:\n  - Home: index.md\n  - Gone: gone.md\n", encoding="utf-8"
    )
    problems = docs_check.check_nav()
    assert any("nav entry does not exist" in problem.reason for problem in problems)


def test_nav_reports_a_translation_without_its_english_page(docs_check, tree) -> None:
    (tree / "docs" / "only.it.md").write_text("# Solo\n", encoding="utf-8")
    problems = docs_check.check_nav()
    assert any("translation has no English page" in problem.reason for problem in problems)


def test_links_resolve_locally_and_skip_external_and_code(docs_check, tree) -> None:
    page = tree / "docs" / "page.md"
    page.write_text(
        "\n".join(
            [
                "# Page",
                "[good](index.md) [anchor](#page) [web](https://example.invalid/x)",
                "![shot](shot.png)",
                "[broken](missing.md)",
                "```",
                "[inside a fence](also-missing.md)",
                "```",
            ]
        ),
        encoding="utf-8",
    )
    (tree / "docs" / "shot.png").write_bytes(b"png")
    problems = docs_check.check_links()
    reasons = [problem.reason for problem in problems]
    assert any("missing.md" in reason for reason in reasons)
    assert not any("index.md" in reason for reason in reasons)
    assert not any("also-missing.md" in reason for reason in reasons)


def test_config_key_shapes_are_accepted_and_unknown_ones_are_not(docs_check) -> None:
    paths = {"search.enabled", "delivery.toast_corner", "profiles.game", "tts.voices"}
    assert docs_check._config_key_exists("search.enabled", paths)
    assert docs_check._config_key_exists("delivery.toast_*", paths)
    assert docs_check._config_key_exists("tts.voices.de-DE", paths)
    assert docs_check._config_key_exists("profiles.<name>.game", paths)
    assert not docs_check._config_key_exists("search.nosuchkey", paths)


def test_file_names_are_not_configuration_keys(docs_check) -> None:
    keys = docs_check._documented_config_keys("the file `memory.db` and the key `memory.enabled`")
    assert [token for _, token in keys] == ["memory.enabled"]


def test_a_module_constant_is_not_a_configuration_key(docs_check) -> None:
    keys = docs_check._documented_config_keys(
        "one constant (`capture.grabbers.DEFAULT_MAX_WIDTH`) and the key `capture.max_width`"
    )
    assert [token for _, token in keys] == ["capture.max_width"]


def test_a_backticked_assignment_with_spaces_is_still_checked(docs_check) -> None:
    keys = docs_check._documented_config_keys(
        "sets `delivery.tts_engine = provider` and `delivery.tts_backend = openai`"
    )
    assert [token for _, token in keys] == ["delivery.tts_engine", "delivery.tts_backend"]


def test_prose_references_flag_a_dead_flag_script_and_make_target(
    docs_check, monkeypatch, tree
) -> None:
    page = tree / "docs" / "page.md"
    page.write_text(
        "\n".join(
            [
                "# Page",
                "```sh",
                "coachhud --not-a-flag",
                "make not-a-target",
                "scripts/not-a-script.py",
                "```",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])
    reasons = [problem.reason for problem in docs_check.check_prose_references()]
    assert any("CLI flag does not exist: --not-a-flag" in reason for reason in reasons)
    assert any("make target does not exist: not-a-target" in reason for reason in reasons)
    assert any("script does not exist: scripts/not-a-script.py" in reason for reason in reasons)


def test_prose_references_accept_a_real_invocation(docs_check, monkeypatch, tree) -> None:
    page = tree / "docs" / "page.md"
    page.write_text(
        "```sh\ncoachhud --doctor --live --search\nmake check\n```\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])
    # `make check` exists in the miniature Makefile and the flags exist in the real parser.
    assert docs_check.check_prose_references() == []


def test_a_catalogue_key_quoted_in_prose_is_not_a_configuration_key(
    docs_check, monkeypatch, tree
) -> None:
    """`mcp.saved` starts with a real section and is an interface string, not a setting."""
    page = tree / "docs" / "page.md"
    page.write_text(
        "\n".join(
            [
                "# Page",
                "The plural key `mcp.saved` and its sibling `mcp.saved_one`.",
                "A setting that does not exist: `mcp.not_a_setting`",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])

    reasons = [problem.reason for problem in docs_check.check_prose_references()]

    assert not any("mcp.saved" in reason for reason in reasons if "catalogue" not in reason)
    assert any("mcp.not_a_setting" in reason for reason in reasons)


def test_a_capability_id_quoted_in_prose_is_not_a_configuration_key(
    docs_check, monkeypatch, tree
) -> None:
    """`delivery.overlay_anchoring` starts with a real section and is a capability, not a setting."""
    inventory = tree / "tests" / "qa" / "capabilities.yaml"
    inventory.parent.mkdir(parents=True)
    inventory.write_text("- id: delivery.overlay_anchoring\n  state: partial\n", encoding="utf-8")
    page = tree / "docs" / "page.md"
    page.write_text(
        "\n".join(
            [
                "# Page",
                "The inventory calls it `delivery.overlay_anchoring` and tracks it in an issue.",
                "A setting that does not exist: `delivery.not_a_setting`",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])

    reasons = [problem.reason for problem in docs_check.check_prose_references()]

    assert not any("delivery.overlay_anchoring" in reason for reason in reasons)
    assert any("delivery.not_a_setting" in reason for reason in reasons)


def test_changelog_archive_is_not_held_to_the_current_schema(docs_check, tree) -> None:
    changelog = tree / "CHANGELOG.md"
    changelog.write_text(
        "\n".join(
            [
                "# Changelog",
                "## [Unreleased]",
                "## [2.0.0] - 2026-01-01",
                "current: `search.enabled`",
                "## [1.0.0] - 2025-01-01",
                "historical: `profiles.<name>.memory`",
            ]
        ),
        encoding="utf-8",
    )
    assert "profiles.<name>.memory" not in docs_check._current_text(changelog)


def test_readme_provider_count_is_checked_against_the_catalog(
    docs_check, monkeypatch, tree
) -> None:
    from coachhud.catalog import load_catalog

    (tree / ".github" / "workflows").mkdir(parents=True)
    (tree / ".github" / "workflows" / "build.yml").write_text("name: Build\n", encoding="utf-8")
    wrong = len(load_catalog()) + 7
    (tree / "README.md").write_text(
        f"# CoachHUD\n\n- **{wrong} providers.**\n\n## Languages\n\n| `en` | English | 100% | 1 |\n\n## Next\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "ROOT", tree)
    reasons = [problem.reason for problem in docs_check._readme_statements()]
    assert any("catalog has" in reason for reason in reasons)


def test_a_home_page_counting_the_catalogue_wrong_is_reported(
    docs_check, monkeypatch, tree
) -> None:
    """The site repeated "44 providers" over a catalog of 45 for two releases.

    ``README.md`` was checked and the two home pages were not, so the same claim was
    true on one page and false on the other. The count is read from the catalog now, in
    both languages, and the English page is not exempt.
    """
    from coachhud.catalog import load_catalog

    wrong = len(load_catalog()) + 3
    (tree / "docs" / "index.md").write_text(
        f"# CoachHUD\n\n- **{wrong} providers, one data file each.**\n", encoding="utf-8"
    )
    (tree / "docs" / "index.it.md").write_text(
        f"# CoachHUD\n\n| **Multi-provider** | {wrong + 1} provider come file di dati. |\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "ROOT", tree)
    reasons = [problem.reason for problem in docs_check.check_home_counts()]
    assert any("catalog has" in reason for reason in reasons)
    assert {problem.path for problem in docs_check.check_home_counts()} == {
        "docs/index.md",
        "docs/index.it.md",
    }


def test_the_home_pages_agree_with_the_catalog_in_this_repository(docs_check) -> None:
    assert docs_check.check_home_counts() == []


def test_a_stale_interface_catalogue_count_is_reported(docs_check, monkeypatch, tree) -> None:
    """README and both home pages said "Eight interface catalogues" over fourteen shipped."""
    from coachhud.i18n import PSEUDO_LOCALE, available_languages

    shipped = len([code for code in available_languages() if code != PSEUDO_LOCALE])
    assert shipped != 8
    (tree / "README.md").write_text(
        "# CoachHUD\n\n- **Eight interface catalogues**, all complete.\n", encoding="utf-8"
    )
    (tree / "docs" / "index.md").write_text(
        "# CoachHUD\n\n- **Eight interface catalogues** — all languages.\n", encoding="utf-8"
    )
    (tree / "docs" / "index.it.md").write_text(
        "# CoachHUD\n\n- **Otto cataloghi d'interfaccia** — tutte le lingue.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "ROOT", tree)
    problems = docs_check.check_home_counts()
    assert {problem.path for problem in problems} == {
        "README.md",
        "docs/index.md",
        "docs/index.it.md",
    }
    assert all("interface catalogues" in problem.reason for problem in problems)


def test_a_getting_started_page_counting_the_catalogue_wrong_is_reported(
    docs_check, monkeypatch, tree
) -> None:
    """Getting started spells the catalogue size in another unit and drifted too."""
    from coachhud.catalog import load_catalog

    wrong = len(load_catalog()) - 1
    (tree / "docs" / "getting-started.md").write_text(
        f"# Getting started\n\n| Providers | {wrong} catalog entries | — |\n", encoding="utf-8"
    )
    (tree / "docs" / "getting-started.it.md").write_text(
        f"# Per iniziare\n\n| Provider | {wrong} voci di catalogo | — |\n", encoding="utf-8"
    )
    monkeypatch.setattr(docs_check, "ROOT", tree)
    problems = [
        problem for problem in docs_check.check_home_counts() if "catalog has" in problem.reason
    ]
    assert {problem.path for problem in problems} == {
        "docs/getting-started.md",
        "docs/getting-started.it.md",
    }


def test_a_home_page_with_the_retired_capture_fallback_is_reported(docs_check, tree) -> None:
    """Both home pages still called `mss` the missing-library fallback after the README moved on."""
    (tree / "docs" / "index.md").write_text(
        "# CoachHUD\n\n`mss` as the fallback when the capture library is missing.\n",
        encoding="utf-8",
    )
    (tree / "docs" / "index.it.md").write_text(
        "# CoachHUD\n\n`mss` come ripiego quando la libreria di cattura manca.\n",
        encoding="utf-8",
    )
    problems = docs_check.check_home_mirror()
    capture = [problem for problem in problems if "Wayland desktop portal" in problem.reason]
    assert {problem.path for problem in capture} == {"docs/index.md", "docs/index.it.md"}


def test_a_home_page_missing_the_local_model_claims_is_reported(docs_check, tree) -> None:
    """The bundled provider, GPU policy and offline parity were absent from both home pages."""
    (tree / "docs" / "index.md").write_text(
        "# CoachHUD\n\nCapture via the Wayland portal and `llama-server`.\n", encoding="utf-8"
    )
    (tree / "docs" / "index.it.md").write_text(
        "# CoachHUD\n\nCattura dal portale Wayland e `llama-server`.\n", encoding="utf-8"
    )
    problems = docs_check.check_home_mirror()
    missing = [problem for problem in problems if "claim the README makes" in problem.reason]
    assert {problem.path for problem in missing} == {"docs/index.md", "docs/index.it.md"}
    assert any("CPU-only" in problem.reason for problem in missing)
    assert any("Parità offline" in problem.reason for problem in missing)


def test_the_home_pages_mirror_the_readme_in_this_repository(docs_check) -> None:
    assert docs_check.check_home_mirror() == []
    assert "mirror" in docs_check.CHECKS


def test_a_page_calling_an_enabled_tool_opt_in_is_reported(docs_check, tree) -> None:
    """Search and memory are on by default: calling them opt-in is a stale page."""
    (tree / "docs" / "index.md").write_text(
        "# Home\n\n- **Opt-in web search.**\n", encoding="utf-8"
    )
    (tree / "docs" / "index.it.md").write_text(
        "# Home\n\n- **Memoria locale opzionale.**\n", encoding="utf-8"
    )
    problems = docs_check.check_builtin_default_claims()
    assert {problem.path for problem in problems} == {"docs/index.md", "docs/index.it.md"}
    assert all("defaults to true" in problem.reason for problem in problems)


def test_a_page_calling_autocapture_optional_is_reported(docs_check, tree) -> None:
    """``memory.autocapture`` is on by default: "if you turned it on" describes a different app."""
    (tree / "docs" / "troubleshooting.md").write_text(
        "# Troubleshooting\n\nNothing is written without `memory.autocapture`, if you turned it on.\n",
        encoding="utf-8",
    )
    (tree / "docs" / "troubleshooting.it.md").write_text(
        "# Problemi\n\nNulla viene scritto senza `memory.autocapture`, se l'hai attivato.\n",
        encoding="utf-8",
    )
    problems = docs_check.check_builtin_default_claims()
    assert {problem.path for problem in problems} == {
        "docs/troubleshooting.md",
        "docs/troubleshooting.it.md",
    }
    assert all("memory.autocapture" in problem.reason for problem in problems)


def test_the_pages_describe_the_builtin_defaults_as_they_are_in_this_repository(docs_check) -> None:
    assert docs_check.check_builtin_default_claims() == []
    assert "defaults" in docs_check.CHECKS


def _walkthrough(docs_check, count: int | None = None, labels: list[str] | None = None) -> str:
    """One getting-started paragraph that introduces the settings screens."""
    from coachhud.i18n import load_catalog
    from coachhud.ui.sections import SECTION_KEYS

    catalog = load_catalog("en")
    names = labels if labels is not None else [catalog[f"tab.{key}"] for key in SECTION_KEYS]
    shown = len(SECTION_KEYS) if count is None else count
    return (
        "The window opens on the daily surface. "
        f"{shown} settings screens sit behind one **Settings** button — "
        + ", ".join(f"**{name}**" for name in names)
        + " — and **Save** writes the configuration.\n"
    )


def test_a_stale_schema_version_in_a_sample_configuration_is_reported(docs_check, tree) -> None:
    """The sample shape of ``config.toml`` must name the version this release writes."""
    from coachhud.config.schema import SCHEMA_VERSION

    page = tree / "docs" / "configuration" / "index.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        f'```toml\nschema_version = {SCHEMA_VERSION - 1}\nactive_profile = "default"\n```\n',
        encoding="utf-8",
    )
    reasons = [problem.reason for problem in docs_check.check_schema_samples()]
    assert any(f"schema_version = {SCHEMA_VERSION - 1}" in reason for reason in reasons)


def test_a_current_schema_version_in_a_sample_configuration_passes(docs_check, tree) -> None:
    from coachhud.config.schema import SCHEMA_VERSION

    page = tree / "docs" / "configuration" / "index.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(f"```toml\nschema_version = {SCHEMA_VERSION}\n```\n", encoding="utf-8")
    assert docs_check.check_schema_samples() == []


def test_the_section_list_loads_where_qt_has_no_libraries() -> None:
    """The docs gate runs on the Linux runner, where PySide6 imports and its libraries do not.

    The check imports the section list to compare the walkthrough against it, so a list that
    lived in the dialog module turned the whole ``docs`` job red at the import, before a
    single page was read. The subprocess blocks the Qt packages and proves the list is data.
    """
    code = (
        "import sys\n"
        "for name in ('PySide6', 'PySide6.QtCore', 'PySide6.QtWidgets'):\n"
        "    sys.modules[name] = None\n"
        "from coachhud.ui.sections import SECTION_GROUPS, SECTION_KEYS\n"
        "assert SECTION_KEYS == tuple(key for _label, keys in SECTION_GROUPS for key in keys)\n"
        "print(len(SECTION_KEYS))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    assert int(completed.stdout.strip()) > 0


def test_the_walk_names_every_settings_screen(docs_check, tree) -> None:
    (tree / "docs" / "getting-started.md").write_text(_walkthrough(docs_check), encoding="utf-8")
    assert docs_check.check_settings_screens() == []


def test_a_stale_settings_screen_count_is_reported(docs_check, tree) -> None:
    page = tree / "docs" / "getting-started.md"
    page.write_text(_walkthrough(docs_check, count=14), encoding="utf-8")
    reasons = [problem.reason for problem in docs_check.check_settings_screens()]
    assert any("claims 14 settings screens" in reason for reason in reasons)


def test_a_settings_screen_the_dialog_no_longer_builds_is_reported(docs_check, tree) -> None:
    page = tree / "docs" / "getting-started.md"
    page.write_text(_walkthrough(docs_check, labels=["Profiles", "Language"]), encoding="utf-8")
    reasons = [problem.reason for problem in docs_check.check_settings_screens()]
    assert any("the dialog builds" in reason for reason in reasons)


def test_a_flag_the_parser_accepts_and_no_page_names_is_reported(
    docs_check, tree, monkeypatch
) -> None:
    """The other direction of the reference check: a switch nobody wrote down is invisible.

    ``--safe-mode`` shipped in the parser and in no page for several releases, which is a
    recovery path a reader could not find. The gate has to fail on that, not only on a page
    that invents a flag that does not exist.
    """
    monkeypatch.setattr(docs_check, "_cli_flags", lambda: {"--help", "-h", "--made-up-switch"})
    problems = docs_check.check_cli_flags()
    assert [problem.reason for problem in problems] == ["CLI flag undocumented: --made-up-switch"]


def test_a_flag_named_anywhere_in_the_pages_passes(docs_check, tree, monkeypatch) -> None:
    monkeypatch.setattr(docs_check, "_cli_flags", lambda: {"--help", "--made-up-switch"})
    (tree / "docs" / "index.md").write_text(
        "# Home\n\nRun `coachhud --made-up-switch`.\n", encoding="utf-8"
    )
    assert docs_check.check_cli_flags() == []


def test_the_exception_list_holds_only_the_parsers_own_help(docs_check) -> None:
    """A growing exception list would turn the gate into decoration."""
    assert {"--help", "-h"} == docs_check.UNDOCUMENTED_FLAGS_ALLOWED


def test_every_flag_the_parser_accepts_is_documented_in_this_repository(docs_check) -> None:
    assert docs_check.check_cli_flags() == []


def test_versions_agree_in_this_repository(docs_check) -> None:
    assert docs_check.check_versions() == []


def test_a_page_naming_a_job_no_workflow_defines_is_reported(docs_check, tree, monkeypatch) -> None:
    workflows = tree / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("jobs:\n  quality:\n  test:\n", encoding="utf-8")
    (tree / "docs" / "qa.md").write_text("It runs in the `visual` job.\n", encoding="utf-8")
    monkeypatch.setattr(docs_check, "WORKFLOWS_DIR", workflows)
    problems = docs_check.check_workflow_jobs()
    assert any(problem.path == "docs/qa.md" for problem in problems), problems
    assert any("no workflow defines it" in problem.reason for problem in problems), problems


def test_a_qa_page_forgetting_a_ci_job_is_reported(docs_check, tree, monkeypatch) -> None:
    workflows = tree / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("jobs:\n  quality:\n  qa:\n", encoding="utf-8")
    page = tree / "docs" / "qa" / "index.md"
    page.parent.mkdir(parents=True)
    page.write_text("Check the `quality` job.\n", encoding="utf-8")
    monkeypatch.setattr(docs_check, "WORKFLOWS_DIR", workflows)
    problems = docs_check.check_workflow_jobs()
    assert any("omits the ci.yml job(s): qa" in problem.reason for problem in problems), problems


def test_the_workflow_jobs_the_pages_name_are_the_real_ones(docs_check) -> None:
    assert docs_check.check_workflow_jobs() == []


def test_a_stale_make_check_chain_is_reported(docs_check, tree, monkeypatch) -> None:
    (tree / "scripts").mkdir()
    (tree / "scripts" / "run_steps.py").write_text(
        'ORDER = [\n    "deps",\n    "i18n",\n    "lint",\n]\n', encoding="utf-8"
    )
    page = tree / "docs" / "index.md"
    page.write_text("```sh\nmake check  # deps → lint\n```\n", encoding="utf-8")
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])
    problems = docs_check.check_gate_chain()
    assert any(problem.path == "docs/index.md" for problem in problems), problems
    assert any("the make check chain is" in problem.reason for problem in problems), problems


def test_a_current_make_check_chain_passes(docs_check, tree, monkeypatch) -> None:
    (tree / "scripts").mkdir()
    (tree / "scripts" / "run_steps.py").write_text(
        'ORDER = [\n    "deps",\n    "i18n",\n    "lint",\n]\n', encoding="utf-8"
    )
    page = tree / "docs" / "index.md"
    page.write_text("```sh\nmake check  # deps → i18n → lint\n```\n", encoding="utf-8")
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page])
    assert docs_check.check_gate_chain() == []


def test_the_make_check_chain_in_the_pages_is_the_real_one(docs_check) -> None:
    assert docs_check.check_gate_chain() == []


def test_generated_pages_are_current(docs_check) -> None:
    assert docs_check.check_generated() == []


def test_a_page_promising_a_text_only_vision_fallback_is_reported(
    docs_check, tree, monkeypatch
) -> None:
    """A page claiming ``vision = "no"`` has its frame dropped describes a product that cannot exist."""
    page = tree / "docs" / "pipeline.md"
    page.write_text(
        "\n".join(
            [
                "# Pipeline",
                "## Text-only requests",
                'When the selected model declares `vision = "no"`, the frame is dropped before',
                "the request instead of being rejected by the provider.",
            ]
        ),
        encoding="utf-8",
    )
    italian = tree / "docs" / "pipeline.it.md"
    italian.write_text(
        'Quando il modello dichiara `vision = "no"`, il frame viene scartato prima dell\'invio.\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [page, italian])
    problems = docs_check.check_vision_claims()
    assert {problem.path for problem in problems} == {"docs/pipeline.md", "docs/pipeline.it.md"}
    assert all("typed refusal" in problem.reason for problem in problems)


def test_the_pages_do_not_promise_a_text_only_mode_in_this_repository(docs_check) -> None:
    assert docs_check.check_vision_claims() == []
    assert "vision" in docs_check.CHECKS


def test_exit_code_for_an_empty_tree_is_nothing_to_check(docs_check, tree, monkeypatch) -> None:
    monkeypatch.setattr(docs_check, "_tracked_markdown", lambda: [])
    assert docs_check.main([]) == docs_check.EXIT_NOTHING
