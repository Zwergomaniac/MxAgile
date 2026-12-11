#!/usr/bin/env python3
"""Static checks for the extension. Standard library only.

- every ROUTING.md row points to an existing file, and every own skill is routed;
- own text (not vendored files) is English and free of MxAgile-Core-only process terms;
- own skills stay short enough to load on demand;
- vendored files are byte-identical to vendor.lock.json;
- optional: no name from a deny list kept OUTSIDE Git appears anywhere
  (MXAGILE_EXT_DENYLIST=/path/to/file, one name per line).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
VENDORED = set(LOCK["files"])
CACHES = {".git", "__pycache__", ".pytest_cache"}
OWN_TEXT = [p for p in ROOT.rglob("*") if p.is_file() and not CACHES.intersection(p.parts)
            and p.relative_to(ROOT).as_posix() not in VENDORED and p.suffix in (".md", ".py", ".sh", ".json")
            and p.name not in ("LICENSE", "vendor.lock.json")]
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(?:und|nicht|oder|wird|werden|muss|für|über)\b")
CORE_ONLY = re.compile(r"\b(?:Mission|Waves?|Doctor|control plane|process-state)\b")
CORE_TERMS_ALLOWED = {"README.md", "PROVENANCE.md", "tests/check_extension.py"}
MAX_SKILL_LINES = 250


class ExtensionChecks(unittest.TestCase):
    def test_routing_targets_exist_and_own_skills_are_routed(self):
        routing = (ROOT / "ROUTING.md").read_text(encoding="utf-8")
        targets = re.findall(r"\|\s*`([^`]+)`\s*\|\s*$", routing, re.MULTILINE)
        self.assertTrue(targets)
        for target in targets:
            self.assertTrue((ROOT / target).is_file(), target)
        for skill in (ROOT / "skills").glob("*.md"):
            self.assertIn(f"skills/{skill.name}", targets, f"{skill.name} is not routed")

    def test_own_text_is_english(self):
        for path in OWN_TEXT:
            if path == Path(__file__).resolve():
                continue  # holds the pattern itself
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(GERMAN.search(line), f"{path.relative_to(ROOT)}:{number}: {line.strip()[:80]}")

    def test_no_core_only_process_terms_in_skills(self):
        for path in OWN_TEXT:
            relative = path.relative_to(ROOT).as_posix()
            if relative in CORE_TERMS_ALLOWED:
                continue
            match = CORE_ONLY.search(path.read_text(encoding="utf-8"))
            self.assertIsNone(match, f"{relative}: '{match.group(0) if match else ''}'")

    def test_own_skills_are_short(self):
        for skill in (ROOT / "skills").glob("*.md"):
            lines = len(skill.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(lines, MAX_SKILL_LINES, f"{skill.name}: {lines} lines")

    def test_vendored_files_match_lock(self):
        for relative, digest in LOCK["files"].items():
            path = ROOT / relative
            self.assertTrue(path.is_file(), relative)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, f"{relative} differs from vendor.lock.json")
        for top in LOCK["paths"]:
            base = ROOT / top
            if base.is_dir():
                for path in base.rglob("*"):
                    if path.is_file() and not CACHES.intersection(path.parts):
                        self.assertIn(path.relative_to(ROOT).as_posix(), VENDORED, f"unvendored file inside {top}: {path}")

    def test_deny_list(self):
        deny_file = os.environ.get("MXAGILE_EXT_DENYLIST")
        if not deny_file:
            self.skipTest("MXAGILE_EXT_DENYLIST not set: deny-list check NOT run")
        names = [n.strip() for n in Path(deny_file).read_text(encoding="utf-8").splitlines() if n.strip() and not n.startswith("#")]
        pattern = re.compile("|".join(re.escape(n) for n in names), re.IGNORECASE)
        for path in ROOT.rglob("*"):
            if path.is_file() and not CACHES.intersection(path.parts):
                text = path.read_bytes().decode("utf-8", errors="ignore")
                match = pattern.search(text)
                self.assertIsNone(match, f"{path.relative_to(ROOT)} contains a denied name")


if __name__ == "__main__":
    sys.exit(unittest.main())
