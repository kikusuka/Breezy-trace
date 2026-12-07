# ADR-007: Opt-in Git hooks

## Context

Commits happen in Git, outside Breezy Trace. The timeline (ADR-002) only
learns about them indirectly — through focus-session commit links (M13) or
manual journal entries. A `post-commit`/`post-merge` Git hook can report each
commit the moment it lands, making the timeline a faithful record of work
without polling or scanning.

Installing hooks writes files into `.git/hooks/`, which is project-writing
Git behavior. The working agreement requires an ADR and opt-in consent
before anything touches a repository's Git metadata.

## Options

- **Always-on hooks** — rejected: silently mutating every registered repo's
  `.git` violates the local-first, non-intrusive promise.
- **Opt-in per project** — the user runs `breezy-trace hooks install` (or the
  palette equivalent) inside a project. Nothing is written until then.
- **Chaining foreign hooks** — appending to an existing `post-commit` risks
  corrupting the user's script (POSIX sh vs cmd vs PowerShell variants).
  Rejected in favour of refusal.

## Decision

- Hooks are **opt-in per project**, managed by `breezy_trace.services.hooks`.
- Two hooks: `post-commit` records a `commit` event; `post-merge` records a
  `merge` event. Both use provenance `source="git"` (ADR-002) and carry the
  HEAD sha/subject/branch in `meta_json`.
- Hook scripts are POSIX `sh` — Git for Windows, macOS and Linux all run
  hooks through `sh`, so one script covers every platform. The script invokes
  `"<sys.executable>" -m breezy_trace hook <name>` — the interpreter running
  Breezy Trace, so pip/pipx/uv-tool/dev installs all resolve without PATH
  assumptions. Output is discarded and the script always `exit 0`, so a
  Breezy Trace failure can never block or fail a Git operation.
- The internal `breezy-trace hook <name>` command resolves the project from
  the working directory and exits silently when the repo is unregistered,
  Git is unavailable, or anything else goes wrong — hooks are observers,
  never gatekeepers.
- Install **refuses to overwrite a foreign hook**: if `.git/hooks/post-commit`
  exists and lacks the Breezy Trace marker, that hook is reported and left
  untouched. `hooks uninstall` removes only files carrying the marker.
- The hooks directory is resolved with `git rev-parse --git-path hooks`, so
  linked worktrees and submodules get the correct shared location.

## Consequences

- Timeline gains automatic commit/merge entries with honest `git` badges;
  `KIND_GLYPHS` already maps `commit` and falls back gracefully for `merge`.
- Uninstall is clean: only Breezy Trace-managed files are removed.
- A user with an existing foreign hook must chain manually — documented in
  `breezy-trace hooks status` output and the README.
- Every commit writes one small event row; volume matches the user's own
  commit rate and stays opt-in per project.

## Actions

- `services/hooks.py` owns script rendering and file management; Git calls
  stay in `services/git.py` (`hooks_dir`, `head_commit`) per ADR-001.
- `breezy-trace hooks install|uninstall|status` (project-scoped) and the
  palette's install/remove entries are the only surfaces; `hook` is internal.
- Tests cover script rendering, foreign-hook refusal, marker-scoped
  uninstall, status reporting, and end-to-end event recording.
