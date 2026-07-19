"""Bounded daily collection from approved public search providers."""

from dataclasses import dataclass
from pathlib import Path

from .compliance import load_policy
from .config import load_config
from .manual import load_issue_export, load_manual_csv
from .providers.base import SearchProvider
from .normalize import shanghai_day
from .storage import append_partition, filter_tombstoned, purge_expired


@dataclass(frozen=True)
class CollectionSummary:
    queries_run: int
    records_seen: int
    records_added: int
    expired_partitions_removed: int
    provider_failures: int = 0


def build_queries(topics: tuple[str, ...], limit: int) -> tuple[str, ...]:
    """Create a bounded set of web-search queries for configured topics."""
    return tuple(f'site:xiaohongshu.com/explore/ "{topic}"' for topic in topics[:limit])


def run_collection(
    root: Path, provider: SearchProvider, observed_at: str
) -> CollectionSummary:
    """Collect provider observations and local manual submissions into storage."""
    policy = load_policy(root / "config" / "compliance.yml")
    if not policy.collection_enabled:
        return CollectionSummary(0, 0, 0, 0)

    config = load_config(root)
    queries = build_queries(config.topics, config.max_queries_per_day)
    records = []
    provider_failures = 0
    for query in queries:
        try:
            records.extend(provider.search(query, 20, observed_at))
        except Exception:
            provider_failures += 1
    records.extend(load_manual_csv(root / "data" / "manual" / "links.csv", policy))
    records.extend(load_issue_export(root / "data" / "manual" / "issues.json", policy))
    raw = root / "data" / "raw"
    records = filter_tombstoned(raw, records)
    added = append_partition(raw, records)
    removed = purge_expired(
        raw,
        shanghai_day(observed_at),
        policy.retention_days,
    )
    return CollectionSummary(
        len(queries), len(records), added, len(removed), provider_failures
    )
