"""Command line interface.

``coachhud`` with no arguments starts the GUI once the UI milestone lands; until
then it prints its help. Every non-GUI action lives here so it can be exercised
headless, in CI and by the gates: ``--dump-config``, ``--set``, ``--doctor``,
``--self-test``.
"""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

from coachhud import APP_NAME, __version__, selftest
from coachhud import doctor as doctor_module
from coachhud.capture import (
    CaptureError,
    Identity,
    attach,
    create_grabber,
    enumerate_windows,
    is_own_window,
    resolve_backend,
)
from coachhud.catalog import ProviderSpec, specs
from coachhud.config import Config, ConfigError, load
from coachhud.i18n import available_languages
from coachhud.providers.registry import available_ids

EXIT_OK = 0
EXIT_GATE_FAILED = 1
#: A bad argument is an error, like every other failure: the project uses one code for it,
#: so a caller never has to know that argparse would answer ``2`` on its own.
EXIT_USAGE = EXIT_GATE_FAILED
#: ``PENDING`` in the report vocabulary: the check could not run here (no footage, no
#: model installed). It is neither a pass nor a failure, which is why it has its own code.
EXIT_PENDING = 3

DESCRIPTION = """\
CoachHUD — a read-only desktop gaming coach.

Pick a window and the coach watches it and pushes the next move on its own; the
question box is there when you want to ask something specific.
"""

EPILOG = """\
examples:
  coachhud                             open the window: attach a target, the coach starts
  coachhud --gui                       open the window explicitly
  coachhud --learned [--game <id>]     print what the coach learned for this game
  coachhud --profiles                  list the game profiles and their knowledge
  coachhud --profiles rename old new   rename a profile and carry its memory and facts
  coachhud --dump-theme                print the tokens every surface is painted with
  coachhud --providers                 list providers with their capabilities
  coachhud --list-windows              list attachable windows
  coachhud --triggers                  show Ask now, the hotkey and continuous mode
  coachhud --ask "what now?"           ask the attached window and print the answer
  coachhud --ask --ask-search "meta?"   let the model search the web for this ask
  coachhud --ask --ask-memory "meta?"   recall and store memory for this ask
  coachhud --ask --ask-tools "why?"    offer the enabled MCP tools for this ask
  coachhud --mcp list                  show the configured MCP servers and their state
  coachhud --mcp tools local           list one server's tools with their policy
  coachhud --mcp test local            start it, handshake, list tools, stop
  coachhud --prompt                    print the system prompt in use
  coachhud --prompt-diff               diff your prompt against the shipped default
  coachhud --capture                   capture one frame of the attached window
  coachhud --capture --debug-capture   keep that one frame under artifacts/capture/
  coachhud --replay ./replay-corpus/arpg/poe2 --fps 2
                                       play a recorded sequence through the real loop
  coachhud --coach --ticks 5           collect 5 advisories from the headless loop, offline
  coachhud --capture-probe             list the windows a probe could read
  coachhud --capture-probe --probe-window Arena
                                       read that window once, assert, keep nothing
  coachhud --doctor                    check environment, config, provider, capture
  coachhud --visual-check              render every surface and check the pixels
  coachhud --visual-check --visual-display
                                       the same render on the running display
  coachhud --self-test                 deterministic offline checks
  coachhud --dump-config               print the effective configuration
  coachhud --set provider.max_tokens=900
  coachhud --profile work --config ./config.toml --dump-config
"""


class _Parser(argparse.ArgumentParser):
    """An argument parser whose usage errors follow the project's exit codes.

    argparse answers ``2`` on its own, which is a fourth code nothing else in the project
    uses; a bad argument is an error like any other, so it leaves through ``EXIT_USAGE``.
    """

    def error(self, message: str) -> None:  # pragma: no cover - the exit is the assertion
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser (kept separate so tests can inspect it)."""
    parser = _Parser(
        prog="coachhud",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-V", "--version", action="store_true", help="print the version and exit")
    parser.add_argument("--config", metavar="PATH", help="use this configuration file")
    parser.add_argument("--profile", metavar="NAME", help="activate this game profile")
    parser.add_argument(
        "--set",
        dest="assignments",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="set a configuration value, validate and save (repeatable)",
    )
    parser.add_argument(
        "--dump-config", action="store_true", help="print the effective configuration as TOML"
    )
    parser.add_argument(
        "--providers",
        action="store_true",
        help="list the provider catalog: id, tier, vision, embeddings, tts, state",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="open the window; a bare 'coachhud' does the same when a display exists",
    )
    parser.add_argument(
        "--learned",
        action="store_true",
        help="print what the coach learned for this game and this session",
    )
    parser.add_argument(
        "--game",
        metavar="ID",
        help="with --learned: read the facts of that profile id instead of the active one",
    )
    parser.add_argument(
        "--profiles",
        nargs="*",
        default=None,
        metavar="ACTION",
        help=(
            "Game profiles: list shows every profile with its game, play context, answer "
            "language and override keys, and the knowledge namespace it owns; rename "
            "<old> <new> renames one and moves its memory and learned facts to the new id"
        ),
    )
    parser.add_argument(
        "--dump-theme",
        action="store_true",
        help="print the active theme tokens and where the theme is loaded from",
    )
    parser.add_argument(
        "--list-windows",
        action="store_true",
        help="list attachable windows: handle, process, class, size, title",
    )
    parser.add_argument(
        "--triggers",
        action="store_true",
        help="show Ask now, the configured hotkey and the continuous-mode guards",
    )
    parser.add_argument(
        "--replay",
        metavar="FRAMES_DIR",
        help="play a recorded frame directory through the real coaching loop (offline, "
        "deterministic, no display); a corpus entry or its frames/ folder both work",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=1.0,
        metavar="N",
        help="with --replay: recorded frames per second of footage (default 1)",
    )
    parser.add_argument(
        "--coach",
        action="store_true",
        help="run the headless coaching loop against the synthetic grabber, offline",
    )
    parser.add_argument(
        "--ticks",
        type=int,
        default=3,
        metavar="N",
        help=(
            "with --coach or --replay: how many advisories to collect, not how many "
            "ticks to run (default 3)"
        ),
    )
    parser.add_argument(
        "--replay-out",
        metavar="DIR",
        help="where the advice log goes (default artifacts/replay/<recording>)",
    )
    parser.add_argument(
        "--ask",
        nargs="?",
        const="",
        metavar="QUESTION",
        help="ask the attached window and print the answer (the click-free way to try it)",
    )
    parser.add_argument(
        "--ask-clipboard",
        action="store_true",
        help="with --ask: include the clipboard text you copied yourself",
    )
    parser.add_argument(
        "--ask-deliver",
        action="store_true",
        help="with --ask: also deliver through the configured channels",
    )
    parser.add_argument(
        "--ask-search",
        action="store_true",
        help="with --ask: let the model search the web, whatever the config says",
    )
    parser.add_argument(
        "--ask-no-search",
        action="store_true",
        help="with --ask: keep the model from searching for this request",
    )
    parser.add_argument(
        "--ask-memory",
        action="store_true",
        help="with --ask: recall and store memory, whatever the config says",
    )
    parser.add_argument(
        "--ask-no-memory",
        action="store_true",
        help="with --ask: answer without recalling or writing memory",
    )
    parser.add_argument(
        "--ask-tools",
        action="store_true",
        help="with --ask: offer the enabled MCP tools, whatever the config says",
    )
    parser.add_argument(
        "--ask-no-tools",
        action="store_true",
        help="with --ask: offer no MCP tool for this request",
    )
    parser.add_argument(
        "--prompt",
        action="store_true",
        help="print the system prompt in use and where it comes from",
    )
    parser.add_argument(
        "--prompt-diff",
        action="store_true",
        help="show the diff between your system prompt and the shipped default",
    )
    parser.add_argument(
        "--prompt-set",
        metavar="PATH",
        help="validate PATH and save it as a system-prompt override",
    )
    parser.add_argument(
        "--prompt-target",
        choices=("global", "profile"),
        default="global",
        help="with --prompt-set: store the override globally or in the active profile",
    )
    parser.add_argument(
        "--prompt-reset",
        action="store_true",
        help="clear the global and profile overrides, back to the shipped default",
    )
    parser.add_argument(
        "--capture",
        action="store_true",
        help="capture one frame of the attached window and report it",
    )
    parser.add_argument(
        "--capture-probe",
        action="store_true",
        help="read one frame of a window you name, assert on it, keep nothing (never a gate)",
    )
    parser.add_argument(
        "--probe-window",
        metavar="HANDLE_OR_TITLE",
        help="with --capture-probe: the window to read, by native handle or a title, "
        "process or class substring; without it nothing is captured",
    )
    parser.add_argument(
        "--debug-capture",
        action="store_true",
        help="with --capture or --capture-probe: keep that one frame under artifacts/ "
        "(gitignored, purged at the start of every run): the only mode that writes an image",
    )
    parser.add_argument(
        "--visual-check",
        action="store_true",
        help="render every surface and run the visual gate (the packaged build's renderer)",
    )
    parser.add_argument(
        "--visual-display",
        action="store_true",
        help="with --visual-check: render on the running display instead of offscreen",
    )
    parser.add_argument(
        "--visual-out",
        metavar="DIR",
        help="with --visual-check: write the PNGs here instead of artifacts/visual/offscreen",
    )
    parser.add_argument(
        "--visual-locale",
        metavar="CODE",
        help="with --visual-check: render one language instead of the whole matrix",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="check environment, config, provider and capture; offline unless --live",
    )
    parser.add_argument(
        "--live", action="store_true", help="with --doctor: probe the configured provider"
    )
    parser.add_argument(
        "--vision", action="store_true", help="with --doctor --live: also send a synthetic frame"
    )
    parser.add_argument(
        "--frame",
        action="append",
        default=[],
        metavar="PATH",
        help=(
            "with --doctor --live --vision: send this real screenshot through the coach "
            "prompt instead of the synthetic frame; repeatable"
        ),
    )
    parser.add_argument(
        "--expect",
        metavar="TEXT",
        default="",
        help=(
            "with --frame: assert the answer contains TEXT (a game name, an item); without "
            "it the answer is shown and nothing is asserted"
        ),
    )
    parser.add_argument("--search", action="store_true", help="with --doctor --live: probe search")
    parser.add_argument("--memory", action="store_true", help="with --doctor --live: probe memory")
    parser.add_argument(
        "--mcp",
        nargs="*",
        default=None,
        metavar="ACTION",
        help=(
            "MCP client: list the configured servers ('--mcp list'), show one server's "
            "tools ('--mcp tools <id>') or test one ('--mcp test <id>'); with --doctor "
            "and --live, probe every enabled server"
        ),
    )
    parser.add_argument(
        "--mcp-server",
        metavar="ID",
        help="with --mcp tools|test: the server id from [[mcp.servers]]",
    )
    parser.add_argument(
        "--llamacpp",
        nargs="*",
        default=None,
        metavar="ACTION",
        help=(
            "Local model: status prints the devices, the build and the server; install "
            "fetches a verified llama-server; update replaces it when nothing is running; "
            "start/stop manage the server; rollback returns to the previous build; models "
            "lists the entries; models add <repo>, models search <query>, models rm <id>, "
            "models check [<id>], models update [<id>] and models cleanup [<id>] manage the "
            "weights (the one-word forms add/search/rm still work)"
        ),
    )
    parser.add_argument(
        "--llamacpp-from",
        metavar="PATH",
        help=(
            "with --llamacpp install: install this archive (or file:// URL) instead of the "
            "pinned release built for this machine"
        ),
    )
    parser.add_argument(
        "--llamacpp-sha256",
        metavar="HEX",
        help="with --llamacpp install --llamacpp-from: the digest the archive must have",
    )
    parser.add_argument(
        "--llamacpp-model",
        metavar="PATH",
        help="with --llamacpp start: the GGUF file to load",
    )
    parser.add_argument(
        "--llamacpp-id",
        metavar="ID",
        help=(
            "with --llamacpp models|start|rm|add|models check|models update|models cleanup: "
            "the model entry; on add it overrides the id the repository would install as"
        ),
    )
    parser.add_argument(
        "--llamacpp-query",
        metavar="TEXT",
        help="with --llamacpp search: what to look for on HuggingFace",
    )
    parser.add_argument(
        "--llamacpp-repo",
        metavar="OWNER/NAME",
        help="with --llamacpp add: the HuggingFace repository to install",
    )
    parser.add_argument(
        "--llamacpp-accept-license",
        action="store_true",
        help=(
            "with --llamacpp add or models update: confirm you read the model licence before "
            "the download"
        ),
    )
    parser.add_argument(
        "--llamacpp-purge",
        action="store_true",
        help="with --llamacpp rm: also delete the weights from the data directory",
    )
    parser.add_argument(
        "--locale",
        metavar="CODE",
        help="override the interface language for this run (en-XA renders the pseudo-locale)",
    )
    parser.add_argument(
        "--i18n-status",
        action="store_true",
        help="print translation coverage per locale and exit 1 when a shipped one is short",
    )
    parser.add_argument(
        "--self-test", action="store_true", help="run deterministic, headless checks"
    )
    parser.add_argument(
        "--safe-mode",
        action="store_true",
        help="disable search, memory, MCP and the coaching loop for this run",
    )
    return parser


def _split_assignment(text: str) -> tuple[str, str]:
    key, separator, value = text.partition("=")
    if not separator or not key.strip():
        raise ConfigError(f"--set expects KEY=VALUE, got {text!r}")
    return key.strip(), value.strip()


def _typed_value(text: str) -> object:
    """Parse a command-line value as TOML, falling back to a plain string."""
    try:
        return tomllib.loads(f"value = {text}")["value"]
    except tomllib.TOMLDecodeError:
        return text


def _provider_rows(catalog: list[ProviderSpec]) -> list[tuple[str, ...]]:
    """Return the printable capability matrix, one row per provider."""
    return [
        (
            spec.id,
            spec.tier,
            spec.vision,
            spec.embeddings,
            spec.tts,
            "off" if spec.off_by_default else "on",
            spec.family,
            spec.default_model,
        )
        for spec in catalog
    ]


def _print_providers() -> None:
    """Print the provider catalog as a plain-text capability matrix."""
    headers = (
        "id",
        "tier",
        "vision",
        "embeddings",
        "tts",
        "state",
        "family",
        "default model",
    )
    rows = _provider_rows(list(specs()))
    widths = [
        max(len(header), *(len(row[index]) for row in rows)) for index, header in enumerate(headers)
    ]
    print("  ".join(header.ljust(width) for header, width in zip(headers, widths, strict=True)))
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))


def _print_windows(config: Config) -> int:
    """Print the attachable windows as a plain-text table.

    This app's own windows are left out through the same rule the picker and the capture
    probe use: attaching CoachHUD to itself would coach its own overlay, and the listing is
    what ``capture.target_process`` gets set from.
    """
    try:
        targets = enumerate_windows(config)
    except CaptureError as exc:
        print(f"cannot list windows: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    hidden = sum(1 for target in targets if is_own_window(target))
    targets = [target for target in targets if not is_own_window(target)]
    note = ""
    if hidden:
        noun = "window" if hidden == 1 else "windows"
        note = f"{hidden} {noun} hidden: this app"
    if not targets:
        print("no attachable window found (minimized and tiny windows are skipped)")
        if note:
            print(note)
        return EXIT_OK

    headers = ("handle", "process", "class", "size", "title")
    rows = [
        (
            target.handle,
            target.process or "-",
            target.window_class or "-",
            f"{target.width}x{target.height}",
            target.title,
        )
        for target in targets
    ]
    widths = [
        max(len(header), *(len(row[index]) for row in rows)) for index, header in enumerate(headers)
    ]
    print("  ".join(header.ljust(width) for header, width in zip(headers, widths, strict=True)))
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))
    if note:
        print(note)
    return EXIT_OK


def _print_triggers(config: Config) -> int:
    """Print how Ask now, the hotkey and continuous mode are configured right now."""
    from coachhud.triggers import PAUSE_SAFE_MODE, TriggerController

    # Printing the configuration: no ask runs, so the attachment probe is moot.
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    status = controller.status()
    width = max(len(key) for key in status)
    for key, value in status.items():
        print(f"{key.ljust(width)}  {value}")
    refusal = controller.continuous.refusal()
    # Safe mode is already the state line: printing it again as a note would tell the
    # player the same thing twice, once as a state and once as a refusal.
    if refusal and not refusal.startswith(PAUSE_SAFE_MODE):
        print(f"note: {refusal}")
    return EXIT_OK


#: The one-word actions ``--profiles`` accepts, next to the two-word ``rename <old> <new>``.
PROFILE_ACTIONS = ("list", "rename")


def _profiles_action(config: Config, words: list[str] | None) -> int:
    """Run one ``--profiles`` action: the list, or a rename that carries the knowledge.

    The flag exists because the knowledge namespace is the profile id: renaming a profile
    by hand — editing ``[profiles.*]`` or ``--set`` — leaves its memory and its learned
    facts under a key nothing reads again. This is the supported route, and it is the same
    move the Profiles page makes.
    """
    from coachhud import profiles as profile_rules

    rest = [] if words is None else list(words)
    if not rest or rest[0] == "list":
        if len(rest) > 1:
            print(
                f"--profiles list takes no value, not {' '.join(rest[1:])}",
                file=sys.stderr,
            )
            return EXIT_USAGE
        rows = profile_rules.summaries(config)
        width = max((len(row.name) for row in rows), default=0)
        for row in rows:
            extras = ""
            if row.answer_language:
                extras += f"  answers:{row.answer_language}"
            if row.coach_keys:
                extras += f"  coach:{','.join(row.coach_keys)}"
            if row.tts_keys:
                extras += f"  tts:{','.join(row.tts_keys)}"
            print(
                f"{row.name.ljust(width)}  {row.label:<28}  {row.context:<12}  "
                f"game:{row.name}{extras}{'  (active)' if row.active else ''}"
            )
        print(f"\n{len(rows)} profile(s); the knowledge of each lives under its own id")
        return EXIT_OK
    if rest[0] != "rename":
        forms = " or ".join(PROFILE_ACTIONS)
        print(
            f"unknown --profiles action: {' '.join(rest)}; the actions are {forms}",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if len(rest) != 3:
        print("--profiles rename takes two names: --profiles rename <old> <new>", file=sys.stderr)
        return EXIT_USAGE
    return _rename_profile(config, rest[1], rest[2])


def _rename_profile(config: Config, old: str, new: str) -> int:
    """Rename a profile, persist it, and move the memory and the facts to the new id."""
    from coachhud import profiles as profile_rules
    from coachhud.memory.knowledge import move_game

    try:
        profile = profile_rules.rename(config, old, new)
    except profile_rules.ProfileError as exc:
        print(f"--profiles rename: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    try:
        written = config.save()
    except OSError as exc:
        print(f"--profiles rename: {old!r} was not renamed: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    moved = move_game(config, old, profile.name)
    print(f"renamed {old!r} to {profile.name!r} in {written}")
    if moved:
        print(f"{moved} entry/entries of knowledge now live under game:{profile.name}")
    else:
        print(f"nothing was stored under game:{old}, so there was nothing to move")
    return EXIT_OK


def _print_learned(config: Config, game: str | None = None) -> int:
    """Print the facts the coach learned for this profile and this session.

    The list is meant to be read by the player: what was learned, from which source, how
    old it is. The game namespace is the profile id, so ``--game`` names a profile and
    the session facts of the running app are not reachable from another process.
    Learning off is a skip with the reason, never an error.
    """
    from coachhud.memory import FactStore, learning_enabled

    if not learning_enabled(config):
        print(
            "learning is disabled in this configuration (coach.learning.enabled = false)",
            file=sys.stderr,
        )
        return EXIT_PENDING
    if game:
        available = ", ".join(sorted(config.profiles())) or "none"
        if game not in config.profiles():
            print(
                f"no profile {game!r}: a game's facts are keyed by its profile id "
                f"(available: {available})",
                file=sys.stderr,
            )
            return EXIT_GATE_FAILED
        config.activate_profile(game)
    store = FactStore(config)
    try:
        print(store.describe())
        facts = store.facts()
        if not facts:
            print("nothing learned yet for this game and this session")
            return EXIT_OK
        width = max(len(fact.key) for fact in facts)
        for fact in facts:
            print(
                f"{fact.key.ljust(width)}  {fact.value:<9}  {fact.label(store.now())}"
                + (f"  ({fact.evidence})" if fact.evidence else "")
            )
    finally:
        store.close()
    return EXIT_OK


def _replay_run(
    config: Config,
    frames: str | None,
    *,
    fps: float = 1.0,
    ticks: int = 3,
    out: str | None = None,
) -> int:
    """Run the coaching loop over a recording (``--replay``) or the fake grabber.

    It is the real loop: the same pipeline, the same prompt, the same scheduler. What is
    replaced is only the process boundary — a recording instead of a window, a counter
    instead of a timer, the offline provider instead of a paid model — so the run is
    deterministic and a runner can execute it. Exit ``0`` when the loop produced advice,
    ``3`` for the PENDING reasons (no footage, no model installed) and ``1`` on a real
    failure.
    """
    from coachhud.replay import ReplayUnavailable, run_coach, run_replay

    target = Path(str(out)).expanduser() if out else None
    try:
        if frames is not None:
            report = run_replay(
                config, frames, fps=max(0.001, float(fps)), offline=True, out=target
            )
        else:
            report = run_coach(config, ticks=max(1, int(ticks)), offline=True, out=target)
    except ReplayUnavailable as exc:
        print(f"replay: PENDING ({exc})", file=sys.stderr)
        return EXIT_PENDING
    except Exception as exc:  # a broken run must be readable, never a traceback
        print(f"replay: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(report.summary())
    return EXIT_OK


def _debug_capture_dir(kind: str) -> Path:
    """The one bounded place a debug frame is written: ``artifacts/<kind>/``, purged per run.

    The product never keeps an image. The harness exception is deliberately narrow: a
    fixed folder under the gitignored ``artifacts/`` root, never a path the caller picks,
    and cleared at the start of every run so it holds the last frame and nothing older.
    """
    return Path.cwd() / "artifacts" / kind


def _capture_once(config: Config, *, debug_dir: Path | None = None) -> int:
    """Capture one frame of the attached window, or explain why it cannot."""
    backend = resolve_backend(str(config.get("capture.backend", "auto")))
    identity = Identity.from_config(config)
    try:
        candidates = enumerate_windows(config)
        if backend in ("fake", "wayland_portal") and identity.empty:
            # On Wayland the screen source is the only thing there is; say so instead of
            # refusing, because nothing is being guessed.
            target = candidates[0] if candidates else None
            if backend == "wayland_portal":
                print(
                    "note: no screen source attached yet; capturing the whole output. "
                    "Choose the region in the Window page to send less to the model."
                )
        else:
            target = attach(config, candidates)
        grabber = create_grabber(config, target=target)
        frame = grabber.grab()
    except CaptureError as exc:
        print(f"capture failed: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED

    quality = int(config.get("capture.jpeg_quality", 80))
    print(f"capture: {frame.describe()}")
    print(f"jpeg: {len(frame.to_jpeg(quality))} bytes at quality {quality}")
    if debug_dir is not None:
        from coachhud.capture.probe import ProbeError, save_debug_frame

        try:
            saved = save_debug_frame(frame, Path(debug_dir), prefix="capture")
        except (OSError, ProbeError) as exc:
            print(f"cannot keep the frame: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"saved: {saved} (debug only: artifacts/ is gitignored and purged per run)")
    return EXIT_OK


def _capture_probe(config: Config, args: argparse.Namespace) -> int:
    """Read one frame of a window the user named, assert on it, keep nothing."""
    from coachhud.capture.probe import candidates_of, online_guard, run_probe

    debug_dir = _debug_capture_dir("capture-probe") if args.debug_capture else None
    if not bool(config.get("capture.probe_consent", False)):
        print(
            "note: a live probe reads one frame of a window that is already on screen; "
            "it launches and foregrounds nothing and sends the frame nowhere. Record the "
            "acknowledgement with --set capture.probe_consent=true."
        )

    targets = None
    if args.probe_window is None:
        try:
            targets = enumerate_windows(config)
        except CaptureError as exc:
            print(f"note: {exc}")
        else:
            online, online_identity = online_guard(config)
            candidates, excluded = candidates_of(
                targets,
                allowlist=config.get("capture.probe_allowlist") or (),
                synthetic=config.get("probe.synthetic_targets") or (),
                online=online,
                online_identity=online_identity,
            )
            for note in excluded:
                print(f"note: {note}")
            if candidates:
                print(
                    "candidates (pass one with --probe-window <handle>: the first "
                    "column is the handle, and a title substring works too):"
                )
                for candidate in candidates:
                    print(f"  {candidate.target.handle}  {candidate.describe()}")

    result = run_probe(
        config,
        targets=targets,
        window=args.probe_window or "",
        consented=args.probe_window is not None,
        debug_dir=debug_dir,
    )
    for note in result.notes:
        if not note.startswith("skipped"):
            print(f"note: {note}")
    for check in result.checks:
        print(f"  {check}")
    print(result.line())
    # The probe is opportunistic: PENDING is not an error, but it is not a pass either,
    # so it exits 3 exactly like every other script that can skip (docs/capture/live-probe).
    return EXIT_OK if result.passed else EXIT_PENDING


def _ask_once(config: Config, args: argparse.Namespace) -> int:
    """Run one ask and print the answer, the notes and the facts about the request."""
    from coachhud.pipeline import Pipeline, PipelineError

    pipeline = Pipeline(config)
    try:
        search = True if args.ask_search else (False if args.ask_no_search else None)
        memory = True if args.ask_memory else (False if args.ask_no_memory else None)
        tools = True if args.ask_tools else (False if args.ask_no_tools else None)
        outcome = pipeline.ask(
            args.ask or "",
            include_clipboard=args.ask_clipboard or None,
            deliver=args.ask_deliver,
            search=search,
            memory=memory,
            tools=tools,
        )
    except PipelineError as exc:
        print(f"ask failed: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED

    print(outcome.text)
    print()
    print(f"request: {outcome.describe()}")
    for note in outcome.notes:
        print(f"note: {note}")
    if not args.ask_deliver:
        print("delivery: skipped (pass --ask-deliver to use the configured channels)")
    return EXIT_OK


#: The one-word actions ``--mcp`` accepts. The documented forms are ``--mcp list``,
#: ``--mcp tools <server>`` and ``--mcp test <server>``; ``--mcp tools --mcp-server <id>``
#: stays valid. A bare ``--mcp`` means ``list``.
MCP_ACTIONS = ("list", "tools", "test")


def _fold_mcp_words(args: Any) -> tuple[str | None, str]:
    """Fold ``--mcp``'s words into ``(action, error)``.

    ``None`` means the flag was absent, while ``"list"`` means it was given with no word at
    all: ``nargs="*"`` cannot tell those apart on its own and ``--doctor --live --mcp``
    needs the difference. The server id may follow ``tools``/``test`` as the next word or
    come through ``--mcp-server``; giving it twice is an error rather than a silent
    override.
    """
    if args.mcp is None:
        return None, ""
    words = list(args.mcp)
    if not words:
        return "list", ""
    if len(words) == 1 and words[0] in MCP_ACTIONS:
        return words[0], ""
    if len(words) >= 2 and words[0] in ("tools", "test"):
        action, rest = words[0], words[1:]
        if len(rest) > 1:
            return None, (
                f"--mcp {action} takes one server id, not {len(rest)}: "
                "quote the id if it contains spaces"
            )
        if args.mcp_server:
            return None, (f"--mcp {action}: the server id is already given by --mcp-server")
        args.mcp_server = rest[0]
        return action, ""
    if words[0] == "list":
        return None, "--mcp list takes no server id"
    return (
        None,
        f"unknown --mcp action: {' '.join(words)}; the actions are {', '.join(MCP_ACTIONS)}",
    )


#: The one-word actions ``--llamacpp`` accepts. Kept as data so the parser, the folding
#: below and the usage message all speak the same list.
LLAMACPP_ACTIONS = (
    "status",
    "install",
    "update",
    "start",
    "stop",
    "rollback",
    "models",
)

#: The documented two-word forms (``models add <repo>``, ``models search <query>``,
#: ``models rm <id>``) and their one-word equivalents, mapped to the action the handler
#: knows and to the flag the trailing word belongs to. ``choices=`` on a single argument
#: could not express this: it turned ``models add <repo>`` into ``unrecognized arguments``.
LLAMACPP_WORD_FORMS = {
    ("models", "add"): ("add", "llamacpp_repo"),
    ("models", "search"): ("search", "llamacpp_query"),
    ("models", "rm"): ("rm", "llamacpp_id"),
    ("add",): ("add", "llamacpp_repo"),
    ("search",): ("search", "llamacpp_query"),
    ("rm",): ("rm", "llamacpp_id"),
}

#: Two-word forms whose trailing value is optional (the flag can carry it instead).
LLAMACPP_OPTIONAL_FORMS = {
    ("models", "check"): ("models-check", "llamacpp_id"),
    ("models", "update"): ("models-update", "llamacpp_id"),
    ("models", "cleanup"): ("models-cleanup", "llamacpp_id"),
}


def _fold_llamacpp_words(args: Any) -> tuple[str | None, str]:
    """Fold ``--llamacpp``'s words into ``(action, error)``.

    ``None`` means the flag was absent, while ``"status"`` means it was given with no word
    at all: ``nargs="*"`` cannot tell those apart on its own and ``--doctor --llamacpp``
    needs the difference. A value given twice (positionally and through its flag) is an
    error rather than a silent override, so a typo never installs the wrong repository.
    """
    words = [] if args.llamacpp is None else list(args.llamacpp)
    if args.llamacpp is None:
        return None, ""
    if not words:
        return "status", ""
    if len(words) == 1 and words[0] in LLAMACPP_ACTIONS:
        return words[0], ""
    for form, (action, attribute) in LLAMACPP_WORD_FORMS.items():
        if tuple(words[: len(form)]) != form:
            continue
        rest = words[len(form) :]
        flag = "--" + attribute.replace("_", "-")
        if len(rest) > 1:
            return None, (
                f"--llamacpp {' '.join(form)} takes one value, not {len(rest)}: "
                f"quote the value if it contains spaces"
            )
        if rest and getattr(args, attribute, ""):
            return None, f"--llamacpp {' '.join(form)}: the value is already given by {flag}"
        if rest:
            setattr(args, attribute, rest[0])
        elif not getattr(args, attribute, ""):
            return None, f"--llamacpp {' '.join(form)} needs a value, or pass {flag} <value>"
        return action, ""
    for form, (action, attribute) in LLAMACPP_OPTIONAL_FORMS.items():
        if tuple(words[: len(form)]) != form:
            continue
        rest = words[len(form) :]
        flag = "--" + attribute.replace("_", "-")
        if len(rest) > 1:
            return None, (
                f"--llamacpp {' '.join(form)} takes at most one value, not {len(rest)}: "
                f"quote the value if it contains spaces"
            )
        if rest and getattr(args, attribute, ""):
            return None, f"--llamacpp {' '.join(form)}: the value is already given by {flag}"
        if rest:
            setattr(args, attribute, rest[0])
        return action, ""
    forms = ", ".join(
        [*LLAMACPP_ACTIONS]
        + [" ".join(form) for form in LLAMACPP_WORD_FORMS if len(form) > 1]
        + [" ".join(form) for form in LLAMACPP_OPTIONAL_FORMS]
    )
    return None, f"unknown --llamacpp action: {' '.join(words)}; the actions are {forms}"


def _llamacpp_action(config: Config, args: Any) -> int:
    """Run one ``--llamacpp`` action against the real managers."""
    from coachhud.llamacpp import (
        BinaryError,
        BinaryManager,
        ModelEntry,
        ModelError,
        ModelManager,
        ServerError,
        ServerManager,
        choose_device,
        enumerate_devices,
        resolve_build,
        slug_of,
        vision_suggestions,
    )

    # Capture has a ``resolve_backend`` of its own: the local alias keeps the two apart.
    from coachhud.llamacpp.policy import resolve_backend as resolve_llamacpp_backend

    action = str(args.llamacpp)
    binaries = BinaryManager(config)

    if action == "status":
        report = enumerate_devices()
        print(f"devices: {report.describe()}")
        manager = ServerManager(config, binary=binaries)
        preset = None
        try:
            choice = choose_device(
                report,
                policy=str(config.get("llamacpp.device_policy", "auto") or "auto"),
                index=int(config.get("llamacpp.device_index", -1) or -1),
                tensor_split=[
                    float(weight) for weight in (config.get("llamacpp.tensor_split") or [])
                ],
            )
            print(f"selected: {choice.describe()}")
            preset = manager.coexistence(choice)
        except Exception as exc:  # a policy that cannot be satisfied is reported, not fatal
            print(f"selected: none ({exc})")
        if preset is not None:
            print(f"preset: {preset.describe()}")
        status = binaries.status()
        print(
            f"binary: mode {status['mode']}, update {status['update']}, "
            f"platform {status['platform']}, machine {status['machine']}"
        )
        if status.get("installed"):
            print(f"binary: {status['installed']} at {status['executable']}")
        elif status.get("external"):
            print(
                f"binary: external {status['external']} ({'found' if status['ready'] else 'missing'})"
            )
        else:
            backend, reason = resolve_llamacpp_backend(config, devices=report)
            print(f"backend: {backend} ({reason})")
            try:
                build = resolve_build(backend)
                print(f"binary: not installed; the pinned build is {build.describe()}")
            except BinaryError as exc:
                print(f"binary: not installed; {exc}")
        state = manager.status()
        print(f"server: {state.describe()}")
        for line in manager.logs(limit=5):
            print(f"  {line}")
        from coachhud.llamacpp.runtime import LocalRuntime

        print(f"idle: {LocalRuntime(config, binary=binaries).idle_text()}")
        print(f"reasoning: {manager.reasoning_mode()}")
        return EXIT_OK

    if action in {"install", "update"}:
        source = str(args.llamacpp_from or "").strip()
        backend, reason = resolve_llamacpp_backend(config)
        if action == "update" and not source:
            # ``update`` opens with a check: the release metadata names the build this
            # machine would take and its size, and a build that is already current exits 3
            # instead of re-downloading the archive it already has.
            offer = binaries.check_update(backend=backend)
            print(f"update: {offer.describe()}")
            if offer.state == "error":
                return EXIT_GATE_FAILED
            if not offer.due:
                return EXIT_PENDING
        print(f"backend: {backend} ({reason})")
        try:
            build = resolve_build(backend)
        except BinaryError as exc:
            print(f"{action} failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        if action == "update":
            # Nothing replaces a build under a live server: the executable is open and the
            # switch would leave a running process with no binary on disk.
            state = ServerManager(config, binary=binaries).status()
            if state.running:
                print(
                    "update: the model is running: `coachhud --llamacpp stop` first. "
                    "An update never replaces a build under a live server.",
                    file=sys.stderr,
                )
                return EXIT_GATE_FAILED
        if not source:
            # No archive given: fetch the pinned build the release names for this machine.
            # The digest comes from the release metadata, so the download is verified
            # without a hand-typed hash.
            try:
                installed = binaries.install_from_release(backend=backend)
            except BinaryError as exc:
                print(f"{action} failed: {exc}", file=sys.stderr)
                return EXIT_GATE_FAILED
            print(f"installed: {installed.describe()}")
            return EXIT_OK
        digest = str(args.llamacpp_sha256 or "").strip()
        try:
            archive = binaries.fetch(source, binaries.root / build.asset)
            installed = binaries.install(archive, build=build, expected_sha256=digest)
        except BinaryError as exc:
            print(f"install failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"installed: {installed.describe()}")
        return EXIT_OK

    if action == "rollback":
        try:
            installed = binaries.rollback()
        except BinaryError as exc:
            print(f"rollback failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"rolled back to: {installed.describe()}")
        return EXIT_OK

    if action == "models":
        models = ModelManager(config)
        status = models.status()
        print(f"models: {status['root']}")
        for item in status["entries"]:
            state = "installed" if item["installed"] else "not installed"
            detail = f"  {item['id']}: {state}"
            # Vision is decided by the projector on disk, so an entry that is not
            # installed has no verdict yet: calling it text-only would claim something
            # the manager cannot know before the weights are here.
            if item["installed"]:
                detail += ", vision" if item["vision"] else ", text-only"
            if item.get("quant"):
                detail += f", {item['quant']}"
            if item.get("estimate"):
                detail += f", {item['estimate']}"
            print(detail)
        if not status["ready"]:
            print(f"models: {status['reason']}")
        installed_entries = [item for item in status["entries"] if item["installed"]]
        if installed_entries and not any(item["vision"] for item in installed_entries):
            print(
                "models: the active entry has no mmproj, so it is text-only. Vision models "
                "that ship a projector:"
            )
            for suggestion in vision_suggestions():
                print(f"  {suggestion.repo}")
        for installed in status["installed"]:
            print(f"  on disk: {installed}")
        return EXIT_OK

    if action == "models-check":
        models = ModelManager(config)
        identifier = str(args.llamacpp_id or "").strip()
        if identifier:
            if models.record(identifier) is None:
                print(f"check: no installed entry called {identifier!r}", file=sys.stderr)
                return EXIT_GATE_FAILED
            checks = (models.check_update(identifier),)
        else:
            checks = models.check_updates()
        if not checks:
            print("models: nothing is installed to check", file=sys.stderr)
            return EXIT_PENDING
        for check in checks:
            print(f"update: {check.describe()}")
            if check.files:
                print(f"  changed: {', '.join(check.files)}")
        if any(check.state == "error" for check in checks):
            return EXIT_GATE_FAILED
        if any(check.due for check in checks):
            return EXIT_OK
        print("update: no model update is available", file=sys.stderr)
        return EXIT_PENDING

    if action == "models-update":
        from coachhud.llamacpp.models import human_size

        models = ModelManager(config)
        identifier = str(args.llamacpp_id or "").strip()
        if not identifier:
            installed = [record.id for record in models.records()]
            if len(installed) == 1:
                identifier = installed[0]
            elif not installed:
                print("update: no model is installed: add one first", file=sys.stderr)
                return EXIT_GATE_FAILED
            else:
                print(
                    f"update: several models are installed ({', '.join(installed)}): "
                    "pass --llamacpp-id <id>",
                    file=sys.stderr,
                )
                return EXIT_USAGE
        state = ServerManager(config, binary=binaries).status()
        if state.running:
            print(
                "update: the model is running: `coachhud --llamacpp stop` first. "
                "An update never replaces the weights under a live server.",
                file=sys.stderr,
            )
            return EXIT_GATE_FAILED
        last = [0]

        def report_update(done: int, total: int) -> None:
            if total <= 0:
                return
            percent = int(done * 100 / total)
            if percent // 10 > last[0]:
                last[0] = percent // 10
                print(f"  {percent:3d}% of {total / (1024 * 1024):.0f} MB")

        try:
            record = models.upgrade(
                identifier,
                accept_license=bool(args.llamacpp_accept_license),
                progress=report_update,
            )
        except ModelError as exc:
            print(f"update failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"updated: {record.describe()}")
        if models.has_previous(identifier):
            print(
                f"previous: kept on disk ({human_size(models.previous_bytes(identifier))}); "
                f"remove with `coachhud --llamacpp models cleanup {identifier}`"
            )
        return EXIT_OK

    if action == "models-cleanup":
        models = ModelManager(config)
        identifier = str(args.llamacpp_id or "").strip()
        if not identifier:
            with_previous = [r.id for r in models.records() if models.has_previous(r.id)]
            if len(with_previous) == 1:
                identifier = with_previous[0]
            else:
                print("cleanup: pass --llamacpp-id <id>", file=sys.stderr)
                return EXIT_USAGE
        freed = models.discard_previous(identifier)
        if not freed:
            print(f"cleanup: no previous files for {identifier}")
            return EXIT_OK
        print(f"cleanup: removed the previous files of {identifier} ({freed} MB freed)")
        return EXIT_OK

    if action == "search":
        query = str(args.llamacpp_query or "").strip()
        if not query:
            print("search: pass --llamacpp-query <text>", file=sys.stderr)
            return EXIT_USAGE
        models = ModelManager(config)
        try:
            found = models.client().search(query, limit=10)
        except Exception as exc:  # the network is not a gate: report it and go on
            print(f"search failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        if not found:
            print(f"search: nothing matches {query!r}")
            return EXIT_OK
        from coachhud.llamacpp.policy import (
            OFFERED,
            Candidate,
            SelectionPolicy,
            judge,
            unavailable,
        )
        from coachhud.llamacpp.policy import target as policy_target

        devices, headroom, ram = policy_target(config)
        verdicts: list[Candidate] = []
        for model in found:
            try:
                plan = models.plan(model.id)
            except ModelError as exc:
                verdicts.append(unavailable(model.id, str(exc)))
                continue
            verdicts.append(judge(plan, devices=devices, headroom_mb=headroom, ram_mb=ram))
        kept, hidden = SelectionPolicy().apply(verdicts)
        for candidate in kept:
            print(candidate.repo)
            print(f"  {candidate.verdict}: {candidate.detail or candidate.estimate.describe()}")
        installable = [candidate for candidate in kept if candidate.verdict == OFFERED]
        print(
            f"search: {len(installable)} installable, "
            f"{len(kept) - len(installable)} listed read-only, {len(hidden)} hidden "
            "(the policy is vision-only and must fit)"
        )
        for candidate in hidden:
            print(f"  hidden {candidate.repo}: {candidate.verdict}: {candidate.detail}")
        if not any(candidate.verdict == OFFERED for candidate in verdicts):
            print(
                "search: nothing here can see the screen and fit this machine; "
                "pass --llamacpp-query differently or install a smaller quant"
            )
        return EXIT_OK

    if action == "add":
        source = str(args.llamacpp_repo or "").strip()
        if not source:
            print(
                "add: pass --llamacpp-repo <owner/name|url|path.gguf>",
                file=sys.stderr,
            )
            return EXIT_USAGE
        models = ModelManager(config)
        try:
            plan = models.plan_source(source)
        except Exception as exc:
            print(f"add failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(plan.describe())
        # The id follows the repository that is actually downloaded, so a safetensors
        # release and its -GGUF repack end up under the same entry. A local file or a
        # direct URL takes the file name as its id.
        identifier = str(args.llamacpp_id or "").strip()
        if not identifier:
            identifier = (
                slug_of(plan.repo) if plan.local_file or plan.url else models.id_for_repo(plan.repo)
            )
        if plan.local_file:
            entry = ModelEntry(
                id=identifier,
                path=plan.local_path,
                mmproj=plan.local_projector,
                license="",
            )
        elif plan.url:
            entry = ModelEntry(id=identifier, url=plan.url, license="")
        else:
            entry = ModelEntry(id=identifier, repo=plan.repo, license="")
        last = [0]

        def report(done: int, total: int) -> None:
            if total <= 0:
                return
            percent = int(done * 100 / total)
            if percent // 10 > last[0]:
                last[0] = percent // 10
                print(f"  {percent:3d}% of {total / (1024 * 1024):.0f} MB")

        try:
            record = models.install(
                entry,
                accept_license=bool(args.llamacpp_accept_license),
                progress=report,
                plan=plan,
            )
        except ModelError as exc:
            print(f"add failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"installed: {record.describe()}")
        if not record.projector:
            print(
                "installed: no mmproj, so this model is text-only and the app will not "
                "offer it the screen"
            )
        return EXIT_OK

    if action == "rm":
        identifier = str(args.llamacpp_id or "").strip()
        if not identifier:
            print("rm: pass --llamacpp-id <id>", file=sys.stderr)
            return EXIT_USAGE
        models = ModelManager(config)
        if models.record(identifier) is None and not (models.root / identifier).is_dir():
            print(f"rm: no entry called {identifier!r}", file=sys.stderr)
            return EXIT_GATE_FAILED
        freed = models.remove(identifier, purge=bool(args.llamacpp_purge))
        detail = f"removed: {identifier}"
        if args.llamacpp_purge:
            detail += f", {freed} MB freed"
        else:
            detail += " (the weights are still on disk; pass --llamacpp-purge to delete them)"
        print(detail)
        return EXIT_OK

    manager = ServerManager(config, binary=binaries)
    if action == "stop":
        manager.stop()
        print("server: stopped")
        return EXIT_OK

    model_path = str(args.llamacpp_model or "")
    entry = None
    projector = ""
    if not model_path:
        models = ModelManager(config)
        try:
            entry = models.entry(str(args.llamacpp_id or ""))
        except ModelError as exc:
            print(f"start failed: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        installed = models.model_path(entry)
        if installed is None:
            on_disk = ", ".join(record.id for record in models.records())
            hint = (
                f"installed entries: {on_disk}"
                if on_disk
                else f"run `coachhud --llamacpp add --llamacpp-repo "
                f"{entry.repo or '<owner/name>'} --llamacpp-accept-license`"
            )
            print(
                f"start failed: no weights for {entry.id} ({hint})",
                file=sys.stderr,
            )
            return EXIT_GATE_FAILED
        model_path = str(installed)
        bound = models.projector_path(entry)
        projector = str(bound) if bound else ""
        if bound is None:
            print(
                f"model: {entry.id} has no mmproj, so it is text-only and the screen is "
                "not offered to it",
                file=sys.stderr,
            )
    try:
        state = manager.start(model_path, entry=entry, projector=projector)
    except (BinaryError, ServerError) as exc:
        print(f"start failed: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(f"server: {state.describe()}")
    if not state.ready:
        print(
            "server: /health did not answer in time; the log says what it is doing",
            file=sys.stderr,
        )
        for line in manager.logs(limit=10):
            print(f"  {line}", file=sys.stderr)
        manager.stop()
        return EXIT_GATE_FAILED
    # The CLI start is a foreground command: the server is stopped again on exit, so a
    # shell that closes cannot leave a model resident — which also means the idle limit
    # has nothing to act on here, and the line says so instead of pretending.
    print("idle: this command stops the server when it exits; the idle limit applies in the app")
    manager.stop()
    return EXIT_OK


def _mcp_action(config: Config, action: str, server: str | None) -> int:
    """Run ``--mcp list|tools|test`` and print the real state of the servers."""
    from coachhud.mcpclient import MCPConfigError, MCPError, MCPManager

    try:
        manager = MCPManager(config)
        specs = manager.specs
    except MCPConfigError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_GATE_FAILED

    if action == "list":
        if not specs:
            print(
                "no MCP server is configured: add a [[mcp.servers]] table "
                "(see docs/mcp) and set mcp.enabled=true"
            )
            return EXIT_OK
        states = manager.status()
        headers = ("id", "transport", "enabled", "startup", "state", "label")
        rows = [
            (
                spec.id,
                spec.transport,
                "yes" if spec.enabled else "no",
                spec.startup,
                states.get(spec.id, "stopped"),
                spec.label or "-",
            )
            for spec in specs
        ]
        widths = [
            max(len(header), *(len(row[index]) for row in rows))
            for index, header in enumerate(headers)
        ]
        print("  ".join(header.ljust(width) for header, width in zip(headers, widths, strict=True)))
        for row in rows:
            print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))
        print(
            f"mcp.enabled={str(bool(config.get('mcp.enabled', False))).lower()}; "
            f"nothing is started until a question needs a tool"
        )
        return EXIT_OK

    if not server:
        print(
            f"--mcp {action} needs a server id: pass --mcp {action} <id> or --mcp-server <id>",
            file=sys.stderr,
        )
        return EXIT_USAGE

    try:
        if action == "test":
            print(manager.test(server))
            return EXIT_OK
        spec = manager.spec(server)
        tools = manager.discover(server, refresh=True)
    except MCPError as exc:
        print(f"mcp: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED

    states = manager.status()
    print(f"{server}: {spec.transport}, {states.get(server, 'stopped')}, {len(tools)} tool(s)")
    if not tools:
        print("the server advertises no tool")
    for tool in tools:
        rule = spec.rule(tool.name)
        offered = spec.listed(tool.name) and rule.policy != "deny" and not tool.denied
        state = "denied " + (tool.denied or "by policy") if not offered else f"policy {rule.policy}"
        print(f"{tool.name:<28} {state:<24} {tool.describe()}")
    if spec.startup != "manual":
        manager.stop(server)
    return EXIT_OK


def _print_prompt(config: Config) -> int:
    """Print the system prompt in use, where it comes from and its size."""
    from coachhud.pipeline import PromptError, effective_prompt

    try:
        state = effective_prompt(config)
    except PromptError as exc:
        print(f"the system prompt is unusable: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(f"# source: {state.describe()}")
    print(state.text)
    return EXIT_OK


def _print_prompt_diff(config: Config) -> int:
    """Show how the prompt in use differs from the shipped default."""
    from coachhud.pipeline import PromptError, prompt_diff

    try:
        diff = prompt_diff(config)
    except PromptError as exc:
        print(f"the system prompt is unusable: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    if not diff:
        print("the shipped default prompt is in use: nothing to diff")
        return EXIT_OK
    print(diff)
    return EXIT_OK


def _set_prompt(config: Config, path: str, target: str) -> int:
    """Validate a file and save it as a global or profile system-prompt override."""
    from coachhud.pipeline import PromptError, set_prompt

    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    try:
        saved = set_prompt(config, text, target=target)
    except (PromptError, ConfigError) as exc:
        print(f"the prompt was not saved: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(f"{target} prompt override saved in {saved}")
    return EXIT_OK


def _reset_prompt(config: Config) -> int:
    """Clear the overrides and go back to the shipped default."""
    from coachhud.pipeline import reset_prompt

    try:
        saved = reset_prompt(config)
    except ConfigError as exc:
        print(f"the prompt was not reset: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    print(f"prompt overrides cleared in {saved}; the shipped default is in use")
    return EXIT_OK


def _print_theme(config: Config) -> int:
    """Print the theme in use, token by token, plus any surface that has its own."""
    from coachhud.theme import report, resolve_theme, surface_theme

    app_theme = str(config.get("app.theme", "") or "")
    theme, warning = resolve_theme(app_theme)
    print(report(theme), end="")
    if warning:
        print(f"theme fallback: {warning}", file=sys.stderr)
    # The overlay and the popups may differ from the window on purpose; say which one each
    # surface resolves to instead of leaving the reader to guess from the configuration.
    for surface, key in (("panel", "delivery.panel_theme"), ("toast", "delivery.toast_theme")):
        chosen = str(config.get(key, "") or "")
        if not chosen:
            print(f"{surface}: follows app.theme ({theme.id})")
            continue
        loaded, surface_warning = surface_theme(app_theme, chosen)
        print(f"{surface}: {loaded.id} ({loaded.label})")
        if surface_warning:
            print(f"{surface} theme fallback: {surface_warning}", file=sys.stderr)
    return EXIT_OK


def _visual_check(args: argparse.Namespace) -> int:
    """Run the visual gate the checkout runs; the renderer lives in the package.

    The packaged build had no way to render a single surface, so "the binary draws correctly"
    rested on ``--self-test`` and ``--doctor``. This hands the same arguments to the same
    ``coachhud.visual`` entry point, so a frozen build produces the images the gate checks
    instead of a screenshot of the running window.
    """
    from coachhud.visual import main as run_gate

    argv: list[str] = []
    if args.visual_display:
        argv.append("--display")
    if args.visual_out:
        argv += ["--out", args.visual_out]
    if args.visual_locale:
        argv += ["--locale", args.visual_locale]
    return run_gate(argv)


def _normalised_locale(code: str) -> str:
    """Return the catalog spelling of a locale given on the command line."""
    from coachhud.i18n import PSEUDO_LOCALE

    wanted = code.strip()
    if wanted.casefold() == PSEUDO_LOCALE.casefold():
        return PSEUDO_LOCALE
    if wanted.casefold() in {item.casefold() for item in available_languages()}:
        return next(item for item in available_languages() if item.casefold() == wanted.casefold())
    raise ConfigError(
        f"unknown locale {code!r} (available: {', '.join(available_languages())}, {PSEUDO_LOCALE})"
    )


def _print_i18n_status() -> int:
    """Print the coverage of every shipped locale, and the ones still pending."""
    from coachhud.i18n import PSEUDO_LOCALE, TIER_1, TIER_2, TIER_3, coverage, tier_of

    shipped = [code for code in available_languages() if code != PSEUDO_LOCALE]
    shipped.sort(key=lambda code: (tier_of(code), code != "en", code))
    failing = 0
    for code in shipped:
        report = coverage(code)
        print(f"{'ok' if report.passes else 'SHORT':<5} {report.describe()}")
        failing += 0 if report.passes else 1
    pending = [code for code in (*TIER_1, *TIER_2, *TIER_3) if code not in shipped]
    if pending:
        print(
            f"PENDING {len(pending)} locale(s) from the brief do not ship yet: {', '.join(pending)}"
        )
    print(f"i18n-status: {len(shipped)} shipped, {len(pending)} pending, {failing} below target")
    return EXIT_GATE_FAILED if failing else EXIT_OK


def _launch_gui(
    config: Config, *, execute: bool = True, adopt_language: bool = True
) -> tuple[bool, str]:
    """Start the graphical shell as ``(started, detail)``; Qt is imported only here."""
    if os.environ.get("COACHHUD_NO_GUI"):
        return False, "the GUI is disabled by COACHHUD_NO_GUI"
    try:
        from coachhud.ui.app import launch
    except ImportError as exc:  # a build without the Qt runtime libraries
        return False, f"the GUI is unavailable: {exc}"
    result = launch(config, execute=execute, adopt_language=adopt_language)
    return result.started, result.detail


#: Flags the product dropped, each with its reason and its replacement. They are absent
#: from the parser on purpose — the contract forbids the capability — so an old
#: invocation has to be answered with a sentence, not with argparse's "unrecognized
#: arguments" and exit 2.
REMOVED_FLAGS: dict[str, str] = {
    "--capture-save": (
        "was removed: the app never writes a frame to a path you pick. Use "
        "--capture --debug-capture, which keeps one PNG under artifacts/capture/ "
        "(gitignored, purged at the start of every run)."
    ),
}


def _refuse_removed_flags(argv: list[str]) -> int | None:
    """Return the exit code for a dropped flag in ``argv``, or None when all are current."""
    for token in argv:
        name = token.split("=", 1)[0]
        if name in REMOVED_FLAGS:
            print(f"{name} {REMOVED_FLAGS[name]}", file=sys.stderr)
            return EXIT_USAGE
    return None


def _write_utf8_streams() -> None:
    """Reconfigure a redirected stdout/stderr to UTF-8 so symbols never crash the CLI.

    On Windows a pipe inherits the legacy code page (cp1252), and ``--doctor`` prints
    arrows and dashes: one unencodable character used to abort the whole report with a
    UnicodeEncodeError. An interactive console already reports utf-8 through the console
    API, so this only touches streams whose encoding is narrower than what we print.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        if not encoding or encoding.lower().replace("_", "-") == "utf-8":
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue


def main(argv: list[str] | None = None) -> int:
    """Entry point: parse, dispatch, and return a process exit code."""
    _write_utf8_streams()
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    refusal = _refuse_removed_flags(argv)
    if refusal is not None:
        return refusal
    args = parser.parse_args(argv)
    # ``--llamacpp`` takes words (``models add <repo>``): fold them into the action the
    # handler knows before anything else reads the flag.
    args.llamacpp, llamacpp_error = _fold_llamacpp_words(args)
    # ``--mcp tools <server>`` is the documented shape; fold its words the same way.
    args.mcp, mcp_error = _fold_mcp_words(args)

    if args.version:
        print(f"{APP_NAME} {__version__}")
        return EXIT_OK

    if args.self_test:
        return selftest.run()

    if args.providers:
        _print_providers()
        return EXIT_OK

    if args.i18n_status:
        return _print_i18n_status()

    try:
        config = load(args.config, args.profile)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_USAGE

    if args.safe_mode:
        config.data["app"]["safe_mode"] = True

    if args.assignments:
        try:
            for assignment in args.assignments:
                path, raw = _split_assignment(assignment)
                config.set(path, _typed_value(raw))
            # A prompt written by --set is an override like any other: give it the same
            # record of the default it was saved against, so the "default updated" notice
            # answers for the text and not for the version number.
            from coachhud.pipeline.store import stamp_written_overrides

            stamp_written_overrides(config)
            config.require_valid()
            saved = config.save(args.config)
        except ConfigError as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_USAGE
        print(f"configuration written to {saved}")
        # ``--set`` used to return here, which dropped a ``--dump-config`` asked for in the
        # same run: the write is done, so the dump answers for what is on disk now.
        if not (args.dump_config or args.dump_theme):
            return EXIT_OK

    if args.locale:
        # The interface language for this run only: nothing is written back, which is
        # what makes it usable to look at a translation without changing the config.
        try:
            config.data.setdefault("app", {})["language"] = _normalised_locale(args.locale)
            config.require_valid()
        except ConfigError as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_USAGE

    effective = config.effective()
    from coachhud.i18n import use as install_language

    install_language(str(effective.get("app.language", "en") or "en"))

    if args.dump_config:
        print(effective.to_toml(), end="")
        return EXIT_OK

    if args.dump_theme:
        return _print_theme(effective)

    if args.visual_check:
        return _visual_check(args)

    if args.replay and args.coach:
        print("--replay and --coach are two ways to run the loop: pick one", file=sys.stderr)
        return EXIT_USAGE

    if (args.fps != 1.0 or args.ticks != 3) and not (args.replay or args.coach):
        print("--fps and --ticks only apply with --replay or --coach", file=sys.stderr)
        return EXIT_USAGE

    if args.replay_out and not (args.replay or args.coach):
        print("--replay-out only applies with --replay or --coach", file=sys.stderr)
        return EXIT_USAGE

    if args.replay:
        return _replay_run(effective, args.replay, fps=args.fps, out=args.replay_out)
    if args.coach:
        return _replay_run(effective, None, fps=1.0, ticks=args.ticks, out=args.replay_out)

    if args.probe_window and not args.capture_probe:
        print("--probe-window only applies with --capture-probe", file=sys.stderr)
        return EXIT_USAGE

    if args.debug_capture and not (args.capture or args.capture_probe):
        print("--debug-capture only applies with --capture or --capture-probe", file=sys.stderr)
        return EXIT_USAGE

    for given, flag in (
        (args.visual_display, "--visual-display"),
        (args.visual_out, "--visual-out"),
        (args.visual_locale, "--visual-locale"),
    ):
        if given and not args.visual_check:
            print(f"{flag} only applies with --visual-check", file=sys.stderr)
            return EXIT_USAGE

    if args.ask is None and (
        args.ask_clipboard
        or args.ask_deliver
        or args.ask_search
        or args.ask_no_search
        or args.ask_memory
        or args.ask_no_memory
        or args.ask_tools
        or args.ask_no_tools
    ):
        print(
            "--ask-clipboard, --ask-deliver, --ask-search, --ask-no-search, "
            "--ask-memory, --ask-no-memory, --ask-tools and --ask-no-tools only "
            "apply with --ask",
            file=sys.stderr,
        )
        return EXIT_USAGE

    if args.ask_search and args.ask_no_search:
        print("--ask-search and --ask-no-search cannot be used together", file=sys.stderr)
        return EXIT_USAGE

    if args.ask_memory and args.ask_no_memory:
        print("--ask-memory and --ask-no-memory cannot be used together", file=sys.stderr)
        return EXIT_USAGE

    if args.ask_tools and args.ask_no_tools:
        print("--ask-tools and --ask-no-tools cannot be used together", file=sys.stderr)
        return EXIT_USAGE

    if mcp_error:
        print(mcp_error, file=sys.stderr)
        return EXIT_USAGE

    if args.mcp_server and not args.mcp:
        print("--mcp-server only applies with --mcp tools or --mcp test", file=sys.stderr)
        return EXIT_USAGE

    if args.mcp_server and args.mcp == "list":
        print("--mcp list does not take --mcp-server", file=sys.stderr)
        return EXIT_USAGE

    if args.mcp and not args.doctor:
        return _mcp_action(config, args.mcp, args.mcp_server)

    if llamacpp_error:
        print(llamacpp_error, file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_from and args.llamacpp != "install":
        print("--llamacpp-from only applies with --llamacpp install", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_sha256 and args.llamacpp != "install":
        print("--llamacpp-sha256 only applies with --llamacpp install", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_model and args.llamacpp != "start":
        print("--llamacpp-model only applies with --llamacpp start", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_query and args.llamacpp != "search":
        print("--llamacpp-query only applies with --llamacpp search", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_repo and args.llamacpp != "add":
        print("--llamacpp-repo only applies with --llamacpp add", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_accept_license and args.llamacpp not in {"add", "models-update"}:
        print(
            "--llamacpp-accept-license only applies with --llamacpp add or models update",
            file=sys.stderr,
        )
        return EXIT_USAGE

    if args.llamacpp_purge and args.llamacpp != "rm":
        print("--llamacpp-purge only applies with --llamacpp rm", file=sys.stderr)
        return EXIT_USAGE

    if args.llamacpp_id and args.llamacpp not in {
        "models",
        "models-check",
        "models-update",
        "models-cleanup",
        "start",
        "rm",
        "add",
    }:
        print(
            "--llamacpp-id applies with --llamacpp models, models check, models update, "
            "models cleanup, start, rm or add",
            file=sys.stderr,
        )
        return EXIT_USAGE

    if args.llamacpp and not args.doctor:
        return _llamacpp_action(config, args)

    if args.prompt:
        return _print_prompt(config)

    if args.prompt_diff:
        return _print_prompt_diff(config)

    if args.prompt_reset:
        return _reset_prompt(config)

    if args.prompt_set:
        return _set_prompt(config, args.prompt_set, args.prompt_target)

    if args.list_windows:
        return _print_windows(effective)

    if args.triggers:
        return _print_triggers(effective)

    if args.profiles is not None:
        return _profiles_action(effective, args.profiles)

    if args.learned:
        return _print_learned(effective, args.game)

    if args.ask is not None:
        return _ask_once(effective, args)

    if args.capture:
        return _capture_once(
            effective,
            debug_dir=_debug_capture_dir("capture") if args.debug_capture else None,
        )

    if args.capture_probe:
        return _capture_probe(effective, args)

    if args.doctor:
        return doctor_module.run(
            effective,
            live=args.live,
            vision=args.vision,
            frames=tuple(args.frame or ()),
            expect=str(args.expect or ""),
            search=args.search,
            memory=args.memory,
            mcp=bool(args.mcp),
            llamacpp=bool(args.llamacpp),
        )

    if args.live or args.vision or args.frame or args.expect:
        print(
            "--live, --vision, --frame and --expect only apply to --doctor",
            file=sys.stderr,
        )
        return EXIT_USAGE

    # ``--locale`` already named the interface language for this run: the desktop one
    # must not replace it, which is the whole point of the flag.
    started, detail = _launch_gui(effective, adopt_language=not args.locale)
    if started:
        return EXIT_OK
    print(detail, file=sys.stderr)
    if args.gui:
        return EXIT_USAGE

    parser.print_help()
    print(f"\nproviders in this build: {', '.join(available_ids())}")
    return EXIT_OK


__all__ = ["EXIT_GATE_FAILED", "EXIT_OK", "EXIT_USAGE", "build_parser", "main"]
