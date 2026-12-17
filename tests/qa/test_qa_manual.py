"""The manual pass is tracked, so an outstanding item is visible as outstanding.

The visual and interaction gates prove pixels and flows; they cannot prove a screen
reader, a real DPI, audible speech or a real compositor. ``tests/qa/manual.yaml`` records
those, next to the automated capabilities, with a state and — for anything that is not
``pass`` — the reason, verbatim. This gate keeps the record honest: the seven documented
items are the seven entries, a state is one of three, and a reason exists exactly when one
is owed.

The summary line is what the session report quotes: ``manual: <k>/<n> pass``.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
MANUAL = ROOT / "tests" / "qa" / "manual.yaml"
DOCS = ROOT / "docs" / "qa" / "index.md"

#: The pass the brief requires, in the order the page describes it. A name change here is
#: a deliberate act: an item that silently disappears is the failure this gate prevents.
REQUIRED = (
    "dpi_scaling",
    "overlay_over_a_window",
    "audible_tts",
    "portal_consent",
    "screen_reader",
    "minimum_size",
    "real_gameplay_cadence",
)

STATES = ("pass", "fail", "pending")

#: The one PENDING vocabulary the brief enumerates. A pending item quotes one of these
#: strings verbatim; invented prose is a defect, not a reason.
PENDING_REASONS = (
    "no game available",
    "other-os: down",
    "no model installed",
    "no footage available",
)


def items() -> list[dict[str, object]]:
    payload = yaml.safe_load(MANUAL.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), "the manual record is a mapping with `items`"
    entries = payload.get("items")
    assert isinstance(entries, list), "`items` is a list of entries"
    return entries


def summary() -> str:
    """Return the line the report quotes, e.g. ``manual: 0/7 pass, 7 pending``."""
    entries = items()
    passing = sum(1 for entry in entries if entry.get("state") == "pass")
    pending = sum(1 for entry in entries if entry.get("state") == "pending")
    failing = sum(1 for entry in entries if entry.get("state") == "fail")
    tail = f", {pending} pending" if pending else ""
    tail += f", {failing} FAIL" if failing else ""
    return f"manual: {passing}/{len(entries)} pass{tail}"


def test_the_record_covers_every_documented_item_once() -> None:
    ids = [str(entry.get("id")) for entry in items()]
    assert ids == list(REQUIRED), f"the manual record lists {ids}"


def test_every_item_has_a_valid_state_and_a_name() -> None:
    for entry in items():
        assert entry.get("state") in STATES, f"{entry.get('id')}: state {entry.get('state')!r}"
        assert str(entry.get("name", "")).strip(), f"{entry.get('id')}: no name"


def test_a_reason_exists_exactly_when_one_is_owed() -> None:
    """`pass` is silent; `fail` and `pending` say why, verbatim, never invented."""
    for entry in items():
        reason = str(entry.get("reason", "") or "").strip()
        if entry.get("state") == "pass":
            assert not reason, f"{entry.get('id')}: a passing item carries no reason"
        else:
            assert reason, f"{entry.get('id')}: {entry.get('state')} without a reason"
        if entry.get("state") == "pass":
            assert entry.get("checked"), f"{entry.get('id')}: a pass needs the date it ran"


def test_a_pending_reason_is_from_the_shared_vocabulary() -> None:
    """PENDING quotes the brief's one list verbatim; it never invents a local reason."""
    for entry in items():
        if entry.get("state") != "pending":
            continue
        reason = str(entry.get("reason", "") or "").strip()
        assert reason in PENDING_REASONS, f"{entry.get('id')}: {reason!r} is not in the shared list"


def test_the_summary_is_the_line_the_report_quotes() -> None:
    line = summary()
    assert line.startswith("manual: ")
    assert line.split()[1].endswith(f"/{len(REQUIRED)}")
    assert "pass" in line


def test_the_page_that_explains_the_pass_exists() -> None:
    assert DOCS.exists(), "docs/qa/index.md is the page the nav and the report point at"
    text = DOCS.read_text(encoding="utf-8")
    assert "tests/qa/manual.yaml" in text
    for entry in items():
        assert str(entry["id"]) in text, f"{entry['id']} is not described on the page"
