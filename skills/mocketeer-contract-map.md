# Mocketeer Contract Map — where things are in a MxMocketeer mockup, and where they go

**Applies to:** any toolkit project that receives a MxMocketeer mockup (`.html`, or the `.txt`
upload form Microsoft Copilot uses — same full HTML).
**Purpose:** a lookup table. The process is `mocketeer-contract-intake.md`; the meaning of every
field is `products/MxMocketeer/skills/mocketeer-design-contract/SKILL.md` (authoritative).

## A mockup has three layers — read all three, never only the visible one

| Layer | Where in the file | What it holds | How to read it |
|---|---|---|---|
| Visible prototype | the HTML body | screens, controls, states the Product Owner clicked through | a browser, or `bin/mocketeer-extract.py screen` per screen |
| Anchors | `data-mx-screen`, `data-mx-action`, `data-mx-req`, `data-mx-decision`, `data-mx-role` attributes on visible elements | which contract id a visible element realises | `bin/mocketeer-extract.py anchors FILE` |
| Design Contract | `<script type="application/json" id="mocketeer-spec">` (exactly one), announced by an `MXMOCKETEER DESIGN CONTRACT` HTML comment | requirements, decisions, roles, rules, flows, open questions, readiness — the project knowledge behind the picture | `bin/mocketeer-extract.py index / get / check` |

The contract is the authority for intent; the visible prototype is a picture of it. Where they
disagree, record a finding — do not "fix" either side, and never edit the mockup.

## Contract sections → toolkit destination

All ids below are **source ids** in the mockup's namespace. Cite them as
`<mockup.id>@r<revision>:<id>` (e.g. `MOCKUP-SITE-REGISTRY@r3:REQ-001`). A source `REQ-001` is
not the project's `F001/UC001`; equal-looking ids are a collision risk, never identity.

| Section | What it is | Goes to (toolkit) |
|---|---|---|
| `mockup` | id, revision, `lifecycle_status` (SOURCE / REFINED_TARGET / SUPERSEDED_TARGET), `refinement_status`, `active_target`, `change_scope` | `design/mockups/<id>/r<rev>/` (via `extract`); only the revision with `active_target: true` is built against |
| `revision_history`, `revision_delta`, `preservation` | what changed since the previous revision and whether earlier functions survived | the CR row for that revision (`change-intake.md`); `preservation.status` other than PASS is a finding |
| `project`, `sources` | project scope and the sources the PO cited | `intake.md` / `sources/` note; sources outrank nothing they do not contain |
| `roles[]` | `can[]` / `cannot[]` capabilities; omitted = **unknown**, not denied | BRD `actors`; every `cannot[]` entry is a negative journey candidate in `tests/test-plan.md` |
| `permissions[]` | role × capability × effect × scope | security section of the architecture; journeys per role |
| `requirements[]` | goal, why, `acceptance_criteria[]`, screen/decision/rule refs, priority | BRD `useCases[]` (title, actors, pre/postconditions, mainFlow, screens); add `mocketeer:<id>@r<rev>` to the BRD's `sourceKB`; every source AC must be accounted for in the id map |
| `decisions[]` | `decision_status`, topic, decision, rationale, rejected alternatives, affected ids | `PROJECT.md ## Decisions` as **ASSUMED** with the source cited, confirmed by the user at the next gate (see intake skill §4) |
| `business_rules[]`, `calculations[]` | business-verifiable rules; formulas never invented | BRD useCase pre/postconditions or microflow `validations`; calculations as written, unit and rounding included |
| `data_semantics[]` | field meaning, source, who may edit | BRD `domainEntities` notes |
| `screens[]` | purpose, roles, states, `actions[]` (each with actors, scope, preconditions, effect, persistence, undo, success/failure, negative behaviour) | `design/wireframes/<Page>.html` via `screen` + a row in `design/wireframes/PAGE-MAP.tsv`; actions feed journeys |
| `flows[]` | structured `steps[]` / transitions / `error_paths` (canonical; Mermaid is only derived) | BRD `mainFlow`, the process map; render with `scripts/mermaid_generator.py FILE --all` |
| `assumptions[]`, `open_questions[]`, `conflicts[]` | unsettled intent; `blocks_implementation: true` stops that scope | the gate's question batch (`interview-protocol.md`), `PROJECT.md ## Open questions`; never answered by the agent |
| `risks[]`, `accepted_risks[]` | known risks, and ones the PO accepted | `PROJECT.md` risks / decisions as stated |
| `out_of_scope[]`, `phase2[]`, `platform_boundaries[]` | what is excluded, deferred, or owned by a platform module | scope (CAC-1 "out" list); platform-owned access is not tested at app level, say so explicitly |
| `dependencies[]` | external dependencies | architecture / integrations |
| `mendix_candidates` | technical hints (entities, pages, microflows) | only entries with `confirmed: true`, as hints to verify against the model; never scaffold from unconfirmed ones |
| `traceability[]` | which elements realise which requirement | the id map; checked against `anchors` output |
| `assessment` | `prototype_readiness`, `development_handoff_readiness`, `functional_verification` (static result, `evidence_level`, `required_consumer_verification[]`), `gaps`, `blocking_gaps` | an **upstream assertion**, not acceptance. `required_consumer_verification[]` rows become test-plan rows (action × role × scope × state × effect) |

## Status words

| Contract status | Treat as |
|---|---|
| `CONFIRMED_BY_SOURCE`, `CONFIRMED_BY_STAKEHOLDER` | the PO's stated intent; still quoted back to the user at the gate before it is `CONFIRMED` in PROJECT.md |
| `DERIVED` | an assumption the mockup made; ASSUMED with its risk |
| `RECOMMENDATION`, `ASSUMPTION_REQUIRES_APPROVAL`, `CONFLICTING`, `OPEN` | a question for the user; not settled, never implemented as if settled |
| `ACCEPTED_RISK` | record as given |
| `REJECTED` | out of scope, recorded as such |
| `SUPERSEDED` | ignore the entry; follow its successor |
| decisions: `decision_status` other than `CONFIRMED` | an open decision |

## Tools (read-only unless stated)

| Need | Command |
|---|---|
| Is the contract there and well-formed? | `python3 <ext>/bin/mocketeer-extract.py check FILE` (0 clean, 1 findings, 2 unreadable) |
| Overview, what needs a decision | `… index FILE` |
| One element and everything pointing at it | `… get FILE REQ-001` |
| Visible element ↔ contract id | `… anchors FILE` |
| What changed between two revisions | `… diff OLD NEW` (exit 1: undeclared removals or renamed stable ids) |
| A Copilot Transformation Spec, ready for the executor (writes) | `… handoff FILE --out SPEC.json`, then `mocketeer-transformation-handoff.md` |
| Make a stored revision the build target, after the user's yes (writes `ACTIVE.json`) | `… accept FILE --store design/mockups --decision <PROJECT.md row>` |
| Which id-map rows a newly accepted revision invalidated | `… stale design/mockups/<id>` (exit 1: STALE or REMOVED rows; `--strict` also UNMAPPED) |
| Human-readable overview of every stored mockup (writes; mx-office Documents view) | `… report design/mockups --out reports/design/mockup-contracts.html` |
| Built page vs accepted screen, seven dimensions | `python3 <ext>/bin/parity.py plan|check|html …`, see `mocketeer-parity.md` |
| Store an immutable copy (writes) | `… extract FILE --out design/mockups` |
| One screen as a wireframe (writes) | `… screen FILE SCREEN-001 --out design/wireframes/<Page>.html` |
| Functional handoff evidence (static) | `python3 <ext>/products/MxMocketeer/scripts/verify_functional_contract.py FILE [--previous OLDFILE]` — exit 2 means *not handoff-ready*, a finding, not a tool failure |
| Flow diagrams | `python3 <ext>/scripts/mermaid_generator.py FILE --all` |

`<ext>` is where the extension lives: `ext/mxagile` inside the company brain, or the extension
checkout itself. Run Python with `-I` when the mockup came from outside the company.
