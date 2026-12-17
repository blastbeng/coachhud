"""The Provider page: endpoint, model, key and the save contract.

The reports that started this page were concrete: a self-hosted provider such as
Ollama or LiteLLM showed no endpoint to edit, so there was no way to point the app
at the server the user actually runs. These tests pin the behaviour that fixes it —
the box always shows the URL in use, an override is saved, "Use default" removes
it, and an unusable URL blocks the save instead of failing on the first request.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config
from coachhud.ui.provider_settings import ProviderSettings, endpoint_of, validate_endpoint


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


def make_page(app, **overrides: object) -> ProviderSettings:
    config = Config.defaults()
    for path, value in overrides.items():
        config.set(path.replace("__", "."), value)
    page = ProviderSettings(config)
    page.picker.select(str(overrides.get("provider__id", "ollama")))
    return page


def test_the_endpoint_box_shows_the_catalog_default(app) -> None:
    page = make_page(app)
    try:
        assert page.endpoint.text() == "http://127.0.0.1:11434/v1"
        assert page.endpoint.isReadOnly() is False
        assert page.endpoint.isEnabled() is True
        assert "11434" in page.endpoint_hint.text()
    finally:
        page.deleteLater()


def test_a_long_endpoint_is_read_from_its_start(app) -> None:
    """The box shows the beginning of the URL, not the tail past the caret.

    ``setText`` leaves the caret at the end, so an endpoint wider than the field painted
    ``s://api.openai.com/v1`` — the right characters, read as a broken address.
    """
    page = make_page(app, provider__id="openai")
    try:
        assert page.endpoint.text() == "https://api.openai.com/v1"
        assert page.endpoint.cursorPosition() == 0
    finally:
        page.deleteLater()


def test_a_custom_endpoint_is_kept_as_an_override(app) -> None:
    page = make_page(app)
    try:
        page.endpoint.setText("http://192.0.2.10:11434/v1/")
        config = page.apply_to_config(Config.defaults())
        assert config.get("provider.base_url") == "http://192.0.2.10:11434/v1"
    finally:
        page.deleteLater()


def test_typing_the_default_back_clears_the_override(app) -> None:
    page = make_page(app, provider__base_url="http://example.test/v1")
    try:
        assert page.endpoint.text() == "http://example.test/v1"
        page.reset_endpoint.click()
        assert page.endpoint.text() == "http://127.0.0.1:11434/v1"
        config = page.apply_to_config(Config.defaults())
        assert config.get("provider.base_url") == ""
    finally:
        page.deleteLater()


def test_an_unusable_endpoint_blocks_the_save(app) -> None:
    page = make_page(app)
    try:
        page.endpoint.setText("localhost:11434")
        assert page.endpoint.property("invalid") is True
        assert page.problems()
        page.endpoint.setText("")
        assert page.problems()
        page.endpoint.setText("http://127.0.0.1:11434/v1")
        assert page.problems() == []
    finally:
        page.deleteLater()


def test_validate_endpoint_rejects_a_non_http_url() -> None:
    assert validate_endpoint("ftp://host/v1", None) == "provider.error_url"
    assert validate_endpoint("http://host/v1", None) is None
    assert validate_endpoint("", None) == "provider.error_endpoint_empty"


def test_endpoint_of_prefers_the_override(app) -> None:
    config = Config.defaults()
    config.set("provider.base_url", "http://example.test/v1/")
    assert endpoint_of(config, None) == "http://example.test/v1"


def test_switching_provider_updates_endpoint_and_model(app) -> None:
    page = make_page(app)
    try:
        page.picker.select("openai")
        assert page.endpoint.text() == "https://api.openai.com/v1"
        assert page.model.currentText().startswith("gpt-")
        page.picker.select("llamacpp")
        assert page.endpoint.text() == "http://127.0.0.1:8080/v1"
        assert page.model.currentText() == "local-model"
    finally:
        page.deleteLater()


def test_the_key_row_disappears_when_the_provider_needs_no_key(app) -> None:
    page = make_page(app)  # ollama: auth = none
    try:
        assert page._form.isRowVisible(page.key_row) is False
        page.picker.select("openai")
        assert page.key.isEnabled()
    finally:
        page.deleteLater()


def test_a_successful_probe_fills_the_model_list(app) -> None:
    page = make_page(app)
    try:
        page._on_probe_ok(["model-a", "model-b"])
        assert page.model.findText("model-a") >= 0
        assert page.test_status.property("role") == "success"
        assert "2" in page.test_status.text()
    finally:
        page.deleteLater()


def test_the_connection_test_remembers_the_vision_verdict_it_settled(app) -> None:
    """The one capability the catalog left open is written down where it is read back."""
    from coachhud.providers.vision import cached_vision

    page = make_page(app)
    try:
        key = "openai-compatible:custom-model"
        assert cached_vision(page.config, key) == "unknown"
        page._on_vision_resolved(key, "yes")
        page._on_probe_ok(["custom-model"])
        assert cached_vision(page.config, key) == "yes"
        assert page.test_status.property("role") == "success"
        assert "see the screen" in page.test_status.text()
    finally:
        page.deleteLater()


def test_a_refused_image_is_reported_in_the_same_success_line(app) -> None:
    page = make_page(app)
    try:
        page._on_vision_resolved("openai-compatible:custom-model", "no")
        page._on_probe_ok(["custom-model"])
        assert page.test_status.property("role") == "success"
        text = page.test_status.text()
        assert "cannot coach" in text
        assert "custom-model" in text
    finally:
        page.deleteLater()


def test_a_probe_without_a_vision_verdict_keeps_the_plain_line(app) -> None:
    page = make_page(app)
    try:
        page._on_probe_ok(["model-a"])
        assert page.test_status.text().startswith("Connected")
        assert "screen" not in page.test_status.text()
    finally:
        page.deleteLater()


def test_a_failed_probe_shows_the_real_error(app) -> None:
    page = make_page(app)
    try:
        page._on_probe_failed("ProviderRequestError: connection refused")
        assert page.test_status.property("role") == "error"
        assert "connection refused" in page.test_status.text()
    finally:
        page.deleteLater()


def test_the_picker_speaks_the_ui_language_too(app) -> None:
    """The catalog dialog is a page like the others: German title, filter box and columns."""
    from coachhud.i18n import translator
    from coachhud.ui.provider_picker import ProviderPicker

    picker = ProviderPicker(translator=translator("de-DE"))

    assert picker.windowTitle() == "Anbieter wählen"
    assert picker.search.placeholderText() == "Nach id, Bezeichnung oder Familie filtern…"
    assert picker.tree.headerItem().text(0) == "Anbieter"
    # The tier roots are catalogue strings, and the details pane is a template with the values.
    roots = [picker.tree.topLevelItem(i).text(0) for i in range(picker.tree.topLevelItemCount())]
    assert roots and all(
        "offizielle" in root or "Gateway" in root or "Best" in root for root in roots
    )


def test_the_endpoint_box_is_wide_enough_for_the_catalog_default(app) -> None:
    """The address must fit the box the card gives it, not only scroll inside it.

    "Use default" used to share the row, and at the width the settings dialog gives the card
    the box stopped before the host ended: a reader saw ``https://api.openai.cor``. The button
    now lives with the hint, and the row belongs to the address.
    """
    page = make_page(app, provider__id="openai")
    try:
        page.resize(1320, 820)
        page.show()
        QApplication.processEvents()
        address = page.endpoint.text()
        needed = page.endpoint.fontMetrics().horizontalAdvance(address)
        assert page.reset_endpoint.parent() is page.endpoint_hint_row
        assert page.endpoint.width() >= needed, (
            f"{address} needs {needed}px, the box gives {page.endpoint.width()}px"
        )
    finally:
        page.close()
        page.deleteLater()
