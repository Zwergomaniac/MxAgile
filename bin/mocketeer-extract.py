#!/usr/bin/env python3
"""Read the MxMocketeer Design Contract embedded in a mockup. Facts only, never judgement.

A MxMocketeer mockup is a clickable HTML prototype that also carries the project's
requirements, decisions, roles, business rules, flows, open questions and its own
readiness assessment as JSON in <script type="application/json" id="mocketeer-spec">.
This tool finds that block, checks its structure and makes it readable for agents.

Commands (read-only except `extract`, `screen`, `handoff` and `accept`, which write only where
--out / --store says):
  check   FILE            structural check; exit 0 clean, 1 findings, 2 unreadable
  index   FILE            Markdown overview: what the contract holds, what needs a decision
  get     FILE ID         one element by id, plus every place that references it
  anchors FILE            the data-mx-* attributes that tie visible UI to contract ids,
                          and which anchors or contract screens/actions have no counterpart
  screen  FILE SCREEN-ID --out PATH
                          write one screen (the element with data-mx-screen=SCREEN-ID plus the
                          mockup's <style> blocks) as a standalone wireframe, e.g. for the
                          toolkit's design/wireframes/<Page>.html and page-fidelity.js
  diff    OLD NEW         ids added, removed and changed between two revisions; removals the
                          new revision does not declare, and likely renamed stable ids, are
                          flagged (exit 1)
  handoff FILE --out SPEC save the <script id="mocketeer-transformation-spec"> block of a
                          Copilot answer as JSON for scripts/apply-transformation-spec.ps1
  extract FILE --out DIR  store an immutable copy: DIR/<mockup.id>/r<revision>/
                          source file, contract.json, index.md, manifest.json
  accept  FILE --store DIR --decision REF
                          record the user's acceptance of a stored revision as the active
                          target in DIR/<mockup.id>/ACTIVE.json (REF = the PROJECT.md decision
                          row the user confirmed). The mockup and stored revisions are not touched.

FILE may be .html or the .txt upload form Microsoft Copilot uses; both hold the full HTML.
Exit code 3: `extract` refused because that revision is already stored with other bytes.
Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

KNOWN_SCHEMA_VERSIONS = {"1", "1.0", "1.1"}
REQUIRED = (("mockup", "id"), ("mockup", "revision"), ("roles",), ("requirements",))
STATUSES = {
    "CONFIRMED_BY_SOURCE", "CONFIRMED_BY_STAKEHOLDER", "DERIVED", "RECOMMENDATION",
    "ASSUMPTION_REQUIRES_APPROVAL", "CONFLICTING", "OPEN", "ACCEPTED_RISK", "REJECTED", "SUPERSEDED",
}
NEEDS_DECISION = {"RECOMMENDATION", "ASSUMPTION_REQUIRES_APPROVAL", "CONFLICTING", "OPEN"}
ID_KEYS = ("id", "action_id", "effect_id", "state_id", "step_id")
REF_KEYS = {"affected_requirements", "affected_screens", "superseded_by", "source_ids"}
# Sections whose entries use the shared status vocabulary of the design-contract skill.
# decisions use decision_status (e.g. CONFIRMED); flows use their own maturity words.
STATUS_SECTIONS = {"sources", "roles", "requirements", "business_rules", "calculations",
                   "assumptions", "open_questions", "conflicts", "risks", "accepted_risks"}
# Reference fields that point outside the contract (source snapshots, free text).
EXTERNAL_REF_KEYS = {"evidence_refs", "source_refs"}
ID_SHAPE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Za-z0-9]+)+$")


CONTRACT_BLOCK = "mocketeer-spec"
HANDOFF_BLOCK = "mocketeer-transformation-spec"


class SpecBlocks(HTMLParser):
    """Collect the text of every <script id="<block_id>"> element."""

    def __init__(self, html: str, block_id: str = CONTRACT_BLOCK):
        super().__init__(convert_charrefs=True)
        self.block_id = block_id
        self.blocks: list[list[str]] = []
        self._current: list[str] | None = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == self.block_id:
            self._current = []
            self.blocks.append(self._current)

    def handle_data(self, data):
        if self._current is not None:
            self._current.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self._current = None


class Elements(HTMLParser):
    """Record data-mx-* anchors and raw offsets of <style> blocks and one screen element."""

    def __init__(self, html: str, screen_id: str | None = None):
        super().__init__(convert_charrefs=True)
        self.html = html
        self.line_starts = [0]
        for match in re.finditer("\n", html):
            self.line_starts.append(match.end())
        self.anchors: list[dict] = []
        self.styles: list[tuple[int, int]] = []
        self.screen_id = screen_id
        self.screen_span: tuple[int, int] | None = None
        self._screen: list | None = None  # [tag, depth, start]
        self._style_start: int | None = None
        self.feed(html)
        self.close()

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.line_starts[line - 1] + column

    def _end_of_tag(self, start: int) -> int:
        return self.html.index(">", start) + 1

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        start = self._offset()
        for name, value in attrs:
            if name.startswith("data-mx-") and value:
                line, _ = self.getpos()
                self.anchors.append({"attribute": name, "value": value, "tag": tag,
                                     "element_id": attributes.get("id"), "line": line})
        if tag == "style":
            self._style_start = start
        if self._screen is not None and tag == self._screen[0]:
            self._screen[1] += 1
        elif self._screen is None and self.screen_span is None and attributes.get("data-mx-screen") == self.screen_id:
            self._screen = [tag, 1, start]

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self._screen is not None and tag == self._screen[0]:
            self._screen[1] -= 1
            if self._screen[1] == 0:
                self.screen_span = (self._screen[2], self._end_of_tag(self._offset()))
                self._screen = None

    def handle_endtag(self, tag):
        offset = self._offset()
        if tag == "style" and self._style_start is not None:
            self.styles.append((self._style_start, self._end_of_tag(offset)))
            self._style_start = None
        if self._screen is not None and tag == self._screen[0]:
            self._screen[1] -= 1
            if self._screen[1] == 0:
                self.screen_span = (self._screen[2], self._end_of_tag(offset))
                self._screen = None


def anchors(contract: dict, html: str) -> dict:
    found = Elements(html).anchors
    ids = ids_of(contract)
    unknown = [a for a in found if any(v not in ids for v in a["value"].split())]
    anchored = {v for a in found for v in a["value"].split()}
    screens = [s.get("id") for s in contract.get("screens") or [] if isinstance(s, dict)]
    actions = [a.get("action_id") for s in contract.get("screens") or [] if isinstance(s, dict)
               for a in s.get("actions") or [] if isinstance(a, dict)]
    return {"anchors": found,
            "anchor_values_not_in_contract": unknown,
            "contract_screens_without_anchor": [i for i in screens if i and i not in anchored],
            "contract_actions_without_anchor": [i for i in actions if i and i not in anchored]}


def screen(html: str, screen_id: str) -> str | None:
    parsed = Elements(html, screen_id)
    if parsed.screen_span is None:
        return None
    start, end = parsed.screen_span
    body = html[start:end]
    if not body.lstrip().lower().startswith("<main"):
        body = "<main>\n" + body + "\n</main>"
    styles = "\n".join(html[a:b] for a, b in parsed.styles)
    return ("<!doctype html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n"
            f"<!-- wireframe cut from a MxMocketeer mockup: {screen_id}; the mockup stays authoritative -->\n"
            f"{styles}\n</head>\n<body>\n{body}\n</body>\n</html>\n")


class Unreadable(Exception):
    """The file holds no single parseable contract."""


def load(path: Path, block_id: str = CONTRACT_BLOCK) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    blocks = SpecBlocks(raw.decode("utf-8-sig"), block_id).blocks
    what = "CONTRACT" if block_id == CONTRACT_BLOCK else "HANDOFF"
    if not blocks:
        raise Unreadable(f"NO_{what}: no <script id=\"{block_id}\"> block")
    if len(blocks) > 1:
        raise Unreadable(f"DUPLICATE_{what}: {len(blocks)} {block_id} blocks; exactly one is allowed")
    try:
        contract = json.loads("".join(blocks[0]))
    except json.JSONDecodeError as error:
        raise Unreadable(f"MALFORMED_JSON: {error}") from None
    if not isinstance(contract, dict):
        raise Unreadable("MALFORMED_JSON: contract is not a JSON object")
    return contract, raw


def walk(node, path="$"):
    """Yield (json_path, dict) for every object in the contract."""
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}[{index}]")


def ids_of(contract: dict) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path, obj in walk(contract):
        for key in ID_KEYS:
            value = obj.get(key)
            if isinstance(value, str) and value:
                found.setdefault(value, []).append(path)
    return found


def refs_of(contract: dict):
    """Yield (json_path, key, referenced_id) for every id-shaped reference."""
    for path, obj in walk(contract):
        for key, value in obj.items():
            if key in EXTERNAL_REF_KEYS or not (key.endswith("_ref") or key.endswith("_refs") or key in REF_KEYS):
                continue
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, str) and ID_SHAPE.match(item):
                    yield path, key, item


def status_of(entry: dict):
    return entry.get("status") or entry.get("decision_status")


def check(contract: dict) -> list[dict]:
    findings = []
    version = str(contract.get("schema_version", ""))
    if version not in KNOWN_SCHEMA_VERSIONS:
        findings.append({"code": "UNSUPPORTED_SCHEMA_VERSION", "detail": version or "missing"})
    for keys in REQUIRED:
        node = contract
        for key in keys:
            node = node.get(key) if isinstance(node, dict) else None
        if node is None:
            findings.append({"code": "INCOMPLETE_CONTRACT", "detail": ".".join(keys) + " missing"})
    ids = ids_of(contract)
    for identity, paths in sorted(ids.items()):
        top_level = {p.split("[")[0] for p in paths}
        if len(paths) > 1 and len(top_level) < len(paths):
            findings.append({"code": "DUPLICATE_ID", "detail": f"{identity} at {', '.join(paths)}"})
    for path, key, ref in refs_of(contract):
        if ref not in ids:
            findings.append({"code": "DANGLING_REF", "detail": f"{path}.{key} -> {ref}"})
    for section in sorted(STATUS_SECTIONS):
        for entry in contract.get(section) or []:
            if isinstance(entry, dict) and "status" in entry and entry["status"] not in STATUSES:
                findings.append({"code": "UNKNOWN_STATUS", "detail": f"{section} {entry.get('id', '?')}: {entry['status']}"})
    return findings


def short(value, width=110) -> str:
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    text = " ".join(str(value if value is not None else "").split()).replace("|", "\\|")
    return text if len(text) <= width else text[: width - 1] + "…"


def table(headers, rows) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(short(cell) for cell in row) + " |" for row in rows]
    return lines


def index(contract: dict, findings: list[dict]) -> str:
    mockup = contract.get("mockup", {})
    out = [f"# Mocketeer contract index: {short(mockup.get('id'))} r{short(mockup.get('revision'))}", ""]
    out.append("Generated by `bin/mocketeer-extract.py index`. Facts from the embedded contract only; "
               "the contract and the mocketeer skills stay authoritative.")
    out += ["", "## Mockup", ""]
    out += table(["field", "value"], [(k, mockup.get(k)) for k in (
        "title", "revision", "previous_revision", "lifecycle_status", "refinement_status",
        "active_target", "language", "updated_at", "change_scope")] + [("schema_version", contract.get("schema_version"))])
    assessment = contract.get("assessment") or {}
    functional = assessment.get("functional_verification") or {}
    preservation = contract.get("preservation") or {}
    out += ["", "## Readiness as declared by the contract (an upstream assertion, not acceptance)", ""]
    out += table(["field", "value"], [
        ("prototype_readiness", assessment.get("prototype_readiness")),
        ("development_handoff_readiness", assessment.get("development_handoff_readiness")),
        ("handoff_readiness_reason", assessment.get("handoff_readiness_reason")),
        ("static_contract_verification", functional.get("static_contract_verification")),
        ("evidence_level", functional.get("evidence_level")),
        ("required_consumer_verification", len(functional.get("required_consumer_verification") or [])),
        ("blocking_gaps", len(assessment.get("blocking_gaps") or [])),
        ("preservation.status", preservation.get("status")),
    ])
    out += ["", "## Sections", ""]
    rows = []
    for section, entries in contract.items():
        if isinstance(entries, list):
            counts: dict[str, int] = {}
            for entry in entries:
                if isinstance(entry, dict):
                    key = status_of(entry) or "-"
                    counts[key] = counts.get(key, 0) + 1
            rows.append((section, len(entries), ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))))
    out += table(["section", "entries", "by status"], rows)

    pending = []
    for section, entries in contract.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            status = status_of(entry)
            blocks = entry.get("blocks_implementation") is True
            open_decision = section == "decisions" and entry.get("decision_status") not in (None, "CONFIRMED")
            if status in NEEDS_DECISION or blocks or open_decision or section == "conflicts":
                text = entry.get("question") or entry.get("assumption") or entry.get("topic") or entry.get("goal") or entry.get("rule") or entry.get("description")
                pending.append((entry.get("id", "?"), section, status, "yes" if blocks else "", text))
    out += ["", "## Needs a decision or answer", ""]
    out += table(["id", "section", "status", "blocks implementation", "text"], pending) if pending else ["None declared."]

    def section_table(name, headers, picks):
        entries = [e for e in contract.get(name) or [] if isinstance(e, dict)]
        if entries:
            out.extend(["", f"## {name}", ""])
            out.extend(table(headers, [[pick(e) for pick in picks] for e in entries]))

    section_table("requirements", ["id", "status", "priority", "goal", "screens", "decisions", "ACs"],
                  [lambda e: e.get("id"), status_of, lambda e: e.get("priority"), lambda e: e.get("goal"),
                   lambda e: e.get("screen_refs"), lambda e: e.get("decision_refs"),
                   lambda e: len(e.get("acceptance_criteria") or [])])
    section_table("decisions", ["id", "status", "topic", "decision", "affects"],
                  [lambda e: e.get("id"), status_of, lambda e: e.get("topic"), lambda e: e.get("decision"),
                   lambda e: e.get("affected_requirements")])
    section_table("roles", ["id", "name", "status", "can", "cannot (explicit only)"],
                  [lambda e: e.get("id"), lambda e: e.get("name"), status_of, lambda e: e.get("can"), lambda e: e.get("cannot")])
    section_table("business_rules", ["id", "status", "rule", "scope"],
                  [lambda e: e.get("id"), status_of, lambda e: e.get("rule"), lambda e: e.get("scope_refs")])
    section_table("screens", ["id", "name", "purpose", "actions", "states", "roles"],
                  [lambda e: e.get("id"), lambda e: e.get("name"), lambda e: e.get("purpose"),
                   lambda e: [a.get("action_id") for a in e.get("actions") or [] if isinstance(a, dict)],
                   lambda e: len(e.get("interaction_states") or e.get("states") or []), lambda e: e.get("role_refs")])
    section_table("flows", ["id", "name", "status", "steps", "roles", "requirements"],
                  [lambda e: e.get("id"), lambda e: e.get("name"), status_of, lambda e: len(e.get("steps") or []),
                   lambda e: e.get("role_refs"), lambda e: e.get("req_refs")])
    section_table("permissions", ["id", "role", "capability", "effect", "scope"],
                  [lambda e: e.get("id"), lambda e: e.get("role_ref"), lambda e: e.get("capability"),
                   lambda e: e.get("effect"), lambda e: e.get("scope")])
    for name in ("out_of_scope", "phase2", "platform_boundaries"):
        if contract.get(name):
            out += ["", f"## {name}", ""] + [f"- {short(item)}" for item in contract[name]]
    candidates = contract.get("mendix_candidates")
    if candidates:
        out += ["", "## mendix_candidates (hints; act only on confirmed: true)", ""]
        out += [f"- {key}: {short(value)}" for key, value in candidates.items()]
    out += ["", "## Structural check", ""]
    out += table(["code", "detail"], [(f["code"], f["detail"]) for f in findings]) if findings else ["Clean."]
    return "\n".join(out) + "\n"


def get(contract: dict, identity: str) -> dict:
    hits = [{"path": path, "element": obj} for path, obj in walk(contract)
            if any(obj.get(key) == identity for key in ID_KEYS)]
    referenced_by = [{"path": path, "field": key} for path, key, ref in refs_of(contract) if ref == identity]
    return {"id": identity, "found": hits, "referenced_by": referenced_by}


def elements_by_id(contract: dict) -> dict[str, tuple[str, dict]]:
    """id -> (top-level section, element) for every element carrying an id."""
    found = {}
    for path, obj in walk(contract):
        for key in ID_KEYS:
            value = obj.get(key)
            if isinstance(value, str) and value and value not in found:
                section = path[2:].split("[")[0].split(".")[0] if path != "$" else "$"
                found[value] = (section, obj)
    return found


def diff(old: dict, new: dict) -> dict:
    before, after = elements_by_id(old), elements_by_id(new)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(i for i in set(before) & set(after)
                     if json.dumps(before[i][1], sort_keys=True) != json.dumps(after[i][1], sort_keys=True))
    declared_text = json.dumps({k: new.get(k) for k in ("revision_delta", "preservation", "revision_history")})
    declared = [i for i in removed if i in declared_text]
    superseding = {ref for _, key, ref in refs_of(new) if key in ("superseded_by", "replacement_ref", "replacement_refs")}
    undeclared = [i for i in removed if i not in declared and i not in superseding]

    def name_of(element):
        return element.get("name") or element.get("title") or element.get("label")

    renames = []
    for gone in removed:
        section, element = before[gone]
        for new_id in added:
            new_section, new_element = after[new_id]
            if section == new_section and name_of(element) and name_of(element) == name_of(new_element):
                renames.append({"old": gone, "new": new_id, "section": section, "name": name_of(element)})
    by_section: dict[str, dict[str, list[str]]] = {}
    for label, ids, source in (("added", added, after), ("removed", removed, before), ("changed", changed, after)):
        for identity in ids:
            by_section.setdefault(source[identity][0], {}).setdefault(label, []).append(identity)
    return {
        "old": {"id": (old.get("mockup") or {}).get("id"), "revision": (old.get("mockup") or {}).get("revision")},
        "new": {"id": (new.get("mockup") or {}).get("id"), "revision": (new.get("mockup") or {}).get("revision")},
        "by_section": by_section,
        "removed_declared_by_new_revision": declared,
        "removed_undeclared": undeclared,
        "possible_renamed_stable_ids": renames,
    }


def safe_name(value) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(value)) or "unnamed"


def extract(path: Path, contract: dict, raw: bytes, out_root: Path) -> tuple[int, str]:
    mockup = contract.get("mockup") or {}
    if "id" not in mockup or "revision" not in mockup:
        return 1, "refused: mockup.id and mockup.revision are required to store a contract"
    target = out_root / safe_name(mockup["id"]) / f"r{safe_name(mockup['revision'])}"
    source_name = "source" + (path.suffix.lower() if path.suffix.lower() in (".html", ".htm", ".txt") else ".html")
    source_sha = hashlib.sha256(raw).hexdigest()
    manifest_path = target / "manifest.json"
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing.get("source_sha256") == source_sha:
            return 0, f"unchanged: {target} already holds this exact source"
        return 3, (f"refused: {target} already holds revision {mockup['revision']} with different bytes. "
                   "A changed mockup needs a new revision from MxMocketeer; stored sources are immutable.")
    findings = check(contract)
    contract_text = json.dumps(contract, indent=2, ensure_ascii=False) + "\n"
    target.mkdir(parents=True, exist_ok=False)
    (target / source_name).write_bytes(raw)
    (target / "contract.json").write_text(contract_text, encoding="utf-8")
    (target / "index.md").write_text(index(contract, findings), encoding="utf-8")
    manifest = {
        "mockup_id": mockup["id"], "revision": mockup["revision"],
        "schema_version": contract.get("schema_version"),
        "source_file": source_name, "source_sha256": source_sha,
        "contract_sha256": hashlib.sha256(contract_text.encode("utf-8")).hexdigest(),
        "structural_check": "CLEAN" if not findings else f"{len(findings)} findings (see index.md)",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 0, f"stored: {target}"


ACCEPTABLE = {"PROPOSED"}


def accept(contract: dict, raw: bytes, store: Path, decision: str) -> tuple[int, str]:
    mockup = contract.get("mockup") or {}
    if "id" not in mockup or "revision" not in mockup:
        return 1, "refused: mockup.id and mockup.revision are required"
    if not decision.strip():
        return 1, "refused: --decision must name the PROJECT.md decision row the user confirmed"
    home = store / safe_name(mockup["id"])
    manifest_path = home / f"r{safe_name(mockup['revision'])}" / "manifest.json"
    if not manifest_path.exists():
        return 1, f"refused: revision {mockup['revision']} is not stored yet; run extract first"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sha = hashlib.sha256(raw).hexdigest()
    if manifest.get("source_sha256") != sha:
        return 1, f"refused: {manifest_path.parent} holds other bytes than this file"
    lifecycle, status = mockup.get("lifecycle_status"), mockup.get("refinement_status")
    if not (lifecycle == "SOURCE" or status in ACCEPTABLE):
        return 1, f"refused: refinement_status is {status!r}; only a PROPOSED revision (or a SOURCE) can be accepted"
    active_path = home / "ACTIVE.json"
    previous = json.loads(active_path.read_text(encoding="utf-8")) if active_path.exists() else {}
    if previous.get("source_sha256") == sha:
        return 0, f"unchanged: revision {mockup['revision']} is already the active target"
    record = {
        "mockup_id": mockup["id"], "active_revision": mockup["revision"], "source_sha256": sha,
        "accepted_by_decision": decision.strip(),
        "superseded_revision": previous.get("active_revision"),
        "history": previous.get("history", []) + ([{k: previous[k] for k in ("active_revision", "accepted_by_decision")}]
                                                   if previous else []),
    }
    active_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0, f"active target: {mockup['id']} r{mockup['revision']} ({active_path})"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "index", "get", "anchors", "screen", "diff", "handoff", "extract", "accept"):
        command = sub.add_parser(name)
        command.add_argument("file", type=Path)
        if name == "diff":
            command.add_argument("new_file", type=Path)
        if name == "handoff":
            command.add_argument("--out", type=Path, required=True)
        if name == "get":
            command.add_argument("id")
        if name == "screen":
            command.add_argument("screen_id")
            command.add_argument("--out", type=Path, required=True)
        if name == "check":
            command.add_argument("--json", action="store_true")
        if name == "extract":
            command.add_argument("--out", type=Path, required=True)
        if name == "accept":
            command.add_argument("--store", type=Path, required=True)
            command.add_argument("--decision", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "handoff":
            spec, _ = load(args.file, HANDOFF_BLOCK)
            if args.out.exists():
                print(f"refused: {args.out} exists; choose a new file", file=sys.stderr)
                return 3
            args.out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"written: {args.out}")
            return 0
        contract, raw = load(args.file)
        if args.command == "diff":
            newer, _ = load(args.new_file)
            result = diff(contract, newer)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 1 if result["removed_undeclared"] or result["possible_renamed_stable_ids"] else 0
    except Unreadable as error:
        print(str(error), file=sys.stderr)
        return 2
    except OSError as error:
        print(f"UNREADABLE_FILE: {error}", file=sys.stderr)
        return 2
    if args.command == "check":
        findings = check(contract)
        if args.json:
            print(json.dumps({"findings": findings}, indent=2))
        else:
            print("\n".join(f"{f['code']}: {f['detail']}" for f in findings) or "CLEAN")
        return 1 if findings else 0
    if args.command == "index":
        sys.stdout.write(index(contract, check(contract)))
        return 0
    if args.command == "get":
        result = get(contract, args.id)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["found"] else 1
    if args.command == "anchors":
        result = anchors(contract, raw.decode("utf-8-sig"))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if result["anchor_values_not_in_contract"] else 0
    if args.command == "screen":
        page = screen(raw.decode("utf-8-sig"), args.screen_id)
        if page is None:
            print(f"NO_SCREEN: no element with data-mx-screen=\"{args.screen_id}\"", file=sys.stderr)
            return 1
        if args.out.exists() and args.out.read_text(encoding="utf-8") != page:
            print(f"refused: {args.out} exists with other content; remove it deliberately first", file=sys.stderr)
            return 3
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(page, encoding="utf-8")
        print(f"written: {args.out}")
        return 0
    if args.command == "accept":
        code, message = accept(contract, raw, args.store, args.decision)
    else:
        code, message = extract(args.file, contract, raw, args.out)
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
