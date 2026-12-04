# ADR-002: Events table and provenance

Status: accepted (milestone M3)

## Context

The product promise is "where you left off", and the multi-agent persona
needs one memory every agent can read — including *who* did what. Today the
database holds notes, tasks, decisions, visits and agent/file metadata in
separate tables with no shared timeline and no record of whether a human, Git,
or an agent produced an entry. The roadmap calls for an append-only `events`
table with provenance, backfilled from existing data, written by every
mutating operation, with a read API. M24 will surface provenance and
soft-delete in the UI; M3 builds the foundation.

## Options

1. **Derive the timeline at read time** by UNION-ing the existing tables.
   No migration, but every reader re-implements joins, ordering and source
   labelling, and there is nowhere to put events that have no home table
   (visits ended, future agent writes).
2. **Replace the tables with events only.** One source of truth, but notes,
   tasks and decisions are the *editable* truth today; migrating them now
   would touch every reader and writer for no user-visible gain.
3. **Append-only `events` table alongside the existing tables.** The tables
   stay the editable truth; every mutation also appends an event. Reads that
   need a timeline use `events`; CRUD keeps using the tables.

## Decision

Option 3.

- Schema v6 adds `events(id, project_id, ts_utc, kind, source, ref, title,
  body, meta_json, deleted_at)` with indexes on `(project_id, ts_utc)` and
  `(project_id, kind)`. `deleted_at` exists now so M24 can soft-delete
  agent-written entries without another migration; `list_events` already
  filters it out unless asked.
- `source` is one of `human:tui`, `human:cli`, `git`, `agent:<client>`,
  `system`, enforced by `record_event`. `JournalStore` takes a `source`
  (default `human:cli`); the TUI passes `human:tui`. `visits` records
  open/close events sourced `human:tui` from the app.
- Backfill runs inside the v6 migration: notes → `note`, tasks → `task`
  (plus a completion event for done tasks), decisions → `decision`, visits →
  `visit` open/close pairs. Backfilled rows get `source = 'system'` and
  `meta_json = {"backfilled": true}` because the original writer is
  unknowable — honest provenance beats a guess.
- The v6 migration is the first to take a **pre-migration automatic backup**
  (`backup_database` to `<name>.backup-v<old>-to-v<new>-<UTC stamp>.sqlite3`
  beside the database). This becomes the pattern for all future migrations.
- `events.record_event` accepts an open connection so journal/visit writes
  append their event in the same transaction as the row they describe.

## Consequences

- The timeline is append-only and cheap to read; nothing existing changes
  shape, so M4's app split and M9's JSON modes can adopt it incrementally.
- Every current writer is covered; future writers (Git hooks M18, agent
  writes M25) only need to call `record_event`.
- Backfilled events are marked, so the UI can label them honestly later.
- `events` grows unboundedly like the other tables; retention policy can be
  decided when volume matters (M28+).

## Actions

- M17 FTS5 will index `events` with the other text tables.
- M24 adds soft-delete (`deleted_at`) writes and undo, and source badges.
- M25 MCP writes must pass `source = "agent:<client>"` and stay opt-in.
