"""release-check.py reads tags and Conventional Commits, and answers one question.

The script is exercised against a throwaway git repository, so the verdict never
depends on this checkout's own history: tagged/unreleased, feat vs fix, a breaking
change, no tag at all, a dirty tree and a tag that is not an ancestor of HEAD.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release-check.py"


@pytest.fixture(scope="module")
def release_check():
    spec = importlib.util.spec_from_file_location("release_check", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # A dataclass resolves its own module through sys.modules: register it first.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def make_repo(tmp_path: Path, *subjects: str, tag: str | None = None) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--initial-branch", "main")
    git(repo, "config", "user.email", "release-check@example.invalid")
    git(repo, "config", "user.name", "release check")
    (repo / "file.txt").write_text("one\n", encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-m", "chore: initial")
    if tag is not None:
        git(repo, "tag", tag)
    for index, subject in enumerate(subjects):
        path = repo / f"file-{index}.txt"
        path.write_text(f"{index}\n", encoding="utf-8")
        git(repo, "add", path.name)
        git(repo, "commit", "-m", subject)
    return repo


def test_no_tag_means_the_first_release_is_due(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat: the first thing")
    report = release_check.build(repo)
    assert report.tag is None
    assert report.due is True
    assert report.version == "0.1.0"


def test_a_feat_since_the_tag_bumps_the_minor(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(capture): a new backend", tag="v1.1.0")
    report = release_check.build(repo)
    assert report.tag == "v1.1.0"
    assert report.due is True
    assert report.version == "1.2.0"


def test_a_fix_alone_bumps_the_patch(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "fix(search): needs-setup state", tag="v1.1.0")
    report = release_check.build(repo)
    assert report.version == "1.1.1"


def test_a_breaking_change_bumps_the_major(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(config)!: drop the old key", tag="v1.1.0")
    report = release_check.build(repo)
    assert report.version == "2.0.0"


def test_a_breaking_feat_before_one_stays_in_the_zero_series(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(config)!: drop the old key", tag="v0.7.0")
    assert release_check.build(repo).version == "0.8.0"


def test_a_breaking_fix_before_one_bumps_the_patch(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "fix(api)!: tighten the schema", tag="v0.7.0")
    assert release_check.build(repo).version == "0.7.1"


def test_one_point_zero_is_only_cut_by_finalize(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat!: breaking", tag="v0.9.0")
    assert release_check.build(repo).version == "0.10.0"
    assert release_check.build(repo, finalize="1.0.0").version == "1.0.0"


def test_an_old_tag_with_commits_is_a_stale_pipeline(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(ui): a tab", tag="v0.1.0")
    tag_time = release_check.commit_timestamp("v0.1.0", repo)
    fresh = release_check.build(repo, now=tag_time + 5 * 86400)
    assert fresh.stale_reasons == []
    stale = release_check.build(repo, now=tag_time + 15 * 86400)
    assert any("days old" in reason for reason in stale.stale_reasons)


def test_too_many_commits_since_the_tag_block_the_session(release_check, tmp_path, capsys) -> None:
    subjects = [f"chore: tweak {index}" for index in range(41)]
    repo = make_repo(tmp_path, *subjects, tag="v0.1.0")
    report = release_check.build(repo)
    assert any("commits since v0.1.0" in reason for reason in report.stale_reasons)
    assert release_check.main(["--repo", str(repo)]) == release_check.EXIT_ERROR
    assert "stale release pipeline" in capsys.readouterr().err


def test_a_fresh_tag_without_commits_is_not_stale(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, tag="v0.1.0")
    report = release_check.build(repo)
    assert report.stale_reasons == []


def test_docs_only_commits_are_not_due(release_check, tmp_path, capsys) -> None:
    repo = make_repo(tmp_path, "docs: a page", "chore(ci): a workflow", tag="v1.1.0")
    assert release_check.build(repo).due is False
    assert release_check.main(["--repo", str(repo)]) == release_check.EXIT_NOT_DUE
    captured = capsys.readouterr()
    assert "not due" in captured.out
    assert "no feat/fix/perf commit since v1.1.0" in captured.err


def test_a_dirty_tree_blocks_a_due_release(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(ui): a tab", tag="v1.1.0")
    (repo / "file.txt").write_text("changed\n", encoding="utf-8")
    assert release_check.main(["--repo", str(repo)]) == release_check.EXIT_ERROR


def test_a_clean_due_release_returns_zero(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(ui): a tab", tag="v1.1.0")
    assert release_check.main(["--repo", str(repo)]) == release_check.EXIT_DUE


def test_finalize_must_be_newer_than_the_tag(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, "feat(ui): a tab", tag="v0.7.0")
    assert release_check.build(repo, finalize="1.0.0").version == "1.0.0"
    with pytest.raises(release_check.ReleaseCheckError):
        release_check.build(repo, finalize="0.6.0")


def test_a_tag_from_another_branch_is_an_error(release_check, tmp_path) -> None:
    repo = make_repo(tmp_path, tag="v0.1.0")
    git(repo, "checkout", "-b", "other")
    (repo / "other.txt").write_text("other\n", encoding="utf-8")
    git(repo, "add", "other.txt")
    git(repo, "commit", "-m", "feat: elsewhere")
    git(repo, "tag", "v0.2.0")
    git(repo, "checkout", "main")
    with pytest.raises(release_check.ReleaseCheckError):
        release_check.build(repo)


def test_classify_reads_the_conventional_prefix(release_check) -> None:
    assert release_check.classify("feat(ui): a tab") == "feat"
    assert release_check.classify("fix: a bug") == "fix"
    assert release_check.classify("Merge pull request #1") == "other"
    assert release_check.is_breaking("feat(api)!: break") is True
    assert release_check.is_breaking("feat(api): keep") is False
