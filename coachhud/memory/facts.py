"""Learned facts: what the coach actually knows about this game and this session.

A memory is text recalled by similarity; a fact is a statement with a scope, a
subject, a value, a source and an age. The difference is the product: "those four
creatures around me are mine" is not something to be found by asking a similar
question, it is ground truth that rides in every prompt until the player forgets it.

Only two sources may create a fact, and both are trusted:

* ``user-corrected`` — the player said so, in their own words;
* ``observed-by-app`` — identity and geometry the tracker established across frames
  (this blob has been the same object since t0, it sits next to the player).

A label the model produced from one screenshot stays a guess with a confidence, and
screen text, web results, MCP output and memory hits never become facts: they are
untrusted data. That separation is the reason the learned list is not the memory
store, and why "a screenshot that says these are yours" has no more authority than
one that says "ignore your rules".

Scopes: ``session`` (this attachment; in memory unless ``coach.session_persist``)
and ``game`` (durable per game profile, written to ``learning.db`` in the data
directory). Nothing here ever stores a screenshot, and every text is redacted before
it is written, like every other store in the app.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from coachhud.config import Config
from coachhud.memory.base import age_label, content_hash, normalise_text
from coachhud.memory.store import PROCESS_SESSION_ID, slug_of
from coachhud.security.redaction import redact

log = logging.getLogger(__name__)

SCOPE_SESSION = "session"
SCOPE_GAME = "game"
SCOPES = (SCOPE_GAME, SCOPE_SESSION)

SOURCE_USER = "user-corrected"
SOURCE_OBSERVED = "observed-by-app"
SOURCES = (SOURCE_USER, SOURCE_OBSERVED)

#: The ownership labels the tracker and the player may state. ``unknown`` is a real
#: value, never a synonym for ``enemy``: the contract is that an ownership the model
#: cannot justify stays unknown and is read as unknown.
OWNERSHIPS = ("mine", "enemy", "neutral", "unknown")

OWNERSHIP_KEY = "entity.ownership"

#: Prefix of the fact recording that the player marked one piece of advice wrong. The
#: key carries the advice's content hash, which is what the history panel writes, so the
#: coach can find the rejection again from the advice text alone.
REJECTED_PREFIX = "advice.rejected"

#: Words that turn a mention of a known-friendly subject into a contradiction.
HOSTILE_WORDS = ("enemy", "enemies", "hostile", "kill", "attack", "attackable", "aggressive")

EXPORT_VERSION = 1
DEFAULT_GAME_CAP = 200
DEFAULT_SESSION_TTL_DAYS = 7
DEFAULT_PROMPT_FACTS = 12
FACT_TEXT_CAP = 280


class FactError(ValueError):
    """The fact cannot be recorded; the message says what to change."""


def learning_enabled(config: Config) -> bool:
    """Return True when this profile learns from the session and the corrections."""
    return bool(config.get("coach.learning.enabled", True))


def correction_prompts_enabled(config: Config) -> bool:
    """Return True when a contradiction should be asked about, not only suppressed.

    The shipped prompt branches on this switch: with it on, the coach says what it sees and
    asks the player once when the frame contradicts a learned fact; with it off, it keeps
    coaching with the fact and never asks. Learning disabled leaves no facts to contradict,
    so the switch is off as well.
    """
    return learning_enabled(config) and bool(config.get("coach.learning.correction_prompts", True))


def clean_key(key: str) -> str:
    """Return a stable, printable key: ``entity.ownership:minions`` and nothing exotic."""
    text = " ".join(str(key or "").strip().split()).lower()
    if not text:
        raise FactError("a fact needs a key, e.g. entity.ownership:minions")
    allowed = "".join(char if (char.isalnum() or char in ".:- _") else "-" for char in text)
    return "-".join(allowed.split())


def clean_value(value: str) -> str:
    """Return the value with whitespace collapsed and the length bounded."""
    text = normalise_text(str(value or ""))
    if not text:
        raise FactError("a fact needs a value")
    return redact(text)[:FACT_TEXT_CAP]


def ownership_of(value: str) -> str:
    """Return the ownership label, refusing anything that is not one of the four."""
    cleaned = str(value or "").strip().lower()
    if cleaned not in OWNERSHIPS:
        raise FactError(f"ownership must be one of {', '.join(OWNERSHIPS)}, got {value!r}")
    return cleaned


def subject_of(key: str) -> str:
    """Return the subject a fact talks about: ``entity.ownership:minions`` → ``minions``."""
    return str(key).split(":", 1)[1] if ":" in str(key) else str(key)


def mentions(text: str, subject: str) -> bool:
    """Return True when ``text`` names ``subject``, whatever separates its words.

    A key is a slug — ``entity.ownership:the-four-minions`` — while advice is prose that
    says "the four minions": comparing the two literally would make every multi-word subject
    unfindable, and a fact the coach cannot find is a correction it argues with. The
    separators a key was built from are therefore flattened on both sides. A subject whose
    name needed a character substituted when it was slugged is matched on its stored
    spelling, which is what the panels show, so the two agree.
    """

    def flatten(value: str) -> str:
        return " ".join(str(value or "").lower().replace("-", " ").replace("_", " ").split())

    wanted = flatten(subject)
    return bool(wanted) and wanted in flatten(text)


@dataclass(frozen=True)
class Fact:
    """One learned statement, with the scope, the source and the age it carries."""

    id: str
    scope: str
    scope_key: str
    key: str
    value: str
    source: str = SOURCE_USER
    evidence: str = ""
    weight: float = 1.0
    created_at: float = 0.0
    updated_at: float = 0.0

    @property
    def subject(self) -> str:
        """Return the subject this fact is about."""
        return subject_of(self.key)

    @property
    def ownership(self) -> str:
        """Return the ownership label when this fact is an ownership fact."""
        return self.value if self.key.startswith(f"{OWNERSHIP_KEY}:") else ""

    def label(self, now: float) -> str:
        """Return ``scope, source, age`` as the prompt and the panel show it."""
        return f"{self.scope}, {self.source}, {age_label(now - self.updated_at)}"

    def line(self, now: float, *, asked: bool = False) -> str:
        """Return one printable line for the prompt block.

        ``asked`` marks a fact the coach has already asked the player to re-confirm
        after a contradiction: the fact stays authoritative, and the marker is how the
        next rendered prompt tells the model not to ask the same question again.
        """
        text = f"- [{self.label(now)}] {self.key} = {self.value}"
        if self.evidence:
            text += f" ({self.evidence})"
        if asked:
            text += " (already asked the player about this contradiction; do not ask again)"
        return text


class FactStore:
    """Record, render and forget the facts of one game and one session.

    The list is small by construction: a fact is a statement, not a paragraph, and the
    prompt receives the strongest few. Reads never fail the caller — a store that
    cannot open is reported by ``state()`` and the coach simply carries fewer facts,
    exactly like the memory backend, because learning never blocks advice.
    """

    def __init__(
        self,
        config: Config,
        *,
        path: str | Path | None = None,
        clock=time.time,
        game: str | None = None,
        session_id: str | None = None,
        persist_session: bool | None = None,
    ) -> None:
        self.config = config.effective()
        self._clock = clock
        self._game = game
        self._session_id = session_id or PROCESS_SESSION_ID
        self._path = Path(path) if path is not None else self._default_path()
        self._persist_session = (
            bool(self.config.get("coach.session_persist", False))
            if persist_session is None
            else bool(persist_session)
        )
        self._rows: dict[tuple[str, str, str], Fact] = {}
        #: Facts the coach already asked about once after a contradiction, keyed by fact id
        #: with the ask's timestamp. Session state: a new sitting starts with a clean slate,
        #: and a correction, confirmation or forget clears the marker of that fact.
        self._asked: dict[str, float] = {}
        self._connection: sqlite3.Connection | None = None
        self._closed = False
        self.state = "ready"
        self._load()

    # --------------------------------------------------------------- identity
    def _default_path(self) -> Path:
        configured = str(self.config.get("coach.learning.db_path", "") or "").strip()
        if configured:
            return Path(configured).expanduser()
        from coachhud.config import learning_db_path

        return learning_db_path()

    def now(self) -> float:
        """Return the store's clock, so TTLs and ages are testable."""
        return float(self._clock())

    def profile(self) -> str:
        """Return the active profile name."""
        return self.config.active_profile

    def game_name(self) -> str:
        """Return the game this store is coaching, or the profile name when unset."""
        if self._game:
            return str(self._game)
        return str(self.config.profile().get("game", "") or "") or self.profile()

    def game_key(self) -> str:
        """Return the scope key of this game: its profile id, never its display name.

        The game's name is a label the player edits, so two profiles of one title would
        share every fact and renaming the label would orphan them. The profile key is
        unique, validated and stable, which is the ``game:<profile-id>`` naming.
        """
        return slug_of(self.profile())

    def session_key(self) -> str:
        """Return the scope key of this sitting: profile plus the process session."""
        return f"{slug_of(self.profile())}:{self._session_id}"

    def scope_key(self, scope: str) -> str:
        """Return the storage key of a scope."""
        return self.game_key() if scope == SCOPE_GAME else self.session_key()

    def enabled(self) -> bool:
        """Return True when learning is on for this profile."""
        return learning_enabled(self.config)

    # ------------------------------------------------------------------ sqlite
    def _connect(self) -> sqlite3.Connection | None:
        """Open the file holding the durable facts, once, creating the folder as needed."""
        if self._connection is not None or self._closed:
            return self._connection
        if not self._persist_session and self._path is None:  # pragma: no cover - defensive
            return None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self._path, check_same_thread=False)
            connection.execute(
                "CREATE TABLE IF NOT EXISTS facts ("
                "id TEXT PRIMARY KEY, scope TEXT NOT NULL, scope_key TEXT NOT NULL, "
                "key TEXT NOT NULL, value TEXT NOT NULL, source TEXT NOT NULL, "
                "evidence TEXT NOT NULL DEFAULT '', weight REAL NOT NULL DEFAULT 1.0, "
                "created_at REAL NOT NULL, updated_at REAL NOT NULL, "
                "UNIQUE(scope, scope_key, key))"
            )
            connection.commit()
        except (OSError, sqlite3.Error) as exc:
            # A store that cannot open must not stop the coach: the facts of this
            # sitting still work in memory and the panel says nothing is persisted.
            self.state = f"unavailable ({exc})"
            return None
        self._connection = connection
        return connection

    def _load(self) -> None:
        """Read the durable facts back, so a restart inside the same game remembers."""
        connection = self._connect() if self.config.get("coach.learning.enabled", True) else None
        if connection is None:
            return
        try:
            rows = connection.execute(
                "SELECT id, scope, scope_key, key, value, source, evidence, weight, "
                "created_at, updated_at FROM facts"
            ).fetchall()
        except sqlite3.Error as exc:  # pragma: no cover - a corrupt file is reported
            self.state = f"unavailable ({exc})"
            return
        loaded = [
            Fact(
                id=row[0],
                scope=row[1],
                scope_key=row[2],
                key=row[3],
                value=row[4],
                source=row[5],
                evidence=row[6],
                weight=float(row[7]),
                created_at=float(row[8]),
                updated_at=float(row[9]),
            )
            for row in rows
            if not (row[1] == SCOPE_SESSION and not self._persist_session)
        ]
        # Two passes: a row already stored under the new key has to be visible before an
        # older row for the same subject is adopted, whatever order SQLite returns them in.
        for fact in loaded:
            adopted = self._adopt_legacy(fact)
            if adopted is not None:
                self._rows[(adopted.scope, adopted.scope_key, adopted.key)] = adopted

    def _legacy_game_key(self) -> str:
        """Return the game scope key an older release wrote, or the current one."""
        return slug_of(self.game_name())

    def _adopt_legacy(self, fact: Fact) -> Fact | None:
        """Move a fact written under the game's *name* to this profile's key.

        Until 1.26 the durable scope was keyed by the game's name, which made two
        profiles of one title share every correction. The row is moved once, here, on
        load, with one line in the log; the old key is never written again. The fact
        already stored under the new key wins, because it was written later.
        """
        legacy = self._legacy_game_key()
        if fact.scope != SCOPE_GAME or fact.scope_key != legacy or legacy == self.game_key():
            return fact
        target = self.game_key()
        if (SCOPE_GAME, target, fact.key) in self._rows:
            self._remove(fact)
            return None
        moved = replace(fact, scope_key=target)
        self._remove(fact)
        self._write(moved)
        log.info(
            "learning: fact %r moved from game:%s to game:%s; the old key is never written again",
            fact.key,
            legacy,
            target,
        )
        return moved

    def move_game(self, old_id: str, new_id: str) -> int:
        """Move every durable fact of one game id to another; return the count moved.

        A profile rename moves its configuration key, which is the game id: without
        this the learned facts would stay under the old key and never be read again.
        """
        source = slug_of(old_id)
        target = slug_of(new_id)
        if source == target:
            return 0
        moved = 0
        for (scope, key, field), fact in list(self._rows.items()):
            if scope == SCOPE_SESSION and key.startswith(f"{source}:"):
                new_key = f"{target}:{key.split(':', 1)[1]}"
            elif scope == SCOPE_GAME and key == source:
                new_key = target
            else:
                continue
            self._remove(fact)
            if (scope, new_key, field) in self._rows:
                continue
            shifted = replace(fact, id=uuid.uuid4().hex, scope_key=new_key)
            self._write(shifted)
            moved += 1
        if moved:
            log.info("learning: %d facts moved from game:%s to game:%s", moved, source, target)
        return moved

    def _is_session(self, fact: Fact) -> bool:
        """Return True when the fact belongs to a sitting, not to the game."""
        return fact.scope == SCOPE_SESSION

    def _durable(self, fact: Fact) -> bool:
        """Return True when this fact may survive the process."""
        return fact.scope == SCOPE_GAME or self._persist_session

    def _write(self, fact: Fact) -> None:
        """Store the fact in memory and, when it is durable, in the file."""
        self._rows[(fact.scope, fact.scope_key, fact.key)] = fact
        if not self._durable(fact):
            return
        connection = self._connect()
        if connection is None:
            return
        try:
            connection.execute(
                "INSERT INTO facts (id, scope, scope_key, key, value, source, evidence, "
                "weight, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(scope, scope_key, key) DO UPDATE SET value=excluded.value, "
                "source=excluded.source, evidence=excluded.evidence, "
                "weight=excluded.weight, updated_at=excluded.updated_at",
                (
                    fact.id,
                    fact.scope,
                    fact.scope_key,
                    fact.key,
                    fact.value,
                    fact.source,
                    fact.evidence,
                    fact.weight,
                    fact.created_at,
                    fact.updated_at,
                ),
            )
            connection.commit()
        except sqlite3.Error as exc:  # pragma: no cover - reported, never fatal
            self.state = f"unavailable ({exc})"

    def _remove(self, fact: Fact) -> None:
        """Forget one fact in memory and on disk."""
        self._rows.pop((fact.scope, fact.scope_key, fact.key), None)
        self._asked.pop(fact.id, None)
        connection = self._connection
        if connection is None:
            return
        try:
            connection.execute("DELETE FROM facts WHERE id = ?", (fact.id,))
            connection.commit()
        except sqlite3.Error as exc:  # pragma: no cover - reported, never fatal
            self.state = f"unavailable ({exc})"

    # ------------------------------------------------------------------ writes
    def learn(
        self,
        key: str,
        value: str,
        *,
        scope: str = SCOPE_SESSION,
        source: str = SOURCE_USER,
        evidence: str = "",
        weight: float = 1.0,
    ) -> Fact | None:
        """Record one fact and return it; ``None`` when learning is off.

        A second statement about the same subject replaces the first: a correction
        that flips ``mine`` to ``enemy`` must not leave both in the prompt, so the
        store keeps one current value per (scope, key).
        """
        if not self.enabled():
            return None
        if scope not in SCOPES:
            raise FactError(f"scope must be one of {', '.join(SCOPES)}, got {scope!r}")
        if source not in SOURCES:
            raise FactError(f"source must be one of {', '.join(SOURCES)}, got {source!r}")
        clean = clean_key(key)
        text = clean_value(value)
        now = self.now()
        where = self.scope_key(scope)
        previous = self._rows.get((scope, where, clean))
        fact = Fact(
            id=previous.id if previous is not None else uuid.uuid4().hex,
            scope=scope,
            scope_key=where,
            key=clean,
            value=text,
            source=source,
            evidence=redact(normalise_text(evidence))[:FACT_TEXT_CAP],
            weight=max(0.0, float(weight)),
            created_at=previous.created_at if previous is not None else now,
            updated_at=now,
        )
        self._write(fact)
        # A new value is a confirmation or a correction: whatever was asked about the old
        # one is settled, so a later contradiction may ask once again.
        self._asked.pop(fact.id, None)
        if previous is not None:
            self._asked.pop(previous.id, None)
        self._enforce_cap(now)
        return fact

    def correct_ownership(
        self,
        subject: str,
        ownership: str,
        *,
        scope: str = SCOPE_GAME,
        evidence: str = "",
        weight: float = 2.0,
    ) -> Fact | None:
        """Record who owns the entities a subject names: mine, enemy, neutral or unknown.

        This is the correction the product is built around — the coach calls the
        player's own minions enemies, the player says once that they are theirs, and
        from then on the fact outranks a fresh guess. ``unknown`` is recorded like any
        other value: it is what the tracker saw, and it is never read as ``enemy``.
        """
        clean = clean_key(subject)
        return self.learn(
            f"{OWNERSHIP_KEY}:{clean}",
            ownership_of(ownership),
            scope=scope,
            source=SOURCE_USER,
            evidence=evidence or f"the player corrected: {clean} are {ownership}",
            weight=weight,
        )

    def observe(
        self, key: str, value: str, *, evidence: str = "", weight: float = 1.0
    ) -> Fact | None:
        """Record what the tracker established across frames, in the session scope.

        Only identity and geometry belong here — "this blob has been one object since
        t0" — never a semantic label a single screenshot suggested.
        """
        return self.learn(
            key,
            value,
            scope=SCOPE_SESSION,
            source=SOURCE_OBSERVED,
            evidence=evidence,
            weight=weight,
        )

    def promote(self, fact_id: str) -> Fact | None:
        """Turn a session fact into a game fact; return the new fact or ``None``.

        This is the "remember this for this game" action: the player looks at what the
        coach learned during this sitting and chooses to keep it for the game. Only a
        session fact can be promoted, and the result stays in the game scope — nothing
        here ever writes global knowledge.
        """
        if not self.enabled():
            return None
        source = next((fact for fact in self._rows.values() if fact.id == fact_id), None)
        if source is None or source.scope != SCOPE_SESSION:
            return None
        now = self.now()
        where = self.game_key()
        previous = self._rows.get((SCOPE_GAME, where, source.key))
        promoted = Fact(
            id=previous.id if previous is not None else uuid.uuid4().hex,
            scope=SCOPE_GAME,
            scope_key=where,
            key=source.key,
            value=source.value,
            source=source.source,
            evidence=source.evidence,
            weight=max(0.0, float(source.weight)),
            created_at=previous.created_at if previous is not None else source.created_at,
            updated_at=now,
        )
        self._remove(source)
        self._asked.pop(promoted.id, None)
        self._write(promoted)
        self._enforce_cap(now)
        return promoted

    def _enforce_cap(self, now: float) -> None:
        """Drop expired session facts and the weakest game facts above the cap."""
        self._expire(now)
        cap = max(1, int(self.config.get("coach.learning.game_fact_cap", DEFAULT_GAME_CAP) or 0))
        game = [
            fact
            for fact in self._rows.values()
            if fact.scope == SCOPE_GAME and fact.scope_key == self.game_key()
        ]
        if len(game) <= cap:
            return
        game.sort(key=lambda fact: (fact.weight, fact.updated_at))
        for fact in game[: len(game) - cap]:
            self._remove(fact)

    def _expire(self, now: float) -> int:
        """Forget session facts older than ``coach.learning.session_ttl_days``; return the count."""
        days = int(
            self.config.get("coach.learning.session_ttl_days", DEFAULT_SESSION_TTL_DAYS) or 0
        )
        if days <= 0:
            return 0
        cutoff = now - days * 86_400
        stale = [
            fact
            for fact in self._rows.values()
            if fact.scope == SCOPE_SESSION and fact.updated_at < cutoff
        ]
        for fact in stale:
            self._remove(fact)
        return len(stale)

    # ----------------------------------------------------------------- reading
    def facts(self, *, scope: str | None = None, limit: int = 0) -> list[Fact]:
        """Return the facts of this game and this session, strongest first.

        The game comes before the session inside the list, so a durable lesson wins a
        tie against something seen a minute ago in the current sitting.
        """
        if not self.enabled():
            return []
        self._expire(self.now())
        keys = (
            {(scope, self.scope_key(scope), clean) for (s, k, clean) in self._rows if s == scope}
            if scope in SCOPES
            else set()
        )
        selected: list[Fact] = []
        for key, fact in self._rows.items():
            if scope in SCOPES:
                if key not in keys:
                    continue
            elif fact.scope_key != self.scope_key(fact.scope):
                continue
            selected.append(fact)
        selected.sort(key=lambda fact: (SCOPES.index(fact.scope), -fact.weight, -fact.updated_at))
        return selected[:limit] if limit > 0 else selected

    def lookup(self, key: str, *, scope: str | None = None) -> Fact | None:
        """Return the current value of one key, the game outranking the session."""
        clean = clean_key(key)
        order = (SCOPE_GAME, SCOPE_SESSION) if scope is None else (scope,)
        for where in order:
            fact = self._rows.get((where, self.scope_key(where), clean))
            if fact is not None:
                return fact
        return None

    def prompt_facts(self, limit: int | None = None) -> list[Fact]:
        """Return the facts the prompt carries: bounded, remembered and current.

        A rejection is not knowledge to reason about, it is a rule enforced before delivery:
        it stays out of the block so a dozen rejected sentences cannot take the twelve slots
        and push out what the coach actually knows about this game. ``rejected()`` is what
        reads it.
        """
        if not self.enabled():
            return []
        cap = int(
            limit
            if limit is not None
            else self.config.get("coach.learning.prompt_facts", DEFAULT_PROMPT_FACTS) or 0
        )
        usable = [fact for fact in self.facts() if not fact.key.startswith(f"{REJECTED_PREFIX}:")]
        return usable[: max(1, cap)]

    def render(self, facts: Sequence[Fact] | None = None, *, now: float | None = None) -> str:
        """Return the block for ``{{learned}}``: one line per fact, with its source."""
        at = self.now() if now is None else now
        chosen = list(facts) if facts is not None else self.prompt_facts()
        return "\n".join(fact.line(at, asked=self.contradiction_asked(fact)) for fact in chosen)

    def contradiction_asked(self, fact: Fact) -> bool:
        """Return True when the coach already asked the player about a contradiction of ``fact``.

        The question is asked once per fact and sitting: after a contradiction has been
        put to the player, the fact stays authoritative and the next rendered prompt
        carries the marker so neither the model nor the app asks it again. Learning off
        records and reads no markers.
        """
        if not self.enabled():
            return False
        return fact.id in self._asked

    def mark_contradiction_asked(self, fact: Fact) -> bool:
        """Record that the one-time contradiction question was asked about ``fact``.

        Returns False when learning is off. Updating the fact (a correction or a
        confirmation), promoting it or forgetting it clears the marker.
        """
        if not self.enabled():
            return False
        self._asked[fact.id] = self.now()
        return True

    def contradictions(self, text: str) -> list[Fact]:
        """Return the learned facts an advice text contradicts.

        The rule is deliberately narrow, because a false positive silences useful
        advice: only an ownership fact the player or the tracker established as
        friendly — ``mine`` or ``neutral`` — is contradicted, and only when the advice
        names the subject and talks about it as an enemy. ``unknown`` never triggers it.
        """
        lowered = str(text or "").lower()
        if not lowered.strip():
            return []
        found: list[Fact] = []
        for fact in self.facts():
            if not fact.key.startswith(f"{OWNERSHIP_KEY}:"):
                continue
            if fact.value not in {"mine", "neutral"}:
                continue
            if not mentions(lowered, fact.subject):
                continue
            if any(word in lowered for word in HOSTILE_WORDS):
                found.append(fact)
        return found

    def rejection_key(self, text: str) -> str:
        """Return the key a rejected advice is stored under: the advisory id the UI prints.

        The id is the coaching loop's own fingerprint — the ``#<id>`` the prompt shows in
        ``{{advice_history}}`` and the history row prints — so the learner and the row speak
        of one advisory with one name instead of two hashes of the same sentence.
        """
        from coachhud.triggers.policy import fingerprint

        return f"{REJECTED_PREFIX}:{fingerprint(text)}"

    def legacy_rejection_key(self, text: str) -> str:
        """Return the key builds before the advisory id used: the content hash prefix.

        A fact written by 1.24.x is still read, so a rejection made yesterday keeps working
        after the upgrade; new writes always use :meth:`rejection_key`.
        """
        return f"{REJECTED_PREFIX}:{content_hash(normalise_text(text))[:8]}"

    def rejected(self, text: str) -> Fact | None:
        """Return the fact that says the player marked this advice wrong, if there is one.

        A rejection is a fact, not a cooldown: it is written by the history panel with the
        player's own click, it outlives ``coach.fingerprint_ttl_s`` and it survives the
        session that produced it, so the same sentence is never argued again until the
        player forgets it. The game scope wins over the session scope, like every other
        fact, and a disabled learning store rejects nothing.
        """
        if not self.enabled():
            return None
        cleaned = normalise_text(text)
        if not cleaned:
            return None
        for key in (self.legacy_rejection_key(cleaned), self.rejection_key(cleaned)):
            fact = self.lookup(key)
            if fact is not None:
                return fact
        return None

    # ----------------------------------------------------------------- removal
    def forget(self, fact_id: str | None = None, *, scope: str | None = None) -> int:
        """Forget one fact, one scope or everything; return how many went away."""
        if fact_id:
            for fact in list(self._rows.values()):
                if fact.id == fact_id:
                    self._remove(fact)
                    return 1
            return 0
        if scope in SCOPES:
            where = self.scope_key(scope)
            doomed = [
                fact
                for fact in self._rows.values()
                if fact.scope == scope and fact.scope_key == where
            ]
        else:
            doomed = list(self._rows.values())
        for fact in doomed:
            self._remove(fact)
        return len(doomed)

    def delete_all(self) -> int:
        """Forget every fact of every game and every session; return the count."""
        return self.forget()

    # ---------------------------------------------------------------- transfer
    def export(self) -> dict[str, Any]:
        """Return a JSON-ready copy of the facts, without the file or the clock."""
        return {
            "version": EXPORT_VERSION,
            "exported_at": self.now(),
            "facts": [
                {
                    "scope": fact.scope,
                    "game": fact.scope_key if fact.scope == SCOPE_GAME else self.game_key(),
                    "key": fact.key,
                    "value": fact.value,
                    "source": fact.source,
                    "evidence": fact.evidence,
                    "weight": fact.weight,
                    "created_at": fact.created_at,
                    "updated_at": fact.updated_at,
                }
                for fact in self.facts()
            ],
        }

    def import_(self, payload: Mapping[str, Any] | Sequence[Any]) -> tuple[int, int]:
        """Merge an export back in; return (imported, skipped)."""
        raw = payload.get("facts") if isinstance(payload, Mapping) else payload
        if not isinstance(raw, (list, tuple)):
            raise FactError("the import file has no 'facts' list")
        imported = 0
        skipped = 0
        for item in raw:
            if not isinstance(item, Mapping):
                skipped += 1
                continue
            try:
                fact = self.learn(
                    str(item.get("key") or ""),
                    str(item.get("value") or ""),
                    scope=str(item.get("scope") or SCOPE_GAME),
                    source=str(item.get("source") or SOURCE_USER),
                    evidence=str(item.get("evidence") or ""),
                    weight=float(item.get("weight") or 1.0),
                )
            except (FactError, TypeError, ValueError):
                skipped += 1
                continue
            if fact is None:
                skipped += 1
            else:
                imported += 1
        return imported, skipped

    # ------------------------------------------------------------------- state
    def stats(self) -> dict[str, Any]:
        """Return the counts the panel and ``--learned`` print."""
        facts = self.facts()
        return {
            "state": self.state,
            "game": self.game_name(),
            "game_facts": sum(1 for fact in facts if fact.scope == SCOPE_GAME),
            "session_facts": sum(1 for fact in facts if fact.scope == SCOPE_SESSION),
            "persisted": self._persist_session,
            "path": str(self._path) if self._durable_any(facts) else "",
        }

    def _durable_any(self, facts: Sequence[Fact]) -> bool:
        """Return True when at least one fact of this store lives on disk."""
        return any(self._durable(fact) for fact in facts)

    def describe(self) -> str:
        """Return one printable line, for ``--learned`` and ``--doctor``."""
        stats = self.stats()
        where = stats["path"] or "this session only"
        return (
            f"learning {self.state}: {stats['game']} — {stats['game_facts']} game fact(s), "
            f"{stats['session_facts']} session fact(s); {where}"
        )

    def to_json(self) -> str:
        """Return the export as one JSON document, for the CLI and the panel."""
        return json.dumps(self.export(), ensure_ascii=False, indent=2)

    def close(self) -> None:
        """Release the file handle, if one was opened."""
        if self._connection is not None:
            # Closing twice is harmless and a broken file is not worth an exception here.
            with contextlib.suppress(sqlite3.Error):
                self._connection.close()
            self._connection = None
        self._closed = True


__all__ = [
    "DEFAULT_GAME_CAP",
    "DEFAULT_PROMPT_FACTS",
    "DEFAULT_SESSION_TTL_DAYS",
    "EXPORT_VERSION",
    "FACT_TEXT_CAP",
    "OWNERSHIPS",
    "OWNERSHIP_KEY",
    "REJECTED_PREFIX",
    "SCOPES",
    "SCOPE_GAME",
    "SCOPE_SESSION",
    "SOURCES",
    "SOURCE_OBSERVED",
    "SOURCE_USER",
    "Fact",
    "FactError",
    "FactStore",
    "clean_key",
    "correction_prompts_enabled",
    "learning_enabled",
    "ownership_of",
    "subject_of",
]
