import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk  # noqa: E402
from deskring.ui.compat import icon_theme, old_style  # noqa: E402


class OldStyleTest(unittest.TestCase):
    def test_colors(self):
        css = (":root { --a-b: #111; }\n@media (prefers-color-scheme: dark) {\n"
               "  :root { --a-b: #222; }\n}\n.x { color: color-mix(in srgb, var(--a-b) 16%,\n"
               "  transparent); background: color-mix(in srgb, currentColor 80%, white); }")
        light, dark = old_style(css, False), old_style(css, True)
        self.assertIn("@define-color a_b #111;", light)
        self.assertNotIn("#222", light)
        self.assertGreater(dark.index("#222"), dark.index("#111"))  # the last one counts
        self.assertIn("color: alpha(@a_b, 0.16)", light)
        self.assertIn("background: mix(white, currentColor, 0.8)", light)

    def test_the_whole_stylesheet(self):
        with open(os.path.join(ROOT, "data", "style.css")) as f:
            text = f.read()
        for dark in (False, True):
            css = old_style(text, dark)
            self.assertIsNone(re.search(r"var\(|color-mix|@media|:root", css))
            errors = []
            provider = Gtk.CssProvider()
            provider.connect("parsing-error", lambda _p, _s, e: errors.append(e.message))
            provider.load_from_string(css)
            self.assertEqual(errors, [])


class IconThemeTest(unittest.TestCase):
    def test_only_complete_themes_stay(self):
        for name in ("Adwaita", "Yaru", "Yaru-dark"):
            self.assertEqual(icon_theme(name), name)
        for name in ("breeze", "hicolor", "", None):
            self.assertEqual(icon_theme(name), "Adwaita")


if __name__ == "__main__":
    unittest.main()
