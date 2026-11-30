| `wave_id` | string | Optional explicit wave assignment. Checklist canonicalization may derive this from the exact `W*-implementation-checklist.yaml` filename. Never inferred from task ID or title. |
| `workpackage_id` | string | Optional explicit project-defined workpackage identity. Never inferred from task ordering or filenames. |

wave_id: W01
workpackage_id: WP-ORDERS


## Finding (`planning/findings/FIND-NNN.yml`)

Schema: `.mxagile/schemas/finding.schema.json`

Represents a canonical GAP Finding, not an arbitrary observation from a report.
It uses the GAP Verification & Repair lifecycle and does not authorize mutation.
Only `lifecycle_status: VERIFIED` is terminal/closed. `CRITICAL` severity and
`DECISION_REQUIRED` lifecycle status are blocking. Missing, malformed, or
unknown lifecycle values remain unknown; they are not treated as closed.

Key fields include:

...
# MxAgile Canonical Artifact Schemas

**This document is the authoritative contract for MxAgile lifecycle artifacts.**

Schemas are implemented as JSON Schema files in `.mxagile/schemas/`.
All producers (templates, agents, conversion tools) and all consumers
(build_artifact_index.py, analyze.py, converge.py, etc.) must conform to these schemas.

---

## Design principles

1. **One canonical format per artifact type.** No parallel `.md`/`.yml` representations.
2. **`ID` is the primary key.** Uppercase. Must match the filename stem exactly.
   `requirements/REQ-042.yml` → `ID: REQ-042`.
3. **File extension is `.yml`** for all indexed artifacts.
4. **Indexer reads `ID`, relationship fields, and `action` (tasks).** All other fields
   are preserved in `content` and available to downstream tools.
5. **`additionalProperties: false`** is enforced by the schema to prevent silent drift.
6. **Provenance fields** (`source`, `migrated_from`, `migration_date`) are included in
   the schema — not bolted on after the fact.

---

## Requirement (`requirements/REQ-NNN.yml`)

Schema: `.mxagile/schemas/requirement.schema.json`

Represents an atomic, testable, traceable requirement.

**Required fields:**

| Field | Type | Description |
|---|---|---|
| `ID` | string | `REQ-NNN` pattern. Must match filename stem. |
| `title` | string | Short one-line title. |
| `description` | string | User story (`As a... I want... so that...`) or declarative statement. |

**Important optional fields:**

| Field | Type | Description |
|---|---|---|
| `status` | `draft\|accepted\|deferred\|superseded` | Default: `draft`. |
| `superseded_by` | canonical `REQ-NNN` | Optional for backward compatibility; new supersession transitions must point from the old Requirement to its successor. Missing/ambiguous legacy links are Doctor `DECISION_REQUIRED`, never inferred from text similarity. |
| `source` | `native\|legacy\|migrated` | Provenance. |
| `derivedFrom` | string (`PAGE-...`) | Page ID → creates `DERIVED_FROM` edge in artifact index. |
| `target_users` | array of `{role, description}` | Affected user roles. |
| `acceptance_criteria` | array of `{id, given, when, then}` | Testable ACs. |
| `business_rules` | array of `{id, rule, entity}` | Business constraints. |
| `business_context` | string | What problem this solves. |
| `out_of_scope` | array of strings | Explicit exclusions. |
| `open_items` | array of strings | Unresolved DECISION REQUIRED items. |
| `migrated_from` | string | Source path for migrated artifacts. |
| `migration_date` | string (YYYY-MM-DD) | Conversion date. |

**Artifact index consumption:**
- `ID` → primary key (falls back to filename stem)
- `derivedFrom` → `DERIVED_FROM` edge: Page → Requirement
- `superseded_by` → `SUPERSEDED_BY` edge: old Requirement → successor Requirement

**Example:**
```yaml
# Schema: .mxagile/schemas/requirement.schema.json
ID: REQ-001
title: "Customer order list"
description: "As a Customer, I want to see my recent orders, so that I can track delivery status."
status: accepted
source: native
derivedFrom: PAGE-001
target_users:
  - role: Customer
    description: "Views own orders only"
acceptance_criteria:
  - id: AC-001
    given: "Customer is logged in"
    when: "Customer opens the dashboard"
    then: "A list of their last 10 orders is displayed"
business_rules:
  - id: BR-001
    rule: "Only orders belonging to the logged-in customer are shown"
    entity: "Order"
open_items: []
```

---

### FOLLOW_UP: historical Requirement lifecycle and Mocketeer reconciliation

**Not implemented in this change.** The current Requirement schema and status consumers
share `draft`, `accepted`, `deferred`, `superseded`. Adding retirement, split/merge lineage,
duplicate/invalid disposition and active-conflict reconciliation consistently would also
change Board/Project Status, Artifact Index relationships, planning/Test Contract selection
and diagnostic-bound Human resolution recipes. A status-only addition would leave historical
Requirements incorrectly usable as current truth. The Human-resolution deadlock/retry takes
priority; no partial new state machine or silent aliases are introduced.

The bounded follow-up contract is:

| Mocketeer reconciliation | Requirement lifecycle meaning / required traceability |
|---|---|
| UNCHANGED / MODIFIED / NEW | Current Requirement semantics; existing active review/acceptance lifecycle. Preserve revisions and prior evidence; do not rewrite historical semantics silently. |
| SUPERSEDED | Replacement by a different current Requirement; explicit successor/replacement lineage required. |
| OBSOLETE | Retired without replacement. Preserve original semantics, source revision, Design Contract/mockup refs, decisions, ACs and evidence; require a retirement reason, never an invented successor. Exclude from current planning/test/implementation truth. |
| SPLIT | Historical Requirement with explicit lineage to multiple current Requirements and transformation rationale. |
| MERGED | Historical Requirements with explicit lineage to the resulting current Requirement and rationale. |
| AMBIGUOUS | Diagnostic-bound reconciliation / NEEDS_HUMAN; no automatic choice or semantic merge. |
| Proven DUPLICATE / INVALID | Explicit diagnostic-bound disposition and evidence. Preserve needed history; neither disposition implies automatic deletion. |

Historical contradictions may remain readable. Unresolved contradictory **active** Requirements
must generate reconciliation/NEEDS_HUMAN based on explicit authoritative conflict evidence,
not silent selection; a retired/superseded historical disagreement must not count as a second
active truth. All transformations use the same Requirement contract, not a Mocketeer-only
state machine, and extend the existing closed Human-resolution recipes with exact authorized
field scopes and source fingerprints.

Purge is a separate, explicitly approved exception only for proven technical/noncanonical
import debris, redundant records without independent business identity, temporary/corrupt
artifacts with no required traceability. It is not the normal lifecycle for old Requirements
and is not authorized by Resolve.

The current anonymized consumer decision remains **REQ-001 superseded by REQ-068**. This follow-up neither
reclassifies it as obsolete nor authorizes any consumer mutation.

## Spec (`specs/SPEC-NNN.yml`)

Schema: `.mxagile/schemas/spec.schema.json`

Represents a feature specification grouping one or more requirements into a logical
unit of work. A spec that is `status: accepted` authorises downstream task creation.

**Required fields:**

| Field | Type | Description |
|---|---|---|
| `ID` | string | `SPEC-NNN` pattern. Must match filename stem. |
| `title` | string | Short feature title. |
| `description` | string | High-level description of the feature and its value. |
| `requirements` | array of `REQ-...` strings | Min 1. Creates `IMPLEMENTED_BY` edges. |

**Important optional fields:**

| Field | Type | Description |
|---|---|---|
| `status` | `draft\|accepted\|superseded` | Default: `draft`. |
| `behavior` | string | Detailed behavior description (what, not how). |
| `business_rules` | array of strings | Feature-level business rules. |
| `out_of_scope` | array of strings | Explicit exclusions. |
| `open_items` | array of strings | Unresolved items. |
| `migrated_from` / `migration_date` | string | Provenance for migrated specs. |

**Artifact index consumption:**
- `ID` → primary key
- `requirements` list → `IMPLEMENTED_BY` edges: Requirement → Spec

**Example:**
```yaml
# Schema: .mxagile/schemas/spec.schema.json
ID: SPEC-001
title: "Recent Orders Widget"
description: "Build the 'Recent Orders' widget on the customer dashboard."
status: accepted
requirements:
  - REQ-001
behavior: >-
  The dashboard page displays a list of the customer's last 10 orders.
  Each row shows order number, date, and status. Clicking a row navigates
  to the order detail page.
business_rules:
  - "Show maximum 10 orders, sorted by date descending"
  - "Filter by logged-in customer account"
out_of_scope:
  - "Order cancellation is handled by a separate spec"
open_items: []
```

---

## Task (`planning/tasks/TASK-NNN.yml`)

Schema: `.mxagile/schemas/task.schema.json`

Represents a concrete, actionable implementation task.

**Required fields:**

| Field | Type | Description |
|---|---|---|
| `ID` | string | `TASK-NNN` pattern. Must match filename stem. |
| `spec` | string (`SPEC-...`) | Parent spec. Creates `IMPLEMENTED_BY` edge: Spec → Task. |
| `action` | string | Short description. Used as display name in the artifact index. |

**Important optional fields:**

| Field | Type | Description |
|---|---|---|
| `req` | array of `REQ-...` strings | Direct requirement references. |
| `wave_id` | string | Optional explicit wave assignment. Checklist canonicalization may derive this from the exact `W*-implementation-checklist.yaml` filename. Never inferred from task ID or title. |
| `workpackage_id` | string | Optional explicit project-defined workpackage identity. Never inferred from ordering or filenames. |
| `type` | enum | Mendix artifact category. |
| `detail` | string | Detailed implementation notes. |
| `status` | enum | Default: `pending`. |
| `depends_on` | array of `TASK-...` strings | Prerequisite tasks. |
| `test` | object `{role, steps, expected}` | Acceptance test. |
| `inspect` | object `{entity, expect}` or `{microflow, expect}` | mxcli model verification; at least one target and `expect` are required. Unknown fields are rejected. |
| `migrated_from` / `migration_date` | string | Provenance for migrated tasks. |

**Artifact index consumption:**
- `ID` → primary key
- `spec` → `IMPLEMENTED_BY` edge: Spec → Task
- `action` → display name (falls back to `description` for backward compatibility)

**Example:**
```yaml
# Schema: .mxagile/schemas/task.schema.json
ID: TASK-001
spec: SPEC-001
req:
  - REQ-001
type: microflow
action: "Create datasource microflow for recent orders list"
detail: >-
  Create ACT_GetRecentOrders in the CustomerPortal module.
  Use XPath constraint $currentUser/Account = [%CurrentUser%].
  Limit result to 10 records, sorted by DeliveryDate descending.
status: pending
wave_id: W01
workpackage_id: WP-ORDERS
depends_on: []
test:
  role: Customer
  steps:
    - open: CustomerPortal.CustomerDashboard_Overview
  expected: "Recent orders list shows at most 10 rows belonging to the current user"
```

---

## Finding (`planning/findings/FIND-NNN.yml`)

Schema: `.mxagile/schemas/finding.schema.json`

Represents a canonical GAP Finding, not an arbitrary observation from a report.
It uses the GAP Verification & Repair lifecycle and does not authorize mutation.
Only `lifecycle_status: VERIFIED` is terminal/closed. `CRITICAL` severity and
`DECISION_REQUIRED` lifecycle status are blocking. Missing, malformed, or
unknown lifecycle values remain unknown; they are not treated as closed.

Key fields include:

- `gap_type`, `severity`, `lifecycle_status`, and `observation`
- Optional explicit `wave_id`, `workpackage_id`, Requirement IDs, Decision IDs,
  repair Task ID, canonical source artifacts, and Evidence references

The Project Status projection may count and link these records. It never
classifies free text, closes Findings, or proposes/executes repairs.

---

## Page (`planning/ui-inventory/<page_id>.yaml`)

Schema: `.mxagile/schemas/page.schema.json` (existing)

See `page.schema.json` for the full field list. `page_id` is the stable logical
MxAgile identity; `page_name` is the mutable current Mendix implementation name.
The filename is a storage convention: historical `<PageName>.yaml` files remain
readable and do not change Page identity. Requirements, Decisions, Tasks, Test
Contracts, Evidence and Parity references use `page_id`, not `page_name`. The Page
artifact participates in traceability as the upstream source of requirements.

`revision_binding` preserves the upstream screen, stable Page, Mendix implementation,
backup/replacement relationship, previous/current revision, delta impact, existing Evidence
references and fingerprinted identity observation. A single `target_revision` field is not
identity proof. Missing/conflicting/stale identity remains PAGE_IDENTITY_UNRESOLVED; only
impacted Pages require rebinding, and unchanged Evidence remains conditional on valid inputs.
Details: [impact-resolution](../.mxagile/policies/impact-resolution.md).

Canonical Findings may carry `claim_provenance` (`DECLARED`, `OBSERVED`, `INFERRED`,
`PROPOSED`) with sources, canonical authority path and report classification. Hypotheses/
proposals cannot be labeled observed defects or declared rules; canonical prevalidation checks
accepted/CONFIRMED authority before promotion. Legacy omission is unclassified, not OBSERVED.
Details: [parity-finding-reconciliation](../.mxagile/policies/parity-finding-reconciliation.md).

**Artifact index consumption:**
- `page_id` is the Page node ID; the filename stem is not a fallback identity
- Pages create `DERIVED_FROM` edges when requirements reference them via `derivedFrom`

---

## Traceability chain

```
pages/PAGE-NNN.yml
    |  (derivedFrom)
    v  DERIVED_FROM edge
requirements/REQ-NNN.yml
    |  (requirements list in spec)
    v  IMPLEMENTED_BY edge
specs/SPEC-NNN.yml
    |  (spec field in task)
    v  IMPLEMENTED_BY edge
planning/tasks/TASK-NNN.yml
    |
    v  (artifact index)
.mxagile/state/artifact-index.json
```

---

## ID rules

| Artifact | Pattern | Example | Filename |
|---|---|---|---|
| Requirement | `REQ-NNN` (min 3 digits) | `REQ-001` | `requirements/REQ-001.yml` |
| Spec | `SPEC-NNN` (min 3 digits) | `SPEC-001` | `specs/SPEC-001.yml` |
| Task | `TASK-NNN` (min 3 digits) | `TASK-001` | `planning/tasks/TASK-001.yml` |
| Page | `PAGE-...` | `PAGE-01` | `pages/PAGE-01.yml` |

IDs are stable: once assigned, they do not change even if the artifact is moved or
superseded. The `status` field handles lifecycle transitions.

---

## Design Contract Source Identity and Canonical Mapping

When a Mocketeer Design Contract is consumed during Discovery, two identity spaces coexist.
Understanding the boundary prevents semantic cross-reference defects.

### Two Identity Namespaces

**Source Identity** (Design Contract namespace):
```
source_system:   mocketeer
source_artifact: <mockup.id>
source_revision: <mockup.revision>
source_type:     requirement | decision | role | screen | flow | gap
source_id:       REQ-066 | DEC-024 | ROLE-MANAGER | ...
```

**Canonical Identity** (project namespace):
```
canonical_type:  requirement | decision | ...
canonical_id:    REQ-068 | DEC-031 | ...   (assigned in Refinement)
```

A source `REQ-066` and a canonical `REQ-066` are DIFFERENT artifacts.
Equal IDs indicate a collision risk, NOT semantic identity.

### Source-to-Canonical Mapping

The mapping lives in `design_contract_provenance.id_map` within the story spec produced by Discovery.
It is populated incrementally:
- Discovery: source side complete; canonical side null / PENDING.
- Refinement: canonical artifacts created; `id_map` entries updated to MAPPED or DIRECT.

The artifact trace index (`.mxagile/state/artifact-index.json`) records relationships within the
canonical namespace. Source-level relationships are preserved in `id_map` entries
(`source_superseded_by`, `source_governs`) so the source graph remains reconstructable.

### Collision Handling

When a Design Contract source ID is already occupied canonically by an unrelated artifact:

1. Set `mapping_status: COLLISION` with `collision_note`.
2. During Refinement, allocate a new canonical ID (e.g., source `REQ-007` → canonical `REQ-012`).
3. Preserve source identity; do not renumber source IDs.
4. Resolve all relationships referencing this source ID through the allocated mapping.

### Source ID Containment — Where DC Source IDs May and May Not Appear

| Location | May contain DC source IDs? | Notes |
|---|---|---|
| `design_contract_provenance.id_map[].source_id` | YES | The designated store |
| `test-contract.proof_points[].traceability.design_contract_elements` | YES | Per proof point |
| `design_contract_ref` (any artifact) | YES — partial | `<mockup.id>@revision=<N>` only, not element IDs |
| `requirement.derivedFrom` | NO | `^PAGE-` IDs only |
| `test-contract.requirement_ids` | NO | Canonical `REQ-NNN.yml` IDs only |
| `test-contract.proof_points[].traceability.requirement_ids` | NO | Optional unique canonical IDs; narrower PP traceability, validated separately from TC coverage |
| `revision.acceptance_decisions` | NO | Canonical `planning/decisions/DEC-NNN.md` IDs only |
| Any invented field (`related_decisions`, etc.) | NO | Not a valid schema field in any canonical artifact |

### Evolved Contract Versions

Requirement, Test Contract, Evidence Manifest, Page, and Task schemas declare
`x-mxagile-contract-version: 2`. Task v2 uses one typed `inspect.type` / `inspect.target` pair for
`entity`, `microflow`, `association`, `rule`, `snippet`, or `page`; `expect` is optional and its
absence leaves semantic verification `NOT_VERIFIED`. The Doctor losslessly projects and can migrate
legacy `inspect.<type>` forms only when exactly one supported target exists. Task artifacts do not
require a separate `schema_version` field. Test Contract artifacts with
`schema_version: 1` remain readable; new producers write `schema_version: 2`.
`proof_points[].traceability.requirement_ids` is optional, unique, and validated independently
from the parent TC's required `requirement_ids`.

Requirement `source` is a finite category (`native`, `legacy`, `migrated`, `stakeholder`,
`security_review`, `design_contract`, or `parity_check`); a Design Contract revision belongs in `source_ref`, not
an ever-growing enum. Historical `design_contract_revN` and ISO-date `created` values are
read-only projected by the Compatibility Doctor. Requirement `created_at` is the current field.

Test Contract proof points may classify `semantic_kind` and list scope-specific
`artifact_invariants`. `CALCULATION` requires a
`calculation_baseline` (metric definition, canonical source, time basis, opening balance,
movement/sign/aggregation rules, scope, and concrete expected example) plus MODEL and BUILD
layers. Structured access dimensions also include `BEHAVIOR`; authorization, discoverability,
and in-page behavior remain separate proof obligations.

Evidence Manifest `created`/`scenarios` and Page `section_id`/navigation `target` have only the
bounded projections documented in `.mxagile/policies/project-compatibility.md`. Page identity and
ACTIVE_TARGET authority remain `page_id`, `source_mockup`, `target_mockup`, and the accepted
revision; the Page schema does not accept a second `active_target` flag. Process State remains
wave-scoped at contract version 1. It retains the finite historical `requirements` annotations
and `verification` build summary without treating them as Task assignments or proof evidence.
Legacy `not_started` means a registered Wave has not entered the lifecycle; normalization grants
no delivery permission and never promotes it to an active phase.

Canonical Decision YAML may project `OPEN` to `PROPOSED` and `ux` to `ux_interaction`.
`DECIDED` is projectable to `CONFIRMED` only with explicit confirmation date and owner;
`decided_at`/`decided_by` map to `confirmed_at`/`confirmed_by` without conflicting values.
The controlled `LEGACY_DECISION_ALIASES_V1` repair preserves comments and unrelated bytes.
Historical Decision Markdown remains non-authoritative. Mission slugs may contain hyphens;
normalization never renames a Mission to match a stale Epoch.

### Intake Failure Semantics

A confirmed Design Contract decision (`CONFIRMED_BY_STAKEHOLDER` / `CONFIRMED_BY_SOURCE`) that
materially governs an imported requirement must be dispositioned before intake reports `COMPLETE`.
Valid dispositions: DIRECT mapping to existing canonical decision, MAPPED (new canonical decision
created in Refinement), or EXCLUDED (with explicit justification).

If an undispositioned confirmed material decision exists, intake reports `TRACEABILITY_ERROR`.
Refinement MUST NOT start with a known wrong or unresolved canonical reference.

### Concise Worked Example

Source contract `acme/rev5`:
- `REQ-001` (superseded_by `REQ-007`) → story spec entry, `id_map PENDING`
- `REQ-007` → collision with canonical `REQ-007` (unrelated) → `id_map COLLISION`
- `DEC-004` governs `REQ-007` → collision with canonical `DEC-004` (unrelated) → `id_map COLLISION`

After Refinement:
- Source `REQ-001` → canonical `REQ-001` (DIRECT, same content)
- Source `REQ-007` → canonical `REQ-012` (MAPPED, new allocation due to collision)
- Source `DEC-004` → canonical `DEC-009` (MAPPED, new allocation due to collision)
- Canonical `REQ-001` is `status: superseded` with `superseded_by: REQ-012` (resolved from source `REQ-001.superseded_by: REQ-007`)
- Canonical `DEC-009` governs `REQ-012` (resolved from source mapping)
- Pre-existing canonical `REQ-007` and `DEC-004` untouched.

Full policy: `.mxagile/policies/design-contract-intake.md`.

---

## Legacy and migration

Legacy DFC-AI artifacts at `planning/stories/REQ-*.md` are NOT indexed by
`build_artifact_index.py`. They must be converted by `scripts/canonicalize_artifacts.py`
(orchestrated via `scripts/migrate-stories.ps1`) to produce canonical `.yml` files.

A project is not fully native until `artifact_canonicalization: complete` in
`.mxagile/migration/state.yaml`.

See `.mxagile/skills/migration.md` for the canonicalization lifecycle.

### Contract migration record

`.mxagile/schemas/contract-migration.schema.json` validates only the nested
`contract_migration` record in existing `.mxagile/migration/state.yaml`, not its historical
root fields. Schema version is `"1"`; states are PLANNED, NEEDS_REVIEW, NEEDS_HUMAN,
COMPLETE and FAILED. COMPLETE requires `completed_at`; other states keep it null.

Source/target snapshots contain `contract_version: core-contract-reconciliation/1`, a map
of normalized JSON-schema hashes and their aggregate fingerprint. Contract/plan/source
fingerprints use `sha256:<64hex>`; Core/previous commits are nullable SHA40. Formatting and
key order are ignored, but schema content is not. Planned repairs, applied source paths,
checked source fingerprint and exact unresolved diagnostic references bind scoped progress.
This record never replaces DFC status, canonicalization history, Wave state or acceptance.

The canonical producer is `scripts/project_compatibility.py`; install/update delegates to
`migrate --apply-safe`, while `contract-snapshot`, migrate without apply, and
`resync-preflight` are read-only. Automatic apply includes only SAFE_DETERMINISTIC repairs;
explicit decisions and reviewed agent candidates remain separate. Unavailable contract
identity or verification is not COMPLETE. See `.mxagile/policies/project-compatibility.md`.

---

## Producer/consumer alignment

| Component | Produces | Consumes | Status |
|---|---|---|---|
| `templates/generic/requirements/template.yml` | `requirements/*.yml` | — | canonical |
| `templates/generic/specs/template.yml` | `specs/*.yml` | — | canonical |
| `templates/generic/tasks/template.yaml` | `planning/tasks/*.yml` | — | canonical |
| `templates/generic/requirements/template.md` | `planning/stories/*.md` | — | discovery authoring format, not indexed |
| `scripts/build_artifact_index.py` | `.mxagile/state/artifact-index.json` | `requirements/*.yml`, `specs/*.yml`, `planning/tasks/*.yml`, `pages/*.yml` | aligned |
| `scripts/canonicalize_artifacts.py` | `requirements/*.yml`, `planning/tasks/*.yml` | `planning/stories/*.md`, `planning/checklists/*.yaml` | canonical converter |
| `scripts/migrate-stories.ps1` | — | calls `canonicalize_artifacts.py` | orchestrator |
| `.mxagile/skills/migration.md` | — | describes canonicalization process | aligned |
| `docs/schemas.md` | — | authoritative contract | this document |

---

## Context Lifecycle Schema (`planning/lifecycle/context-epoch.yaml`)

Schema: `.mxagile/schemas/context-epoch.schema.json`
Documentation: `docs/context-lifecycle.md`
Policy: `.mxagile/policies/context-lifecycle.md`

The Context Epoch schema is NOT an indexed artifact schema.
It is a **mission management schema** for durable resume contracts.

It is not processed by `build_artifact_index.py` or `canonicalize_artifacts.py`.
It is written and read by agents following the context lifecycle policy.

| Feature | Status |
|---------|--------|
| Canonical file | `planning/lifecycle/context-epoch.yaml` (Git-tracked when feature enabled) |
| Local cache | `.concord/scratch/context-epoch.yaml` (gitignored) |
| Enabled by default | No — `context_lifecycle.enabled: false` in config.yaml |
| Schema version | `1.0` |

See `docs/context-lifecycle.md` for full architecture documentation.
