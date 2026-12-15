"""The static build (GitHub Pages site and single offline file) must be complete and self-contained."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StaticBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "build_static.py"), "--out", cls.out],
                       check=True, capture_output=True)

    def read(self, *p):
        with open(os.path.join(self.out, *p), encoding="utf-8") as f:
            return f.read()

    def test_site_files(self):
        for n in ("states", "stations", "trains", "shapes"):
            self.assertIsInstance(json.loads(self.read("data", n + ".json")), list, n)
        self.assertIn('window.RAIL_DATA="data/"', self.read("index.html"))
        for n in ("states", "stations", "trains", "shapes"):  # loaded by <script src>, so index.html also works from file://
            self.assertTrue(self.read("data", n + ".js").startswith("(window.RAIL_INLINE=window.RAIL_INLINE||{})." + n + "="), n)
        self.assertTrue(os.path.exists(os.path.join(self.out, "fonts", "Figtree-Variable.woff2")))
        self.assertTrue(os.path.exists(os.path.join(self.out, ".nojekyll")))

    def test_single_file_is_self_contained(self):
        html = self.read("hello-irctc-railways.html")
        self.assertIn("window.RAIL_INLINE=", html)
        self.assertNotIn("url(fonts/", html)
        self.assertNotIn("/*RAIL_CONFIG*/", html)
        # no remote scripts, styles or fonts are loaded; only plain links to other sites
        self.assertEqual(re.findall(r'<(?:script|link|img)[^>]+(?:src|href)=["\']https?://', html), [])
        self.assertNotIn("</script>", html.split("window.RAIL_INLINE=", 1)[1].split("</script>", 1)[0])


if __name__ == "__main__":
    unittest.main()
