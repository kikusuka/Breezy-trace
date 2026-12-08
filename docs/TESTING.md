# Testing strategy

Use many unit tests for view models, parsing, time, contrast, copy, and display width; integration tests with real temporary Git repositories and SQLite; and a smaller number of Textual Pilot journeys and self-test coverage. All tests use a temporary `BREEZY_TRACE_DATA_DIR` and monkeypatch `Path.home()` where needed.

Every changed screen gets snapshots for `sky`, `midnight`, `contrast`, and `mono` at widths 60, 100, and 140. Snapshot tests must freeze the app clock (`TraceApp(now=...)`, see `_app_clock()` in `tests/test_snapshots.py`) so relative-time text can never drift across a minute boundary mid-test — that drift was the root cause of the recurring `test_snapshot_search` scrollbar flake. Test parsers and `fit()` with property tests when Hypothesis is introduced. Use `threading.Event` and fakes for concurrency; never wall-clock thresholds. Test paths with spaces/non-ASCII, long paths, CRLF, case-insensitive behavior, read-only folders, and unavailable Git.

CI gains coverage ratcheting without lowering its baseline. The full suite is run in a brand-new environment created with `pip install -e ".[dev]"`; build verification includes `python -m build`, `twine check`, and a clean wheel install running `--version` and `--self-test`.
