"""Command line interface.

``coachhud`` with no arguments starts the GUI once the UI milestone lands; until
then it prints its help. Every non-GUI action lives here so it can be exercised
headless, in CI and by the gates: ``--dump-config``, ``--set``, ``--doctor``,
``--self-test``.
"""

from __future__ import annotations

import argparse
import sys
import tomllib

from coachhud import APP_NAME, __version__, selftest
from coachhud import doctor as doctor_module
from coachhud.capture import (
    CaptureError,
    Identity,
    attach,
    create_grabber,
    enumerate_windows,
    resolve_backend,
)
from coachhud.catalog import ProviderSpec, specs
from coachhud.config import Config, ConfigError, load
from coachhud.providers.registry import available_ids

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_USAGE = 2

DESCRIPTION = """\
CoachHUD — a read-only desktop gaming coach.

Pick a window, ask a vision model, get advice without leaving the game.
"""

EPILOG = """\
examples:
  coachhud --providers                 list providers with their capabilities
  coachhud --list-windows              list attachable windows
  coachhud --triggers                  show Ask now, the hotkey and continuous mode
  coachhud --capture                   capture one frame of the attached window
  coachhud --capture --capture-save frame.png
  coachhud --doctor                    check environment, config, provider, capture
  coachhud --self-test                 deterministic offline checks
  coachhud --dump-config               print the effective configuration
  coachhud --set provider.max_tokens=900
  coachhud --profile work --config ./config.toml --dump-config
"""


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser (kept separate so tests can inspect it)."""
    parser = argparse.ArgumentParser(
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
        help="list the provider catalog: id, tier, vision, embeddings, state",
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
        "--capture",
        action="store_true",
        help="capture one frame of the attached window and report it",
    )
    parser.add_argument(
        "--capture-save",
        metavar="PATH",
        help="with --capture: also write the frame to PATH as PNG (explicit save)",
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
    parser.add_argument("--search", action="store_true", help="with --doctor --live: probe search")
    parser.add_argument("--memory", action="store_true", help="with --doctor --live: probe memory")
    parser.add_argument("--mcp", action="store_true", help="with --doctor --live: probe MCP")
    parser.add_argument(
        "--self-test", action="store_true", help="run deterministic, headless checks"
    )
    parser.add_argument(
        "--safe-mode", action="store_true", help="disable search, memory and MCP for this run"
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
            "off" if spec.off_by_default else "on",
            spec.family,
            spec.default_model,
        )
        for spec in catalog
    ]


def _print_providers() -> None:
    """Print the provider catalog as a plain-text capability matrix."""
    headers = ("id", "tier", "vision", "embeddings", "state", "family", "default model")
    rows = _provider_rows(list(specs()))
    widths = [
        max(len(header), *(len(row[index]) for row in rows)) for index, header in enumerate(headers)
    ]
    print("  ".join(header.ljust(width) for header, width in zip(headers, widths, strict=True)))
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)))


def _print_windows(config: Config) -> int:
    """Print the attachable windows as a plain-text table."""
    try:
        targets = enumerate_windows(config)
    except CaptureError as exc:
        print(f"cannot list windows: {exc}", file=sys.stderr)
        return EXIT_GATE_FAILED
    if not targets:
        print("no attachable window found (minimized and tiny windows are skipped)")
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
    return EXIT_OK


def _print_triggers(config: Config) -> int:
    """Print how Ask now, the hotkey and continuous mode are configured right now."""
    from coachhud.triggers import TriggerController

    # Printing the configuration: no ask runs, so the attachment probe is moot.
    controller = TriggerController(config, lambda question: None, attached=lambda: True)
    status = controller.status()
    width = max(len(key) for key in status)
    for key, value in status.items():
        print(f"{key.ljust(width)}  {value}")
    refusal = controller.continuous.refusal()
    if refusal:
        print(f"note: {refusal}")
    return EXIT_OK


def _capture_once(config: Config, save_path: str | None) -> int:
    """Capture one frame of the attached window, or explain why it cannot."""
    backend = resolve_backend(str(config.get("capture.backend", "auto")))
    identity = Identity.from_config(config)
    try:
        candidates = enumerate_windows(config)
        if backend == "fake" and identity.empty:
            target = candidates[0] if candidates else None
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
    if save_path:
        try:
            frame.image.save(save_path)
        except OSError as exc:
            print(f"cannot write {save_path}: {exc}", file=sys.stderr)
            return EXIT_GATE_FAILED
        print(f"saved: {save_path}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Entry point: parse, dispatch, and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        print(f"{APP_NAME} {__version__}")
        return EXIT_OK

    if args.self_test:
        return selftest.run()

    if args.providers:
        _print_providers()
        return EXIT_OK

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
            config.require_valid()
            saved = config.save(args.config)
        except ConfigError as exc:
            print(str(exc), file=sys.stderr)
            return EXIT_USAGE
        print(f"configuration written to {saved}")
        return EXIT_OK

    effective = config.effective()

    if args.dump_config:
        print(effective.to_toml(), end="")
        return EXIT_OK

    if args.capture_save and not args.capture:
        print("--capture-save only applies with --capture", file=sys.stderr)
        return EXIT_USAGE

    if args.list_windows:
        return _print_windows(effective)

    if args.triggers:
        return _print_triggers(effective)

    if args.capture:
        return _capture_once(effective, args.capture_save)

    if args.doctor:
        return doctor_module.run(
            effective,
            live=args.live,
            vision=args.vision,
            search=args.search,
            memory=args.memory,
            mcp=args.mcp,
        )

    if args.live or args.vision:
        print("--live and --vision only apply to --doctor", file=sys.stderr)
        return EXIT_USAGE

    parser.print_help()
    print(f"\nproviders in this build: {', '.join(available_ids())}")
    return EXIT_OK


__all__ = ["EXIT_GATE_FAILED", "EXIT_OK", "EXIT_USAGE", "build_parser", "main"]
