#!/usr/bin/env python3
"""Tests for bin/mocketeer-compare.py with three synthetic variants of one base.

A (the base) has a list, a detail and a settings screen. B combines list and detail on one
screen. C splits the list into two screens, keeps the detail, drops settings and adds an extra
screen. A navigates through window.mocketeer.showScreen, B through app.navigate (in an external
script), C has no navigation at all.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "bin/mocketeer-compare.py"
EXTRACT = ROOT / "bin/mocketeer-extract.py"

REQUIREMENTS = [
    {"id": "REQ-001", "goal": "See all sites", "status": "CONFIRMED_BY_STAKEHOLDER"},
    {"id": "REQ-002", "goal": "Filter sites", "status": "CONFIRMED_BY_STAKEHOLDER"},
    {"id": "REQ-003", "goal": "See one site", "status": "CONFIRMED_BY_STAKEHOLDER"},
    {"id": "REQ-004", "goal": "Change settings", "status": "DERIVED"},
]
ROLES = [{"id": "ROLE-MANAGER", "can": [], "cannot": [], "status": "CONFIRMED_BY_STAKEHOLDER"},
         {"id": "ROLE-VIEWER", "can": [], "cannot": [], "status": "CONFIRMED_BY_STAKEHOLDER"}]


def contract(mockup: dict, screens: list) -> dict:
    return {"schema_version": "1.1", "mockup": mockup, "roles": ROLES,
            "requirements": json.loads(json.dumps(REQUIREMENTS)), "screens": screens}


def screen(sid, name, reqs):
    return {"id": sid, "name": name, "requirement_refs": reqs, "role_refs": ["ROLE-MANAGER", "ROLE-VIEWER"]}


def page(spec: dict, sections: list[tuple[str, str, str]], head: str = "", tail: str = "") -> str:
    body = "".join(f'<section id="{dom}" class="screen" data-mx-screen="{sid}"><h1>{title}</h1></section>'
                   for sid, dom, title in sections)
    return (f"<!doctype html><html><head><meta charset='utf-8'>{head}</head><body>{body}{tail}"
            f'<script type="application/json" id="mocketeer-spec">{json.dumps(spec)}</script></body></html>')


HOOK = """<style>.screen{display:none}.screen.on{display:block}</style>
<script>window.mocketeer={showScreen:function(id,role){window.lastRole=role;
document.querySelectorAll('.screen').forEach(function(s){s.classList.toggle('on',s.dataset.mxScreen===id)});}};
document.addEventListener('DOMContentLoaded',function(){document.querySelector('.screen').classList.add('on')});</script>"""


def write_fixture(root: Path) -> dict[str, Path]:
    a_spec = contract({"id": "MOCKUP-SITES", "revision": 1, "title": "Sites"}, [
        screen("SCREEN-001", "Site list", ["REQ-001", "REQ-002"]),
        screen("SCREEN-002", "Site detail", ["REQ-003"]),
        screen("SCREEN-003", "Settings", ["REQ-004"])])
    b_spec = contract({"id": "MOCKUP-SITES-VB", "revision": 1, "title": "Sites, one page",
                       "variant_of": {"mockup_id": "MOCKUP-SITES", "revision": 1}}, [
        screen("SCREEN-010", "Sites workspace", ["REQ-001", "REQ-002", "REQ-003"]),
        screen("SCREEN-003", "Settings", ["REQ-004"])])
    c_spec = contract({"id": "MOCKUP-SITES-VC", "revision": 1, "title": "Sites, wizard",
                       "variant_of": {"mockup_id": "MOCKUP-SITES", "revision": 1}}, [
        screen("SCREEN-020", "All sites", ["REQ-001"]),
        screen("SCREEN-021", "Site filter", ["REQ-002"]),
        screen("SCREEN-002", "Site detail", ["REQ-003"]),
        screen("SCREEN-022", "Welcome tour", [])])
    paths = {}
    a = root / "a/mockup.html"
    a.parent.mkdir(parents=True)
    a.write_text(page(a_spec, [("SCREEN-001", "list", "Site list"), ("SCREEN-002", "detail", "Site detail"),
                               ("SCREEN-003", "settings", "Settings")], head=HOOK), encoding="utf-8")
    b = root / "b/index.html"
    (b.parent / "js").mkdir(parents=True)
    (b.parent / "img").mkdir()
    (b.parent / "img/logo.png").write_bytes(b"\x89PNG fake")
    (b.parent / "style.css").write_text(".screen{display:none}.screen.active{display:block}"
                                        "body{background:url('img/logo.png')}", encoding="utf-8")
    (b.parent / "js/app.js").write_text("const app={navigate:function(id){document.querySelectorAll('.screen')"
                                        ".forEach(function(s){s.classList.toggle('active',s.id===id)})},"
                                        "switchRole:function(r){window.roleSet=r}};"
                                        "document.addEventListener('DOMContentLoaded',function(){app.navigate('workspace')});",
                                        encoding="utf-8")
    b.write_text(page(b_spec, [("SCREEN-010", "workspace", "Sites workspace"), ("SCREEN-003", "settings", "Settings")],
                      head='<link rel="stylesheet" href="style.css">', tail='<script src="js/app.js"></script>'),
                 encoding="utf-8")
    c = root / "c/mockup.txt"
    c.parent.mkdir(parents=True)
    c.write_text(page(c_spec, [("SCREEN-020", "all", "All sites"), ("SCREEN-021", "filter", "Site filter"),
                               ("SCREEN-002", "detail", "Site detail"), ("SCREEN-022", "tour", "Welcome tour")]),
                 encoding="utf-8")
    paths.update(a=a, b=b, c=c)
    return paths


def run(*args) -> tuple[int, str, str]:
    result = subprocess.run([sys.executable, "-I", str(TOOL), *map(str, args)], capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = write_fixture(self.root / "mockups")
        self.set_dir = self.root / "design/mockups/compare/sites"
        self.set_dir.mkdir(parents=True)
        self.set_path = self.set_dir / "compare-set.json"
        self.data = {"title": "Site registry variants", "base": {"mockup_id": "MOCKUP-SITES", "revision": 1},
                     "variants": [{"label": "A", "path": str(self.paths["a"])}, {"label": "B", "path": str(self.paths["b"])},
                                  {"label": "C", "path": str(self.paths["c"])}],
                     "no_counterpart": [{"screen": "C:SCREEN-022", "reason": "onboarding exists only in this variant"}]}
        self.save()

    def tearDown(self):
        self.tmp.cleanup()

    def save(self):
        self.set_path.write_text(json.dumps(self.data), encoding="utf-8")

    def matches(self) -> dict:
        code, out, err = run("check", self.set_path, "--json")
        self.assertIn(code, (0, 1), err)
        return json.loads(out)

    def test_every_kind_of_correspondence(self):
        result = self.matches()
        self.assertEqual(result["errors"], [])
        m = result["matches"]
        self.assertEqual((m["A>B"]["SCREEN-001"]["kind"], m["A>B"]["SCREEN-001"]["targets"][0]["id"]), ("MERGED", "SCREEN-010"))
        self.assertEqual(m["A>B"]["SCREEN-003"]["kind"], "SAME")
        self.assertEqual(m["A>C"]["SCREEN-001"]["kind"], "SPLIT")
        self.assertEqual({t["id"] for t in m["A>C"]["SCREEN-001"]["targets"] if not t.get("also")}, {"SCREEN-020", "SCREEN-021"})
        self.assertEqual(m["A>C"]["SCREEN-002"]["kind"], "SAME")
        self.assertEqual(m["A>C"]["SCREEN-003"]["kind"], "NONE")
        self.assertEqual(m["B>A"]["SCREEN-010"]["kind"], "SPLIT")
        self.assertEqual(m["C>A"]["SCREEN-021"]["kind"], "MERGED", "the filter lives on A's list together with more")
        self.assertEqual((m["C>A"]["SCREEN-022"]["kind"], m["C>A"]["SCREEN-022"]["confidence"]), ("NONE", "fixed"))

    def test_inherited_requirement_screen_refs_do_not_undo_a_split(self):
        for key in ("a", "c"):
            text = self.paths[key].read_text(encoding="utf-8").replace(
                '"goal": "See all sites", ', '"goal": "See all sites", "screen_refs": ["SCREEN-001"], ').replace(
                '"goal": "Filter sites", ', '"goal": "Filter sites", "screen_refs": ["SCREEN-001"], ')
            self.paths[key].write_text(text, encoding="utf-8")
        text = self.paths["c"].read_text(encoding="utf-8").replace(
            '"id": "SCREEN-020", "name": "All sites", "requirement_refs": ["REQ-001"]',
            '"id": "SCREEN-001", "name": "All sites", "requirement_refs": ["REQ-001"]').replace(
            'data-mx-screen="SCREEN-020"', 'data-mx-screen="SCREEN-001"')
        self.paths["c"].write_text(text, encoding="utf-8")
        m = self.matches()["matches"]["A>C"]["SCREEN-001"]
        self.assertEqual((m["kind"], {t["id"] for t in m["targets"] if not t.get("also")}), ("SPLIT", {"SCREEN-001", "SCREEN-021"}))

    def test_partly_covered_screen(self):
        text = self.paths["a"].read_text(encoding="utf-8").replace('"requirement_refs": ["REQ-004"]',
                                                                   '"requirement_refs": ["REQ-003", "REQ-004"]')
        self.paths["a"].write_text(text, encoding="utf-8")
        m = self.matches()["matches"]["A>C"]["SCREEN-003"]
        self.assertEqual((m["kind"], m["coverage"], m["targets"][0]["id"]), ("PARTIAL", 0.5, "SCREEN-002"))

    def test_ids_and_names_alone_are_only_hints(self):
        spec_path = self.paths["c"]
        text = spec_path.read_text(encoding="utf-8").replace('"requirement_refs": ["REQ-003"]', '"requirement_refs": []')
        spec_path.write_text(text, encoding="utf-8")
        m = self.matches()["matches"]
        self.assertEqual((m["C>A"]["SCREEN-002"]["kind"], m["C>A"]["SCREEN-002"]["confidence"]), ("SAME", "hint"))

    def test_a_fixed_mapping_wins(self):
        self.data["mappings"] = [{"from": "A:SCREEN-003", "to": ["C:SCREEN-022"]}]
        self.data["no_counterpart"] = []
        self.save()
        m = self.matches()["matches"]
        self.assertEqual((m["A>C"]["SCREEN-003"]["targets"][0]["id"], m["A>C"]["SCREEN-003"]["confidence"]), ("SCREEN-022", "fixed"))
        self.assertEqual(m["C>A"]["SCREEN-022"]["targets"][0]["id"], "SCREEN-003")
        self.data["mappings"] = [{"from": "A:SCREEN-404", "to": ["C:SCREEN-022"]}]
        self.save()
        code, out, _ = run("check", self.set_path)
        self.assertEqual(code, 1)
        self.assertIn("UNKNOWN_SCREEN", out)

    def test_variants_must_share_the_base(self):
        text = self.paths["b"].read_text(encoding="utf-8").replace('"revision": 1}}', '"revision": 2}}', 1)
        self.paths["b"].write_text(text, encoding="utf-8")
        code, out, _ = run("check", self.set_path)
        self.assertEqual(code, 1)
        self.assertIn("BASE_MISMATCH", out)

    def test_two_revisions_of_one_line_are_not_variants(self):
        second = self.root / "mockups/a/r2.html"
        second.write_text(self.paths["a"].read_text(encoding="utf-8").replace('"revision": 1, "title"', '"revision": 2, "title"'),
                          encoding="utf-8")
        self.data["variants"][1] = {"label": "B", "path": str(second)}
        self.save()
        code, out, _ = run("check", self.set_path)
        self.assertEqual(code, 1)
        self.assertIn("SAME_LINE", out)

    def test_changed_requirements_are_reported(self):
        text = self.paths["c"].read_text(encoding="utf-8").replace('"goal": "Filter sites"', '"goal": "Search sites"')
        self.paths["c"].write_text(text, encoding="utf-8")
        code, out, _ = run("check", self.set_path)
        self.assertEqual(code, 0)
        self.assertIn("REQUIREMENTS_CHANGED: C: REQ-002", out)
        self.assertEqual(run("check", self.set_path, "--strict")[0], 1)

    def test_store_checks_newer_revisions_base_drift_and_one_accepted_target(self):
        store = self.root / "design/mockups"
        for key in ("a", "b"):
            assert subprocess.run([sys.executable, "-I", str(EXTRACT), "extract", str(self.paths[key]), "--out", str(store)],
                                  capture_output=True).returncode == 0
        newer = self.root / "mockups/a/r2.html"
        newer.write_text(self.paths["a"].read_text(encoding="utf-8")
                         .replace('"revision": 1, "title"', '"revision": 2, "previous_revision": 1, "title"')
                         .replace('"goal": "Change settings"', '"goal": "Change and export settings"'), encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(EXTRACT), "extract", str(newer), "--out", str(store)], check=True, capture_output=True)
        code, out, _ = run("check", self.set_path, "--store", store)
        self.assertEqual(code, 0, out)
        self.assertIn("NEWER_REVISION: A", out)
        self.assertIn("BASE_NEWER: base is r1, r2 is stored; requirements differ: REQ-004", out)
        for mockup_id in ("MOCKUP-SITES", "MOCKUP-SITES-VB"):
            (store / mockup_id / "ACTIVE.json").write_text("{}", encoding="utf-8")
        code, out, _ = run("check", self.set_path, "--store", store)
        self.assertEqual(code, 1)
        self.assertIn("MULTIPLE_ACTIVE", out)

    def test_build_writes_copies_and_never_touches_the_sources(self):
        before = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in self.paths.items()}
        out = self.set_dir / "out"
        code, stdout, err = run("build", self.set_path, "--out", out)
        self.assertEqual(code, 0, stdout + err)
        self.assertEqual(before, {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in self.paths.items()})
        for label in "ABC":
            self.assertIn('id="mx-compare-bridge"', (out / label / "index.html").read_text(encoding="utf-8"))
        self.assertTrue((out / "B/js/app.js").is_file())
        self.assertTrue((out / "B/img/logo.png").is_file(), "assets referenced from CSS are copied")
        matrix = (out / "matrix.html").read_text(encoding="utf-8")
        self.assertIn("Welcome tour (SCREEN-022): none in A, B", matrix)
        (out / "B/index.html").write_text("stale", encoding="utf-8")
        self.assertEqual(run("build", self.set_path, "--out", out)[0], 0, "a previous build is replaced")
        foreign = self.set_dir / "elsewhere"
        foreign.mkdir()
        (foreign / "keep.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(run("build", self.set_path, "--out", foreign)[0], 1)
        self.assertTrue((foreign / "keep.txt").exists())

    def test_build_refuses_when_check_has_errors(self):
        self.data["variants"].append({"label": "A", "path": str(self.paths["a"])})
        self.save()
        self.assertEqual(run("build", self.set_path, "--out", self.set_dir / "out")[0], 1)
        self.assertFalse((self.set_dir / "out").exists())


BROWSER = r"""
const { chromium } = require('playwright');
(async () => {
  const [page_url] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1000, height: 700 } });
  const out = {};
  await page.goto(page_url);
  await page.waitForLoadState('load');
  await page.waitForTimeout(600);
  const frame = (label) => page.frames().find(f => f.url().includes('/' + label + '/index.html'));
  const current = (label) => frame(label).evaluate(() => {
    const vis = [...document.querySelectorAll('[data-mx-screen]')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).display !== 'none' && !e.hidden; });
    return vis.map(e => e.dataset.mxScreen);
  });
  await page.selectOption('#role', 'ROLE-VIEWER');
  await page.evaluate(() => window.mxCompare.show('SCREEN-001'));
  await page.waitForTimeout(300);
  out.a_hook_role = await frame('A').evaluate(() => window.lastRole);
  out.a_current = await current('A');
  await page.selectOption('#variant', 'B');
  await page.waitForTimeout(400);
  out.b_notice = await page.textContent('#notice');
  // quick successive requests: a superseded one must not fall back over the newer one
  await page.selectOption('#role', 'ROLE-MANAGER');
  await page.selectOption('#screen', 'SCREEN-003');
  await page.selectOption('#role', 'ROLE-VIEWER');
  await page.selectOption('#screen', 'SCREEN-010');
  await page.waitForTimeout(900);
  out.b_current = await current('B');
  out.b_role = await frame('B').evaluate(() => window.roleSet);
  out.b_fallback_hidden = await frame('B').evaluate(() => document.querySelectorAll('[data-mx-compare-hidden]').length);
  await page.selectOption('#variant', 'A');
  await page.waitForTimeout(400);
  out.back_in_a = await current('A');
  out.back_notice = await page.textContent('#notice');
  await page.selectOption('#variant', 'C');
  await page.waitForTimeout(400);
  out.c_current = await current('C');
  out.c_choices = await page.$$eval('#notice button', bs => bs.map(b => b.dataset.go));
  await page.click('#notice button[data-go="SCREEN-021"]');
  await page.waitForTimeout(300);
  out.c_after_choice = await current('C');
  await page.selectOption('#screen', 'SCREEN-022');
  await page.waitForTimeout(300);
  await page.selectOption('#variant', 'A');
  await page.waitForTimeout(400);
  out.none_notice = await page.textContent('#notice');
  out.a_unchanged = await current('A');
  console.log(JSON.stringify(out));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
"""


def playwright_available() -> bool:
    if not shutil.which("node"):
        return False
    probe = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True)
    return probe.returncode == 0


class CompareBrowserTests(unittest.TestCase):
    @unittest.skipUnless(playwright_available(), "UNAVAILABLE: node with playwright is required for the browser test")
    def test_switching_variants_keeps_the_screen_and_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = write_fixture(root / "mockups")
            set_path = root / "compare-set.json"
            set_path.write_text(json.dumps({"base": {"mockup_id": "MOCKUP-SITES", "revision": 1},
                                            "variants": [{"label": "A", "path": str(paths["a"])},
                                                         {"label": "B", "path": str(paths["b"])},
                                                         {"label": "C", "path": str(paths["c"])}],
                                            "no_counterpart": [{"screen": "C:SCREEN-022", "reason": "onboarding only here"}]}),
                                encoding="utf-8")
            out = root / "out"
            self.assertEqual(run("build", set_path, "--out", out)[0], 0)
            script = root / "browser.js"
            script.write_text(BROWSER, encoding="utf-8")
            result = subprocess.run(["node", str(script), (out / "compare.html").as_uri()], capture_output=True, text=True,
                                    timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            seen = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(seen["a_hook_role"], "ROLE-VIEWER", "the documented hook receives the role")
        self.assertEqual(seen["a_current"], ["SCREEN-001"])
        self.assertEqual(seen["b_current"], ["SCREEN-010"], "merged screen in B")
        self.assertEqual(seen["b_role"], "viewer", "app.switchRole adapter, with app as a top-level const")
        self.assertEqual(seen["b_fallback_hidden"], 0, "the mockup's own navigation was used, not the fallback")
        self.assertIn("combined with more content", seen["b_notice"])
        self.assertEqual(seen["back_in_a"], ["SCREEN-001"], "split back to A shows the first part")
        self.assertIn("split across several screens", seen["back_notice"])
        self.assertEqual(seen["c_current"], ["SCREEN-020"], "DOM fallback in C")
        self.assertEqual(set(seen["c_choices"]), {"SCREEN-020", "SCREEN-021"})
        self.assertEqual(seen["c_after_choice"], ["SCREEN-021"])
        self.assertIn("No counterpart in A", seen["none_notice"])
        self.assertIn("onboarding only here", seen["none_notice"])
        self.assertEqual(seen["a_unchanged"], ["SCREEN-001"], "A stays where it was")


if __name__ == "__main__":
    unittest.main()
