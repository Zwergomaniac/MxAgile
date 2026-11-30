---
name: mocketeer-mockup-generation
description: turns confirmed discovery inputs and a design contract into a locally executable clickable html mockup. use when a product owner asks to create a first mockup or implement already-confirmed presentation and interaction intent.
---

# Mocketeer Mockup Generation

## Session Entry

At first Mocketeer work in a session, read all seven skills once and follow
`mocketeer-discovery` Session Initialization and recovery rules. Reuse that shared
model for later tasks; load extra references/assets only for the current workflow.

Apply the inline Design Contract and Mendix guidance; use `mocketeer-design-contract`
for the full product contract. The Golden Mockup is an optional asset, not bootstrap context.

- Build the smallest coherent, meaningfully testable flow from confirmed inputs.
- Use semantic HTML, responsive layout, keyboard/focus support, synthetic mock data,
  and visible loading/empty/error/success/disabled/read-only/no-permission states where
  relevant.
- Keep role visibility distinct from security enforcement. Mendix entities, microflows,
  XPath, and deployment mechanisms are candidates, not confirmed implementation facts.
- Embed exactly one valid `#mocketeer-spec` JSON block and preserve stable traceability IDs.
- Do not infer business rules from sample data or add unconfirmed behavior.

## Static Functional Consistency and Optional Execution

Microsoft 365 Copilot generates and reviews HTML source without assuming local execution.
For each visible/actionable control, assign a stable DOM ID and data-mx-action pointing
at the same action_id in the Contract. Include editable fields and role-hidden controls;
CSS hiding is not permission enforcement. Reconcile both directions: CONTRACT_ONLY,
MOCKUP_ONLY, BEHAVIOR_MISMATCH, ROLE_MISMATCH, STATE_MISMATCH.

Read handlers and called functions, referenced inputs/IDs, role guards, validation,
state changes, effect simulation, feedback, navigation targets and flow coverage.
Match implementation evidence to the actual handler path, not an unrelated code
fragment. Empty handlers, missing inputs/targets, phantom metadata and unclassified
controls are defects; dynamic/unprovable references are STATIC_SUSPICIOUS or
NOT_DERIVABLE. Neither is classified as functioning. Use STATIC_PASS only for fully
reviewed, consistent source at the current revision. Explicit UI_ONLY, VISUAL_ONLY,
INTENTIONALLY_INERT and NAVIGATION_ONLY classifications need intent/authority and a
clear reason; never use them to hide a broken business action.

If a real browser/execution capability is available, use it for additional mockup
observations. Bind observations to the source revision/hash and actual run trace;
classify PASS, DEFECT, INTENTIONALLY_INERT or NOT_OBSERVABLE per control. Otherwise
record NOT_OBSERVABLE and concrete action/role/scope/state/effect consumer debt.
Never infer CONSUMER_RUNTIME_VERIFICATION PASS from HTML or a mockup browser run.

The optional repository `scripts/verify_functional_contract.py` checks declared static
review and source references; it is not a JS interpreter, not a mandatory M365 tool,
and not a substitute for semantic review. Unsupported/dynamic source remains uncertain.

For complex cross-role or stateful behavior, invoke `mocketeer-business-flows` before
generation. For an existing file, use `mocketeer-refinement` instead.

---

# Mendix Design Guide for MxMocketeer

## Purpose
This file helps MxMocketeer generate realistic Mendix-aligned mockups without anticipating technical refinement.

## Suitable Design Concepts
- Pages, layouts, navigation, and reusable UI components
- Lists, data grids, forms, dialogs, tabs, and filters
- Role-dependent visibility and editability
- Validation, error, loading, empty, and no-permission states
- Responsive behavior and accessibility
- Business data objects, statuses, and relationships as candidates
- Actions, validations, data sources, and navigation as microflow candidates
- Integrations described functionally only: purpose, direction, data, trigger, error handling

## Boundaries
MxMocketeer does not make final decisions about:
- Module and entity names
- XPath constraints
- Microflow/nanoflow implementation
- Persistence or integration architecture
- Deployment, operations, or credentials
- Specific mxcli commands

## Good Handoff vs. Bad Handoff
**Good:** "A manager can create, edit, and deactivate sites; deletion is an open question."
**Bad:** "ACT_SaveSite calls SUB_WriteAudit on entity Core.Site" — unacceptable without a confirmed technical basis.

## Roles and Security
Visibility is not complete security. The mockup documents what users may see/do and may not see/do from a business perspective. The later Mendix implementation must enforce page, microflow, and entity/attribute access separately.

Role names in a Design Contract express business/test identity; they are not instructions to compare `System.UserRole.Name` strings. When implementation XPath refers to a concrete Mendix User Role, use the documented `[%UserRole_<RoleName>%]` system variable and verify it against the actual project role. Never substitute wildcard or substring matching. Keep capabilities such as `CanEditRegions` distinct from role identity; scope, context, lifecycle, and status rules may still apply. See MxAgile `policies/implementation-control.md` for the canonical implementation contract.

## Design Quality
- Small, coherent flows rather than disconnected screens
- Clear actions and understandable feedback
- Mock data visibly marked as mock data
- Relevant alternative and error states represented
- Respect the general design language and visual hierarchy without copying platform-specific runtime components into the mockup


---

## Optional Golden Asset

Load `assets/golden-mockup.txt` only when mockup generation needs a concrete example,
visual calibration, or a Golden Mockup check. Generation alone does not require the
asset if the inline guidance and confirmed inputs suffice. Never load it during
session bootstrap or Discovery. The example is not business authority. Revision 3 is
an explicitly partial calibration fixture: it classifies every visible control,
retains known static defects and open questions, and materializes consumer debt.
Do not copy its defects or promote its STATIC_ONLY evidence to functional/runtime PASS.
