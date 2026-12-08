# ADR-011: `--json` output stability

## Context

Every read command accepts `--json` and prints a versioned envelope:

```json
{"version": 1, "command": "tasks", "data": [...]}
```

`version` is the *output* schema version (`cli/output.py::SCHEMA_VERSION`),
deliberately separate from the database schema version. Agents, scripts and
the MCP-adjacent tooling increasingly consume this output, so 1.0 needs a
written promise about what may change and what may not.

## Options

- **No promise — output is whatever the code prints** — rejected: silent
  breakage for every consumer on each release.
- **Full freeze — `data` shapes never change** — rejected: it would freeze
  the product's ability to add fields (e.g. the `remote` flag, `pinned`,
  `snippet`) that make the data more useful.
- **Versioned envelope with additive-only `data` evolution** — chosen.

## Decision

- The envelope itself is stable: `version` (integer), `command` (string),
  `data` (command-specific payload). `version` starts at 1.
- Within `version` 1, `data` may **gain** fields and enum values but must
  not remove or rename existing fields, change a field's JSON type, or
  change timestamp formats (always raw ISO-8601 UTC strings).
- New commands are new `command` values; they do not change existing ones.
- `--plain` output is documented for scripting but is *not* covered by this
  promise — it is a convenience format, and `--json` is the stable machine
  interface.
- A breaking change bumps `version` (and is announced in the changelog);
  consumers must check `version` before trusting `data`.
- MCP tool results are covered by the same spirit: read tools keep their
  result shapes additive-only; the write tools behind `--allow-writes` are
  explicitly opt-in and may evolve faster.

## Consequences

- Feature work can keep enriching payloads (new columns surface as new
  keys) without a version bump.
- Any PR that removes/renames a `--json` field must either bump
  `SCHEMA_VERSION` or keep the old field — reviewers can check mechanically.
- `docs/STABILITY.md` points consumers here as the machine-interface
  contract.
