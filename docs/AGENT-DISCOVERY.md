# Agent session discovery — the metadata-only contract

Breezy Trace can tell you *that* a coding agent worked in a project and
*when*, without ever reading what the agent said. This document is the exact
contract: what is discovered, what is stored, what is never touched, and how
to run it. It describes the implementation in
`src/breezy_trace/services/agents.py`; if the code and this document ever
disagree, the code is the bug report.

## What is discovered

Discovery is **explicit and local**. Nothing scans agent directories in the
background; a sync runs only when you ask for it.

| Provider | Source files read | Session identity | Timestamps |
| --- | --- | --- | --- |
| Claude Code | `~/.claude/projects/*/sessions-index.json` (override: `BREEZY_TRACE_CLAUDE_HOME`) | `sessionId` entry whose `projectPath` resolves to the registered project | `created` → started, `modified` → ended |
| OpenCode | `<opencode-home>/storage/session/*/*.json` — `~/.local/share/opencode/…`, `~/Library/Application Support/opencode/…`, `%APPDATA%\opencode\…` (override: `BREEZY_TRACE_OPENCODE_HOME`) | session JSON `id` whose `directory` resolves to the project | `time.created` / `time.updated` |

A session is only indexed when its recorded project path resolves to the
registered project's root — sessions for other projects on the same machine
are filtered out before anything is stored.

## What is stored

Each sync upserts one row per session into the local `agent_sessions` table
(inside Breezy Trace's own SQLite database — never inside the agent's files
or the project repository):

- `provider` (`claude-code` or `opencode`), `external_id` (the agent's own
  session id), `started_at`, `ended_at`, `source` (which file it came from),
  and `metadata_json`.

`metadata_json` is an **allowlist**, not a copy of the source document:

- Claude Code: `git_branch`, `message_count` — only when present and sane.
- OpenCode: `version` — only when present.

Everything else in the source files is discarded.

## What is never read or stored

- **Prompts, transcripts, and message content.** Claude Code's transcript
  files and OpenCode's message storage are never opened. The OpenCode
  discovery glob covers `storage/session/*/*.json` metadata documents only.
- **Session titles, summaries, or working directories' file contents.**
- **Credentials or environment data** that might appear inside the metadata
  files — only the allowlisted keys above survive.
- **Anything from other projects.** Path matching happens before storage.

## Guards

- Each metadata file is capped at 5 MB and read once; symlinks are refused.
- Discovery examines at most 2,000 candidate files per provider, chosen
  deterministically, so a huge agent home cannot stall a sync.
- Malformed JSON, oversized files, and invalid timestamps degrade to "no
  session" rather than errors.

## Using it

```text
breezy-trace sessions --sync   # discover/refresh metadata for this project
breezy-trace sessions          # list indexed sessions (--plain/--json too)
```

Inside the TUI, the Activity tab shows indexed sessions under "AGENT
SESSIONS" with the same metadata-only disclaimer.

## Relationship to MCP

The MCP server (ADR-006/013) does not expose agent sessions as a tool today.
If it ever does, it inherits this contract: session metadata is already
allowlisted at discovery time, so there is nothing sensitive left to leak.

## Not claimed

Cursor, Windsurf, VS Code, and Zed discovery; file-activity-to-agent
correlation; remote provider APIs; agent-to-file attribution; resolved call
graphs. These are not implemented and are not claimed as available.
