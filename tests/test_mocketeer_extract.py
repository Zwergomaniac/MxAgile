#!/usr/bin/env python3
"""Tests for bin/mocketeer-extract.py against the vendored golden mockup and synthetic variants."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "bin/mocketeer-extract.py"
GOLDEN = ROOT / "products/MxMocketeer/skills/mocketeer-mockup-generation/assets/golden-mockup.txt"


def run(*args: str) -> tuple[int, str, str]:
    result = subprocess.run([sys.executable, "-I", str(TOOL), *args], capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def mockup(contract: dict | None = None, blocks: int = 1, raw: str | None = None, body: str = "") -> str:
    spec = raw if raw is not None else json.dumps(contract)
    script = f'<script type="application/json" id="mocketeer-spec">{spec}</script>'
    return f"<!doctype html><html><head><style>.x{{}}</style></head><body>{body}{script * blocks}</body></html>"


MINIMAL = {
    "schema_version": "1.1",
    "mockup": {"id": "MOCKUP-EXAMPLE", "revision": 1},
    "roles": [{"id": "ROLE-A", "can": [], "cannot": [], "status": "CONFIRMED_BY_STAKEHOLDER"}],
    "requirements": [{"id": "REQ-001", "screen_refs": ["SCREEN-001"], "status": "CONFIRMED_BY_STAKEHOLDER"}],
    "screens": [{"id": "SCREEN-001", "actions": [{"action_id": "ACT-SAVE"}]}],
}


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, text: str) -> str:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_golden_is_clean_and_indexed(self):
        self.assertEqual(run("check", str(GOLDEN))[0], 0)
        code, out, _ = run("index", str(GOLDEN))
        self.assertEqual(code, 0)
        self.assertIn("MOCKUP-SITE-REGISTRY r3", out)
        self.assertIn("## Needs a decision or answer", out)
        for open_item in ("Q-001", "Q-002", "ASSUM-001"):
            self.assertIn(open_item, out)
        self.assertIn("REFINEMENT_REQUIRED", out)

    def test_get_returns_element_and_back_references(self):
        code, out, _ = run("get", str(GOLDEN), "REQ-001")
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(result["found"][0]["element"]["goal"], "View and filter the site list")
        self.assertTrue(result["referenced_by"])
        self.assertEqual(run("get", str(GOLDEN), "REQ-999")[0], 1)

    def test_anchors_report_actions_without_visible_element(self):
        code, out, _ = run("anchors", str(GOLDEN))
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(result["anchor_values_not_in_contract"], [])
        self.assertIn("ACT-SITE-EDIT", result["contract_actions_without_anchor"])

    def test_unreadable_inputs_exit_2(self):
        cases = {"none.html": "<html><body>no contract</body></html>",
                 "two.html": mockup(MINIMAL, blocks=2),
                 "bad.html": mockup(raw="{not json"),
                 "list.html": mockup(raw="[]")}
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(run("check", self.write(name, text))[0], 2)

    def test_structural_findings(self):
        contract = json.loads(json.dumps(MINIMAL))
        contract["schema_version"] = "9"
        del contract["roles"]
        contract["requirements"][0]["decision_refs"] = ["DEC-404"]
        contract["requirements"].append({"id": "REQ-001", "status": "MAYBE"})
        code, out, _ = run("check", self.write("f.html", mockup(contract)), "--json")
        codes = {f["code"] for f in json.loads(out)["findings"]}
        self.assertEqual(code, 1)
        self.assertEqual(codes, {"UNSUPPORTED_SCHEMA_VERSION", "INCOMPLETE_CONTRACT", "DANGLING_REF", "DUPLICATE_ID", "UNKNOWN_STATUS"})

    def test_extract_is_immutable_per_revision(self):
        source = self.write("m.txt", mockup(MINIMAL))
        out = self.dir / "store"
        self.assertEqual(run("extract", source, "--out", str(out))[0], 0)
        stored = out / "MOCKUP-EXAMPLE" / "r1"
        for name in ("source.txt", "contract.json", "index.md", "manifest.json"):
            self.assertTrue((stored / name).is_file(), name)
        self.assertEqual((stored / "source.txt").read_text(encoding="utf-8"), mockup(MINIMAL))
        self.assertEqual(run("extract", source, "--out", str(out))[0], 0)  # same bytes: unchanged
        changed = json.loads(json.dumps(MINIMAL))
        changed["requirements"][0]["goal"] = "changed without a new revision"
        code, _, err = run("extract", self.write("m2.txt", mockup(changed)), "--out", str(out))
        self.assertEqual(code, 3)
        self.assertIn("immutable", err)
        self.assertEqual((stored / "source.txt").read_text(encoding="utf-8"), mockup(MINIMAL))

    def test_screen_cut_is_a_standalone_wireframe(self):
        target = self.dir / "wireframes" / "Site_Overview.html"
        self.assertEqual(run("screen", str(GOLDEN), "SCREEN-001", "--out", str(target))[0], 0)
        page = target.read_text(encoding="utf-8")
        self.assertIn('data-mx-screen="SCREEN-001"', page)
        self.assertIn("<style", page)
        self.assertNotIn("mocketeer-spec", page)
        self.assertEqual(run("screen", str(GOLDEN), "SCREEN-404", "--out", str(self.dir / "x.html"))[0], 1)
        target.write_text("edited by hand", encoding="utf-8")
        self.assertEqual(run("screen", str(GOLDEN), "SCREEN-001", "--out", str(target))[0], 3)

    def test_nested_screen_elements_are_cut_whole(self):
        body = '<section data-mx-screen="SCREEN-001"><section><p>inner</p></section><p>tail</p></section><p>after</p>'
        source = self.write("n.html", mockup(MINIMAL, body=body))
        target = self.dir / "n-out.html"
        self.assertEqual(run("screen", source, "SCREEN-001", "--out", str(target))[0], 0)
        page = target.read_text(encoding="utf-8")
        self.assertIn("<p>tail</p></section>", page)
        self.assertNotIn("after", page)


if __name__ == "__main__":
    unittest.main()
