import json
from pathlib import Path

from xhs_radar.compliance import CompliancePolicy
from xhs_radar.manual import load_issue_export, load_manual_csv


POLICY = CompliancePolicy(("www.xiaohongshu.com",), 180, 500, 90)


def test_manual_csv_keeps_one_valid_canonical_url(tmp_path: Path) -> None:
    source = tmp_path / "manual.csv"
    source.write_text(
        "url,observed_at,keyword,note\n"
        "https://www.xiaohongshu.com/explore/abc?utm_source=x,2026-07-18T00:00:00+08:00,宝妈转行,反复讨论获客\n"
        "https://www.xiaohongshu.com/explore/abc,2026-07-18T00:00:00+08:00,宝妈转行,重复\n",
        encoding="utf-8",
    )

    records = load_manual_csv(source, POLICY)

    assert len(records) == 1
    assert records[0].source_type == "manual"
    assert records[0].provider == "manual_csv"
    assert records[0].url == "https://www.xiaohongshu.com/explore/abc"


def test_manual_csv_accepts_missing_optional_note_column(tmp_path: Path) -> None:
    source = tmp_path / "manual.csv"
    source.write_text(
        "url,observed_at,keyword\n"
        "https://www.xiaohongshu.com/explore/no-note,2026-07-18T00:00:00+08:00,宝妈转行\n",
        encoding="utf-8",
    )

    records = load_manual_csv(source, POLICY)

    assert len(records) == 1
    assert records[0].snippet == ""


def test_manual_csv_skips_malformed_rows_and_invalid_hosts_or_dates(tmp_path: Path) -> None:
    source = tmp_path / "manual.csv"
    source.write_text(
        "url,observed_at,keyword,note\n"
        "https://example.com/post,2026-07-18T00:00:00+08:00,外部站点,忽略\n"
        "https://www.xiaohongshu.com/explore/bad-date,not-a-date,日期,忽略\n"
        ",2026-07-18T00:00:00+08:00,缺失链接,忽略\n"
        "https://www.xiaohongshu.com/explore/valid,2026-07-18T00:00:00+08:00,有效,保留\n",
        encoding="utf-8",
    )

    records = load_manual_csv(source, POLICY)

    assert [record.url for record in records] == [
        "https://www.xiaohongshu.com/explore/valid"
    ]


def test_issue_export_parses_form_labels_and_deduplicates_canonical_urls(tmp_path: Path) -> None:
    source = tmp_path / "issues.json"
    source.write_text(
        json.dumps(
            [
                {
                    "number": 1,
                    "body": "### URL\nhttps://www.xiaohongshu.com/explore/abc?x=1\n\n"
                    "### Keyword\n宝妈转行\n\n### Note\n讨论获客\n",
                    "createdAt": "2026-07-18T08:30:00Z",
                },
                {
                    "number": 2,
                    "body": "### URL\nhttps://www.xiaohongshu.com/explore/abc\n\n"
                    "### Keyword\n宝妈转行\n",
                    "createdAt": "2026-07-18T09:30:00Z",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    records = load_issue_export(source, POLICY)

    assert len(records) == 1
    assert records[0].provider == "github_issue"
    assert records[0].query == "宝妈转行"
    assert records[0].snippet == "讨论获客"


def test_issue_export_skips_malformed_rows_invalid_values_and_bad_json(tmp_path: Path) -> None:
    source = tmp_path / "issues.json"
    source.write_text(
        json.dumps(
            [
                "not-an-object",
                {"body": "### URL\nhttps://example.com/post\n", "createdAt": "2026-07-18T08:30:00Z"},
                {"body": "### URL\nhttps://www.xiaohongshu.com/explore/bad\n", "createdAt": "not-a-date"},
                {
                    "body": "### URL\nhttps://www.xiaohongshu.com/explore/valid\n\n"
                    "### Keyword\n有效\n\n### Note\n_No response_\n",
                    "createdAt": "2026-07-18T08:30:00Z",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    assert [record.url for record in load_issue_export(source, POLICY)] == [
        "https://www.xiaohongshu.com/explore/valid"
    ]

    source.write_text("{not json", encoding="utf-8")
    assert load_issue_export(source, POLICY) == []


def test_issue_export_returns_empty_for_valid_json_with_non_list_root(tmp_path: Path) -> None:
    source = tmp_path / "issues.json"

    for payload in ({}, None, "not-an-issue-list"):
        source.write_text(json.dumps(payload), encoding="utf-8")
        assert load_issue_export(source, POLICY) == []
