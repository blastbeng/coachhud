"""The row labels of the schema-driven forms, and the catalogue key each one has.

A settings row is built from ``coachhud.config.schema``, so its label used to be derived
from the field name (``panel_max_lines`` → "Max lines") in every language: a German window
showed a translated tab title over an English form, and that was the last English surface
in a shipped locale. The derivation stays, because it is what makes a new schema key
readable the day it is written, but it is now the *fallback*: the label the user sees comes
from ``field.<section>.<name>.label``, and the English catalogue holds the same text the
derivation produces, so nothing moves for ``en``.

This module is deliberately Qt-free. The documentation and translation gates run on a Linux
runner where PySide6 imports and its shared libraries do not, so the key format and the
fallback have to be readable without a widget ever being built — the same reason
:mod:`coachhud.ui.sections` exists.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only, and Qt is not imported here
    from coachhud.config.schema import Field
    from coachhud.i18n import Translator

#: Name fragments that are acronyms, not words, and are therefore upper-cased in a label.
#: The schema spells them in lower case (``api_key``, ``vram_headroom_mb``, ``db_path``) and
#: capitalising only the first letter of the name gives "Api key" and "Vram headroom mb" on
#: every one of the seven shipped languages. Deliberately not in the set: ``s`` and ``ms``
#: (seconds and milliseconds are units, not acronyms), ``k`` (``top_k`` is read as "top k"
#: everywhere the retrieval literature does), ``x``/``y`` (coordinates) and ``ttl``
#: (``ttl`` and ``TTL`` are both read as the acronym, and the shorter row is the clearer one).
ACRONYMS = frozenset(
    {
        "api",
        "cpu",
        "cse",
        "cuda",
        "db",
        "dpi",
        "fps",
        "gguf",
        "gpu",
        "hdr",
        "hf",
        "http",
        "https",
        "hwnd",
        "id",
        "jpeg",
        "json",
        "kv",
        "llm",
        "mb",
        "mcp",
        "ocr",
        "png",
        "px",
        "ram",
        "rocm",
        "sse",
        "toml",
        "tts",
        "ui",
        "uri",
        "url",
        "vram",
        "vulkan",
    }
)


def humanised(name: str, prefix: str = "") -> str:
    """Return the label a field name produces when no translation is found.

    A fragment that names an acronym is upper-cased, so the row reads ``API key``, ``DB
    path``, ``TTS enabled`` and ``VRAM headroom MB``; every other fragment is a word and
    only the first one is capitalised. ``prefix`` drops the surface prefix the form already
    put in its section title (``panel_``, ``toast_``, ``tts_``): the Overlay page does not
    need every row to start with the word "Panel".
    """
    stem = name[len(prefix) :] if prefix and name.startswith(prefix) else name
    words = [word for word in stem.split("_") if word]
    if not words:
        return ""
    text = " ".join(word.upper() if word in ACRONYMS else word for word in words)
    if words[0] not in ACRONYMS:
        text = text[:1].upper() + text[1:]
    return text


def field_key(section: str, name: str) -> str:
    """Return the catalogue key of one row label: ``field.<section>.<name>.label``.

    Section and field name, not the widget: the same field is rendered on two pages with
    two different prefixes (the voice rows on Voice, the overlay rows on Overlay) and it is
    the field, not the page, that has one label to translate.
    """
    return f"field.{section}.{name}.label"


def field_label(
    translator: Translator,
    section: str,
    field: Field,
    prefix: str = "",
) -> str:
    """Return the label to show for ``field``, translated when the catalogue has it.

    ``Translator.text`` hands back the key itself when neither the language nor the English
    catalogue knows it, which is exactly the signal needed: a key that came back unchanged
    means "not translated yet", and the row falls back to :func:`humanised` instead of
    showing ``field.triggers.warmup_frames.label`` to a player.
    """
    key = field_key(section, field.name)
    text = translator.text(key)
    if text == key or not text.strip():
        return humanised(field.name, prefix)
    return text


__all__ = ["ACRONYMS", "field_key", "field_label", "humanised"]
