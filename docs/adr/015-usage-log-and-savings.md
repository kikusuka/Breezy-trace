# ADR-015: Local usage log and savings estimate (opt-in)

Status: accepted (implemented M39)

## Context

M39 adds an opt-in, local-only `usage_log` table plus a savings dashboard:
measure what Breezy Trace actually returned to a caller (MCP tool result or
CLI output), estimate what the caller might otherwise have read, and show
the ratio — with every derived number labelled "estimated". The log never
leaves the machine, is excluded from exports, and a logging failure must
never slow, fail or alter a call.

## What exists today (verified in code)

- MCP dispatch: `services/mcp.py::handle_message` → `_handle_tools_call`
  resolves the tool name, calls `_TOOL_HANDLERS[name](registry, store, args,
  db_path)` or a write handler, and wraps the payload via `_tool_text`
  (JSON inside `content[0].text`). `cli/mcp.py::serve` owns stdin/stdout and
  keeps a per-process `session: dict`; `_handle_initialize` already captures
  `clientInfo.name` into `session["client"]` (sanitized for `agent:*`
  provenance on writes, ADR-013).
- Read tools (8): `list_projects`, `project_status`, `search_journal`,
  `list_tasks`, `list_decisions`, `project_activity`, `recent_commits`,
  `get_handoff`. Write tools (4, behind `--allow-writes`): `add_note`,
  `add_task`, `add_decision`, `complete_task`.
- CLI: `cli/__init__.py::main` is a flat dispatch; read commands print via
  `cli/output.py::emit_json`/`emit_rows`/`emit_kv`. There is no single
  choke point that sees "the answer" for every command.
- Settings: `services/settings.py::SettingSpec` registry (key, default,
  kind, section, description, hidden flag) — new keys slot in without
  schema work.
- Migrations: `core/database.py` bumps `SCHEMA_VERSION` (currently 15) and
  takes an automatic pre-migration backup (`*.backup-vN-to-vM-*.sqlite3`).
- Tokens: nothing exists; spec fixes `ceil(characters / 4)`, no tokenizer.
- Exports: `build_handoff`/`build_context` read curated fields only — a new
  table is excluded by construction, but tests must prove it.

## Fact vs estimate (must be labelled in UI)

- **Measured (fact)**: characters/bytes Breezy Trace returned; the tool or
  command name; project; session; timestamp; client name.
- **Estimated (counterfactual, unprovable)**: tokens the caller "might
  otherwise have read". Every derived number — baseline, savings, ratio,
  cost — carries the word "estimated" in the UI.

## Decision

### Schema (v16)

```sql
CREATE TABLE usage_log (
    id TEXT PRIMARY KEY,
    ts_utc TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    source TEXT NOT NULL,          -- agent:<client> | human:cli | human:tui
    channel TEXT NOT NULL,         -- mcp | cli | tui   (see open question 1)
    tool_or_command TEXT NOT NULL,
    returned_tokens INTEGER NOT NULL,
    baseline_tokens INTEGER NOT NULL,
    baseline_method TEXT NOT NULL, -- e.g. cited-files-v1
    files_count INTEGER NOT NULL,
    detail TEXT                    -- NULL unless usage_log_detail=on
);
CREATE INDEX idx_usage_log_ts ON usage_log(ts_utc);
```

`detail` holds the queried symbol/path **only** when `usage_log_detail` is
on; file contents are never stored; nothing is written to `events`.

### Token estimate

`core/tokens.py::estimate_tokens(text: str) -> int` =
`ceil(len(text) / 4)` — one function, swappable later. Returned size is
measured on the exact serialized payload the caller receives (MCP:
`content[0].text` JSON; CLI: counted stdout characters).

### Baseline (conservative, documented in the dashboard footer)

- For each answer, baseline = combined size of the **whole files the
  answer cites**, each file counted **once per session**.
  - MCP: paths are extracted from the serialized result — strings that
    resolve to existing files under the project root (source extensions
    only). `get_handoff` surfaces "most changed files" this way;
    journal-shaped results cite no files → baseline 0, savings 0 (honest).
  - CLI: commands that already hold structured file lists pass them
    explicitly (`code impact`, `code calls`, `handoff`, `status`-family);
    other read commands use the same path-extraction fallback on their
    emitted text. `baseline_method` records which path was used
    (`explicit-v1` / `cited-paths-v1`).
- Cap: a single baseline is capped at **100,000 estimated tokens**;
  per-session dedup keeps a file counted once no matter how often answers
  cite it.
- `savings = max(0, baseline - returned)`; calls returning more than the
  baseline count as **zero** and are tallied separately
  (`baseline_exceeded` count in stats).
- Never "whole module" or "whole repository" as a baseline.

### Instrumentation points

- **MCP**: inside `_handle_tools_call`, after the handler returns — measure
  the `_tool_text` payload, resolve cited files, `record_usage(...)`.
  Wrapped in `try/except` that swallows everything: a logging failure can
  never change the tool result (tested with a failing DB).
- **CLI**: a `_CountingWriter` wraps `sys.stdout` for the duration of a
  named set of read-only commands (`resume status inspect branches journal
  tasks decisions timeline search sessions activity-log code-search
  code-calls code-imports code-impact code-languages test-last test-history
  standup review handoff context todos projects focus-list`). Writes,
  mutations, `index`, `run`, `hooks`, `config`, `connect`, `setup`,
  `update`, `doctor`, `backup/restore` are excluded — they are not "answers".
  Session id = one per process; `source = human:cli`.
- **TUI**: export actions only (`e` handoff brief, context export) log with
  `source = human:tui`; interactive views are not token-returning calls and
  are not logged (see open question 1 for the channel value).
- **Session id**: `cli/mcp.py` adds `session_id = uuid4().hex` into the
  existing session dict; `agent:<client>` reuses the sanitized
  `session["client"]` (fallback `agent:mcp`), matching write provenance.

### Settings and controls

- `usage_log` — default **off**; enabled explicitly via
  `breezy-trace config usage_log on` or the palette. No prompt over MCP
  stdio, ever.
- `usage_log_detail` — default off.
- `usage_log_retention_days` — default 90; purge runs inside the same
  write transaction (`DELETE ... WHERE ts_utc < cutoff`).
- Commands: `breezy-trace usage status|purge|export --json`;
  `breezy-trace stats [--days N] [--project NAME] [--json|--plain]`.
- Dashboard: KPI row (tokens returned, tokens estimated avoided, ratio,
  queries, sessions) counting **agent/MCP calls only** for the headline;
  agents (`agent:*`) and human use shown separately; cost row only when
  `usage_rate_per_mtok` is set, labelled "illustrative, depends on your
  model's price"; `sparkline` of estimated avoided per day; tables by tool
  and by client; permanent method note; empty state explains how to enable.
- TUI: "Insights > Savings" section — same numbers, same labels.

## Resolved questions (maintainer, M37–M39 kickoff)

1. **Channel enum**: `channel ∈ {mcp, cli, tui}` — `human:tui` export
   actions get their own honest channel value rather than folding into
   `cli`. CHECK constraint allows all three.
2. **CLI breadth**: the named read-command set stands, **plus
   `code-search`, `code-calls`, `code-imports`, `code-impact`,
   `code-languages`** and the `test`/`focus` read commands already listed;
   mutations, `index`, `run`, `hooks`, `config`, `connect`, `setup`,
   `update`, `doctor`, `backup`/`restore` stay excluded.
3. **Baseline extraction**: heuristic path extraction accepted for v1,
   always labelled via `baseline_method`; explicit cited-file lists are
   preferred where a producer already computes them (e.g. `get_handoff`).

## Consequences

- Schema v16 with automatic pre-migration backup; migration tested from
  every released schema (v1–v15 fixtures per existing test pattern).
- Retention purge is write-time only — no background job, no network.
- The dashboard can only ever show estimates for the baseline side; the UI
  copy must say "estimated" everywhere a derived number appears.
- If the estimator is ever replaced (real tokenizer), `estimate_tokens` is
  the single swap point and `baseline_method`/schema stay valid.
