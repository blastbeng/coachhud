"""The spoken form of an answer: what the voice reads, not what the panel shows.

A panel can show a heading, a URL and a table; a voice cannot read any of that without
spelling the punctuation, reading ``https://…`` character by character and starting a
monologue nobody asked for. So the spoken form is its own render, applied after the
channel template and before synthesis: fenced code, URLs, markdown markers, emoji and
truncation notices are removed, the abbreviations of the answer language are expanded,
the text is cut to its first sentences and, when the language reads digits badly, the
digits are spelt out one by one.

The rules are data, one table per base language: an answer in a language the tables do not
cover is spoken as the model wrote it, which is honest and documented (docs/limitations).
"""

from __future__ import annotations

import re

#: Sentences kept by default: two is what a player can still follow while playing.
DEFAULT_SENTENCES = 2

#: Abbreviations a voice would otherwise read letter by letter, per base language.
ABBREVIATIONS: dict[str, dict[str, str]] = {
    "en": {
        "e.g.": "for example",
        "i.e.": "that is",
        "vs.": "versus",
        "approx.": "approximately",
        "etc.": "et cetera",
        "cf.": "compare",
    },
    "it": {
        "es.": "per esempio",
        "ecc.": "eccetera",
        "ca.": "circa",
        "cfr.": "confronta",
        "approx.": "circa",
    },
    "de": {
        "z. B.": "zum Beispiel",
        "z.B.": "zum Beispiel",
        "bspw.": "beispielsweise",
        "bzw.": "beziehungsweise",
        "ca.": "circa",
        "usw.": "und so weiter",
    },
    "fr": {
        "c.-à-d.": "c'est-à-dire",
        "p. ex.": "par exemple",
        "env.": "environ",
        "etc.": "et cetera",
    },
    "es": {
        "p. ej.": "por ejemplo",
        "aprox.": "aproximadamente",
        "etc.": "etcétera",
    },
    "pt": {
        "p. ex.": "por exemplo",
        "aprox.": "aproximadamente",
        "etc.": "etcetera",
    },
    "ru": {
        "т.е.": "то есть",  # noqa: RUF001 - Cyrillic, not a Latin lookalike
        "т.д.": "так далее",
        "т.п.": "тому подобное",
        "напр.": "например",
    },
    "pl": {
        "np.": "na przykład",
        "tzn.": "to znaczy",
        "itd.": "i tak dalej",
        "itp.": "i tym podobne",
        "m.in.": "między innymi",
    },
    "tr": {
        "örn.": "örneğin",
        "vb.": "ve benzeri",
        "vd.": "ve diğerleri",
        "bkz.": "bakınız",  # noqa: RUF001 - Turkish dotless i
        "yakl.": "yaklaşık",  # noqa: RUF001 - Turkish dotless i
    },
    "ja": {
        "e.g.": "たとえば",
        "i.e.": "つまり",
        "etc.": "など",
        "vs.": "対",
    },
    "ko": {
        "e.g.": "예를 들어",
        "i.e.": "즉",
        "etc.": "등",
        "vs.": "대",
    },
    "zh": {
        "e.g.": "例如",
        "i.e.": "即",
        "etc.": "等等",
        "vs.": "对比",
    },
    "th": {
        "e.g.": "เช่น",
        "i.e.": "กล่าวคือ",
        "etc.": "ฯลฯ",
        "vs.": "เทียบกับ",
    },
}

#: Digit words, spelled one digit at a time: an id or a cooldown read as a number is
#: unreadable in half the languages the interface ships.
DIGIT_WORDS: dict[str, tuple[str, ...]] = {
    "en": ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"),
    "it": ("zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"),
    "de": ("null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun"),
    "fr": ("zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf"),
    "es": ("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"),
    "pt": ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"),
    "ru": ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"),
    "pl": (
        "zero",
        "jeden",
        "dwa",
        "trzy",
        "cztery",
        "pięć",
        "sześć",
        "siedem",
        "osiem",
        "dziewięć",
    ),
    "tr": (
        "sıfır",  # noqa: RUF001 - Turkish dotless i
        "bir",
        "iki",
        "üç",
        "dört",
        "beş",
        "altı",  # noqa: RUF001 - Turkish dotless i
        "yedi",
        "sekiz",
        "dokuz",
    ),
    "ja": ("ゼロ", "いち", "に", "さん", "よん", "ご", "ろく", "なな", "はち", "きゅう"),
    "ko": ("영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"),
    "zh": ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九"),
    "th": ("ศูนย์", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"),
}

_FENCED = re.compile(r"```.*?(?:```|\Z)", re.S)
_INLINE_CODE = re.compile(r"`+([^`]*)`+")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"\b(?:https?://|www\.|ftp://)\S+", re.I)
_HTML = re.compile(r"</?[A-Za-z][^>]*>")
_EMPHASIS = re.compile(r"(?<!\w)(\*{1,3}|_{1,3})(\S(?:.*?\S)?)\1(?!\w)")
_RULE = re.compile(r"^[ \t]*(?:[-*_][ \t]*){3,}$", re.M)
_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]*", re.M)
_QUOTE = re.compile(r"^[ \t]*>[ \t]?", re.M)
_BULLET = re.compile(r"^[ \t]*(?:[-*+•]|\d{1,2}[.)])[ \t]+", re.M)
_PIPES = re.compile(r"[ \t]*\|[ \t]*")
_TRUNCATED = re.compile(r"\s*…?\s*\((?:truncated|\d+ more lines not shown)\)", re.I)
_EMOJI = re.compile(
    "[\u2190-\u21ff\u2300-\u23ff\u2460-\u24ff\u25a0-\u27bf\u2b00-\u2bff"
    "\u200d\ufe0e\ufe0f\U0001f000-\U0001faff]"
)
_SPACES = re.compile(r"\s+")
_DIGITS = re.compile(r"\d+")
_ASCII_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_CJK_SENTENCE = re.compile(r"(?<=[。！？；])")  # noqa: RUF001 - full-width punctuation
_CJK_ENDERS = ("。", "！", "？", "；")  # noqa: RUF001 - full-width punctuation
_PROTECTED = re.compile(r"(?<=\d)\.(?=\d)|\b(?:Mr|Mrs|Ms|Dr|Dott|Sig|Prof|St|No|Jr|Sr)\.", re.I)


def split_locale(code: str) -> tuple[str, str]:
    """Return the normalised locale and its base language: ``ru-RU`` gives ``("ru-RU", "ru")``."""
    cleaned = str(code or "").strip().replace("_", "-")
    if not cleaned:
        return "", ""
    base = cleaned.split("-")[0].lower()
    return cleaned, base


def expand_abbreviations(text: str, language: str) -> str:
    """Replace the abbreviations of ``language`` with what a voice should read."""
    table = ABBREVIATIONS.get(language, {})
    for abbreviation in sorted(table, key=len, reverse=True):
        spoken = table[abbreviation]
        pattern = re.compile(rf"(?<!\w){re.escape(abbreviation)}(?!\w)", re.I)
        text = pattern.sub(spoken, text)
    return text


def spell_digits(text: str, language: str) -> str:
    """Spell every digit of every number, when the language has a table for it."""
    words = DIGIT_WORDS.get(language)
    if not words:
        return text
    return _DIGITS.sub(lambda match: " ".join(words[int(digit)] for digit in match.group(0)), text)


def split_sentences(text: str) -> list[str]:
    """Return the sentences of ``text``, keeping decimals and honorifics intact."""
    kept: list[str] = []

    def stash(match: re.Match[str]) -> str:
        kept.append(match.group(0))
        return f"\u0001{len(kept) - 1}\u0001"

    guarded = _PROTECTED.sub(stash, text)
    parts: list[str] = []
    for chunk in _ASCII_SENTENCE.split(guarded):
        parts.extend(part for part in _CJK_SENTENCE.split(chunk) if part.strip())
    return [
        re.sub(r"\u0001(\d+)\u0001", lambda match: kept[int(match.group(1))], part)
        for part in parts
    ]


def first_sentences(text: str, count: int) -> str:
    """Return the first ``count`` sentences, keeping decimals and honorifics intact."""
    parts = split_sentences(text)
    if count > 0:
        parts = parts[:count]
    joined = ""
    for part in (part.strip() for part in parts):
        # A language that ends a sentence with its own punctuation needs no space after it.
        if joined and not joined.endswith(_CJK_ENDERS):
            joined += " "
        joined += part
    return joined


def flatten(text: str) -> str:
    """Reduce an answer to one line of plain, speakable text."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _FENCED.sub(" ", cleaned)
    cleaned = _IMAGE.sub(lambda match: f" {match.group(1)} ", cleaned)
    cleaned = _LINK.sub(lambda match: f" {match.group(1)} ", cleaned)
    cleaned = _URL.sub(" ", cleaned)
    cleaned = _HTML.sub(" ", cleaned)
    cleaned = _INLINE_CODE.sub(lambda match: match.group(1), cleaned)
    cleaned = _RULE.sub("", cleaned)
    cleaned = _HEADING.sub("", cleaned)
    cleaned = _QUOTE.sub("", cleaned)
    cleaned = _BULLET.sub("", cleaned)
    cleaned = _PIPES.sub(" ", cleaned)
    cleaned = _EMPHASIS.sub(lambda match: match.group(2), cleaned)
    cleaned = _TRUNCATED.sub("", cleaned)
    cleaned = _EMOJI.sub("", cleaned)
    cleaned = cleaned.replace("…", ".")
    cleaned = _SPACES.sub(" ", cleaned)
    return cleaned.strip(" \t\n-–—")  # noqa: RUF001 - dashes the model writes


def spoken_form(
    text: str,
    *,
    locale: str = "en",
    sentences: int = DEFAULT_SENTENCES,
    spell_numbers: bool = False,
) -> str:
    """Return what the voice reads for ``text``: flat, expanded, capped, optionally spelt."""
    _, language = split_locale(locale)
    flat = flatten(text)
    if not flat:
        return ""
    expanded = expand_abbreviations(flat, language)
    capped = first_sentences(expanded, max(0, int(sentences)))
    if spell_numbers:
        capped = spell_digits(capped, language)
    return _SPACES.sub(" ", capped).strip()


def spoken_sentences(
    text: str,
    *,
    locale: str = "en",
    sentences: int = DEFAULT_SENTENCES,
    spell_numbers: bool = False,
) -> tuple[str, ...]:
    """Return the spoken form one sentence at a time, in the order the voice reads it.

    The voice is a process, a synthesizer or an HTTP request: handing it the whole answer
    makes it start after the last sentence has been prepared, while handing it one sentence
    at a time makes it start with the first. Same text, same cap, same spoken form — only
    the unit the backend receives changes, and it is the unit the backend already works
    with (``stop`` between sentences is how a new answer replaces an old one).
    """
    spoken = spoken_form(
        text,
        locale=locale,
        sentences=sentences,
        spell_numbers=spell_numbers,
    )
    if not spoken:
        return ()
    return tuple(part.strip() for part in split_sentences(spoken) if part.strip())


__all__ = [
    "ABBREVIATIONS",
    "DEFAULT_SENTENCES",
    "DIGIT_WORDS",
    "expand_abbreviations",
    "first_sentences",
    "flatten",
    "spell_digits",
    "split_locale",
    "split_sentences",
    "spoken_form",
    "spoken_sentences",
]
