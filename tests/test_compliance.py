from pathlib import Path

import pytest

from xhs_radar.compliance import CompliancePolicy, build_record, load_policy
from xhs_radar.normalize import normalize_url


POLICY = CompliancePolicy(
    allowed_hosts=("www.xiaohongshu.com",),
    title_max_chars=180,
    snippet_max_chars=500,
    retention_days=90,
)


def _build_record(**overrides: object):
    values: dict[str, object] = {
        "policy": POLICY,
        "source_type": "search_api",
        "provider": "fixture",
        "query": "AI变现",
        "title": "title",
        "snippet": "snippet",
        "url": "https://www.xiaohongshu.com/explore/abc",
        "rank": 1,
        "observed_at": "2026-07-18T08:30:00+08:00",
    }
    values.update(overrides)
    return build_record(**values)  # type: ignore[arg-type]


def test_normalize_url_removes_query_fragment_and_default_port() -> None:
    url = "https://www.xiaohongshu.com:443/explore/abc/?utm_source=x&xsec_token=secret#part"
    assert normalize_url(url) == "https://www.xiaohongshu.com/explore/abc"


@pytest.mark.parametrize(
    "url",
    [
        "http://www.xiaohongshu.com/explore/abc",
        "https://",
        "/explore/abc",
        "javascript:alert(1)",
    ],
)
def test_normalize_url_rejects_non_absolute_https_urls(url: str) -> None:
    with pytest.raises(ValueError, match="Only absolute HTTPS URLs are accepted"):
        normalize_url(url)


def test_normalize_url_rejects_credentials_and_non_default_ports() -> None:
    for url in (
        "https://token@www.xiaohongshu.com/explore/abc",
        "https://www.xiaohongshu.com:8443/explore/abc",
    ):
        with pytest.raises(ValueError, match="Only absolute HTTPS URLs are accepted"):
            normalize_url(url)


def test_normalize_url_rejects_malformed_port_without_leaking_parser_details() -> None:
    with pytest.raises(ValueError, match="Only absolute HTTPS URLs are accepted"):
        normalize_url("https://www.xiaohongshu.com:not-a-port/explore/abc")


def test_normalize_url_rejects_malformed_ipv6_without_leaking_parser_details() -> None:
    with pytest.raises(ValueError, match="^Only absolute HTTPS URLs are accepted$"):
        normalize_url("https://[::1")


def test_build_record_rejects_non_allowlisted_domain() -> None:
    assert _build_record(url="https://example.com/post") is None


def test_build_record_rejects_lookalike_allowlist_domain() -> None:
    assert _build_record(url="https://www.xiaohongshu.com.evil.example/post") is None


def test_build_record_rejects_when_collection_is_disabled() -> None:
    disabled_policy = CompliancePolicy(
        allowed_hosts=POLICY.allowed_hosts,
        title_max_chars=POLICY.title_max_chars,
        snippet_max_chars=POLICY.snippet_max_chars,
        retention_days=POLICY.retention_days,
        collection_enabled=False,
    )
    assert _build_record(policy=disabled_policy) is None


def test_build_record_canonicalizes_and_bounds_untrusted_text() -> None:
    record = _build_record(
        provider="p" * 41,
        query="  q\n" + "x" * 250 + "  ",
        title="  first\nsecond  " + "t" * 200,
        snippet="  one\ttwo  " + "s" * 600,
        url=" https://WWW.XIAOHONGSHU.COM/explore/abc/?private=value#fragment ",
    )

    assert record is not None
    assert record.url == "https://www.xiaohongshu.com/explore/abc"
    assert record.provider == "p" * 40
    assert record.query == ("q " + "x" * 250)[:200]
    assert record.title == ("first second " + "t" * 200)[:180]
    assert record.snippet == ("one two " + "s" * 600)[:500]
    assert len(record.record_id) == 64
    assert len(record.content_fingerprint) == 64


def test_build_record_normalizes_provider_controls_and_whitespace() -> None:
    record = _build_record(provider="  brave\n\t preview  ")

    assert record is not None
    assert record.provider == "brave preview"


def test_build_record_uses_canonical_url_for_stable_record_identity() -> None:
    first = _build_record(url="https://www.xiaohongshu.com/explore/abc?utm_source=one")
    second = _build_record(url="https://WWW.XIAOHONGSHU.COM/explore/abc/#another")

    assert first is not None
    assert second is not None
    assert first.record_id == second.record_id


def test_record_identity_uses_shanghai_day_and_distinguishes_source_provider() -> None:
    utc = _build_record(observed_at="2026-07-18T16:30:00Z")
    shanghai = _build_record(observed_at="2026-07-19T00:30:00+08:00")
    changed = _build_record(
        observed_at="2026-07-19T22:00:00+08:00",
        title="changed title",
        snippet="changed snippet",
        rank=7,
    )
    other_provider = _build_record(provider="another")
    manual = _build_record(source_type="manual", rank=None)

    assert utc is not None and shanghai is not None and changed is not None
    assert utc.record_id == shanghai.record_id == changed.record_id
    assert other_provider is not None and other_provider.record_id != utc.record_id
    assert manual is not None and manual.record_id != utc.record_id


@pytest.mark.parametrize(
    "observed_at",
    ["2026-07-18", "2026-07-18T08:00:00", "not-a-time", ""],
)
def test_build_record_rejects_timestamp_without_valid_offset(observed_at: str) -> None:
    assert _build_record(observed_at=observed_at) is None


def test_load_policy_reads_configured_values(tmp_path: Path) -> None:
    policy_path = tmp_path / "compliance.yml"
    policy_path.write_text(
        "allowed_hosts:\n  - www.xiaohongshu.com\n"
        "title_max_chars: 12\n"
        "snippet_max_chars: 34\n"
        "retention_days: 56\n"
        "collection_enabled: false\n",
        encoding="utf-8",
    )

    assert load_policy(policy_path) == CompliancePolicy(
        allowed_hosts=("www.xiaohongshu.com",),
        title_max_chars=12,
        snippet_max_chars=34,
        retention_days=56,
        collection_enabled=False,
    )


@pytest.mark.parametrize("yaml_value", ["'false'", "'true'", "null", "0", "1"])
def test_load_policy_rejects_non_boolean_collection_switch(
    tmp_path: Path, yaml_value: str
) -> None:
    policy_path = tmp_path / "compliance.yml"
    policy_path.write_text(
        "allowed_hosts: [www.xiaohongshu.com]\n"
        "title_max_chars: 180\n"
        "snippet_max_chars: 500\n"
        "retention_days: 90\n"
        f"collection_enabled: {yaml_value}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="collection_enabled"):
        load_policy(policy_path)


@pytest.mark.parametrize(
    ("field", "yaml_value"),
    [
        ("allowed_hosts", "www.xiaohongshu.com"),
        ("allowed_hosts", "[]"),
        ("allowed_hosts", "[www.xiaohongshu.com, 7]"),
        ("allowed_hosts", "[https://www.xiaohongshu.com]"),
        ("allowed_hosts", "[www.xiaohongshu.com/path]"),
        ("allowed_hosts", "[-bad.example]"),
        ("allowed_hosts", "[bad..example]"),
        ("title_max_chars", "true"),
        ("title_max_chars", "0"),
        ("title_max_chars", "501"),
        ("snippet_max_chars", "false"),
        ("snippet_max_chars", "0"),
        ("snippet_max_chars", "2001"),
        ("retention_days", "true"),
        ("retention_days", "0"),
        ("retention_days", "366"),
    ],
)
def test_load_policy_rejects_invalid_schema_values(
    tmp_path: Path, field: str, yaml_value: str
) -> None:
    values = {
        "allowed_hosts": "[www.xiaohongshu.com]",
        "title_max_chars": "180",
        "snippet_max_chars": "500",
        "retention_days": "90",
        "collection_enabled": "true",
    }
    values[field] = yaml_value
    policy_path = tmp_path / "compliance.yml"
    policy_path.write_text(
        "".join(f"{key}: {value}\n" for key, value in values.items()),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=field):
        load_policy(policy_path)
