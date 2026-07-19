"""Import manually submitted public links without fetching their pages."""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .compliance import CompliancePolicy, build_record
from .models import SearchRecord


def _iso(value: str) -> str:
    """Validate and normalize an ISO-8601 submission timestamp."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()


def _unique(records: Iterable[SearchRecord]) -> list[SearchRecord]:
    by_url: dict[str, SearchRecord] = {}
    for record in records:
        by_url.setdefault(record.url, record)
    return list(by_url.values())


def _record(
    *,
    policy: CompliancePolicy,
    provider: str,
    keyword: str | None,
    note: str | None,
    url: str | None,
    observed_at: str | None,
) -> SearchRecord | None:
    if not all(isinstance(value, str) for value in (keyword, note, url, observed_at)):
        return None
    try:
        return build_record(
            policy=policy,
            source_type="manual",
            provider=provider,
            query=keyword,
            title=keyword,
            snippet=note,
            url=url,
            rank=None,
            observed_at=_iso(observed_at),
        )
    except (TypeError, ValueError):
        return None


def load_manual_csv(path: Path, policy: CompliancePolicy) -> list[SearchRecord]:
    """Read manual CSV submissions, skipping malformed or non-compliant rows."""
    if not path.exists():
        return []
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            rows = csv.DictReader(handle)
            records = (
                _record(
                    policy=policy,
                    provider="manual_csv",
                    keyword=row.get("keyword"),
                    note=row.get("note", ""),
                    url=row.get("url"),
                    observed_at=row.get("observed_at"),
                )
                for row in rows
                if isinstance(row, dict)
            )
            return _unique(record for record in records if record is not None)
    except (csv.Error, OSError, UnicodeError):
        return []


def _issue_fields(body: object) -> dict[str, str]:
    fields: dict[str, str] = {}
    current: str | None = None
    for line in str(body).splitlines():
        if line.startswith("### "):
            current = line[4:].strip().lower()
        elif current and line.strip() and line.strip() != "_No response_":
            fields[current] = line.strip()
            current = None
    return fields


def _issue_records(issues: object, policy: CompliancePolicy) -> Iterable[SearchRecord]:
    if not isinstance(issues, list):
        return ()
    records: list[SearchRecord] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        fields = _issue_fields(issue.get("body", ""))
        record = _record(
            policy=policy,
            provider="github_issue",
            keyword=fields.get("keyword"),
            note=fields.get("note", ""),
            url=fields.get("url"),
            observed_at=issue.get("createdAt"),
        )
        if record is not None:
            records.append(record)
    return records


def load_issue_export(path: Path, policy: CompliancePolicy) -> list[SearchRecord]:
    """Read `gh issue list` JSON output, skipping malformed or invalid issues."""
    if not path.exists():
        return []
    try:
        issues: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    return _unique(_issue_records(issues, policy))
