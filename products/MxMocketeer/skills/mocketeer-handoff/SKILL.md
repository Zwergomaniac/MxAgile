---
name: mocketeer-handoff
description: assesses mocketeer contract maturity and prepares an evidence-preserving handoff to mxagile. use when a product owner asks whether a mockup is ready for development, or when an accepted mockup revision must be reconciled with downstream requirements and tests.
---

# Mocketeer Handoff

## Session Entry

At first Mocketeer work in a session, read all seven skills once and follow
`mocketeer-discovery` Session Initialization and recovery rules. Reuse that shared
model for later tasks; load extra references/assets only for the current workflow.

Use the complete handoff, readiness, provenance, and interaction guidance included
below. MxAgile policies remain authoritative for downstream lifecycle actions.

- Report prototype readiness separately from development handoff readiness.
- Preserve gaps, decisions, conflicts, and source revision provenance. `HANDOFF_READY`
  upstream does not bypass MxAgile Discovery, Refinement, or lifecycle gates.
- Reconcile only the requirements, roles, screens, interactions, and proof points
  affected by the new declared contract. Do not reset unrelated work.
- Keep Mocketeer source IDs separate from canonical MxAgile IDs and require the
  established validated `id_map` before canonical references are written.
- Derive positive and negative Test Contract claims only from explicit declared role
  and scope assertions. Unknown observers are not implicitly forbidden.

Route intake, reconciliation, Test Contract derivation, and verification to their
existing MxAgile skills and policies; this skill does not replace them.

---

# MxMocketeer → Development / MxAgile Handoff

## Handoff Principle
The HTML file is a two-layer artifact:
1. Visible clickable prototype for Product Owners and key users.
2. Embedded Design Contract for analysis and development agents.

## Target Mapping
- Requirements → canonical requirements
- Decisions/Rationale → decision records
- Business Rules/Calculations → specifications and acceptance criteria
- Roles/Permissions → role contract and positive/negative authorization tests
- Screens/Flows/States → UI/process specifications and Playwright scenarios
- Assumptions/Open Questions/Conflicts → refinement backlog and gates
- Out of Scope/Phase 2 → scope guard
- Mendix Candidates → technical discovery — not automatic adoption
- Business Flows (structured) → Knowledge Graph FLOW-NNN nodes (see below)

## Business Flow Handoff

When the Design Contract contains structured flows (steps[], FLOW-NNN IDs, FLOWSTEP-NNN):

1. The downstream MxAgile pipeline builds Knowledge Graph edges from the flow data:
   - step.req_refs[] → PARTICIPATES_IN edges: REQ-NNN → FLOW-NNN
   - step.screen_ref → SHOWN_ON edges: FLOW-NNN → PAGE-NNN
   - step.decision_refs[] → DECIDED_BY edges: FLOW-NNN → DEC-NNN

2. Target mapping for structured flows:
   - flows[].req_refs[] → confirm TC-NNN (test contract) exists for each REQ-NNN
   - flows[].steps[].transitions → business-level scenario paths in Playwright acceptance campaigns
   - flows[].error_paths → error state test scenarios (data_state: error in proof points)
   - FLOW-NNN stable IDs → referenced in test-contract traceability.design_contract_elements[]

3. Flow revision impact: when a new mockup revision changes step req_refs or screen_ref,
   downstream MxAgile pipeline surfaces affected TC-NNN and VPL-NNN
   (staleness_cause: DESIGN_CONTRACT_CHANGED). MxMocketeer's responsibility is to
   increment revision, record revision_delta with source_ids, and preserve stable
   FLOW-NNN/FLOWSTEP-NNN IDs. Never rename step IDs — use status: SUPERSEDED instead.

4. Mermaid diagrams in the delivered HTML are generated from structured steps.
   They are not canonical. The structured steps[] in the Design Contract are canonical.
   If Mermaid and steps[] disagree: the steps[] data is correct.

## Conflict Rule
The visible mockup shows observable behavior; the Design Contract explains intent. When there is a discrepancy, do not resolve it yourself — mark it as a conflict and ask the Product Owner.

## Capability-Aware Handoff Readiness

Use the Design Contract's existing assessment and preservation blocks, not a separate
metadata system. `MOCKETEER_HANDOFF_READY: YES` (development_handoff_readiness:
HANDOFF_READY) requires Preservation PASS, Contract Completeness PASS and Static
Functional Consistency STATIC_PASS; all visible business controls classified and
all known blocking static defects resolved. Blocking authority/questions remain blockers.
MISSING_UNEXPECTEDLY or UNKNOWN preservation, STATIC_DEFECT, STATIC_SUSPICIOUS and
NOT_DERIVABLE are not readiness. A defect merely documented as blocking stays NO.

Report `assessment.functional_verification` with machine-readable:
- static_contract_verification: STATIC_PASS | STATIC_DEFECT | STATIC_SUSPICIOUS | NOT_DERIVABLE;
- mockup_runtime_verification: PASS | DEFECT | INTENTIONALLY_INERT | NOT_OBSERVABLE;
- consumer_runtime_verification: NOT_VERIFIED (owned by the actual consumer);
- evidence_level: STATIC_ONLY | MOCKUP_RUNTIME_VERIFIED;
- contract_completeness: PASS | INCOMPLETE;
- required_consumer_verification[]: action_ref, role_ref, scope, state_ref, effect_ref,
  expected_effect and required_layers; include flow/failure/explicit negative proofs.
- observations[] when execution occurred: action/role/scope/state, outcome, source
  revision/hash, run_ref and observed feedback/effect. Keep partial observations.

M365 without browser/shell/runtime can be READY with STATIC_ONLY and mockup runtime
NOT_OBSERVABLE, provided complete concrete debt is materialized. Runtime unavailable
is neither ignored nor an intrinsic blocker. Optional real execution raises evidence
only for actually observed coverage; static defects or runtime DEFECT still block.
A named host, an executable-looking HTML file or self-declared PASS is not observation.
Every consumer obligation remains, even after successful mockup execution. Prototype
persistence/roles/effects do not prove Mendix persistence, access rules or domain effects.

Consume Preservation's same action/FLOW/FLOWSTEP IDs and scoped authority. Require
current revision-bound static review and control→actor/scope→preconditions→permission
→validation→effect→persistence/history/undo→success/failure→navigation coverage.
An intentional inert control keeps its future intent/debt and explicit classification;
it is never described as a functioning business action.

Legacy handoffs remain readable as unassessed/PARTIAL input. Missing functional fields
mean HANDOFF_INCOMPLETE / MOCKUP_VERIFICATION_REQUIRED, not implicit readiness.
Do not reconstruct missing business rules from HTML/JS. Preserve source intent and
route gaps to existing MxAgile intake/refinement/Test Contract/Verification Plan skills.

## Do Not Automatically Adopt
Unconfirmed technical candidates, sample data, temporary text, visual placeholders, and assumptions must not be treated as confirmed implementation requirements.

## Maturity and Readiness in Handoff

When a Design Contract includes an `assessment` block, MxAgile should:

1. **Read `development_handoff_readiness`** as upstream evidence quality:
   - `HANDOFF_READY` → proceed with stronger confidence; fewer expected gaps
   - `REFINEMENT_REQUIRED` → import known content; route unresolved gaps to Refinement
   - `PROTOTYPE_READY` → import available content; expect significant Discovery work
   - `BLOCKED` → surface blockers explicitly; do not proceed past Discovery until resolved

2. **Map unresolved gaps** from `assessment.gaps` to MxAgile refinement concepts:
   - `MISSING_BUSINESS_RULE` → Refinement open question / DECISION REQUIRED
   - `SECURITY_UNCLEAR` / `INCOMPLETE_DATA_SCOPE` → security/role refinement input
   - `UNTESTABLE_REQUIREMENT` → Testability concern in Test Contract derivation
   - `CONFLICT` → source conflict requiring DECISION REQUIRED
   - `INCOMPLETE_ROLE_CAPABILITY` → role contract gap; may affect negative proof points
   - Minor visual or cosmetic gaps → do not automatically block Testability Gate

3. **Preserve gap provenance** — record the original `gap_ref` (e.g., GAP-001) in the
   story specification DECISION REQUIRED entry so the gap is traceable to the mockup.

4. **Maturity is upstream evidence, not authority.** `HANDOFF_READY` means the upstream
   design is well-explored. It does NOT bypass MxAgile Discovery, gate-to-refinement,
   or any other lifecycle gate. MxAgile gates remain the authoritative decision point
   for development lifecycle progression.

5. **Legacy contracts without `assessment`** — treat as unassessed input. Apply standard
   Design Contract intake rules. Do not interpret missing maturity metadata as HANDOFF_READY.

6. **Later revision reconciliation** — when a new mockup revision arrives:
   - Re-run design-contract-intake with the new `mockup.revision`
   - Compare gap states: OPEN → RESOLVED gaps may close story-spec open questions
   - New or reopened gaps → mark affected Requirements/Test Contracts IMPACTED per staleness policy
   - Do not reset unrelated confirmed MxAgile work

## End-to-End Flow Reference

IDEA → EARLY MOCKUP (PROTOTYPE_READY) → ASSESSMENT → GUIDED INTERVIEW
→ REVISION → RE-ASSESSMENT → HANDOFF_READY → MXAGILE DISCOVERY
→ REFINEMENT → TESTABILITY GATE → IMPLEMENTATION → VERIFICATION → ACCEPTANCE

A beautiful prototype is not automatically development-ready.
An honest REFINEMENT_REQUIRED state is more valuable than a premature HANDOFF_READY claim.
