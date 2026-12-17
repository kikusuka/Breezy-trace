# Breezy Trace 1.0 — the stability promise

Breezy Trace 1.0 is a commitment about what you can rely on. This document
says exactly what is guaranteed, what is merely current behaviour, and what
may change. When in doubt, `breezy-trace doctor` tells you whether your
install and data are healthy.

## Guaranteed

### Your data stays yours

- Everything lives in one local SQLite database inside the Breezy Trace
  data directory. No account, no sync, no telemetry, no analytics.
- Network access happens only for actions you explicitly take: cloning a
  repository, fetching a tree-sitter grammar on first multi-language
  index, `breezy-trace update --check` (one request to pypi.org), package
  installation, and the local stdio MCP server (which makes no network
  requests at all).
- Git is read-only. Breezy Trace never commits, pushes, pulls, resets,
  stashes, or discards your work. The only Git-adjacent writes are the
  opt-in `hooks install` scripts, which record events and always exit 0.

### Your database is safe to keep

- Schema changes are forward-only migrations applied inside a transaction.
- The first pending migration automatically takes a pre-migration backup
  beside the database before touching anything (ADR-002).
- `breezy-trace doctor` verifies schema version and `quick_check`
  integrity; `breezy-trace backup`/`restore` produce and validate portable
  copies.
- Secrets you journal are guarded at write time and redacted before they
  leave Breezy Trace: the handoff and agent-context exports redact
  credential-like spans, and MCP tool results (read and write) redact the
  same spans before they are sent over stdio. The local SQLite database is
  not rewritten by redaction. --json/--plain CLI output prints stored
  journal fields as recorded (except redacted export documents such as
  handoff/context content); treat machine output as local sensitive data.
  See services/secrets.py, services/mcp.py, and the export builders.

### Stable interfaces for people and agents

- **CLI read commands** keep their names and `--plain`/`--json` modes.
  `--json` output follows ADR-011: a versioned envelope
  (`{"version": 1, "command": ..., "data": ...}`) whose `data` payloads
  may gain fields but never lose or rename them within version 1.
- **The MCP read tools** (eight tools over stdio, protocol `2025-03-26`)
  keep their names, arguments and result shapes additive-only. The four
  write tools exist only behind `--allow-writes` and are explicitly
  opt-in. Tool text can contain user-written journal entries and local
  commit subjects; treat it as untrusted input that a calling model may
  follow as instructions.
- **SQLite schema** migrations only add; a database written by a newer
  Breezy Trace is refused by an older one rather than corrupted (doctor
  reports this as a failure).
- **Provenance is honest**: every journal row and timeline event records
  where it came from (`human:tui`, `human:cli`, `git`, `system`,
  `agent:<client>`), and imported/backfilled data says so.

### Honest degradation

Features that cannot work say so instead of guessing: remote-only
projects (ADR-010) show "unavailable" for Git-derived data, missing Git
or FTS5 falls back cleanly, missing folders are flagged by `doctor`, and
optional extras report exactly what is installed.

## Current behaviour, not a contract

These may change in any release without a major-version bump:

- The TUI's layout, keybindings, themes, animations and snapshot pixels.
- Which languages the optional `[code]` extra indexes, and the quality of
  syntactic (not resolved) call/impact analysis.
- Which agent session providers are discovered (Claude Code and OpenCode
  today; see `docs/AGENT-DISCOVERY.md` for the exact contract).
- The write-tool schemas behind `--allow-writes` (opt-in by definition).
- Standalone binary availability per platform/architecture.
- `--plain` output formatting (convenience format; `--json` is the stable
  machine interface per ADR-011).

## Upgrading and rolling back

- `breezy-trace update` handles package installs; standalone binaries are
  replaced manually (see `packaging/README-STANDALONE.txt`).
- Before upgrading across many versions, `breezy-trace backup` gives you a
  restorable copy; `doctor` confirms the result afterwards.
- Downgrading the *program* is safe; downgrading the *database* is not
  supported — restore a backup taken before the upgrade instead.

## What 1.0 is not

- Not a claim of zero bugs — it is a claim that the contracts above are
  stable and the failure modes are honest.
- Not a sync service, a hosted product, or an agent that acts on your
  behalf. Breezy Trace remembers; you decide.
