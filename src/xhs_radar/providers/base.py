from typing import Protocol

from xhs_radar.models import SearchRecord


class SearchProvider(Protocol):
    def search(self, query: str, count: int, observed_at: str) -> list[SearchRecord]: ...
