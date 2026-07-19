from dataclasses import asdict, dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class RadarConfig:
    topics: tuple[str, ...]
    exclude_terms: tuple[str, ...]
    max_queries_per_day: int
    audiences: tuple[str, ...]
    conversion_paths: tuple[str, ...]


@dataclass(frozen=True)
class SearchRecord:
    record_id: str
    source_type: Literal["search_api", "manual"]
    provider: str
    query: str
    title: str
    snippet: str
    url: str
    rank: int | None
    observed_at: str
    content_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TopicCluster:
    topic_id: str
    label: str
    keywords: tuple[str, ...]
    records_7d: int
    previous_weekly_average: float
    growth_rate: float
    query_coverage: int
    source_diversity: int
    mean_rank: float
    attention_score: float
    confidence: Literal["low", "medium", "high"]
    evidence_urls: tuple[str, ...]


@dataclass(frozen=True)
class TopicCard:
    topic_id: str
    idea: str
    audience: str
    core_tension: str
    evidence_summary: str
    angles: tuple[str, ...]
    title_variants: tuple[str, ...]
    outline: tuple[str, ...]
    conversion_path: str
    risk_flags: tuple[str, ...]
    evidence_urls: tuple[str, ...]
