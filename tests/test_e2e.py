from dataclasses import replace
from datetime import date
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import xhs_radar.__main__ as cli
from xhs_radar.__main__ import main
from xhs_radar.models import SearchRecord
from xhs_radar.storage import append_partition


FIXTURES = Path(__file__).parent / "fixtures"
AS_OF = "2026-07-20"
WEEKLY_ERROR = (
    "weekly-report 失败：请检查 data/raw JSONL、config 配置和输出路径权限。"
)


def _install_fixture(project_root: Path) -> Path:
    destination = project_root / "data" / "raw" / "2026-07-18.jsonl"
    shutil.copy(FIXTURES / "sample_records.jsonl", destination)
    return destination


def _weekly(project_root: Path, *options: str) -> list[str]:
    return [
        "weekly-report",
        "--root",
        str(project_root),
        "--as-of",
        AS_OF,
        *options,
    ]


def _snapshot(project_root: Path) -> Path:
    return project_root / "data" / "processed" / f"{AS_OF}-topics.json"


def _artifacts(project_root: Path) -> tuple[Path, Path, Path]:
    return (
        _snapshot(project_root),
        project_root / "reports" / "latest.md",
        project_root / "reports" / "weekly" / "2026-W30.md",
    )


def _run_subprocess(project_root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "xhs_radar", *_weekly(project_root), "--no-ai"],
        capture_output=True,
        check=False,
        text=True,
    )


def test_weekly_report_runs_offline_from_fixture(project_root, monkeypatch) -> None:
    _install_fixture(project_root)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    exit_code = main(_weekly(project_root))

    assert exit_code == 0
    report = project_root / "reports" / "weekly" / "2026-W30.md"
    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "证据" in text
    assert "小红书真实热度" not in text
    assert "本次分析未执行采集，采集计数不可用" in text

    processed = _snapshot(project_root)
    first = processed.read_text(encoding="utf-8")
    assert json.loads(first)
    assert first == json.dumps(
        json.loads(first), ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"

    assert main(_weekly(project_root)) == 0
    assert processed.read_text(encoding="utf-8") == first
    assert not list(processed.parent.glob(f".{processed.name}.*.tmp"))


def test_weekly_report_body_contains_no_active_mentions_from_external_text(
    project_root, monkeypatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    record = SearchRecord(
        record_id="mention",
        source_type="manual",
        provider="github_issue",
        query="@octocat",
        title="@octocat @openai/security",
        snippet="提醒 @octocat 和 @openai/security",
        url="https://www.xiaohongshu.com/explore/mention",
        rank=None,
        observed_at="2026-07-18T08:00:00+08:00",
        content_fingerprint="fp-mention",
    )
    append_partition(project_root / "data" / "raw", [record])

    assert main(_weekly(project_root, "--no-ai")) == 0

    body = (project_root / "reports" / "latest.md").read_text(encoding="utf-8")
    assert "@octocat" not in body
    assert "@openai/security" not in body
    assert "＠octocat" in body


def test_weekly_report_bounds_before_clustering_old_bridge(project_root) -> None:
    base = SearchRecord(
        record_id="alpha",
        source_type="search_api",
        provider="fixture",
        query="获客",
        title="私域获客增长",
        snippet="低成本客户",
        url="https://www.xiaohongshu.com/explore/alpha",
        rank=1,
        observed_at="2026-07-18T08:00:00+08:00",
        content_fingerprint="fp-alpha",
    )
    beta = replace(
        base,
        record_id="beta",
        title="美业门店转型",
        snippet="线下经营指南",
        url="https://www.xiaohongshu.com/explore/beta",
        content_fingerprint="fp-beta",
    )
    old_bridge = replace(
        base,
        record_id="old-bridge",
        title="私域获客增长 美业门店转型",
        snippet="低成本客户 线下经营指南",
        url="https://www.xiaohongshu.com/explore/old-bridge",
        observed_at="2026-06-13T08:00:00+08:00",
        content_fingerprint="fp-old-bridge",
    )
    append_partition(project_root / "data" / "raw", [old_bridge, beta, base])

    assert main(_weekly(project_root, "--no-ai")) == 0

    topics = json.loads(_snapshot(project_root).read_text(encoding="utf-8"))
    assert len(topics) == 2
    assert {topic["label"] for topic in topics} == {base.title, beta.title}
    assert all(
        old_bridge.url not in topic["evidence_urls"] for topic in topics
    )


def test_ai_requires_opt_in_and_key_and_no_ai_never_constructs_enhancer(
    project_root, monkeypatch
) -> None:
    _install_fixture(project_root)
    monkeypatch.setenv("OPENAI_API_KEY", "secret-key")
    monkeypatch.setenv("OPENAI_MODEL", "fixture-model")
    constructed: list[tuple[str, str]] = []

    class FakeEnhancer:
        def __init__(self, api_key: str, model: str) -> None:
            constructed.append((api_key, model))

        def enhance(self, cluster, draft):
            return draft

    monkeypatch.setattr(
        "xhs_radar.providers.openai_ideas.OpenAIIdeaEnhancer", FakeEnhancer
    )

    assert main(_weekly(project_root)) == 0
    assert main(_weekly(project_root, "--no-ai")) == 0
    assert constructed == []

    assert main(_weekly(project_root, "--ai")) == 0
    assert constructed == [("secret-key", "fixture-model")]


def test_ai_opt_in_without_key_stays_offline(project_root, monkeypatch) -> None:
    _install_fixture(project_root)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def fail_if_constructed(*args, **kwargs):
        raise AssertionError("AI enhancer must not be constructed without a key")

    monkeypatch.setattr(
        "xhs_radar.providers.openai_ideas.OpenAIIdeaEnhancer", fail_if_constructed
    )

    assert main(_weekly(project_root, "--ai")) == 0


@pytest.mark.parametrize("invalid", ["2026-02-30", "20260720", "not-a-date"])
def test_invalid_as_of_fails_without_traceback(
    project_root, capsys, invalid: str
) -> None:
    status = main(
        [
            "weekly-report",
            "--root",
            str(project_root),
            "--as-of",
            invalid,
            "--no-ai",
        ]
    )

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert "--as-of 必须是有效的 YYYY-MM-DD 日期" in captured.err
    assert "Traceback" not in captured.err
    assert not _snapshot(project_root).exists()


def test_empty_data_generates_data_insufficient_report(project_root, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert main(_weekly(project_root, "--no-ai")) == 0

    assert _snapshot(project_root).read_text(encoding="utf-8") == "[]\n"
    latest = (project_root / "reports" / "latest.md").read_text(encoding="utf-8")
    weekly = (
        project_root / "reports" / "weekly" / "2026-W30.md"
    ).read_text(encoding="utf-8")
    assert latest == weekly
    assert "数据不足" in latest
    assert "最近35天没有可分析的合规记录" in latest


def test_processed_snapshot_replacement_is_atomic(project_root, monkeypatch) -> None:
    processed = _snapshot(project_root)
    processed.write_text("previous snapshot\n", encoding="utf-8")

    def fail_sync(descriptor: int) -> None:
        raise OSError("simulated sync failure")

    monkeypatch.setattr(cli.os, "fsync", fail_sync)

    with pytest.raises(OSError, match="simulated sync failure"):
        cli.run_weekly(project_root, date.fromisoformat(AS_OF), use_ai=False)

    assert processed.read_text(encoding="utf-8") == "previous snapshot\n"
    assert not list(processed.parent.glob(f".{processed.name}.*.tmp"))


def test_delete_then_regenerate_removes_url_from_all_outputs(project_root) -> None:
    raw = _install_fixture(project_root)
    deleted_url = "https://www.xiaohongshu.com/explore/acquisition-1"
    processed = _snapshot(project_root)
    latest = project_root / "reports" / "latest.md"
    weekly = project_root / "reports" / "weekly" / "2026-W30.md"

    assert main(_weekly(project_root, "--no-ai")) == 0
    assert all(
        deleted_url in path.read_text(encoding="utf-8")
        for path in (raw, processed, latest, weekly)
    )

    assert main(
        ["delete-url", "--root", str(project_root), "--url", deleted_url]
    ) == 0
    assert main(_weekly(project_root, "--no-ai")) == 0

    assert all(
        deleted_url not in path.read_text(encoding="utf-8")
        for path in (raw, processed, latest, weekly)
    )


@pytest.mark.parametrize(
    "failure",
    ["malformed-raw", "missing-config", "malformed-config"],
)
def test_real_cli_reports_input_errors_without_traceback_or_sensitive_content(
    project_root, failure: str
) -> None:
    secret = "do-not-leak-this-input"
    if failure == "malformed-raw":
        (project_root / "data" / "raw" / "2026-07-18.jsonl").write_text(
            f"not JSON {secret}\n", encoding="utf-8"
        )
    elif failure == "missing-config":
        (project_root / "config" / "keywords.yml").unlink()
    else:
        (project_root / "config" / "keywords.yml").write_text(
            f"topics: [{secret}\n", encoding="utf-8"
        )

    result = _run_subprocess(project_root)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == WEEKLY_ERROR + "\n"
    assert "Traceback" not in result.stderr
    assert secret not in result.stderr
    assert str(project_root) not in result.stderr


def test_non_directory_root_has_friendly_cli_failure(tmp_path) -> None:
    root_file = tmp_path / "not-a-directory"
    root_file.write_text("not a project root", encoding="utf-8")

    result = _run_subprocess(root_file)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == WEEKLY_ERROR + "\n"
    assert str(root_file) not in result.stderr


def test_unwritable_output_directory_has_friendly_cli_failure(
    project_root,
) -> None:
    _install_fixture(project_root)
    processed_dir = project_root / "data" / "processed"
    processed_dir.chmod(0o500)
    try:
        result = _run_subprocess(project_root)
    finally:
        processed_dir.chmod(0o700)

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == WEEKLY_ERROR + "\n"
    assert not _snapshot(project_root).exists()


@pytest.mark.parametrize("signal", [KeyboardInterrupt, SystemExit])
def test_weekly_cli_does_not_swallow_process_control_exceptions(
    project_root, monkeypatch, signal
) -> None:
    def interrupt(*args, **kwargs):
        raise signal

    monkeypatch.setattr(cli, "run_weekly", interrupt)

    with pytest.raises(signal):
        main(_weekly(project_root, "--no-ai"))


@pytest.mark.parametrize(
    "failure",
    ["malformed-raw", "missing-config", "malformed-config"],
)
def test_input_or_config_failure_preserves_all_prior_artifacts(
    project_root, capsys, failure: str
) -> None:
    raw = _install_fixture(project_root)
    assert main(_weekly(project_root, "--no-ai")) == 0
    capsys.readouterr()
    before = {path: path.read_bytes() for path in _artifacts(project_root)}

    if failure == "malformed-raw":
        raw.write_text("not JSON\n", encoding="utf-8")
    else:
        raw.write_text("", encoding="utf-8")
        keywords = project_root / "config" / "keywords.yml"
        if failure == "missing-config":
            keywords.unlink()
        else:
            keywords.write_text("topics: [\n", encoding="utf-8")

    status = main(_weekly(project_root, "--no-ai"))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert captured.err == WEEKLY_ERROR + "\n"
    assert {path: path.read_bytes() for path in before} == before


@pytest.mark.parametrize("stage", ["analysis", "render"])
def test_analysis_or_render_validation_failure_precedes_artifact_writes(
    project_root, monkeypatch, capsys, stage: str
) -> None:
    _install_fixture(project_root)
    assert main(_weekly(project_root, "--no-ai")) == 0
    capsys.readouterr()
    before = {path: path.read_bytes() for path in _artifacts(project_root)}

    def fail_validation(*args, **kwargs):
        raise ValueError("sensitive validation detail")

    monkeypatch.setattr(
        cli, "analyze_records" if stage == "analysis" else "render_report", fail_validation
    )

    status = main(_weekly(project_root, "--no-ai"))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert captured.err == WEEKLY_ERROR + "\n"
    assert {path: path.read_bytes() for path in before} == before


def test_all_artifacts_are_prepared_before_any_destination_is_replaced(
    project_root, monkeypatch, capsys
) -> None:
    raw = _install_fixture(project_root)
    deleted_url = "https://www.xiaohongshu.com/explore/acquisition-1"
    assert main(_weekly(project_root, "--no-ai")) == 0
    capsys.readouterr()
    before = {path: path.read_bytes() for path in _artifacts(project_root)}
    assert main(
        ["delete-url", "--root", str(project_root), "--url", deleted_url]
    ) == 0
    capsys.readouterr()
    assert deleted_url not in raw.read_text(encoding="utf-8")

    real_fsync = os.fsync
    sync_calls = 0

    def fail_third_sync(descriptor: int) -> None:
        nonlocal sync_calls
        sync_calls += 1
        if sync_calls == 3:
            raise OSError("simulated third prepare failure")
        real_fsync(descriptor)

    monkeypatch.setattr(cli.os, "fsync", fail_third_sync)

    status = main(_weekly(project_root, "--no-ai"))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert captured.err == WEEKLY_ERROR + "\n"
    assert sync_calls == 3
    assert {path: path.read_bytes() for path in before} == before
    assert not list(project_root.rglob(".*.tmp"))


def test_replace_failure_is_friendly_and_cleans_uncommitted_temporaries(
    project_root, monkeypatch, capsys
) -> None:
    _install_fixture(project_root)
    assert main(_weekly(project_root, "--no-ai")) == 0
    capsys.readouterr()
    real_replace = Path.replace
    replace_calls = 0

    def fail_second_replace(source: Path, target: Path) -> Path:
        nonlocal replace_calls
        replace_calls += 1
        if replace_calls == 2:
            raise OSError("simulated replace failure")
        return real_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_second_replace)

    status = main(_weekly(project_root, "--no-ai"))

    captured = capsys.readouterr()
    assert status == 2
    assert captured.out == ""
    assert captured.err == WEEKLY_ERROR + "\n"
    assert replace_calls == 2
    assert not list(project_root.rglob(".*.tmp"))
