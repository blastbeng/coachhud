"""The capability inventory gate: every claim points at a test that exists.

``tests/qa/capabilities.yaml`` is the product's own ledger. This gate keeps it honest
instead of trusting it:

* every entry is well formed and its id is unique;
* every proving test exists — a pytest node is resolved against the file's own syntax tree,
  and a walkthrough step is resolved against the step names ``scripts/qa-walk.py`` records,
  so a renamed test or step is a red gate rather than a stale claim;
* anything that is not ``works`` names the GitHub issue that tracks it;
* the report prints the counts the session has to quote.
"""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / "tests" / "qa" / "capabilities.yaml"
WALK = ROOT / "scripts" / "qa-walk.py"

#: The only states the inventory understands, in the order the report prints them.
STATES = ("works", "partial", "broken", "missing")


def inventory() -> list[dict[str, object]]:
    """Load the YAML inventory once per test module."""
    payload = yaml.safe_load(INVENTORY.read_text(encoding="utf-8"))
    assert isinstance(payload, list), "the inventory is a list of entries"
    return payload


def _defined_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


def _walk_steps() -> set[str]:
    """Return the step names the walkthrough records, read from its own source."""
    tree = ast.parse(WALK.read_text(encoding="utf-8"), filename=str(WALK))
    steps: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute) or node.func.attr != "record":
            continue
        if node.args and isinstance(node.args[0], ast.Constant):
            steps.add(str(node.args[0].value))
    return steps


def _resolves(reference: str, walk_steps: set[str]) -> str:
    """Return why ``reference`` does not resolve, or an empty string when it does."""
    if reference.startswith("scripts/qa-walk.py#"):
        step = reference.split("#", 1)[1]
        if step in walk_steps:
            return ""
        return f"the walkthrough records no step {step!r}"
    if "::" not in reference:
        return "a test reference is file.py::test_name or scripts/qa-walk.py#step"
    path_text, name = reference.split("::", 1)
    path = ROOT / path_text
    if not path.is_file():
        return f"{path_text} does not exist"
    if name not in _defined_functions(path):
        return f"{path_text} defines no {name}"
    return ""


def test_every_entry_is_well_formed() -> None:
    entries = inventory()
    assert entries, "the inventory is empty"
    seen: set[str] = set()
    for entry in entries:
        missing = {"id", "name", "milestone", "state", "tests"} - set(entry)
        assert not missing, f"{entry.get('id', entry)}: missing {sorted(missing)}"
        identifier = str(entry["id"])
        assert identifier not in seen, f"{identifier}: duplicate id"
        seen.add(identifier)
        assert str(entry["state"]) in STATES, f"{identifier}: unknown state {entry['state']!r}"
        assert str(entry["name"]).strip(), f"{identifier}: empty name"
        assert str(entry["milestone"]).strip(), f"{identifier}: empty milestone"


def test_every_proving_test_exists() -> None:
    steps = _walk_steps()
    broken: list[str] = []
    for entry in inventory():
        references = entry.get("tests") or []
        assert isinstance(references, list) and references, f"{entry['id']}: no proving test"
        for reference in references:
            reason = _resolves(str(reference), steps)
            if reason:
                broken.append(f"{entry['id']}: {reference}: {reason}")
    assert not broken, "capabilities point at tests that do not exist:\n" + "\n".join(broken)


def test_anything_not_working_names_its_issue() -> None:
    unaccounted = [
        str(entry["id"])
        for entry in inventory()
        if str(entry["state"]) != "works" and not entry.get("issue")
    ]
    assert not unaccounted, (
        "a capability that is not `works` must name the issue tracking it: "
        + ", ".join(unaccounted)
    )


def test_the_report_counts_every_state() -> None:
    entries = inventory()
    counts = {state: sum(1 for entry in entries if entry["state"] == state) for state in STATES}
    assert sum(counts.values()) == len(entries)
    print(
        "qa: {n} capabilities, {works} works, {partial} partial, {broken} broken, "
        "{missing} missing".format(n=len(entries), **counts)
    )


def test_the_default_on_tools_are_inventoried() -> None:
    """Search and memory ship on, so the inventory cannot quietly lose them."""
    identifiers = {str(entry["id"]) for entry in inventory()}
    assert {
        "tools.per_request_toggles",
        "tools.needs_setup",
        "memory.autocapture_and_browser",
    } <= identifiers
