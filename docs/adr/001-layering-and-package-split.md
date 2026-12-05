# ADR-001: Layered package split

Status: accepted (milestone M4)

## Context

`app.py` grew to ~2,500 lines and the flat module list mixed terminal UI,
Git/subprocess work, SQLite storage and pure helpers. Part 7.1 of the master
brief fixes the target structure: `core/` (no UI imports), `services/`
(data and subprocess work, importing `core` only), `ui/` (Textual app,
screens, theme, copy) and `cli/` (argparse wiring). The layering rule is
enforced by a test that walks every module's imports.

## Options

1. **Big-bang rewrite** into the final screen/view-model architecture now.
   Rejected: M6–M9 deliberately rebuild the screens; rewriting them twice
   would waste the milestone and risk behaviour changes.
2. **Move files into packages and split `app.py` with mixins.** Modules keep
   their code verbatim; `TraceApp` inherits `TraceActions`/`TraceViews`-style
   mixins so every `self.` call site is unchanged. Screen builders move to
   `ui/screens/` as mixin classes — a stepping stone to the M6 view models,
   not the final shape.
3. **Compatibility shim modules** (`breezy_trace/journal.py` re-exporting
   `services.journal`). Rejected: leaves the flat layout in place and every
   later milestone would trip over it.

## Decision

Option 2.

- `core/`: `models`, `time`, `events`, `config`, `database` — domain types,
  time, the event timeline and storage primitives. No `services`, `ui` or
  `cli` imports.
- `services/`: `git`, `registry`, `journal`, `activity`, `agents`, `metrics`,
  `code_index`, `polyglot_index`, `depgraph`, `call_graph`, `backup`,
  `remotes`, `runners`, `standup`, `actions`, `launchers`, `updater`,
  `editor`, `integrate`, `settings`, `visits` — imports `core` only.
- `ui/`: `app` (lifecycle + dispatch), `theme`, `visuals`, `copy`,
  `widgets`, `screens/` (dialogs, help, intro, project picker and one mixin
  per current view) — imports `core` and `services`.
- `cli/`: former `cli.py` plus `prompt` — imports `core`, `services` and,
  transitionally, pure helpers from `ui` (`visuals.basic_glyphs`,
  `theme`'s `GitStatus` predicates). The CLI already imported `visuals`
  before the split; tightening this is left to M8's keymap/CLI cleanup.
- `TraceApp` keeps only layout, lifecycle, bindings and dispatch under
  ~400 lines; actions and view builders live in mixin classes under
  `ui/actions.py` and `ui/screens/`, preserving every `self.` call site —
  the M4 diff is moves, not rewrites.

## Consequences

- `tests/test_layering.py` enforces the import directions mechanically.
- Public import paths change (`breezy_trace.journal` →
  `breezy_trace.services.journal`); this is an internal package, the CLI
  entry points are unchanged.
- Mixins are deliberately temporary: M6–M9 replace screen mixins with view
  models and thin renderers per ADR-004.

## Actions

- M5 builds `ui/theme/` tokens/themes on this layout.
- M8 reviews whether `cli` still needs `ui` helpers.
