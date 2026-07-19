from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path

import pytest

import xhs_radar.storage as storage
from xhs_radar.storage import (
    append_partition,
    delete_url,
    purge_expired,
    read_file,
    read_records,
)


def test_append_partition_is_idempotent(tmp_path: Path, sample_record) -> None:
    assert append_partition(tmp_path, [sample_record]) == 1
    assert append_partition(tmp_path, [sample_record]) == 0

    assert read_records(tmp_path) == [sample_record]


def test_append_partition_rejects_conflicting_ids_within_batch_without_output(
    tmp_path: Path, sample_record
) -> None:
    first = replace(sample_record, title="first version")
    conflicting = replace(sample_record, provider="forged-provider")

    with pytest.raises(ValueError, match="Conflicting record_id: record-1"):
        append_partition(tmp_path, [first, conflicting])

    assert list(tmp_path.glob("*.jsonl")) == []


def test_append_partition_rejects_conflicting_existing_id_without_partial_output(
    tmp_path: Path, sample_record
) -> None:
    append_partition(tmp_path, [sample_record])
    original = (tmp_path / "2026-07-18.jsonl").read_text(encoding="utf-8")
    earlier_new_record = replace(
        sample_record, record_id="new-record", observed_at="2026-07-17T08:30:00+08:00"
    )
    conflicting = replace(sample_record, provider="forged-provider")

    with pytest.raises(ValueError, match="Conflicting record_id: record-1"):
        append_partition(tmp_path, [earlier_new_record, conflicting])

    assert not (tmp_path / "2026-07-17.jsonl").exists()
    assert (tmp_path / "2026-07-18.jsonl").read_text(encoding="utf-8") == original


def test_append_partition_writes_sorted_auditable_jsonl(tmp_path: Path, sample_record) -> None:
    later = replace(sample_record, record_id="z-record")
    earlier = replace(sample_record, record_id="a-record")

    append_partition(tmp_path, [later, earlier])

    lines = (tmp_path / "2026-07-18.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["record_id"] for line in lines] == ["a-record", "z-record"]
    assert lines == [json.dumps(item.to_dict(), ensure_ascii=False, sort_keys=True) for item in [earlier, later]]


def test_read_records_sorts_records_in_each_partition(tmp_path: Path, sample_record) -> None:
    later = replace(sample_record, record_id="z-record")
    earlier = replace(sample_record, record_id="a-record")
    path = tmp_path / "2026-07-18.jsonl"
    path.write_text(
        "".join(json.dumps(item.to_dict()) + "\n" for item in [later, earlier]), encoding="utf-8"
    )

    assert [item.record_id for item in read_records(tmp_path)] == ["a-record", "z-record"]


def test_purge_expired_removes_only_partitions_older_than_policy(tmp_path: Path) -> None:
    old = tmp_path / "2026-04-18.jsonl"
    boundary = tmp_path / "2026-04-19.jsonl"
    invalid_name = tmp_path / "notes.jsonl"
    for path in (old, boundary, invalid_name):
        path.write_text("", encoding="utf-8")

    assert purge_expired(tmp_path, today=date(2026, 7, 18), retention_days=90) == [
        old,
        boundary,
    ]
    assert not old.exists()
    assert not boundary.exists()
    assert invalid_name.exists()


def test_partition_and_retention_use_exact_shanghai_calendar_window(
    tmp_path: Path, sample_record
) -> None:
    records = [
        replace(
            sample_record,
            record_id="age-89",
            observed_at="2026-04-20T00:01:00+08:00",
        ),
        replace(
            sample_record,
            record_id="age-90-offset",
            observed_at="2026-04-18T16:30:00Z",
        ),
        replace(
            sample_record,
            record_id="age-91",
            observed_at="2026-04-18T23:59:00+08:00",
        ),
    ]
    append_partition(tmp_path, records)

    assert (tmp_path / "2026-04-20.jsonl").exists()
    assert (tmp_path / "2026-04-19.jsonl").exists()
    assert (tmp_path / "2026-04-18.jsonl").exists()

    removed = purge_expired(tmp_path, today=date(2026, 7, 18), retention_days=90)

    assert [path.name for path in removed] == ["2026-04-18.jsonl", "2026-04-19.jsonl"]
    assert [record.record_id for record in read_records(tmp_path)] == ["age-89"]


def test_purge_repartitions_legacy_utc_named_file_before_deleting(
    tmp_path: Path, sample_record
) -> None:
    legacy = replace(
        sample_record,
        record_id="legacy-boundary",
        observed_at="2026-04-19T16:30:00Z",
    )
    legacy_path = tmp_path / "2026-04-19.jsonl"
    legacy_path.write_text(
        json.dumps(legacy.to_dict(), ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    removed = purge_expired(tmp_path, today=date(2026, 7, 18), retention_days=90)

    assert legacy_path in removed
    assert (tmp_path / "2026-04-20.jsonl").exists()
    assert read_records(tmp_path) == [legacy]


def test_same_observation_rerun_is_first_write_but_forged_id_still_conflicts(
    tmp_path: Path, sample_record
) -> None:
    append_partition(tmp_path, [sample_record])
    rerun = replace(sample_record, title="changed", snippet="changed", rank=9)

    assert append_partition(tmp_path, [rerun]) == 0
    assert read_records(tmp_path) == [sample_record]

    forged = replace(sample_record, provider="forged")
    with pytest.raises(ValueError, match="Conflicting record_id: record-1"):
        append_partition(tmp_path, [forged])


def test_delete_url_removes_every_date_but_preserves_other_urls(tmp_path, sample_record) -> None:
    next_day = replace(sample_record, record_id="next-day", observed_at="2026-07-19T08:30:00+08:00")
    unrelated = replace(sample_record, record_id="other", url="https://www.xiaohongshu.com/explore/other")
    append_partition(tmp_path, [sample_record, next_day, unrelated])

    assert delete_url(tmp_path, sample_record.url) == 2
    assert [item.record_id for item in read_records(tmp_path)] == ["other"]
    assert (tmp_path / "2026-07-19.jsonl").read_text(encoding="utf-8") == ""


def test_malformed_jsonl_raises_without_overwriting_existing_file(tmp_path: Path, sample_record) -> None:
    path = tmp_path / "2026-07-18.jsonl"
    original = '{"record_id": "broken"}\n'
    path.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError, match="2026-07-18.jsonl.*line 1"):
        append_partition(tmp_path, [sample_record])

    assert path.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("record_id", []),
        ("url", 7),
        ("source_type", "unknown"),
        ("rank", 0),
        ("rank", True),
    ],
)
def test_read_file_rejects_wrong_typed_or_invalid_record_fields(
    tmp_path: Path, sample_record, field: str, value: object
) -> None:
    raw = sample_record.to_dict() | {field: value}
    path = tmp_path / "2026-07-18.jsonl"
    path.write_text(json.dumps(raw) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="2026-07-18.jsonl.*line 1"):
        read_file(path)


def test_wrong_typed_record_prevents_append_and_delete_rewrites(tmp_path: Path, sample_record) -> None:
    valid_record = replace(
        sample_record, record_id="valid-record", observed_at="2026-07-17T08:30:00+08:00"
    )
    valid_path = tmp_path / "2026-07-17.jsonl"
    append_partition(tmp_path, [valid_record])
    before = valid_path.read_text(encoding="utf-8")
    malformed = sample_record.to_dict() | {"record_id": []}
    invalid_path = tmp_path / "2026-07-18.jsonl"
    invalid_path.write_text(json.dumps(malformed) + "\n", encoding="utf-8")
    malformed_before = invalid_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="2026-07-18.jsonl.*line 1"):
        append_partition(tmp_path, [sample_record])
    assert invalid_path.read_text(encoding="utf-8") == malformed_before
    assert valid_path.read_text(encoding="utf-8") == before

    with pytest.raises(ValueError, match="2026-07-18.jsonl.*line 1"):
        delete_url(tmp_path, valid_record.url)
    assert valid_path.read_text(encoding="utf-8") == before


def test_delete_url_does_not_partially_write_when_any_partition_is_malformed(tmp_path: Path, sample_record) -> None:
    append_partition(tmp_path, [sample_record])
    corrupt = tmp_path / "2026-07-19.jsonl"
    corrupt.write_text("not json\n", encoding="utf-8")
    before = (tmp_path / "2026-07-18.jsonl").read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="2026-07-19.jsonl.*line 1"):
        delete_url(tmp_path, sample_record.url)

    assert (tmp_path / "2026-07-18.jsonl").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("failure_position", [1, 2])
def test_append_rolls_back_every_replace_failure_and_cleans_temps(
    tmp_path: Path, sample_record, monkeypatch, failure_position: int
) -> None:
    first = replace(sample_record, record_id="first")
    second = replace(
        sample_record, record_id="second", observed_at="2026-07-19T08:00:00+08:00"
    )
    append_partition(tmp_path, [first, second])
    before = {path: path.read_bytes() for path in tmp_path.glob("*.jsonl")}
    incoming = [
        replace(first, record_id="first-new", url=first.url + "-new"),
        replace(second, record_id="second-new", url=second.url + "-new"),
    ]
    real_replace = os.replace
    calls = 0

    def fail_nth_replace(source, destination):
        nonlocal calls
        if Path(destination).suffix == ".jsonl":
            calls += 1
            if calls == failure_position:
                raise OSError("simulated replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(storage.os, "replace", fail_nth_replace)

    with pytest.raises(OSError, match="simulated replace failure"):
        append_partition(tmp_path, incoming)

    assert {path: path.read_bytes() for path in before} == before
    assert not list(tmp_path.rglob(".*.tmp"))


@pytest.mark.parametrize("failure_position", [1, 2, 3])
def test_delete_rolls_back_every_replace_failure_including_tombstone(
    tmp_path: Path, sample_record, monkeypatch, failure_position: int
) -> None:
    raw = tmp_path / "raw"
    second = replace(
        sample_record, record_id="second", observed_at="2026-07-19T08:00:00+08:00"
    )
    append_partition(raw, [sample_record, second])
    before = {path: path.read_bytes() for path in raw.glob("*.jsonl")}
    real_replace = os.replace
    calls = 0

    def fail_nth_replace(source, destination):
        nonlocal calls
        if Path(destination).suffix == ".jsonl":
            calls += 1
            if calls == failure_position:
                raise OSError("simulated delete replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr(storage.os, "replace", fail_nth_replace)

    with pytest.raises(OSError, match="simulated delete replace failure"):
        delete_url(raw, sample_record.url, deleted_at="2026-07-20T00:00:00+08:00")

    assert {path: path.read_bytes() for path in before} == before
    assert not (tmp_path / "deletions" / "url-tombstones.jsonl").exists()
    assert not list(tmp_path.rglob(".*.tmp"))


def test_delete_writes_hash_only_durable_tombstone(tmp_path: Path, sample_record) -> None:
    raw = tmp_path / "raw"
    append_partition(raw, [sample_record])

    assert delete_url(
        raw,
        sample_record.url + "/?tracking=secret#fragment",
        deleted_at="2026-07-20T00:00:00+08:00",
    ) == 1

    tombstones = tmp_path / "deletions" / "url-tombstones.jsonl"
    text = tombstones.read_text(encoding="utf-8")
    row = json.loads(text)
    assert sample_record.url not in text
    assert set(row) == {"deleted_at", "scope", "url_hash"}
    assert row["deleted_at"] == "2026-07-20T00:00:00+08:00"
    assert row["scope"] == "raw_and_future_collection"
    assert len(row["url_hash"]) == 64
    assert storage.is_url_tombstoned(raw, sample_record.url)
