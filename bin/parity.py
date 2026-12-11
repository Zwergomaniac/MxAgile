#!/usr/bin/env python3
"""Page-versus-mockup parity records: plan them from the contract, check them, render them.

A parity record (`design/ui-reviews/<Page>.parity.json`) compares one built page with one
screen of the accepted target mockup in seven separate dimensions: visual, content, structure,
state, interaction, responsive, role. This tool never decides a dimension; the reviewer does.
It computes the overall result from the dimensions, so a record cannot claim more than its
evidence carries.

  parity.py plan MOCKUP SCREEN-ID --page PAGE --out RECORD.json
      skeleton bound to the mockup revision: every dimension NOT_VERIFIED, plus the checklist
      the contract implies (texts, actions, roles, states of that screen)
  parity.py check RECORD.json [--store design/mockups]
      validate, downgrade unsupported PASS claims, mark STALE against ACTIVE.json, print the
      computed overall; exit 0 only for PASS
  parity.py html RECORD.json --out RECORD.html [--store design/mockups]
      self-contained report (no scripts, no network), e.g. for mx-office's Documents view

Overall precedence: FAIL > CONFLICT > STALE > NOT_VERIFIED > PARTIAL > PASS. Only
evidence_class LIVE_PARITY can reach PASS. Exit 2: unreadable input. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import html as htmlmod
import importlib.util
import json
import sys
from html.parser import HTMLParser
from pathlib import Path

DIMENSIONS = ("visual", "content", "structure", "state", "interaction", "responsive", "role")
STATUSES = {"PASS", "FAIL", "PARTIAL", "NOT_VERIFIED", "CONFLICT", "NOT_APPLICABLE", "STALE"}
EVIDENCE_CLASSES = {"SMOKE", "REFERENCE_VS_MODEL", "LIVE_PARITY"}
ORDER = ("FAIL", "CONFLICT", "STALE", "NOT_VERIFIED", "PARTIAL", "PASS")
# Evidence a PASS needs per dimension, and which checklist it must cover item by item.
NEEDS = {"visual": ({"screenshot"}, None), "content": ({"dom_text"}, "content"),
         "structure": ({"dom_selector"}, None), "state": ({"interaction_test", "screenshot"}, "state"),
         "interaction": ({"interaction_test"}, "interaction"), "responsive": ({"screenshot"}, "viewports"),
         "role": ({"role_test"}, "role")}
TEXT_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "button", "label", "th", "a", "legend", "summary"}


def load_extract():
    spec = importlib.util.spec_from_file_location("mocketeer_extract", Path(__file__).with_name("mocketeer-extract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScreenTexts(HTMLParser):
    """Visible captions inside the element with data-mx-screen=<id>."""

    def __init__(self, screen_id: str):
        super().__init__(convert_charrefs=True)
        self.screen_id, self.depth, self.stack, self.texts = screen_id, 0, [], []
        self.buffer: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.depth == 0 and attrs.get("data-mx-screen") == self.screen_id:
            self.depth = 1
            return
        if self.depth:
            if tag not in ("br", "img", "input", "meta", "hr", "link", "source", "wbr"):
                self.depth += 1
            if attrs.get("placeholder"):
                self.add(attrs["placeholder"])
            if tag in TEXT_TAGS:
                self.stack.append(tag)
                self.buffer = []

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if self.stack and tag == self.stack[-1]:
            self.stack.pop()
            if self.buffer is not None:
                self.add("".join(self.buffer))
            self.buffer = None
        self.depth -= 1

    def handle_data(self, data):
        if self.depth and self.buffer is not None:
            self.buffer.append(data)

    def add(self, text: str):
        text = " ".join(text.split())
        if len(text) > 1 and text not in self.texts and any(c.isalpha() for c in text):
            self.texts.append(text)


def plan(mockup: Path, screen_id: str, page: str) -> dict:
    mx = load_extract()
    contract, raw = mx.load(mockup)
    screen = next((s for s in contract.get("screens") or [] if s.get("id") == screen_id), None)
    if screen is None:
        raise ValueError(f"NO_SCREEN: {screen_id} is not in the contract")
    parser = ScreenTexts(screen_id)
    parser.feed(raw.decode("utf-8-sig"))
    roles = {r.get("id"): r for r in contract.get("roles") or []}
    role_items = []
    for ref in screen.get("role_refs") or []:
        role_items.append(str(ref))
        for capability in (roles.get(ref) or {}).get("cannot") or []:
            role_items.append(f"{ref} cannot {capability}")
    states = [s.get("state_id") for s in screen.get("interaction_states") or [] if s.get("state_id")]
    states += [s for s in screen.get("states") or [] if isinstance(s, str) and s not in states]
    mockup_meta = contract.get("mockup") or {}
    return {
        "page": page, "screen": screen_id, "screen_name": screen.get("name"),
        "target": {"mockup_id": mockup_meta.get("id"), "revision": mockup_meta.get("revision"),
                   "source_sha256": hashlib.sha256(raw).hexdigest()},
        "responsive_intent": screen.get("responsive_intent"),
        "evidence_class": "SMOKE", "verified_at": None, "reviewer": None,
        "checklist": {"content": parser.texts[:60],
                      "interaction": [a.get("action_id") for a in screen.get("actions") or [] if a.get("action_id")],
                      "role": role_items, "state": states,
                      "viewports": ["narrow", "wide"] if screen.get("responsive_intent") else []},
        "dimensions": {d: {"status": "NOT_VERIFIED", "reason": "", "evidence": [], "deviations": []} for d in DIMENSIONS},
        "reverse_findings": [],
    }


def check(record: dict, store: Path | None) -> dict:
    findings, dims = [], {}
    if record.get("evidence_class") not in EVIDENCE_CLASSES:
        findings.append(f"evidence_class {record.get('evidence_class')!r} unknown; treated as SMOKE")
    checklist = record.get("checklist") or {}
    for name in DIMENSIONS:
        dim = (record.get("dimensions") or {}).get(name) or {}
        status = dim.get("status", "NOT_VERIFIED")
        if status not in STATUSES:
            findings.append(f"{name}: unknown status {status!r}; treated as NOT_VERIFIED")
            status = "NOT_VERIFIED"
        if status == "NOT_APPLICABLE" and not str(dim.get("reason", "")).strip():
            findings.append(f"{name}: NOT_APPLICABLE without a reason; treated as NOT_VERIFIED")
            status = "NOT_VERIFIED"
        if status == "PASS":
            kinds, covers = NEEDS[name]
            evidence = [e for e in dim.get("evidence") or [] if e.get("passed") is True and e.get("type") in kinds]
            if not evidence:
                findings.append(f"{name}: PASS without passing {'/'.join(sorted(kinds))} evidence; treated as NOT_VERIFIED")
                status = "NOT_VERIFIED"
            elif covers:
                proven = {str(e.get("item")) for e in evidence}
                missing = [i for i in checklist.get(covers) or [] if str(i) not in proven]
                if missing:
                    findings.append(f"{name}: PASS but {len(missing)} checklist item(s) without evidence, e.g. {missing[0]!r}; treated as NOT_VERIFIED")
                    status = "NOT_VERIFIED"
        if status in ("FAIL", "PARTIAL", "CONFLICT") and not dim.get("deviations"):
            findings.append(f"{name}: {status} without a recorded deviation")
        dims[name] = status
    stale_reason = None
    if store is not None:
        target = record.get("target") or {}
        active_path = store / str(target.get("mockup_id")) / "ACTIVE.json"
        if active_path.exists():
            active = json.loads(active_path.read_text(encoding="utf-8"))
            if (active.get("active_revision"), active.get("source_sha256")) != (target.get("revision"), target.get("source_sha256")):
                stale_reason = f"bound to r{target.get('revision')}, active target is r{active.get('active_revision')}"
        else:
            findings.append(f"no {active_path}: target freshness not checked")
    if stale_reason:
        dims = {k: ("STALE" if v == "PASS" else v) for k, v in dims.items()}
        findings.append("STALE: " + stale_reason)
    relevant = [v for v in dims.values() if v != "NOT_APPLICABLE"]
    overall = next((s for s in ORDER if s in relevant), "NOT_VERIFIED")
    if overall == "PASS" and record.get("evidence_class") != "LIVE_PARITY":
        overall = "NOT_VERIFIED"
        findings.append(f"every dimension passed, but evidence_class {record.get('evidence_class')} cannot establish full parity")
    for finding in record.get("reverse_findings") or []:
        if finding.get("classification") == "ORPHANED_IMPLEMENTATION":
            findings.append(f"reverse: {finding.get('element')} has no design authority: decision needed, never auto-delete")
    return {"overall": overall, "dimensions": dims, "findings": findings}


def render(record: dict, result: dict) -> str:
    e = htmlmod.escape
    rows = []
    for name in DIMENSIONS:
        dim = (record.get("dimensions") or {}).get(name) or {}
        devs = "".join(f"<li>{e(str(d.get('item', '')))}: expected {e(str(d.get('expected', '')))}, found {e(str(d.get('actual', '')))}"
                       f" ({e(str(d.get('severity', '')))})</li>" for d in dim.get("deviations") or [])
        claimed, computed = dim.get("status", "NOT_VERIFIED"), result["dimensions"][name]
        rows.append(f"<tr><td>{name}</td><td class='{computed}'>{computed}</td><td>{e(claimed) if claimed != computed else ''}</td>"
                    f"<td>{len(dim.get('evidence') or [])}</td><td>{e(str(dim.get('reason', '')))}<ul>{devs}</ul></td></tr>")
    target = record.get("target") or {}
    findings = "".join(f"<li>{e(f)}</li>" for f in result["findings"]) or "<li>none</li>"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Parity {e(str(record.get('page')))}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#1d2430}}table{{border-collapse:collapse}}
td,th{{border:1px solid #c9ced6;padding:6px 10px;vertical-align:top;text-align:left}}
.PASS{{background:#e3f4e8}}.FAIL,.CONFLICT{{background:#fbe3e3}}.STALE,.NOT_VERIFIED,.PARTIAL{{background:#fff4d6}}</style></head>
<body><h1>Parity: {e(str(record.get('page')))} vs {e(str(record.get('screen')))} {e(str(record.get('screen_name') or ''))}</h1>
<p><strong class="{result['overall']}">Overall: {result['overall']}</strong> (computed by parity.py from the dimensions, not claimed)<br>
Target: {e(str(target.get('mockup_id')))} r{e(str(target.get('revision')))} · evidence class {e(str(record.get('evidence_class')))} ·
verified {e(str(record.get('verified_at') or 'never'))} by {e(str(record.get('reviewer') or 'nobody yet'))}</p>
<table><tr><th>Dimension</th><th>Result</th><th>Claimed</th><th>Evidence items</th><th>Reason / deviations</th></tr>{''.join(rows)}</table>
<h2>Findings</h2><ul>{findings}</ul></body></html>
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("mockup", type=Path)
    p.add_argument("screen_id")
    p.add_argument("--page", required=True)
    p.add_argument("--out", type=Path, required=True)
    for name in ("check", "html"):
        c = sub.add_parser(name)
        c.add_argument("record", type=Path)
        c.add_argument("--store", type=Path)
        if name == "html":
            c.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            if args.out.exists():
                print(f"refused: {args.out} exists; a record is updated by the reviewer, not re-planned", file=sys.stderr)
                return 3
            record = plan(args.mockup, args.screen_id, args.page)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"planned {args.out}: {sum(len(v) for v in record['checklist'].values())} checklist items")
            return 0
        record = json.loads(args.record.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"unreadable: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # the contract loader's Unreadable
        print(str(error), file=sys.stderr)
        return 2
    try:
        result = check(record, args.store)
    except json.JSONDecodeError as error:
        print(f"unreadable: ACTIVE.json is not valid JSON: {error}", file=sys.stderr)
        return 2
    if args.command == "html":
        args.out.write_text(render(record, result), encoding="utf-8")
        print(f"written: {args.out} (overall {result['overall']})")
        return 0
    print(f"overall: {result['overall']}")
    for name in DIMENSIONS:
        print(f"  {name:<12} {result['dimensions'][name]}")
    for finding in result["findings"]:
        print(f"  - {finding}")
    return 0 if result["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
