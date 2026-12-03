# M0 audit of 0.3.0rc1

## Evidence and scope

Audited revision `1a033c2` with a fresh temporary environment and `BREEZY_TRACE_DATA_DIR=C:\Temp\breezy-trace-m0-audit-data-20261203`. The temporary registration read the checkout only; it did not use real Trace data. SVG captures: `docs/audit/m0-lobby-120x40.svg` and `docs/audit/m0-resume-120x40.svg`.

## Design and usability findings

| # | Severity | Finding | Proposed fix |
|---|---|---|---|
| 1 | High | The lobby is a project table, not a clear “where you left off” entry point. | M7 lobby v2. |
| 2 | High | Resume combines status, activity, and actions without a prioritized next step. | M6 Resume v2, then M19 rules. |
| 3 | High | The current seven project tabs do not match the six target mental-model screens. | M4 split, M6–M8 navigation migration. |
| 4 | High | `app.py` owns layout, state, rendering, actions, and data calls, blocking safe screen work. | M4 layered split and view models. |
| 5 | Medium | Help text and bindings are maintained separately, so documentation can drift from behavior. | M8 generated keymap/help/footer/palette. |
| 6 | Medium | The footer can expose globally valid keys instead of only contextual choices. | M8 contextual keymap. |
| 7 | Medium | Current views use dense text blocks rather than named, reusable components. | M5 components and snapshots. |
| 8 | Medium | Empty-state prompts vary by view and do not always present a single best next action. | M1 copy and M5 EmptyState. |
| 9 | Medium | Settings is project-shaped rather than a discoverable global preference surface. | M11 Settings v2. |
| 10 | Medium | Journal separates notes/tasks/decisions from the chronological story a returning developer needs. | M3 events, M6 timeline preview, M14–M16. |
| 11 | Medium | Search is not the first-class, filterable cross-memory experience promised by the product. | M17 search v2. |
| 12 | Medium | Metrics and Code surfaces risk decorative statistics without reliability explanations. | M6/7 information hierarchy and M29 labels. |
| 13 | Low | The animated intro has more visual emphasis than the immediate resume task. | M5 reduced motion and M10 tour review. |
| 14 | Low | Theme names describe palette provenance rather than user outcomes. | M1 copy and M5 theme picker. |
| 15 | Low | Current screenshots cover only a 120-column baseline, not responsive breakpoints. | M5 snapshot matrix. |
| 16 | High | The light `sky` theme’s semantic statuses are hard to distinguish from its bright background. | M5 token redesign and contrast tests. |
| 17 | High | There is no high-contrast or mono theme. | M5 themes. |
| 18 | High | There is no ASCII glyph mode and no explicit `NO_COLOR` behavior. | M5 glyph/theme policy. |
| 19 | High | User text alignment still relies on character length in places, which breaks CJK/emoji layouts. | M5 `fit()` using display width. |
| 20 | High | No explicit minimum 60×20 guard exists in the baseline. | M5 responsive guard. |
| 21 | Medium | Current Git state uses symbols (`±`, arrows, check) but clean/unknown states can be symbol-only. | M5 StatusGlyph with words. |
| 22 | Medium | Modal focus restoration and complete Tab order lack documented Pilot coverage. | M5 components and M8 navigation tests. |
| 23 | Medium | Reduced-motion preference does not cover the intro explicitly. | M5 motion setting/environment controls. |
| 24 | Medium | Plain screen-reader linear mode and versioned JSON read schema are absent. | M9. |

## Contrast matrix (current palette)

Ratios are foreground/background. Normal text needs 4.5:1; UI/bold needs 3:1. `PASS*` means suitable only for the lower 3:1 threshold.

| Role on background | Sky | Midnight |
|---|---:|---:|
| text/bg | 5.87 PASS | 16.21 PASS |
| muted/bg | 3.95 FAIL | 8.57 PASS |
| faint/bg | 2.31 FAIL | 4.92 PASS |
| primary/bg | 2.59 FAIL | 6.18 PASS |
| ice/bg | 3.59 PASS* | 10.80 PASS |
| clean/bg | 2.09 FAIL | 10.50 PASS |
| dirty/bg | 2.27 FAIL | 10.57 PASS |
| danger/bg | 2.42 FAIL | 6.77 PASS |
| ahead/bg | 2.59 FAIL | 6.18 PASS |
| decision/bg | 2.85 FAIL | 8.09 PASS |

The `sky` semantic/status roles fail even the 3:1 UI threshold. M5 must alter these tokens and add an automated pair matrix; M0 intentionally makes no runtime colour change.

## Keyboard map gaps

Observed bindings include numbers for tabs, `?`/F1 help, Escape, `q`, and per-view actions. The source also contains modal Escape bindings. The gaps are a single declarative keymap, generated Help/footer/palette, documented Tab/Shift+Tab traversal, a strict contextual footer, and explicit ASCII/no-colour/plain-mode support. M8 owns the keymap; M5/M9 own rendering modes.
