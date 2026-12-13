"""Provider catalog: data files, loader and validation."""

from __future__ import annotations

from coachhud.catalog.loader import catalog_ids, get_spec, load_catalog, load_toml, specs
from coachhud.catalog.model import CatalogError, ModelPreset, ProviderSpec

__all__ = [
    "CatalogError",
    "ModelPreset",
    "ProviderSpec",
    "catalog_ids",
    "get_spec",
    "load_catalog",
    "load_toml",
    "specs",
]
