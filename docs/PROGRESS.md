# Progress

## Current state

- [x] M0 — Baseline audit and scaffolding (ready for maintainer review on `m00-baseline-and-scaffolding`).
- [x] M1 — Copy centralisation and tone (ready for maintainer review on `m01-copy-centralisation-and-tone`).
- [x] M2 — Time (ready for maintainer review on `m02-time`).

## M0 notes

M0 adds the operating agreement and planning/design/testing/accessibility documentation, two 120×40 baseline SVGs, and the initial audit. The audit was run with `BREEZY_TRACE_DATA_DIR=C:\Temp\breezy-trace-m0-audit-data-20261203`.

The initial fresh full suite completed on 2026-12-03 with `257 passed, 3 skipped, 2 failed`. The failures were `tests/test_app.py::test_adding_a_plain_folder_offers_to_create_a_repository` and `tests/test_developer_tools.py::test_open_from_explorer_reuses_registers_or_asks_before_initialising`: an accidental ancestor Git repository rooted at a home folder prevented an ordinary child folder from being offered the safe initialise flow. With maintainer approval, M0 includes a minimal correction and deterministic regression test. The final fresh full suite completed with `260 passed, 3 skipped`.

Remote main was `1a033c2` when this branch was created. Open pull requests observed during M0 were #19 (home picker), #18 (UI refresh), #28 (publish action), #34 and #35 (dependency updates); none were modified.

## M1 notes

M1 adds `breezy_trace.copy` as the central catalogue for shared navigation, palette, Help, dialog, welcome, intro, and action-feedback copy. Rendering modules keep only live project/Git/journal values and combine them with templates from the catalogue. `tests/test_copy.py` checks voice rules, retained Help sections/actions, and prevents these shared surfaces from drifting back into renderer modules. No layout or data behavior changes are intended. Fresh verification completed with `263 passed, 3 skipped`; Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.

## M2 notes

M2 adds `breezy_trace.core.time` (the first module in the future `core` package): UTC ISO-8601 storage helpers plus `format_when`/`format_detail`/`format_date` local display per ADR-003 (`docs/adr/003-time-handling.md`). Schema v5 adds the `visits` table; a visit opens while a project page is on screen and closes on lobby return, project switch, or quit, with stale open visits repaired on the next begin. All user-facing dates in the TUI and CLI now render through the formatter. `tzdata` was added to the dev extras (Windows only) so IANA timezone tests run on Windows. Fresh verification in a new venv completed with `301 passed, 3 skipped`; Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.
