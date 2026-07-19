from dataclasses import replace
from datetime import date
import json
from pathlib import Path
from time import monotonic

import pytest

import xhs_radar.analysis as analysis
from xhs_radar.analysis import cluster_records
from xhs_radar.models import SearchRecord


@pytest.fixture
def sample_records() -> list[SearchRecord]:
    path = Path(__file__).parent / "fixtures" / "sample_records.jsonl"
    return [
        SearchRecord(**json.loads(line))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def test_similar_acquisition_titles_cluster_together(sample_records) -> None:
    clusters = cluster_records(sample_records, threshold=0.48)

    acquisition = [
        cluster for cluster in clusters if any("获客" in item.title for item in cluster)
    ]
    assert len(acquisition) == 1
    assert len(acquisition[0]) >= 2


def test_empty_input_has_no_clusters() -> None:
    assert cluster_records([]) == []


def test_single_input_has_one_cluster(sample_record) -> None:
    assert cluster_records([sample_record]) == [[sample_record]]


@pytest.mark.parametrize("invalid", [True, float("nan"), float("inf"), "0.5"])
def test_clustering_rejects_non_finite_or_wrong_type_thresholds(
    sample_record, invalid
) -> None:
    with pytest.raises(ValueError, match="threshold.*finite number"):
        cluster_records(
            [sample_record, replace(sample_record, record_id="threshold-second")],
            threshold=invalid,
        )


def test_textless_records_form_stable_singleton_clusters(sample_record) -> None:
    first = replace(sample_record, record_id="a", title="", snippet="")
    second = replace(sample_record, record_id="b", title="", snippet="")

    assert cluster_records([second, first]) == [[first], [second]]


def test_cluster_and_member_order_is_independent_of_input_order(sample_record) -> None:
    same_topic = replace(
        sample_record,
        record_id="record-2",
        title="AI变现经验分享",
        url="https://www.xiaohongshu.com/explore/second",
    )
    unrelated = replace(
        sample_record,
        record_id="record-3",
        title="美业转型避坑清单",
        snippet="转行前先验证客户需求",
        url="https://www.xiaohongshu.com/explore/third",
    )
    forward = cluster_records([same_topic, unrelated, sample_record])
    reverse = cluster_records([sample_record, unrelated, same_topic])

    assert [[item.record_id for item in group] for group in forward] == [
        ["record-1", "record-2"],
        ["record-3"],
    ]
    assert forward == reverse


def test_clustering_deduplicates_ids_globally_and_rejects_conflicts(sample_record) -> None:
    duplicate = replace(sample_record, record_id="duplicate")

    assert cluster_records([duplicate, duplicate]) == [[duplicate]]
    with pytest.raises(ValueError, match="Conflicting record_id: duplicate"):
        cluster_records(
            [duplicate, replace(duplicate, title="conflicting duplicate")]
        )


def test_analysis_bounds_records_before_old_or_future_bridges_can_cluster(
    sample_record,
) -> None:
    alpha = replace(
        sample_record,
        record_id="alpha",
        title="私域获客增长",
        snippet="低成本客户",
        observed_at="2026-07-18T08:00:00+08:00",
    )
    beta = replace(
        sample_record,
        record_id="beta",
        title="美业门店转型",
        snippet="线下经营指南",
        observed_at="2026-07-17T08:00:00+08:00",
    )
    old_bridge = replace(
        sample_record,
        record_id="old-bridge",
        title="私域获客增长 美业门店转型",
        snippet="低成本客户 线下经营指南",
        observed_at="2026-06-13T08:00:00+08:00",
    )
    future_bridge = replace(
        old_bridge,
        record_id="future-bridge",
        observed_at="2026-07-19T08:00:00+08:00",
    )

    topics = analysis.analyze_records(
        [future_bridge, beta, old_bridge, alpha],
        date(2026, 7, 18),
        threshold=0.2,
    )

    assert {topic.label for topic in topics} == {alpha.title, beta.title}
    assert all(
        "bridge" not in url for topic in topics for url in topic.evidence_urls
    )


def test_analysis_uses_shanghai_calendar_dates_and_rejects_bad_timestamps(
    sample_record,
) -> None:
    utc_boundary = replace(
        sample_record,
        record_id="utc-boundary",
        observed_at="2026-07-11T16:30:00Z",
    )

    topic = analysis.analyze_records([utc_boundary], date(2026, 7, 18))[0]

    assert topic.records_7d == 1
    with pytest.raises(ValueError, match="Invalid observed_at.*bad-time"):
        analysis.analyze_records(
            [
                replace(
                    sample_record,
                    record_id="bad-time",
                    observed_at="2026-07-18garbage",
                )
            ],
            date(2026, 7, 18),
        )


def test_clustering_processes_high_overlap_corpus_in_bounded_sparse_blocks(
    sample_record, monkeypatch
) -> None:
    records = [
        replace(
            sample_record,
            record_id=f"scale-{index}",
            title="高度重叠的共同主题",
            snippet="重复公开信号 " * 20,
        )
        for index in range(512)
    ]
    calls: list[tuple[int, int, bool]] = []
    real_cosine_similarity = analysis.cosine_similarity

    def checked_cosine(left, right, *, dense_output=True):
        calls.append((left.shape[0], right.shape[0], dense_output))
        return real_cosine_similarity(left, right, dense_output=dense_output)

    monkeypatch.setattr(analysis, "cosine_similarity", checked_cosine)

    started = monotonic()
    clustered = cluster_records(records)
    elapsed = monotonic() - started

    assert len(clustered) == 1
    assert elapsed < 5.0
    assert calls
    assert max(left_rows for left_rows, _, _ in calls) <= analysis.SIMILARITY_BLOCK_SIZE
    assert all(right_rows == len(records) for _, right_rows, _ in calls)
    assert all(dense_output is False for _, _, dense_output in calls)


def test_clustering_processes_diverse_short_text_with_capped_vector_space(
    sample_record, monkeypatch
) -> None:
    records = [
        replace(
            sample_record,
            record_id=f"diverse-{index}",
            title=f"主题{index:04d}甲乙丙丁戊己庚辛",
            snippet=f"信号{index:04d}壹贰叁肆伍陆柒捌",
        )
        for index in range(512)
    ]
    vectorizer_options: dict[str, object] = {}
    real_vectorizer = analysis.HashingVectorizer

    def checked_vectorizer(*args, **kwargs):
        vectorizer_options.update(kwargs)
        return real_vectorizer(*args, **kwargs)

    monkeypatch.setattr(analysis, "HashingVectorizer", checked_vectorizer)

    started = monotonic()
    clustered = cluster_records(records, threshold=1.1)
    elapsed = monotonic() - started

    assert len(clustered) == len(records)
    assert elapsed < 5.0
    assert vectorizer_options["n_features"] == analysis.MAX_TFIDF_FEATURES


def test_clustering_enforces_documented_unique_record_limit(sample_record) -> None:
    assert analysis.MAX_CLUSTER_RECORDS <= 2_000
    records = [
        replace(sample_record, record_id=f"limit-{index}")
        for index in range(analysis.MAX_CLUSTER_RECORDS + 1)
    ]

    with pytest.raises(ValueError, match="at most .* unique records"):
        cluster_records(records)


def test_clustering_rejects_oversized_text_before_vectorization(
    sample_record, monkeypatch
) -> None:
    records = [
        replace(
            sample_record,
            record_id=f"oversized-{index}",
            title="界" * 1_000,
            snippet="界" * 1_000,
        )
        for index in range(1_000)
    ]

    def unexpected_vectorizer(*args, **kwargs):
        raise AssertionError("vectorizer must not be constructed for oversized input")

    monkeypatch.setattr(analysis, "HashingVectorizer", unexpected_vectorizer)

    with pytest.raises(ValueError, match="text.*characters.*reduce"):
        cluster_records(records)


def test_clustering_rejects_oversized_utf8_bytes_before_vectorization(
    sample_record, monkeypatch
) -> None:
    records = [
        replace(
            sample_record,
            record_id=f"oversized-bytes-{index}",
            title="😀" * 1_000,
            snippet="😀" * 1_000,
        )
        for index in range(300)
    ]

    def unexpected_vectorizer(*args, **kwargs):
        raise AssertionError("vectorizer must not be constructed for oversized input")

    monkeypatch.setattr(analysis, "HashingVectorizer", unexpected_vectorizer)

    with pytest.raises(ValueError, match="text.*UTF-8 bytes.*reduce"):
        cluster_records(records)


def test_clustering_rejects_excessive_sparse_nonzeros_with_actionable_error(
    sample_record, monkeypatch
) -> None:
    class ExcessiveVectors:
        nnz = analysis.MAX_TFIDF_NONZERO + 1

    class ExcessiveVectorizer:
        def transform(self, documents):
            list(documents)
            return ExcessiveVectors()

    monkeypatch.setattr(
        analysis, "HashingVectorizer", lambda *args, **kwargs: ExcessiveVectorizer()
    )

    with pytest.raises(ValueError, match="non-zero.*reduce"):
        cluster_records(
            [sample_record, replace(sample_record, record_id="second-record")]
        )
