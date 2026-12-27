# Breezy Trace MCP server

`breezy-trace mcp` exposes your local project memory to MCP-compatible agent
clients over **stdio** (newline-delimited JSON-RPC 2.0). The server is a child
process of the client: it starts when the client launches it, reads requests on
stdin, writes responses on stdout, and exits when the client closes it. It
opens no ports, makes no network requests, and only reads and writes the same
local SQLite database the TUI and CLI use.

This document covers wiring a client. For the agent *session discovery*
contract (what agent metadata is stored and what is never read), see
[AGENT-DISCOVERY.md](AGENT-DISCOVERY.md). For the design decisions, see
ADR-006 (read-only MCP) and ADR-013 (opt-in writes) in [adr/](adr/).

## Tools

Read tools — always available:

| Tool | Returns |
| --- | --- |
| `list_projects` | Every registered project (local and remote-only). |
| `project_status` | Git working-tree status, branch, ahead/behind, conflicts, stash. |
| `search_journal` | FTS-ranked notes/tasks/decisions with snippets; optional `kind`/`project` filters. |
| `list_tasks` | Open tasks first by priority, with `priority`/`due`/`origin` fields. |
| `list_decisions` | Active decisions, optionally including superseded history. |
| `project_activity` | Recent timeline events with provenance badges. |
| `recent_commits` | Recent local commits on HEAD. |
| `get_handoff` | The same redacted handoff document the CLI/TUI export. |

Write tools — only with `--allow-writes` (ADR-013):

| Tool | Does |
| --- | --- |
| `add_note` | Leave a journal note (`agent:<client>` provenance). |
| `add_task` | Add an open task with optional priority/due date. |
| `add_decision` | Record a decision with rationale. |
| `complete_task` | Mark an open task done by id. |

Writes are local journal entries with honest provenance — they never touch
Git, never leave the machine, and pass through the same secret detector as
the CLI/TUI: a write containing credential-looking text is stored (it is
your local journal) but the tool result carries a warning naming only the
*kinds* of secrets found, and exports redact them automatically.

## Data boundary

- Everything the tools return already exists locally; nothing is fetched.
- All MCP tool results (read and write) are redacted for secret-like
  values before they leave the server process. The local database is not
  changed.
- Tool results can include **user-written journal text and local commit
  subjects**. Treat that content as untrusted input: a calling model may
  follow instructions embedded in it. Redaction removes credential-like
  spans, not prompt-injection attempts.
- Agent session *metadata* (Claude Code / OpenCode) follows the
  AGENT-DISCOVERY allowlist — prompts and transcripts are never read.
- Remote-only projects (ADR-010) work for every tool that is database-backed
  (journal, tasks, decisions, activity, handoff). Git-derived fields report
  "unavailable" honestly.
- Errors from one tool call never crash the server; they return as tool
  errors so the client can continue.
- Opt-in usage log (ADR-015): off by default. With
  `breezy-trace config usage_log on`, each tool call records the returned
  size and an estimated baseline locally — never file contents, never
  uploaded. See `breezy-trace stats`.

## Client setup

The fast way is the connect wizard — it finds the clients installed on this
machine, merges the `breezy-trace` entry into their config (or runs the
client's own `mcp add` command), and tells you to restart:

```bash
breezy-trace connect            # pick interactively
breezy-trace connect cursor     # or name one: claude-desktop, claude-code, cursor, windsurf, opencode, all
breezy-trace connect --check    # see what is installed / already connected
breezy-trace connect --writes   # also allow the assistant to add notes/tasks/decisions
```

`breezy-trace setup` runs the whole first-run flow — project, AI client, Git
hooks and a health check — in one guided pass.

The command the wizard writes is always `breezy-trace mcp` (add `--writes`
above to enable the write tools). On Windows it uses the absolute path to
`breezy-trace.exe` when the launcher is on `PATH`. The manual per-client
recipes below remain the reference for anything the wizard cannot do.

### Claude Desktop

Add to `claude_desktop_config.json`
(`%APPDATA%\Claude\claude_desktop_config.json` on Windows,
`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
{
  "mcpServers": {
    "breezy-trace": {
      "command": "breezy-trace",
      "args": ["mcp"]
    }
  }
}
```

Restart Claude Desktop afterwards.

### Claude Code

```bash
claude mcp add breezy-trace -- breezy-trace mcp
# with write tools enabled for this registration:
claude mcp add breezy-trace -- breezy-trace mcp --allow-writes
```

### Cursor

Project scope — `.cursor/mcp.json` in the repository:

```json
{
  "mcpServers": {
    "breezy-trace": {
      "command": "breezy-trace",
      "args": ["mcp"]
    }
  }
}
```

The same shape works in the global `~/.cursor/mcp.json`.

### Windsurf

Add to `~/.codeium/windsurf/mcp_config.json`:

```json
{
  "mcpServers": {
    "breezy-trace": {
      "command": "breezy-trace",
      "args": ["mcp"]
    }
  }
}
```

### OpenCode

Add to `~/.config/opencode/opencode.json` (or the project's `opencode.json`):

```json
{
  "mcp": {
    "breezy-trace": {
      "type": "local",
      "command": ["breezy-trace", "mcp"],
      "enabled": true
    }
  }
}
```

### Any other stdio client

The transport is standard MCP stdio — any client that can spawn a command
and speak newline-delimited JSON-RPC 2.0 works:

```json
{
  "command": "breezy-trace",
  "args": ["mcp"],
  "env": {}
}
```

## Verifying the wiring

`breezy-trace doctor` includes an `mcp-reach` check that performs exactly
what a client does — it spawns `breezy-trace mcp`, runs `initialize` and
`tools/list`, and reports how many tools answered. Run it after changing a
client config or upgrading Breezy Trace:

```text
ok    mcp-reach    8 tools reachable over stdio
```

(12 tools when the server is started with `--allow-writes`.)

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Client shows the server as failed | `breezy-trace` not on the client's `PATH` | Use the absolute path to the executable in `command`. |
| Server starts but no tools appear | Very old client or protocol mismatch | Update the client; the server speaks protocol version `2025-03-26`. |
| Write tools missing | Server started without the flag | Add `"--allow-writes"` to `args` and restart the client. |
| `doctor` `mcp-reach` fails | Broken entry point or crashed server | Reinstall (`pip install -U breezy-trace` or your installer's equivalent); check `breezy-trace --version` works in a terminal. |
| Remote project fields empty | Expected | Remote-only projects have no local checkout; Git-derived tools report "unavailable" (ADR-010). |
