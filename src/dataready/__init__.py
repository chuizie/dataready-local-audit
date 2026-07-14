"""DataReady public package metadata."""

from typing import Final

__version__: Final = "1.0.0"


def get_version() -> str:
    """Return the installed DataReady version."""

    return __version__


__all__ = ["__version__", "get_version"]
