# Breezy Trace working agreement

## Safety

- Do not push, tag, publish, upload, or merge. Prepare work for maintainer review only.
- Do not read, print, store, request, or commit secrets. Do not weaken secret scanning.
- Work only inside this repository and the OS temporary directory, apart from a maintainer-supplied release-notes path. Tests and manual runs must use a temporary `BREEZY_TRACE_DATA_DIR` and must not touch real Breezy Trace data.
- Do not rewrite history, force anything, or reset maintainer work. Preserve unrelated changes.
- Do not add runtime dependencies, telemetry, analytics, automatic update checks, network behavior, or project-writing Git behavior without an ADR and maintainer approval.

## Evidence and quality

- Report only command output observed during the current session. Say `NOT RUN` and explain when evidence is unavailable.
- “All tests pass” requires the totals line from a full-suite run. Run long checks in the background with output redirected to a file and poll it.
- Do not delete, weaken, rewrite, or skip a test merely to pass a check. Do not patch source through scripts or regular expressions. Keep UTF-8 and LF line endings.
- Before reporting, inspect the diff and status. Remove scratch files; leave only deliberate changes.
- Run the milestone’s applicable quality gates: whole-repository Ruff, a fresh editable development environment and full tests, tests for new behavior, accessibility and copy checks, build and wheel smoke test, documentation/changelog, and cross-platform review.

## Milestone workflow

1. At every session start, read this file, `docs/ROADMAP.md`, and `docs/PROGRESS.md`; then run `git fetch origin`, `git status`, and `git log --oneline -10`.
2. Work on one milestone, one branch, and one review request at a time. Start from `origin/main`; if the previous milestone is not merged, stop and report it.
3. Record the acceptance checklist in the report or `docs/pr/mNN.md`. Use small commits with one concern each.
4. Update `docs/PROGRESS.md` when the milestone is ready for review.
5. Stop after the report. The maintainer decides `merged`/`next`, `fix: …`, `pause`, `skip M<n>`, or `reprioritize: …`.

## Stop and ask

Stop instead of improvising when Git state is unexpected, work overlaps an open review, a check fails without a clear explanation, a public privacy/read-only promise changes, a dependency is needed, or a schema change may lose data.
