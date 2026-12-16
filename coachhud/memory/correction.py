"""One advisory, corrected from wherever the player clicked.

The overlay is click-through by contract, so a correction can only happen in a control
that accepts input: the history panel, the ask box, the Learned panel. All of them read
the same thing — one stored record — and write the same scoped fact, so what the coach is
told does not depend on which button was pressed. The glue lives here, out of the widgets,
so both paths are testable headless and cannot drift apart.

Two different things come out of this module, and they are not the same fact:

* :func:`correct_advice` stores ``entity.ownership:<subject> = mine|enemy|neutral`` — the
  player said whose those entities are, and that outranks a fresh guess;
* :func:`reject_advice` stores ``advice.rejected:<fingerprint>`` — the player said the
  sentence itself was wrong, which is not an ownership label at all.

``unknown`` is a valid ownership and never a synonym for ``enemy``: the store records what
the player said, and a correction is only ever ``user-corrected``.
"""

from __future__ import annotations

from typing import Any

from coachhud.memory.facts import (
    SCOPE_GAME,
    SCOPE_SESSION,
    SCOPES,
    Fact,
    FactError,
    FactStore,
    ownership_of,
)

#: Longest piece of the advisory kept in the evidence, so a stored fact stays readable.
EVIDENCE_ADVICE_CAP = 160


class CorrectionError(ValueError):
    """The correction cannot be stored; :attr:`reason` names the message to show.

    The widget owns the wording, so the translated sentence is chosen where the translator
    is, and this module says only which of them applies: ``no_advice`` (nothing to correct)
    or ``no_subject`` (nothing was named).
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason


def advice_text(record: dict[str, Any] | None) -> str:
    """Return the advisory a record holds, with its whitespace collapsed."""
    return " ".join(str((record or {}).get("answer") or "").split())


def advice_identifier(record: dict[str, Any] | None) -> str:
    """Return the advisory's short id, the ``#<id>`` the prompt and the history row print."""
    return str((record or {}).get("fingerprint") or "").strip()


def advice_subject(record: dict[str, Any] | None, typed: str = "") -> str:
    """Return the subject to correct: what the player typed, or the record's first entity.

    A record written by a build that tracks entities carries their names, so the two-click
    path is "select the advisory, pick whose they are". Without them the field is the only
    source, and an empty one is reported as :attr:`CorrectionError.reason` ``no_subject``.
    """
    clean = " ".join(str(typed or "").split())
    if clean:
        return clean
    entities = (record or {}).get("entities")
    if isinstance(entities, list) and entities:
        return " ".join(str(entities[0]).split())
    return ""


def correction_evidence(record: dict[str, Any] | None, ownership: str) -> str:
    """Return the evidence stored with the fact: the one advisory it corrects.

    The advice id is the fingerprint the coaching loop already prints as ``#<id>``, so the
    same token names this advisory in the prompt, in the history, in the request log and in
    the learned fact. A record written before the id existed has none, and the timestamp
    plus the text are what is left.
    """
    payload = record or {}
    advice = advice_text(payload)[:EVIDENCE_ADVICE_CAP]
    advice_id = advice_identifier(payload)
    named = f"advice #{advice_id}" if advice_id else "the advice"
    stamp = str(payload.get("time") or "").strip()
    where = f"{named} of {stamp}" if stamp else named
    head = f"ownership {ownership}: the player corrected {where}"
    return f"{head} ({advice})" if advice else head


def check_scope(scope: str) -> str:
    """Return the scope, refusing anything that is not ``game`` or ``session``."""
    clean = str(scope or SCOPE_GAME).strip()
    if clean not in SCOPES:
        raise FactError(f"scope must be one of {', '.join(SCOPES)}, got {scope!r}")
    return clean


def correct_advice(
    store: FactStore,
    record: dict[str, Any] | None,
    ownership: str,
    *,
    subject: str = "",
    scope: str = SCOPE_GAME,
) -> tuple[Fact, str]:
    """Store "those entities are mine/enemy/neutral" for one advisory.

    Returns the fact and the subject it was stored for, so the caller can say what was
    learned without re-deriving it. Raises :class:`CorrectionError` when there is no
    advisory or no subject, and :class:`FactError` when the ownership or scope is invalid.
    """
    if record is None or not advice_text(record):
        raise CorrectionError("no_advice")
    named = advice_subject(record, subject)
    if not named:
        raise CorrectionError("no_subject")
    label = ownership_of(ownership)
    where = check_scope(scope)
    fact = store.correct_ownership(
        named,
        label,
        scope=where,
        evidence=correction_evidence(record, label),
    )
    if fact is None:
        raise CorrectionError("learning_off", str(store.state))
    return fact, named


def reject_advice(
    store: FactStore,
    record: dict[str, Any] | None,
    *,
    scope: str = SCOPE_GAME,
) -> tuple[Fact, str]:
    """Record that the advisory itself was wrong, so the coach stops repeating it.

    This is not an ownership label: ``unknown`` is an honest "the tracker could not tell",
    while this says the sentence was wrong. It is a fact like any other, with a source and
    a scope, and the Learned panel can show and forget it.
    """
    advice = advice_text(record)
    if not advice:
        raise CorrectionError("no_advice")
    where = check_scope(scope)
    fact = store.learn(
        store.rejection_key(advice),
        advice[:120],
        scope=where,
        source="user-corrected",
        evidence=correction_evidence(record, "rejected"),
        weight=1.5,
    )
    if fact is None:
        raise CorrectionError("learning_off", str(store.state))
    return fact, advice


__all__ = [
    "EVIDENCE_ADVICE_CAP",
    "SCOPE_GAME",
    "SCOPE_SESSION",
    "CorrectionError",
    "advice_identifier",
    "advice_subject",
    "advice_text",
    "check_scope",
    "correct_advice",
    "correction_evidence",
    "reject_advice",
]
