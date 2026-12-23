"""Colours that can be read, and pages that use only styles and icons that exist."""
import re
from pathlib import Path

import pytest

from shopper import icons, theme

SRC = Path(theme.__file__).parent


def contrast(a: str, b: str) -> float:
    def light(h):
        c = [int(h[k:k + 2], 16) / 255 for k in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    x, y = sorted((light(a), light(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


@pytest.mark.parametrize("c", [theme.LIGHT, theme.DARK], ids=["light", "dark"])
def test_contrast(c):
    text = [("ink", "page"), ("ink", "card"), ("ink", "field"), ("ink", "soft"), ("ink", "danger-bg"), ("muted", "page"), ("muted", "card"),
            ("muted", "field"), ("muted", "soft"), ("primary", "card"), ("primary", "page"), ("primary", "soft"), ("on-primary", "primary"),
            ("on-primary", "primary-hover"), ("danger", "card"), ("danger", "danger-bg"), ("on-label", "label"), ("on-band", "band"),
            ("band-muted", "band")]
    shapes = [("edge", "card"), ("edge", "field"), ("focus", "card"), ("focus", "page"), ("focus", "soft"), ("label", "band"), ("primary", "card")]
    low = [(a, b, round(contrast(c[a], c[b]), 2)) for a, b in text if contrast(c[a], c[b]) < 4.5]
    low += [(a, b, round(contrast(c[a], c[b]), 2)) for a, b in shapes if contrast(c[a], c[b]) < 3]
    assert not low


def test_shop_marks_can_be_read():
    for name in ("noon", "noon_minutes", "amazon_eg", "amazon_now", "talabat:spinneys", "seoudi", "metro", "instashop:x", "rabbit", "breadfast"):
        style = icons.shop_mark(name, name.title())
        found = re.findall(r"#[0-9A-Fa-f]{6}", style)
        assert len(found) >= 1
        back, fore = found[0], (found[1] if len(found) > 1 else "#FFFFFF")
        assert contrast(back, fore) >= 4.5, (name, back, fore)


def test_every_icon_exists():
    code = "\n".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.py"))
    used = set(re.findall(r"""\bicon\(["']([a-z0-9-]+)["']""", code)) | {n for n, _ in icons.ITEM_ICONS}
    assert len(used) > 40 and not {n for n in used if n not in icons.PATHS}
