#!/usr/bin/env python3
"""WCAG AA checks for the Carolina / navy / silver palette."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def channel(value):
    value = value / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def luminance(hex_color):
    hex_color = hex_color.lstrip("#")
    red, green, blue = (int(hex_color[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def contrast(foreground, background):
    lighter = max(luminance(foreground), luminance(background))
    darker = min(luminance(foreground), luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


class ContrastTests(unittest.TestCase):
    def setUp(self):
        template = (ROOT / "template.html").read_text()
        block = template.split(":root{", 1)[1].split("}", 1)[0]
        self.color = dict(re.findall(r"--([a-z0-9-]+):(#[0-9A-Fa-f]{6})", block))
        self.template = template

    def test_palette_hexes(self):
        self.assertEqual(self.color["navy"], "#13294B")
        self.assertEqual(self.color["carolina"], "#4B9CD3")
        self.assertEqual(self.color["silver"], "#C0C5CC")
        self.assertEqual(self.color["paper"], "#EEF1F4")
        self.assertEqual(self.color["carolina-ink"], "#316B9C")

    def test_text_on_navy_and_carolina_fills(self):
        self.assertGreaterEqual(contrast("#FFFFFF", self.color["navy"]), 4.5)
        self.assertGreaterEqual(contrast(self.color["carolina"], self.color["navy"]), 4.5)
        self.assertGreaterEqual(contrast(self.color["silver"], self.color["navy"]), 4.5)
        # Selected chips are Carolina fills with navy text, not white.
        self.assertGreaterEqual(contrast(self.color["navy"], self.color["carolina"]), 4.5)
        self.assertLess(contrast("#FFFFFF", self.color["carolina"]), 4.5)
        self.assertIn("chip[aria-pressed=true]{background:var(--carolina);color:var(--navy)", self.template)

    def test_small_text_on_the_silver_page(self):
        # Official Carolina blue is below 4.5:1 on the page, so results and tags use carolina-ink.
        self.assertLess(contrast(self.color["carolina"], self.color["paper"]), 4.5)
        for background in (self.color["paper"], "#FFFFFF", self.color["void"]):
            self.assertGreaterEqual(
                contrast(self.color["carolina-ink"], background),
                4.5,
                "%s on %s" % (self.color["carolina-ink"], background),
            )
        for background in (self.color["paper"], "#FFFFFF", self.color["hover"], self.color["void"]):
            self.assertGreaterEqual(contrast(self.color["muted"], background), 4.5, "muted on " + background)
            self.assertGreaterEqual(contrast(self.color["navy"], background), 4.5, "navy on " + background)
            self.assertGreaterEqual(contrast(self.color["loss"], background), 4.5, "loss on " + background)
        self.assertIn(".res.W{color:var(--carolina-ink)}", self.template)
        self.assertIn(".tag.T{color:var(--carolina-ink)}", self.template)

    def test_focus_and_old_palette(self):
        self.assertGreaterEqual(contrast(self.color["carolina-ink"], self.color["paper"]), 3)
        self.assertGreaterEqual(contrast(self.color["carolina-ink"], "#FFFFFF"), 3)
        for old in ("#143328", "#d95d16", "#ef6f24", "#c9921a", "#0d211a", "#f7f3eb"):
            self.assertNotIn(old, self.template.lower())


if __name__ == "__main__":
    unittest.main()
