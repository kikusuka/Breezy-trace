# Contributing to Breezy Trace

Thanks for helping improve Breezy Trace. This project is a local-first developer tool, so changes should preserve privacy, predictable behavior, and a calm terminal experience.

## Before you start

- Python 3.11 or newer
- Git installed and available on `PATH`
- A terminal that supports Textual

## Set up a development checkout

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,code]"
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

Multi-language indexing uses the optional `code` extra. Python indexing works without it.

## Run the checks

```bash
ruff format --check .
ruff check .
pytest
python -m build
python -m twine check dist/*
```

Run `ruff format .` to apply formatting. The full test suite also runs on Windows, macOS, and Linux in CI.

### Tests and snapshots

TUI tests are Textual pilot tests plus SVG snapshots (`tests/snapshots/`).
Every changed screen is captured in all four themes (`sky`, `midnight`,
`contrast`, `mono`) at widths 60, 100, and 140 — see
[docs/TESTING.md](docs/TESTING.md) for the full testing policy.

When a change intentionally alters a screen, review the diff and regenerate:

```bash
pytest --snapshot-update
```

Never regenerate snapshots just to make CI pass — a snapshot diff is a UI
change and should be explained in the pull request.

### Trying the app

```bash
breezy-trace demo          # build the packaged demo workspace and open it
breezy-trace doctor        # verify the install, including MCP reachability
```

Manual QA should use a temporary data directory so real project data is
never touched:

```bash
BREEZY_TRACE_DATA_DIR=/tmp/bt-qa breezy-trace
```

## Milestone workflow

This repository is developed in reviewed milestones. [AGENTS.md](AGENTS.md)
is the working agreement (safety rules, evidence requirements, milestone
workflow) and [docs/ROADMAP.md](docs/ROADMAP.md) /
[docs/PROGRESS.md](docs/PROGRESS.md) track what is planned, in flight, and
merged. [RELEASING.md](RELEASING.md) is the release checklist.

## Code expectations

- Keep Git access read-only. Do not add commands that commit, pull, push, reset, stash, or discard changes.
- Do not add telemetry, analytics, or background network calls.
- Do not read or persist prompts, transcripts, source text, comments, or docstrings from agent or code-index data.
- Prefer standard-library solutions and the existing dependencies.
- Add type hints to public functions.
- Add or update tests for behavior changes.
- Keep user-facing messages clear and honest about what was actually detected.
- Update `CHANGELOG.md` for notable user-visible changes.

## Pull requests

- Keep changes focused and explain the user-visible effect.
- Include the checks you ran.
- Make sure CI is green before requesting review.
- Do not include secrets, tokens, personal data, local databases, build output, or virtual environments.
- Do not force-push a shared branch or rewrite published history.

## Commit messages

Use a short imperative subject, for example:

```text
fix: close registry connections after lookup
docs: explain optional multi-language indexing
```

## Community

By participating in this project, you agree to follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Security

Do not report security issues in a public issue. Follow [SECURITY.md](SECURITY.md).
