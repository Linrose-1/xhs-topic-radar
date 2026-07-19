from dataclasses import dataclass
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlsplit

import yaml

from .models import SearchRecord
from .normalize import digest, normalize_url, shanghai_day


HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _valid_hostname(host: object) -> bool:
    if not isinstance(host, str) or host != host.strip().lower() or len(host) > 253:
        return False
    labels = host.split(".")
    return len(labels) >= 2 and all(HOST_LABEL.fullmatch(label) for label in labels)


@dataclass(frozen=True)
class CompliancePolicy:
    allowed_hosts: tuple[str, ...]
    title_max_chars: int
    snippet_max_chars: int
    retention_days: int
    collection_enabled: bool = True


def load_policy(path: Path) -> CompliancePolicy:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    fields = {
        "allowed_hosts",
        "title_max_chars",
        "snippet_max_chars",
        "retention_days",
        "collection_enabled",
    }
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError("Compliance policy fields are invalid")

    allowed_hosts = data["allowed_hosts"]
    if (
        not isinstance(allowed_hosts, list)
        or not 1 <= len(allowed_hosts) <= 20
        or any(not _valid_hostname(host) for host in allowed_hosts)
        or len(set(allowed_hosts)) != len(allowed_hosts)
    ):
        raise ValueError("allowed_hosts must be a non-empty list of bounded hostnames")

    limits = {
        "title_max_chars": (1, 500),
        "snippet_max_chars": (1, 2000),
        "retention_days": (1, 365),
    }
    for field, (minimum, maximum) in limits.items():
        value = data[field]
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not minimum <= value <= maximum
        ):
            raise ValueError(f"{field} must be between {minimum} and {maximum}")
    if not isinstance(data["collection_enabled"], bool):
        raise ValueError("collection_enabled must be a YAML boolean")

    return CompliancePolicy(
        allowed_hosts=tuple(allowed_hosts),
        title_max_chars=data["title_max_chars"],
        snippet_max_chars=data["snippet_max_chars"],
        retention_days=data["retention_days"],
        collection_enabled=data["collection_enabled"],
    )


def build_record(
    *,
    policy: CompliancePolicy,
    source_type: Literal["search_api", "manual"],
    provider: str,
    query: str,
    title: str,
    snippet: str,
    url: str,
    rank: int | None,
    observed_at: str,
) -> SearchRecord | None:
    """Bound untrusted search result fields and admit only compliant records."""
    if not policy.collection_enabled:
        return None
    try:
        canonical = normalize_url(url)
        day = shanghai_day(observed_at).isoformat()
    except (TypeError, ValueError):
        return None
    if urlsplit(canonical).hostname not in policy.allowed_hosts:
        return None

    if not all(isinstance(value, str) for value in (provider, query, title, snippet)):
        return None
    safe_provider = " ".join(provider.split())[:40]
    safe_title = " ".join(title.split())[: policy.title_max_chars]
    safe_snippet = " ".join(snippet.split())[: policy.snippet_max_chars]
    safe_query = " ".join(query.split())[:200]
    if not safe_provider or not safe_query:
        return None
    fingerprint = digest(f"{safe_title}\n{safe_snippet}")
    return SearchRecord(
        record_id=digest(
            f"{source_type}\n{safe_provider}\n{canonical}\n{day}\n{safe_query}"
        ),
        source_type=source_type,
        provider=safe_provider,
        query=safe_query,
        title=safe_title,
        snippet=safe_snippet,
        url=canonical,
        rank=rank,
        observed_at=observed_at,
        content_fingerprint=fingerprint,
    )
