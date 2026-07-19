from pathlib import Path

import json
import pytest

from xhs_radar.collect import run_collection
import xhs_radar.__main__ as cli
from xhs_radar.__main__ import main
from xhs_radar.compliance import build_record, load_policy
from xhs_radar.storage import append_partition, delete_url, read_records


class FakeProvider:
    def __init__(self, record) -> None:
        self.record = record
        self.calls: list[tuple[str, int, str]] = []

    def search(self, query: str, count: int, observed_at: str):
        self.calls.append((query, count, observed_at))
        return [self.record]


def test_collection_never_exceeds_configured_query_limit(project_root, sample_record) -> None:
    (project_root / "config" / "keywords.yml").write_text(
        "topics: [AI变现, 美业培训]\nexclude_terms: [招聘]\nmax_queries_per_day: 1\n",
        encoding="utf-8",
    )
    provider = FakeProvider(sample_record)

    summary = run_collection(
        root=project_root,
        provider=provider,
        observed_at="2026-07-18T08:30:00+08:00",
    )

    assert summary.queries_run == 1
    assert summary.records_added == 1
    assert len(provider.calls) == 1
    assert provider.calls[0][0] == 'site:xiaohongshu.com/explore/ "AI变现"'


def test_disabled_collection_makes_no_provider_calls(project_root, sample_record) -> None:
    (project_root / "config" / "compliance.yml").write_text(
        "allowed_hosts: [www.xiaohongshu.com]\ntitle_max_chars: 180\n"
        "snippet_max_chars: 500\nretention_days: 90\ncollection_enabled: false\n",
        encoding="utf-8",
    )
    provider = FakeProvider(sample_record)

    summary = run_collection(
        root=project_root,
        provider=provider,
        observed_at="2026-07-18T08:30:00+08:00",
    )

    assert summary.queries_run == 0
    assert summary.records_seen == 0
    assert summary.records_added == 0
    assert provider.calls == []


def test_collect_without_api_key_exits_two_without_printing_environment(
    project_root, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.setenv("UNRELATED_SECRET", "do-not-print")

    status = main(["collect", "--root", str(project_root)])

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "BRAVE_SEARCH_API_KEY is required" in captured.err
    assert "do-not-print" not in captured.err


def test_delete_url_canonicalizes_and_prints_only_count(project_root, sample_record, capsys) -> None:
    append_partition(project_root / "data" / "raw", [sample_record])

    status = main(
        [
            "delete-url",
            "--root",
            str(project_root),
            "--url",
            "https://www.xiaohongshu.com/explore/example/?tracking=ignored#fragment",
        ]
    )

    captured = capsys.readouterr()
    assert status == 0
    assert captured.out == "1\n"
    assert captured.err == ""


def test_search_csv_and_issue_are_distinct_and_rerun_does_not_inflate(
    project_root
) -> None:
    manual = project_root / "data" / "manual"
    manual.mkdir()
    url = "https://www.xiaohongshu.com/explore/shared"
    (manual / "links.csv").write_text(
        "url,observed_at,keyword,note\n"
        f"{url}/?csv=1,2026-07-18T08:00:00+08:00,AI变现,csv note\n",
        encoding="utf-8",
    )
    (manual / "issues.json").write_text(
        json.dumps(
            [
                {
                    "body": f"### URL\n{url}?issue=1\n\n### Keyword\nAI变现\n\n### Note\nissue note\n",
                    "createdAt": "2026-07-18T00:30:00Z",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    policy = load_policy(project_root / "config" / "compliance.yml")
    query = 'site:xiaohongshu.com/explore/ "AI变现"'
    first = build_record(
        policy=policy,
        source_type="search_api",
        provider="brave",
        query=query,
        title="first",
        snippet="first snippet",
        url=url + "?search=1",
        rank=1,
        observed_at="2026-07-18T08:30:00+08:00",
    )
    assert first is not None
    provider = FakeProvider(first)

    first_summary = run_collection(
        project_root, provider, "2026-07-18T08:30:00+08:00"
    )
    stored = read_records(project_root / "data" / "raw")
    assert first_summary.records_added == 3
    assert {(record.source_type, record.provider) for record in stored} == {
        ("search_api", "brave"),
        ("manual", "manual_csv"),
        ("manual", "github_issue"),
    }
    assert {record.url for record in stored} == {url}

    changed = build_record(
        policy=policy,
        source_type="search_api",
        provider="brave",
        query=query,
        title="changed",
        snippet="changed snippet",
        url=url + "/#rerun",
        rank=9,
        observed_at="2026-07-18T22:00:00+08:00",
    )
    assert changed is not None
    provider.record = changed
    second_summary = run_collection(
        project_root, provider, "2026-07-18T22:00:00+08:00"
    )

    assert second_summary.records_added == 0
    assert len(read_records(project_root / "data" / "raw")) == 3
    assert next(record for record in stored if record.provider == "brave").rank == 1


def test_tombstone_filters_search_csv_and_issue_rediscovery(project_root) -> None:
    manual = project_root / "data" / "manual"
    manual.mkdir()
    url = "https://www.xiaohongshu.com/explore/deleted"
    (manual / "links.csv").write_text(
        "url,observed_at,keyword,note\n"
        f"{url}?csv=1,2026-07-18T08:00:00+08:00,AI变现,csv\n",
        encoding="utf-8",
    )
    (manual / "issues.json").write_text(
        json.dumps(
            [{"body": f"### URL\n{url}#issue\n\n### Keyword\nAI变现\n", "createdAt": "2026-07-18T00:30:00Z"}]
        ),
        encoding="utf-8",
    )
    policy = load_policy(project_root / "config" / "compliance.yml")
    record = build_record(
        policy=policy,
        source_type="search_api",
        provider="brave",
        query='site:xiaohongshu.com/explore/ "AI变现"',
        title="deleted",
        snippet="deleted",
        url=url,
        rank=1,
        observed_at="2026-07-18T08:30:00+08:00",
    )
    assert record is not None
    raw = project_root / "data" / "raw"
    append_partition(raw, [record])
    assert delete_url(raw, url, deleted_at="2026-07-18T09:00:00+08:00") == 1

    summary = run_collection(
        project_root, FakeProvider(record), "2026-07-18T10:00:00+08:00"
    )

    assert summary.records_seen == 0
    assert summary.records_added == 0
    assert read_records(raw) == []


def test_provider_failure_still_processes_manual_and_retention(project_root) -> None:
    manual = project_root / "data" / "manual"
    manual.mkdir()
    (manual / "links.csv").write_text(
        "url,observed_at,keyword,note\n"
        "https://www.xiaohongshu.com/explore/manual,2026-07-18T08:00:00+08:00,AI变现,manual\n",
        encoding="utf-8",
    )
    old = project_root / "data" / "raw" / "2026-01-01.jsonl"
    old.write_text("", encoding="utf-8")

    class FailingProvider:
        def search(self, query, count, observed_at):
            raise RuntimeError("provider secret detail")

    summary = run_collection(
        project_root, FailingProvider(), "2026-07-18T08:30:00+08:00"
    )

    assert summary.provider_failures == summary.queries_run
    assert summary.records_added == 1
    assert summary.expired_partitions_removed == 1
    assert not old.exists()


@pytest.mark.parametrize("command", ["delete-url", "collect"])
def test_invalid_cli_input_returns_bounded_two_without_traceback(
    project_root, monkeypatch, capsys, command: str
) -> None:
    if command == "delete-url":
        argv = [command, "--root", str(project_root), "--url", "https://[::1"]
    else:
        (project_root / "config" / "compliance.yml").write_text(
            "allowed_hosts: [www.xiaohongshu.com]\n"
            "title_max_chars: 180\nsnippet_max_chars: 500\nretention_days: 90\n"
            "collection_enabled: 'false'\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            cli, "BraveSearchProvider", lambda *args, **kwargs: pytest.fail("constructed")
        )
        argv = [command, "--root", str(project_root)]

    assert main(argv) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "失败" in captured.err
    assert "Traceback" not in captured.err
    assert str(project_root) not in captured.err


def test_invalid_keyword_config_fails_before_provider_construction(
    project_root, monkeypatch, capsys
) -> None:
    (project_root / "config" / "keywords.yml").write_text(
        "topics: AI变现\nexclude_terms: [招聘]\nmax_queries_per_day: true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "secret")
    monkeypatch.setattr(
        cli, "BraveSearchProvider", lambda *args, **kwargs: pytest.fail("constructed")
    )

    assert main(["collect", "--root", str(project_root)]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == cli.COLLECT_ERROR + "\n"
