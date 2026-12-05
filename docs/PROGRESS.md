# Progress

## Current state

- [x] M0 — Baseline audit and scaffolding (ready for maintainer review on `m00-baseline-and-scaffolding`).
- [x] M1 — Copy centralisation and tone (ready for maintainer review on `m01-copy-centralisation-and-tone`).
- [x] M2 — Time (ready for maintainer review on `m02-time`).
- [x] M3 — Events and provenance (ready for maintainer review on `m03-events-provenance`).
- [x] M4 — Layered package split (ready for maintainer review on `m04-ui-layering-split`).
- [x] M5 — Design system (merged via PR #45; follow-ups #46 footer polish, #47 theme identity, #48 intro splash).
- [ ] M6 — Resume v2 view model and welcome-back/timeline preview (ready for maintainer review on `m06-resume-v2`).

## M0 notes

M0 adds the operating agreement and planning/design/testing/accessibility documentation, two 120×40 baseline SVGs, and the initial audit. The audit was run with `BREEZY_TRACE_DATA_DIR=C:\Temp\breezy-trace-m0-audit-data-20261203`.

The initial fresh full suite completed on 2026-12-03 with `257 passed, 3 skipped, 2 failed`. The failures were `tests/test_app.py::test_adding_a_plain_folder_offers_to_create_a_repository` and `tests/test_developer_tools.py::test_open_from_explorer_reuses_registers_or_asks_before_initialising`: an accidental ancestor Git repository rooted at a home folder prevented an ordinary child folder from being offered the safe initialise flow. With maintainer approval, M0 includes a minimal correction and deterministic regression test. The final fresh full suite completed with `260 passed, 3 skipped`.

Remote main was `1a033c2` when this branch was created. Open pull requests observed during M0 were #19 (home picker), #18 (UI refresh), #28 (publish action), #34 and #35 (dependency updates); none were modified.

## M1 notes

M1 adds `breezy_trace.copy` as the central catalogue for shared navigation, palette, Help, dialog, welcome, intro, and action-feedback copy. Rendering modules keep only live project/Git/journal values and combine them with templates from the catalogue. `tests/test_copy.py` checks voice rules, retained Help sections/actions, and prevents these shared surfaces from drifting back into renderer modules. No layout or data behavior changes are intended. Fresh verification completed with `263 passed, 3 skipped`; Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.

## M2 notes

M2 adds `breezy_trace.core.time` (the first module in the future `core` package): UTC ISO-8601 storage helpers plus `format_when`/`format_detail`/`format_date` local display per ADR-003 (`docs/adr/003-time-handling.md`). Schema v5 adds the `visits` table; a visit opens while a project page is on screen and closes on lobby return, project switch, or quit, with stale open visits repaired on the next begin. All user-facing dates in the TUI and CLI now render through the formatter. `tzdata` was added to the dev extras (Windows only) so IANA timezone tests run on Windows. Fresh verification in a new venv completed with `301 passed, 3 skipped`; Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.

## M3 notes

M3 adds the append-only `events` table (schema v6) and the `breezy_trace.events` read/write API per ADR-002 (`docs/adr/002-events-and-provenance.md`). `record_event` enforces the provenance sources (`human:tui`, `human:cli`, `git`, `system`, `agent:<client>`) and can join the caller's transaction; `list_events` filters by project, kind and source and already honours `deleted_at` for M24 soft-delete. Journal writes (notes, tasks including completion, decisions) and visit open/close/auto-close now append events inside the same transaction as the row they describe; the TUI passes `human:tui` and the CLI defaults to `human:cli`. The v6 migration backfills events from existing notes, tasks (creation plus completion), decisions and visits, honestly marked `source='system'` with `meta_json.backfilled=true`, and every pending migration now takes an automatic pre-migration backup (`<name>.backup-v<old>-to-v<new>-<UTC stamp>` beside the database). Fresh verification in a new venv completed with `312 passed, 3 skipped`; Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.

## M6 notes

M6 implements the Resume v2 view model per UX-SPEC 6.3 and ADR-004's pure-view-model direction. `breezy_trace.core.resume` is a new pure module: `ResumeInput` carries everything the screen gathers (visit times, last note, since-last-opened Git digest, open tasks, timeline rows, working-tree counts, detected commands) and `build_resume(data, now)` derives a render-ready `ResumeVM` — welcome-back block, ≤3 next-up items with reasons, bounded timeline preview, working tree, run-here. No widgets, I/O or clock reads inside the model, so `tests/test_resume_vm.py` covers it deterministically. `ui/screens/overview.py` was rewritten as gather → `build_resume` → styled render in the two-column hero layout (welcome-back/next-up/working-tree/run-here left, timeline + recent commits right); the old `_append_digest` helper in `parts.py` is gone. Timeline rows come from the `events` table via `timeline_row_from_event` with kind glyphs and provenance badges (`you`/`cli`/`git`/`system`/`agent:*`). First-visit shows "First time in this project. Press n to leave a note."; no remote shows "Local only"; Git-unavailable shows a calm error with `r` to retry. The next-up rules are a placeholder (oldest open tasks) until the M19 engine. The huge-repo progress line from the spec is not yet implemented — gathering is still synchronous inside the async render worker. Snapshot `test_snapshot_overview` regenerated for the new layout.

## M5 notes

M5 implements the design-system foundation per `docs/DESIGN-SYSTEM.md`. `ui/theme.py` became the `ui/theme/` package: `__init__.py` holds the four themes (`sky`, `midnight`, new `contrast` and `mono`) and the extended colour roles (`accent`, `agent`, `warning` added to every palette); `glyphs.py` holds the named `GLYPHS` table with `full`/`basic`/`ascii` variants selected by `BREEZY_TRACE_GLYPHS` (`TERM=dumb` → `ascii`, classic Windows console → `basic`); `color.py` has the WCAG luminance/contrast maths. `NO_COLOR` or `TERM=dumb` forces `mono` inside `apply_theme`. `visuals.py` and every screen now take glyphs from the table instead of literals. Reduced motion: `BREEZY_TRACE_REDUCE_MOTION=1` or `breezy-trace config motion off` skips the intro (alongside `--no-intro`), and the Settings tab shows theme/motion/glyph info. `fit()` in `ui/text.py` truncates and pads by display cell width. `tests/test_theme_contrast.py` asserts ≥4.5:1 for text roles and ≥3:1 for borders against all three backgrounds in all four themes (`faint` ≥3:1 as decoration-only); failing pairs were adjusted and the changes are recorded in DESIGN-SYSTEM.md — `sky` needed the most darkening because its mid-blue background left little headroom. Theme cycling tests were updated for four themes and the settings snapshot regenerated. Fresh verification in a new venv completed with `346 passed, 3 skipped` (349 collected, 13 text snapshots included); Ruff, build, twine check, clean-wheel `--version`, and clean-wheel `--self-test` also passed.

## M4 notes

M4 splits the flat `breezy_trace` package into layers per ADR-001 (`docs/adr/001-layering-and-package-split.md`): `core` (models, database, config, time, events, series, backup), `services` (registry, journal, git, metrics and the rest of the domain logic), `ui` (Textual app split into `app.py` shell plus `actions.py`, `render.py`, `state.py`, `text.py`, `views.py`, `widgets.py`, `screens/`), and `cli` (entry point plus prompt helper). `TraceApp` keeps its behaviour; view builders live in `ui/screens/*` mixins and palette/help actions in `ui/actions.py`. `bucket_days`/`rebucket` moved to `core/series.py`; backup helpers to `core/backup.py`. Before moving, 13 text screen snapshots were captured in `tests/test_snapshots.py` (syrupy `SingleFileSnapshotExtension`, volatile paths masked) and re-verified after the split — rendering is unchanged. `tests/test_layering.py` enforces the import rules mechanically. Fresh verification in a new venv completed with `327 passed, 3 skipped` (13 text snapshots included); Ruff, build, twine, clean-wheel `--version`, and clean-wheel `--self-test` also passed.
