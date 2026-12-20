"""The profiles screen is driven the way a player drives it: clicks, typing, a confirmation.

Every assertion is on the observable effect — a row on the table, a key in the configuration,
a sentence on the status line — never on an internal call that would produce the same state.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QComboBox
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.i18n import translator as make_translator
from coachhud.ui.profiles_page import ProfilesPage


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


class Answers:
    """A confirmation that records the question and answers the same way every time."""

    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str]] = []

    def __call__(self, title: str, body: str) -> bool:
        self.asked.append((title, body))
        return self.answer


def make_page(config: Config | None = None, *, confirm=None) -> ProfilesPage:
    return ProfilesPage(
        config or Config.defaults(), translator=make_translator("en"), confirm=confirm
    )


def row_names(page: ProfilesPage) -> list[str]:
    return [page.list.item(row, 0).text() for row in range(page.list.rowCount())]


def test_the_page_lists_the_fallback_profile_and_says_it_is_the_one_in_use(app) -> None:
    page = make_page()

    assert page.list.rowCount() == 1
    assert "default" in row_names(page)[0]
    assert page.list.item(0, 2).text() == "active"
    # Nothing to switch to and nothing to delete: the fallback cannot go.
    assert not page.use_button.isEnabled()
    assert page.remove_button.isEnabled()


def test_typing_a_name_and_clicking_create_adds_the_profile(app) -> None:
    page = make_page()

    QTest.keyClicks(page.name_edit, "arpg")
    QTest.mouseClick(page.create_button, Qt.MouseButton.LeftButton)

    assert "arpg" in [profile.name for profile in page.rows()]
    assert page.config.get("profiles.arpg.context") == "singleplayer"
    assert "arpg" in row_names(page)[1]
    assert "created" in page.status.text()
    assert page.name_edit.text() == ""


def test_a_name_that_is_not_a_key_is_refused_and_nothing_is_added(app) -> None:
    page = make_page()

    QTest.keyClicks(page.name_edit, "Sample ARPG")
    QTest.mouseClick(page.create_button, Qt.MouseButton.LeftButton)

    assert page.list.rowCount() == 1
    assert "lowercase letters, digits" in page.status.text()


def test_typing_a_game_name_is_written_before_the_save(app) -> None:
    page = make_page()
    page.config.set("profiles.default.game", "")
    page.refresh()

    QTest.keyClicks(page.game_edit, "Sample ARPG")

    assert page.config.get("profiles.default.game") == "Sample ARPG"
    assert page.apply_to_config() is page.config
    assert page.config.get("profiles.default.game") == "Sample ARPG"


def test_choosing_online_asks_first_and_leaves_the_flag_alone_when_refused(app) -> None:
    answers = Answers(False)
    page = make_page(confirm=answers)
    online = page.context_box.findData("online")

    page.context_box.setCurrentIndex(online)
    page.context_box.activated.emit(online)

    assert answers.asked and "Mark this profile as online?" in answers.asked[0][0]
    assert page.config.get("profiles.default.context") == "singleplayer"
    assert page.context_box.currentData() == "singleplayer"
    assert page.warning.isHidden()


def test_an_accepted_online_choice_sets_the_flag_and_shows_the_warning(app) -> None:
    answers = Answers(True)
    page = make_page(confirm=answers)
    online = page.context_box.findData("online")

    page.context_box.setCurrentIndex(online)
    page.context_box.activated.emit(online)

    assert page.config.get("profiles.default.context") == "online"
    assert not page.warning.isHidden()
    assert "continuous mode stays on" in page.warning.text()
    assert "Online" in page.list.item(0, 1).text()


def test_removing_a_profile_asks_and_honours_the_answer(app) -> None:
    answers = Answers(False)
    page = make_page(confirm=answers)
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page._select("arpg")

    page.remove_selected()
    assert "arpg" in page.config.profiles()

    answers.answer = True
    page.refresh()
    page._select("arpg")
    page.remove_selected()

    assert "arpg" not in page.config.profiles()
    assert "removed" in page.status.text()


def test_the_active_profile_cannot_be_removed_and_says_why(app) -> None:
    page = make_page(confirm=Answers(True))
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page._select("arpg")
    page.use_selected()  # asked the window, which the test below drives for real

    page.config.activate_profile("arpg")
    page.refresh("arpg")
    removed = page.remove_selected()

    assert not removed
    assert "arpg" in page.config.profiles()
    assert "switch to another one before removing it" in page.status.text()


def test_renaming_through_the_widget_moves_the_row_and_follows_the_active_profile(app) -> None:
    page = make_page()
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page._select("arpg")
    page.config.activate_profile("arpg")
    page.refresh("arpg")

    QTest.keyClicks(page.rename_edit, "sample-arpg")
    QTest.mouseClick(page.rename_button, Qt.MouseButton.LeftButton)

    assert "sample-arpg" in [profile.name for profile in page.rows()]
    assert "arpg" not in page.config.profiles()
    assert page.config.active_profile == "sample-arpg"
    assert "sample-arpg" in row_names(page)[1]  # the fallback stays first


def test_a_rename_tells_the_window_both_keys_so_the_knowledge_can_move(app) -> None:
    """The game namespace is the profile id, so a rename has to be announced with both."""
    page = make_page()
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page._select("arpg")
    announced: list[tuple[str, str]] = []
    page.renamed.connect(lambda old, new: announced.append((old, new)))

    QTest.keyClicks(page.rename_edit, "sample-arpg")
    QTest.mouseClick(page.rename_button, Qt.MouseButton.LeftButton)

    assert announced == [("arpg", "sample-arpg")]


def test_use_asks_the_window_to_switch_instead_of_writing_the_file(app) -> None:
    page = make_page()
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page._select("arpg")
    asked: list[str] = []
    page.switchRequested.connect(asked.append)

    QTest.mouseClick(page.use_button, Qt.MouseButton.LeftButton)

    assert asked == ["arpg"]
    assert page.config.active_profile == "default"


def test_the_context_combo_offers_exactly_the_two_shipped_contexts(app) -> None:
    page = make_page()

    assert isinstance(page.context_box, QComboBox)
    assert [page.context_box.itemData(index) for index in range(page.context_box.count())] == [
        "singleplayer",
        "online",
    ]


def _click_profile(page: ProfilesPage, row: int) -> None:
    """Select a row the way a player does: a mouse click on its name cell."""
    rect = page.list.visualRect(page.list.model().index(row, 0))
    QTest.mouseClick(page.list.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())


def test_typing_an_answer_language_writes_it_and_clearing_inherits_again(app) -> None:
    page = make_page()
    page.config.set("profiles.arpg.game", "Sample ARPG")
    page.refresh()
    page.resize(700, 420)
    page.show()
    app.processEvents()
    _click_profile(page, 1)  # the fallback stays first, arpg is the second row
    emitted: list[bool] = []
    page.changed.connect(lambda: emitted.append(True))

    QTest.mouseClick(page.answer_edit, Qt.MouseButton.LeftButton)
    QTest.keyClicks(page.answer_edit, "it")

    assert page.config.get("profiles.arpg.answer_language") == "it"
    assert [row.answer_language for row in page.rows() if row.name == "arpg"] == ["it"]
    assert emitted
    assert page.apply_to_config() is page.config
    assert page.config.get("profiles.arpg.answer_language") == "it"

    QTest.keyClick(page.answer_edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(page.answer_edit, Qt.Key.Key_Delete)

    assert page.answer_edit.text() == ""
    assert page.config.get("profiles.arpg.answer_language") == ""
    assert [row.answer_language for row in page.rows() if row.name == "arpg"] == [""]
    page.close()


def test_the_answer_language_field_follows_the_selected_profile(app) -> None:
    page = make_page()
    page.config.set("profiles.arpg.answer_language", "it")
    page.refresh()
    page.resize(700, 420)
    page.show()
    app.processEvents()

    _click_profile(page, 1)
    assert page.answer_edit.isEnabled()
    assert page.answer_edit.text() == "it"

    _click_profile(page, 0)
    assert page.answer_edit.text() == ""
    page.close()


def _barely_fits(page) -> None:
    """Assert every column is wider than the text it must show, with slack to spare."""
    table = page.list
    metrics = table.fontMetrics()
    for column in range(table.columnCount()):
        for row in range(table.rowCount()):
            text = table.item(row, column).text()
            advanced = metrics.horizontalAdvance(text)
            # The delegate's hint is not the question here: the theme draws padding inside
            # the cell that the hint does not include, which is exactly how a real Windows
            # desktop rendered `Single-…`. The column must simply have room to spare.
            assert table.columnWidth(column) > advanced, (column, text, table.columnWidth(column))
            assert table.columnWidth(column) >= table.sizeHintForColumn(column)


def test_every_column_shares_the_width_instead_of_hugging_its_content(app) -> None:
    """A real Windows desktop showed ``Single-…`` in a content-sized column."""
    page = make_page()
    page.refresh()
    page.resize(700, 420)
    page.show()
    app.processEvents()

    widths = [page.list.columnWidth(column) for column in range(page.list.columnCount())]
    assert sum(widths) == page.list.viewport().width()
    _barely_fits(page)

    # A later font change (a scaled desktop, a theme with a bigger face) must not clip either:
    # a stretch section is re-shared by Qt itself, with no re-measure of its own to get wrong.
    font = page.list.font()
    font.setPointSize(font.pointSize() + 6)
    page.list.setFont(font)
    for _ in range(2):
        app.processEvents()
    _barely_fits(page)
    page.close()
