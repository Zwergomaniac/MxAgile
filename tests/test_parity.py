#!/usr/bin/env python3
"""Tests for bin/parity.py: planning from the contract and the rules that keep a record honest."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "bin/parity.py"
GOLDEN = ROOT / "products/MxMocketeer/skills/mocketeer-mockup-generation/assets/golden-mockup.txt"


def run(*args) -> tuple[int, str, str]:
    result = subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def evidence(kind: str, items) -> list[dict]:
    return [{"type": kind, "item": item, "passed": True, "ref": f"evidence/{kind}-{n}"} for n, item in enumerate(items)]


class ParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.record_path = self.dir / "design/ui-reviews/Site_Overview.parity.json"
        code, _, err = run("plan", GOLDEN, "SCREEN-001", "--page", "Site_Overview", "--out", self.record_path)
        self.assertEqual(code, 0, err)
        self.record = json.loads(self.record_path.read_text(encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, record: dict) -> Path:
        self.record_path.write_text(json.dumps(record), encoding="utf-8")
        return self.record_path

    def all_pass(self) -> dict:
        record, checklist = self.record, self.record["checklist"]
        record["evidence_class"] = "LIVE_PARITY"
        record["dimensions"] = {
            "visual": {"status": "PASS", "evidence": evidence("screenshot", ["page"])},
            "content": {"status": "PASS", "evidence": evidence("dom_text", checklist["content"])},
            "structure": {"status": "PASS", "evidence": evidence("dom_selector", ["layout"])},
            "state": {"status": "PASS", "evidence": evidence("interaction_test", checklist["state"])},
            "interaction": {"status": "PASS", "evidence": evidence("interaction_test", checklist["interaction"])},
            "responsive": {"status": "PASS", "evidence": evidence("screenshot", checklist["viewports"])},
            "role": {"status": "PASS", "evidence": evidence("role_test", checklist["role"])},
        }
        return record

    def test_plan_binds_the_revision_and_derives_the_checklist(self):
        target = self.record["target"]
        self.assertEqual((target["mockup_id"], target["revision"]), ("MOCKUP-SITE-REGISTRY", 3))
        self.assertEqual(target["source_sha256"], hashlib.sha256(GOLDEN.read_bytes()).hexdigest())
        self.assertIn("Add Site", self.record["checklist"]["content"])
        self.assertIn("ACT-SITE-SAVE", self.record["checklist"]["interaction"])
        self.assertIn("ROLE-VIEWER cannot CAP-SITE-CREATE", self.record["checklist"]["role"])
        self.assertTrue(all(d["status"] == "NOT_VERIFIED" for d in self.record["dimensions"].values()))
        self.assertEqual(run("plan", GOLDEN, "SCREEN-001", "--page", "X", "--out", self.record_path)[0], 3)
        self.assertEqual(run("plan", GOLDEN, "SCREEN-404", "--page", "X", "--out", self.dir / "x.json")[0], 2)

    def test_a_fresh_plan_is_not_verified(self):
        code, out, _ = run("check", self.record_path)
        self.assertEqual(code, 1)
        self.assertIn("overall: NOT_VERIFIED", out)

    def test_full_live_evidence_passes(self):
        code, out, _ = run("check", self.save(self.all_pass()))
        self.assertEqual(code, 0, out)
        self.assertIn("overall: PASS", out)

    def test_visual_pass_with_content_fail_is_fail(self):
        record = self.all_pass()
        record["dimensions"]["content"] = {"status": "FAIL", "evidence": evidence("dom_text", ["Add Site"]),
                                           "deviations": [{"item": "Add Site", "expected": "Add Site",
                                                           "actual": "New", "severity": "major"}]}
        code, out, _ = run("check", self.save(record))
        self.assertEqual(code, 1)
        self.assertIn("overall: FAIL", out)
        self.assertIn("visual       PASS", out)

    def test_content_pass_from_screenshots_is_not_accepted(self):
        record = self.all_pass()
        record["dimensions"]["content"] = {"status": "PASS", "evidence": evidence("screenshot", ["page"])}
        code, out, _ = run("check", self.save(record))
        self.assertEqual(code, 1)
        self.assertIn("content      NOT_VERIFIED", out)

    def test_page_captured_is_not_interaction_verified(self):
        record = self.all_pass()
        record["dimensions"]["interaction"]["evidence"] = record["dimensions"]["interaction"]["evidence"][:2]
        code, out, _ = run("check", self.save(record))
        self.assertEqual(code, 1)
        self.assertIn("interaction  NOT_VERIFIED", out)
        self.assertIn("checklist item(s) without evidence", out)

    def test_smoke_evidence_cannot_reach_pass(self):
        record = self.all_pass()
        record["evidence_class"] = "REFERENCE_VS_MODEL"
        code, out, _ = run("check", self.save(record))
        self.assertEqual(code, 1)
        self.assertIn("overall: NOT_VERIFIED", out)

    def test_not_applicable_needs_a_reason(self):
        record = self.all_pass()
        record["dimensions"]["responsive"] = {"status": "NOT_APPLICABLE", "reason": ""}
        self.assertIn("responsive   NOT_VERIFIED", run("check", self.save(record))[1])
        record["dimensions"]["responsive"] = {"status": "NOT_APPLICABLE", "reason": "desktop-only back office page"}
        self.assertEqual(run("check", self.save(record))[0], 0)

    def test_a_newer_active_target_makes_passes_stale(self):
        store = self.dir / "design/mockups"
        active = store / "MOCKUP-SITE-REGISTRY/ACTIVE.json"
        active.parent.mkdir(parents=True)
        active.write_text(json.dumps({"active_revision": 3, "source_sha256": self.record["target"]["source_sha256"]}))
        path = self.save(self.all_pass())
        self.assertEqual(run("check", path, "--store", store)[0], 0)
        active.write_text(json.dumps({"active_revision": 4, "source_sha256": "0" * 64}))
        code, out, _ = run("check", path, "--store", store)
        self.assertEqual(code, 1)
        self.assertIn("overall: STALE", out)
        self.assertIn("active target is r4", out)

    def test_orphaned_implementation_is_reported_never_deleted(self):
        record = self.all_pass()
        record["reverse_findings"] = [{"element": "Export button", "classification": "ORPHANED_IMPLEMENTATION"}]
        out = run("check", self.save(record))[1]
        self.assertIn("never auto-delete", out)

    def test_html_report_is_self_contained_and_shows_the_computed_result(self):
        record = self.all_pass()
        record["dimensions"]["content"]["evidence"] = []
        out_html = self.dir / "design/ui-reviews/Site_Overview.parity.html"
        code, _, err = run("html", self.save(record), "--out", out_html)
        self.assertEqual(code, 0, err)
        page = out_html.read_text(encoding="utf-8")
        self.assertIn("Overall: NOT_VERIFIED", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("http", page.lower().replace('lang="en"', ""))


if __name__ == "__main__":
    unittest.main()
