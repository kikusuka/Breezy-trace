# Breezy Trace design system

Calm, breezy, precise. The signature motif is **the trace line**: a thin vertical
line with nodes (`│`, `●`, `○`, `◆`) that connects timeline events, draws itself in
the intro, and underlines section headings. The light theme draws from the logo
(aqua to blue); the dark theme from the website (navy, blue accent, teal). One
memorable thing per screen, not many.

## Identity and layout

Layout uses a one-cell rhythm: one cell panel padding, one blank line between
sections, and two cells between columns. Support 60×20 and show only a calm resize
message below it. Use one column at 60–99 columns, two at 100–139, and three zones
at 140+. All alignment uses display cells (`rich.cells.cell_len`), never Python
string length, so CJK, emoji and combining characters never break columns.

## Tokens

The single code source is `src/breezy_trace/ui/theme/` (`__init__.py` palettes and
theme rules, `glyphs.py` the named glyph table, `color.py` WCAG contrast maths). No
UI code may hard-code a colour or glyph outside that package.

Colour roles: `bg`, `surface`, `raised`, `border`, `border-focus`, `text`, `muted`,
`faint`, `primary`, `accent`, `ice`, `clean`, `dirty`, `danger`, `ahead`,
`decision`, `agent`, and `warning`.

- `agent` — distinct hue (teal) for agent-sourced entries.
- `warning` — soft guardrail amber, separate from `dirty` (uncommitted work).
- `accent` — secondary highlight alongside `primary`/`ice`.

Colour carries meaning, never decoration: green clean, amber uncommitted, coral
attention, blue identity/unpushed, violet decisions, teal agents.

### Themes

| Theme      | Description                                              |
|------------|----------------------------------------------------------|
| `midnight` | Dark navy, default — quiet canvas, colour as signal      |
| `sky`      | Pale ice light theme; brand blue lives in borders/accents |
| `abyss`    | Deep abyss: near-black navy, dark-first                  |
| `cobalt`   | Cobalt: vivid saturated blue canvas                      |
| `marina`   | Marina: steel-blue, between midnight and abyss           |
| `pelagic`  | Pelagic: deep-sea teal-blue, the darkest sea theme       |
| `glacier`  | Glacier: ice-blue light theme                            |
| `powder`   | Powder: soft periwinkle light theme                      |
| `lagoon`   | Lagoon: very light seafoam with teal accents             |
| `surf`     | Surf: bright cyan sea, light theme                       |
| `contrast` | High contrast: black/white, yellow focus ring            |
| `mono`     | Achromatic grey; auto-selected by `NO_COLOR`/`TERM=dumb` |

Cycle with `T`/`F2` or `breezy-trace config theme <name>`.

`NO_COLOR` (presence, any value) or `TERM=dumb` forces `mono` regardless of the
configured theme — implemented explicitly in `apply_theme()` after verifying
Textual/Rich do not honour `NO_COLOR` for our CSS variables.

### Palette contrast adjustments (M5)

`tests/test_theme_contrast.py` enforces WCAG AA: every text role ≥ 4.5:1 and every
border ≥ 3:1 against `bg`, `surface` and `raised`; `faint` is decoration-only and
needs ≥ 3:1. Pairs that failed were adjusted and are recorded here:

- `sky`: `muted`, `faint`, `primary`, `accent`, `ice`, `clean`, `dirty`, `danger`,
  `ahead`, `decision`, `agent`, `warning` and `border` darkened toward the navy
  text colour — the mid-blue background left little headroom.
- `midnight`: `primary`/`ahead` lightened (`#4D94FF` → `#5B9DFF`); `border`
  lightened (`#1D4286` → `#6A83B0`).
- `mono`: `border` lightened (`#5A5A5A` → `#676767`).

Post-M5 retune: `midnight` is now the default theme (dark-first matches terminal
conventions; saturated blue canvas caused eye strain). `sky` was rebuilt as a
pale-ice light theme (`#F0F9FF` background) with the Breezy blue moved into
borders (`#0284C7`), focus (`#075985`) and accents, and its semantic roles
retuned to stay ≥ 4.5:1 on the lighter `raised` surface.
- `contrast`: new theme; all pairs pass by construction.

### Glyph sets

`GLYPHS` in `ui/theme/glyphs.py` names every glyph with `full`, `basic` and
`ascii` variants. `BREEZY_TRACE_GLYPHS=full|basic|ascii` selects the set;
`TERM=dumb` selects `ascii`; classic Windows consoles without `WT_SESSION`
default to `basic`.

Named glyphs: `clean`, `dirty`, `ahead`, `behind`, `unknown`, `changed`, `node`,
`node_open`, `line_h`, `line_v`, `decision`, `bullet`, `block` — plus sparkline
levels and spinner frames per set.

`fit(text, width)` in `ui/text.py` truncates with an ellipsis and pads by display
cell width; f-string padding on user text is not allowed.

### Motion

The intro and trace-line draw are the only animation. Disabled by `--no-intro`,
`BREEZY_TRACE_NO_INTRO`, `BREEZY_TRACE_REDUCE_MOTION=1`, or
`breezy-trace config motion off`.

## Component contract

`Panel`, `SectionHeading`, `KeyValueRow`, `ProjectRow`, `StatusGlyph`, `Sparkline`,
`Heatmap`, `TimelineItem`, `Badge`, `Toast`, `Dialog`, `EmptyState`, `Footer`,
`PaletteEntry`, and `ProgressLine` each receive a module, props/states docstring,
Pilot test, and snapshot. Every component supports default, focus, selected,
disabled, loading, empty, and error states where applicable.

## Interaction

The keyboard is complete; mouse use is optional. Visible focus is mandatory.
Tab/Shift+Tab move focus; arrows and optional vim keys navigate. `Esc` backs out,
`?` opens help, `/` searches, and Ctrl+P or `:` opens the palette. Help, footer, and
palette derive from one keymap.

## Accessibility

- Contrast: enforced by `tests/test_theme_contrast.py` over all themes/roles.
- Never colour alone: every state has a glyph AND a word or position cue
  (`± changed`, `↑ unpushed`, `↓ behind`, `✓ clean`).
- Keyboard: every action reachable; no keyboard traps; dialogs return focus.
- Reduced motion and no-colour modes as above; `--plain` linear text mode is
  specified for read commands.
- Plain language: reading level around grade 8; no jargon without a gloss.
- Terminal resize never crashes and never loses state.
- Manual checklist: `docs/ACCESSIBILITY.md`; re-audit each quarter.
