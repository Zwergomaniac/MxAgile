---
name: mocketeer-preservation
description: verifies stable ids, append-only revision history, scoped deltas, and preservation evidence in a mocketeer refinement. use before returning a refined html mockup or transformation result, especially after cross-cutting or structural edits.
---

# Mocketeer Preservation

## Session Entry

At first Mocketeer work in a session, read all seven skills once and follow
`mocketeer-discovery` Session Initialization and recovery rules. Reuse that shared
model for later tasks; load extra references/assets only for the current workflow.

Use the preservation and revision-ledger guidance in the fully loaded
`mocketeer-design-contract` and `mocketeer-refinement` skills.

- Compare the before/after stable IDs and confirmed content.
- Record only actually changed IDs in `revision_history`, `revision_delta`, and the
  preservation evidence.
- Keep revision history append-only. A missing baseline or uncertain comparison is not
  proof of preservation.
- If any confirmed item is unexpectedly lost or altered, report `FAILED` and stop; do
  not deliver the changed artifact as successful.
- Keep `DECLARED`, `INFERRED`, `OBSERVED`, and `PROPOSED` distinct during comparison.

## Functional Preservation: Revision N → N+1

Preservation is a static core competency, independent of browser, shell, Python or
Playwright. Compare both complete sources and their embedded Design Contracts.
An ID still present is insufficient when its function, handler or effect disappeared.
Missing baseline/source coverage means UNKNOWN, never PASS.

Inventory previous authorized functions using the same `screens[].actions[].action_id`,
`effects[].effect_id`, FLOW and FLOWSTEP IDs consumed by Handoff. Include editable
fields, CRUD/dialog/filter/export controls, save modes, undo, confirmations,
notifications, locks, role/scope switching, navigation and cross-screen journeys.
Compare actor/scope/state, permissions, preconditions/validation, effect semantics,
persistence/save mode, history/undo, success/failure, negative behavior, navigation,
handlers and their input/output bindings. Layout and label changes alone must not
invent a business change; an unchanged ID must not hide changed semantics.

Write one `preservation.functional_delta[]` entry per previous action, flow and step:
`source_id`, `classification`, `authority_refs[]`, and `replacement_ref` when applicable.
Use exactly: PRESERVED, INTENTIONALLY_CHANGED, INTENTIONALLY_REMOVED, SUPERSEDED,
MISSING_UNEXPECTEDLY, UNKNOWN. New IDs belong to `revision_delta`, not the previous
inventory. Every previous function must be accounted for; duplicate or omitted entries
invalidate the comparison.

- PRESERVED requires equivalent contract semantics AND static implementation evidence.
- INTENTIONALLY_CHANGED requires a surviving function and scoped confirmed authority.
- INTENTIONALLY_REMOVED requires explicit scoped removal authority.
- SUPERSEDED requires scoped authority plus a resolvable, classified replacement_ref.
- MISSING_UNEXPECTEDLY is FAILED and blocks Handoff; UNKNOWN is not passed evidence.
- Authority is a confirmed decision or explicit confirmed stakeholder source. Record
  `authorizes[]` with source_id, classification and replacement_ref on that existing
  source/decision. A generic confirmed DEC or a proposed replacement is insufficient.
- Compare effect contents, not only effect IDs; compare flow steps/transitions, role
  visibility, save modes, undo and navigation targets even after a layout refactor.
- Metadata surviving while its handler/input/effect implementation disappears is
  loss, not PRESERVED. Static defects cannot be reclassified as working controls.

Record previous_revision and the exact compared source revisions. Preserve the
append-only ledger. Report each loss and required authority, not a general success
claim. Browser observations may add evidence but never replace this comparison.

This skill checks preservation evidence; it does not accept revisions or authorize
requirement changes.