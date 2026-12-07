# ADR-013: Opt-in MCP write tools

## Context

ADR-006 shipped a read-only MCP server: agents can *see* project memory but
cannot leave any. The multi-agent use case needs the reverse direction too —
an agent finishing a task should be able to leave a note, record a decision,
or check off work without a human relaying it.

Writes are different in kind from reads: a buggy or hostile client could
flood the journal, and every write becomes part of the permanent timeline.
The M21 secret guard and ADR-002 provenance rules already exist to keep this
honest, but the *capability itself* must be opt-in.

## Options

- **Always-on writes** — rejected: silently gives every MCP client write
  access to the journal, breaking the read-only promise ADR-006 made.
- **Config-file opt-in only** (`breezy-trace config mcp_writes on`) —
  persistent and easy to forget; a stale setting silently re-enables writes
  for every future client.
- **Per-invocation flag** (`breezy-trace mcp --allow-writes`) — the client
  configuration itself carries the consent. Writes exist only for sessions
  the user explicitly launched with the flag.
- **Per-tool confirmation tokens** — rejected as UX-hostile: MCP clients
  cannot reliably round-trip a human confirmation, and the flag already
  represents the user's decision.

## Decision

- `breezy-trace mcp --allow-writes` enables a small, fixed set of write
  tools. Without the flag the server is byte-for-byte the M23 read-only
  server: write tools are absent from `tools/list` and `tools/call` rejects
  them.
- Write tools are deliberately narrow — journal captures only:
  `add_note`, `add_task`, `add_decision`, `complete_task`. No deletes, no
  supersede/reinstate, no pin/edit, no Git, hooks, focus or registry
  operations. Agents leave memory; they do not rearrange it.
- Every write goes through `JournalStore` with `source="agent:<client>"`
  where `<client>` comes from the MCP `initialize` handshake
  (`clientInfo.name`, sanitized to the provenance charset, fallback `mcp`).
  Timeline events therefore honestly say which agent wrote what (ADR-002).
- The M21 secret guard applies: write tools still succeed but the result
  payload carries a `warnings` list naming detected secret kinds — never
  the secrets themselves.
- Writes are local journal rows only; nothing touches Git or the network.

## Consequences

- Consent is per-session and visible in the client's own config — no hidden
  persistent state.
- The tool surface stays small enough to audit; expanding it (deletes,
  edits, task reopen) requires a new ADR.
- `agent:*` provenance now has a real producer, exercising the badge path
  M24 surfaced in the UI.
