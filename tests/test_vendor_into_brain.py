#!/usr/bin/env python3
"""bin/vendor-into-brain.py against a copy of the synthetic example brain."""
from __future__ import annotations

import os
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
        self.toolkit = Path(self.tmp.name) / "toolkit"
        for marker in ("init-company-brain.sh", "wire-company-brain.sh", "init-project.sh"):
            (self.toolkit / "bin").mkdir(parents=True, exist_ok=True)
            (self.toolkit / "bin" / marker).write_text("#!/bin/sh\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def vendor(self, *extra: str, toolkit: bool = True) -> subprocess.CompletedProcess:
        args = ["--toolkit", str(self.toolkit)] if toolkit else []
        env = {k: v for k, v in os.environ.items() if k != "MXTK_TOOLKIT_ROOT"}
        return subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.brain), *args, *extra],
                              capture_output=True, text=True, env=env)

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
        self.assertIn("init-company-brain.sh", result.stderr)
        self.assertFalse((self.brain / "ext").exists())

    def test_refuses_without_a_toolkit(self):
        result = self.vendor(toolkit=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("mxcli-project-toolkit", result.stderr)
        self.assertFalse((self.brain / "ext").exists())
        shutil.rmtree(self.toolkit / "bin")
        self.assertEqual(self.vendor().returncode, 1, "a folder without the toolkit's scripts is not a toolkit")

    def test_finds_the_toolkit_named_in_the_brain_readme(self):
        readme = self.brain / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8")
                          + f"\nToolkit root on this machine: `{self.toolkit}`\n", encoding="utf-8")
        result = self.vendor(toolkit=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_home_relative_toolkit_path_in_the_readme_is_expanded(self):
        readme = self.brain / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8")
                          + "\nToolkit root on this machine: `~/toolkit`\n", encoding="utf-8")
        env_home = {"HOME": self.tmp.name}
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.brain)], capture_output=True, text=True,
                                env={**{k: v for k, v in os.environ.items() if k != "MXTK_TOOLKIT_ROOT"}, **env_home})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_checks_the_project_is_set_up_and_reports_its_wiring(self):
        project = Path(self.tmp.name) / "app"
        project.mkdir()
        result = self.vendor("--project", str(project))
        self.assertEqual(result.returncode, 1)
        self.assertIn("init-project.sh", result.stderr)
        self.assertFalse((self.brain / "ext").exists())
        (project / "CLAUDE.local.md").write_text("# local\n", encoding="utf-8")
        result = self.vendor("--project", str(project))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("wire-company-brain.sh", result.stdout)
        (project / "CLAUDE.local.md").write_text(
            f"<!-- COMPANY-BRAIN:BEGIN -->\nA company brain is wired at `{self.brain.resolve()}`\n<!-- COMPANY-BRAIN:END -->\n",
            encoding="utf-8")
        self.assertIn("is wired to this brain", self.vendor("--project", str(project)).stdout)


if __name__ == "__main__":
    unittest.main()
