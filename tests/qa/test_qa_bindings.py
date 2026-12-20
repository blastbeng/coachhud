"""The bindings gate: no configuration key without a widget, no widget without a key.

The settings screens are built from ``coachhud.config.schema``, so the schema is the one
place a key is defined and a form is what draws it. That only stays true if something
notices when the two drift apart, and drift is exactly what happened: ``llamacpp.port``,
``llamacpp.extra_args``, ``llamacpp.binary_mode`` and the two provider spend caps were read
by the server, by the binary manager and by the budget, and no screen ever showed them, so
the only way to set them was to edit the file by hand.

Two directions, both asserted here:

* every key the schema declares is drawn by a :class:`SettingsForm` on the window, or is
  named in the map below with the screen that owns it, or is listed as deliberately not a
  control;
* every widget a form creates is bound to a key the schema really declares, so a renamed
  field cannot leave a control writing into nothing.

A screen is only accepted as an owner when the claim is checkable, never because it was
written down: the screen's own source has to handle that key, or the widget has to carry the
key as its path. That is what makes the list an inventory instead of a comment.
"""

from __future__ import annotations

import inspect
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

try:
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # a runner without the Qt shared libraries
    pytest.skip(f"Qt runtime unavailable: {exc}", allow_module_level=True)

from coachhud.config import Config, load, schema
from coachhud.ui.form import SettingsForm
from coachhud.ui.main_window import MainWindow

#: ``key -> the attribute of the window that renders it``. A screen is the owner of a key
#: when it is not a schema-driven form: a list of servers, a list of channels, a drawn
#: region, a masked area. One key per line on purpose — a section-wide entry would hide the
#: one field a screen forgot, which is the whole point of this gate.
DRAWN_BY_SCREEN: dict[str, str] = {
    "app.theme": "theme_editor",
    "provider.id": "provider_settings",
    "provider.model": "provider_settings",
    "provider.base_url": "provider_settings",
    "provider.api_key": "provider_settings",
    "provider.api_key_env": "provider_settings",
    "provider.api_key_storage": "provider_settings",
    "provider.region": "provider_settings",
    "provider.api_version": "provider_settings",
    "capture.probe_allowlist": "probe_settings",
    "capture.probe_consent": "probe_settings",
    "capture.redaction": "redaction_editor",
    "delivery.tts_voices": "voice_settings",
    "search.enabled": "search_settings",
    "search.chain": "search_settings",
    "search.searxng_url": "search_settings",
    "search.max_results": "search_settings",
    "search.timeout_s": "search_settings",
    "search.budget_s": "search_settings",
    "search.max_queries": "search_settings",
    "search.cache_ttl_s": "search_settings",
    "search.cache_max_mb": "search_settings",
    "search.fetch_top_result": "search_settings",
    "search.fetch_char_cap": "search_settings",
    "search.fetch_max_bytes": "search_settings",
    "search.google_cse_cx": "search_settings",
    "memory.enabled": "memory_settings",
    "memory.backend": "memory_settings",
    "memory.chroma_url": "memory_settings",
    "memory.chroma_url_env": "memory_settings",
    "memory.top_k": "memory_settings",
    "memory.min_similarity": "memory_settings",
    "memory.autocapture": "memory_settings",
    "memory.collections": "memory_settings",
    "memory.weights": "memory_settings",
    "memory.max_entries": "memory_settings",
    "memory.ttl_days": "memory_settings",
    "memory.dedupe": "memory_settings",
    "memory.embeddings": "memory_settings",
    "memory.embeddings_model": "memory_settings",
    "memory.db_path": "memory_settings",
    "mcp.enabled": "mcp_settings",
    "mcp.max_tool_iterations": "mcp_settings",
    "mcp.max_calls_per_hour": "mcp_settings",
    "mcp.call_timeout_s": "mcp_settings",
    "mcp.output_char_cap": "mcp_settings",
    "mcp.servers": "mcp_settings",
    "prompt.override": "prompt_editor",
    "llamacpp.backend": "local_model_page",
    "llamacpp.device_policy": "local_model_page",
    "llamacpp.device_index": "local_model_page",
    "llamacpp.tensor_split": "local_model_page",
    "llamacpp.vram_headroom_mb": "local_model_page",
    "llamacpp.coexistence": "local_model_page",
    "llamacpp.coexistence_notice": "local_model_page",
    "llamacpp.binary_update": "local_model_page",
    "llamacpp.models": "local_model_page",
}

#: ``key -> the attribute whose ``path`` is that key``: the channel lists hold their key as
#: an attribute, so the binding is read instead of grepped.
BOUND_BY_PATH: dict[str, str] = {
    "delivery.channels": "channel_list",
    "delivery.coach_muted": "coach_mute_list",
}

#: Keys that are deliberately not a control, and why. Each one is written by the app itself,
#: or is the name of an environment variable a power user sets on their own machine: a box
#: for it would be a second, worse way to edit the file.
NOT_A_WIDGET: dict[str, str] = {
    "provider.vision_probed": "the verdict cache of the vision probe, never typed by a user",
    "probe.synthetic_targets": (
        "the harness's declared windows; a box for them would be a second, worse way to write "
        "capture.probe_allowlist, and the user's own narrowing filter already has its screen"
    ),
    "capture.target_handle": "written by the picker when a window is attached",
    "memory.ttl_confirmed": "set when the user accepts the retention notice",
    "prompt.override_version": "the shipped default the override was written against",
    "prompt.override_default_sha": "the fingerprint of that shipped default, written when the override is saved",
    "search.searxng_url_env": "the environment variable name, shown as a hint on the search page",
    "search.tavily_api_key_env": "the environment variable name of a keyed provider",
    "search.brave_api_key_env": "the environment variable name of a keyed provider",
    "search.serper_api_key_env": "the environment variable name of a keyed provider",
    "search.google_cse_api_key_env": "the environment variable name of a keyed provider",
}

_MISSING = object()
_WORD = re.compile(r"[a-z0-9_]{3,}")


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    if existing is None:
        existing = QApplication([])
    return existing


@pytest.fixture(scope="module")
def window(app, tmp_path_factory):
    root = tmp_path_factory.mktemp("bindings")
    path = root / "config.toml"
    built = MainWindow(load(path), path=path, trigger_threaded=False)
    yield built
    built.close()


def schema_keys() -> set[str]:
    """Return every key the schema declares, as ``section.field``.

    A ``kind = "table"`` field is a *container*, not a control: ``coach.learning`` has no
    box of its own because it is not a value, and its keys are declared as dotted fields of
    the same section (``coach.learning.enabled``), so they are inventoried one by one. A
    container is therefore skipped here and checked separately, to make sure it really has
    children to inventory.
    """
    return {
        f"{section.name}.{field.name}"
        for section in schema.SECTIONS
        for field in section.fields
        if field.kind != "table"
    }


def table_containers() -> list[str]:
    """Return every nested-table path, such as ``coach.learning``."""
    return [
        f"{section.name}.{field.name}"
        for section in schema.SECTIONS
        for field in section.fields
        if field.kind == "table"
    ]


def form_keys(window: MainWindow) -> dict[str, str]:
    """Return ``key -> the form that draws it`` for every settings form on the window."""
    return {
        f"{form.section}.{field.name}": form.section
        for form in window.findChildren(SettingsForm)
        for field in form.fields
    }


def _segment(key: str) -> str:
    """Return the last part of a dotted path, which is the name a screen writes."""
    return key.split(".", 1)[1]


def screen_matches(owner: object, key: str) -> bool:
    """Return True when the screen's own source handles ``key``.

    The name is looked for as a whole word, because ``ttl_days`` inside ``ttl_days_label``
    is the same binding and a substring match on ``port`` inside ``important`` is not.
    """
    source = inspect.getsource(type(owner))
    return re.search(rf"(?<![a-z0-9_]){re.escape(_segment(key))}(?![a-z0-9_])", source) is not None


def _unbound(window: MainWindow) -> list[str]:
    """Return every schema key with no form, no verified owner and no declared reason."""
    drawn = form_keys(window)
    found: list[str] = []
    for key in sorted(schema_keys()):
        if key in drawn or key in NOT_A_WIDGET:
            continue
        attribute = DRAWN_BY_SCREEN.get(key)
        if attribute is not None and getattr(window, attribute, None) is not None:
            continue
        path_owner = BOUND_BY_PATH.get(key)
        if path_owner is not None and getattr(getattr(window, path_owner, None), "path", "") == key:
            continue
        found.append(key)
    return found


def test_every_key_is_drawn_or_named(window) -> None:
    """No configuration key may exist without a widget or a named, real owner."""
    unbound = _unbound(window)
    assert not unbound, (
        "configuration keys with no widget and no owner: "
        + ", ".join(unbound)
        + " — draw it in a SettingsForm, or declare it in DRAWN_BY_SCREEN / NOT_A_WIDGET"
    )


def test_every_named_owner_really_handles_its_key(window) -> None:
    """A key may not be delegated to a screen that does not exist or does not use it."""
    for key, attribute in DRAWN_BY_SCREEN.items():
        owner = getattr(window, attribute, None)
        assert owner is not None, f"{key} is owned by window.{attribute}, which does not exist"
        assert screen_matches(owner, key), (
            f"{key} is delegated to {type(owner).__name__}, whose source never mentions "
            f"{_segment(key)!r}: either the screen stopped rendering it, or the entry is stale"
        )
    for key, attribute in BOUND_BY_PATH.items():
        owner = getattr(window, attribute, None)
        assert owner is not None, f"{key} is owned by window.{attribute}, which does not exist"
        assert owner.path == key, f"{attribute} holds {owner.path!r}, not {key!r}"


def test_the_exception_lists_are_honest(window) -> None:
    """A stale entry, or one key claimed twice, is a lie about the bindings."""
    declared = schema_keys()
    drawn = set(form_keys(window))
    for key in (*DRAWN_BY_SCREEN, *BOUND_BY_PATH, *NOT_A_WIDGET):
        assert key in declared, f"{key} is listed but the schema does not declare it"
    clause = set(NOT_A_WIDGET) & (drawn | set(DRAWN_BY_SCREEN) | set(BOUND_BY_PATH))
    assert not clause, f"listed as not a widget and bound somewhere else: {sorted(clause)}"


def test_every_widget_is_bound_to_a_key(window) -> None:
    """Every form widget writes a key the schema declares, and every field has a widget."""
    defaults = Config.defaults()
    for form in window.findChildren(SettingsForm):
        for field in form.fields:
            key = f"{form.section}.{field.name}"
            assert field.name in form.widgets, f"{key} has no widget"
            assert defaults.get(key, _MISSING) is not _MISSING, (
                f"{key} has a widget but the configuration does not declare it"
            )
    assert form_keys(window), "the window built no settings form at all"


def test_no_key_is_drawn_by_two_forms(window) -> None:
    """Two widgets bound to the same key disagree after a save; the last one wins silently.

    That is how the Language screen lost its edits: the Advanced page carried a second
    ``app.language`` widget that applied after the Language page and wrote the old value back.
    """
    owners: dict[str, list[str]] = {}
    for form in window.findChildren(SettingsForm):
        for field in form.fields:
            key = f"{form.section}.{field.name}"
            owners.setdefault(key, []).append(f"{type(form).__name__}#{id(form)}")
    duplicates = {key: found for key, found in owners.items() if len(found) > 1}
    assert not duplicates, f"configuration keys drawn by more than one form: {sorted(duplicates)}"


def test_every_form_is_applied_when_the_user_saves(window) -> None:
    """A form drawn on a page but absent from ``_editors`` silently drops every edit.

    That is exactly how ``capture.region``, ``capture.portal_timeout`` and ``capture.stream``
    were lost: the Wayland crop form existed and looked bound, so the bindings gate passed, but
    ``save()`` never asked it to write its values back into the configuration.
    """
    editors = list(window._editors)

    def owned_by_a_page(form: SettingsForm) -> bool:
        parent = form.parent()
        while parent is not None:
            if parent in editors:
                return True
            parent = parent.parent()
        return False

    # A page that owns its sub-forms writes them from its own ``apply_to_config``, so a
    # form inside a registered page is covered by that page.
    orphans = [
        f"{form.section}.{form.fields[0].name}"
        for form in window.findChildren(SettingsForm)
        if form not in editors and not owned_by_a_page(form)
    ]
    assert not orphans, (
        "settings forms built on the window but never applied on Save: "
        + ", ".join(sorted(orphans))
    )


def test_a_nested_table_has_keys_to_inventory() -> None:
    """A table container is skipped by the gate, so its children must be real keys.

    Skipping ``kind = "table"`` is only honest while the keys inside it are declared
    individually: an empty container would otherwise vanish from the inventory and a
    settings screen could stop rendering every key of it without the gate noticing.
    """
    containers = table_containers()
    assert containers, "the schema declares no nested table at all"
    for path in containers:
        children = schema.fields_at(path)
        assert children, f"{path} is a table container with no keys inside it"


def test_a_key_nobody_draws_fails_the_gate(window, monkeypatch) -> None:
    """The gate really fails: a key added without a widget is caught, not shipped."""
    ghost = schema.Field("ghost_key", "str", "", "A field nobody drew.")
    monkeypatch.setattr(
        schema,
        "SECTIONS",
        (*schema.SECTIONS, schema.Section("ghost", "Ghost", "A test section.", (ghost,))),
    )
    assert _unbound(window) == ["ghost.ghost_key"]
