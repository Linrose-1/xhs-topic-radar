"""Search API provider adapters."""

from .base import SearchProvider
from .brave import BraveSearchProvider

__all__ = ["BraveSearchProvider", "SearchProvider"]
