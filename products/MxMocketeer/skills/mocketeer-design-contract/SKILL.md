---
name: mocketeer-design-contract
description: creates or validates the embedded mocketeer design contract schema, ids, references, roles, rules, and revision fields. use when authoring, extracting, validating, or migrating a mocketeer #mocketeer-spec contract.
---

# Mocketeer Design Contract

## Session Entry

At first Mocketeer work in a session, read all seven skills once and follow
`mocketeer-discovery` Session Initialization and recovery rules. Reuse that shared
model for later tasks; load extra references/assets only for the current workflow.

Use the complete Design Contract schema and migration guidance included below before
changing or validating the embedded `#mocketeer-spec` JSON.

- Preserve stable IDs and unrelated confirmed entries. Never invent field values.
- Keep requirements (WHAT/WHY) separate from decisions (chosen alternatives and rationale).
- Preserve source IDs in their Mocketeer namespace. MxAgile canonical IDs require the
  validated source-to-canonical `id_map`; matching text or IDs alone is not identity.
- Keep role `can[]` and `cannot[]` explicit. An omitted permission is UNKNOWN, not denied.
- Use existing screens, interaction states, nested effects, flows, and revision deltas.
  Do not add a competing `scenarios[]` artifact type.
- If a required causal or observer relationship cannot be represented, report the exact
  contract gap; do not silently infer or confirm it.

Validate the complete JSON and cross-references before reporting the contract as valid.

---

# MxMocketeer Design Contract v1

## Purpose
The Design Contract preserves confirmed customer and design intent in the same HTML file as the clickable prototype. It is a business handoff medium, not a technical Mendix specification.

## Mandatory HTML Structure
```html
<!--
MXMOCKETEER DESIGN CONTRACT
Contract-Version: 1
Visible prototype = customer-facing UI.
#mocketeer-spec = machine-readable design context, not technical implementation.
Preserve stable IDs and unrelated confirmed knowledge during refinement.
-->
<script type="application/json" id="mocketeer-spec">{ ... }</script>
```

## Top-Level Structure
```json
{
  "schema_version": "1.1",
  "mockup": {
    "id": "MOCKUP-EXAMPLE",
    "revision": 2,
    "previous_revision": 1,
    "lifecycle_status": "REFINED_TARGET",
    "refinement_status": "PROPOSED",
    "active_target": false,
    "title": "Example",
    "language": "en",
    "updated_at": "YYYY-MM-DD",
    "change_scope": "Removed login screen — platform-module boundary. Role model preserved."
  },
  "revision_history": [],
  "revision_delta": {},
  "preservation": {},
  "project": {},
  "sources": [],
  "roles": [],
  "requirements": [],
  "decisions": [],
  "business_rules": [],
  "calculations": [],
  "data_semantics": [],
  "screens": [],
  "flows": [],
  "platform_boundaries": [],
  "role_coverage": [],
  "permissions": [],
  "assumptions": [],
  "open_questions": [],
  "conflicts": [],
  "risks": [],
  "accepted_risks": [],
  "out_of_scope": [],
  "phase2": [],
  "dependencies": [],
  "mendix_candidates": {},
  "findings": [],
  "traceability": []
}
```

`schema_version: "1.1"` adds: `lifecycle_status`, `refinement_status`, `active_target`, structured `change_scope`, `revision_history`, `revision_delta`, `preservation`, `platform_boundaries`, `role_coverage`, and `effects` on screens/states. Existing `schema_version: "1.0"` contracts remain valid and are read as-is.

## Common Fields
Where applicable, entries use:
- `id`: stable and unique, e.g. REQ-001, DEC-001, ROLE-ADMIN, BR-001, SCREEN-001.
- `status`: CONFIRMED_BY_SOURCE, CONFIRMED_BY_STAKEHOLDER, DERIVED, RECOMMENDATION, ASSUMPTION_REQUIRES_APPROVAL, CONFLICTING, OPEN, ACCEPTED_RISK, REJECTED, or SUPERSEDED.
- `source_refs`: IDs or descriptions of the source material.
- `owner`: responsible role, not necessarily a person's name.
- `scope_refs`: affected screens/flows/requirements.

## Roles and Personas
```json
{
  "id": "ROLE-MANAGER",
  "name": "Site Manager",
  "goals": [],
  "responsibilities": [],
  "organizational_scope": "all",
  "data_scope": "all application-relevant data",
  "can": ["CAP-SITE-MANAGE"],
  "cannot": ["CAP-TECHNICAL-DIAGNOSTICS"],
  "known_states": ["normal", "empty", "error"],
  "status": "CONFIRMED_BY_STAKEHOLDER"
}
```
`cannot[]` contains only explicitly excluded capabilities. Unmentioned actions are unknown — not automatically forbidden.

## Requirements
```json
{
  "id": "REQ-001",
  "actor_role_refs": ["ROLE-MANAGER"],
  "goal": "View and manage sites",
  "why": "Keep the site portfolio current",
  "acceptance_criteria": [],
  "screen_refs": ["SCREEN-001"],
  "decision_refs": ["DEC-001"],
  "business_rule_refs": [],
  "priority": "Must",
  "status": "CONFIRMED_BY_STAKEHOLDER"
}
```

## Decisions
```json
{
  "id": "DEC-001",
  "decision_status": "CONFIRMED",
  "topic": "Edit interaction pattern",
  "decision": "Sites are edited in a modal dialog.",
  "rationale": "The list overview stays visible and provides context.",
  "alternatives_rejected": ["Separate detail page"],
  "affected_requirements": ["REQ-001"],
  "affected_screens": ["SCREEN-001"],
  "owner": "Product Owner"
}
```

## Business Rules and Calculations
Business rules are business-verifiable rules. Calculations include meaning, formula or pseudo-logic, unit, rounding, data source, and scope. Never invent a formula.

## Screens, Flows, and States
Screens contain: purpose, roles, relevant elements, requirements/decisions, states, and responsive intent. States at minimum where relevant: loading, empty, normal, warning, error, success, disabled, read_only, no_permission.

Flows contain structured step entries (see "Business Flows" knowledge file for full schema).
Each flow entry:
- `id`: stable FLOW-NNN or FLOW-DOMAIN-VERB identifier — never renamed
- `steps[]`: typed step entries with `step_id` (FLOWSTEP-NNN), `type`, `transitions[]`
- `role_refs`: ROLE-* IDs of participating roles
- `req_refs`: REQ-* IDs the flow primarily demonstrates (flow-level)
- `result`: step_id of the terminal success step
- `error_paths`: step_ids of error terminal steps

Step types: `user_action`, `system_action`, `decision_node`, `integration_call`,
`ui_state`, `end_node`, `error_node`.

Each step may carry:
- `screen_ref`: SCREEN-* ID → creates SHOWN_ON graph edge (FLOW → PAGE)
- `req_refs[]`: REQ-* IDs → creates PARTICIPATES_IN graph edges (REQ → FLOW)
- `decision_refs[]`: DEC-* IDs → creates DECIDED_BY graph edges (FLOW → DEC)

Mermaid diagrams are generated from structured steps on demand. Never store Mermaid text
in the Design Contract. Structured data is canonical; Mermaid is a derived visualization.

Backward compatibility: flows with only narrative fields (start, alternatives, result prose)
remain valid. Structured fields are additive — presence of structured steps enables graph
edges and Mermaid generation; absence means the flow is narrative-only.

## Interaction States and Typed Effects

Interaction states are machine-readable entries in the `interaction_states` array of a screen entry.
Each state records one triggerable UI condition and its observable effects.

```json
{
  "state_id": "STATE-ABTEILUNG-EXPANDED",
  "description": "Abteilungsbereich expanded — detail rows visible.",
  "interaction_type": "expandable_area",
  "trigger": "Header row click",
  "reversible": true,
  "derived_page": false,
  "effects": [
    {
      "effect_id": "EFF-ABTEILUNG-EXPAND",
      "description": "Expand Abteilungsbereich — reveal Mitarbeiter rows.",
      "required_action": "UPDATE_REQUIRED",
      "downstream_artifacts": ["SPEC-012"],
      "affected_roles": ["ROLE-E3-EINTRAGUNG", "ROLE-E3-UEBERPRUEFUNG"],
      "affected_screens": ["PAGE-GESAMTUEBERSICHT"],
      "source_ids": ["REQ-014"],
      "status": "OPEN"
    }
  ]
}
```

### `required_action` Values

| Value | Meaning |
|---|---|
| `UPDATE_REQUIRED` | Modify an existing downstream artifact |
| `NEW_IMPLEMENTATION` | Create a new artifact (developer confirmation required before creating REQ/SPEC/TASK) |
| `REMOVE_AS_SUPERSEDED` | Mark or remove a superseded artifact |
| `REGRESSION_REQUIRED` | No model change; re-run existing tests |
| `DISCOVERY_REQUIRED` | Block downstream action until an OPEN discovery question is resolved |
| `DECISION_REQUIRED` | Block downstream action until developer makes an explicit decision |
| `NO_ACTION` | No downstream action needed |

Rules:
- `required_action` is **required** on every effect. Never omit it.
- `derived_page: false` — inline content (expandable_area, snippet, popup on existing page): always set to prevent automatic page derivation.
- `downstream_artifacts` — REQ-NNN, SPEC-NNN, TASK-NNN IDs this effect propagates to.
- `affected_roles` — ROLE-* IDs. Empty array = all roles.
- `source_ids` — REQ-NNN or DEC-NNN requiring this effect to exist.
- `status` — OPEN (default for new effects), IN_PROGRESS, DONE, BLOCKED.

## Additive Functional Action and Evidence Contract

Extend the existing embedded `#mocketeer-spec`; do not create another requirements,
metadata or scenario system. Older v1.0/v1.1 inputs remain readable without these
fields, but missing evidence is unassessed, never HANDOFF_READY. Do not bump the
schema version or invent authority during intake. Refine under the existing migration
and stakeholder confirmation rules.

Each business-relevant control has one `screens[].actions[]` entry. Stable action_id
is referenced by the DOM's data-mx-action and by flow steps' additive action_ref.
Use existing screens, roles, permissions, requirements and interaction_states/effects
as referenced sources; do not copy a second effect/permission definition into the action.

Required action fields:
- action_id, control_id (stable DOM ID), screen_ref, state_refs[], trigger;
- actors[] (ROLE refs), explicit scope, preconditions[], permission_refs[], validation[];
- effect_refs[] (existing nested effect_id), persistence, history, undo;
- success, failure, negative_behavior, navigation_targets[];
- req_refs[] and relevant decision_refs[] with declared business authority;
- classification: FUNCTIONAL | UI_ONLY | VISUAL_ONLY | INTENTIONALLY_INERT | NAVIGATION_ONLY;
- static_review: result (static enum), revision, reviewed paths and evidence references;
- implementation_evidence: handler, called_functions[], input_ids[], role_guard,
  validation/feedback/persistence/history/undo evidence, effect_sources keyed by effect_id,
  and binding_source for non-inline event binding. Evidence must identify the actual
  handler/call path and source location, not merely quote an unrelated matching string.

Persistence/history/undo are objects with an explicit mode and applicable save mode,
trigger, action_ref and consequence. Empty arrays are allowed only for an explicitly
inapplicable dimension; record reason for NONE/not-applicable values. UNKNOWN, omitted
fields or unresolved permissions are gaps, not working functionality. Editable fields,
notifications, scope selectors, locks and undo are controls too.

Existing effect entries keep required_action and source/downstream refs. Add entity
(business object, not an automatically chosen Mendix entity), operation (CREATE,
UPDATE, DELETE, ARCHIVE, RESTORE, COMMIT; NONE for explicitly UI-only effects), scope,
direct_effects[], dependent_effects[], history_audit, undo, derived_calculations[],
affected_screens[] and affected_states[]. Distinguish intended domain effects from
in-memory prototype simulation. Every known material dependency/history/undo effect
must be explicit; absence cannot mean a cascade or audit effect was proven.

For intentionally inert/visual controls, include inert_reason and scoped authority_refs.
Keep known future domain effects and consumer debt; no mockup execution evidence is
claimed. NAVIGATION_ONLY requires a resolvable navigation target. UI_ONLY still needs
working source bindings/state changes. Inert classification cannot excuse broken work.

`preservation.functional_delta[]` uses source_id, classification, authority_refs[] and
replacement_ref for SUPERSEDED. Classifications: PRESERVED, INTENTIONALLY_CHANGED,
INTENTIONALLY_REMOVED, SUPERSEDED, MISSING_UNEXPECTEDLY, UNKNOWN. One entry for each
previous action/FLOW/FLOWSTEP; compare referenced effect semantics, not only IDs.
New functions use revision_delta. Changes/removals/replacements require confirmed
scoped `authorizes[]` on the existing decision or explicit stakeholder source:

```json
{
  "id": "DEC-REPLACE",
  "decision_status": "CONFIRMED",
  "authorizes": [
    {"source_id": "ACT-OLD", "classification": "SUPERSEDED", "replacement_ref": "ACT-NEW"}
  ]
}
```

A proposed decision or unrelated confirmed decision is not change authority. Source
IDs are not canonical MxAgile IDs; validated intake mapping remains mandatory.

Add `assessment.functional_verification` using Handoff's three separate levels:
STATIC_CONTRACT_VERIFICATION (mandatory source review), MOCKUP_RUNTIME_VERIFICATION
(optional execution) and CONSUMER_RUNTIME_VERIFICATION (consumer-owned).
Static results: STATIC_PASS, STATIC_DEFECT, STATIC_SUSPICIOUS, NOT_DERIVABLE.
Mockup results: PASS, DEFECT, INTENTIONALLY_INERT, NOT_OBSERVABLE. Prototype evidence
never sets consumer runtime PASS. Evidence levels: STATIC_ONLY or
MOCKUP_RUNTIME_VERIFIED, only with revision/hash-bound observations and real run trace.

`required_consumer_verification[]` contains concrete action_ref, role_ref, scope,
state_ref, effect_ref, expected_effect, required_layers plus relevant flow/error/negative
references. No browser capability → NOT_OBSERVABLE plus complete debt; M365 may still
be READY after complete passed static review/preservation/completeness. Keep debt even
when prototype runtime passes. Known static defects and incomplete authority still block.

The optional repository reference checker reports declared static review plus bounded
source-reference checks. It does not interpret all JavaScript, validate arbitrary
business semantics or grant authority. M365 performs the semantic review from supplied
source/knowledge without running it. Dynamic/unsupported source must remain uncertain
until review proves the binding; do not invent an automated PASS.

## Revision Delta Effects

The `revision_delta` object records typed effects of a refinement in `revision_delta.effects`.
Delta effects use the same `required_action` enum as page interaction effects.
`status` values for delta effects: OPEN, PLANNED, APPLIED, VERIFIED, BLOCKED.

```json
{
  "revision_delta": {
    "from_revision": 1,
    "to_revision": 2,
    "affected_ids": ["SCREEN-LOGIN", "DEC-PLATFORM-001"],
    "effects": [
      {
        "id": "EFF-DELTA-001",
        "type": "PLATFORM_BOUNDARY",
        "target": "SCREEN-LOGIN",
        "change": "REMOVE",
        "description": "Login screen removed — delegated to AUTH_PLATFORM.",
        "required_action": "REMOVE_AS_SUPERSEDED",
        "source_ids": ["DEC-PLATFORM-001"],
        "downstream_artifacts": ["REQ-001"],
        "affected_roles": [],
        "affected_screens": ["SCREEN-LOGIN"],
        "status": "OPEN"
      }
    ]
  }
}
```

Delta effect `type` values: UI, INTERACTION, NAVIGATION, REQUIREMENT, DECISION, ROLE, PERMISSION, DATA, BUSINESS_RULE, STORY, SPEC, IMPLEMENTATION, TEST, PLATFORM_BOUNDARY.

## Platform Boundaries
```json
{
  "platform_boundaries": [
    {
      "id": "PLATFORM-AUTH-001",
      "provider": "AUTH_PLATFORM",
      "responsibilities": ["authentication", "sign-in", "password-management"],
      "mockup_behavior": [
        "no productive login screen",
        "demo role switcher is test-only mechanism"
      ],
      "parity_rule": "EXCLUDE_FROM_UI_PARITY",
      "implementation_rule": "REUSE_PLATFORM_MODULE",
      "role_source_rule": "Business roles remain independently relevant regardless of platform authentication",
      "modification_rule": "DO_NOT_MODIFY_PLATFORM_MODULE",
      "excluded_screens": ["SCREEN-LOGIN"],
      "decision_ref": "DEC-001",
      "status": "CONFIRMED"
    }
  ]
}
```
Platform boundaries declare which functions are delivered by platform modules (e.g. an authentication platform module) rather than the application. Excluded screens are not fachliche pages and must not generate REQ-NNN, SPEC-NNN, or implementation tasks. The role model is independent of platform boundaries.

## Role Coverage
```json
{
  "role_coverage": [
    {
      "role_id": "ROLE-E4-EINTRAGUNG",
      "role_name": "E4 Eintragung",
      "contract_present": true,
      "runtime_present": true,
      "demo_mode_present": true,
      "representative_scope_present": false,
      "required_scope": "team",
      "status": "COVERAGE_GAP",
      "gap_description": "Role defined but no representative Team scope context in demo mode."
    }
  ]
}
```
Role coverage tracks whether every fachliche role is representable and testable. A missing demo identity or scope is a `COVERAGE_GAP`, not an infrastructure gap.

## Permissions
Permissions can express cross-role rules:
```json
{
  "id": "PERM-001",
  "role_ref": "ROLE-MANAGER",
  "capability": "CAP-SITE-MANAGE",
  "effect": "ALLOW",
  "scope": "all sites",
  "explicit": true,
  "source_refs": ["SRC-001"]
}
```

## Assumptions, Questions, Conflicts, and Risks
Each entry includes: reason, owner, affected scope, and `blocks_implementation`. Assumptions are never presented as confirmed. Risks may become ACCEPTED_RISK when owner and consequence are documented.

## Mendix Candidates
Candidates only — never unconfirmed technical fact. Possible categories: modules, entities, attributes, associations, enumerations, pages, roles, microflows, integrations. Microflow types may be proposed as ACT, SUB, VAL, DS, SE, or NAV. Each candidate carries status confirmed|derived|open and a reason.

## Traceability
```json
{
  "requirement_ref": "REQ-001",
  "screen_refs": ["SCREEN-001"],
  "element_refs": ["site-create-button"],
  "decision_refs": ["DEC-001"],
  "role_refs": ["ROLE-MANAGER"],
  "business_rule_refs": []
}
```

## Contract Migration (v1.0 → v1.1)

`schema_version: "1.0"` contracts are valid as-is and are read without modification. When the author explicitly requests an upgrade, or when a new refinement is produced, the contract should be migrated to v1.1.

### Migration Object

Add a `migration` object at the top level to record the upgrade:
```json
{
  "migration": {
    "from_schema_version": "1.0",
    "migrated_at": "YYYY-MM-DD",
    "migrated_by": "MxMocketeer",
    "migration_notes": "Upgraded to v1.1: lifecycle fields, revision ledger, platform boundaries, role coverage added with SOURCE defaults.",
    "migrated_fields": [
      "mockup.lifecycle_status",
      "mockup.refinement_status",
      "mockup.active_target",
      "mockup.change_scope",
      "revision_history",
      "revision_delta",
      "preservation",
      "platform_boundaries",
      "role_coverage"
    ]
  }
}
```

### Default Values When Migrating from v1.0

| Field | Default on Migration | Reason |
|---|---|---|
| `mockup.lifecycle_status` | `"SOURCE"` | First known revision — founding source |
| `mockup.refinement_status` | `"ACCEPTED"` | Source is accepted by definition |
| `mockup.active_target` | `true` | Only revision — is the active target |
| `mockup.change_scope` | `""` | No prior revision to compare against |
| `mockup.previous_revision` | `null` | No predecessor known |
| `revision_history` | `[]` | No prior ledger available |
| `revision_delta` | `null` | Source revision has no delta |
| `preservation` | `null` | No baseline to compare against |
| `platform_boundaries` | `[]` | To be assessed during Discovery |
| `role_coverage` | `[]` | To be assessed during Discovery |

### Migration Rules

- **Preserve all existing IDs.** No REQ-*, DEC-*, ROLE-*, SCREEN-*, FLOW-* IDs are changed or renumbered.
- **Do not remove existing fields.** All v1.0 top-level arrays (requirements, decisions, roles, screens, etc.) are carried forward unchanged.
- **schema_version upgrades to `"1.1"` only when confirmed by the author/developer.** MxMocketeer proposes; the developer confirms.
- **The migration object is omitted on freshly-created v1.1 contracts.** It is only present when an existing v1.0 contract was upgraded.

### Migration Failure Modes

| Code | Meaning | Agent behavior |
|---|---|---|
| `SUCCESS` | All fields migrated cleanly; no conflicts | Proceed; record outcome in `migration_notes` |
| `CONFLICT` | Existing v1.0 field value contradicts v1.1 semantics | STOP; report conflicting fields to author before outputting |
| `AMBIGUOUS_SOURCE` | Multiple source revisions; canonical SOURCE cannot be determined | STOP; request author disambiguation |
| `PRESERVATION_FAILURE` | One or more confirmed IDs (REQ-*, DEC-*, ROLE-*, SCREEN-*) lost during migration | STOP; never output; report every lost ID |
| `INVALID_RESULT` | Resulting v1.1 contract fails schema validation | STOP; report all validation errors to author |

On any failure mode except SUCCESS: **STOP before outputting the migrated contract.** Report the failure mode, the affected fields or IDs, and the required author action.

## Preservation Contract
During refinement:
- IDs remain stable.
- Unaffected CONFIRMED entries are preserved.
- Removal only on explicit request or via SUPERSEDED decision.
- `mockup.revision` is incremented; `previous_revision` references the predecessor.
- `change_scope` lists only affected IDs.
- Before output, compare before/after IDs. Unexpected loss: STOP and report.

## Variants (optional, backward-compatible)
A **variant** is an alternative UX for the same requirements, made to be compared with other
variants. A **revision** develops one mockup further. Keep them apart:

| | Revision | Variant |
|---|---|---|
| `mockup.id` | unchanged | new (e.g. `MOCKUP-EXAMPLE-VB`) |
| `mockup.revision` | +1, `previous_revision` set | starts at 1 |
| Origin | `previous_revision` | `mockup.variant_of: {"mockup_id": "MOCKUP-EXAMPLE", "revision": 1}` |
| Must be preserved | everything in the Preservation Contract | requirements of the base: same ids, goals and acceptance criteria, statuses unchanged |
| Free to change | only what the request names | screens, navigation, layout, interaction states, flows |

Rules:
- `variant_of` names the base mockup and its revision; it never names the variant itself.
- A variant copies the base's `requirements[]` unchanged. A requirement the variant cannot meet
  stays in the contract and is listed as a gap; a new requirement goes to the base first.
- Screen ids of the base may be reused where a screen keeps the same purpose; equal ids are a
  hint for comparison, never identity. New screens get new ids.
- Each variant has its own revision line afterwards (`r1`, `r2`, …) under its own `mockup.id`.
- Choosing a variant is a decision; the chosen variant becomes the line that is developed further.
  Variants not chosen are kept, never deleted.
- A mockup without `variant_of` is an independent line, as before.

## Privacy and Security
No secrets, tokens, real credentials, or unnecessary personal data. Mark synthetic personal examples as mock data. Include sensitive technical information only when required for a design decision and explicitly approved.

## Maturity Assessment (optional, backward-compatible)

The `assessment` block is backward-compatible optional. Older contracts without it are valid and treated as unassessed.
When present, it expresses the current design maturity state and development handoff readiness.

```json
{
  "assessment": {
    "assessed_revision": 2,
    "assessed_at": "YYYY-MM-DD",
    "assessed_by": "MxMocketeer",
    "prototype_readiness": "READY",
    "development_handoff_readiness": "REFINEMENT_REQUIRED",
    "dimensions": [
      {
        "id": "DIM-PURPOSE_SCOPE",
        "status": "SUFFICIENT",
        "notes": "Goal, actors, and MVP scope are clear"
      },
      {
        "id": "DIM-ROLES_CAPABILITIES",
        "status": "PARTIAL",
        "notes": "Manager role defined; data scope UNKNOWN for Department Manager"
      }
    ],
    "gaps": [
      {
        "id": "GAP-001",
        "dimension": "DIM-ROLES_CAPABILITIES",
        "category": "INCOMPLETE_DATA_SCOPE",
        "description": "Which records can a Department Manager see?",
        "why_it_matters": "Data scope drives entity access rules and security tests",
        "priority": "HIGH",
        "blocking": true,
        "blocks_handoff": true,
        "affected_elements": ["ROLE-DEPTMGR", "REQ-003"],
        "suggested_interview_focus": "Can a Department Manager see only their own department or all departments?",
        "resolution_state": "OPEN",
        "source_refs": ["SRC-001"]
      }
    ],
    "blocking_gaps": ["GAP-001"],
    "next_exploration_areas": [
      {"priority": 1, "topic": "Department Manager data scope", "gap_ref": "GAP-001"},
      {"priority": 2, "topic": "Calculation rule for total amount"}
    ],
    "prototype_readiness_reason": "Enough understood to discuss main workflow",
    "handoff_readiness_reason": "GAP-001 blocks handoff: data scope undetermined"
  }
}
```

### Dimension IDs

Standard dimension identifiers:
- `DIM-PURPOSE_SCOPE` — goal, actors, MVP, scope
- `DIM-FUNCTIONAL_COVERAGE` — journeys, screens, flows
- `DIM-BUSINESS_RULES` — rules, calculations, formulas
- `DIM-ROLES_CAPABILITIES` — roles, can/cannot, operations
- `DIM-DATA_SEMANTICS` — data objects, meaning, sources
- `DIM-UX_NAVIGATION` — structure, navigation, hierarchy
- `DIM-STATES_EDGE_CASES` — loading, empty, error, disabled
- `DIM-VALIDATION_ERROR_HANDLING` — required fields, error behavior
- `DIM-SECURITY_PRIVACY` — access rules, data exposure, privacy
- `DIM-ACCESSIBILITY` — keyboard, ARIA, contrast
- `DIM-NON_FUNCTIONAL` — performance, availability, languages
- `DIM-DEVELOPMENT_HANDOFF` — testability, traceability, explicit decisions

### Dimension Status Values

- `UNEXPLORED` — topic not yet examined
- `PARTIAL` — examined; material gaps remain
- `SUFFICIENT` — enough for professional development
- `STRONG` — thoroughly covered
- `BLOCKED` — cannot progress without external input
- `CONFLICTING` — contradictory information in sources

### Readiness Values

- `PROTOTYPE_READY` — enough known to produce and usefully discuss the prototype
- `REFINEMENT_REQUIRED` — known gaps that need clarification before handoff
- `HANDOFF_READY` — all critical dimensions sufficient; no blocking gaps
- `BLOCKED` — material uncertainty prevents meaningful progress

A contract may be `prototype_readiness: PROTOTYPE_READY` while
`development_handoff_readiness: REFINEMENT_REQUIRED`. This is expected and correct.

### Gap Categories

`MISSING_INFORMATION`, `AMBIGUITY`, `CONFLICT`, `ASSUMPTION`,
`INCOMPLETE_ROLE_CAPABILITY`, `INCOMPLETE_DATA_SCOPE`, `MISSING_BUSINESS_RULE`,
`MISSING_EDGE_CASE`, `MISSING_VALIDATION`, `MISSING_ERROR_BEHAVIOR`,
`SECURITY_UNCLEAR`, `PRIVACY_UNCLEAR`, `ACCESSIBILITY_UNEXPLORED`,
`NON_FUNCTIONAL_UNEXPLORED`, `UNTESTABLE_REQUIREMENT`, `INCONSISTENT_UI_FLOW`

### Operation-Aware Role Assessment

Role capabilities use the same operation semantics as Test Contracts:
- Operations: `READ`, `CREATE`, `UPDATE`, `DELETE`, `EXECUTE`
- Dispositions: `REQUIRED`, `EXPLICITLY_FORBIDDEN`, `UNSPECIFIED`, `UNKNOWN`
- `CANNOT UPDATE` ≠ `CANNOT READ`. Never infer from one operation to another.
- Missing permission information = `UNSPECIFIED`/`UNKNOWN` — never default to FORBIDDEN.
