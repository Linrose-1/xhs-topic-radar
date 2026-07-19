"""Render and persist traceable, bounded weekly Markdown reports."""

from __future__ import annotations

import ipaddress
import os
import re
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

from .collect import CollectionSummary
from .models import TopicCard, TopicCluster

_MAX_TEXT_CHARS = 500
_MAX_URL_CHARS = 2_048
_MAX_TITLES = 5
_MAX_EVIDENCE_URLS = 10
_MAX_RISK_FLAGS = 10
_MAX_SECTION_ITEMS = 20
_MARKDOWN_PUNCTUATION = "\\`*_{}[]<>()#+-.!|~"
_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NON_PUBLIC_SUFFIXES = (
    ".example",
    ".internal",
    ".invalid",
    ".local",
    ".localdomain",
    ".localhost",
    ".onion",
    ".test",
)


def escape_markdown(value: str) -> str:
    """Return one bounded line that cannot introduce Markdown structure."""
    bounded = " ".join(value.split())[:_MAX_TEXT_CHARS]
    bounded = bounded.replace("@", "＠")
    bounded = re.sub(
        r"\bhttps?://",
        lambda match: match.group(0).replace(":", "："),
        bounded,
        flags=re.IGNORECASE,
    )
    bounded = re.sub(
        r"\bwww\.",
        lambda match: match.group(0)[:-1] + "．",
        bounded,
        flags=re.IGNORECASE,
    )
    return "".join(
        f"\\{char}" if char in _MARKDOWN_PUNCTUATION else char for char in bounded
    )


def _is_public_host(hostname: str) -> bool:
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        host = hostname.rstrip(".").lower()
        if not host.isascii() or "." not in host or len(host) > 253:
            return False
        if host == "localhost" or host.endswith(_NON_PUBLIC_SUFFIXES):
            return False
        labels = host.split(".")
        return (
            any(character.isalpha() for character in labels[-1])
            and all(_DOMAIN_LABEL.fullmatch(label) for label in labels)
        )
    return address.is_global


def _safe_evidence_url(value: str) -> str | None:
    """Return a safe encoding of an unchanged public HTTP(S) URL."""
    if (
        not value
        or len(value) > _MAX_URL_CHARS
        or value != value.strip()
        or any(char.isspace() or ord(char) < 32 for char in value)
    ):
        return None

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
        username = parsed.username
        password = parsed.password
    except (TypeError, ValueError):
        return None

    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not hostname
        or username is not None
        or password is not None
        or port is not None and not 1 <= port <= 65_535
        or not _is_public_host(hostname)
    ):
        return None

    return quote(value, safe=":/?#[]@!$&'()*+,;=%-._~")


def _safe_common_evidence(
    card: TopicCard, cluster: TopicCluster
) -> tuple[str, ...]:
    cluster_urls = set(cluster.evidence_urls)
    safe_urls: list[str] = []
    for url in card.evidence_urls[:_MAX_EVIDENCE_URLS]:
        if url not in cluster_urls:
            continue
        safe_url = _safe_evidence_url(url)
        if safe_url is not None and safe_url not in safe_urls:
            safe_urls.append(safe_url)
    return tuple(safe_urls)


def _evidence(urls: tuple[str, ...]) -> str:
    return "\n".join(f"  {index}. <{url}>" for index, url in enumerate(urls, 1))


def _card(card: TopicCard, cluster: TopicCluster, evidence_urls: tuple[str, ...]) -> str:
    titles = "\n".join(
        f"  - {escape_markdown(title)}" for title in card.title_variants[:_MAX_TITLES]
    ) or "  - 无。"
    risks = "；".join(card.risk_flags[:_MAX_RISK_FLAGS])
    return (
        f"### {escape_markdown(card.idea)}\n\n"
        f"- 受众：{escape_markdown(card.audience)}\n"
        f"- 核心矛盾：{escape_markdown(card.core_tension)}\n"
        f"- 证据摘要：{escape_markdown(card.evidence_summary)}\n"
        f"- 置信度：{cluster.confidence}\n"
        f"- 转化承接：{escape_markdown(card.conversion_path)}\n"
        f"- 标题建议：\n{titles}\n"
        f"- 证据：\n{_evidence(evidence_urls)}\n"
        f"- 风险：{escape_markdown(risks)}\n"
    )


def _bounded_bullets(values: list[str], empty: str = "无。") -> str:
    shown = values[:_MAX_SECTION_ITEMS]
    lines = [f"- {escape_markdown(value)}" for value in shown]
    omitted = len(values) - len(shown)
    if omitted:
        lines.append(f"- 另有 {omitted} 项已省略。")
    return "\n".join(lines) or empty


def _trend_section(title: str, clusters: list[TopicCluster]) -> str:
    return f"### {title}\n\n" + _bounded_bullets([item.label for item in clusters])


def render_report(
    as_of: date,
    clusters: list[TopicCluster],
    cards: list[TopicCard],
    collection_summary: CollectionSummary | None,
    warnings: list[str],
) -> str:
    """Render a deterministic report with evidence-gated, typed topic cards."""
    if collection_summary is not None and not isinstance(
        collection_summary, CollectionSummary
    ):
        raise TypeError("collection_summary must be a CollectionSummary or None")

    clusters_by_id: defaultdict[str, list[TopicCluster]] = defaultdict(list)
    for cluster in clusters:
        clusters_by_id[cluster.topic_id].append(cluster)

    qualified: list[tuple[TopicCard, TopicCluster, tuple[str, ...]]] = []
    publish_warnings: list[str] = []
    for card in cards:
        matches = clusters_by_id[card.topic_id]
        if len(matches) != 1:
            publish_warnings.append(
                f"选题 {card.topic_id} 已丢弃：主题关联缺失或不唯一。"
            )
            continue
        cluster = matches[0]
        if cluster.confidence == "low":
            publish_warnings.append(
                f"选题 {card.topic_id} 已丢弃：低置信度主题不可发布。"
            )
            continue
        evidence_urls = _safe_common_evidence(card, cluster)
        if not evidence_urls:
            publish_warnings.append(
                f"选题 {card.topic_id} 已丢弃：没有可发布的有效证据 URL。"
            )
            continue
        qualified.append((card, cluster, evidence_urls))

    priority, remaining = qualified[:3], qualified[3:12]
    first_seen = [
        item
        for item in clusters
        if item.previous_weekly_average == 0 and item.records_7d > 0
    ]
    warming = [
        item
        for item in clusters
        if item.previous_weekly_average > 0 and item.growth_rate > 0
    ]
    cooling = [
        item
        for item in clusters
        if item.previous_weekly_average > 0 and item.growth_rate < 0
    ]
    flat = [
        item
        for item in clusters
        if item.previous_weekly_average > 0 and item.growth_rate == 0
    ]
    watch = [cluster for cluster in clusters if cluster.confidence == "low"]
    all_warnings = [*warnings, *publish_warnings]
    rendered_cards = Counter(cluster.confidence for _, cluster, _ in qualified)
    if collection_summary is None:
        collection = (
            "- 本次分析未执行采集，采集计数不可用。\n"
            f"- 运行告警：{len(all_warnings)}"
        )
    else:
        duplicates = max(
            collection_summary.records_seen - collection_summary.records_added, 0
        )
        collection = (
            f"- 执行查询：{collection_summary.queries_run}\n"
            f"- 采集记录：{collection_summary.records_seen}\n"
            f"- 新增记录：{collection_summary.records_added}\n"
            f"- 重复记录：{duplicates}\n"
            "- 拒绝/无效：未记录（CollectionSummary 不提供该字段）\n"
            f"- 过期分区：{collection_summary.expired_partitions_removed}\n"
            f"- 运行告警：{len(all_warnings)}"
        )
    sections = [
        f"# 小红书公开信号选题周报 · {as_of.isoformat()}",
        "\n> 本报告衡量公开关注度（公开搜索信号），不代表小红书站内真实热度或爆款概率。",
        (
            f"\n## 摘要\n\n共识别 {len(clusters)} 个主题，收到 {len(cards)} 张候选卡，"
            f"{len(qualified)} 张通过证据门槛"
            f"（high {rendered_cards['high']} / medium {rendered_cards['medium']} / "
            f"low {rendered_cards['low']}）。"
        ),
        f"\n## 采集与运行摘要\n\n{collection}",
        "\n## 本周优先测试\n\n"
        + (
            "\n".join(_card(*item) for item in priority)
            or "数据不足：没有可发布的有效证据选题。"
        ),
        "\n## 备选选题\n\n"
        + ("\n".join(_card(*item) for item in remaining) or "本周无额外备选。"),
        "\n## 趋势分类\n\n"
        + "\n\n".join(
            (
                _trend_section("首次出现", first_seen),
                _trend_section("延续升温", warming),
                _trend_section("降温", cooling),
                _trend_section("持平", flat),
            )
        ),
        "\n## 观察列表\n\n"
        + _bounded_bullets(
            [f"{item.label}（低置信度）" for item in watch]
        ),
        "\n## 数据缺口与告警\n\n" + _bounded_bullets(all_warnings, "无运行告警。"),
        "\n## 合规提示\n\n只使用正式搜索 API、人工提交公开链接和明确授权数据；不自动访问笔记详情页。",
    ]
    return "\n".join(sections).rstrip() + "\n"


def _atomic_write(path: Path, text: str) -> None:
    """Replace a report only after its complete UTF-8 content reaches disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_report(root: Path, as_of: date, text: str) -> tuple[Path, Path]:
    """Atomically update ``latest`` and archive the content by ISO week."""
    year, week, _ = as_of.isocalendar()
    latest = root / "reports" / "latest.md"
    weekly = root / "reports" / "weekly" / f"{year}-W{week:02d}.md"
    _atomic_write(latest, text)
    _atomic_write(weekly, text)
    return latest, weekly
