#!/usr/bin/env python3
"""Tests for bin/start-concord-mcp.py: binds to this project only and never exposes the token."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "bin/start-concord-mcp.py"
TOKEN = "s3cr3t-bridge-value"


def run(*args, cwd=None) -> tuple[int, str, str]:
    result = subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], capture_output=True, text=True, cwd=cwd)
    return result.returncode, result.stdout, result.stderr


class ConcordLauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "app"
        self.project.mkdir()
        self.fake = Path(self.tmp.name) / "fake_server.py"
        self.fake.write_text("import os\nprint('root=' + os.environ['CONCORD_PROJECT_ROOT'])\n"
                             "print('token-set=' + str(bool(os.environ.get('CONCORD_BRIDGE_TOKEN'))))\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, root: Path | str, token: str = TOKEN) -> Path:
        path = self.project / ".mcp.json"
        path.write_text(json.dumps({"mcpServers": {"concord-v2-mcp": {
            "command": sys.executable, "args": ["-I", str(self.fake)],
            "env": {"CONCORD_PROJECT_ROOT": str(root), "CONCORD_BRIDGE_TOKEN": token, "CONCORD_SP_VERSION": "11.0.0"}}}}),
            encoding="utf-8")
        return path

    def test_starts_the_server_with_its_env_for_this_project(self):
        self.config(self.project)
        code, out, err = run("--project", self.project)
        self.assertEqual(code, 0, err)
        self.assertIn(f"root={self.project}", out)
        self.assertIn("token-set=True", out)

    def test_check_never_prints_the_token(self):
        self.config(self.project)
        code, out, err = run("--project", self.project, "--check")
        self.assertEqual(code, 0, err)
        self.assertNotIn(TOKEN, out + err)
        self.assertIn("CONCORD_BRIDGE_TOKEN = <set>", err)
        self.assertIn("not yet proven healthy", err)

    def test_refuses_a_config_bound_to_another_project(self):
        self.config(Path(self.tmp.name) / "other")
        code, out, err = run("--project", self.project)
        self.assertEqual(code, 1)
        self.assertIn("refusing to bind elsewhere", err)
        self.assertNotIn("root=", out)

    def test_refuses_a_missing_root_or_config(self):
        code, _, err = run("--project", self.project)
        self.assertEqual(code, 1)
        self.assertIn("mcp.json.example", err)
        self.config("")
        self.assertEqual(run("--project", self.project)[0], 1)

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_refuses_a_tracked_config_that_holds_a_token(self):
        self.config(self.project)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True, env=env)
        subprocess.run(["git", "add", ".mcp.json"], cwd=self.project, check=True, env=env)
        code, _, err = run("--project", self.project)
        self.assertEqual(code, 1)
        self.assertIn("rotate the token", err)
        self.assertNotIn(TOKEN, err)
        self.config(self.project, token="<set locally only>")
        self.assertEqual(run("--project", self.project, "--check")[0], 0)


if __name__ == "__main__":
    unittest.main()
