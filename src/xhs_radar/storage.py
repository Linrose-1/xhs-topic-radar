"""Deterministic, auditable storage for collected public search records."""

from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
from typing import Iterable

from .models import SearchRecord
from .normalize import SHANGHAI, digest, normalize_url, shanghai_day


TOMBSTONE_SCOPE = "raw_and_future_collection"


def append_partition(directory: Path, records: Iterable[SearchRecord]) -> int:
    """Add observations transactionally, retaining the first stored mutable version."""
    incoming = list(records)
    if not incoming:
        return 0
    directory.mkdir(parents=True, exist_ok=True)

    paths, grouped, existing_by_id = _partition_state(directory)
    before_ids = set(existing_by_id)
    incoming_by_id: dict[str, SearchRecord] = {}
    for record in incoming:
        day = _partition_day(record)
        stored = existing_by_id.get(record.record_id)
        if stored is not None:
            _require_same_observation(stored, record)
            continue
        pending = incoming_by_id.get(record.record_id)
        if pending is not None:
            _require_same_observation(pending, record)
            incoming_by_id[record.record_id] = min(
                pending, record, key=_record_sort_value
            )
            continue
        incoming_by_id[record.record_id] = record
        grouped.setdefault(day, {})[record.record_id] = record

    for record_id, record in incoming_by_id.items():
        day = _partition_day(record)
        grouped.setdefault(day, {})[record_id] = record

    desired_paths = paths | {
        directory / f"{day}.jsonl" for day, by_id in grouped.items() if by_id
    }
    changes = _changed_partition_content(desired_paths, grouped)
    _transactional_replace(changes)
    return len(set(incoming_by_id) - before_ids)


def read_file(path: Path) -> list[SearchRecord]:
    """Read one JSONL partition, rejecting malformed or duplicate records."""
    if not path.exists():
        return []

    records: list[SearchRecord] = []
    record_ids: set[str] = set()
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        try:
            raw = json.loads(line)
            _validate_record(raw)
            record = SearchRecord(**raw)
            if record.record_id in record_ids:
                raise ValueError(f"Duplicate record_id: {record.record_id}")
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError(
                f"Malformed JSONL in {path.name} at line {line_number}"
            ) from error
        record_ids.add(record.record_id)
        records.append(record)
    return sorted(records, key=lambda record: record.record_id)


def read_records(directory: Path) -> list[SearchRecord]:
    """Return every record ordered by partition date and record ID."""
    return [
        record
        for path in sorted(directory.glob("*.jsonl"))
        for record in read_file(path)
    ]


def purge_expired(directory: Path, today: date, retention_days: int) -> list[Path]:
    """Keep exactly N Shanghai calendar dates including *today*."""
    if (
        not isinstance(retention_days, int)
        or isinstance(retention_days, bool)
        or retention_days < 1
    ):
        raise ValueError("retention_days must be a positive integer")

    paths, grouped, _ = _partition_state(directory)
    desired_paths = paths | {
        directory / f"{day}.jsonl" for day, by_id in grouped.items() if by_id
    }
    _transactional_replace(_changed_partition_content(desired_paths, grouped))

    cutoff = today - timedelta(days=retention_days - 1)
    removed: list[Path] = []
    for path in sorted(directory.glob("????-??-??.jsonl")):
        try:
            partition_date = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if partition_date < cutoff:
            path.unlink()
            removed.append(path)
    if removed:
        _fsync_directory(directory)
    return removed


def delete_url(
    directory: Path, url: str, *, deleted_at: str | None = None
) -> int:
    """Tombstone a canonical URL and transactionally remove every raw observation."""
    canonical = normalize_url(url)
    audit_time = deleted_at or datetime.now(SHANGHAI).isoformat()
    shanghai_day(audit_time)

    changes: dict[Path, bytes] = {}
    removed = 0
    for path in sorted(directory.glob("*.jsonl")):
        records = read_file(path)
        kept = [record for record in records if record.url != canonical]
        removed += len(records) - len(kept)
        if kept != records:
            changes[path] = _serialize_records(kept)

    tombstone_path = _tombstone_path(directory)
    tombstones = _read_tombstones(tombstone_path)
    url_hash = digest(canonical)
    tombstones.setdefault(
        url_hash,
        {
            "url_hash": url_hash,
            "deleted_at": audit_time,
            "scope": TOMBSTONE_SCOPE,
        },
    )
    changes[tombstone_path] = _serialize_tombstones(tombstones.values())
    _transactional_replace(changes)
    return removed


def is_url_tombstoned(directory: Path, url: str) -> bool:
    canonical = normalize_url(url)
    return digest(canonical) in _read_tombstones(_tombstone_path(directory))


def filter_tombstoned(
    directory: Path, records: Iterable[SearchRecord]
) -> list[SearchRecord]:
    """Remove all observations covered by durable canonical URL tombstones."""
    tombstones = _read_tombstones(_tombstone_path(directory))
    return [record for record in records if digest(record.url) not in tombstones]


def _partition_state(
    directory: Path,
) -> tuple[set[Path], dict[str, dict[str, SearchRecord]], dict[str, SearchRecord]]:
    paths = set(directory.glob("????-??-??.jsonl"))
    grouped: dict[str, dict[str, SearchRecord]] = {}
    by_id: dict[str, SearchRecord] = {}
    for path in sorted(paths):
        for record in read_file(path):
            day = _partition_day(record)
            existing = by_id.get(record.record_id)
            if existing is not None:
                _require_same_observation(existing, record)
                continue
            by_id[record.record_id] = record
            grouped.setdefault(day, {})[record.record_id] = record
    return paths, grouped, by_id


def _changed_partition_content(
    paths: set[Path], grouped: dict[str, dict[str, SearchRecord]]
) -> dict[Path, bytes]:
    changes: dict[Path, bytes] = {}
    for path in sorted(paths):
        desired = _serialize_records(grouped.get(path.stem, {}).values())
        if not path.exists() or path.read_bytes() != desired:
            changes[path] = desired
    return changes


def _partition_day(record: SearchRecord) -> str:
    try:
        return shanghai_day(record.observed_at).isoformat()
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"observed_at must be a timezone-aware ISO timestamp: {record.observed_at!r}"
        ) from error


def _observation_key(record: SearchRecord) -> tuple[str, str, str, str, str]:
    return (
        record.source_type,
        " ".join(record.provider.split()),
        normalize_url(record.url),
        _partition_day(record),
        " ".join(record.query.split()),
    )


def _require_same_observation(first: SearchRecord, second: SearchRecord) -> None:
    if _observation_key(first) != _observation_key(second):
        raise ValueError(f"Conflicting record_id: {second.record_id}")


def _record_sort_value(record: SearchRecord) -> str:
    return json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True)


def _validate_record(raw: object) -> None:
    if not isinstance(raw, dict):
        raise ValueError("record must be a JSON object")

    fields = {
        "record_id",
        "source_type",
        "provider",
        "query",
        "title",
        "snippet",
        "url",
        "rank",
        "observed_at",
        "content_fingerprint",
    }
    if set(raw) != fields:
        raise ValueError("record fields do not match SearchRecord")

    string_fields = fields - {"rank", "source_type"}
    if any(not isinstance(raw[field], str) for field in string_fields):
        raise ValueError("record string field has an invalid type")

    source_type = raw["source_type"]
    if source_type not in {"search_api", "manual"}:
        raise ValueError("source_type is invalid")

    rank = raw["rank"]
    if source_type == "manual":
        if rank is not None:
            raise ValueError("manual records must not have a rank")
    elif not isinstance(rank, int) or isinstance(rank, bool) or rank < 1:
        raise ValueError("search_api records require a positive integer rank")

    shanghai_day(raw["observed_at"])
    if normalize_url(raw["url"]) != raw["url"]:
        raise ValueError("record URL must be canonical")
    if (
        not raw["provider"]
        or len(raw["provider"]) > 40
        or " ".join(raw["provider"].split()) != raw["provider"]
    ):
        raise ValueError("provider is invalid")


def _serialize_records(records: Iterable[SearchRecord]) -> bytes:
    return "".join(
        json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True) + "\n"
        for record in sorted(records, key=lambda item: item.record_id)
    ).encode("utf-8")


def _tombstone_path(directory: Path) -> Path:
    return directory.parent / "deletions" / "url-tombstones.jsonl"


def _read_tombstones(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    tombstones: dict[str, dict[str, str]] = {}
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        try:
            row = json.loads(line)
            if (
                not isinstance(row, dict)
                or set(row) != {"url_hash", "deleted_at", "scope"}
                or not isinstance(row["url_hash"], str)
                or len(row["url_hash"]) != 64
                or not isinstance(row["deleted_at"], str)
                or row["scope"] != TOMBSTONE_SCOPE
            ):
                raise ValueError("invalid tombstone")
            shanghai_day(row["deleted_at"])
            if row["url_hash"] in tombstones:
                raise ValueError("duplicate tombstone")
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            raise ValueError(
                f"Malformed tombstone ledger at line {line_number}"
            ) from error
        tombstones[row["url_hash"]] = row
    return tombstones


def _serialize_tombstones(rows: Iterable[dict[str, str]]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        for row in sorted(rows, key=lambda item: item["url_hash"])
    ).encode("utf-8")


def _prepare_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _transactional_replace(changes: dict[Path, bytes]) -> None:
    """Prepare+fsync all files, then replace with verified in-process rollback."""
    if not changes:
        return
    prepared: dict[Path, Path] = {}
    backups: dict[Path, Path | None] = {}
    committed: list[Path] = []
    try:
        for path, content in changes.items():
            prepared[path] = _prepare_bytes(path, content)
            backups[path] = _prepare_bytes(path, path.read_bytes()) if path.exists() else None
        for path in changes:
            os.replace(prepared[path], path)
            committed.append(path)
        for parent in {path.parent for path in changes}:
            _fsync_directory(parent)
    except BaseException as error:
        try:
            for path in reversed(committed):
                backup = backups[path]
                if backup is None:
                    path.unlink(missing_ok=True)
                else:
                    os.replace(backup, path)
            for parent in {path.parent for path in committed}:
                _fsync_directory(parent)
        except BaseException as rollback_error:
            raise RuntimeError("Storage transaction requires explicit recovery") from rollback_error
        raise error
    finally:
        for temporary in (*prepared.values(), *(item for item in backups.values() if item)):
            temporary.unlink(missing_ok=True)


def _fsync_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
