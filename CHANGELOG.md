# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.3.0rc1] - 2026-11-30

Release candidate: a preview used to test the release process. The stable 0.3.0 follows. Normal installs (`pip install breezy-trace`) do not pick up pre-releases.

### Added
- Remote-only projects (M31, ADR-010, schema v15): `breezy-trace register <URL>` accepts http(s) and scp-style SSH remote URLs and stores the project as remote identity — no clone, no fetch, no network. Notes, tasks, decisions, focus, search, exports and MCP work unchanged; Git-derived features degrade honestly and `code` tools ask for a local checkout. `projects` marks remote entries and `--json` carries `remote`; MCP `list_projects`/`project_status` expose the flag.
- Test-run memory (M30, schema v14): `breezy-trace test run [args]` executes the project's detected pytest suite with a JUnit report and records the outcome — passed/failed/skipped/errors, exit code, duration — as a `test_runs` row plus a `test` timeline event with provenance. `test last` and `test history` review runs (`--plain`/`--json`), `status` shows the latest run, handoffs and agent context files carry it, and running "pytest" from the TUI's Run menu records the same way (`human:tui` source). Only pytest is executed; other detected runners are listed but not run.
- `breezy-trace code impact <query>` (M29): blast-radius queries over the code index — pass a file path or symbol name to see the file's own symbols and imports, the indexed files that import it (Python module resolution via the dependency graph; other languages list raw import strings), and syntactic Python call sites naming a matched symbol. Available in text, `--plain` and `--json` modes; results stay advisory, never a resolved call graph.
- `breezy-trace context [--out FILE]` and the palette "Export an agent context file": a safe-to-commit Markdown briefing for coding agents — project identity, detected commands, next-up with reasons, open tasks, active decisions and pinned notes. Curated fields only (no timeline dump, no file contents) and the same secret redaction as the handoff (M27).
- `docs/AGENT-DISCOVERY.md`: the documented metadata-only agent-session contract — exact source files, stored allowlist, size/symlink/path guards, and what is never read (M26).
- `breezy-trace timeline`: the append-only event timeline with provenance (`you`/`cli`/`git`/`system`/`agent:*`), kind and source filters, and soft-delete (`--delete`/`--restore`) that hides entries without rewriting the table (ADR-002/M24). The Journal tab now shows a TIMELINE section, and the palette offers "Delete a timeline event" with a confirmation.
- `breezy-trace mcp [--allow-writes]`: an MCP server over stdio (ADR-006) exposing registered projects, per-project git/journal status, FTS journal search, tasks, decisions, timeline activity, recent commits, and the secret-redacted handoff document. Read-only by default; the flag adds opt-in journal writes (`add_note`, `add_task`, `add_decision`, `complete_task`) recorded with `agent:<client>` provenance and the secret-guard warning (ADR-013).
- Standalone programs for six platforms: Windows x64/ARM64, macOS x64/ARM64, and Linux x64/ARM64.
- CLI shortcuts: `breezy-trace .`, `breezy-trace PATH`, and `breezy-trace NAME` (case-insensitive, unique prefix allowed) open a project like `open`, with registration, home-folder protection, and plain-folder confirmation.
- Command palette (Ctrl+P and `:`) offers a searchable list of actions valid for the current screen, with "Go to <project name>" entries for registered projects; built-in Theme and screenshot entries removed, Quit kept.
- "Leave a note for next time": on quit or lobby return after ≥2 minutes in a project with no note this session, a dialog prompts for a note titled "Next time"; Enter on empty carries on; setting `exit_note` default on, toggleable via `breezy-trace config exit_note off`.
- Empty lobby welcome: three clickable buttons ("Add this folder", "New project", "Clone from URL") with keys in grey text; on old Windows console (no `WT_SESSION`) a dismissible hint recommends Windows Terminal. The existing unregistered-repository lobby hint remains the single registration hint.
- `config` CLI command: `config KEY on|off` and `config` alone lists values.

### Changed
- Incremental code indexing (schema v13, M28): `code index` now records each file's `mtime_ns`/`size_bytes` fingerprint and skips unchanged files on a stat match before reading or hashing their contents — the SHA-256 content hash remains the source of truth whenever the fingerprint differs, so edited files are still re-indexed and the index stays advisory. A 500-file benchmark repo indexes cold in ~20s and re-indexes unchanged in ~0.5s; applies to both the built-in Python indexer and optional Tree-sitter languages.

### Fixed
- Breezy Trace no longer treats your home folder, any folder above it, or a filesystem or drive root as a project. Launching inside an unregistered repository now opens the lobby with a hint instead of a blocking registration prompt, and already-registered home-folder entries are flagged for removal.

## Unreleased

### Added
- Install-aware update and indexing hints (M33): `breezy-trace update --check` now detects how Breezy Trace was installed and gives the right next step — standalone (frozen) builds are pointed at the GitHub releases page instead of `breezy-trace update` (which refuses them), editable checkouts are told to `git pull` and reinstall, and pip/uv-tool/pipx installs keep the `breezy-trace update` path. The check also prints the detected install method. `breezy-trace doctor` gained an `install` check reporting the method (uv tool, pipx, pip, standalone, editable), and the "install the `[code]` extra" hints — from `code index`, `code languages` and doctor's `code-extra` warning — now name the correct command per installer (`uv tool install --force 'breezy-trace[code]'`, `pipx install --force …`, `pip install -e '.[code]'` for checkouts) instead of always saying `pip install`; standalone builds honestly report Python-only indexing. `packaging/README-STANDALONE.txt` documents the Python-only indexing limitation, and `RELEASING.md` now covers the binaries workflow, `SHA256SUMS.txt` verification and a `doctor` smoke step.
- `breezy-trace doctor` (M32): one command answers "is this install healthy and can agents actually reach the data?". It reports Python version, Breezy Trace version, data dir, database existence/schema version/`quick_check` integrity, Git availability, FTS5 support, the optional `[code]` extra, registered-project problems (missing folders warned, remote-only projects skipped), and a real MCP reachability probe — it spawns `breezy-trace mcp` over stdio and confirms `tools/list` answers, so a broken entry point or server crash surfaces here instead of in an agent client. Each check is `ok`/`warn`/`fail` with a detail line, output supports `--plain`/`--json`, and any `fail` exits non-zero for scripting. No schema change; the probe is local-only and opens no ports.
- Handoff v2 (M22): `breezy-trace handoff` (and the TUI's export) now leads with the explainable **Next up** list from the M19 engine — conflicts, uncommitted work, prioritized tasks with due reasons — followed by an open **Focus** session if one exists, a **Pinned notes** section, latest notes (pinned excluded to avoid duplication), open tasks with `priority`/`due` markers, active decisions plus a superseded-decision count, a **Recent activity** timeline of journal events, recent commits and hot files. Secret redaction from M21 still applies to the whole document.
- Secret guard and export redaction (M21): `services/secrets.py` detects credential-looking spans — private-key blocks/headers, AWS access keys, GitHub/Slack tokens, JWTs, URL-embedded passwords, and `api_key = …`-style assignments — with precision-first patterns that ignore ordinary prose. Writing a note, task, decision or note edit that looks like it contains a credential still saves, but the CLI prints a stderr warning naming only the *kinds* found (never the secret) and the TUI shows a warning toast. `build_handoff` now runs every export through `redact_secrets`, replacing matches with `[redacted]` and appending an honest "N possible secret(s) redacted before export" note — handoffs are built to leave the machine.
- Weekly review (M20): `breezy-trace review [--days N]` is the retrospective counterpart to `standup` — per project it reports commits, focus sessions with duration and linked-commit counts, decisions made *and* superseded in the window (`JournalStore.decisions_superseded_since`), completed tasks, notes, and a "Still open" carry-over list powered by the M19 next-up engine so pending work explains itself. Markdown by default with `--plain`/`--json` modes and `--all-authors`; the TUI palette's "Weekly review" reuses the standup view in review mode (`u` returns to standup).
- Explainable next-up (M19): the Resume "Next up" section is now a real rules engine instead of "first three open tasks". `core.resume.next_up_items` scores every candidate — merge conflicts first, then tasks by priority band with a due-state bonus (overdue > due today > due future > undated; high > normal > low), then uncommitted working-tree changes, then a pinned-note revisit prompt — caps at three, and every item's `why` line states the exact rule inputs behind it. `breezy-trace resume` prints the same NEXT UP section with reasons in text mode and carries it in `--plain`/`--json`.
- Opt-in Git hooks (ADR-007): `breezy-trace hooks install` writes POSIX `post-commit`/`post-merge` scripts into the repository's hooks directory that run `breezy-trace hook <name>` — each appends a `commit` or `merge` event (source `git`, commit sha as `ref`) to the project timeline. Hooks discard all output and always exit 0, so they can never block or fail a Git operation; foreign hook files are detected and never overwritten or removed, and `hooks status`/`hooks uninstall` manage only Breezy Trace-owned files. The TUI offers "Install Git hooks"/"Remove Git hooks" in the project palette. No schema change; the `commit`/`merge` kinds reuse the existing timeline glyphs.
- FTS5 search v2 (schema v12): cross-project search now runs on a real full-text index instead of substring `LIKE`. Every journal write keeps `search_fts` in step inside the same transaction (notes incl. edits, tasks incl. complete/reopen, decisions incl. supersede/reinstate), the v12 migration backfills existing rows, and `breezy-trace search --rebuild` repairs the index on demand. Queries become prefix terms ANDed per word and ranked by `bm25` with title matches boosted — "pick" still finds "Picker", and a title hit now outranks a body hit. Results carry `ref` and a match-context `snippet`. Filters: `breezy-trace search QUERY --kind task --project NAME` (repeatable `--kind`, name or id), and the TUI search form gains an optional "Narrow" field accepting `kind:note|task|decision` and `project:name`. Punctuation-only queries and builds without the FTS5 module keep the original LIKE scan, and unregistered projects' stale index rows are hidden by the projects join.
- Notes v2 (schema v11): notes gain a `pinned` flag and a real edit path — the previously write-only `updated_at` column now records edits. `breezy-trace edit NOTE_ID [--title ...] [--body ...]` changes a note (at least one flag required), `breezy-trace pin NOTE_ID` / `unpin NOTE_ID` toggle the flag, and `breezy-trace journal` shows note IDs plus a `[pinned]` marker (`--plain`/`--json` carry the new column). In the TUI, `p` on any project view opens a picker that pins or unpins the chosen note, the palette's "Edit a note" opens a pre-filled form, and the Journal tab gains a PINNED NOTES section above the chronological list. Both transitions append `note` events (`edited`/`pinned` meta) to the timeline, and `list_entries` keeps chronological order so Resume's "last note" stays honest. The packaged demo pins its "weekly rollup" note so the section is visible on first run.
- Decisions v2 (schema v10): decisions gain a lifecycle — `active` or `superseded`, with `superseded_by`/`superseded_at` pointing at the replacement. Record a replacement in one step with `breezy-trace decision "Title" "Decision" --supersedes ID`, or link two existing decisions with `breezy-trace supersede OLD NEW`; `breezy-trace reinstate ID` (and the palette's "Reinstate a decision") moves a superseded one back. In the TUI, `D` walks you through picking the replaced decision and its replacement. `breezy-trace decisions [--all]` lists them with `--plain`/`--json` modes, the Journal tab splits ACTIVE/SUPERSEDED sections, handoffs and Resume show only active decisions, and every transition appends a `decision` event to the timeline with provenance.
- Tasks v2 (schema v9): tasks gain `priority` (`high`/`normal`/`low`), an optional ISO `due` date and an `origin` (`manual` or `todo` for TODO/FIXME imports). Open tasks now sort by priority then age everywhere they are listed, completed tasks sort by most-recent completion, and the new-task form and `breezy-trace task` accept `--priority`/`--due`. Completed tasks can be reopened — `X` in the TUI picks one from a list, `breezy-trace reopen <task-id>` does the same from the shell — and the Journal tab shows priority/due/origin markers plus a recent done list. Next-up reasons on Resume now say why ("high priority", "overdue · due …", "due today") instead of a bare "open task".
- Commit–focus links (schema v8): ending a focus session now records which commits landed inside its window. `breezy-trace focus stop` and the TUI's `f` key link automatically (best-effort, HEAD only, committer-date window); `breezy-trace focus link [--all]` backfills older or missed sessions idempotently, and `focus list` shows each session's linked-commit count in text, `--plain` and `--json` output.
- Focus sessions (schema v7): press `f` inside a project to start a session — optionally noting what you're heads-down on — and press `f` again to end it; only one session can be open at a time across all projects. Each boundary appends a `focus` event to the project timeline with provenance, and the end event carries the duration in minutes. An open session shows on the project page ("In focus · 25 min — intent"), and `breezy-trace focus start|stop|list [--all] [--json|--plain]` covers the same flow from the shell, including `--task` to link an open task.
- Settings v2 and validated configuration: every preference is declared once in `breezy_trace.services.settings.SETTING_SPECS` (key, default, kind, section, description) and the `config` command, Settings tab and `save_setting` all validate against it — unknown keys and malformed values are rejected instead of stored. `breezy-trace config` now lists every preference with its effective value, `config KEY` shows detail, `config KEY VALUE` sets (flags take `on`/`off`, `theme` takes a shipped theme name), and `config KEY default` resets an override. The Settings tab is reorganised into "This project" and "Preferences — apply to every project" sections driven by the same catalogue.
- Packaged demo workspace and first-run tour: `breezy-trace demo [--rebuild] [--no-open]` builds `pomo-demo`, a tiny pomodoro project with a week of dated commits plus seeded journal entries, tasks, decisions and visits, so every Trace surface has something to show. The empty-lobby welcome row gains a "Try the demo" button, a five-step tour opens once on a first-ever launch (replayable any time via the palette's "Take the tour"), and `JournalStore` writes accept optional timestamps for believable history.
- `--plain` and `--json` output modes for read commands: `projects`, `status`, `inspect`, `branches`/`git`, `resume`, `todos`, `tasks`, `sessions`, `journal`, `standup`, `search`, `activity log` and `code search|calls|imports|languages`. `--json` prints a versioned envelope (`{"version": 1, "command": ..., "data": ...}`) with raw ISO-8601 timestamps; `--plain` prints stable tab-separated records with tabs and newlines escaped, for scripts. Write commands and `todos --import` reject the flags.
- Lobby v2: the project list now sorts by recent/name/attention (`S`) and filters to projects needing attention (`F`), with the mode shown in the panel border; a "Pick up where you left off" section surfaces the three most relevant projects with last-seen time, last note and open-task count; cached Git state is reused across lobby visits, only re-checked after two minutes or on `r`, and the header says when it is stale.
- Resume v2 (UX-SPEC 6.3): the project Overview is now built from a pure `breezy_trace.core.resume` view model (`build_resume`) — welcome-back block (last visit, duration, last note, since-then Git stats), next-up placeholder (≤3 open tasks with reasons), a timeline preview from the `events` table with provenance badges, working-tree summary with changed files, and detected run commands. First-visit, no-remote, Git-unavailable and empty states render calmly.
- Design system (`docs/DESIGN-SYSTEM.md`): colour-role tokens incl. new `agent`, `warning` and `accent` roles; `contrast` (high-contrast black/white, yellow focus) and `mono` (achromatic) themes alongside `sky`/`midnight`; `NO_COLOR`/`TERM=dumb` auto-selects `mono`; `ascii` glyph set via `BREEZY_TRACE_GLYPHS`; reduced motion via `BREEZY_TRACE_REDUCE_MOTION=1` or `breezy-trace config motion off`; `fit()` display-cell-width truncation helper; WCAG contrast test over all themes/roles.
- `visits` table (schema v5) recording when each project page was opened and closed, for future welcome-back flows (ADR-003).
- `breezy_trace.core.time`: the single UTC-storage and local-display time module, with `format_when` for relative-plus-absolute timestamps.
- `events` table (schema v6): an append-only project timeline with provenance (`human:tui`, `human:cli`, `git`, `system`, `agent:<client>`). Notes, tasks, decisions and visits now append events in the same transaction as the row they describe; existing data is backfilled and honestly marked `system`/`backfilled`. The first pending migration now takes an automatic pre-migration backup beside the database (ADR-002).

### Changed
- One keymap (`breezy_trace.ui.keymap.COMMANDS`): every key is now declared once — action, footer label, help text, active views, footer visibility and palette scope — and the app's `BINDINGS`, `check_action` filtering, the footer, the Help screen and the command palette are all generated from that table, so the surfaces can no longer drift apart. The `_any` twin bindings are now explicit view sets in the same table. The command palette gained Help/Standup/Search entries in the lobby and Help inside projects, and context keys (index, scan, sessions, backup, TODOs, editor note) now appear in the palette on every project view instead of disappearing on their own context view.
- Default theme is now `midnight` (dark-first, matching terminal conventions); `sky` was rebuilt as a pale-ice light theme with Breezy blue moved into borders, focus and accents instead of flooding the background. All roles still pass the WCAG contrast test.
- Footer decluttered: it no longer overflows or truncates mid-word; power-user keys stay functional and listed in Help. The command palette is labelled "Commands" (was the misleading "Palette"), its duplicate `ctrl+p` entry is gone, and the topbar reads "Breezy Trace".
- Centralised shared terminal UI copy for navigation, command palette, Help, dialogs, first-run actions, intro, and journal action feedback. The wording is now maintained in one catalogue and follows the project’s calm, direct voice.
- Dates and times across the terminal UI and CLI now show the user's local time as relative plus absolute (for example "3 days ago · Tue 14:20") instead of raw ISO strings or date-only slices.
- The `breezy_trace` package is now layered into `core` (models, database, config, time, events, series, backup), `services` (registry, journal, git, metrics and the rest of the domain logic), `ui` (Textual app, screens, theme, visuals) and `cli` (the command-line entry point), per ADR-001. All public behaviour is unchanged; `tests/test_layering.py` enforces the import rules and `tests/test_snapshots.py` pins the rendered screens as text snapshots.

### Fixed
- Opening a plain folder inside an accidental Git repository rooted at a home folder now offers to initialise that folder as its own repository, while the home-folder safety wall remains in place.

### Documentation
- Added the M0 operating agreement, roadmap, design and UX guidance, accessibility/testing strategy, baseline SVG captures, and current-screen audit.
- Added ADR-001 (layering and package split), ADR-002 (events and provenance), and ADR-003 (time handling).

## [0.2.0] - 2026-11-18

### Added
- One-line installers: `scripts/install.ps1` for Windows PowerShell 5.1 (no administrator rights) and `scripts/install.sh` for macOS and Linux. Both install uv when needed, install Breezy Trace as a uv tool, add the command to `PATH`, verify the install, and are safe to run again.
- `breezy-trace update` upgrades Breezy Trace with the method it was installed with (uv tool, pipx, or plain pip), asks for confirmation unless `--yes` is given, and refuses editable development checkouts with an explanation.
- `breezy-trace update --check` asks the PyPI JSON API once, with a 10-second timeout, whether a newer version exists. It sends no project data and never runs automatically.
- On Windows, `breezy-trace update` finishes the upgrade in a visible console window after the current process exits, writes a log file, and prints the exact manual command if the helper cannot start.
- `install-smoke` CI workflow runs both installers on Ubuntu, macOS, and Windows and checks `breezy-trace --version`.
- CI matrix and package classifiers now include Python 3.14.

### Changed
- README leads with the one-line installers and `uv tool install`, explains why plain `pip install` can leave the command "not found", and uses absolute GitHub links for community files so they work on the PyPI page.
- README privacy section now documents the explicit, single PyPI version check.

---

**Note:** People on 0.1.0 do not have the update command. Please upgrade once with
`uv tool upgrade breezy-trace` (or rerun the installer, or `python -m pip install --upgrade breezy-trace`).

## [0.1.0] - 2026-11-12

The first public release of Breezy Trace.

### Added
- Local project registry backed by SQLite, with per-user data storage.
- Textual terminal workspace with Resume, Metrics, Journal, Git, Activity, Code, and Settings views.
- Notes, tasks, and decisions with search, completion, and Markdown handoff export.
- Read-only Git status, staged and unstaged diff summaries, conflict and stash counts, branch and upstream intelligence, cached remote branches, and recent commit history.
- Resume summary and cross-project standup for recent commits, completed tasks, decisions, and open work.
- Explicit file-activity snapshots that record Git-reported paths and status transitions without storing file contents.
- Metadata-only Claude Code and OpenCode session discovery; prompts and transcripts are never read.
- Built-in Python symbol and import indexing, plus optional Tree-sitter indexing for JavaScript, TypeScript/TSX, Rust, Go, Java, C#, C/C++, Ruby, and PHP.
- Code search, import search, and syntactic Python call-site inspection.
- Portable SQLite backup and validated restore.
- Shell prompt integration for PowerShell, Bash, Zsh, and Starship.
- Windows Explorer **Open with Breezy Trace** integration.
- Project creation, cloning, and opening from the terminal UI and CLI.

### Security
- Git operations are read-only by design; Breezy Trace does not commit, pull, push, reset, stash, or discard changes.
- No telemetry, analytics, or background network calls.
- Agent integrations read metadata only and do not persist prompts, transcripts, or session titles.
- Restore validates the SQLite integrity and Breezy Trace schema before replacing local data.

### Known limitations
- Cursor, Windsurf, VS Code, and Zed integrations are not implemented.
- Resolved call graphs and agent-to-file attribution are not implemented.
- File activity requires an explicit scan and does not run a background watcher.
- Multi-language code indexing requires the optional `breezy-trace[code]` extra.

[Unreleased]: https://github.com/kikusuka/Breezy-trace/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/kikusuka/Breezy-trace/releases/tag/v0.1.0
