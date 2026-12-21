# ADR-014: Project map — data assembly and rendering

Status: accepted (implemented M37–M39)

## Context

M37 adds a project map: clustered, layered view of a repository's files,
symbols and the import/call relationships between them, fed entirely by the
existing code index — no second index, no network, no new runtime dependency.
M38 renders it as a TUI screen. This ADR fixes where the data comes from, what
is fact versus estimate, and how the screen is drawn.

## What exists today (verified in code)

- Index tables (`core/database.py`, schema v15):
  - `code_indexed_files(project_id, path, content_hash, indexed_at, parse_error,
    language, mtime_ns, size_bytes)` — PK `(project_id, path)`.
  - `code_symbols(id, project_id, path, name, qualified_name, kind, line,
    end_line, language)`.
  - `code_imports(project_id, path, module, line, language)` — raw module
    strings, including unresolved ones.
- Incremental freshness (M28): `services/code_index.py::index` and
  `services/polyglot_index.py::index` skip files whose `(mtime_ns, size_bytes)`
  fingerprint matches; `source_fingerprint(root, relative)` is the cheap
  stat-only check. Stale rows are deleted on index.
- Import resolution: `services/depgraph.py::build_dependency_graph` maps
  `.py` files to dotted modules (`module_map`, `__init__.py`-aware) and
  resolves `code_imports.module` strings via `_resolve` (relative imports
  handled). Unresolved imports produce **no edge** — the module string is
  simply dropped. `DependencyGraph.cycles()` returns SCCs > 1 (Tarjan).
  `services/impact.py::_python_reverse_edges` duplicates the same resolution
  to keep `(importer, module, line)` provenance per reverse edge.
- Call sites: `services/call_graph.py::PythonCallGraph.scan` is a **live**
  per-query AST scan of `.py` files — call sites are not persisted anywhere.
  Records carry `resolution: "unresolved-syntax"` honestly.
- Languages: `services/polyglot_index.py::LANGUAGE_EXTENSIONS` covers
  javascript/typescript/tsx/rust/go/java/csharp/c/cpp/ruby/php via optional
  Tree-sitter (`code` extra). Python is built-in (`services/code_index.py`).
- Git: `services/git.py` — `changed_files` (porcelain, working tree),
  `recent_commits`, `commits_between`, `inspect_status`. `commits` table has
  no per-file rows; `file_events` is activity metadata, not git truth.
- UI: `ui/views.py` tab registry; `ui/keymap.py::KeyCommand` declares every
  key once (help + palette); `ui/theme` PALETTE/HEAT/glyphs;
  `ui/visuals.py::sparkline`; screens are `ModalScreen`s (see the doctor and
  feature-browser screens) or `Text` view-models rendered into panels.
  ADR-004 view-models: heavy data is gathered off the render path.
- CLI output: `cli/output.py::emit_json` prints the versioned envelope
  `{"version", "command", "data"}`; `emit_rows`/`emit_kv` for `--plain`/text.

## Fact vs estimate vs out of scope

- **Fact**: file existence, symbol names/lines/kinds, import module strings,
  resolved file→file import edges (where the spec's resolver succeeds),
  parse errors, index timestamps, working-tree dirty state, import cycles.
- **Estimate/derived**: token estimates (`ceil(chars/4)`), cluster sizes,
  edge "strength" (weight = evidence line count, a count not a measurement),
  "changed recently" (a window we choose, labelled as such).
- **Out of scope**: runtime call graphs, coverage numbers, cross-repo edges,
  unresolved third-party/stdlib imports (listed as "outside this map"), any
  watcher/auto-refresh, braille/graphviz rendering.

## Decision

### Data layer split

- `core/map.py` — pure, no UI/database/git imports (enforced by
  `tests/test_layering.py`): `MapNode`, `MapEdge`, `MapModel` dataclasses plus
  the deterministic algorithms — directory clustering (≤12 clusters, smallest
  merged into "other"), SCC condensation, longest-path layering, spatial
  neighbour search for `h j k l`. Everything here is unit-testable on
  hand-built inputs.
- `services/codemap.py` — assembles a `MapModel` for a `Project`: reads
  `code_indexed_files`/`code_symbols`/`code_imports`, resolves edges, collects
  freshness (`indexed_at` = max `indexed_at`; `stale_files` = fingerprint
  mismatches; `failed_files` = `parse_error IS NOT NULL`), gathers git
  signals, and calls the core algorithms. This is the only place DB and Git
  meet the map.

### Edges

- **`import` edges (file level)**: resolved module → file, per language:
  - Python: reuse `depgraph.module_map` + `depgraph._resolve` semantics
    (relative imports, `__init__.py` packages). Every edge carries
    `evidence: [(path, line)]` from `code_imports.line`; a test asserts no
    edge lacks evidence.
  - TypeScript/JavaScript (new in M37): a resolver for relative specifiers
    (`./x`, `../x`, `../x/index`, extensions `.ts/.tsx/.js/.jsx/.mjs/.cjs`)
    against git-listed files. Package/alias imports (`@/`, bare specifiers)
    stay unresolved → "outside this map".
  - Every other language: raw `code_imports.module` strings are collected as
    **unresolved** and reported; no edges are drawn. The map states this per
    language.
- **`call-site` edges (symbol level only)**: computed on demand at symbol
  zoom via `PythonCallGraph.scan` (same honest "syntactic, name-matched"
  label `code impact` already uses). File/cluster levels show import edges
  only — aggregating call sites repo-wide would mean an uncached full AST
  pass on every map build, which the 5,000-file timing requirement argues
  against. Call-site edges carry `evidence` file:line and `resolved: false`.

### Freshness signals

- `changed_recently` per file/cluster: **one** batched
  `git log --since=<window> --name-only --format=` call (window = since
  `indexed_at`, capped) plus the working-tree porcelain set from
  `changed_files`. Files in either set are flagged; the UI labels the window.
- `in_cycle`: SCC membership from the condensation step (Python resolved
  graph; TS/JS resolved graph merged where both exist — cycles are computed
  per-language then unioned, never across languages).
- `stale_files`: stat-fingerprint mismatch vs `code_indexed_files`
  (`mtime_ns`/`size_bytes`) — cheap, no file reads.
- `failed_files`: `parse_error IS NOT NULL` rows, with the error text
  available to the inspector.
- Estimated size: `ceil(size_bytes / 4)` labelled "~N tokens if read whole".

### Clustering and layering (core/map.py)

- Cluster = top-level directory package; depth chosen so ≤12 clusters;
  smallest clusters merge into "other". Deterministic: sorted paths, stable
  tie-breaks — same input, same map (tested).
- Layering: condense SCCs → longest-path layering so dependencies flow
  left→right; a cycle renders as one node with the cycle glyph.

### CLI and screen

- `breezy-trace map --json` → `emit_json("map", model_dict)` (versioned
  envelope per ADR-011); `--plain` → indented outline with counts; bare
  `map` opens the screen (M38).
- `ui/screens/map.py`: `MapScreen` (full screen, not modal — it needs
  60×20 minimum) + `build_map_vm(model, focus, zoom, width, height)` pure
  function returning positioned nodes/edges; a thin renderer draws box
  characters into a text grid. Data assembly runs in a `run_worker`
  ("latest request wins" — a newer request cancels stale results). Below
  60×20 the standard "make this window a larger" message shows; below 100
  columns the inspector becomes a toggled bottom sheet.
- Navigation/keys declared once in `ui/keymap.py` (`h j k l`, arrows, `Tab`,
  `Enter` zoom, `Esc`/`Backspace` out, `/` find, `m` matrix, `i` inspector,
  `e` editor, `r`/`R` refresh, `?` help) — palette + Help pick them up
  automatically.
- Style: muted "map" role colours added to every theme palette (including
  `contrast`/`mono` fallbacks); node kinds get glyphs, edge kinds get line
  styles (solid import, dashed call-site), selection is reverse video —
  never colour alone. `BREEZY_TRACE_GLYPHS`/`ascii` fallbacks respected;
  reduced-motion disables animated zoom.

## Consequences

- No schema change for M37/M38: everything derives from existing index
  tables. M39's `usage_log` is the only new table (ADR-015, v16).
- The 5,000-file timing is a logged benchmark, not an assertion; caps
  (max clusters 12, max edges drawn per node, symbol-zoom scan limits) keep
  pathological repos responsive.
- TS/JS resolution is deliberately narrow (relative imports only); the docs
  matrix says exactly what resolves where.
