"""Single source of truth for product and Windows release metadata."""

__version__ = "0.3.13"
WINDOWS_VERSION = tuple(int(part) for part in __version__.split(".")) + (0,)
