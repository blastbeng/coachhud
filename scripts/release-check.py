#!/usr/bin/env python3
"""Decide whether a release is due, from the last tag and the commits since it.

The rule is deterministic and offline: a release is DUE when at least one commit
since the newest ``vX.Y.Z`` tag is ``feat:``, ``fix:`` or ``perf:``. Before 1.0.0
the version is computed, never chosen: any ``feat:`` bumps the minor, anything else
bumps the patch; even a ``!`` breaking marker stays in 0.x.y. ``--finalize X.Y.Z``
is the one explicit exception — it is how 1.0.0 is cut — and refuses to run when
the tag and pyproject disagree with it. A last tag more than 40 commits or more
than 14 days behind while commits keep landing is a STALE pipeline and an error.

This script is not part of ``make check``: it answers one question, on demand, and
prints the answer. Exit codes follow the project convention: ``0`` due, ``3`` not
due (with the reason on stderr), ``1`` error.

    python scripts/release-check.py                 # the question
    python scripts/release-check.py --finalize 1.0.0  # the explicit release
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG_GLOB = "v*"
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
CONVENTIONAL = re.compile(r"^(?P<type>[a-zA-Z]+)(?:\([^)]*\))?(?P<breaking>!)?: ")
#: Commit types that make a release worth cutting, in the order they are reported.
RELEASE_TYPES = ("feat", "fix", "perf")
#: A last tag further behind than this while commits keep landing is a broken pipeline.
STALE_COMMITS = 40
STALE_DAYS = 14
EXIT_DUE = 0
EXIT_ERROR = 1
EXIT_NOT_DUE = 3


class ReleaseCheckError(RuntimeError):
    """Something the script cannot decide on its own: a git failure, a bad version."""


def git(*args: str, repo: Path = ROOT) -> str:
    """Run one git command and return its stdout, with a typed failure otherwise."""
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:  # pragma: no cover - git missing from the machine
        raise ReleaseCheckError(f"cannot run git: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise ReleaseCheckError(f"git {' '.join(args)} failed: {detail}")
    return completed.stdout


def parse_version(text: str) -> tuple[int, int, int]:
    """Parse ``X.Y.Z`` (an optional leading ``v`` is dropped)."""
    match = SEMVER.fullmatch(text.strip().lstrip("v"))
    if match is None:
        raise ReleaseCheckError(f"{text!r} is not a semantic version (expected X.Y.Z)")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def latest_tag(repo: Path = ROOT) -> str | None:
    """Return the newest version tag, or None when the repository has none yet."""
    listed = git("tag", "--list", TAG_GLOB, "--sort=-v:refname", repo=repo).split()
    for candidate in listed:
        try:
            parse_version(candidate)
        except ReleaseCheckError:
            continue  # a tag that is not a version is not a release
        return candidate
    return None


def commit_timestamp(tag: str, repo: Path = ROOT) -> int:
    """Return the committer timestamp of the commit a tag points at."""
    return int(git("log", "-1", "--format=%ct", tag, repo=repo).strip())


def commits_since(tag: str | None, repo: Path = ROOT) -> list[str]:
    """Return the subjects of the commits after ``tag`` (all of them when untagged)."""
    revision = f"{tag}..HEAD" if tag else "HEAD"
    output = git("log", "--format=%s", revision, repo=repo)
    return [line.strip() for line in output.splitlines() if line.strip()]


def classify(subject: str) -> str:
    """Return the Conventional Commit type of a subject, or ``other``."""
    match = CONVENTIONAL.match(subject)
    if match is None:
        return "other"
    return match.group("type").lower()


def is_breaking(subject: str) -> bool:
    """Say whether a subject carries the Conventional Commits ``!`` marker."""
    match = CONVENTIONAL.match(subject)
    return bool(match and match.group("breaking"))


def next_version(tag: str | None, subjects: list[str]) -> str:
    """Compute the version a release would carry, mechanically.

    Before 1.0.0 the bump never leaves the 0.x.y series: a breaking marker does
    not jump to 1.0.0 (that needs the explicit ``--finalize 1.0.0``).
    """
    if tag is None:
        return "0.1.0"
    major, minor, patch = parse_version(tag)
    kinds = {classify(subject) for subject in subjects}
    if major == 0:
        if "feat" in kinds:
            return f"{major}.{minor + 1}.0"
        return f"{major}.{minor}.{patch + 1}"
    if any(is_breaking(subject) for subject in subjects):
        return f"{major + 1}.0.0"
    if "feat" in kinds:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def dirty_paths(repo: Path = ROOT) -> list[str]:
    """Return the uncommitted paths, tracked or not."""
    output = git("status", "--porcelain", repo=repo)
    return [line for line in output.splitlines() if line.strip()]


def is_ancestor_of_head(tag: str, repo: Path = ROOT) -> bool:
    """Say whether every tag is reachable from HEAD (a tag on another branch is not)."""
    completed = subprocess.run(
        ["git", "merge-base", "--is-ancestor", tag, "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode == 0


@dataclass
class Report:
    """Everything the decision rests on, so the caller can print or assert it."""

    tag: str | None
    subjects: list[str] = field(default_factory=list)
    dirty: list[str] = field(default_factory=list)
    finalize: str | None = None
    tag_timestamp: int | None = None
    now: float = field(default_factory=time.time)

    @property
    def stale_reasons(self) -> list[str]:
        """Why the release pipeline looks stale, empty when it is healthy.

        Commits landing more than 40 commits or more than 14 days after the last
        tag means a release that should have shipped did not.
        """
        if self.tag is None or not self.subjects:
            return []
        reasons: list[str] = []
        if len(self.subjects) > STALE_COMMITS:
            reasons.append(f"{len(self.subjects)} commits since {self.tag} (limit {STALE_COMMITS})")
        if self.tag_timestamp is not None:
            age_days = max(0.0, (self.now - self.tag_timestamp) / 86400)
            if age_days > STALE_DAYS:
                reasons.append(f"{self.tag} is {age_days:.1f} days old (limit {STALE_DAYS})")
        return reasons

    @property
    def counts(self) -> dict[str, int]:
        counts = {name: 0 for name in (*RELEASE_TYPES, "other")}
        for subject in self.subjects:
            kind = classify(subject)
            counts[kind if kind in counts else "other"] += 1
        return counts

    @property
    def due(self) -> bool:
        """A release is due when a feat, fix or perf commit is unreleased."""
        return any(self.counts[name] for name in RELEASE_TYPES)

    @property
    def version(self) -> str:
        """The version the release would carry, or the one being finalized."""
        return self.finalize or next_version(self.tag, self.subjects)

    def reasons(self) -> list[str]:
        """Return the release-worthy commits, newest first, capped for readability."""
        chosen = [
            subject
            for subject in self.subjects
            if classify(subject) in RELEASE_TYPES or is_breaking(subject)
        ]
        return chosen[:10]


def build(repo: Path = ROOT, finalize: str | None = None, now: float | None = None) -> Report:
    """Collect the facts a decision needs from one repository."""
    tag = latest_tag(repo)
    if tag is not None and not is_ancestor_of_head(tag, repo):
        raise ReleaseCheckError(
            f"{tag} is not an ancestor of HEAD: tag the branch you released from"
        )
    report = Report(
        tag=tag,
        subjects=commits_since(tag, repo),
        dirty=dirty_paths(repo),
        tag_timestamp=commit_timestamp(tag, repo) if tag is not None else None,
        now=time.time() if now is None else now,
    )
    if finalize is not None:
        target = parse_version(finalize)  # raises on a malformed version
        if tag is not None and target <= parse_version(tag):
            raise ReleaseCheckError(f"--finalize {finalize} is not newer than the last tag {tag}")
        report.finalize = finalize.lstrip("v")
    return report


def print_report(report: Report) -> None:
    """Print the facts and the verdict, one line each."""
    counts = report.counts
    since = f"since {report.tag}" if report.tag else "in the whole history"
    print(f"release-check: last tag {report.tag or '(none)'}")
    print(
        "release-check: "
        f"{len(report.subjects)} commits {since} "
        f"({', '.join(f'{name} {counts[name]}' for name in (*RELEASE_TYPES, 'other'))})"
    )
    for subject in report.reasons():
        print(f"release-check:   * {subject}")
    for reason in report.stale_reasons:
        print(f"release-check: STALE — {reason}")
    if report.dirty:
        print(f"release-check: working tree has {len(report.dirty)} uncommitted path(s)")


def main(argv: list[str] | None = None, repo: Path = ROOT) -> int:
    """Answer the question and return the project exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--finalize",
        metavar="VERSION",
        help="cut this exact version instead of the computed one (1.0.0 is the only one)",
    )
    parser.add_argument(
        "--repo",
        default=str(repo),
        help="repository to inspect (default: the checkout this script lives in)",
    )
    args = parser.parse_args(argv)

    try:
        report = build(Path(args.repo), finalize=args.finalize)
    except ReleaseCheckError as exc:
        print(f"release-check: {exc}", file=sys.stderr)
        return EXIT_ERROR

    print_report(report)

    if report.stale_reasons:
        reason = "; ".join(report.stale_reasons)
        print(
            f"release-check: stale release pipeline — {reason}; "
            "cut the release before doing anything else",
            file=sys.stderr,
        )
        return EXIT_ERROR

    if not report.due:
        reason = "no feat/fix/perf commit " + (
            f"since {report.tag}" if report.tag else "in the history"
        )
        print(f"release-check: not due — {reason}")
        print(f"release-check: {reason}", file=sys.stderr)
        return EXIT_NOT_DUE

    if report.dirty:
        print(
            "release-check: due, but the working tree is dirty — commit or stash first",
            file=sys.stderr,
        )
        return EXIT_ERROR

    if report.finalize is not None:
        print(f"release-check: due — finalizing {report.version} (explicit)")
    else:
        print(f"release-check: due — {report.reasons()[0]!r} and the rest")
        print(f"release-check: next version v{report.version} (scripts/bump.py {report.version})")
    return EXIT_DUE


if __name__ == "__main__":
    sys.exit(main())
