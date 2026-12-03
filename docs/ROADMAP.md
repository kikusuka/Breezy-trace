# Breezy Trace roadmap

## Product promise

Open any project and know in ten seconds where you left off and what to do next.

## Principles

Trace is local-first, private, read-only with respect to Git by default, calm, evidence-led, accessible, and useful to both people and agents. Timestamps are stored as UTC ISO-8601 and displayed in local time. Network access is explicit only.

## Milestones

### Q1 — foundations and where you left off

- M0: baseline audit and scaffolding.
- M1: centralise UI copy and add copy linting.
- M2: UTC/local time model, display formatter, and visits.
- M3: append-only events and provenance.
- M4: split the UI into layered core/services/ui modules with snapshots before the move.
- M5: tokens, glyph sets, four themes, no-colour/reduced-motion support, display-width fitting, and contrast tests.
- M6: Resume v2 view model and welcome-back/timeline preview.
- M7: Lobby v2 with where-left-off, sort/filter, cache-first loading, and staleness.
- M8: one keymap powering navigation, footer, help, and palette.
- M9: plain and versioned JSON modes.
- M10: packaged demo workspace and first-run tour.
- M11: Settings v2 and validated configuration.

### Q2 — memory that connects

M12 Focus; M13 commit-focus links; M14 Tasks v2; M15 Decisions v2; M16 Notes v2; M17 FTS5 search; M18 opt-in Git hooks; M19 explainable next-up; M20 standup/weekly review; M21 secret guard and export redaction.

### Q3 — agents

M22 Handoff v2; M23 read-only MCP; M24 provenance in the UI; M25 opt-in MCP writes; M26 documented metadata-only agent discovery; M27 safe context-file generator.

### Q4 — code intelligence and 1.0

M28 incremental indexing; M29 impact; M30 test-run memory; M31 opt-in remote-only projects; M32 reach/doctor; M33 distribution; M34 docs/community; M35 hardening; M36 1.0 stability promise and release candidate.

## Milestone M0

Create the governing documentation, critique current screens using exported SVGs and temporary data, measure accessibility, and record concrete fixes. M0 does not redesign product behavior; an approved minimal correction may be included when it is required to make existing verification reliable.

## ADR schedule

Before or with the milestone that needs it: layering (001), events/provenance (002), time (003), view models (004), FTS5 (005), MCP (006), hooks (007), updater (008), code signing (009), remote-only projects (010), JSON stability (011), and dependency policy (012).
