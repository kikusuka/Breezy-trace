# ADR-006: Read-only MCP server over stdio

## Context

Agents (and other MCP clients) increasingly need to *read* project memory —
what was decided, what is next, what changed — without a human relaying it.
The Model Context Protocol (MCP) is the emerging standard for exactly this.

Two constraints shape the design:

- The working agreement forbids new runtime dependencies without an ADR and
  maintainer approval. The official `mcp` Python SDK is a substantial
  dependency tree for what this milestone needs.
- Breezy Trace's core promise is local-first and read-mostly. Exposing write
  tools to an agent is a separate, riskier decision (deferred to M25).

## Options

- **Official `mcp` SDK** — full spec compliance, but adds a runtime
  dependency and its transitive tree (httpx, pydantic, anyio, …) to a tool
  whose install footprint is currently tiny. Rejected for now; the protocol
  subset this milestone needs is small and stable.
- **Hand-rolled JSON-RPC over stdio** — MCP's stdio transport is newline-
  delimited JSON-RPC 2.0. `initialize`, `ping`, `tools/list`, and
  `tools/call` cover a read-only tool server in a few hundred lines with zero
  new dependencies. Fully unit-testable as pure request→response mapping.
- **HTTP/SSE transport** — rejected: adds a listening socket and network
  surface to a local-first tool. Stdio keeps the server a child process of
  the client; nothing listens.

## Decision

- `breezy-trace mcp` starts a **read-only** MCP server on stdin/stdout.
- `breezy_trace.services.mcp` implements the JSON-RPC dispatch and tool
  handlers; `breezy_trace.cli.mcp` owns only the stdio loop. The dispatch is
  a pure function so tests exercise it without subprocesses.
- Tools expose only reads of data Breezy Trace already stores locally:
  projects, journal search, tasks, decisions, handoff text, and timeline
  activity. No tool mutates anything; write tools are explicitly out of
  scope until M25 decides their opt-in shape.
- The handoff tool returns the same secret-redacted markdown as
  `breezy-trace handoff` (M21), so agents never receive raw credentials.
- Projects are addressed by name or path; ambiguity is an error, never a
  guess.

## Consequences

- No new runtime dependencies; the wheel stays lean.
- Protocol coverage is deliberately minimal (no resources, prompts, or
  sampling). If the spec surface grows, revisit adopting the SDK under the
  dependency policy (ADR-012 when written).
- A malicious or buggy client can still ask for everything the local user
  can read — acceptable because the server only runs when the user launches
  it, has no network access, and cannot write.
