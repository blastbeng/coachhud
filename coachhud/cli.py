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
from coachhud.catalog import ProviderSpec, specs
from coachhud.config import ConfigError, load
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
