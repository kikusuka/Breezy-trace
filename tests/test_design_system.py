"""Glyph sets, NO_COLOR/TERM=dumb theme resolution and reduced motion."""

import pytest

from breezy_trace.ui import theme
from breezy_trace.ui.theme import glyphs


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for var in ("BREEZY_TRACE_GLYPHS", "NO_COLOR", "TERM", "WT_SESSION"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


@pytest.mark.parametrize("mode", ["full", "basic", "ascii"])
def test_every_glyph_has_all_three_fallbacks(mode: str, clean_env) -> None:
    clean_env.setenv("BREEZY_TRACE_GLYPHS", mode)
    for name, variants in glyphs.GLYPHS.items():
        assert set(variants) == {"full", "basic", "ascii"}, name
        assert variants[mode], name
        result = glyphs.glyph(name)
        assert result == variants[mode]


def test_ascii_mode_has_no_box_drawing(clean_env) -> None:
    clean_env.setenv("BREEZY_TRACE_GLYPHS", "ascii")
    for name, variants in glyphs.GLYPHS.items():
        assert all(ord(ch) < 128 for ch in variants["ascii"]), name


def test_dumb_term_selects_ascii(clean_env) -> None:
    clean_env.setenv("TERM", "dumb")
    assert glyphs.glyph_mode() == "ascii"


def test_no_color_forces_mono(clean_env) -> None:
    clean_env.setenv("NO_COLOR", "1")
    assert theme.apply_theme("midnight") == "mono"
    assert theme.current_theme() == "mono"
    theme.apply_theme(theme.DEFAULT_THEME)


def test_dumb_term_forces_mono(clean_env) -> None:
    clean_env.setenv("TERM", "dumb")
    assert theme.apply_theme("sky") == "mono"
    theme.apply_theme(theme.DEFAULT_THEME)


def test_unknown_theme_falls_back(clean_env) -> None:
    assert theme.apply_theme("nope") == theme.DEFAULT_THEME


def test_reduce_motion_env(clean_env) -> None:
    assert not theme.reduce_motion()
    clean_env.setenv("BREEZY_TRACE_REDUCE_MOTION", "1")
    assert theme.reduce_motion()


def test_fit_pads_and_truncates_by_cell_width() -> None:
    from breezy_trace.ui.text import fit

    assert fit("abc", 6) == "abc   "
    assert fit("abcdef", 5) == "abcd…"
    assert fit("", 4) == "    "
    assert fit("x" * 10, 0) == ""
    # Wide characters count as two cells.
    assert fit("", 2) == "  "
    assert fit("a", 3) == "a  "
    assert fit("ab", 3) == "ab "
    assert fit("abcd", 3) == "ab…"
    assert fit("abc", 2) == "a…"
    assert fit("ab", 3) == "ab "
    # A two-cell character is not split when truncating.
    assert fit("a", 2) == "a "
    wide = "a" + chr(0x754C)  # , two cells
    assert fit(wide + "b", 3) == "a… "
