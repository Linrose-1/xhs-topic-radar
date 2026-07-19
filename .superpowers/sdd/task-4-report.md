# Task 4: Manual CSV and GitHub Issue Import Report

## Delivered

- Added `load_manual_csv()` and `load_issue_export()` in `xhs_radar.manual`.
- Both importers use `CompliancePolicy` and `build_record`; consequently submitted URLs are canonicalized, limited to the exact allowlist, and all title/note/query text is whitespace-normalized and bounded before a `SearchRecord` is returned.
- Importers do not fetch submitted URLs or issue pages. They read only a local CSV or the exported `gh issue list` JSON file.
- Invalid/missing files, malformed JSON, non-object issue entries, invalid hosts, invalid dates, and incomplete rows are skipped safely. Records are deduplicated by canonical URL.
- Added the `source-link` GitHub Issue Form. Its generated headings are `URL`, `Keyword`, and `Note`, which normalize to the parser's `url`, `keyword`, and `note` keys.
- Added a fixture for exported issues and a placeholder directory for manual submissions.

## TDD record

1. RED: added `tests/test_manual.py` covering canonical duplicate CSV rows, invalid host/date/missing fields, Issue Form body parsing, duplicate Issue URLs, malformed Issue rows, and invalid JSON.
2. RED observed with `.venv-copies/bin/python -m pytest tests/test_manual.py -v`: collection failed with `ModuleNotFoundError: No module named 'xhs_radar.manual'`, the expected missing-module failure.
3. GREEN: implemented the smallest local-file parsers and compliance-bound record construction.
4. GREEN verified: manual suite passed 4/4.

## Verification

- `.venv-copies/bin/python -m pytest tests/test_manual.py -v` — 4 passed.
- `.venv-copies/bin/python -m pytest -v` — 25 passed.
- Issue Form YAML parsed successfully; it has the required `source-link` label and headings `URL`, `Keyword`, `Note`.
- `git diff --check` — clean.

## Self-review

No blocking findings. The implementation has no shell execution or interpolation, no network/page fetch behavior, and routes all untrusted text through `build_record`. The repository's normal `.venv/bin/python` is missing; verification used the existing working `.venv-copies/bin/python` instead.

## Fix Report

- Fixed the optional CSV `note` field by passing `row.get("note", "")` to `_record()`, so it reaches `build_record()` as the `snippet` while absent columns remain valid.
- Added regressions for a CSV schema with no `note` column and for valid JSON roots that are not lists (`{}`, `null`, and a string), which must return `[]`.
- RED: `.venv-copies/bin/python -m pytest tests/test_manual.py -v` — `1 failed, 5 passed`; `test_manual_csv_accepts_missing_optional_note_column` returned zero records before the CSV default was applied.
- GREEN: `.venv-copies/bin/python -m pytest tests/test_manual.py -v` — `6 passed in 0.02s`.
- Full suite: `.venv-copies/bin/python -m pytest -v` — `27 passed in 0.08s`.
- `git diff --check` — clean.
- Commit: `fix: accept optional manual CSV notes`.
