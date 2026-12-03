# Accessibility

## Required behavior

- Every normal text/background pair is at least 4.5:1; bold/large text and UI borders are at least 3:1. Faint text is redundant decoration only.
- State uses a word or position cue alongside a glyph and colour.
- All actions are keyboard reachable; dialogs restore focus; no keyboard trap exists.
- Reduced motion, no-colour, ASCII glyphs, plain linear output, terminal resize resilience, and display-width-safe CJK/emoji handling are required.
- Copy targets approximately grade 8 and explains terms that need explanation.

## Manual audit checklist

For each changed screen: test at 60×20, 100 columns, and 140 columns; use Tab, Shift+Tab, arrows, Enter, Escape, and screen-reader/ASCII/no-colour modes; resize mid-operation; inspect focus visibility; confirm state is understandable without colour; and save the relevant SVG snapshots.

## M0 automated baseline

The M0 audit calculated sRGB WCAG contrast ratios from the current `theme.py` palette. The automated contrast matrix and all required themes will be introduced in M5.
