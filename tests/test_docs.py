from pathlib import Path
import socket

import pytest

import yaml


ROOT = Path(__file__).parents[1]


def _readme() -> str:
    return (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_states_local_repository_and_compliance_boundaries() -> None:
    text = _readme()

    for statement in (
        "当前交付只是本地隔离 Git worktree",
        "没有配置 remote",
        "不代表已经部署",
        "用户自己的私有 GitHub 仓库",
        "正式搜索 API",
        "人工提交的公开链接",
        "明确授权的数据",
        "不登录小红书",
        "不保存或使用 Cookie",
        "不直接请求小红书笔记详情页",
        "不使用代理池、验证码识别、接口签名绕过",
        "不采集完整正文、图片、视频、评论或作者个人资料",
        "不自动发布小红书内容",
        "公开搜索关注度不等于小红书站内真实热度或爆款概率",
    ):
        assert statement in text


def test_readme_setup_and_commands_match_repository_interfaces() -> None:
    text = _readme()

    for command in (
        "git remote add origin git@github.com:YOUR_ACCOUNT/xhs-topic-radar.git",
        "git log -1 --oneline",
        "git status --short --branch",
        "git push -u origin HEAD:main",
        "python -m pip install -c .github/workflows/constraints.txt -e '.[dev,ai]'",
        "xhs-radar collect --root .",
        "xhs-radar weekly-report --root . --as-of YYYY-MM-DD --no-ai",
    ):
        assert command in text

    assert "不会修改本地分支名" in text
    assert "git branch -M main" not in text
    assert "git push -u origin main" not in text

    for setting in (
        "BRAVE_SEARCH_API_KEY",
        "OPENAI_API_KEY",
        "contents: write",
        "issues: read",
        "issues: write",
        "source-link",
        "weekly-report",
        ".github/ISSUE_TEMPLATE/submit-link.yml",
        "Actions → General → Workflow permissions",
    ):
        assert setting in text


def test_readme_discloses_first_audience_and_conversion_are_the_only_active_values() -> None:
    text = _readme()

    for statement in (
        "v1 的所有确定性选题卡只使用 `audiences` 列表第一项",
        "只使用 `conversion_paths` 列表第一项",
        "后续项暂不参与生成",
        "修改或重排第一项才会改变当前输出",
    ):
        assert statement in text


def test_readme_deletion_runbook_closes_inputs_and_every_historical_artifact() -> None:
    text = _readme()

    for statement in (
        "先阻止再次导入",
        "关闭对应的 open `source-link` Issue",
        "移除 `source-link` label",
        "从 `data/manual/links.csv` 删除匹配 URL 的精确行",
        "`data/manual/issues.json` 会在下次 collect workflow 被重新导出覆盖",
        "单次重跑不能清理全部历史制品",
        "每一个仍包含该 URL 的 processed snapshot 和历史周报",
        "逐个按对应 `as-of` 重建",
        "删除一个已明确核对、无需保留的派生文件",
        "URL 哈希墓碑",
        "已发布的 GitHub `weekly-report` Issue",
        "GitHub 侧零残留",
    ):
        assert statement in text

    for command in (
        "URL='https://www.xiaohongshu.com/explore/EXAMPLE'",
        'gh issue close "$ISSUE_NUMBER" --reason "not planned"',
        'gh issue edit "$ISSUE_NUMBER" --remove-label source-link',
        'xhs-radar delete-url --root . --url "$URL"',
        'rg --files-with-matches --fixed-strings -- "$URL" data/processed reports/weekly reports/latest.md',
        "AS_OF='YYYY-MM-DD'",
        'xhs-radar weekly-report --root . --as-of "$AS_OF" --no-ai',
        "DERIVED_FILE='data/processed/YYYY-MM-DD-topics.json'",
        'git rm -- "$DERIVED_FILE"',
        'rg --fixed-strings -- "$URL" data/manual data/raw data/processed reports',
        'gh issue list --label weekly-report --state all --limit 1000 --json number,title,body',
        'gh issue edit "$ISSUE_NUMBER" --body-file "$REPORT_PATH"',
        'gh issue edit "$ISSUE_NUMBER" --body-file "$RETRACTION_BODY"',
        'gh issue close "$ISSUE_NUMBER" --reason "not planned"',
    ):
        assert command in text

    assert "rm -rf" not in text
    assert "data/processed/*" not in text
    assert "reports/weekly/*" not in text
    assert "json.load" in text
    assert "eval" not in text
    assert "--jq" not in text


def test_readme_explains_schedule_data_paths_scoring_and_failure_recovery() -> None:
    text = _readme()

    for statement in (
        "每天 08:30（Asia/Shanghai）",
        "每周一 09:00（Asia/Shanghai）",
        "定时周报始终使用 `--no-ai`",
        "只有手动 `workflow_dispatch`",
        "`collection_enabled: false`",
        "90 天",
        "`data/manual/links.csv`",
        "`data/manual/issues.json`",
        "`data/raw/YYYY-MM-DD.jsonl`",
        "`data/processed/YYYY-MM-DD-topics.json`",
        "`reports/latest.md`",
        "`reports/weekly/YYYY-Www.md`",
        "(近7天 - 前28天周均) / max(前28天周均, 1)",
        "[-1, 5]",
        "前 28 天周均为 0 时标记为 `new`",
        "最近 35 个 Asia/Shanghai 日历日期",
        "CollectionSummary",
        "queries_run",
        "records_seen",
        "records_added",
        "expired_partitions_removed",
        "provider_failures",
        "低置信度主题只进入观察列表",
        "AI 失败或输出不合格时保守回退到确定性模板",
        "逐文件原子替换",
        "不是跨三个文件的事务",
        "重新运行同一条 `weekly-report` 命令",
    ):
        assert statement in text


def test_readme_has_operator_troubleshooting_and_validation_contract() -> None:
    text = _readme()

    for case in (
        "缺少 `BRAVE_SEARCH_API_KEY`",
        "HTTP 401",
        "HTTP 429",
        "响应结构错误",
        "空结果",
        "AI 不可用",
        "定时任务未运行",
        "删除请求",
    ):
        assert case in text

    for statement in (
        "停止采集",
        "等待配额窗口恢复",
        "不要改为直抓小红书页面",
        "连续 4 周",
        "每周至少 3 个",
        "证据可追溯率",
        "人工采用率",
        "误导性表述",
        "不保证爆款、收入、招生量或转化效果",
    ):
        assert statement in text


def test_readme_records_known_residual_limits_without_false_benchmark_claim() -> None:
    text = _readme()

    for statement in (
        "聚类最多接收 1,000 条唯一记录",
        "700,000 个字符",
        "2,100,000 个 UTF-8 字节",
        "16,384 维",
        "2,100,000 个非零项",
        "AI 在线请求未在测试中执行",
        "不是跨三个周报产物的强事务",
    ):
        assert statement in text

    for obsolete in (
        "20,000 条高重叠记录",
        "畸形 IPv6 URL 的公开错误文案仍可能不一致",
        "provider 字段尚未统一做空白/控制字符归一化",
        "无效 `delete-url` 仍可能显示 traceback",
    ):
        assert obsolete not in text


def test_readme_matches_strict_config_tombstone_approval_and_evidence_contracts() -> None:
    text = _readme()

    for statement in (
        "带引号的 `\"false\"` 会被拒绝",
        "Issue Form 不会自动添加 `source-link`",
        "维护者审核通过后",
        "不同规范 URL",
        "独立公开来源文档",
        "主题 ID 使用稳定语义指纹",
        "Asia/Shanghai 日历日期",
        "同一观察身份按首次写入保留",
        "GitHub mention",
    ):
        assert statement in text


def test_test_suite_socket_guard_blocks_real_ip_connections() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        with pytest.raises(RuntimeError, match="network access is disabled"):
            client.connect(("127.0.0.1", 9))


def test_example_configs_are_conservative_and_keep_real_stop_switch() -> None:
    keywords = yaml.safe_load((ROOT / "config/keywords.yml").read_text(encoding="utf-8"))
    audience = yaml.safe_load((ROOT / "config/audience.yml").read_text(encoding="utf-8"))
    compliance = yaml.safe_load(
        (ROOT / "config/compliance.yml").read_text(encoding="utf-8")
    )

    assert keywords == {
        "topics": ["内容选题方法", "小微商家获客", "职业技能学习", "服务业客户沟通"],
        "exclude_terms": ["招聘", "破解版", "保证收益", "一夜暴富"],
        "max_queries_per_day": 12,
    }
    assert audience == {
        "audiences": ["正在比较学习路径的成年人", "需要改善公开内容表达的小微经营者"],
        "conversion_paths": ["领取公开信息核对清单", "预约人工咨询（不承诺结果）"],
    }
    assert compliance == {
        "allowed_hosts": ["www.xiaohongshu.com"],
        "title_max_chars": 180,
        "snippet_max_chars": 500,
        "retention_days": 90,
        "collection_enabled": True,
    }
