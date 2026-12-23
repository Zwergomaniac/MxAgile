#!/usr/bin/env python3
"""Compare MxMocketeer mockup variants: same requirements, different UX.

A comparison set (design/mockups/compare/<set>/compare-set.json) names a base mockup revision
and two or more variants of it (each its own mockup.id with mockup.variant_of = the base; the
base itself may be one of them). Revisions of ONE mockup are not variants: use
`mocketeer-extract.py diff` for those.

  mocketeer-compare.py check SET [--store design/mockups] [--strict] [--json]
      variants readable, all from the same base, requirements unchanged against the base,
      pinned revisions current, at most one variant accepted; plus how every screen maps to
      every other variant. Exit 0 no errors, 1 errors (with --strict also warnings), 2 unreadable.
  mocketeer-compare.py build SET --out DIR [--store design/mockups]
      writes DIR/compare.html (switch variants, stay on the corresponding screen and role),
      DIR/matrix.html (requirements x variants, extra screens, unsure matches, flows) and one
      folder per variant: a COPY of the mockup with its local assets and a small bridge script.
      The source mockups are never modified. Refuses when check has errors.

Screens are matched by requirement overlap (screen refs, its actions, flow steps on it, and
requirements that name the screen), then by equal screen id, then by equal name. Matches from
ids or names alone are marked as hints, never as certain. The set file may fix matches and mark
screens that intentionally have no counterpart. Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import html as htmlmod
import importlib.util
import json
import re
import shutil
import sys
from html.parser import HTMLParser
from pathlib import Path

BUILD_MARKER = ".mx-compare-build"
REQ_FIELDS = ("goal", "why", "acceptance_criteria", "status", "priority")


def load_extract():
    spec = importlib.util.spec_from_file_location("mocketeer_extract", Path(__file__).with_name("mocketeer-extract.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MX = load_extract()


class SetError(Exception):
    """The set file itself cannot be used."""


# ---------------------------------------------------------------- reading


def read_set(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SetError(f"unreadable set file {path}: {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("variants"), list) or len(data["variants"]) < 2:
        raise SetError("a set needs \"variants\": a list of at least two {label, path}")
    base = data.get("base")
    if not (isinstance(base, dict) and base.get("mockup_id") and isinstance(base.get("revision"), int)):
        raise SetError("a set needs \"base\": {\"mockup_id\": <id>, \"revision\": <integer>}")
    return data


def norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def screen_requirements(contract: dict) -> dict[str, set[str]]:
    """screen id -> requirement ids the screen realises.

    The screen's own links count first: its requirement_refs, its actions' req_refs and the flow
    steps on it. requirements[].screen_refs count only for screens without own links, because a
    variant inherits its requirements, screen_refs included, from the base and so from the base's
    layout.
    """
    found: dict[str, set[str]] = {}
    for screen in contract.get("screens") or []:
        refs = set(screen.get("requirement_refs") or screen.get("req_refs") or [])
        for action in screen.get("actions") or []:
            refs.update(action.get("req_refs") or action.get("requirement_refs") or [])
        found[screen.get("id")] = refs
    for flow in contract.get("flows") or []:
        for step in flow.get("steps") or []:
            if step.get("screen_ref"):
                found.setdefault(step["screen_ref"], set()).update(step.get("req_refs") or flow.get("req_refs") or [])
    fallback: dict[str, set[str]] = {}
    for requirement in contract.get("requirements") or []:
        for screen_id in requirement.get("screen_refs") or []:
            fallback.setdefault(screen_id, set()).add(requirement.get("id"))
    for screen_id, refs in fallback.items():
        if not found.get(screen_id):
            found[screen_id] = refs
    return found


def load_variants(data: dict, set_dir: Path) -> list[dict]:
    variants = []
    for entry in data["variants"]:
        if not isinstance(entry, dict) or not entry.get("label") or not entry.get("path"):
            raise SetError("every variant needs \"label\" and \"path\"")
        path = (set_dir / entry["path"]).resolve()
        try:
            contract, raw = MX.load(path)
        except (MX.Unreadable, OSError) as error:
            raise SetError(f"variant {entry['label']}: {path}: {error}") from None
        mockup = contract.get("mockup") or {}
        reqs = screen_requirements(contract)
        screens = [{"id": s.get("id"), "name": s.get("name") or s.get("id"), "roles": list(s.get("role_refs") or []),
                    "reqs": sorted(r for r in reqs.get(s.get("id"), set()) if r)}
                   for s in contract.get("screens") or [] if s.get("id")]
        variants.append({
            "label": str(entry["label"]), "path": path, "raw": raw, "contract": contract,
            "status": entry.get("status", "candidate"),
            "id": mockup.get("id"), "revision": mockup.get("revision"), "title": mockup.get("title") or mockup.get("id"),
            "variant_of": mockup.get("variant_of"), "screens": screens,
            "roles": [r.get("id") for r in contract.get("roles") or [] if r.get("id")],
        })
    return variants


# ---------------------------------------------------------------- matching


def match_screen(screen: dict, target: dict, fixed: dict, intended_none: dict) -> dict:
    """How one screen of a variant corresponds to the screens of another variant."""
    key = f"{screen['id']}"
    if key in fixed:
        ids = fixed[key]
        return {"kind": "SAME" if len(ids) == 1 else "SPLIT", "confidence": "fixed", "signal": "set file",
                "targets": [{"id": i, "coverage": None} for i in ids]}
    if screen["id"] in intended_none:
        return {"kind": "NONE", "confidence": "fixed", "signal": "set file",
                "reason": intended_none[screen["id"]], "targets": []}
    own = set(screen["reqs"])
    by_id = {s["id"]: s for s in target["screens"]}
    if own:
        candidates = []
        for other in target["screens"]:
            overlap = own & set(other["reqs"])
            if overlap:
                candidates.append((len(overlap), other["id"] == screen["id"], -len(other["reqs"]), other))
        candidates.sort(key=lambda c: (c[0], c[1], c[2]), reverse=True)
        if candidates:
            full = [c for c in candidates if own <= set(c[3]["reqs"])]
            if full:
                best = sorted(full, key=lambda c: (c[1], c[2]), reverse=True)[0][3]
                kind = "SAME" if set(best["reqs"]) == own else "MERGED"
                others = [c[3] for c in candidates if c[3] is not best]
                return {"kind": kind, "confidence": "requirements", "signal": "requirements",
                        "targets": [{"id": best["id"], "coverage": 1.0}]
                        + [{"id": o["id"], "coverage": round(len(own & set(o["reqs"])) / len(own), 2), "also": True}
                           for o in others]}
            covered: set[str] = set()
            parts, rest = [], []
            for c in candidates:  # greedy: the smallest set of screens that covers what can be covered
                gain = (own & set(c[3]["reqs"])) - covered
                (parts if gain else rest).append(c)
                covered |= gain
            kind = "SPLIT" if covered == own and len(parts) > 1 else "PARTIAL"
            return {"kind": kind, "confidence": "requirements", "signal": "requirements",
                    "coverage": round(len(covered) / len(own), 2),
                    "targets": [{"id": c[3]["id"], "coverage": round(c[0] / len(own), 2)} for c in parts]
                    + [{"id": c[3]["id"], "coverage": round(c[0] / len(own), 2), "also": True} for c in rest]}
    if screen["id"] in by_id:
        return {"kind": "SAME", "confidence": "hint", "signal": "same screen id",
                "targets": [{"id": screen["id"], "coverage": None}]}
    named = [s for s in target["screens"] if norm(s["name"]) and norm(s["name"]) == norm(screen["name"])]
    if named:
        return {"kind": "SAME", "confidence": "hint", "signal": "same name",
                "targets": [{"id": s["id"], "coverage": None} for s in named]}
    return {"kind": "NONE", "confidence": "requirements" if own else "no data",
            "signal": "no shared requirement" if own else "screen has no requirement refs, no equal id or name",
            "targets": []}


def fixed_maps(data: dict) -> tuple[dict, dict]:
    """(fixed[(from_label, to_label)][screen] = [ids], none[label][screen] = reason)."""
    fixed: dict[tuple[str, str], dict[str, list[str]]] = {}
    for mapping in data.get("mappings") or []:
        source_label, source_id = str(mapping.get("from", ":")).split(":", 1)
        for target in mapping.get("to") or []:
            target_label, target_id = str(target).split(":", 1)
            fixed.setdefault((source_label, target_label), {}).setdefault(source_id, []).append(target_id)
            reverse = fixed.setdefault((target_label, source_label), {})
            if source_id not in reverse.setdefault(target_id, []):
                reverse[target_id].append(source_id)
    none: dict[str, dict[str, str]] = {}
    for entry in data.get("no_counterpart") or []:
        label, screen_id = str(entry.get("screen", ":")).split(":", 1)
        none.setdefault(label, {})[screen_id] = entry.get("reason") or "intended"
    return fixed, none


def all_matches(variants: list[dict], data: dict) -> dict:
    fixed, none = fixed_maps(data)
    result = {}
    for source in variants:
        for target in variants:
            if source is target:
                continue
            pair = (source["label"], target["label"])
            result[f"{source['label']}>{target['label']}"] = {
                s["id"]: match_screen(s, target, fixed.get(pair, {}), none.get(source["label"], {}))
                for s in source["screens"]}
    return result


# ---------------------------------------------------------------- checking


def stored_revisions(store: Path | None, mockup_id) -> list[int]:
    if store is None or not mockup_id:
        return []
    revs = []
    for manifest in (store / MX.safe_name(mockup_id)).glob("r*/manifest.json"):
        try:
            revs.append(int(json.loads(manifest.read_text(encoding="utf-8"))["revision"]))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            continue
    return sorted(revs)


def stored_contract(store: Path | None, mockup_id, revision) -> dict | None:
    if store is None:
        return None
    path = store / MX.safe_name(mockup_id) / f"r{MX.safe_name(revision)}" / "contract.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def requirement_delta(base: dict, other: dict) -> dict:
    def index(contract):
        return {r.get("id"): {k: r.get(k) for k in REQ_FIELDS} for r in contract.get("requirements") or [] if r.get("id")}
    a, b = index(base), index(other)
    return {"missing": sorted(set(a) - set(b)), "extra": sorted(set(b) - set(a)),
            "changed": sorted(i for i in set(a) & set(b) if json.dumps(a[i], sort_keys=True) != json.dumps(b[i], sort_keys=True))}


def check(data: dict, variants: list[dict], store: Path | None) -> dict:
    errors, warnings, notes = [], [], []
    base_id, base_rev = data["base"]["mockup_id"], data["base"]["revision"]
    labels = [v["label"] for v in variants]
    for label in sorted({l for l in labels if labels.count(l) > 1}):
        errors.append({"code": "DUPLICATE_LABEL", "detail": label})
    ids = [v["id"] for v in variants]
    for identity in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append({"code": "SAME_LINE", "detail": f"{identity} appears twice: revisions of one mockup are not variants; "
                                                     "compare them with mocketeer-extract.py diff"})
    base_contract = None
    for v in variants:
        for finding in MX.check(v["contract"]):
            target = errors if finding["code"] in ("MALFORMED_VARIANT_OF", "INCOMPLETE_CONTRACT") else warnings
            target.append({"code": finding["code"], "detail": f"{v['label']}: {finding['detail']}"})
        if v["id"] == base_id:
            if v["revision"] != base_rev:
                errors.append({"code": "BASE_MISMATCH", "detail": f"{v['label']} is the base line at r{v['revision']}, "
                                                                 f"the set's base is r{base_rev}"})
            else:
                base_contract = v["contract"]
        else:
            origin = v["variant_of"] or {}
            if (origin.get("mockup_id"), origin.get("revision")) != (base_id, base_rev):
                errors.append({"code": "BASE_MISMATCH", "detail": f"{v['label']} ({v['id']}) has variant_of "
                                                                 f"{origin or 'missing'}, the set's base is {base_id}@r{base_rev}"})
        newer = [r for r in stored_revisions(store, v["id"]) if isinstance(v["revision"], int) and r > v["revision"]]
        if newer:
            warnings.append({"code": "NEWER_REVISION", "detail": f"{v['label']} ({v['id']}): set compares r{v['revision']}, "
                                                                f"r{newer[-1]} is stored"})
    if base_contract is None:
        base_contract = stored_contract(store, base_id, base_rev)
    if base_contract is None:
        notes.append(f"base {base_id}@r{base_rev} is neither a variant of the set nor stored"
                     + ("" if store else " (no --store given)") + ": requirements not checked against it")
    else:
        for v in variants:
            delta = requirement_delta(base_contract, v["contract"])
            for kind in ("missing", "extra", "changed"):
                if delta[kind]:
                    warnings.append({"code": f"REQUIREMENTS_{kind.upper()}",
                                     "detail": f"{v['label']}: {', '.join(delta[kind][:12])}"
                                               + (f" (+{len(delta[kind]) - 12})" if len(delta[kind]) > 12 else "")})
        newer_base = [r for r in stored_revisions(store, base_id) if r > base_rev]
        latest = stored_contract(store, base_id, newer_base[-1]) if newer_base else None
        if latest is not None:
            delta = requirement_delta(base_contract, latest)
            changed = delta["missing"] + delta["extra"] + delta["changed"]
            warnings.append({"code": "BASE_NEWER", "detail": f"base is r{base_rev}, r{newer_base[-1]} is stored"
                             + (f"; requirements differ: {', '.join(changed[:12])}. Variants need a revision with "
                                "these requirements before a fair comparison" if changed else "; requirements unchanged")})
    if store is None:
        notes.append("no --store: newer revisions and accepted targets not checked")
    else:
        accepted = [v for v in variants if (store / MX.safe_name(v["id"]) / "ACTIVE.json").is_file()]
        if len(accepted) > 1:
            errors.append({"code": "MULTIPLE_ACTIVE", "detail": "accepted as build target: "
                           + ", ".join(f"{v['label']} ({v['id']})" for v in accepted) + "; at most one variant of a set"})
        for v in variants:
            if v["status"] == "chosen" and v not in accepted:
                warnings.append({"code": "CHOSEN_NOT_ACCEPTED", "detail": f"{v['label']}: chosen in the set, not accepted yet"})
            if v in accepted and v["status"] not in ("chosen", "candidate") and v["id"] != base_id:
                warnings.append({"code": "ACCEPTED_NOT_CHOSEN", "detail": f"{v['label']}: accepted but marked {v['status']}"})
    if sum(1 for v in variants if v["status"] == "chosen") > 1:
        errors.append({"code": "MULTIPLE_CHOSEN", "detail": "more than one variant has status chosen"})
    for v in variants:
        if v["status"] not in ("candidate", "chosen", "not_chosen"):
            warnings.append({"code": "UNKNOWN_STATUS", "detail": f"{v['label']}: {v['status']}"})
    fixed, none = fixed_maps(data)
    known = {v["label"]: {s["id"] for s in v["screens"]} for v in variants}
    for (a, b), mapping in fixed.items():
        for source_id, targets in mapping.items():
            for label, identity in [(a, source_id)] + [(b, t) for t in targets]:
                if identity not in known.get(label, set()):
                    errors.append({"code": "UNKNOWN_SCREEN", "detail": f"set file names {label}:{identity}"})
    for label, screens in none.items():
        for identity in screens:
            if identity not in known.get(label, set()):
                errors.append({"code": "UNKNOWN_SCREEN", "detail": f"set file names {label}:{identity}"})
    matches = all_matches(variants, data)
    unsure = sorted(f"{pair.replace('>', ' to ')}: {sid} ({m['signal']})" for pair, ms in matches.items()
                    for sid, m in ms.items() if m["confidence"] in ("hint", "no data"))
    # de-duplicate the error list (mappings are stored in both directions)
    errors = [dict(t) for t in {tuple(sorted(e.items())) for e in errors}]
    return {"errors": sorted(errors, key=lambda e: (e["code"], e["detail"])), "warnings": warnings, "notes": notes,
            "matches": matches, "unsure": unsure}


# ---------------------------------------------------------------- building


class Assets(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.refs = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ("src", "href"):
            value = attrs.get(key)
            if value and tag in ("script", "link", "img", "source", "video", "audio", "image", "use"):
                self.refs.append(value)


def local_ref(ref: str) -> str | None:
    ref = ref.split("#", 1)[0].split("?", 1)[0].strip()
    if not ref or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", ref) or ref.startswith("//"):
        return None
    return ref


def copy_variant(variant: dict, target: Path, warnings: list) -> None:
    source_dir = variant["path"].parent
    text = variant["raw"].decode("utf-8-sig")
    parser = Assets()
    parser.feed(text)
    queue, seen = [r for r in (local_ref(r) for r in parser.refs) if r], set()
    while queue:
        ref = queue.pop()
        if ref in seen:
            continue
        seen.add(ref)
        source = (source_dir / ref).resolve()
        if source_dir.resolve() not in source.parents:
            warnings.append({"code": "ASSET_OUTSIDE", "detail": f"{variant['label']}: {ref} lies outside the mockup folder; not copied"})
            continue
        if not source.is_file():
            warnings.append({"code": "ASSET_MISSING", "detail": f"{variant['label']}: {ref} not found"})
            continue
        destination = target / source.relative_to(source_dir.resolve())
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        if source.suffix.lower() == ".css":
            for inner in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", source.read_text(encoding="utf-8", errors="replace")):
                inner = local_ref(inner)
                if inner:
                    queue.append(str(Path(ref).parent / inner))
    target.mkdir(parents=True, exist_ok=True)
    bridge = BRIDGE.replace("__LABEL__", json.dumps(variant["label"]))
    marker = text.lower().rfind("</body>")
    page = text[:marker] + bridge + text[marker:] if marker >= 0 else text + bridge
    (target / "index.html").write_text(page, encoding="utf-8")


BRIDGE = """<script id="mx-compare-bridge">
/* Added by mocketeer-compare.py to this COPY only. Shows a screen on request, reports the current one. */
(function () {
  var label = __LABEL__;
  function screens() { return Array.prototype.slice.call(document.querySelectorAll('[data-mx-screen]')); }
  function shown(el) {
    var s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) === 0 || el.hidden) return false;
    return r.width > 0 && r.height > 0 && r.right > 1 && r.bottom > 1 && r.left < innerWidth - 1 && r.top < innerHeight - 1;
  }
  function current() {
    var visible = screens().filter(shown);
    var leaf = visible.filter(function (el) { return !visible.some(function (o) { return o !== el && el.contains(o); }); });
    return leaf.length ? leaf[0].getAttribute('data-mx-screen') : null;
  }
  function roleName(roleId) { return String(roleId || '').replace(/^ROLE-/, '').toLowerCase(); }
  function fallback(el) {
    screens().forEach(function (s) {
      if (s !== el && !s.contains(el) && !el.contains(s) && !s.hidden) {
        s.hidden = true; s.setAttribute('data-mx-compare-hidden', ''); s.classList.remove('screen--active', 'active');
      }
    });
    for (var p = el; p && p !== document.body; p = p.parentElement) { p.hidden = false; }
    el.classList.add('screen--active', 'active');
    if (el.style.display === 'none') el.style.display = '';
  }
  var request = 0;
  function show(id, role, done) {
    var mine = ++request;
    var el = document.querySelector('[data-mx-screen="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
    if (!el) return done('missing');
    document.querySelectorAll('[data-mx-compare-hidden]').forEach(function (s) { s.hidden = false; s.removeAttribute('data-mx-compare-hidden'); });
    var hook = window.mocketeer && window.mocketeer.showScreen;
    if (typeof hook === 'function') { try { hook(id, role || null); return done('hook'); } catch (e) {} }
    // a top-level `const app = ...` is a global binding but not a window property
    var api = (typeof app !== 'undefined' && app) || window.app;
    if (api && typeof api.navigate === 'function' && el.id) {
      try {
        if (role && typeof api.switchRole === 'function') api.switchRole(roleName(role));
        api.navigate(el.id);
        // the mockup may animate the change: give it time before falling back
        return setTimeout(function () {
          if (mine !== request) return done('superseded');
          if (current() === id) { done('app.navigate'); } else { fallback(el); done('fallback'); }
        }, 600);
      } catch (e) {}
    }
    fallback(el);
    done('fallback');
  }
  function tell(message) { message.mxCompare = message.mxCompare || 'here'; message.label = label; parent.postMessage(message, '*'); }
  addEventListener('message', function (event) {
    var d = event.data || {};
    if (d.mxCompare === 'show') {
      show(d.screen, d.role, function (how) {
        setTimeout(function () { tell({ mxCompare: 'shown', screen: d.screen, how: how, current: current() }); }, 50);
      });
    } else if (d.mxCompare === 'where') {
      tell({ current: current() });
    }
  });
  var last;
  setInterval(function () { var c = current(); if (c !== last) { last = c; tell({ current: c }); } }, 300);
})();
</script>
"""


def esc(value) -> str:
    return htmlmod.escape(str(value if value is not None else ""))


def page_data(data: dict, variants: list[dict], result: dict) -> dict:
    return {
        "title": data.get("title") or f"Variants of {data['base']['mockup_id']}",
        "base": data["base"],
        "variants": [{"label": v["label"], "id": v["id"], "revision": v["revision"], "title": v["title"],
                      "status": v["status"], "screens": v["screens"], "roles": v["roles"]} for v in variants],
        "matches": result["matches"],
    }


def compare_html(payload: dict) -> str:
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    frames = "".join(f'<iframe data-label="{esc(v["label"])}" src="{esc(v["label"])}/index.html" title="Variant {esc(v["label"])}" hidden></iframe>'
                     for v in payload["variants"])
    return COMPARE_PAGE.replace("__TITLE__", esc(payload["title"])).replace("__FRAMES__", frames).replace("__DATA__", blob)


COMPARE_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title>
<style>
html,body{margin:0;height:100%;font:14px/1.4 system-ui,sans-serif;color:#1d2430}
body{display:flex;flex-direction:column}
header{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:8px 12px;background:#f3f5f8;border-bottom:1px solid #c9ced6}
header h1{font-size:15px;margin:0 12px 0 0}
label{display:flex;gap:6px;align-items:center}
select,button{font:inherit;padding:4px 8px}
#notice{padding:6px 12px;background:#fff4d6;border-bottom:1px solid #e6d79a;display:none}
#notice.ok{background:#e3f4e8;border-color:#a9d8b6}
#notice button{margin-left:6px}
main{flex:1;position:relative}
iframe{position:absolute;inset:0;width:100%;height:100%;border:0}
</style></head><body>
<header><h1>__TITLE__</h1>
<label>Variant <select id="variant"></select></label>
<label>Screen <select id="screen"></select></label>
<label>Role <select id="role"></select></label>
<a href="matrix.html" target="_blank">Matrix</a></header>
<div id="notice" role="status"></div>
<main>__FRAMES__</main>
<script type="application/json" id="mx-compare-data">__DATA__</script>
<script>
(function () {
  var D = JSON.parse(document.getElementById('mx-compare-data').textContent);
  var byLabel = {}; D.variants.forEach(function (v) { byLabel[v.label] = v; });
  var frames = {}; document.querySelectorAll('iframe').forEach(function (f) { frames[f.dataset.label] = f; });
  var state = { variant: D.variants[0].label, screen: {}, role: null };
  var $v = document.getElementById('variant'), $s = document.getElementById('screen'), $r = document.getElementById('role'), $n = document.getElementById('notice');
  D.variants.forEach(function (v) { $v.add(new Option(v.label + ' · ' + v.title + ' (' + v.id + ' r' + v.revision + (v.status !== 'candidate' ? ', ' + v.status.replace('_', ' ') : '') + ')', v.label)); });
  function name(label, id) { var s = (byLabel[label].screens.filter(function (x) { return x.id === id; })[0]); return s ? s.name + ' (' + id + ')' : id; }
  function fillScreens() {
    var v = byLabel[state.variant]; $s.innerHTML = '';
    v.screens.forEach(function (s) { $s.add(new Option(s.name + ' (' + s.id + ')', s.id)); });
    if (state.screen[state.variant]) $s.value = state.screen[state.variant];
    var roles = v.roles.length ? v.roles : []; $r.innerHTML = ''; $r.add(new Option('(as is)', ''));
    roles.forEach(function (r) { $r.add(new Option(r, r)); });
    if (state.role && roles.indexOf(state.role) >= 0) $r.value = state.role;
  }
  function post(label, screen) {
    state.screen[label] = screen;
    frames[label].contentWindow.postMessage({ mxCompare: 'show', screen: screen, role: state.role }, '*');
  }
  function notice(html, ok) { $n.innerHTML = html; $n.className = ok ? 'ok' : ''; $n.style.display = html ? 'block' : 'none'; }
  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  var KIND = { SAME: 'same screen', MERGED: 'combined with more content', SPLIT: 'split across several screens', PARTIAL: 'partly covered' };
  function switchTo(label) {
    var from = state.variant, screen = state.screen[from];
    show(label);
    if (!screen || from === label) { notice(''); return; }
    var m = (D.matches[from + '>' + label] || {})[screen];
    if (!m || m.kind === 'NONE') {
      notice('No counterpart in ' + esc(label) + ' for ' + esc(name(from, screen)) + (m && m.reason ? ' — ' + esc(m.reason) : '') +
             (m ? ' <small>(' + esc(m.signal) + ')</small>' : '') + '. ' + esc(label) + ' stays where it was.');
      return;
    }
    var main = m.targets.filter(function (t) { return !t.also; });
    var hint = m.confidence === 'hint' ? ' <strong>unsure: ' + esc(m.signal) + '</strong>' : '';
    if (main.length === 1) {
      post(label, main[0].id); fillScreens();
      var also = m.targets.filter(function (t) { return t.also; });
      notice(esc(name(from, screen)) + ' → ' + esc(name(label, main[0].id)) + ': ' + KIND[m.kind] + hint +
             (also.length ? '. Also on: ' + also.map(function (t) { return chooser(label, t); }).join('') : ''), m.confidence !== 'hint');
    } else {
      post(label, main[0].id); fillScreens();
      notice(esc(name(from, screen)) + ' is ' + KIND[m.kind] + ' in ' + esc(label) + hint + ': ' +
             main.map(function (t) { return chooser(label, t); }).join('') +
             (m.targets.length > main.length ? ' Also on: ' + m.targets.filter(function (t) { return t.also; }).map(function (t) { return chooser(label, t); }).join('') : ''));
    }
  }
  function chooser(label, t) {
    return '<button type="button" data-go="' + esc(t.id) + '">' + esc(name(label, t.id)) + (t.coverage != null ? ' · ' + Math.round(t.coverage * 100) + '%' : '') + '</button>';
  }
  function show(label) {
    state.variant = label; $v.value = label;
    Object.keys(frames).forEach(function (k) { frames[k].hidden = k !== label; });
    fillScreens();
  }
  $n.addEventListener('click', function (e) { var id = e.target.getAttribute && e.target.getAttribute('data-go'); if (id) { post(state.variant, id); fillScreens(); } });
  $v.addEventListener('change', function () { switchTo($v.value); });
  $s.addEventListener('change', function () { post(state.variant, $s.value); notice(''); });
  $r.addEventListener('change', function () { state.role = $r.value || null; if (state.screen[state.variant]) post(state.variant, state.screen[state.variant]); });
  addEventListener('message', function (e) {
    var d = e.data || {}; if (!d.mxCompare || !byLabel[d.label]) return;
    if (d.current) { state.screen[d.label] = d.current; if (d.label === state.variant && $s.value !== d.current) $s.value = d.current; }
    document.body.setAttribute('data-last-' + d.label, (d.how || 'here') + ':' + (d.current || ''));
  });
  window.mxCompare = { state: state, switchTo: switchTo, show: function (screen) { post(state.variant, screen); fillScreens(); } };
  show(state.variant);
})();
</script></body></html>
"""


def matrix_html(data: dict, variants: list[dict], result: dict) -> str:
    base_reqs = []
    seen = set()
    for v in variants:
        for r in v["contract"].get("requirements") or []:
            if r.get("id") and r["id"] not in seen:
                seen.add(r["id"])
                base_reqs.append((r["id"], r.get("title") or r.get("goal") or ""))
    head = "".join(f"<th>{esc(v['label'])}<br><small>{esc(v['id'])} r{esc(v['revision'])}</small></th>" for v in variants)
    rows = []
    for rid, text in base_reqs:
        cells = []
        for v in variants:
            own = {r.get("id") for r in v["contract"].get("requirements") or []}
            on = [s["name"] for s in v["screens"] if rid in s["reqs"]]
            cell = ", ".join(esc(n) for n in on) if on else ("<em>not in this variant</em>" if rid not in own else "—")
            cells.append(f"<td class=\"{'gap' if not on else ''}\">{cell}</td>")
        rows.append(f"<tr><th>{esc(rid)}<br><small>{esc(str(text)[:90])}</small></th>{''.join(cells)}</tr>")
    extras = []
    for v in variants:
        items = []
        for s in v["screens"]:
            missing = [o["label"] for o in variants if o is not v
                       and result["matches"][f"{v['label']}>{o['label']}"][s["id"]]["kind"] == "NONE"]
            if missing:
                items.append(f"<li>{esc(s['name'])} ({esc(s['id'])}): none in {esc(', '.join(missing))}</li>")
        extras.append(f"<h3>{esc(v['label'])}</h3><ul>{''.join(items) or '<li>none</li>'}</ul>")
    flows = []
    for v in variants:
        items = "".join(f"<li>{esc(f.get('id'))} {esc(f.get('name'))}: {len(f.get('steps') or [])} steps on "
                        f"{len({st.get('screen_ref') for st in f.get('steps') or [] if st.get('screen_ref')})} screens</li>"
                        for f in v["contract"].get("flows") or [])
        flows.append(f"<h3>{esc(v['label'])}</h3><ul>{items or '<li>no flows in the contract</li>'}</ul>")
    findings = "".join(f"<li><strong>{esc(f['code'])}</strong> {esc(f['detail'])}</li>" for f in result["errors"] + result["warnings"])
    findings += "".join(f"<li>{esc(n)}</li>" for n in result["notes"])
    unsure = "".join(f"<li>{esc(u)}</li>" for u in result["unsure"][:300])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Matrix — {esc(data.get('title') or data['base']['mockup_id'])}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#1d2430}}table{{border-collapse:collapse}}
td,th{{border:1px solid #c9ced6;padding:4px 8px;text-align:left;vertical-align:top}}td.gap{{background:#fff4d6}}</style></head>
<body><h1>Requirements × variants</h1><p>Base {esc(data['base']['mockup_id'])} r{esc(data['base']['revision'])}. Each cell names the
screens that realise the requirement in that variant, as the contract says. A gap is a finding, not a verdict; the choice
of a variant is a decision recorded in the project, then accepted with mocketeer-extract.py accept.</p>
<table><tr><th>Requirement</th>{head}</tr>{''.join(rows)}</table>
<h2>Screens without a counterpart</h2>{''.join(extras)}
<h2>Flows</h2>{''.join(flows)}
<h2>Unsure matches ({len(result['unsure'])})</h2><ul>{unsure or '<li>none</li>'}</ul>
<h2>Check findings</h2><ul>{findings or '<li>none</li>'}</ul></body></html>
"""


def build(data: dict, variants: list[dict], result: dict, out: Path) -> list[dict]:
    if out.exists() and any(out.iterdir()) and not (out / BUILD_MARKER).exists():
        raise SetError(f"{out} exists and was not built by this tool; choose another --out")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    warnings: list[dict] = []
    before = {v["label"]: hashlib.sha256(v["path"].read_bytes()).hexdigest() for v in variants}
    for v in variants:
        copy_variant(v, out / v["label"], warnings)
    (out / "compare.html").write_text(compare_html(page_data(data, variants, result)), encoding="utf-8")
    (out / "matrix.html").write_text(matrix_html(data, variants, result), encoding="utf-8")
    (out / BUILD_MARKER).write_text("built by mocketeer-compare.py; this folder is replaced on every build\n", encoding="utf-8")
    for v in variants:
        if hashlib.sha256(v["path"].read_bytes()).hexdigest() != before[v["label"]]:
            raise SetError(f"source mockup {v['path']} changed during the build")
    return warnings


# ---------------------------------------------------------------- command line


def report(result: dict) -> None:
    for kind in ("errors", "warnings"):
        for finding in result[kind]:
            print(f"{kind[:-1].upper():<8} {finding['code']}: {finding['detail']}")
    for note in result["notes"]:
        print(f"NOTE     {note}")
    counts: dict[str, int] = {}
    for matches in result["matches"].values():
        for m in matches.values():
            key = m["kind"] + (" (hint)" if m["confidence"] == "hint" else "")
            counts[key] = counts.get(key, 0) + 1
    print("matches: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "build"):
        command = sub.add_parser(name)
        command.add_argument("set", type=Path)
        command.add_argument("--store", type=Path)
        if name == "check":
            command.add_argument("--strict", action="store_true")
            command.add_argument("--json", action="store_true")
        else:
            command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        data = read_set(args.set)
        variants = load_variants(data, args.set.resolve().parent)
        result = check(data, variants, args.store)
    except (SetError, json.JSONDecodeError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    if args.command == "check":
        if args.json:
            print(json.dumps({k: result[k] for k in ("errors", "warnings", "notes", "unsure", "matches")}, indent=2, ensure_ascii=False))
        else:
            report(result)
        return 1 if result["errors"] or (args.strict and result["warnings"]) else 0
    report(result)
    if result["errors"]:
        print("refused: fix the errors above before building", file=sys.stderr)
        return 1
    try:
        warnings = build(data, variants, result, args.out)
    except SetError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    for finding in warnings:
        print(f"WARNING  {finding['code']}: {finding['detail']}")
    print(f"written: {args.out / 'compare.html'} and {args.out / 'matrix.html'} ({len(variants)} variants)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
