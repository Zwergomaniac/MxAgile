# Mocketeer Contract Intake — take a MxMocketeer mockup into a toolkit project

**Applies to:** toolkit projects (`PROJECT.md`), Stage 0 onward, whenever a MxMocketeer mockup
arrives or a new revision of one does. Recognise it by `id="mocketeer-spec"` in the file or an
`MXMOCKETEER DESIGN CONTRACT` comment; Copilot hands it over as `.txt` holding the full HTML.
**Companions:** `mocketeer-contract-map.md` (where everything is, where it goes),
`products/MxMocketeer/skills/mocketeer-design-contract/SKILL.md` (field meanings — authoritative),
`products/MxMocketeer/skills/mocketeer-handoff/SKILL.md` (what "ready" means upstream).
**Fits into:** `change-intake.md` (revisions are CR rows), `interview-protocol.md` (questions),
the BRD and wireframe artifacts of Stages 2–3. This skill adds no stage, gate or state file.

Wrong: open the mockup in a browser, describe the screens, build them. That reads one of three
layers and drops the requirements, decisions, roles and open questions the Product Owner put in.

## 1. Store and read — with the tools, not by eye

A mockup without a `mocketeer-spec` block (an older prototype, a hand-built page, a mockup an
agent edited directly) is a **visual reference only**: use it like any screenshot or sketch, say
so in the intake report, and ask the PO to take it through MxMocketeer if its requirements and
decisions should count (in Copilot, or in the repository via `mocketeer-authoring.md` §7).
Never reconstruct a contract from its HTML, text or scripts during intake.

1. `python3 -I <ext>/bin/mocketeer-extract.py check FILE`
   - exit 2 (no block, two blocks, malformed JSON): stop; tell the user the mockup is unreadable
     and why. Do not reconstruct the contract from the HTML.
   - exit 1: continue, but every finding goes into the intake report (§6).
2. `… extract FILE --out design/mockups` — stores source, `contract.json`, `index.md`,
   `manifest.json` under `design/mockups/<mockup.id>/r<revision>/`. Stored revisions are
   immutable; a refusal (exit 3) means the PO changed the mockup without a new revision —
   ask for a new revision from MxMocketeer instead of overwriting.
3. Read `index.md` first. Use `… get FILE <ID>` for any element you cite, and quote its fields;
   never paraphrase a requirement or decision from memory.
4. `… anchors FILE` — visible elements without contract ids, and contract screens/actions with
   no visible element, are findings, not things to fill in.
5. `python3 -I <ext>/products/MxMocketeer/scripts/verify_functional_contract.py FILE`
   (`--previous` with the last stored source for a revision) — the static functional evidence.
   Exit 2 = not handoff-ready: record why, keep going for the parts that are complete.
6. Load `mocketeer-design-contract/SKILL.md` once per session before interpreting fields.

## 2. Is this the revision to build against?

- Build only against the active target: the revision named in
  `design/mockups/<id>/ACTIVE.json` (written by `… accept` after the user's yes, see
  `mocketeer-authoring.md` §6); without that file, a revision with `mockup.active_target: true`.
  A `REFINED_TARGET` with `refinement_status: PROPOSED` is a proposal until accepted: intake it
  for questions, not for building.
- `assessment.development_handoff_readiness` is the upstream tool's assertion. `HANDOFF_READY`
  is not acceptance and not a gate PASS; anything else names what is missing — those become
  questions or test-plan debt, not guesses.
- `preservation.status` other than `PASS` on a revision means earlier functions may be gone:
  list them as a finding before anyone builds from the new revision.

## 3. Map into the toolkit's artifacts

Use the table in `mocketeer-contract-map.md`. Rules that hold for every row:

- **Source ids stay namespaced.** Cite `<mockup.id>@r<rev>:<id>`; never use a source id as a BRD
  id, decision row id or journey id. Keep the mapping in
  `design/mockups/<mockup.id>/id-map.md`: one Markdown table row per source element, in this
  shape so `… stale` can read it:
  `| \`<mockup.id>@r<rev>:<id>\` | <toolkit artifact and id, or -> | <kind> | mapped / pending / excluded: <reason> |`
  (kind: use case, page, journey, decision row, open question, …). Equal ids are not identity.
- **Every source acceptance criterion is accounted for** in the id map: covered by a BRD use
  case, deliberately excluded with a reason, or pending. Silent drops are the failure mode.
- **Roles:** copy `can[]` / `cannot[]` exactly. An action in neither list is *unknown*, never
  forbidden. `cannot[]` entries become explicit negative journeys. Capability names are
  business words: never turn them into `System.UserRole.Name` string checks; map to Mendix user
  roles in the architecture, with the mapping written down.
- **Status words decide what is settled** (map §Status words). Unsettled entries are never
  implemented as if settled, however reasonable they look.
- **`mendix_candidates`:** only `confirmed: true`, and only as hints you verify against the model.
- **Screens:** cut each screen to `design/wireframes/<Page>.html` with `… screen` and add the
  `PAGE-MAP.tsv` row, so the toolkit's page checks and `page-fidelity.js` work unchanged.
- **Platform boundaries:** login, password, session and account screens, and the demo role
  switcher MxMocketeer adds for clicking through roles, belong to the platform (Mendix runtime or
  an SSO module), listed in `platform_boundaries[]`. They go to the CAC-1 "out" list, get no
  wireframe or app-level journey, and the report says they were not tested at app level.

## 4. Decisions and questions — the user confirms, not the agent

The toolkit counts a decision as `CONFIRMED` only when the user answered it in chat. A decision
confirmed by a stakeholder inside MxMocketeer is strong evidence, not that answer. So:

1. Promote a contract element to a decision row only if all four hold: a real choice between
   alternatives; it is business or stakeholder intent; it does not depend on the widget or
   mechanism; it is not already a requirement or business rule. Otherwise it stays a
   requirement, rule or open question.
2. Write qualifying decisions to `PROJECT.md ## Decisions` as `ASSUMED`, text: the decision,
   `source: <mockup.id>@r<rev>:<DEC-id> (decision_status …)`.
3. At the next gate, put them to the user as one batch ("the mockup records these N decisions as
   confirmed by the PO — confirm all, or name the ones to change"); answered ones become
   `CONFIRMED` per the checkpoint template.
4. `open_questions[]`, `assumptions[]`, `conflicts[]` and every entry with an unsettled status
   go into the gate's question batch, classified with `bin/question-kinds.sh`. Entries with
   `blocks_implementation: true` stop the affected use cases until answered.

## 5. Revisions of an accepted mockup

A new revision is a change request, not a new project:

1. `check`, `extract` (new `r<rev>` folder), `verify_functional_contract.py --previous` against
   the last stored source, and `… diff OLD_SOURCE NEW_FILE` for the element-level delta.
   `diff` exit 1 means ids vanished that the new revision does not declare as removed, or a
   stable id looks renamed: a finding for the PO, never silently accepted.
2. One CR row in `PROJECT.md ## Change log` per revision: source = `<mockup.id>@r<rev>`, the
   `change_scope` verbatim, class from `change-intake.md` (usually requirement or visual).
3. From `revision_delta` and the id map, list the affected BRD use cases, pages and journeys in
   the CR row's entry artifact; mark journeys derived from changed elements for re-run.
   After `accept`, `python <ext>/bin/mocketeer-extract.py stale design/mockups/<id>` names every id-map
   row as CURRENT, STALE (changed since its row's revision) or REMOVED, and every new element
   without a row as UNMAPPED. STALE rows: the mapped use case, page or journey is re-checked and
   its evidence counts as old — record that with the toolkit's coverage ledger and journey-proof
   evidence strength (`skills/coverage-ledger.md`, `skills/journey-proof.md`), not a second
   scale. Parity records bound to the old revision turn STALE in `parity.py check`. Rows proven
   unchanged are bumped to the new revision; nothing is ever deleted because it went stale.
4. Superseded or obsolete source entries never authorise deleting built functionality on their
   own: list removal candidates and ask.

## 6. Intake report

Write `design/mockups/<mockup.id>/r<rev>/intake.md`:

- result: `COMPLETE` | `PARTIAL: <reason>` | `FAILED: <reason>` | `TRACEABILITY_ERROR: <what>`
- counts: requirements mapped / pending / excluded; source ACs accounted for; decisions as
  ASSUMED rows; questions raised; findings from `check`, `anchors`, the functional verifier
- what was not checked, said as such (e.g. "mockup runtime not observed").

`TRACEABILITY_ERROR` (a source id written where a toolkit id belongs, a mapping that points
nowhere, a confirmed decision with no disposition) is fixed before Stage 2 work relies on the
mockup. `PARTIAL` is normal and lets work continue on the complete parts.

## Never

- edit the mockup or its contract — changes go back to the Product Owner via MxMocketeer; a
  Copilot Transformation Spec is applied only by `mocketeer-transformation-handoff.md`;
- invent a value the contract leaves empty, or read intent from HTML/JS where the contract is silent;
- treat a prototype PASS as evidence that the Mendix app behaves — consumer verification stays
  `NOT_VERIFIED` until a journey proves it;
- block anyone: findings go into the report, the question batch or an escalation to the PM.
