from dataclasses import replace
from datetime import date, timedelta

import pytest

import xhs_radar.scoring as scoring
from xhs_radar.scoring import attention_score, confidence_for, score_clusters


AS_OF = date(2026, 7, 18)


def _record(sample_record, record_id: str, *, days_ago: int = 0, **changes):
    observed = AS_OF - timedelta(days=days_ago)
    defaults = {
        "record_id": record_id,
        "observed_at": f"{observed.isoformat()}T08:30:00+08:00",
        "url": f"https://www.xiaohongshu.com/explore/{record_id}",
    }
    return replace(sample_record, **(defaults | changes))


def test_high_confidence_requires_sources_queries_days_and_records() -> None:
    assert confidence_for(sources=2, queries=3, days=3, records=10) == "high"
    assert confidence_for(sources=1, queries=3, days=3, records=10) == "medium"


@pytest.mark.parametrize("invalid", [True, 1.5, -1, float("nan"), float("inf"), "2"])
def test_confidence_rejects_non_integer_or_negative_inputs(invalid) -> None:
    with pytest.raises(ValueError, match="non-negative integers"):
        confidence_for(sources=invalid, queries=3, days=3, records=10)


@pytest.mark.parametrize(
    ("sources", "queries", "days", "records", "expected"),
    [
        (2, 3, 3, 9, "medium"),
        (2, 2, 2, 5, "medium"),
        (2, 2, 1, 5, "low"),
        (2, 1, 2, 5, "low"),
        (2, 2, 2, 4, "low"),
    ],
)
def test_confidence_threshold_boundaries(
    sources, queries, days, records, expected
) -> None:
    assert (
        confidence_for(sources=sources, queries=queries, days=days, records=records)
        == expected
    )


def test_attention_score_uses_fixed_weighted_formula() -> None:
    assert attention_score(
        frequency=1.0,
        growth=0.8,
        query_coverage=0.6,
        rank=0.4,
        source_diversity=0.2,
    ) == 70.0


@pytest.mark.parametrize(
    "invalid", [-0.01, 1.01, float("nan"), float("inf"), True, "0.5", None]
)
def test_attention_score_rejects_unnormalized_components(invalid) -> None:
    with pytest.raises(ValueError, match="normalized to 0..1"):
        attention_score(
            frequency=invalid,
            growth=0.0,
            query_coverage=0.0,
            rank=0.0,
            source_diversity=0.0,
        )


def test_empty_cluster_input_has_no_scores() -> None:
    assert score_clusters([], AS_OF) == []


def test_recent_and_previous_windows_include_both_endpoints(sample_record) -> None:
    records = [
        _record(sample_record, "as-of", days_ago=0),
        _record(sample_record, "recent-start", days_ago=6),
        _record(sample_record, "previous-end", days_ago=7),
        _record(sample_record, "previous-start", days_ago=34),
        _record(sample_record, "too-old", days_ago=35),
        _record(sample_record, "future", days_ago=-1),
    ]

    baseline = score_clusters([records[:4]], AS_OF)
    result = score_clusters([records], AS_OF)[0]

    assert [result] == baseline
    assert result.records_7d == 2
    assert result.previous_weekly_average == 0.5
    assert result.growth_rate == 1.5
    assert result.evidence_urls == tuple(
        sorted(
            record.url
            for record in records
            if record.record_id not in {"too-old", "future"}
        )
    )


def test_growth_formula_clamps_new_and_declining_topics(sample_record) -> None:
    new = [
        _record(
            sample_record,
            f"new-{index}",
            title="New topic",
            days_ago=index % 7,
        )
        for index in range(8)
    ]
    declining = [
        _record(
            sample_record,
            "declining-recent",
            title="Declining topic",
            days_ago=0,
        ),
        *[
            _record(
                sample_record,
                f"declining-old-{index}",
                title="Declining topic",
                days_ago=7 + index,
            )
            for index in range(20)
        ],
    ]

    results = score_clusters([new, declining], AS_OF)

    assert {topic.growth_rate for topic in results} == {-0.8, 5.0}
    new_topic = next(topic for topic in results if topic.previous_weekly_average == 0)
    assert new_topic.growth_rate == 5.0


def test_duplicate_record_ids_do_not_inflate_counts(sample_record) -> None:
    record = _record(sample_record, "duplicate")

    result = score_clusters([[record, record]], AS_OF)[0]

    assert result.records_7d == 1
    assert result.query_coverage == 1
    assert result.source_diversity == 1


@pytest.mark.parametrize("invalid_rank", [True, 0, -1, float("nan"), float("inf"), "1"])
def test_scoring_rejects_invalid_ranks_with_record_context(
    sample_record, invalid_rank
) -> None:
    record = _record(sample_record, "invalid-rank", rank=invalid_rank)

    with pytest.raises(ValueError, match="Invalid rank.*invalid-rank"):
        score_clusters([[record]], AS_OF)


def test_duplicate_ids_across_clusters_count_once_and_conflicts_fail_closed(
    sample_record,
) -> None:
    duplicate = _record(sample_record, "duplicate")
    anchor = _record(sample_record, "anchor", title="Anchor")

    forward = score_clusters([[duplicate, anchor], [duplicate]], AS_OF)
    reverse = score_clusters([[duplicate], [anchor, duplicate]], AS_OF)

    assert forward == reverse
    assert sum(topic.records_7d for topic in forward) == 2
    with pytest.raises(ValueError, match="Conflicting record_id: duplicate"):
        score_clusters(
            [[duplicate], [replace(duplicate, title="conflicting duplicate")]], AS_OF
        )


def test_equal_nonzero_values_normalize_to_equal_full_component_scores(sample_record) -> None:
    first = _record(sample_record, "first", title="Alpha")
    second = _record(sample_record, "second", title="Beta", rank=1)

    results = score_clusters([[first], [second]], AS_OF)

    assert [item.attention_score for item in results] == [95.0, 95.0]
    assert [item.topic_id for item in results] == sorted(item.topic_id for item in results)


def test_one_provider_caps_diversity_component_at_half(sample_record) -> None:
    result = score_clusters([[_record(sample_record, "single-provider")]], AS_OF)[0]

    assert result.source_diversity == 1
    assert result.attention_score == 95.0


def test_source_diversity_is_same_run_normalized_before_provider_cap(
    sample_record,
) -> None:
    one_provider = [
        _record(
            sample_record,
            "one-a",
            title="One provider",
            provider="provider-a",
        ),
        _record(
            sample_record,
            "one-b",
            title="One provider",
            provider="provider-a",
        ),
    ]
    two_providers = [
        _record(
            sample_record,
            "two-a",
            title="Provider diverse",
            provider="provider-a",
        ),
        _record(
            sample_record,
            "two-b",
            title="Provider diverse",
            provider="provider-b",
        ),
    ]

    results = score_clusters([one_provider, two_providers], AS_OF)

    by_label = {topic.label: topic for topic in results}
    assert by_label["One provider"].source_diversity == 2
    assert (
        by_label["One provider"].attention_score
        < by_label["Provider diverse"].attention_score
    )


def test_source_diversity_counts_unique_urls_not_provider_labels(sample_record) -> None:
    same_url = "https://www.xiaohongshu.com/explore/shared-document"
    records = [
        _record(
            sample_record,
            f"same-url-{index}",
            days_ago=index % 3,
            provider=f"provider-{index % 2}",
            query=f"query-{index % 3}",
            url=same_url,
        )
        for index in range(10)
    ]

    result = score_clusters([records], AS_OF)[0]

    assert result.source_diversity == 1
    assert result.confidence == "medium"
    assert result.evidence_urls == (same_url,)


def test_many_urls_from_one_provider_can_be_high_but_provider_factor_is_capped(
    sample_record,
) -> None:
    one_provider = [
        _record(
            sample_record,
            f"one-provider-{index}",
            title="One provider",
            days_ago=index % 3,
            provider="provider-a",
            query=f"query-{index % 3}",
        )
        for index in range(10)
    ]
    multiple_providers = [
        _record(
            sample_record,
            f"multiple-provider-{index}",
            title="Provider diverse",
            days_ago=index % 3,
            provider=f"provider-{index % 2}",
            query=f"query-{index % 3}",
        )
        for index in range(10)
    ]

    results = score_clusters([one_provider, multiple_providers], AS_OF)
    by_label = {topic.label: topic for topic in results}

    assert by_label["One provider"].source_diversity == 10
    assert by_label["One provider"].confidence == "high"
    assert (
        by_label["One provider"].attention_score
        < by_label["Provider diverse"].attention_score
    )


def test_evidence_is_distinct_recent_and_prefers_diverse_content(sample_record) -> None:
    old_duplicates = [
        _record(
            sample_record,
            f"a-old-{index}",
            days_ago=8,
            provider="provider-a",
            content_fingerprint="repeated-content",
        )
        for index in range(5)
    ]
    recent_duplicate = _record(
        sample_record,
        "z-recent-duplicate",
        days_ago=0,
        provider="provider-a",
        content_fingerprint="repeated-content",
    )
    diverse = _record(
        sample_record,
        "y-diverse",
        days_ago=7,
        provider="provider-b",
        content_fingerprint="different-content",
    )

    result = score_clusters([[*old_duplicates, recent_duplicate, diverse]], AS_OF)[0]

    assert len(result.evidence_urls) == 5
    assert len(set(result.evidence_urls)) == len(result.evidence_urls)
    assert recent_duplicate.url in result.evidence_urls
    assert diverse.url in result.evidence_urls


def test_old_only_evidence_is_retained_but_confidence_is_low(sample_record) -> None:
    old = [
        _record(sample_record, f"old-{index}", days_ago=7 + index % 3)
        for index in range(5)
    ]

    result = score_clusters([old], AS_OF)[0]

    assert result.records_7d == 0
    assert result.confidence == "low"
    assert set(result.evidence_urls) == {record.url for record in old}


def test_cluster_without_recent_records_always_has_low_confidence(sample_record) -> None:
    previous = [
        _record(
            sample_record,
            f"previous-{index}",
            days_ago=7 + index,
            provider=f"provider-{index % 2}",
            query=f"query-{index % 3}",
        )
        for index in range(10)
    ]

    result = score_clusters([previous], AS_OF)[0]

    assert result.records_7d == 0
    assert result.growth_rate == -1.0
    assert result.confidence == "low"


def test_result_order_ids_and_tied_label_are_stable(sample_record) -> None:
    alpha = _record(sample_record, "alpha", title="Alpha")
    beta = _record(sample_record, "beta", title="Beta")
    other = _record(sample_record, "other", title="Other")

    forward = score_clusters([[beta, alpha], [other]], AS_OF)
    reverse = score_clusters([[other], [alpha, beta]], AS_OF)

    assert forward == reverse
    assert [item.attention_score for item in forward] == sorted(
        (item.attention_score for item in forward), reverse=True
    )
    combined = next(item for item in forward if len(item.evidence_urls) == 2)
    assert combined.label == "Alpha"
    assert combined.evidence_urls == tuple(sorted((alpha.url, beta.url)))


def test_topic_id_is_stable_when_adjacent_week_gains_and_loses_observations(
    sample_record,
) -> None:
    shared = [
        _record(sample_record, f"shared-{index}", title="AI 变现！", days_ago=index)
        for index in range(3)
    ]
    first_week = [
        _record(sample_record, "aged-out", title="ＡＩ  变现", days_ago=34),
        *shared,
    ]
    second_week = [
        *shared,
        _record(sample_record, "new-member", title="ai 变现", days_ago=0),
    ]

    first = score_clusters([first_week], AS_OF)[0]
    second = score_clusters([second_week], AS_OF)[0]

    assert first.topic_id == second.topic_id


def test_semantic_split_and_merge_have_explicit_deterministic_ids(sample_record) -> None:
    alpha = _record(sample_record, "alpha", title="Alpha topic")
    alpha_more = _record(sample_record, "alpha-more", title="Alpha topic")
    beta = _record(sample_record, "beta", title="Beta topic")

    split = score_clusters([[alpha, alpha_more], [beta]], AS_OF)
    merged = score_clusters([[beta, alpha_more, alpha]], AS_OF)
    split_by_label = {topic.label: topic for topic in split}

    assert merged[0].topic_id == split_by_label["Alpha topic"].topic_id
    assert merged[0].topic_id != split_by_label["Beta topic"].topic_id
    assert score_clusters([[alpha], [alpha_more]], AS_OF) == score_clusters(
        [[alpha_more, alpha]], AS_OF
    )


def test_topic_hash_collisions_are_resolved_deterministically(
    sample_record, monkeypatch
) -> None:
    alpha = _record(sample_record, "alpha-collision", title="Alpha collision")
    beta = _record(sample_record, "beta-collision", title="Beta collision")
    monkeypatch.setattr(scoring, "_topic_digest", lambda semantic_key: "forced")

    forward = score_clusters([[alpha], [beta]], AS_OF)
    reverse = score_clusters([[beta], [alpha]], AS_OF)

    assert forward == reverse
    assert len({topic.topic_id for topic in forward}) == 2
    assert all(topic.topic_id.startswith("forced-") for topic in forward)


def test_same_url_distinct_clusters_have_stable_unique_ids_and_order(sample_record) -> None:
    alpha = _record(sample_record, "alpha-same-url", title="Alpha")
    beta = _record(
        sample_record,
        "beta-same-url",
        title="Completely different",
        snippet="unrelated evidence",
        url=alpha.url,
    )

    forward = score_clusters([[alpha], [beta]], AS_OF)
    reverse = score_clusters([[beta], [alpha]], AS_OF)

    assert forward == reverse
    assert len({topic.topic_id for topic in forward}) == 2


def test_scoring_omits_empty_bounded_clusters_and_uses_shanghai_dates(
    sample_record,
) -> None:
    too_old = _record(sample_record, "too-old-only", days_ago=35)
    future = _record(sample_record, "future-only", days_ago=-1)
    utc_recent_boundary = replace(
        sample_record,
        record_id="utc-recent-boundary",
        observed_at="2026-07-11T16:30:00Z",
        url="https://www.xiaohongshu.com/explore/utc-recent-boundary",
    )

    results = score_clusters([[too_old], [utc_recent_boundary], [future]], AS_OF)

    assert len(results) == 1
    assert results[0].records_7d == 1
    assert results[0].evidence_urls == (utc_recent_boundary.url,)


def test_scoring_rejects_malformed_timestamp_with_record_context(sample_record) -> None:
    malformed = replace(
        sample_record,
        record_id="malformed-time",
        observed_at="2026-07-18garbage",
    )

    with pytest.raises(ValueError, match="Invalid observed_at.*malformed-time"):
        score_clusters([[malformed]], AS_OF)
