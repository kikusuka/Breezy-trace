# ADR-003: Time handling — UTC storage, local display, visits

Status: accepted (milestone M2)

## Context

Breezy Trace stores timestamps as TEXT in SQLite (`created_at`, `observed_at`,
`last_opened_at`, and friends) and showed them inconsistently: raw ISO strings,
`value[:10]` date slices, `value[:19]` truncations, and one-off `strftime`
labels. The product promise needs "where you left off" answers like
"3 days ago · Tue 14:20", which requires one shared model. The roadmap also
needs per-open visit records (`visits` table) to power welcome-back flows.

## Options

1. **Keep ISO strings, add a display helper only.** Cheapest, but every caller
   keeps choosing its own slice/format; naive vs aware strings stay ambiguous.
2. **Store epoch seconds.** Compact and unambiguous, but hurts readability of
   the database, complicates migrations, and breaks the existing ISO data.
3. **UTC ISO-8601 storage + one core time module + a visits table.**
   Storage stays human-readable and matches every existing row; display rules
   live in exactly one place.

## Decision

Option 3.

- `breezy_trace.core.time` is the single home for time logic. It imports
  nothing from services or UI (core layering rule).
- **Storage:** timezone-aware UTC ISO-8601 strings via `iso_utc(utc_now())`.
  Naive legacy values are read as UTC by `parse_timestamp`.
- **Display:** `format_when(ts, now, tz)` renders local time as
  "just now" / "N min ago" / "N hours ago" / "yesterday HH:MM" /
  "N days ago · Day HH:MM" / "12 Oct" / "12 Oct 2025". Future times mirror
  the relative forms ("in 5 min") and fall back to the date beyond a day.
  `format_detail` gives full local ISO plus UTC for tooltips; `format_date`
  covers day-precision values.
- **Visits:** schema v5 adds `visits(id, project_id, opened_at_utc,
  closed_at_utc)`. A visit opens when a project page is rendered and closes
  on return to the lobby, project switch, or quit. `projects.last_opened_at`
  is kept as the denormalised sort key it already was.
- **Crash handling:** a visit still open when the next visit for the same
  project begins is closed at the new visit's `opened_at` — the best bound
  available. Visit writes never block quitting.

## Consequences

- Every date on screen is now local, relative-plus-absolute, and testable
  with a fixed `now`.
- `visits` is append-friendly and feeds M6 (welcome-back) and later the
  events timeline (M3) without another migration.
- Display strings are English-only and locale-independent (`strftime`-free
  for the relative forms); localisation, if ever wanted, is a copy-layer
  change.
- `metrics.describe_elapsed`/`relative_days` remain for their existing
  callers/tests; new code uses `format_when`.

## Actions

- M3 backfills `events` from journal/tasks/decisions and can join `visits`
  for provenance.
- M6 Resume v2 should read `visits` for "last here" and keep passing the
  app's injected `now` into `format_when`.
- If agents need machine times, expose `format_detail`/ISO via the JSON
  modes (M9), not the TUI strings.
