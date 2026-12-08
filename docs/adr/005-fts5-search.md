# ADR-005: FTS5 for journal search (retroactive)

## Context

Cross-project search (M17) replaced substring `LIKE` scans — no ranking,
no phrase/prefix semantics, no filters — with a real full-text index. The
journal is the product's core memory, so search quality is a headline
feature, not a nice-to-have.

## Options

- **External search engine / embedding index** — rejected: adds a
  dependency, a daemon or a model, and breaks the local-first, zero-server
  promise.
- **SQLite FTS5 virtual table inside the existing database** — chosen.

## Decision

- `search_fts` (schema v12) indexes `title`/`body` per journal document
  (`note`/`task`/`decision`) with `kind`, `ref`, `project_id`, `status`,
  `created_at` stored UNINDEXED for filtering.
- The index is maintained **inside the same transaction** as every journal
  write (`JournalStore._fts_sync`), so it cannot drift silently;
  `search --rebuild` repairs drift on demand.
- Queries become ANDed quoted prefix terms ranked by `bm25` with a title
  boost; punctuation-only queries and builds without the FTS5 module fall
  back to the original `LIKE` scan with identical filters.
- The `projects` JOIN hides index rows for unregistered projects, so
  `unregister` stays honest without touching the index.

## Consequences

- No new runtime dependency (FTS5 ships with SQLite); the only cost is a
  slightly larger database file.
- Search semantics are now a contract: prefix terms, AND semantics, bm25
  ranking — changes to them are user-visible and need tests.
- FTS5-less Python builds degrade gracefully rather than failing.
