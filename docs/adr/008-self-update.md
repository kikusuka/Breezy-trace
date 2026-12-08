# ADR-008: Explicit self-update via the install method (retroactive)

## Context

`breezy-trace update` upgrades package installs (uv tool, pipx, pip).
Three constraints shaped the design: (1) the app cannot safely rewrite
its own installation from inside a running process on every platform;
(2) editable development checkouts and frozen standalone binaries must
never be touched; (3) the check must not become background behaviour —
the local-first promise forbids mid-session network calls.

## Options

- **Silent/background auto-update** — rejected: violates the no-background-
  network rule and can break a running TUI mid-session.
- **In-place binary self-replacement** — rejected for standalone builds:
  PyInstaller folders are replaced wholesale by the user; code signing is
  not present (ADR-009 territory).
- **Detect the install method and hand the right command to the user** —
  chosen.

## Decision

- `services/updater.py::detect_install_method` classifies the install as
  `uv tool`, `pipx`, `pip`, `standalone (frozen)` or `editable` from the
  module path, `sys.prefix` and distribution metadata.
- `update` refuses editable checkouts and standalone binaries with honest
  messages; package installs get a confirmation prompt (`--yes` for
  scripts) and the upgrade runs through the detected tool
  (`uv tool upgrade`, `pipx upgrade`, `pip install --upgrade`).
- On Windows the upgrade is finished by a visible helper PowerShell
  window because a running executable cannot replace itself.
- `update --check` performs exactly one request to the PyPI JSON API and
  reports installed/latest versions — it is the only automatic-update-
  adjacent network call, and it is strictly opt-in.
- M33 made the advice install-aware: `--check` prints the detected method
  and points standalone users at GitHub releases and editable users at
  `git pull` + reinstall instead of a command that would refuse.

## Consequences

- Self-update can never corrupt an install it does not understand —
  unknown layouts fall back to "cannot determine" rather than guessing.
- The check sends no project data; the upgrade itself goes through the
  user's own package tool, not bespoke download code.
- Standalone binaries remain manually updated by design (documented in
  `packaging/README-STANDALONE.txt`).
