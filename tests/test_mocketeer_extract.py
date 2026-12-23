#!/usr/bin/env python3
"""Tests for bin/mocketeer-extract.py against the vendored golden mockup and synthetic variants."""
from __future__ import annotations

import io
import json
import os
import shutil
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

    def test_variant_of_must_name_another_mockup_revision(self):
        own_id = MINIMAL["mockup"]["id"]
        cases = {"good": ({"mockup_id": "MOCKUP-OTHER", "revision": 1}, 0),
                 "itself": ({"mockup_id": own_id, "revision": 1}, 1),
                 "text": ("MOCKUP-OTHER@1", 1), "no revision": ({"mockup_id": "MOCKUP-OTHER"}, 1),
                 "string revision": ({"mockup_id": "MOCKUP-OTHER", "revision": "1"}, 1)}
        for name, (value, expected) in cases.items():
            contract = json.loads(json.dumps(MINIMAL))
            contract["mockup"]["variant_of"] = value
            code, out, _ = run("check", self.write("v.html", mockup(contract)), "--json")
            with self.subTest(name):
                self.assertEqual(code, expected, out)
                if expected:
                    self.assertEqual({f["code"] for f in json.loads(out)["findings"]}, {"MALFORMED_VARIANT_OF"})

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

    def test_accept_records_the_active_target_without_touching_the_mockup(self):
        store = self.dir / "store"
        proposed = json.loads(json.dumps(MINIMAL))
        proposed["mockup"].update(revision=2, previous_revision=1, lifecycle_status="REFINED_TARGET",
                                  refinement_status="PROPOSED", active_target=False)
        source = self.write("r2.txt", mockup(proposed))
        before = Path(source).read_bytes()
        code, _, err = run("accept", source, "--store", str(store), "--decision", "D-07")
        self.assertEqual(code, 1)
        self.assertIn("extract first", err)
        self.assertEqual(run("extract", source, "--out", str(store))[0], 0)
        self.assertEqual(run("accept", source, "--store", str(store), "--decision", " ")[0], 1)
        self.assertEqual(run("accept", source, "--store", str(store), "--decision", "D-07")[0], 0)
        active = json.loads((store / "MOCKUP-EXAMPLE" / "ACTIVE.json").read_text(encoding="utf-8"))
        self.assertEqual((active["active_revision"], active["accepted_by_decision"]), (2, "D-07"))
        self.assertEqual(Path(source).read_bytes(), before)
        rejected = json.loads(json.dumps(proposed))
        rejected["mockup"].update(revision=3, refinement_status="REJECTED")
        other = self.write("r3.txt", mockup(rejected))
        self.assertEqual(run("extract", other, "--out", str(store))[0], 0)
        self.assertEqual(run("accept", other, "--store", str(store), "--decision", "D-08")[0], 1)
        proposed["mockup"].update(revision=4)
        newer = self.write("r4.txt", mockup(proposed))
        self.assertEqual(run("extract", newer, "--out", str(store))[0], 0)
        self.assertEqual(run("accept", newer, "--store", str(store), "--decision", "D-09")[0], 0)
        active = json.loads((store / "MOCKUP-EXAMPLE" / "ACTIVE.json").read_text(encoding="utf-8"))
        self.assertEqual((active["active_revision"], active["superseded_revision"]), (4, 2))
        self.assertEqual(active["history"], [{"active_revision": 2, "accepted_by_decision": "D-07"}])

    def test_stale_compares_the_id_map_with_the_active_target(self):
        store = self.dir / "store"
        first = json.loads(json.dumps(MINIMAL))
        first["mockup"].update(lifecycle_status="SOURCE")
        first["requirements"].append({"id": "REQ-002", "goal": "export", "status": "DERIVED"})
        first["requirements"].append({"id": "REQ-003", "goal": "print", "status": "DERIVED"})
        r1 = self.write("r1.html", mockup(first))
        self.assertEqual(run("extract", r1, "--out", str(store))[0], 0)
        self.assertEqual(run("accept", r1, "--store", str(store), "--decision", "D-01")[0], 0)
        home = store / "MOCKUP-EXAMPLE"
        (home / "id-map.md").write_text(
            "| Source | Artifact | Kind | Status |\n|---|---|---|---|\n"
            "| `MOCKUP-EXAMPLE@r1:REQ-001` | UC-01 | use case | mapped |\n"
            "| `MOCKUP-EXAMPLE@r1:REQ-002` | UC-02 | use case | mapped |\n"
            "| `MOCKUP-EXAMPLE@r1:REQ-003` | - | use case | excluded: later |\n"
            "| `MOCKUP-EXAMPLE@r1:SCREEN-001` | Sales.Site_Overview | page | mapped |\n", encoding="utf-8")
        code, out, _ = run("stale", str(home))
        self.assertEqual(code, 0, out)
        self.assertIn("UNMAPPED 2", out)
        self.assertIn("UNMAPPED ACT-SAVE", out)
        self.assertIn("UNMAPPED ROLE-A", out)
        self.assertEqual(run("stale", str(home), "--strict")[0], 1)
        second = json.loads(json.dumps(first))
        second["mockup"].update(revision=2, previous_revision=1, lifecycle_status="REFINED_TARGET",
                                refinement_status="PROPOSED")
        second["requirements"][1]["goal"] = "export as CSV and PDF"
        del second["requirements"][2]
        r2 = self.write("r2.html", mockup(second))
        self.assertEqual(run("extract", r2, "--out", str(store))[0], 0)
        self.assertEqual(run("accept", r2, "--store", str(store), "--decision", "D-02")[0], 0)
        code, out, _ = run("stale", str(home), "--json")
        self.assertEqual(code, 1)
        result = {row["source"].split(":")[-1]: row for row in json.loads(out)["rows"]}
        self.assertEqual(result["REQ-001"]["result"], "CURRENT")
        self.assertIn("bump the row to r2", result["REQ-001"]["why"])
        self.assertEqual(result["REQ-002"]["result"], "STALE")
        self.assertEqual(result["REQ-003"]["result"], "REMOVED")
        (home / "ACTIVE.json").write_text("{broken", encoding="utf-8")
        code, _, err = run("stale", str(home))
        self.assertEqual(code, 2)
        self.assertIn("MALFORMED_JSON", err)
        self.assertNotIn("Traceback", err)
        (home / "ACTIVE.json").unlink()
        self.assertEqual(run("stale", str(home))[0], 2)

    def test_report_summarises_the_store_without_scripts(self):
        store = self.dir / "store"
        source = self.write("g.txt", GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(run("extract", source, "--out", str(store))[0], 0)
        out = self.dir / "reports/design/mockup-contracts.html"
        self.assertEqual(run("report", str(store), "--out", str(out))[0], 0)
        page = out.read_text(encoding="utf-8")
        self.assertIn("MOCKUP-SITE-REGISTRY", page)
        self.assertIn("no active target", page)
        self.assertIn("Q-001", page)
        self.assertNotIn("<script", page)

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


    def test_diff_flags_undeclared_removal_and_renamed_stable_id(self):
        old = json.loads(json.dumps(MINIMAL))
        old["flows"] = [{"id": "FLOW-001", "name": "Register site"}]
        old["requirements"].append({"id": "REQ-002", "status": "CONFIRMED_BY_STAKEHOLDER"})
        new = json.loads(json.dumps(old))
        new["mockup"]["revision"] = 2
        new["flows"] = [{"id": "FLOW-REGISTER", "name": "Register site"}]   # renamed stable id
        new["requirements"] = [new["requirements"][0]]                    # REQ-002 dropped silently
        new["requirements"][0]["goal"] = "changed"
        new["requirements"].append({"id": "REQ-003", "status": "OPEN"})
        code, out, _ = run("diff", self.write("old.html", mockup(old)), self.write("new.html", mockup(new)))
        result = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(result["by_section"]["requirements"], {"added": ["REQ-003"], "removed": ["REQ-002"], "changed": ["REQ-001"]})
        self.assertIn("REQ-002", result["removed_undeclared"])
        self.assertEqual(result["possible_renamed_stable_ids"][0]["old"], "FLOW-001")
        new["revision_delta"] = {"affected_ids": ["REQ-002"]}
        new["flows"] = old["flows"]
        code, out, _ = run("diff", self.write("old.html", mockup(old)), self.write("new2.html", mockup(new)))
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(result["removed_declared_by_new_revision"], ["REQ-002"])

    def test_handoff_block_is_saved_for_the_executor(self):
        spec = json.loads((ROOT / "tests/fixtures/transformation/txspec-m365-handoff.json").read_text(encoding="utf-8"))
        answer = ("Summary of the change.\n<!-- MXMOCKETEER TRANSFORMATION HANDOFF -->\n"
                  f'<script type="application/json" id="mocketeer-transformation-spec">{json.dumps(spec)}</script>\n')
        target = self.dir / "spec.json"
        self.assertEqual(run("handoff", self.write("answer.txt", answer), "--out", str(target))[0], 0)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), spec)
        self.assertEqual(run("handoff", self.write("answer2.txt", answer), "--out", str(target))[0], 3)
        self.assertEqual(run("handoff", str(GOLDEN), "--out", str(self.dir / "none.json"))[0], 2)
        pwsh = shutil.which("pwsh")
        if pwsh is None:
            self.skipTest("pwsh not installed: executor dry run NOT run")
        source = self.dir / "mockup.html"
        shutil.copy(ROOT / "tests/fixtures/transformation/revision-11-mockup.html", source)
        before = source.read_bytes()
        result = subprocess.run([pwsh, "-NoProfile", "-File", str(ROOT / "scripts/apply-transformation-spec.ps1"),
                                 "-HtmlFile", str(source), "-SpecFile", str(target), "-DryRun"],
                                capture_output=True, text=True, env=dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT="1"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
