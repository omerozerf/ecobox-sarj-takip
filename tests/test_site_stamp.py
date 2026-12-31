"""Every file the page loads carries the release's version in its address.

GitHub Pages lets a browser keep each file for ten minutes on its own, so right after a release
a recent visitor could get the new HTML with the old CSS and scripts. The tests run over a copy
of the real `site/`, so a new way of referring to a file fails here instead of on the page.
"""

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from ecobox import cli, site_stamp

SITE = Path(__file__).resolve().parent.parent / "site"
VERSION = "abc123"
# Anything quoted that names a local script or stylesheet, however it is referred to.
LOCAL_FILE = re.compile(r"""["'`](?:\./)?([\w-]+\.(?:js|css)\b)([^"'`]*)["'`]""")


class SiteStampTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"
        shutil.copytree(SITE, self.out)

    def references(self) -> list[tuple[str, str, str]]:
        return [(path.name, *match) for path in sorted(self.out.iterdir())
                if path.suffix in (".html", ".js")
                for match in LOCAL_FILE.findall(path.read_text())]

    def test_every_local_script_and_stylesheet_reference_is_versioned(self):
        before = self.references()
        self.assertIn(("index.html", "styles.css", ""), before)
        self.assertIn(("app.js", "charge-view.js", ""), before)
        site_stamp.stamp(self.out, VERSION)
        after = self.references()
        self.assertEqual(after, [(f, name, f"?v={VERSION}") for f, name, _ in before])
        for _, name, _ in after:
            self.assertTrue((self.out / name).is_file(), name)

    def test_nothing_else_changes(self):
        before = {p.name: p.read_text() for p in self.out.iterdir()}
        site_stamp.stamp(self.out, VERSION)
        for path in self.out.iterdir():
            self.assertEqual(path.read_text().replace(f"?v={VERSION}", ""), before[path.name])

    def test_the_command_stamps_the_directory(self):
        self.assertEqual(cli.main(["stamp-site", "--dir", str(self.out), "--version", VERSION]), 0)
        self.assertIn(f'href="styles.css?v={VERSION}"', (self.out / "index.html").read_text())


if __name__ == "__main__":
    unittest.main()
