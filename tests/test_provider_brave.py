import json
import math
from pathlib import Path

import httpx
import pytest
import respx

from xhs_radar.compliance import CompliancePolicy
from xhs_radar.providers.brave import BraveSearchProvider


@pytest.fixture
def policy() -> CompliancePolicy:
    return CompliancePolicy(("www.xiaohongshu.com",), 180, 500, 90)


def test_brave_provider_maps_only_allowlisted_results(policy: CompliancePolicy) -> None:
    fixture = json.loads(Path("tests/fixtures/brave_search.json").read_text(encoding="utf-8"))
    with respx.mock:
        route = respx.get(BraveSearchProvider.endpoint).mock(
            return_value=httpx.Response(200, json=fixture)
        )
        records = BraveSearchProvider(api_key="test", policy=policy).search(
            "AI变现", 100, "2026-07-18T08:30:00+08:00"
        )

    assert len(records) == 1
    assert records[0].provider == "brave"
    assert records[0].rank == 1
    assert route.calls[0].request.url.params["count"] == "20"
    assert all(call.request.url.host == "api.search.brave.com" for call in route.calls)


def test_provider_retries_twice_then_raises(policy: CompliancePolicy) -> None:
    with respx.mock:
        route = respx.get(BraveSearchProvider.endpoint).mock(
            side_effect=httpx.TimeoutException("timeout")
        )
        with pytest.raises(httpx.TimeoutException):
            BraveSearchProvider("test", policy, sleep=lambda _: None).search(
                "AI变现", 10, "2026-07-18T08:30:00+08:00"
            )

    assert route.call_count == 3


def test_provider_retries_429_then_raises(policy: CompliancePolicy) -> None:
    with respx.mock:
        route = respx.get(BraveSearchProvider.endpoint).mock(
            side_effect=[httpx.Response(429), httpx.Response(429), httpx.Response(429)]
        )
        with pytest.raises(httpx.HTTPStatusError):
            BraveSearchProvider("test", policy, sleep=lambda _: None).search(
                "AI变现", 10, "2026-07-18T08:30:00+08:00"
            )

    assert route.call_count == 3


def test_provider_missing_results_returns_empty(policy: CompliancePolicy) -> None:
    with respx.mock:
        respx.get(BraveSearchProvider.endpoint).mock(return_value=httpx.Response(200, json={}))
        records = BraveSearchProvider("test", policy).search(
            "AI变现", 10, "2026-07-18T08:30:00+08:00"
        )

    assert records == []


@pytest.mark.parametrize("timeout", [True, "1", 0.0, 30.1, math.nan, math.inf])
def test_provider_rejects_invalid_timeout(policy: CompliancePolicy, timeout) -> None:
    with pytest.raises(ValueError, match="timeout"):
        BraveSearchProvider("test", policy, timeout=timeout)


@pytest.mark.parametrize("count", [True, 1.5, "10", None])
def test_provider_rejects_non_integer_count_without_request(
    policy: CompliancePolicy, count
) -> None:
    with respx.mock:
        route = respx.get(BraveSearchProvider.endpoint)
        with pytest.raises(ValueError, match="count"):
            BraveSearchProvider("test", policy).search(
                "AI变现", count, "2026-07-18T08:30:00+08:00"
            )
    assert route.call_count == 0


@pytest.mark.parametrize(("count", "expected"), [(0, "1"), (-100, "1"), (21, "20")])
def test_provider_clamps_integer_count_boundaries(
    policy: CompliancePolicy, count: int, expected: str
) -> None:
    with respx.mock:
        route = respx.get(BraveSearchProvider.endpoint).mock(
            return_value=httpx.Response(200, json={})
        )
        BraveSearchProvider("test", policy).search(
            "AI变现", count, "2026-07-18T08:30:00+08:00"
        )
    assert route.calls[0].request.url.params["count"] == expected


@pytest.mark.parametrize(
    "item",
    [
        {"title": None, "description": "description", "url": "https://www.xiaohongshu.com/explore/1"},
        {"title": "title", "description": None, "url": "https://www.xiaohongshu.com/explore/1"},
        {"title": "title", "description": "description", "url": None},
    ],
)
def test_provider_skips_non_string_result_fields(policy: CompliancePolicy, item) -> None:
    with respx.mock:
        respx.get(BraveSearchProvider.endpoint).mock(
            return_value=httpx.Response(200, json={"web": {"results": [item]}})
        )
        records = BraveSearchProvider("test", policy).search(
            "AI变现", 10, "2026-07-18T08:30:00+08:00"
        )
    assert records == []


def test_provider_bounds_response_bytes_and_result_count(policy: CompliancePolicy) -> None:
    oversized = b'{"padding":"' + b"x" * 1_000_001 + b'"}'
    with respx.mock:
        respx.get(BraveSearchProvider.endpoint).mock(
            return_value=httpx.Response(200, content=oversized)
        )
        with pytest.raises(ValueError, match="response"):
            BraveSearchProvider("test", policy).search(
                "AI变现", 10, "2026-07-18T08:30:00+08:00"
            )

    results = [
        {
            "title": f"title {index}",
            "description": "description",
            "url": f"https://www.xiaohongshu.com/explore/{index}",
        }
        for index in range(30)
    ]
    with respx.mock:
        respx.get(BraveSearchProvider.endpoint).mock(
            return_value=httpx.Response(200, json={"web": {"results": results}})
        )
        records = BraveSearchProvider("test", policy).search(
            "AI变现", 20, "2026-07-18T08:30:00+08:00"
        )
    assert len(records) == 20
