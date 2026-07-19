import time
from collections.abc import Callable
import math
from typing import Any

import httpx

from xhs_radar.compliance import CompliancePolicy, build_record
from xhs_radar.models import SearchRecord
from xhs_radar.normalize import shanghai_day


class BraveSearchProvider:
    """Retrieve public web-search observations from the Brave Search API."""

    endpoint = "https://api.search.brave.com/res/v1/web/search"
    max_count = 20
    max_attempts = 3
    max_response_bytes = 1_000_000

    def __init__(
        self,
        api_key: str,
        policy: CompliancePolicy,
        timeout: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not math.isfinite(timeout)
            or not 0.1 <= timeout <= 30.0
        ):
            raise ValueError("timeout must be finite and between 0.1 and 30 seconds")
        if not isinstance(api_key, str) or not api_key:
            raise ValueError("api_key must be a non-empty string")
        self.api_key = api_key
        self.policy = policy
        self.timeout = float(timeout)
        self.sleep = sleep

    def search(self, query: str, count: int, observed_at: str) -> list[SearchRecord]:
        if not isinstance(count, int) or isinstance(count, bool):
            raise ValueError("count must be an integer")
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        safe_query = " ".join(query.split())
        if not 1 <= len(safe_query) <= 500:
            raise ValueError("query must contain between 1 and 500 characters")
        shanghai_day(observed_at)
        response = self._request(safe_query, count)
        if len(response.content) > self.max_response_bytes:
            raise ValueError("response exceeds byte limit")
        payload: Any = response.json()
        if not isinstance(payload, dict):
            return []
        web = payload.get("web")
        if not isinstance(web, dict):
            return []
        results = web.get("results")
        if not isinstance(results, list):
            return []

        records: list[SearchRecord] = []
        for rank, item in enumerate(results[: self.max_count], start=1):
            if not isinstance(item, dict):
                continue
            title = item.get("title")
            description = item.get("description")
            url = item.get("url")
            if not all(
                isinstance(value, str) for value in (title, description, url)
            ):
                continue
            record = build_record(
                policy=self.policy,
                source_type="search_api",
                provider="brave",
                query=safe_query,
                title=title,
                snippet=description,
                url=url,
                rank=rank,
                observed_at=observed_at,
            )
            if record is not None:
                records.append(record)
        return records

    def _request(self, query: str, count: int) -> httpx.Response:
        for attempt in range(self.max_attempts):
            try:
                with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                    with client.stream(
                        "GET",
                        self.endpoint,
                        params={
                            "q": query,
                            "count": min(max(count, 1), self.max_count),
                            "search_lang": "zh-hans",
                        },
                        headers={
                            "Accept": "application/json",
                            "X-Subscription-Token": self.api_key,
                        },
                    ) as response:
                        response.raise_for_status()
                        declared = response.headers.get("content-length")
                        if declared is not None:
                            try:
                                if int(declared) > self.max_response_bytes:
                                    raise ValueError("response exceeds byte limit")
                            except ValueError as error:
                                if str(error) == "response exceeds byte limit":
                                    raise
                        content = bytearray()
                        for chunk in response.iter_bytes():
                            content.extend(chunk)
                            if len(content) > self.max_response_bytes:
                                raise ValueError("response exceeds byte limit")
                        return httpx.Response(
                            response.status_code,
                            headers=response.headers,
                            content=bytes(content),
                            request=response.request,
                        )
            except (httpx.TimeoutException, httpx.HTTPStatusError):
                if attempt == self.max_attempts - 1:
                    raise
                self.sleep(2**attempt)
        raise RuntimeError("unreachable")
