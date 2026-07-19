# Task 6 Report: Daily Collection Orchestrator and CLI

## Delivered

- Added bounded topic query construction and the `run_collection` orchestrator.
- Integrated the existing policy, configuration, Brave provider protocol, manual CSV/issue imports, and JSONL storage interfaces.
- Added `collect` and `delete-url` CLI commands without any direct Xiaohongshu transport.
- `collection_enabled: false` exits successfully before provider creation or calls.
- `delete-url` normalizes the supplied URL and writes only the removed-record count to stdout.

## Verification

- Red: `/tmp/xhs-radar-test-venv-2/bin/python -m pytest tests/test_collect.py -v` failed during collection because `xhs_radar.collect` did not exist.
- Green: `/tmp/xhs-radar-test-venv-2/bin/python -m pytest tests/test_collect.py -v` passed: 4 tests.
- Full suite: `/tmp/xhs-radar-test-venv-2/bin/python -m pytest -v` passed: 46 tests.
- Static checks: `/tmp/xhs-radar-test-venv-2/bin/python -m compileall -q src` and `git diff --check` completed without output.

## Self-review

- Provider calls are bounded by `max_queries_per_day`; no fallback or page-fetching path exists.
- The CLI checks the collection policy before reading the API key, and the missing-key error names only the required variable.
- Command arguments are parsed and passed as Python values; they are never interpolated into a shell command.
