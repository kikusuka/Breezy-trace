# ADR-010: Remote-only projects (no clone required)

## Context

Breezy Trace is local-first: every project is a folder on this machine, and
all Git intelligence comes from the local repository. Users sometimes want
project memory — notes, tasks, decisions, focus sessions, handoffs — for a
repository they do **not** have checked out locally (reviewing on another
machine, tracking work that lives elsewhere, keeping a journal entry point
for a remote they rarely touch).

Registering a remote URL as a project changes the meaning of "project":
`project.path` is no longer guaranteed to be a local directory. The roadmap
reserves this decision ("remote-only projects") for an ADR because it
touches the local-data promise and could imply network behaviour.

## Options

- **Shallow clone on demand** — rejected for this milestone: cloning writes
  a repository to disk and `git clone` is network behaviour; both need a
  separate, explicit decision.
- **Fetch metadata on demand (`ls-remote`)** — rejected here: any network
  call from a memory tool needs its own consent story; deferred.
- **Remote identity only, fully offline** — the project stores the remote
  URL as identity metadata. Journal features work exactly as for local
  projects; every Git-derived feature degrades honestly. No network access,
  ever, unless a later ADR says otherwise.

## Decision

- `projects.remote_url` (schema v15) marks a remote-only project; `path`
  stores the URL string so existing display code shows something meaningful.
- `ProjectRegistry.register_remote(url)` accepts http(s) and scp-like SSH
  remote URLs via the existing `services.remotes.parse_remote_url`
  (credentials in URLs are rejected, matching the remotes module's rule).
  Local paths and unparseable strings are refused.
- Registration is explicit (`breezy-trace register <URL>` detects URLs, or
  `register --remote <URL>`); nothing is inferred or fetched.
- **Degradation contract**: `inspect_status` and friends already return
  "unavailable" for non-repositories; code indexing raises a clear
  "remote-only project" error instead of a Git failure; handoff/context/MCP
  omit Git-derived sections exactly as they do for non-git folders.
- Journal, events, focus, tasks, decisions, notes, search, secrets guard,
  test-run records, MCP tools and exports all work unchanged — they are
  database features, not filesystem features.
- The TUI opens remote projects like any other; Git panes show the
  unavailable state. Actions that need a local folder (open in editor, run
  commands, clone-and-open) report they need a local checkout.

## Consequences

- Zero new dependencies, zero network code paths, zero schema risk beyond
  one nullable column.
- Lobby/CLI must not assume `Path(project.path)` is a directory; guards live
  at the Git/index edges, not scattered through the UI.
- A future milestone may add opt-in fetch/clone flows under a new ADR;
  this one deliberately ships none.
