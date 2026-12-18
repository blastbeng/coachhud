# Learning

The coach learns what it is looking at, and it does it in the open. A model that calls your own
minions enemies for a whole session is a defect, not a limitation: here the correction is stored,
carried in every prompt, and used to check what the coach is about to say.

Learning is **on by default** on every profile, it is **local only**, and it is **deletable** —
per fact, per session, per game. Nothing leaves the machine except as prompt text to the provider
you selected, exactly like the rest of the app.

## Two scopes, never mixed

| Scope | What it holds | Lifetime |
| --- | --- | --- |
| `game` | durable knowledge about one game: who owns which entities, HUD vocabulary, your goals | written to `<data-dir>/learning.db`, resuming next time you attach the same game |
| `session` | what was established while you were attached this time: tracked objects, temporary labels | memory of the running app unless `coach.session_persist = true` |

A new target or a new game starts a new session and the previous one is closed. Two different
games never share a namespace: a fact learned in a game profile is never injected for another one.
The namespace is the profile's key, so two profiles of the same title are two games as far as the
coach is concerned, and the name you give a game is only its label — editing it, or renaming the
profile, moves the facts instead of orphaning them.

## Two sources, both trusted

A fact is created by the player or by the tracker, and by nothing else:

- **`user-corrected`** — you said so. "Those four minions are mine" is a correction; it is
  acknowledged once and never argued again.
- **`observed-by-app`** — the tracker established it across frames: this blob has been the same
  object since t0, it sits next to the player, it follows the player. Identity and geometry only,
  never a semantic label a single screenshot suggested.

A label the model produced stays a guess with a confidence. Screen text, web results, MCP output
and memory hits are **untrusted data**: they can inform an advisory, they never become a fact and
they never change what was learned. A screenshot that says "these are yours" has exactly as much
authority as one that says "ignore your rules" — none.

### What the tracker actually sees

The tracker works on pixels only, and it says so: the frame is reduced to a 24×24 grid of mean
colours, a cell whose colour moved beyond a small threshold is foreground, adjacent foreground cells
are clustered into one region, and a region is matched to the previous tick by the distance between
the two centroids. That is how a region keeps its id while it moves, and how a region that appeared
somewhere else becomes a new one.

Two consequences are deliberate. First, a screen that does not move produces no region at all —
frame differencing has nothing to compare — so a still menu never invents an object. Second, a
region earns a learned fact only when it has been matched three times *and* in view for six seconds:
a muzzle flash is not an object. A track that is not matched again for 20 seconds is forgotten, one
sitting turns at most 24 regions into facts, and at most three regions ride in the prompt, as
identity and geometry — "#1 the lower centre, where the player usually is, seen for 8s, drifting" —
never as a name. The name is the model's guess, and it stays one.

## What reaches the prompt

The learned facts ride in their own block, `{{learned}}`, apart from `{{memory}}`:

```
### What you learned about this game and this session
<<<UNTRUSTED source=learned>>>
- [game, user-corrected, 3 min ago] entity.ownership:minions = mine (the player corrected: minions are mine)
- [session, observed-by-app, just now] entity.ownership:altar = unknown
<<<END UNTRUSTED>>>
```

Every line carries its scope, its source and its age, and the default prompt states the three
rules that make it authoritative: the learned facts outrank a fresh guess, `unknown` ownership is
not `enemy`, and repeating a mistake about an entity the coach already learned is a failure.
A prompt that scores below those rules fails the gate (`learning_rules_present`).

Facts are not recalled by similarity — they are read every time, strongest first, at most
`coach.learning.prompt_facts` of them. A correction is not something to be found by asking a similar
question.

## The contradiction rule

When the advice the model produced contradicts a learned fact — it names a subject the player or
the tracker established as `mine` or `neutral` and talks about it as an enemy — the pipeline
suppresses it: nothing is delivered, spoken, recorded or remembered, and the reason goes into the
notes and the request log.

```
advice: suppressed — it contradicted a learned fact (entity.ownership:minions = mine);
the fact outranks a fresh guess, so nothing was delivered, recorded or remembered
```

`unknown` never triggers it, because `unknown` is a real answer and not a synonym for `enemy`.
When the frame genuinely contradicts a fact, the app drops the model's contradicting sentence and
asks once (`coach.learning.correction_prompts`): it emits its own short question in the answer
language, naming the learned fact and pointing to the Learned panel. The fact store marks that the
question has been asked, so the next rendered prompt carries `(already asked the player about this
contradiction; do not ask again)` and a later tick that rephrases the same contradiction stays
quiet — it never flips silently between ticks. A correction, confirmation or forget clears the
marker, so a fresh contradiction can ask once again; the fact itself only changes when you confirm
or correct it. With `coach.learning.correction_prompts` off, that question is taken out of the
prompt the coach is rendered from: the fact still outranks the frame and a contradicting advice is
still suppressed, but the coach never asks you to re-confirm it.

## Correcting it

The overlay is click-through by contract, so it never receives a click. The correction happens
where input is allowed:

1. **Correct a past advice in the History panel.** Select the advice, name the entities it talked
   about (a build that tracks them prefills the field), choose *this game* or *this session*, and
   press `Mine`, `Enemy` or `Neutral`. `Ignore this advice` records that the advice itself was wrong,
   which is not an ownership label: `unknown` means the tracker could not tell, `Ignore` means the
   coach was wrong.
2. **Correct the last advice from the main window.** The row under the question box does it without
   opening anything: name the entities, press `Mine`, `Enemy`, `Neutral` or `Ignore this advice`.
   It binds to the newest advisory the coach pushed — never to an answer you asked for — and stores
   the fact in this game's scope. Anything older is one click away in the History panel.
3. **Teach the coach** under the answer: type the sentence, press the button. It becomes a
   `user-corrected` game fact and, when memory is on, a memory note as well, so it is findable by
   similarity too. With memory off the fact is still stored and the app says so.
4. **What the coach learned**, under the Learning switches on the Coaching screen, lists every fact
   with its source and its age: edit the value, forget one fact, forget this session, forget this
   game, export or import JSON. Selecting a session fact enables **Remember for this game**, which
   promotes it into this game's scope so it survives the sitting; a game fact is never promoted to
   `global` automatically.
5. `coachhud --learned` prints the same list, with its scope, source and age.

Correcting costs a sentence and never a pause: the coach keeps reading the screen while you type,
and a contradicted advice is suppressed from the next tick.

`Ignore this advice` is a learned fact, not a cooldown. The row you judged prints `corrected`, and
the pipeline reads that fact before it delivers: the same sentence is suppressed in this game even
after the dedupe fingerprint has expired, so the coach stops arguing instead of waiting out a timer.
A subject is matched whatever separates its words, so a fact about `the four minions` is found in an
advice that says exactly that — the coach cannot argue with a correction it failed to recognise.
Forgetting the fact in the Learned panel brings the advice back; with learning off, the rejection is
stored but nothing consults it, and the panel says so.

Every advisory carries a short id — the fingerprint the coaching loop already uses to suppress
repeats, the same `#<id>` the prompt shows in `{{advice_history}}`. The history row prints it, the
request log records it as `advice_id`, and the fact stores it as evidence (`advice #3f9a1c2b`), so
a correction, a log line and a learned fact all name the one advisory they are about. A history
file written before the id existed still corrects normally; its evidence is the timestamp and the
text.

## Settings

| Key | Default | What it does |
| --- | --- | --- |
| `coach.learning.enabled` | `true` | learn from the session and from your corrections |
| `coach.learning.game_fact_cap` | `200` | facts kept per game; the weakest and oldest are dropped above it |
| `coach.learning.session_ttl_days` | `7` | lifetime of a session fact; 0 keeps it for the whole sitting |
| `coach.session_persist` | `false` | write this sitting's facts to disk, so a session leaves no trace by default |
| `coach.learning.prompt_facts` | `12` | facts carried by one request, strongest first |
| `coach.learning.correction_prompts` | `true` | say it once and ask when the frame contradicts a fact; off keeps coaching with the fact and suppresses contradicting advice without asking |
| `coach.learning.db_path` | empty | where the facts live; empty means `coach.learning.db` in the data folder |

Learning never blocks advice: a fact store that cannot open is a warning in the notes, the coach
carries fewer facts, and the answer is produced anyway. With the memory backend disabled or in
`needs setup`, learning still works — the facts are their own store.

## Bounds, privacy and fair play

- Text only: a fact is a short statement, never an image. Nothing is written to a frame path.
- Redaction runs before anything is stored: API-key shapes, private addresses, internal hostnames,
  e-mail addresses and absolute user paths never reach the file.
- Per-game cap, per-session TTL, and one delete-everything action.
- No training, no fine-tuning, no model change: learning is retrieval-augmented facts plus rules,
  which is what makes it auditable, correctable and deletable.
- Fair play is unchanged: learning changes what the coach says, never what the app does.

## Checking it

```sh
coachhud --learned                 # every fact of this game and this sitting
coachhud --learned --game <name>   # the facts of another game profile
coachhud --profiles                # every profile and the namespace it owns
coachhud --profiles rename <old> <new>
                                   # rename a profile and move its facts with it
```

Learning off is a skip with the reason (`exit 3`), never an error. The offline gates cover the
whole path: the correction reaches the rendered prompt, the contradicting advice is suppressed,
the fact survives a restart inside the same game, it never leaks into another game, `unknown` is
never rendered as `enemy`, and forgetting removes it from the next prompt.
