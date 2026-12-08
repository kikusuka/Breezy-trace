# ADR-004: View models for TUI screens (retroactive)

## Context

The TUI renders many screens (lobby, overview/resume, journal, standup,
search, metrics). Early screens built their display data inline in widget
code, which made ordering, filtering and "why" text impossible to test
without a running app.

## Options

- **Build display data inside widgets** — rejected: untestable logic mixed
  with rendering; every ordering change needed a pilot test.
- **Pure view-model functions in `core/` consumed by screens** — chosen
  (shipped in M6/M19 and extended since).

## Decision

- Display shaping lives in pure functions under `breezy_trace.core`
  (`resume.build_resume`, `resume.next_up_items`, `series`, `lobby`
  helpers): they take store rows and settings, return plain dataclasses,
  and never touch Textual or the database directly.
- Screens/widgets render the view model; they do not re-derive ordering,
  reasons or counts.
- View models are unit-tested without a pilot; snapshots only prove pixels.

## Consequences

- "Why" explanations (M19 next-up) and review reports (M20) are testable
  pure logic shared by TUI and CLI — the CLI prints the same view model,
  so the two surfaces cannot drift.
- New screens should follow the same split: gather in core/services,
  render in ui.
