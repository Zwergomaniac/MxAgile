#!/usr/bin/env python3
"""bin/vendor-into-brain.py against a copy of the synthetic example brain."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/vendor-into-brain.py"


class VendorIntoBrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = Path(self.tmp.name) / "brain"
        shutil.copytree(ROOT / "examples/company-brain", self.brain)

    def tearDown(self):
        self.tmp.cleanup()

    def vendor(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.brain), *extra], capture_output=True, text=True)

    def test_vendors_committed_files_and_routes_them_inside_the_brain(self):
        result = self.vendor()
        self.assertEqual(result.returncode, 0, result.stderr)
        ext = self.brain / "ext/mxagile"
        self.assertTrue((ext / "VERSION").read_text().startswith("commit "))
        self.assertFalse((ext / "tests").exists())
        self.assertFalse((ext / "examples").exists())
        routing = (self.brain / "ROUTING.md").read_text(encoding="utf-8")
        own_row = routing.index("skills/house-mockup-storage.md")
        block = routing.index("<!-- MXAGILE-EXT:BEGIN -->")
        self.assertLess(own_row, block, "company rows must stay above the extension block")
        targets = [line.split("`")[-2] for line in routing[block:].splitlines() if line.startswith("|") and "`" in line]
        self.assertTrue(targets)
        for target in targets:
            self.assertTrue(target.startswith("ext/mxagile/"), target)
            self.assertNotIn("..", target)
            self.assertTrue((self.brain / target).is_file(), target)

    def test_revendoring_replaces_block_and_folder(self):
        self.assertEqual(self.vendor().returncode, 0)
        stray = self.brain / "ext/mxagile/stray.txt"
        stray.write_text("left over", encoding="utf-8")
        self.assertEqual(self.vendor().returncode, 0)
        self.assertFalse(stray.exists())
        routing = (self.brain / "ROUTING.md").read_text(encoding="utf-8")
        self.assertEqual(routing.count("<!-- MXAGILE-EXT:BEGIN -->"), 1)
        self.assertEqual(routing.count("<!-- MXAGILE-EXT:END -->"), 1)

    def test_refuses_a_folder_that_is_not_a_brain(self):
        (self.brain / "README.md").unlink()
        result = self.vendor()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.brain / "ext").exists())


if __name__ == "__main__":
    unittest.main()
