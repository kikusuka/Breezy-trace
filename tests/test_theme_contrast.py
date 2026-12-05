"""WCAG contrast assertions over every theme and colour role."""

import pytest

from breezy_trace.ui import theme
from breezy_trace.ui.theme.color import contrast_ratio

# Normal text needs 4.5:1; ``faint`` is decoration-only so 3:1 is enough
# (docs/DESIGN-SYSTEM.md section on accessibility).
MIN_RATIO = 4.5
MIN_FAINT = 3.0
MIN_BORDER = 3.0


@pytest.mark.parametrize("name", sorted(theme.THEMES))
def test_text_roles_meet_contrast_on_every_background(name: str) -> None:
    palette = theme.THEMES[name]["palette"]
    failures = []
    for role in theme.TEXT_ROLES:
        minimum = MIN_FAINT if role == "faint" else MIN_RATIO
        for background in theme.BACKGROUNDS:
            ratio = contrast_ratio(palette[role], palette[background])
            if ratio < minimum:
                failures.append(f"{role} on {background}: {ratio:.2f} < {minimum}")
    assert not failures, f"{name} contrast failures:\n" + "\n".join(failures)


@pytest.mark.parametrize("name", sorted(theme.THEMES))
def test_borders_meet_contrast(name: str) -> None:
    palette = theme.THEMES[name]["palette"]
    for role in ("border", "border-focus"):
        for background in theme.BACKGROUNDS:
            ratio = contrast_ratio(palette[role], palette[background])
            assert ratio >= MIN_BORDER, f"{name} {role} on {background}: {ratio:.2f}"


def test_mono_theme_is_achromatic() -> None:
    palette = theme.THEMES["mono"]["palette"]
    for role, value in palette.items():
        r, g, b = (int(value[i : i + 2], 16) for i in (1, 3, 5))
        assert r == g == b, f"mono role {role} is not grey: {value}"
