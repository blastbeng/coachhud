"""Configuration package: schema, loader, validation and migration.

``from coachhud.config import load`` is the only entry point the rest of the app
needs; the schema lives in :mod:`coachhud.config.schema`.
"""

from __future__ import annotations

from coachhud.config.model import SCHEMA_VERSION, Config, ConfigError, load, load_effective
from coachhud.config.paths import (
    config_dir,
    data_dir,
    default_config_path,
    learning_db_path,
    logs_dir,
    memory_db_path,
)

__all__ = [
    "SCHEMA_VERSION",
    "Config",
    "ConfigError",
    "config_dir",
    "data_dir",
    "default_config_path",
    "learning_db_path",
    "load",
    "load_effective",
    "logs_dir",
    "memory_db_path",
]
