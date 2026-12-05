"""WCAG contrast maths over ``#RRGGBB`` colours (pure functions, no UI imports)."""


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"expected #RRGGBB, got {value!r}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(value: str) -> float:
    """WCAG 2.x relative luminance of an ``#RRGGBB`` colour."""
    r, g, b = hex_to_rgb(value)
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio between two ``#RRGGBB`` colours (1.0-21.0)."""
    hi = max(relative_luminance(foreground), relative_luminance(background))
    lo = min(relative_luminance(foreground), relative_luminance(background))
    return (hi + 0.05) / (lo + 0.05)
