from collections import Counter
from datetime import date, timedelta
from hashlib import blake2s, sha256
from math import isfinite
from numbers import Real
from statistics import mean
from typing import Literal
import unicodedata

from .analysis import deduplicate_records, observation_date
from .models import SearchRecord, TopicCluster


def confidence_for(
    *, sources: int, queries: int, days: int, records: int
) -> Literal["low", "medium", "high"]:
    values = (sources, queries, days, records)
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in values
    ):
        raise ValueError("confidence inputs must be non-negative integers")
    if sources >= 2 and queries >= 3 and days >= 3 and records >= 10:
        return "high"
    if queries >= 2 and days >= 2 and records >= 5:
        return "medium"
    return "low"


def attention_score(
    *,
    frequency: float,
    growth: float,
    query_coverage: float,
    rank: float,
    source_diversity: float,
) -> float:
    values = (frequency, growth, query_coverage, rank, source_diversity)
    if any(
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not isfinite(value)
        or value < 0
        or value > 1
        for value in values
    ):
        raise ValueError("score components must be normalized to 0..1")
    return round(
        100
        * (
            0.30 * frequency
            + 0.25 * growth
            + 0.20 * query_coverage
            + 0.15 * rank
            + 0.10 * source_diversity
        ),
        1,
    )


def _scale(values: list[float]) -> list[float]:
    if not values:
        return []
    low, high = min(values), max(values)
    if low == high:
        return [1.0 if high > 0 else 0.0 for _ in values]
    return [(value - low) / (high - low) for value in values]


def _record_key(record: SearchRecord) -> tuple[object, ...]:
    return (
        record.record_id,
        record.title,
        record.url,
        record.observed_at,
        record.query,
        record.provider,
        record.source_type,
        record.snippet,
        record.rank is None,
        record.rank or 0,
        record.content_fingerprint,
    )


def _globally_unique_clusters(
    clusters: list[list[SearchRecord]],
) -> list[list[SearchRecord]]:
    """Validate IDs globally and assign repeats to one deterministic cluster."""
    records_by_id = {
        record.record_id: record
        for record in deduplicate_records(
            record for cluster in clusters for record in cluster
        )
    }
    candidates: list[list[SearchRecord]] = []
    for cluster in clusters:
        ids = sorted({record.record_id for record in cluster})
        candidate = sorted(
            (records_by_id[record_id] for record_id in ids), key=_record_key
        )
        if candidate:
            candidates.append(candidate)

    candidates.sort(key=lambda group: tuple(_record_key(record) for record in group))
    claimed: set[str] = set()
    result: list[list[SearchRecord]] = []
    for candidate in candidates:
        unique = [record for record in candidate if record.record_id not in claimed]
        if unique:
            result.append(unique)
            claimed.update(record.record_id for record in unique)
    return result


def _normalize_semantic_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(character for character in normalized if character.isalnum())


def _semantic_key(records: list[SearchRecord]) -> str:
    counts = Counter(
        normalized
        for record in records
        if (normalized := _normalize_semantic_text(record.title))
    )
    if not counts:
        return "主题信号"
    return min(counts, key=lambda value: (-counts[value], value))


def _stable_label(records: list[SearchRecord], semantic_key: str) -> str:
    candidates = Counter(
        record.title
        for record in records
        if record.title and _normalize_semantic_text(record.title) == semantic_key
    )
    if not candidates:
        return "主题信号"
    return min(candidates, key=lambda title: (-candidates[title], title))


def _topic_digest(semantic_key: str) -> str:
    return sha256(f"topic:v1\0{semantic_key}".encode()).hexdigest()


def _assign_topic_ids(semantic_keys: list[str]) -> dict[str, str]:
    by_digest: dict[str, list[str]] = {}
    for semantic_key in sorted(set(semantic_keys)):
        by_digest.setdefault(_topic_digest(semantic_key), []).append(semantic_key)

    result: dict[str, str] = {}
    for digest, keys in by_digest.items():
        if len(keys) == 1:
            result[keys[0]] = digest
            continue
        for semantic_key in keys:
            suffix = blake2s(semantic_key.encode(), digest_size=8).hexdigest()
            result[semantic_key] = f"{digest}-{suffix}"
    return result


def _coalesce_semantic_clusters(
    clusters: list[list[SearchRecord]],
) -> list[tuple[str, list[SearchRecord]]]:
    grouped: dict[str, list[SearchRecord]] = {}
    for cluster in _globally_unique_clusters(clusters):
        semantic_key = _semantic_key(cluster)
        grouped.setdefault(semantic_key, []).extend(cluster)
    return [
        (semantic_key, sorted(records, key=_record_key))
        for semantic_key, records in sorted(grouped.items())
    ]


def _validated_ranks(records: list[SearchRecord]) -> list[int]:
    ranks: list[int] = []
    for record in records:
        rank = record.rank
        if rank is None:
            continue
        if isinstance(rank, bool) or not isinstance(rank, int) or rank <= 0:
            raise ValueError(
                f"Invalid rank for record_id {record.record_id}: {rank!r}"
            )
        ranks.append(rank)
    return ranks


def _select_evidence_urls(
    bounded: list[tuple[SearchRecord, date]], recent_start: date, as_of: date
) -> tuple[str, ...]:
    by_url: dict[str, list[tuple[SearchRecord, date]]] = {}
    for record, observed_day in bounded:
        by_url.setdefault(record.url, []).append((record, observed_day))

    candidates: list[tuple[SearchRecord, date]] = []
    for rows in by_url.values():
        candidates.append(
            min(
                rows,
                key=lambda item: (
                    -int(recent_start <= item[1] <= as_of),
                    -item[1].toordinal(),
                    item[0].rank is None,
                    item[0].rank or 0,
                    item[0].provider,
                    item[0].content_fingerprint,
                    _record_key(item[0]),
                ),
            )
        )

    selected: list[tuple[SearchRecord, date]] = []
    seen_providers: set[str] = set()
    seen_content: set[str] = set()
    while candidates and len(selected) < 5:
        record, observed_day = min(
            candidates,
            key=lambda item: (
                -int(item[0].content_fingerprint not in seen_content),
                -int(item[0].provider not in seen_providers),
                -int(recent_start <= item[1] <= as_of),
                -item[1].toordinal(),
                item[0].rank is None,
                item[0].rank or 0,
                item[0].url,
            ),
        )
        selected.append((record, observed_day))
        seen_providers.add(record.provider)
        seen_content.add(record.content_fingerprint)
        candidates.remove((record, observed_day))

    return tuple(sorted(record.url for record, _ in selected))


def score_clusters(clusters: list[list[SearchRecord]], as_of: date) -> list[TopicCluster]:
    recent_start = as_of - timedelta(days=6)
    previous_start = as_of - timedelta(days=34)
    rows: list[dict[str, object]] = []

    for semantic_key, unique in _coalesce_semantic_clusters(clusters):
        dated = [(record, observation_date(record)) for record in unique]
        bounded = [
            (record, observed_day)
            for record, observed_day in dated
            if previous_start <= observed_day <= as_of
        ]
        if not bounded:
            continue
        records = [record for record, _ in bounded]
        recent = [
            record
            for record, observed_day in bounded
            if recent_start <= observed_day <= as_of
        ]
        previous = [
            record
            for record, observed_day in bounded
            if previous_start <= observed_day < recent_start
        ]
        previous_weekly = len(previous) / 4
        growth = max(
            -1.0,
            min(
                (len(recent) - previous_weekly) / max(previous_weekly, 1.0),
                5.0,
            ),
        )
        ranks = _validated_ranks(records)
        rows.append(
            {
                "semantic_key": semantic_key,
                "records": records,
                "bounded": bounded,
                "recent": len(recent),
                "previous": previous_weekly,
                "growth": growth,
                "queries": len({record.query for record in records}),
                "sources": len({record.url for record in records}),
                "providers": len({record.provider for record in records}),
                "days": len({observed_day for _, observed_day in bounded}),
                "mean_rank": mean(ranks) if ranks else 20.0,
            }
        )

    frequency = _scale([float(row["recent"]) for row in rows])
    growth = _scale([float(row["growth"]) for row in rows])
    coverage = _scale([float(row["queries"]) for row in rows])
    rank = _scale([1 / float(row["mean_rank"]) for row in rows])
    source_diversity = _scale([float(row["sources"]) for row in rows])
    provider_diversity = _scale([float(row["providers"]) for row in rows])
    diversity = [
        min((source_value + provider_value) / 2, 0.5)
        if int(row["providers"]) == 1
        else (source_value + provider_value) / 2
        for source_value, provider_value, row in zip(
            source_diversity, provider_diversity, rows, strict=True
        )
    ]
    topic_ids = _assign_topic_ids([str(row["semantic_key"]) for row in rows])

    result: list[TopicCluster] = []
    for index, row in enumerate(rows):
        records = row["records"]
        assert isinstance(records, list)
        bounded = row["bounded"]
        assert isinstance(bounded, list)
        recent_count = int(row["recent"])
        semantic_key = str(row["semantic_key"])
        label = _stable_label(records, semantic_key)
        result.append(
            TopicCluster(
                topic_id=topic_ids[semantic_key],
                label=label,
                keywords=(label,),
                records_7d=recent_count,
                previous_weekly_average=round(float(row["previous"]), 2),
                growth_rate=round(float(row["growth"]), 2),
                query_coverage=int(row["queries"]),
                source_diversity=int(row["sources"]),
                mean_rank=round(float(row["mean_rank"]), 2),
                attention_score=attention_score(
                    frequency=frequency[index],
                    growth=growth[index],
                    query_coverage=coverage[index],
                    rank=rank[index],
                    source_diversity=diversity[index],
                ),
                confidence=(
                    "low"
                    if recent_count == 0
                    else confidence_for(
                        sources=int(row["sources"]),
                        queries=int(row["queries"]),
                        days=int(row["days"]),
                        records=len(records),
                    )
                ),
                evidence_urls=_select_evidence_urls(
                    bounded, recent_start=recent_start, as_of=as_of
                ),
            )
        )

    return sorted(
        result,
        key=lambda item: (
            -item.attention_score,
            item.topic_id,
            item.label,
            item.evidence_urls,
        ),
    )
