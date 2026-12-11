# Mocketeer Parity — does the built page match the accepted mockup?

**Applies to:** any coding agent reviewing or changing a built Mendix page that has a screen in
the active MxMocketeer target (`design/mockups/<id>/ACTIVE.json`).
**Complements, never replaces:** the toolkit's `skills/module-review.md` (stage 4d design rubric,
`design-audit.js`) and `page-fidelity.js`. Those judge whether a page is good and whether its
wireframe text appears. This skill judges whether it matches *the accepted target revision* in
seven separate dimensions, with evidence per dimension.
**Tool:** `bin/parity.py` (plan / check / html). Records live next to the toolkit's reviews:
`design/ui-reviews/<Page>.parity.json` and `.parity.html`.

## 1. The seven dimensions — never one score

| Dimension | Question | Evidence a PASS needs |
|---|---|---|
| visual | Does it look like the screen (layout, hierarchy, spacing, colour)? | `screenshot` |
| content | Are the labels, headings, captions and messages the contract's? | `dom_text` per checklist text |
| structure | Same regions, order, grouping, widget kinds? | `dom_selector` |
| state | Do empty, error, loading, no-permission and dialog states exist and look right? | `interaction_test` or `screenshot` per state |
| interaction | Does every in-scope action do what the contract says? | `interaction_test` per action |
| responsive | Does it adapt as `responsive_intent` says? | `screenshot` per viewport |
| role | Does each role see and do exactly what the contract allows — and not more? | `role_test` per role and per negative check |

Statuses: `PASS`, `FAIL`, `PARTIAL`, `NOT_VERIFIED`, `CONFLICT`, `NOT_APPLICABLE` (with a reason),
`STALE` (set by the tool, never by you).

Rules the tool enforces, so you cannot talk around them:

- **Visual PASS + content FAIL = FAIL.** A page that looks right with the wrong words is wrong.
- **Content needs DOM text.** A screenshot never proves content; read `innerText` from the page.
- **Page captured is not interaction verified.** Interaction PASS needs a passing test for every
  action in the checklist. Opening the page proves nothing about its buttons.
- **No inference across proof levels.** Seen < structurally observed < interaction verified <
  state verified < role verified. A lower level never stands in for a higher one.
- **Only `LIVE_PARITY` evidence reaches PASS.** `SMOKE` and `REFERENCE_VS_MODEL` (model read,
  no running app) end at NOT_VERIFIED even when every dimension claims PASS.
- **Parity is not compliance.** NOT_VERIFIED is not FAIL and not PASS. Report it as such.
- **A newer accepted revision makes every PASS STALE.** Re-verify; do not carry passes forward.

Overall = the worst present of FAIL > CONFLICT > STALE > NOT_VERIFIED > PARTIAL > PASS, computed by
`parity.py check`. Never write an overall yourself.

## 2. Workflow

1. **Plan** the record from the accepted revision (the source under `r<rev>/` named in
   `ACTIVE.json`):
   `python <ext>/bin/parity.py plan design/mockups/<id>/r<rev>/source.html SCREEN-ID --page <Module.Page> --out design/ui-reviews/<Page>.parity.json`
   The checklist lists the contract's texts, actions, states, viewports, roles and negative
   role checks for that screen. Remove a checklist entry only with a reason in that dimension
   (e.g. a mockup-only spec footer is `PLATFORM_BOUNDARY`, see §4).
2. **Observe** the running app (`./mxcli run --local` or the project's Docker runner), with demo
   data seeded — an empty page proves nothing. Use the toolkit's `test-app` / Playwright path:
   DOM text for content, a test per action, one login per role.
3. **Record** per dimension: status, evidence entries `{type, item, passed, ref}` (`item` must be
   the checklist entry it proves, `ref` the screenshot or test file), and deviations
   `{item, expected, actual, severity}` for anything not PASS.
4. **Check**: `python <ext>/bin/parity.py check design/ui-reviews/<Page>.parity.json --store design/mockups`.
   Exit 0 only for PASS. Read its findings: they name every claim it downgraded.
5. **Report**: `python <ext>/bin/parity.py html … --out design/ui-reviews/<Page>.parity.html` — a
   self-contained page (mx-office shows it under Documents). A FAIL or CONFLICT the user must
   decide goes to PROJECT.md as an open question, or through mx-office's
   `office-workers escalate` when the project uses it.

## 3. Observe before you mutate

Before changing SCSS, a widget type, page structure, user-visible content or role-visible
behaviour of a page that has a parity record:

1. Baseline: run step 2–4 on the page as it is now (keep the record; it is the "before").
2. Reconcile open deviations with existing open questions and CR rows — do not fix twice.
3. Make the change only after the target is accepted (`ACTIVE.json`), never against a
   `working.html` draft.
4. Re-verify every dimension the change can touch, then `check` again. A fix for one dimension
   must not turn another from PASS to FAIL.

Choosing what to build with:

- **Select widgets by user intent**, not by habit. No DataGrid2 for a short read-only list, no
  disabled text boxes to show values. Escalate only as far as needed: standard widget → Atlas
  class or design property → company component → project composition (snippet / building block)
  → custom pluggable widget (justify in PROJECT.md why the earlier rungs do not suffice).
- **Theme first.** Colours, spacing and type go into the theme (`custom-variables.scss` and the
  module's theme SCSS, composed from `main.scss`). No inline styles, no one-page overrides that
  patch a theme gap. See the `theme-styling` and `atlas-design` skills.

## 4. Reverse parity — what the page has that the mockup does not

Classify every built element without a counterpart on the screen:

| Class | Meaning | What to do |
|---|---|---|
| `DESIGN_CURRENT` | the mockup has it under another name or screen | link it in the id map |
| `LEGACY_RETAINED` | kept on purpose from before the mockup | needs a decision row |
| `ORPHANED_IMPLEMENTATION` | nobody asked for it | open question to the user |
| `PLATFORM_BOUNDARY` | exists only because of Mendix (or only in the mockup, e.g. the spec footer) | note it, no action |
| `EXPLICITLY_DEFERRED` | the contract defers it | note the deferring id |

Record them in `reverse_findings` `[{element, classification, ref}]`. **Never delete** an
orphaned implementation on your own; the tool reports it as a decision, nothing more.

## Never

- Never write PASS without the evidence type the table names; never claim PASS from a screenshot
  for content, interaction or role.
- Never edit the computed overall, `target`, or a STALE marking by hand; re-plan or re-verify.
- Never compare against `working.html` or a revision that is not the active target.
- Never let parity replace the toolkit's module review or journey proof; they answer other
  questions.
