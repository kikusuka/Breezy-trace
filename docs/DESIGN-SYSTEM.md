# Design system

## Identity and layout

Calm, breezy, precise. The trace line connects events and underlines headings. Layout uses a one-cell rhythm: one cell panel padding, one blank line between sections, and two cells between columns. Support 60×20 and show only a calm resize message below it. Use one column at 60–99 columns, two at 100–139, and three zones at 140+.

## Tokens

The eventual single code source is `breezy_trace/ui/theme/`. Roles are `bg`, `surface`, `raised`, `border`, `border-focus`, `text`, `muted`, `faint`, `primary`, `accent`, `ice`, `clean`, `dirty`, `danger`, `ahead`, `decision`, `agent`, and `warning`. No UI code may hard-code a colour or glyph outside that package.

Themes: `sky` (default), `midnight`, `contrast`, and `mono`. `mono` applies when `NO_COLOR` is set or the terminal has no colour. Glyphs have named `full`, `basic`, and ASCII fallbacks. User text is sized using display cells, never Python string length.

## Component contract

`Panel`, `SectionHeading`, `KeyValueRow`, `ProjectRow`, `StatusGlyph`, `Sparkline`, `Heatmap`, `TimelineItem`, `Badge`, `Toast`, `Dialog`, `EmptyState`, `Footer`, `PaletteEntry`, and `ProgressLine` each receive a module, props/states docstring, Pilot test, and snapshot. Every component supports default, focus, selected, disabled, loading, empty, and error states where applicable.

## Interaction

The keyboard is complete; mouse use is optional. Visible focus is mandatory. Tab/Shift+Tab move focus; arrows and optional vim keys navigate. `Esc` backs out, `?` opens help, `/` searches, and Ctrl+P or `:` opens the palette. Help, footer, and palette derive from one keymap.
