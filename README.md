# Breezy Trace

**Local-first project memory and development intelligence for your terminal.**

[![CI](https://github.com/kikusuka/Breezy-trace/actions/workflows/ci.yml/badge.svg)](https://github.com/kikusuka/Breezy-trace/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/kikusuka/Breezy-trace/blob/main/LICENSE)
[![Status: release candidate](https://img.shields.io/badge/status-release%20candidate-blue)](#current-scope-and-limitations)

Breezy Trace is a local-first developer workspace from **Breezy Labs**. It keeps project registration, Git state, notes, tasks, decisions, and recent local commit history together, so you can return to a repository without reconstructing your context from scratch. It has no telemetry and makes no background network requests. The only network activity is explicit: `clone`, `breezy-trace update --check` (one PyPI request), the opt-in grammar download for multi-language indexing, and opening a project web page in your browser when you press `w`.

**Remote-only projects.** `breezy-trace register https://github.com/owner/repo.git` (or an scp-style `git@host:owner/repo.git`) registers a project with no local checkout — useful for journaling work that lives elsewhere. Everything database-backed works (notes, tasks, decisions, focus, search, handoff/context export, MCP, `timeline --project`); Git-derived features degrade honestly and code tools ask you to clone first. The URL is stored as identity metadata and is never contacted (ADR-010). Open it from the lobby or `breezy-trace <name>` like any project.

## Why Breezy Trace

- **Local-first:** project metadata and journal entries are stored in a local SQLite database.
- **Git-native:** Git remains the source of truth for repository and commit state.
- **No AI dependency:** core features are deterministic and require no model keys or network access.
- **Honest evidence:** manually recorded context is not presented as automatically detected agent activity.
- **Safe by default:** Breezy Trace reads Git state and does not commit, pull, push, reset, stash, or discard repository changes. Journal writes go to Breezy Trace's local SQLite database (actions you take in the CLI/TUI, and MCP writes only when the server is started with --allow-writes) - never to your repository. Git hooks that record commits to the timeline are strictly opt-in (`breezy-trace hooks install` or the palette's "Install Git hooks") and can never block a Git operation - they discard output and always exit 0.
- **No telemetry:** the application does not send project data to Breezy Labs.

## Requirements

- Python 3.11 or newer
- Git installed and available on `PATH`
- A terminal that supports Textual

## Install

### One-line installer

Windows PowerShell (no administrator rights needed):

```powershell
powershell -NoProfile -c "irm https://raw.githubusercontent.com/kikusuka/Breezy-trace/main/scripts/install.ps1 | iex"
```

macOS or Linux:

```bash
curl -LsSf https://raw.githubusercontent.com/kikusuka/Breezy-trace/main/scripts/install.sh | sh
```

The installer installs uv if it is missing, installs Breezy Trace as a uv tool, adds the command to your `PATH`, and verifies the install. The Windows installer also accepts `-Version 0.1.0` and `-WithCode`; the Unix installer accepts `--version 0.1.0` and `--with-code`.

### With uv

If you already have uv:

```bash
uv tool install breezy-trace
uv tool update-shell
```

Restart your terminal after the first install so the `breezy-trace` command is available. For optional multi-language code indexing:

```bash
uv tool install "breezy-trace[code]"
```

### Updating

```bash
breezy-trace update --check
breezy-trace update
```

`update --check` asks PyPI once whether a newer version exists. `update` uses the method Breezy Trace was installed with (uv tool, pipx, or pip), asks for confirmation, and refuses to touch editable development checkouts. Nothing checks for updates automatically.

### Plain pip

Plain `pip install breezy-trace` can leave the command in Python's `Scripts` folder (or `bin` on macOS/Linux), which is often not on your `PATH`, the list of folders your terminal searches for commands. The installers and `uv tool install` avoid this by putting the command in a folder that uv adds to your `PATH`.

If you prefer pip:

```bash
python -m pip install breezy-trace
```

### From a checkout

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,code]"
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

Multi-language indexing is optional. The first explicit index of a language may download that language's grammar into the local cache; source files are never uploaded.

## Quick start

Register a repository once:

```bash
cd ~/code/my-project
breezy-trace register .
```

Then run `breezy-trace` (or `trace` / `btrace`) from that registered repository to open its overview. From an unregistered Git repository, launch either command and the lobby shows a hint; press `o` to add it. From outside a repository, the command opens the global project selector. Shortcuts `breezy-trace .`, `breezy-trace PATH`, and `breezy-trace NAME` (case-insensitive, unique prefix allowed) open a project the same way; an unregistered repository is offered for registration and a plain folder asks first.

## What counts as a project

A project is a Git repository rooted in a normal folder. Your home folder, any folder above it, and filesystem or drive roots are never projects, even if they contain a `.git` folder. Register the repository folder itself instead.

## What you get

| Area | What it does |
| --- | --- |
| Project lobby | Browse registered projects, add an existing folder, create a project, clone a repository, or remove a project from Trace. |
| Resume | Shows notes, open tasks, decisions, Git state, recent local commits, and a ranked "Next up" list that explains why each item made the cut. |
| Metrics | Commit activity, authors, TODO/FIXME markers, and project metrics. |
| Journal | Notes, tasks, and decisions stored in the local SQLite database. |
| Git | Read-only working-tree status, staged and unstaged diff summaries, conflicts, stash count, branches, upstream state, and cached remote branches. |
| Activity | Explicit snapshots of changed Git paths and file-state transitions, plus metadata-only Claude Code and OpenCode session discovery. |
| Code | Explicit symbol and import indexing for Python and optional Tree-sitter languages, with code search, import search, and syntactic Python call sites. |
| Settings | Theme selection, local data backup, and related preferences. |

## Keyboard shortcuts

### Lobby

| Key | Action |
| --- | --- |
| `o` | Add a repository that already exists on this machine. |
| `n` | Create a brand-new project. |
| `c` | Clone a repository from a GitHub, GitLab, or other Git URL. |
| `Delete` | Remove a project from Trace. Its files are never touched. |
| Arrow keys, `Enter` | Select and open a project. |
| `/` | Search notes, tasks, and decisions across all projects; an optional second field narrows by `kind:` and `project:`. |
| `Ctrl+P` or `:` | Open the command palette (actions valid here, plus "Go to <project>"). |
| `?` or `F1` | Open help from anywhere. |

### Inside a project

| Key | Action |
| --- | --- |
| `1`–`7` | Switch between Resume, Metrics, Journal, Git, Activity, Code, and Settings. |
| `Esc` | Return to the lobby. |
| `n` | Add a note. |
| `p` | Pin or unpin a journal note. |
| `t` | Add a task. |
| `d` | Record a decision. |
| `D` | Mark a decision as replaced by a newer one. |
| `x` | Complete a task. |
| `X` | Reopen a completed task. |
| `f` | Start a focus session (optionally naming what you're on); press `f` again to end it. Only one session can be open at a time, and it shows on the project page and timeline. |
| `i` | Index code. |
| `a` | Scan file activity. |
| `s` | Sync agent session metadata. |
| `e` | Export a Markdown handoff. |
| `N` | Write a note in your editor. |
| `m` | Turn TODO/FIXME comments into tasks. |
| `b` | Back up local data. |
| `u` | Show the standup. Press again for 3 and 7 days. The palette's "Weekly review" shows the 7-day retrospective instead. |
| `/` | Search across all projects. |
| `Ctrl+P` or `:` | Open the command palette with actions for this project. |
| `r` | Refresh. |
| `T` or `F2` | Switch between the blue and midnight-blue themes. The choice is remembered. |
| `?` or `F1` | Open help. |
| `w` | Open the project's GitHub or GitLab page. |
| `v` | Open the project in your editor, file manager, or terminal. |
| `R` | Run one of the project's own commands (pytest, npm scripts, cargo, go, gradle, make, dotnet). |

On the classic Windows console, thin block characters are replaced with widely available ones automatically. Set `BREEZY_TRACE_GLYPHS=full` or `basic` to override, or use Windows Terminal for the full look. Nested repositories resolve to their own Git root.

## First screen

An empty lobby shows four buttons: **Add this folder**, **New project**, **Clone from URL**, and **Try the demo**. The first three do the same thing as their `o`, `n`, and `c` keys; the demo builds a small populated example project (`pomo-demo`) so every screen has something to show. A first-ever launch also plays a short guided tour — replay it any time from the command palette (`:` → **Take the tour**). On the old Windows console (when Windows Terminal's `WT_SESSION` is absent), a dismissible **Got it** tip recommends Windows Terminal for these buttons. If you start in an unregistered Git repository, the lobby keeps the single "Press o to add it" hint from the project-root fix; the Windows Terminal tip is hidden so the two hints do not overlap.

## Exit note

After two minutes in a project, pressing `q` or `Esc` (back to the lobby) asks "Leave a note for next time?" The note is saved with the title **Next time**. Press `Enter` on an empty field to carry on without saving; it will not ask again in that session. Turn the prompt off with `breezy-trace config exit_note off`, back on with `breezy-trace config exit_note on`, or press `E` on the Settings page. Run `breezy-trace config` to list local settings. These settings stay in the local data directory; nothing is uploaded.

## CLI reference

| Command | Purpose |
| --- | --- |
| `breezy-trace` (or `trace` / `btrace`) | Open the current project or global home. |
| `breezy-trace .` / `PATH` / `NAME` | Open a project by folder or name; names are case-insensitive and allow a unique prefix. |
| `breezy-trace config` | List every preference with its effective value. |
| `breezy-trace config KEY` | Show one setting's value, default and description. |
| `breezy-trace config exit_note off` | Set a flag (`on`/`off`); `config theme NAME` picks a theme, `config KEY default` resets. |
| `breezy-trace register <path>` | Register a Git repository. |
| `breezy-trace register <URL>` | Register a remote-only project (journal features, no local checkout — ADR-010). |
| `breezy-trace register . --name "Display name"` | Register with a display name. |
| `breezy-trace projects` | List registered projects. |
| `breezy-trace home` | Open the global project selector. |
| `breezy-trace note` (no title) | Write the note in your editor (`$VISUAL` / `$EDITOR`; Notepad on Windows). |
| `breezy-trace todos [--import]` | List TODO/FIXME comments, or turn them into tasks without duplicates. |
| `breezy-trace standup [--days N] [--all-authors]` | Markdown standup: your commits, finished tasks, decisions, and what is next, across all projects. |
| `breezy-trace review [--days N] [--all-authors]` | Markdown weekly review (default 7 days): commits, focus sessions, decisions made and superseded, and what is still open. |
| `breezy-trace prompt [--fast] [--unicode]` | A few characters of project state for your shell prompt; silent outside registered repositories. |
| `breezy-trace prompt --init SHELL` | Setup code for `powershell`, `bash`, `zsh`, or `starship`. |
| `breezy-trace open [PATH]` | Open a folder in Breezy Trace, adding it first if needed (offers `git init` for a plain folder). |
| `breezy-trace integrate install` | Windows: add a right-click **Open with Breezy Trace** to Explorer (`uninstall` / `status` too). |
| `breezy-trace new NAME [--in DIR]` | Create a new project: a folder with an empty Git repository, registered. |
| `breezy-trace clone URL [--into DIR]` | Clone a GitHub / GitLab / any Git URL and register it (uses the network because you ask). |
| `breezy-trace demo [--rebuild] [--no-open]` | Build the packaged demo project (`pomo-demo`, a week of commits and journal history) and open it; `--rebuild` wipes and reseeds it. |
| `breezy-trace search QUERY [--kind note\|task\|decision] [--project NAME]` | Search notes, tasks, and decisions across every project (FTS5-ranked; repeat `--kind` to combine). |
| `breezy-trace search --rebuild` | Rebuild the search index from the journal tables. |
| `breezy-trace timeline [--project NAME] [--kind KIND] [--source SRC]` | The append-only event timeline with provenance badges; `--all` includes soft-deleted rows, `--delete`/`--restore EVENT_ID` hide or bring back an entry. |
| `breezy-trace mcp [--allow-writes]` | Serve project memory to MCP clients over stdio: projects, status, journal search, tasks, decisions, activity, commits, and the redacted handoff document. Read-only by default; `--allow-writes` adds journal note/task/decision writes with `agent:*` provenance (ADR-006/013). Client setup for Claude Desktop, Claude Code, Cursor, Windsurf and generic stdio clients: [docs/MCP.md](docs/MCP.md). |
| `breezy-trace handoff [--out FILE]` | Markdown summary for any agent or teammate: next-up with reasons, focus, pinned notes, tasks, decisions, activity, commits. Secrets are redacted automatically. |
| `breezy-trace context [--out FILE]` | Safe-to-commit agent context file: project, detected commands, next-up, open tasks, active decisions, pinned notes. Curated fields only; secrets redacted (M27). |
| `breezy-trace --no-intro` | Skip the animated boot sequence (or set `BREEZY_TRACE_NO_INTRO=1`). |
| `breezy-trace status` | Show read-only Git status. |
| `breezy-trace inspect` | Show staged/unstaged diff summaries, merge conflicts, and stash count. |
| `breezy-trace branches` (or `breezy-trace git`) | Show local branches, upstream divergence, cached remote branches, and commit differences. |
| `breezy-trace sessions --sync` | Discover and index local Claude Code and OpenCode session metadata. |
| `breezy-trace sessions` | List previously indexed agent sessions. |
| `breezy-trace activity scan` | Explicitly snapshot changed Git paths without reading file contents. |
| `breezy-trace activity log` | Show recorded file-state transitions. |
| `breezy-trace code languages` | List built-in and optional parser support. |
| `breezy-trace code index` | Explicitly index supported language symbols and imports. |
| `breezy-trace code search <query>` | Search indexed symbols across supported languages. |
| `breezy-trace code imports [query]` | Search indexed imports across supported languages. |
| `breezy-trace code calls [query]` | Inspect syntactic Python call sites (targets are not resolved). |
| `breezy-trace code impact <query>` | Show what depends on an indexed file or symbol (importers + call sites). |
| `breezy-trace test run [args]` | Run the project's pytest suite, record the outcome and show the tail. |
| `breezy-trace test last` / `test history` | Show the latest or all recorded test runs. |
| `breezy-trace backup` | Create a consistent portable SQLite backup. |
| `breezy-trace backup --output ./trace-backup.sqlite3` | Choose a backup destination. |
| `breezy-trace restore ./trace-backup.sqlite3 --yes` | Restore local data after explicit confirmation. |
| `breezy-trace resume` | Show notes, open tasks, decisions, Git state, and recent local commits. |
| `breezy-trace note "Title" --body "..."` | Save project context. |
| `breezy-trace edit <note-id> [--title "..."] [--body "..."]` | Edit a note's title or body. |
| `breezy-trace pin <note-id>` / `unpin <note-id>` | Pin a note so it stands out, or unpin it. |
| `breezy-trace journal` | List recent notes (`[pinned]` marks pinned ones). |
| `breezy-trace task "Title" --details "..." [--priority high\|normal\|low] [--due YYYY-MM-DD]` | Add an open task. |
| `breezy-trace tasks` | List open tasks (priority first, then oldest), with priority/due markers. |
| `breezy-trace tasks --all` | Include completed tasks. |
| `breezy-trace done <task-id>` | Complete an open task. |
| `breezy-trace reopen <task-id>` | Move a completed task back to open. |
| `breezy-trace focus start [--intent "..."] [--task ID]` | Open a focus session on this project (one at a time across all projects). |
| `breezy-trace focus stop` | End the open focus session and link the commits made during it. |
| `breezy-trace focus link [--all]` | Backfill commit links for ended sessions (idempotent). |
| `breezy-trace focus list [--all]` | List recent sessions with linked-commit counts; `--all` spans every project. |
| `breezy-trace hooks install` | Opt in to Git hooks: `post-commit`/`post-merge` record timeline events. Foreign hooks are never touched. |
| `breezy-trace hooks status` | Show whether the managed hooks are installed, foreign, or missing. |
| `breezy-trace hooks uninstall` | Remove only the Breezy Trace-managed hook files. |
| `breezy-trace decision "Title" "Decision" [--supersedes ID]` | Record a project decision, optionally replacing an earlier one. |
| `breezy-trace decisions [--all]` | List active decisions (`--all` includes superseded history). |
| `breezy-trace supersede <old-id> <new-id>` | Mark one decision as replaced by another. |
| `breezy-trace reinstate <id>` | Move a superseded decision back to active. |
| `breezy-trace update --check` | Ask PyPI once whether a newer version exists (one request, no upgrade). |
| `breezy-trace update [--yes]` | Upgrade with the method used to install Breezy Trace (uv tool, pipx, or pip). |
| `breezy-trace doctor [--plain\|--json]` | Check install health: Python, version, data dir, database integrity, Git, FTS5, optional extras, registered projects (missing folders flagged), and a live probe that `breezy-trace mcp` starts and lists its tools. Exits non-zero on any failure. |
| `breezy-trace unregister <name-or-path>` | Remove a project from the selector. |

Read commands accept `--json` (a versioned `{"version", "command", "data"}` envelope with raw ISO timestamps) or `--plain` (stable tab-separated records) for scripts; write commands and `todos --import` reject them. `--json`/`--plain` show journal fields as stored in the local database; handoff/context exports and MCP tool results redact credential-like spans before they leave the export/server, so treat CLI machine output as local sensitive data.

Journal commands operate on the registered project containing the current working directory. They do not silently create or register projects.

## Data, privacy, and safety

The application database is stored in the operating system's per-user application data directory (resolved with `platformdirs`). SQLite uses foreign keys and WAL mode. Project registration and journal records are local to that database; your Git repository is not modified. Use `breezy-trace backup` before moving machines or making risky changes. Restore validates the SQLite integrity and Breezy Trace schema before replacing the database; always close other Breezy Trace processes first. Restore requires the explicit `--yes` flag. Set `BREEZY_TRACE_DATA_DIR` to use a separate data folder.

Unregistering a project removes its registry record and associated journal data through SQLite foreign-key cascading. Back up the application data directory before manually changing or deleting it.

Breezy Trace does not run a background watcher, startup fetch, or automatic update check. Network access happens only when you explicitly clone a repository, explicitly index a language whose grammar is not cached locally, or run `breezy-trace update --check`. That check sends one request to `https://pypi.org/pypi/breezy-trace/json` with a 10-second timeout and sends no project data; `breezy-trace update` downloads the package from PyPI through uv, pipx, or pip. Agent integrations read metadata only and never read prompts or transcripts. `breezy-trace mcp` exposes the same local data to MCP clients as a child process over stdio. It opens no ports and only runs while a client keeps it alive. By default it is read-only; with `--allow-writes` it can also add or complete journal entries, with `agent:*` provenance and the same secret warning used by the CLI/TUI. MCP read tools and handoff/context exports redact credential-looking text before it leaves the server process; secret warnings name the kind of credential, never the value.

## Shell prompt

`breezy-trace prompt` prints something like `cyrrus main *2 ^1 t3` (project, branch, changed files, unpushed commits, open tasks) and nothing at all outside a registered repository, so it is safe in every prompt. It has a fast path that avoids loading the full TUI. `--fast` prints only the project name and open tasks and avoids the Git status call used by the full prompt. Add it to your prompt with the generated setup code, for example in PowerShell:

```powershell
breezy-trace prompt --init powershell >> $PROFILE
```

`--fast` prints only the project name and open tasks (one Git call), and `--unicode` uses `± ↑ ↓ ✓ ○` instead of ASCII. The classic `cmd.exe` prompt cannot run commands, so use PowerShell or Windows Terminal.

## Adding projects from Windows Explorer

```bat
breezy-trace integrate install
```

This adds **Open with Breezy Trace** to the right-click menu of folders (Windows 11: under *Show more options*). Choosing it adds the folder if needed and opens it; for a folder that is not a Git repository yet, it asks before creating one. It only writes two per-user registry keys, and `breezy-trace integrate uninstall` removes them. You can also drag a folder from Explorer into the path box of the `o` dialog.

## Development and validation

```bash
python -m pip install -e ".[dev,code]"
ruff format --check .
ruff check .
pytest
python -m build
python -m twine check dist/*
```

## Standalone downloads

Binary releases are available for Windows (x64 and ARM64), macOS (x64 and ARM64), and Linux (x64 and ARM64). **The programs are not code-signed yet**, so:

- **Windows:** SmartScreen may warn when running the executable; click "More info" → "Run anyway"
- **macOS:** Right-click (or Control-click) the app and choose **Open** the first time you run it

Linux programs are built on Ubuntu 22.04 and need glibc 2.35 or newer.

### Checksum verification

Download `SHA256SUMS.txt` from the same release, then compare its line for your
archive with the hash of the file you downloaded (use the archive name for your
platform and version):

```powershell
# Windows PowerShell
Get-FileHash .\breezy-trace-0.2.0-windows-x64.zip -Algorithm SHA256
```

```bash
# macOS
shasum -a 256 breezy-trace-0.2.0-macos-arm64.tar.gz

# Linux
sha256sum breezy-trace-0.2.0-linux-x64.tar.gz
```

The SHA-256 checksums are published in `SHA256SUMS.txt` on the GitHub Release
page alongside each asset.

### Installing a standalone binary

1. Download the appropriate archive for your platform from the GitHub Release
   page.
2. Extract the archive (e.g., `Expand-Archive breezy-trace-0.2.0-windows-x64.zip`
   or `tar xzf breezy-trace-0.2.0-macos-arm64.tar.gz`). It contains a
   `breezy-trace` folder with the program, plus `LICENSE`,
   `THIRD_PARTY_NOTICES.txt`, and `README-STANDALONE.txt`.
3. Move the extracted `breezy-trace` folder to a permanent location, then add
   that folder to your `PATH` (or run `breezy-trace` from inside it).

#### Adding to PATH (PowerShell)

```powershell
# Example: add C:\Tools\breezy-trace to the user PATH
[Environment]::SetEnvironmentVariable(
    "PATH",
    [Environment]::GetEnvironmentVariable("PATH", "User") + ";C:\Tools\breezy-trace",
    "User")
```

#### Adding to PATH (macOS / Linux)

```bash
export PATH="$PATH:/opt/breezy-trace"
```

### Updating

To update a standalone install, download the new version archive and reinstall it over the top (or download and extract the new version). The `breezy-trace update` command will refuse to modify a standalone install — use the new version directly.

For a reproducible cold/incremental indexing benchmark against a synthetic repository:

```bash
python scripts/benchmark_index.py --files 1000
```

See [CONTRIBUTING.md](https://github.com/kikusuka/Breezy-trace/blob/main/CONTRIBUTING.md) for the development workflow and [RELEASING.md](https://github.com/kikusuka/Breezy-trace/blob/main/RELEASING.md) for the full pre-release and publishing checklist.

## Current scope and limitations

Breezy Trace includes project registration (local folders and remote-only URLs), a terminal dashboard, notes/tasks/decisions with lifecycle (pin/edit, priority/due, supersede/reinstate), focus sessions linked to commits, Git working-tree status and branch intelligence, file activity, FTS5 journal search, test-run memory, code intelligence (Python built in, optional tree-sitter languages, impact analysis), opt-in Git hooks, standup/weekly-review reports, portable SQLite backup/restore, a read-only-by-default MCP server for agents, `doctor` install diagnostics, and `update` self-upgrade for package installs. The 1.0 stability promise — what is guaranteed versus what may change — is documented in [docs/STABILITY.md](docs/STABILITY.md).

**Agent sessions.** Claude Code and OpenCode metadata-only session discovery is available through `breezy-trace sessions --sync`. Breezy Trace reads Claude Code `sessions-index.json` and OpenCode session metadata JSON only; it does not read transcript/message stores or persist prompt text, summaries, or session titles. The full contract — sources, stored fields, guards, and what is never touched — is documented in [docs/AGENT-DISCOVERY.md](docs/AGENT-DISCOVERY.md). Cursor, Windsurf, VS Code, Zed, file-activity-to-agent correlation, remote-provider APIs, resolved call graphs, and agent-to-file attribution are not implemented yet and are not claimed as available.

**Call sites.** The current Python call-site command reports syntactic call expressions only; it does not resolve runtime targets.

**Test runs.** `breezy-trace test run` executes the project's pytest suite (detected the same way as the "Run" palette) with a JUnit report, records passed/failed/skipped/errors plus duration as a `test_runs` row and a `test` timeline event, and prints the output tail. `test last`/`test history` review recorded runs (`--plain`/`--json` supported), `status` shows the latest run, and handoffs/context files carry it — so agents see whether the suite was green. Running "pytest" from the TUI's Run menu records the same way. Only pytest is executed for now; other detected runners are listed but not run.

**Impact.** `breezy-trace code impact <query>` answers "what breaks if I change this?" for an indexed file path or symbol name: it lists the file's own symbols and imports, the indexed files that import it (Python module resolution via the dependency graph; other languages report raw import strings without resolved targets), and — for Python symbols — syntactic call sites that name them. Like call sites, impact is advisory metadata, not a resolved call graph.

**File activity.** File activity currently requires an explicit `activity scan`. It records Git-reported paths and status transitions only, does not capture or store file contents (Git may inspect files while calculating status), and does not run a background watcher. Its event history is automatically bounded to the newest 10,000 events per project and 90 days; current working-tree state is retained separately.

**Code intelligence.** Code intelligence currently requires an explicit `code index`. Re-indexing is incremental: unchanged files are skipped on a size/mtime fingerprint before their contents are read, and the content hash remains the source of truth for anything that did change. Python parsing is built in, while JavaScript, TypeScript/TSX, Rust, Go, Java, C#, C/C++, Ruby, and PHP use optional Tree-sitter support. It stores symbol/import metadata and content hashes only, and never stores source text, comments, or docstrings. Tree-sitter grammars are fetched only on the user's explicit indexing action and cached locally; this grammar download is the only network activity involved in multi-language indexing. Git-ignored files, symlinks, and files larger than 1 MB are skipped.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](https://github.com/kikusuka/Breezy-trace/blob/main/CONTRIBUTING.md) for the local setup, checks, and pull-request expectations, and [CODE_OF_CONDUCT.md](https://github.com/kikusuka/Breezy-trace/blob/main/CODE_OF_CONDUCT.md) for community expectations. For security issues, follow [SECURITY.md](https://github.com/kikusuka/Breezy-trace/blob/main/SECURITY.md) instead of opening a public issue.

## License

Breezy Trace is released under the MIT License. See [LICENSE](https://github.com/kikusuka/Breezy-trace/blob/main/LICENSE) for the complete terms.

Copyright (c) 2026 Breezy.
