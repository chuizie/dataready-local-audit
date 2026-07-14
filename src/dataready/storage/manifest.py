"""Reproducible configuration and environment manifest data."""

from __future__ import annotations

import platform
import sys

from dataready.models import ProjectConfig
from dataready.utilities import canonical_hash

DEFAULT_CONFIG_VERSION = "1.0.0"
RULE_CATALOG_VERSION = "1.0.0"


def config_hash(config: ProjectConfig) -> str:
    """Hash the effective configuration without introducing absolute paths."""

    return canonical_hash(config.model_dump(mode="json", by_alias=True))


def environment_manifest() -> dict[str, str]:
    """Return non-sensitive runtime metadata for local reproducibility."""

    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.system(),
        "platform_release": platform.release(),
        "architecture": platform.machine(),
        "executable_name": sys.executable.rsplit("\\", maxsplit=1)[-1].rsplit("/", maxsplit=1)[-1],
        "default_config_version": DEFAULT_CONFIG_VERSION,
        "rule_catalog_version": RULE_CATALOG_VERSION,
    }
