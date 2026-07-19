from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from math import isfinite
from numbers import Real
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer, TfidfTransformer
from sklearn.metrics.pairwise import cosine_similarity

from .models import SearchRecord

if TYPE_CHECKING:
    from .models import TopicCluster


ANALYSIS_TIMEZONE = ZoneInfo("Asia/Shanghai")
SIMILARITY_BLOCK_SIZE = 64
# These limits bound all-pairs CPU, input retention, and sparse-vector memory.
MAX_CLUSTER_RECORDS = 1_000
MAX_CLUSTER_TEXT_CHARACTERS = 700_000
MAX_CLUSTER_TEXT_BYTES = 2_100_000
MAX_TFIDF_FEATURES = 16_384
MAX_TFIDF_NONZERO = 2_100_000


def _record_key(record: SearchRecord) -> tuple[object, ...]:
    return (
        record.title,
        record.record_id,
        record.source_type,
        record.provider,
        record.query,
        record.snippet,
        record.url,
        record.rank is None,
        record.rank or 0,
        record.observed_at,
        record.content_fingerprint,
    )


def deduplicate_records(records: Iterable[SearchRecord]) -> list[SearchRecord]:
    """Return one stable record per ID, rejecting ambiguous identities."""
    by_id: dict[str, SearchRecord] = {}
    for record in records:
        existing = by_id.get(record.record_id)
        if existing is not None and existing != record:
            raise ValueError(f"Conflicting record_id: {record.record_id}")
        by_id[record.record_id] = record
    return sorted(by_id.values(), key=_record_key)


def observation_date(record: SearchRecord) -> date:
    """Parse an observation as an Asia/Shanghai calendar date."""
    value = record.observed_at
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        observed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=ANALYSIS_TIMEZONE)
        return observed.astimezone(ANALYSIS_TIMEZONE).date()
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Invalid observed_at for record_id {record.record_id}: {value!r}"
        ) from error


def bounded_records(
    records: Iterable[SearchRecord], as_of: date
) -> list[SearchRecord]:
    """Deduplicate and retain the inclusive 35-day Shanghai analysis window."""
    start = as_of - timedelta(days=34)
    unique = deduplicate_records(records)
    return [record for record in unique if start <= observation_date(record) <= as_of]


def cluster_records(
    records: Sequence[SearchRecord], threshold: float = 0.48
) -> list[list[SearchRecord]]:
    """Cluster at most ``MAX_CLUSTER_RECORDS`` using bounded sparse blocks."""
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, Real)
        or not isfinite(threshold)
    ):
        raise ValueError("threshold must be a finite number")
    ordered = deduplicate_records(records)
    if not ordered:
        return []
    if len(ordered) > MAX_CLUSTER_RECORDS:
        raise ValueError(
            f"cluster_records accepts at most {MAX_CLUSTER_RECORDS} unique records; "
            "reduce or pre-filter the analysis window"
        )

    documents = [f"{record.title} {record.snippet}" for record in ordered]
    character_count = sum(len(document) for document in documents)
    if character_count > MAX_CLUSTER_TEXT_CHARACTERS:
        raise ValueError(
            "cluster text exceeds "
            f"{MAX_CLUSTER_TEXT_CHARACTERS} characters; reduce record text or "
            "pre-filter the analysis window"
        )
    byte_count = sum(len(document.encode("utf-8")) for document in documents)
    if byte_count > MAX_CLUSTER_TEXT_BYTES:
        raise ValueError(
            "cluster text exceeds "
            f"{MAX_CLUSTER_TEXT_BYTES} UTF-8 bytes; reduce record text or "
            "pre-filter the analysis window"
        )
    if len(ordered) == 1:
        return [ordered]
    if threshold <= 0:
        return [ordered]

    counts = HashingVectorizer(
        analyzer="char",
        ngram_range=(2, 4),
        n_features=MAX_TFIDF_FEATURES,
        alternate_sign=False,
        norm=None,
        dtype=np.float32,
    ).transform(documents)
    if counts.nnz > MAX_TFIDF_NONZERO:
        raise ValueError(
            "TF-IDF matrix exceeds "
            f"{MAX_TFIDF_NONZERO} non-zero entries; reduce record text or "
            "pre-filter the analysis window"
        )
    vectors = TfidfTransformer().fit_transform(counts)

    parent = list(range(len(ordered)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for start in range(0, len(ordered), SIMILARITY_BLOCK_SIZE):
        stop = min(start + SIMILARITY_BLOCK_SIZE, len(ordered))
        similarities = cosine_similarity(
            vectors[start:stop], vectors, dense_output=False
        ).tocsr()
        for local_index in range(stop - start):
            left = start + local_index
            row_start = similarities.indptr[local_index]
            row_stop = similarities.indptr[local_index + 1]
            for right, value in zip(
                similarities.indices[row_start:row_stop],
                similarities.data[row_start:row_stop],
                strict=True,
            ):
                if right > left and value >= threshold:
                    union(left, int(right))

    grouped: dict[int, list[SearchRecord]] = defaultdict(list)
    for index, record in enumerate(ordered):
        grouped[find(index)].append(record)

    groups = [sorted(group, key=_record_key) for group in grouped.values()]
    return sorted(
        groups,
        key=lambda group: (-len(group), tuple(_record_key(item) for item in group)),
    )


def analyze_records(
    records: Sequence[SearchRecord], as_of: date, threshold: float = 0.48
) -> list["TopicCluster"]:
    """Bound, cluster, and score records for the weekly analysis pipeline."""
    from .scoring import score_clusters

    bounded = bounded_records(records, as_of)
    return score_clusters(cluster_records(bounded, threshold), as_of)
