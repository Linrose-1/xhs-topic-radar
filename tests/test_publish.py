from dataclasses import replace
from datetime import date

import pytest

from xhs_radar.collect import CollectionSummary
from xhs_radar.ideas import generate_cards
from xhs_radar.models import TopicCard, TopicCluster
from xhs_radar.publish import render_report, write_report


SUMMARY = CollectionSummary(
    queries_run=4,
    records_seen=12,
    records_added=9,
    expired_partitions_removed=2,
)


def _card(index: int, **changes: object) -> TopicCard:
    values: dict[str, object] = {
        "topic_id": f"topic-{index}",
        "idea": f"选题 {index}",
        "audience": "准备转行的宝妈",
        "core_tension": "担心学习后无法获得收入",
        "evidence_summary": "公开搜索注意力增长",
        "angles": ("低门槛实践",),
        "title_variants": ("从哪里开始",),
        "outline": ("问题", "方法", "行动"),
        "conversion_path": "领取清单",
        "risk_flags": ("仅代表公开搜索注意力",),
        "evidence_urls": (f"https://www.xiaohongshu.com/explore/{index}",),
    }
    values.update(changes)
    return TopicCard(**values)  # type: ignore[arg-type]


def _cluster(index: int, **changes: object) -> TopicCluster:
    values: dict[str, object] = {
        "topic_id": f"topic-{index}",
        "label": f"主题 {index}",
        "keywords": (f"主题 {index}",),
        "records_7d": 12,
        "previous_weekly_average": 6.0,
        "growth_rate": 1.0,
        "query_coverage": 3,
        "source_diversity": 2,
        "mean_rank": 2.0,
        "attention_score": 0.8,
        "confidence": "high",
        "evidence_urls": (f"https://www.xiaohongshu.com/explore/{index}",),
    }
    values.update(changes)
    return TopicCluster(**values)  # type: ignore[arg-type]


def _render(
    clusters: list[TopicCluster],
    cards: list[TopicCard],
    warnings: list[str] | None = None,
) -> str:
    return render_report(
        date(2026, 7, 20),
        clusters,
        cards,
        collection_summary=SUMMARY,
        warnings=warnings or [],
    )


def test_report_normalizes_every_external_text_surface_to_one_bounded_line() -> None:
    injection = "正常\n## 注入\r---\u2028~~~\u2029`code` " + "x" * 600
    cluster = _cluster(1, confidence="low", label=injection)
    card = _card(
        1,
        idea=injection,
        audience=injection,
        core_tension=injection,
        evidence_summary=injection,
        conversion_path=injection,
        title_variants=(injection,),
        risk_flags=(injection,),
    )

    text = _render([cluster], [card], warnings=[injection])

    assert "\n## 注入" not in text
    assert "\n---" not in text
    assert "\n~~~" not in text
    assert "\r" not in text
    assert "\u2028" not in text
    assert "\u2029" not in text
    assert "\\#\\# 注入" in text
    assert "\\~\\~\\~" in text
    assert "x" * 501 not in text


def test_report_neutralizes_mentions_and_bare_autolinks_on_every_text_sink() -> None:
    injection = "@octocat @openai/security https://example.com www.example.org"
    cluster = _cluster(1, label=injection)
    low_cluster = _cluster(2, label=injection, confidence="low")
    card = _card(
        1,
        idea=injection,
        audience=injection,
        core_tension=injection,
        evidence_summary=injection,
        conversion_path=injection,
        title_variants=(injection,),
        risk_flags=(injection,),
    )

    text = _render([cluster, low_cluster], [card], warnings=[injection])

    assert "@octocat" not in text
    assert "@openai/security" not in text
    assert "https://example.com" not in text
    assert "www.example.org" not in text
    assert "＠octocat" in text
    assert "＠openai/security" in text
    assert "https：//example\\.com" in text
    assert "www．example\\.org" in text


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "javascript:alert(1)",
        "https://user:secret@www.xiaohongshu.com/explore/secret",
        "https://www.xiaohongshu.com:bad/explore/port",
        "https://localhost/explore/local",
        "https://127.0.0.1/explore/private",
        "https://127.1/explore/private-shorthand",
        "https://www.xiaohongshu.com/explore/" + "x" * 2_100,
    ],
)
def test_report_rejects_untraceable_or_non_public_evidence(unsafe_url: str) -> None:
    cluster = _cluster(1, evidence_urls=(unsafe_url,))
    card = _card(1, idea="不应发布", evidence_urls=(unsafe_url,))

    text = _render([cluster], [card])

    assert "### 不应发布" not in text
    assert unsafe_url not in text
    assert "没有可发布的有效证据" in text


def test_report_keeps_complete_safe_evidence_target_without_truncation() -> None:
    url = "https://www.xiaohongshu.com/explore/证据?source=public&item=(one)"
    text = _render(
        [_cluster(1, evidence_urls=(url,))],
        [_card(1, evidence_urls=(url,))],
    )

    assert (
        "<https://www.xiaohongshu.com/explore/%E8%AF%81%E6%8D%AE"
        "?source=public&item=(one)>"
    ) in text


def test_cards_require_unique_cluster_match_and_show_typed_confidence() -> None:
    duplicate = _cluster(3)
    clusters = [
        _cluster(1, confidence="high"),
        _cluster(2, confidence="medium"),
        duplicate,
        replace(duplicate, label="重复主题"),
    ]
    cards = [_card(index) for index in range(1, 5)]

    text = _render(clusters, cards)

    assert "### 选题 1" in text and "- 置信度：high" in text
    assert "### 选题 2" in text and "- 置信度：medium" in text
    assert "### 选题 3" not in text
    assert "### 选题 4" not in text
    assert "主题关联缺失或不唯一" in text


def test_report_rejects_low_confidence_card_even_when_caller_supplies_it() -> None:
    cluster = _cluster(1, confidence="low")

    text = _render([cluster], [_card(1)])

    priority = text[text.index("## 本周优先测试") : text.index("## 备选选题")]
    backups = text[text.index("## 备选选题") : text.index("## 趋势分类")]
    assert "### 选题 1" not in priority
    assert "### 选题 1" not in backups
    assert "低置信度" in text


def test_report_rejects_card_without_evidence_even_when_caller_supplies_it() -> None:
    cluster = _cluster(1, evidence_urls=())
    card = _card(1, evidence_urls=())

    text = _render([cluster], [card])

    assert "### 选题 1" not in text
    assert "没有可发布的有效证据 URL" in text


def test_report_renders_auditable_collection_summary() -> None:
    text = _render([], [], warnings=["API 配额告警"])

    assert "执行查询：4" in text
    assert "采集记录：12" in text
    assert "新增记录：9" in text
    assert "重复记录：3" in text
    assert "拒绝/无效：未记录" in text
    assert "过期分区：2" in text
    assert "运行告警：1" in text


def test_collection_summary_is_required() -> None:
    with pytest.raises(TypeError):
        render_report(date(2026, 7, 20), [], [], warnings=[])


def test_explicit_missing_collection_run_is_not_silently_fabricated() -> None:
    text = render_report(
        date(2026, 7, 20), [], [], collection_summary=None, warnings=[]
    )

    assert "本次分析未执行采集，采集计数不可用" in text
    assert "采集记录：0" not in text


def test_report_classifies_new_warming_and_cooling_with_boundaries() -> None:
    clusters = [
        _cluster(1, label="首次", previous_weekly_average=0.0, growth_rate=0.0),
        _cluster(2, label="升温", previous_weekly_average=1.0, growth_rate=0.01),
        _cluster(3, label="降温", previous_weekly_average=1.0, growth_rate=-0.01),
        _cluster(4, label="持平", previous_weekly_average=1.0, growth_rate=0.0),
        _cluster(
            5,
            label="无信号",
            records_7d=0,
            previous_weekly_average=0.0,
            growth_rate=0.0,
        ),
    ]

    text = _render(clusters, [])
    trends = text[text.index("## 趋势分类") : text.index("## 观察列表")]

    assert "### 首次出现\n\n- 首次" in trends
    assert "### 延续升温\n\n- 升温" in trends
    assert "### 降温\n\n- 降温" in trends
    assert "### 持平\n\n- 持平" in trends
    assert "无信号" not in trends


@pytest.mark.parametrize(
    ("changes", "card_wording", "report_heading"),
    [
        (
            {"previous_weekly_average": 0.0, "growth_rate": 0.0},
            "首次出现",
            "首次出现",
        ),
        (
            {"previous_weekly_average": 2.0, "growth_rate": 0.1},
            "正在升温",
            "延续升温",
        ),
        (
            {"previous_weekly_average": 2.0, "growth_rate": -0.1},
            "正在降温",
            "降温",
        ),
        (
            {"previous_weekly_average": 2.0, "growth_rate": 0.0},
            "保持平稳",
            "持平",
        ),
    ],
)
def test_card_wording_and_report_trend_category_share_the_same_local_state(
    config, changes, card_wording: str, report_heading: str
) -> None:
    cluster = _cluster(1, **changes)
    card = generate_cards([cluster], config)[0]

    text = _render([cluster], [card])

    assert card_wording in card.core_tension
    assert f"### {report_heading}\n\n- 主题 1" in text


def test_report_enforces_three_priority_and_nine_backup_after_evidence_gate() -> None:
    clusters = [_cluster(index) for index in range(14)]
    cards = [_card(99, evidence_urls=("javascript:alert(1)",))] + [
        _card(index) for index in range(13)
    ]

    text = _render(clusters, cards)
    priority = text[text.index("## 本周优先测试") : text.index("## 备选选题")]
    backups = text[text.index("## 备选选题") : text.index("## 趋势分类")]

    assert priority.count("### 选题 ") == 3
    assert backups.count("### 选题 ") == 9
    assert "### 选题 12" not in text
    assert "### 选题 99" not in text


def test_report_is_idempotent_and_iso_week_archives_remain_distinct(tmp_path) -> None:
    week_53 = render_report(
        date(2027, 1, 1), [], [], collection_summary=SUMMARY, warnings=[]
    )
    week_1 = render_report(
        date(2027, 1, 4), [], [], collection_summary=SUMMARY, warnings=[]
    )

    first = write_report(tmp_path, date(2027, 1, 1), week_53)
    second = write_report(tmp_path, date(2027, 1, 1), week_53)
    assert first == second
    assert first[0].read_text(encoding="utf-8") == week_53
    latest, archived_1 = write_report(tmp_path, date(2027, 1, 4), week_1)

    assert first[1].name == "2026-W53.md"
    assert archived_1.name == "2027-W01.md"
    assert first[1].read_text(encoding="utf-8") == week_53
    assert latest.read_text(encoding="utf-8") == week_1
