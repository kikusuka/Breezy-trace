# ADR-012: Dependency policy

## Context

Breezy Trace is a local-first tool people run on their own machines. Its
supply-chain surface is deliberately small, and 1.0 should record the rules
that keep it that way — several already exist informally in AGENTS.md and
the workflows.

## Options

- **Adopt a dependency-bot / auto-upgrade pipeline** — rejected: automatic
  upgrades of runtime dependencies in a privacy tool widen the blast
  radius without review.
- **Document and enforce the existing minimal-dependency posture** —
  chosen.

## Decision

- **Runtime dependencies stay minimal and bounded.** Today: `platformdirs`,
  `textual`, `rich` — all with upper bounds. The optional `[code]` extra
  (`tree-sitter`, `tree-sitter-language-pack`) is opt-in and likewise
  bounded.
- **No new runtime dependency without an ADR and maintainer approval**
  (already the AGENTS.md rule; this ADR makes it a 1.0 commitment).
  Prefer the standard library first.
- **No telemetry, analytics, or network-behaviour libraries.** Network
  access remains limited to the explicit actions already documented
  (clone, grammar fetch, `update --check`, package installs).
- **CI pins what it builds with.** PyInstaller is pinned to an exact
  version in `binaries.yml`; workflow actions are pinned to commit SHAs.
- **Security scanning stays on.** The dependency-audit and security
  workflows run on every PR; a newly published dependency version must
  age before adoption (supply-chain caution), matching the repo's
  minimum-release-age posture.
- **Dev dependencies are not user-facing** but follow the same review
  standard; they never ship inside the wheel or standalone binary beyond
  what the build requires.

## Consequences

- The runtime dep list is a reviewed surface: adding one is a deliberate,
  documented event, not a drive-by `pip install`.
- Upper bounds mean a broken upstream major release cannot silently
  break installs; raising a bound is a normal reviewed change.
- Standalone binaries keep a smaller, auditable footprint because the
  `[code]` extra is excluded from them (see `packaging/README-STANDALONE.txt`).
