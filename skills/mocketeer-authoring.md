# Mocketeer Authoring — create or refine a MxMocketeer mockup in the repository

**Applies to:** a coding agent (Claude Code, GitHub Copilot in VS Code, Codex, …) that creates,
refines or adopts a MxMocketeer mockup inside the project, instead of or alongside the
MxMocketeer agent in Microsoft Copilot. Same product, same Design Contract, same rules: the
agent plays MxMocketeer, the user is (or speaks for) the Product Owner.
**Companions:** the seven product skills under `products/MxMocketeer/skills/` (authoritative for
content), `mocketeer-transformation-handoff.md` (the executor), `mocketeer-contract-intake.md`
(what happens to every revision afterwards).

## 1. Session start

1. Read all seven `products/MxMocketeer/skills/mocketeer-*/SKILL.md` once, starting with
   `mocketeer-discovery` (its Session Initialization applies here unchanged). Load the golden
   mockup asset only when you generate HTML and need the example.
2. `products/MxMocketeer/system-prompt.md` is the Copilot agent's prompt. Its rules apply; its
   transport rules (`.txt` uploads, output size limits) do not.
3. Find the working copy: `design/mockups/<mockup.id>/working.html` by default; keep an existing
   location if the project already has one. Stored revisions (`design/mockups/<id>/r<rev>/`)
   are immutable and never edited.

## 2. Who confirms what

- Ask the user the discovery questions, a few at a time, as the discovery skill says.
- A requirement or decision is `CONFIRMED_BY_STAKEHOLDER` only when the user confirmed it in this
  chat, and the contract cites that (source: chat, date). `CONFIRMED_BY_SOURCE` needs a source
  document that says it. Everything you inferred is `DERIVED`, `RECOMMENDATION`,
  `ASSUMPTION_REQUIRES_APPROVAL` or `OPEN` — never confirmed by you.
- You never accept your own revision (§6).

## 3. Create a new mockup

Follow discovery → design contract + business flows → mockup generation. The result is one HTML
file holding the clickable prototype, the `data-mx-*` anchors and exactly one `mocketeer-spec`
block. Revision 1 is `lifecycle_status: SOURCE`. Then run the checks in §5.

## 4. Refine an existing mockup

Classify the change with `mocketeer-refinement` before touching anything.

| Class | How in the repository |
|---|---|
| `LOCAL_EDIT`, `CROSS_CUTTING_EDIT` | Write a Transformation Spec (schema in `mocketeer-refinement`) to a file and apply it with `scripts/apply-transformation-spec.ps1` as in `mocketeer-transformation-handoff.md` steps 2–5. No hand edits. |
| `STRUCTURAL_REFACTOR`, `FULL_REGENERATION` | Edit a copy of the working file directly, following `mocketeer-refinement` and `mocketeer-preservation`: inventory actions, flows and steps first; keep every unaffected id, screen, rule and data set. |

Every refinement is a new revision: `revision` + 1, `previous_revision`, `REFINED_TARGET`,
`refinement_status: PROPOSED`, `active_target: false`, `change_scope`, and append-only
`revision_history`, `revision_delta`, `preservation` with only what actually changed.

## 5. Checks before you show the result

Run all of them; a failure is reported, not worked around.

1. `python3 -I <ext>/bin/mocketeer-extract.py check NEW` — exit 0.
2. `… anchors NEW` — every screen and action of the contract has a visible element.
3. For a refinement: `… diff OLD NEW` — exit 0, or every flagged id is explained to the user
   and recorded in `revision_delta` before you continue.
4. `python3 -I <ext>/products/MxMocketeer/scripts/verify_functional_contract.py NEW [--previous OLD]`
   — preservation `FAILED` means stop: the revision is not delivered.
5. Open the prototype in a browser when one is available and click through the changed screens;
   say so if you could not.

Then `… extract NEW --out design/mockups` and take the revision through
`mocketeer-contract-intake.md` (§5 for refinements).

## 6. Acceptance — the user decides

Show the user: `change_scope`, the `diff` result, the verifier result, open questions that
block implementation. Ask whether this revision becomes the build target.

- **Yes:** record a `CONFIRMED` row in `PROJECT.md ## Decisions` (quote the user), then
  `… accept NEW --store design/mockups --decision <row id>`. It writes
  `design/mockups/<id>/ACTIVE.json`; the earlier active revision is superseded there. The mockup
  file itself is not changed. Copy NEW over the working file.
- **No:** leave `ACTIVE.json` as it is; the stored revision stays a rejected proposal. Record
  the reasons as open questions.

## 7. Adopt a mockup that has no contract

An older or hand-built mockup can be brought under MxMocketeer here. This is the only way a
contract is added to it; the consuming agent in intake never reconstructs one.

1. Treat the adoption as revision 1 (`SOURCE`) of a new `mockup.id`; record the original file
   path and hash in `sources[]`.
2. Build the contract from the user's answers and the project's requirement sources (§2 rules
   apply). What the prototype shows is evidence (`OBSERVED`), not a confirmed requirement.
3. Map each contract screen and action to an existing element and add only `data-mx-*`
   attributes, the `MXMOCKETEER DESIGN CONTRACT` comment and the `mocketeer-spec` block.
4. Prove the visible prototype did not change: `git diff --word-diff` against the original may
   show only those additions. Anything else is a refinement and waits for §4.
5. Login, password and session screens and the demo role switcher go to
   `platform_boundaries[]`.
6. Scripts and styles in separate files stay where they are; note in `sources[]` that stored
   revisions hold the HTML file only.
7. Run the checks in §5, then ask for acceptance as in §6: an adopted contract is a proposal of
   yours until the user says yes.

## Never

- edit a stored revision or `ACTIVE.json` by hand;
- apply a Transformation Spec any other way than with the script, or emulate the script;
- mark anything confirmed that the user did not confirm;
- accept a revision without the user's yes and a `PROJECT.md` decision row.
