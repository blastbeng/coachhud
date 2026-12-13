"""Where CoachHUD keeps its configuration and data, per platform.

Configuration lives in the per-user config directory, data (memory database,
logs) in the per-user data directory. Nothing is written outside these two
folders, and the environment can move them for tests and portable installs.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _base_dir(env_var: str, fallback: Path) -> Path:
    override = os.environ.get(env_var)
    return Path(override).expanduser() if override else fallback


def config_dir() -> Path:
    """Return the directory holding ``config.toml``."""
    if sys.platform == "win32":
        base = _base_dir("APPDATA", Path.home() / "AppData" / "Roaming")
    else:
        base = _base_dir("XDG_CONFIG_HOME", Path.home() / ".config")
    return base / "coachhud"


def data_dir() -> Path:
    """Return the directory holding memory databases, logs and exports."""
    if sys.platform == "win32":
        base = _base_dir("LOCALAPPDATA", config_dir())
    else:
        base = _base_dir("XDG_DATA_HOME", Path.home() / ".local" / "share")
    return base / "coachhud"


def default_config_path() -> Path:
    """Return the config file used when ``--config`` is not given."""
    override = os.environ.get("COACHHUD_CONFIG")
    return Path(override).expanduser() if override else config_dir() / "config.toml"


def memory_db_path() -> Path:
    """Return the default sqlite-vec database location."""
    return data_dir() / "memory.db"


def logs_dir() -> Path:
    """Return the directory holding JSONL request logs."""
    return data_dir() / "logs"


__all__ = [
    "config_dir",
    "data_dir",
    "default_config_path",
    "logs_dir",
    "memory_db_path",
]
