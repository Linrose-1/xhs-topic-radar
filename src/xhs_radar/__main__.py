"""Command-line interface for xhs-topic-radar."""

import argparse
from dataclasses import asdict
from datetime import date, datetime
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from zoneinfo import ZoneInfo

from .analysis import analyze_records
from .collect import run_collection
from .compliance import load_policy
from .config import load_config
from .ideas import generate_cards
from .normalize import normalize_url
from .publish import render_report
from .providers.brave import BraveSearchProvider
from .storage import delete_url, read_records


WEEKLY_ERROR = (
    "weekly-report 失败：请检查 data/raw JSONL、config 配置和输出路径权限。"
)
COLLECT_ERROR = "collect 失败：请检查配置、provider 和数据存储。"
DELETE_ERROR = "delete-url 失败：请检查 URL 和数据存储。"


def _writable_ancestor(path: Path) -> Path:
    ancestor = path
    while not ancestor.exists():
        parent = ancestor.parent
        if parent == ancestor:
            raise OSError("output path has no existing ancestor")
        ancestor = parent
    if not ancestor.is_dir():
        raise OSError("output ancestor is not a directory")
    return ancestor


def _validate_artifact_targets(artifacts: list[tuple[Path, str]]) -> None:
    """Reject invalid output targets before creating any temporary file."""
    for path, _ in artifacts:
        if path.is_symlink() or path.exists() and not path.is_file():
            raise OSError("output target must be a regular file")
        ancestor = _writable_ancestor(path.parent)
        writable_bits = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
        if not ancestor.stat().st_mode & writable_bits or not os.access(
            ancestor, os.W_OK | os.X_OK
        ):
            raise OSError("output directory is not writable")


def _prepare_file(path: Path, text: str) -> Path:
    """Write and sync one same-directory temporary file without replacing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _write_artifacts(artifacts: list[tuple[Path, str]]) -> None:
    """Prepare every artifact before beginning the replace phase."""
    prepared: list[tuple[Path, Path]] = []
    try:
        for path, text in artifacts:
            prepared.append((path, _prepare_file(path, text)))
        for path, temporary in prepared:
            temporary.replace(path)
    except BaseException:
        for _, temporary in prepared:
            temporary.unlink(missing_ok=True)
        raise


def run_weekly(root: Path, as_of: date, use_ai: bool) -> tuple[Path, Path]:
    """Analyze the bounded window and publish a deterministic weekly report."""
    records = read_records(root / "data" / "raw")
    config = load_config(root)
    clusters = analyze_records(records, as_of)

    processed = root / "data" / "processed" / f"{as_of.isoformat()}-topics.json"
    snapshot = json.dumps(
        [asdict(item) for item in clusters],
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
    warnings = [] if clusters else ["最近35天没有可分析的合规记录。"]
    enhancer = None
    api_key = os.getenv("OPENAI_API_KEY")
    if use_ai and api_key:
        try:
            from .providers.openai_ideas import OpenAIIdeaEnhancer

            enhancer = OpenAIIdeaEnhancer(
                api_key, os.getenv("OPENAI_MODEL", "gpt-5-mini")
            )
        except Exception:
            warnings.append("AI 增强不可用，已使用确定性模板。")

    cards = generate_cards(clusters, config, enhancer)
    report = render_report(
        as_of,
        clusters,
        cards,
        collection_summary=None,
        warnings=warnings,
    )
    year, week, _ = as_of.isocalendar()
    latest = root / "reports" / "latest.md"
    weekly = root / "reports" / "weekly" / f"{year}-W{week:02d}.md"
    artifacts = [(processed, snapshot), (latest, report), (weekly, report)]
    _validate_artifact_targets(artifacts)
    _write_artifacts(artifacts)
    return latest, weekly


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="xhs-radar")
    commands = root.add_subparsers(dest="command", required=True)

    collect = commands.add_parser("collect")
    collect.add_argument("--root", type=Path, default=Path("."))

    remove = commands.add_parser("delete-url")
    remove.add_argument("--root", type=Path, default=Path("."))
    remove.add_argument("--url", required=True)

    weekly = commands.add_parser("weekly-report")
    weekly.add_argument("--root", type=Path, default=Path("."))
    weekly.add_argument("--as-of", required=True)
    ai_mode = weekly.add_mutually_exclusive_group()
    ai_mode.add_argument("--ai", action="store_true")
    ai_mode.add_argument("--no-ai", action="store_true")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "weekly-report":
        try:
            as_of = date.fromisoformat(args.as_of)
            if args.as_of != as_of.isoformat():
                raise ValueError
        except ValueError:
            print("--as-of 必须是有效的 YYYY-MM-DD 日期", file=sys.stderr)
            return 2
        try:
            latest, historical = run_weekly(
                args.root, as_of, use_ai=args.ai and not args.no_ai
            )
        except Exception:
            print(WEEKLY_ERROR, file=sys.stderr)
            return 2
        print(f"latest={latest} weekly={historical}")
        return 0

    if args.command == "delete-url":
        try:
            removed = delete_url(
                args.root / "data" / "raw", normalize_url(args.url)
            )
        except Exception:
            print(DELETE_ERROR, file=sys.stderr)
            return 2
        print(removed)
        return 0

    try:
        policy = load_policy(args.root / "config" / "compliance.yml")
        load_config(args.root)
    except Exception:
        print(COLLECT_ERROR, file=sys.stderr)
        return 2
    if not policy.collection_enabled:
        print("collection_disabled=true")
        return 0

    api_key = os.getenv("BRAVE_SEARCH_API_KEY")
    if not api_key:
        print("BRAVE_SEARCH_API_KEY is required", file=sys.stderr)
        return 2

    try:
        provider = BraveSearchProvider(api_key, policy)
        summary = run_collection(
            args.root,
            provider,
            datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
        )
    except Exception:
        print(COLLECT_ERROR, file=sys.stderr)
        return 2
    if summary.provider_failures:
        print(COLLECT_ERROR, file=sys.stderr)
        return 2
    print(
        f"queries={summary.queries_run} seen={summary.records_seen} "
        f"added={summary.records_added}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
