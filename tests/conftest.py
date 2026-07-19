from pathlib import Path
import socket

import pytest

from xhs_radar.config import load_config
from xhs_radar.models import RadarConfig, SearchRecord, TopicCard, TopicCluster


@pytest.fixture(autouse=True)
def disable_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail every real IPv4/IPv6 connection while leaving local Unix sockets usable."""

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def blocked_connect(client: socket.socket, address: object) -> object:
        if client.family in {socket.AF_INET, socket.AF_INET6}:
            raise RuntimeError("network access is disabled during tests")
        return original_connect(client, address)

    def blocked_connect_ex(client: socket.socket, address: object) -> int:
        if client.family in {socket.AF_INET, socket.AF_INET6}:
            raise RuntimeError("network access is disabled during tests")
        return original_connect_ex(client, address)

    def blocked_create_connection(*args: object, **kwargs: object) -> socket.socket:
        raise RuntimeError("network access is disabled during tests")

    def blocked_getaddrinfo(*args: object, **kwargs: object) -> list[object]:
        raise RuntimeError("network access is disabled during tests")

    monkeypatch.setattr(socket.socket, "connect", blocked_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked_connect_ex)
    monkeypatch.setattr(socket, "create_connection", blocked_create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", blocked_getaddrinfo)


@pytest.fixture
def project_root(tmp_path: Path) -> Path:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "keywords.yml").write_text(
        "topics: [AI变现, 美业培训]\nexclude_terms: [招聘]\nmax_queries_per_day: 20\n",
        encoding="utf-8",
    )
    (config_dir / "audience.yml").write_text(
        "audiences: [准备转行的宝妈]\nconversion_paths: [领取清单]\n",
        encoding="utf-8",
    )
    (config_dir / "compliance.yml").write_text(
        "allowed_hosts: [www.xiaohongshu.com]\ntitle_max_chars: 180\n"
        "snippet_max_chars: 500\nretention_days: 90\ncollection_enabled: true\n",
        encoding="utf-8",
    )
    for directory in ("data/raw", "data/processed", "reports/weekly"):
        (tmp_path / directory).mkdir(parents=True)
    return tmp_path


@pytest.fixture
def config(project_root: Path) -> RadarConfig:
    return load_config(project_root)


@pytest.fixture
def sample_record() -> SearchRecord:
    return SearchRecord(
        record_id="record-1",
        source_type="search_api",
        provider="fixture",
        query="AI变现",
        title="AI变现经验",
        snippet="公开搜索结果摘要",
        url="https://www.xiaohongshu.com/explore/example",
        rank=1,
        observed_at="2026-07-18T08:30:00+08:00",
        content_fingerprint="fingerprint-1",
    )


@pytest.fixture
def sample_cluster() -> TopicCluster:
    return TopicCluster(
        topic_id="ai-monetization",
        label="AI变现",
        keywords=("AI变现",),
        records_7d=12,
        previous_weekly_average=6.0,
        growth_rate=1.0,
        query_coverage=3,
        source_diversity=2,
        mean_rank=2.0,
        attention_score=0.8,
        confidence="high",
        evidence_urls=("https://www.xiaohongshu.com/explore/example",),
    )


@pytest.fixture
def sample_card() -> TopicCard:
    return TopicCard(
        topic_id="ai-monetization",
        idea="AI变现入门内容",
        audience="准备转行的宝妈",
        core_tension="担心学习后无法获得收入",
        evidence_summary="公开搜索注意力增长",
        angles=("低门槛实践",),
        title_variants=("AI变现从哪里开始",),
        outline=("问题", "方法", "行动"),
        conversion_path="领取选校问题清单",
        risk_flags=("仅代表公开搜索注意力",),
        evidence_urls=("https://www.xiaohongshu.com/explore/example",),
    )
