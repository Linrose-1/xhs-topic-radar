import re
from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
ISSUE_FORM = ROOT / ".github" / "ISSUE_TEMPLATE" / "submit-link.yml"
FULL_SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def _load(name: str) -> tuple[dict, dict]:
    document = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    # PyYAML 1.1 resolves the unquoted GitHub Actions key `on` as True.
    trigger = document.get("on", document.get(True))
    assert isinstance(trigger, dict)
    return document, trigger


def _steps(document: dict) -> list[dict]:
    job = next(iter(document["jobs"].values()))
    return job["steps"]


def _named_step(document: dict, name: str) -> dict:
    return next(step for step in _steps(document) if step.get("name") == name)


def test_workflow_triggers_permissions_and_actions_are_least_privilege() -> None:
    expected = {
        "collect.yml": ("30 8 * * *", {"contents": "write", "issues": "read"}),
        "weekly-report.yml": (
            "0 9 * * 1",
            {"contents": "write", "issues": "write"},
        ),
    }

    concurrency_groups = set()
    for filename, (cron, permissions) in expected.items():
        document, trigger = _load(filename)
        assert trigger["schedule"] == [
            {"cron": cron, "timezone": "Asia/Shanghai"}
        ]
        assert "workflow_dispatch" in trigger
        assert document["permissions"] == permissions
        assert document["concurrency"]["cancel-in-progress"] is False
        concurrency_groups.add(document["concurrency"]["group"])

        uses = [step["uses"] for step in _steps(document) if "uses" in step]
        assert uses
        assert all(FULL_SHA.fullmatch(action) for action in uses)
        checkout = next(step for step in _steps(document) if step.get("uses", "").startswith("actions/checkout@"))
        assert checkout["with"] == {
            "fetch-depth": 0,
            "persist-credentials": False,
            "ref": "${{ github.event.repository.default_branch }}",
        }

    # Both workflows commit to the default branch, so they must share one lock.
    assert concurrency_groups == {"xhs-radar-default-branch"}


def test_daily_export_is_file_only_input_to_the_strict_manual_parser() -> None:
    document, _ = _load("collect.yml")
    export = _named_step(document, "Export manually submitted links")
    command = export["run"]

    assert command.strip() == (
        "gh issue list --label source-link --state open "
        "--json number,title,body,createdAt > data/manual/issues.json"
    )
    assert export["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert "eval" not in command
    assert "${{" not in command

    collect = _named_step(document, "Collect public signals")
    assert collect["run"].strip() == "xhs-radar collect --root ."
    assert collect["env"] == {
        "BRAVE_SEARCH_API_KEY": "${{ secrets.BRAVE_SEARCH_API_KEY }}"
    }
    assert "data/manual/issues.json" in (ROOT / ".gitignore").read_text(
        encoding="utf-8"
    ).splitlines()


def test_public_submission_does_not_grant_the_maintainer_approval_label() -> None:
    form = yaml.safe_load(ISSUE_FORM.read_text(encoding="utf-8"))
    document, _ = _load("collect.yml")
    export = _named_step(document, "Export manually submitted links")

    assert "source-link" not in form.get("labels", [])
    assert "--label source-link" in export["run"]
    assert document["permissions"] == {"contents": "write", "issues": "read"}


def test_daily_label_preflight_fails_safely_before_issue_export() -> None:
    document, _ = _load("collect.yml")
    steps = _steps(document)
    preflight = _named_step(document, "Verify source-link label")
    export = _named_step(document, "Export manually submitted links")
    command = preflight["run"]

    assert steps.index(preflight) < steps.index(export)
    assert document["permissions"] == {"contents": "write", "issues": "read"}
    assert preflight["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert (
        "gh label list --limit 1000 --json name "
        '> "$RUNNER_TEMP/source-link-labels.json"'
    ) in command
    assert "json.load" in command
    assert 'item.get("name") == "source-link"' in command
    assert "file=sys.stderr" in command
    assert "source-link label is missing" in command
    assert "Settings > Issues > Labels" in command
    assert "raise SystemExit(1)" in command
    assert "gh label create" not in command
    assert "--jq" not in command
    assert "eval" not in command
    assert "$(" not in command


def test_weekly_schedule_is_offline_and_ai_requires_explicit_dispatch_opt_in() -> None:
    document, trigger = _load("weekly-report.yml")
    dispatch = trigger["workflow_dispatch"]
    assert dispatch["inputs"]["use_ai"] == {
        "description": "Enable optional AI wording enhancement",
        "required": False,
        "type": "boolean",
        "default": False,
    }

    offline = _named_step(document, "Generate deterministic report")
    assert "--no-ai" in offline["run"]
    assert "OPENAI_API_KEY" not in offline.get("env", {})
    assert "inputs.use_ai" in offline["if"]
    assert "!" in offline["if"]

    ai = _named_step(document, "Generate AI-enhanced report")
    assert "--ai" in ai["run"]
    assert ai["env"]["OPENAI_API_KEY"] == "${{ secrets.OPENAI_API_KEY }}"
    assert "github.event_name == 'workflow_dispatch'" in ai["if"]
    assert "inputs.use_ai" in ai["if"]

    optional_install = _named_step(document, "Install optional AI dependencies")
    assert optional_install["if"] == ai["if"]
    assert ".[ai]" in optional_install["run"]


def test_weekly_date_and_issue_key_are_computed_in_shanghai_without_shell_eval() -> None:
    document, _ = _load("weekly-report.yml")
    metadata = _named_step(document, "Compute trusted report metadata")
    workflow_text = (WORKFLOWS / "weekly-report.yml").read_text(encoding="utf-8")

    assert "ZoneInfo(\"Asia/Shanghai\")" in metadata["run"]
    assert "date.fromisoformat" in metadata["run"]
    assert "isocalendar" in metadata["run"]
    assert "GITHUB_OUTPUT" in metadata["run"]
    assert "date -u" not in workflow_text
    assert "eval" not in workflow_text
    assert "--jq" not in workflow_text
    assert "$(gh " not in workflow_text

    find_issue = _named_step(document, "Find existing weekly issue")
    assert "> \"$RUNNER_TEMP/weekly-issues.json\"" in find_issue["run"]
    assert "json.load" in find_issue["run"]
    assert "item.get(\"title\") == title" in find_issue["run"]
    assert "issue_number=" in find_issue["run"]

    create = _named_step(document, "Create weekly issue")
    update = _named_step(document, "Update weekly issue")
    for step in (create, update):
        assert "--body-file \"$REPORT_PATH\"" in step["run"]
        assert "> \"$RUNNER_TEMP/issue-result.txt\"" in step["run"]
    assert "weekly-report label is missing" in _named_step(
        document, "Verify weekly-report label"
    )["run"]


def test_commit_steps_rebase_and_retry_without_persisted_credentials_or_force() -> None:
    for filename, step_name in (
        ("collect.yml", "Commit collected data"),
        ("weekly-report.yml", "Commit weekly reports"),
    ):
        document, _ = _load(filename)
        step = _named_step(document, step_name)
        command = step["run"]

        assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
        assert step["env"]["TARGET_BRANCH"] == (
            "${{ github.event.repository.default_branch }}"
        )
        assert "git fetch origin \"$TARGET_BRANCH\"" in command
        assert "git rebase \"origin/$TARGET_BRANCH\"" in command
        assert "git rebase --abort" in command
        assert "git push origin \"HEAD:$TARGET_BRANCH\"" in command
        assert "for attempt in 1 2 3" in command
        assert "GIT_ASKPASS" in command
        assert "force" not in command.lower()
        assert "GH_TOKEN}@" not in command


def test_action_dependency_constraints_and_secret_references_are_safe() -> None:
    constraints = WORKFLOWS / "constraints.txt"
    pins = [
        line
        for line in constraints.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert pins
    assert all(re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+", pin) for pin in pins)
    assert "narwhals==2.24.0" in pins

    combined = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(WORKFLOWS.glob("*.yml"))
    )
    assert "PIP_CONSTRAINT: .github/workflows/constraints.txt" in combined
    assert "--no-build-isolation" in combined
    assert not re.search(
        r"(?:BRAVE_SEARCH_API_KEY|OPENAI_API_KEY)\s*:\s*(?!\$\{\{ secrets\.)\S+",
        combined,
    )
