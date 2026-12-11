# Mocketeer Transformation Handoff — apply a Copilot change spec to a mockup file

**Applies to:** a MxMocketeer answer from Microsoft Copilot that contains a
`MXMOCKETEER TRANSFORMATION HANDOFF` comment and a
`<script type="application/json" id="mocketeer-transformation-spec">` block instead of (or as
well as) a complete HTML file. Copilot does this when a mockup is too large to re-emit safely.
**Companions:** `products/MxMocketeer/skills/mocketeer-refinement/SKILL.md` (the spec schema and
change classes — authoritative), `mocketeer-contract-intake.md` §5 (what happens to the new
revision).

## The rule

This is Phase 6 of the Mocketeer refinement flow: Transformation Spec execution.

`scripts/apply-transformation-spec.ps1` is the only authorized path for changing a mockup HTML
file from a Transformation Spec. Nobody edits the mockup by hand or "applies the intent" freely,
and no file is changed without a valid Transformation Spec.

The script is deterministic and fail-closed: every operation must hit its
`match_constraint`, every `precondition` must match, stable ids outside the targets must
survive, and nothing outside the targeted elements may change. On any failure the source file
stays unchanged and the exit code is 1.

## Scope

- Only `change_class: LOCAL_EDIT` or `CROSS_CUTTING_EDIT`.
- Phase 6 does NOT apply FULL_REGENERATION or STRUCTURAL_REFACTOR changes; they go back to
  MxMocketeer, which produces the complete HTML for those: in Copilot, or in the repository
  (`mocketeer-authoring.md` §4).
- The Product Owner asked for the change; the spec is the PO's change, written by MxMocketeer in
  Copilot or by a coding agent following `mocketeer-authoring.md`. A developer's own idea for the
  mockup is not a Transformation Spec.

## Steps

1. Save the spec: `python3 -I <ext>/bin/mocketeer-extract.py handoff COPILOT_ANSWER --out spec.json`
   (the answer as `.txt` or `.html`; exit 2 = no handoff block in it).
2. The source mockup must be the stored revision named in `source_revision`
   (`design/mockups/<id>/r<source_revision>/source.*`). Work on a copy, never on the stored file.
3. Dry run: `pwsh -File <ext>/scripts/apply-transformation-spec.ps1 -HtmlFile COPY -SpecFile spec.json -DryRun`.
   A failure names the operation and expected vs found content: report it to the PO, do not
   adjust the spec yourself.
4. Apply: same command without `-DryRun`, with `-OutputFile NEW.html`.
5. The result is a new revision with `refinement_status: PROPOSED` and `active_target: false`.
   The script embeds the spec in the contract for audit.
   It writes to revision_history and revision_delta only what actually changed.
   For `business_flow_impact: NONE` it writes no flow, story or implementation effects into `revision_delta`.
6. Take `NEW.html` through `mocketeer-contract-intake.md` §5 like any revision: `check`,
   `extract`, `verify_functional_contract.py --previous`, one CR row. It becomes the build
   target only when the user accepts it (`mocketeer-authoring.md` §6: `CONFIRMED` row, then `accept`).
7. Give `NEW.html` back to the Product Owner so the next Copilot refinement starts from it.

The script needs PowerShell 7 (`pwsh`). Without it, say the handoff cannot be applied here — do
not emulate the script.
