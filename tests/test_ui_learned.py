"""The two clicks the product promises: correct a past advice, see what was learned.

The overlay is click-through by contract and never receives the click, so the correction
lives in the history panel and the learned list lives on the coaching screen. These tests
drive both through real widgets with synthesized events and assert on the effect the player
can observe: the fact in the store, the row in the table, the sentence on the status line.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from coachhud.config import Config
from coachhud.delivery.base import Answer
from coachhud.delivery.history import HistoryStore
from coachhud.i18n import translator as make_translator
from coachhud.memory import FactStore
from coachhud.memory.facts import OWNERSHIP_KEY, SCOPE_GAME, SCOPE_SESSION

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.ui.history_panel import HistoryPanel
from coachhud.ui.learned_panel import LearnedPanel


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(autouse=True)
def _qt_app(app):
    return app


def make_config(tmp_path: Path, *, game: str = "Path of Exile 2") -> Config:
    config = Config.defaults()
    config.set("coach.learning.db_path", str(tmp_path / "learning.db"))
    config.set("profiles.default.game", game)
    config.require_valid()
    return config


def make_history(tmp_path: Path, *answers: Answer) -> HistoryStore:
    store = HistoryStore(tmp_path / "history.jsonl")
    for answer in answers:
        store.append(answer)
    return store


def write_record(store: HistoryStore, text: str, entities: list[str]) -> None:
    """Append one advisory with the entity names a tracking build would record."""
    record = Answer(text=text, game="Path of Exile 2", mode="coach", provider="scripted").to_dict()
    record["entities"] = entities
    store.path.parent.mkdir(parents=True, exist_ok=True)
    with store.path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


@pytest.fixture
def widgets(tmp_path: Path):
    config = make_config(tmp_path)
    facts = FactStore(config)
    history = HistoryStore(tmp_path / "history.jsonl")
    history.append(
        Answer(
            text="Kill the four minions around you, then take the left arch.",
            game="Path of Exile 2",
            mode="coach",
        )
    )
    history.append(
        Answer(text="Your stamina is low: block instead of dodging.", game="Path of Exile 2")
    )
    panel = HistoryPanel(
        make_translator("en"),
        store=history,
        facts_factory=lambda: facts,
    )
    learned = LearnedPanel(
        make_translator("en"),
        store_factory=lambda: facts,
    )
    panel.show()
    learned.show()
    yield panel, learned, facts, history
    panel.close()
    learned.close()
    facts.close()


def click(widget) -> None:
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


# -- the correction ----------------------------------------------------------


def test_correcting_a_past_advice_stores_a_fact_the_learned_list_shows(widgets) -> None:
    panel, learned, facts, _history = widgets
    seen: list[str] = []
    panel.corrected.connect(seen.append)
    assert panel.list.count() == 2
    panel.list.setCurrentRow(1)  # the minion advisory, newest first

    QTest.keyClicks(panel.correct_subject, "the four minions")
    click(panel.correct_buttons["mine"])

    fact = facts.lookup(f"{OWNERSHIP_KEY}:the four minions")
    assert fact is not None
    assert fact.value == "mine"
    assert fact.source == "user-corrected"
    assert fact.scope == SCOPE_GAME
    assert "the four minions" in fact.evidence
    assert seen and "the four minions" in seen[0]
    assert panel.correct_status.text() == seen[0]

    learned.refresh()
    assert learned.table.rowCount() == 1
    assert learned.table.item(0, 0).text() == f"{OWNERSHIP_KEY}:the-four-minions = mine"
    assert learned.table.item(0, 1).text() == "user-corrected"
    assert learned.table.item(0, 2).text() == SCOPE_GAME


def test_the_evidence_and_the_row_name_the_advice_id(tmp_path: Path) -> None:
    """One advisory, one id: the fingerprint the prompt prints as ``#<id>``.

    A correction names the advisory it corrects by that id instead of a timestamp and a
    truncated sentence, so the learned fact and the history row point at the same advice.
    """
    from coachhud.triggers.policy import fingerprint

    config = make_config(tmp_path)
    facts = FactStore(config)
    advice = "Kill the four minions around you, then take the left arch."
    advice_id = fingerprint(advice)
    history = HistoryStore(tmp_path / "history.jsonl")
    history.append(Answer(text=advice, game="Path of Exile 2", mode="coach", fingerprint=advice_id))
    panel = HistoryPanel(make_translator("en"), store=history, facts_factory=lambda: facts)
    panel.show()
    try:
        assert f"#{advice_id}" in panel.list.item(0).text()
        panel.list.setCurrentRow(0)
        QTest.keyClicks(panel.correct_subject, "the four minions")
        click(panel.correct_buttons["mine"])

        fact = facts.lookup(f"{OWNERSHIP_KEY}:the four minions")
        assert fact is not None
        assert f"advice #{advice_id}" in fact.evidence
    finally:
        panel.close()
        facts.close()


def test_a_record_from_before_the_advice_id_still_corrects_fine(tmp_path: Path) -> None:
    """An old history file has no id; the correction must not need one to work."""
    config = make_config(tmp_path)
    facts = FactStore(config)
    history = HistoryStore(tmp_path / "history.jsonl")
    history.append(Answer(text="Your stamina is low: block instead of dodging.", mode="coach"))
    panel = HistoryPanel(make_translator("en"), store=history, facts_factory=lambda: facts)
    panel.show()
    try:
        assert "#" not in panel.list.item(0).text()
        panel.list.setCurrentRow(0)
        QTest.keyClicks(panel.correct_subject, "the red barrels")
        click(panel.correct_buttons["enemy"])

        fact = facts.lookup(f"{OWNERSHIP_KEY}:the red barrels")
        assert fact is not None
        assert "advice #" not in fact.evidence
        assert "the advice" in fact.evidence
    finally:
        panel.close()
        facts.close()


def test_the_scope_of_a_correction_is_the_one_the_player_picked(widgets) -> None:
    panel, _learned, facts, _history = widgets
    panel.list.setCurrentRow(0)
    panel.correct_scope.setCurrentIndex(1)  # this session
    QTest.keyClicks(panel.correct_subject, "the red barrels")
    click(panel.correct_buttons["enemy"])

    fact = facts.lookup(f"{OWNERSHIP_KEY}:the red barrels")
    assert fact is not None
    assert fact.scope == SCOPE_SESSION
    assert fact.value == "enemy"


def test_a_correction_without_a_subject_says_what_is_missing(widgets) -> None:
    panel, _learned, facts, _history = widgets
    panel.list.setCurrentRow(0)
    click(panel.correct_buttons["neutral"])

    assert panel.correct_status.text() == make_translator("en").text("history.correct_need_subject")
    assert facts.facts() == []


def test_a_record_that_carries_entities_prefills_the_subject(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    history = HistoryStore(tmp_path / "history.jsonl")
    write_record(history, "Kill them before the ritual ends.", ["the four minions"])
    panel = HistoryPanel(make_translator("en"), store=history, facts_factory=lambda: facts)
    panel.show()
    try:
        panel.refresh()
        panel.list.setCurrentRow(0)
        assert panel.correct_subject.text() == "the four minions"
        click(panel.correct_buttons["mine"])
        assert facts.lookup(f"{OWNERSHIP_KEY}:the four minions").value == "mine"
    finally:
        panel.close()
        facts.close()


def test_ignoring_an_advice_is_a_fact_with_its_own_key(widgets) -> None:
    panel, learned, facts, _history = widgets
    panel.list.setCurrentRow(1)
    click(panel.correct_ignore)

    rejected = [fact for fact in facts.facts() if fact.key.startswith("advice.rejected:")]
    assert len(rejected) == 1
    assert rejected[0].value.startswith("Kill the four minions")
    assert "rejected" in rejected[0].evidence
    learned.refresh()
    assert learned.table.rowCount() == 1

    # The row the player judged says so, and only that row: the other advisory keeps its
    # plain title, so the badge is information and not decoration.
    panel.refresh()
    badge = make_translator("en").text("history.row_corrected")
    assert badge in panel.list.item(1).text()
    assert badge not in panel.list.item(0).text()


def test_the_rejection_badge_survives_a_restart_inside_the_same_game(tmp_path: Path) -> None:
    """The badge is read from the fact store, so a new run of the app still shows it."""
    config = make_config(tmp_path)
    first = FactStore(config)
    history = HistoryStore(tmp_path / "history.jsonl")
    history.append(
        Answer(text="Kill the four minions around you, then take the left arch.", mode="coach")
    )
    panel = HistoryPanel(make_translator("en"), store=history, facts_factory=lambda: first)
    panel.show()
    try:
        panel.list.setCurrentRow(0)
        click(panel.correct_ignore)
    finally:
        panel.close()
        first.close()

    second = FactStore(config)
    reopened = HistoryPanel(make_translator("en"), store=history, facts_factory=lambda: second)
    reopened.show()
    try:
        badge = make_translator("en").text("history.row_corrected")
        assert badge in reopened.list.item(0).text()
    finally:
        reopened.close()
        second.close()


def test_correcting_needs_a_selected_advice(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    facts = FactStore(config)
    panel = HistoryPanel(make_translator("en"), store=HistoryStore(tmp_path / "empty.jsonl"))
    panel._facts_factory = lambda: facts
    panel.show()
    try:
        assert panel.correct("mine") == ""
        assert panel.correct_status.text() == make_translator("en").text(
            "history.correct_needs_selection"
        )
    finally:
        panel.close()
        facts.close()


# -- the learned list --------------------------------------------------------


def test_editing_a_fact_changes_the_value_the_prompt_will_carry(widgets) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "enemy")
    learned.refresh()
    learned.table.selectRow(0)
    assert learned.value.text() == "enemy"

    learned.value.clear()
    QTest.keyClicks(learned.value, "mine")
    click(learned.save_button)

    assert facts.lookup(f"{OWNERSHIP_KEY}:the four minions").value == "mine"
    assert "= mine" in learned.table.item(0, 0).text()


def test_forgetting_one_fact_removes_it_from_the_list(widgets) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "mine")
    facts.correct_ownership("the red barrels", "enemy")
    learned.refresh()
    assert learned.table.rowCount() == 2

    row = next(
        index
        for index in range(learned.table.rowCount())
        if "the-four-minions" in learned.table.item(index, 0).text()
    )
    learned.table.selectRow(row)
    click(learned.forget_button)

    assert learned.table.rowCount() == 1
    assert facts.lookup(f"{OWNERSHIP_KEY}:the four minions") is None
    assert facts.lookup(f"{OWNERSHIP_KEY}:the red barrels") is not None


def test_forgetting_a_scope_keeps_the_other_one(widgets) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "mine", scope=SCOPE_GAME)
    facts.correct_ownership("the red barrels", "enemy", scope=SCOPE_SESSION)
    learned.refresh()

    click(learned.forget_session_button)

    remaining = facts.facts()
    assert [fact.key for fact in remaining] == [f"{OWNERSHIP_KEY}:the-four-minions"]
    assert learned.table.rowCount() == 1


def test_the_scope_filter_and_the_search_narrow_the_table(widgets) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "mine", scope=SCOPE_GAME)
    facts.correct_ownership("the red barrels", "enemy", scope=SCOPE_SESSION)
    learned.refresh()

    learned.scope.setCurrentIndex(1)  # this game
    assert learned.table.rowCount() == 1
    learned.scope.setCurrentIndex(0)
    QTest.keyClicks(learned.search, "barrels")
    assert learned.table.rowCount() == 1
    assert "barrels" in learned.table.item(0, 0).text()


def test_export_and_import_round_trip_through_files(widgets, tmp_path: Path) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "mine")
    learned.refresh()

    path = learned.export_to(tmp_path / "learned.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["facts"][0]["key"] == f"{OWNERSHIP_KEY}:the-four-minions"

    facts.forget()
    learned.refresh()
    assert learned.table.rowCount() == 0

    imported, skipped = learned.import_from(path)
    assert imported == 1 and skipped == 0
    assert learned.table.rowCount() == 1
    assert facts.lookup(f"{OWNERSHIP_KEY}:the four minions").value == "mine"


def test_remember_for_this_game_promotes_a_session_fact(widgets) -> None:
    _panel, learned, facts, _history = widgets
    session = facts.learn(
        f"{OWNERSHIP_KEY}:the-four-minions",
        "mine",
        scope=SCOPE_SESSION,
        source="user-corrected",
        evidence="the player corrected: the four minions are mine",
    )
    assert session is not None
    learned.refresh()
    learned.table.selectRow(0)
    assert learned.remember_button.isEnabled()
    assert learned.remember_button.text() == make_translator("en").text(
        "coach.learning.remember_game"
    )

    click(learned.remember_button)

    assert learned.table.item(0, 2).text() == SCOPE_GAME
    fact = facts.lookup(f"{OWNERSHIP_KEY}:the-four-minions")
    assert fact is not None and fact.scope == SCOPE_GAME
    assert facts.facts(scope=SCOPE_SESSION) == []
    assert learned.status.text() == make_translator("en").text(
        "coach.learning.promoted",
        key=f"{OWNERSHIP_KEY}:the-four-minions",
        value="mine",
    )


def test_a_game_fact_offers_no_further_promotion(widgets) -> None:
    _panel, learned, facts, _history = widgets
    facts.correct_ownership("the four minions", "mine", scope=SCOPE_GAME)
    learned.refresh()
    learned.table.selectRow(0)
    assert learned.remember_button.isEnabled() is False


def test_an_empty_learned_list_says_so_instead_of_showing_nothing(widgets) -> None:
    _panel, learned, _facts, _history = widgets
    learned.refresh()
    assert learned.table.rowCount() == 0
    assert learned.status.text() == make_translator("en").text("coach.learning.empty")
    assert learned.save_button.isEnabled() is False


def test_the_pseudo_locale_does_not_widen_the_learned_panel(app, tmp_path: Path) -> None:
    """The translated panel has to fit the surface the visual gate renders.

    Every action button has a fixed text width, so a row of them grows with the
    30%-longer pseudo-locale and pushes the panel beyond the 1100px surface. The
    remember action lives next to the stretchable value editor for that reason: one
    extra fixed-width button in the action row is enough to break the layout.
    """
    from coachhud.i18n import PSEUDO_LOCALE
    from coachhud.theme import load_theme
    from coachhud.ui.styling import stylesheet

    config = make_config(tmp_path)
    facts = FactStore(config)
    panel = LearnedPanel(make_translator(PSEUDO_LOCALE), store_factory=lambda: facts)
    panel.setStyleSheet(stylesheet(load_theme()))
    panel.refresh()
    panel.show()
    QApplication.processEvents()
    try:
        assert panel.minimumSizeHint().width() <= 1100
        assert panel.minimumSizeHint().height() <= 520
    finally:
        panel.close()
        facts.close()
