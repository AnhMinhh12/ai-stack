"""Local Office palettes. No shared mutable style state between requests."""
from pathlib import Path

LOGO = Path(__file__).with_name("htmp-logo.png")
THEMES = {
    "executive": ("102438", "008687", "EFF6FF"),
    "industrial": ("163332", "A34114", "FFF3E5"),
    "minimal": ("252B3B", "5343AA", "F0EFFB"),
    "htmp": ("102D68", "B91C28", "EDF4FF"),
}


def palette(theme):
    if theme not in THEMES:
        raise ValueError("Mẫu không hợp lệ. Chọn " + ", ".join(THEMES))
    return THEMES[theme]
