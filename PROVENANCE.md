# Provenance

Source: MxAgile repository, commit `93866ce` (2026-12-10); files and hashes at import in
`ORIGIN.json`. Since 2026-12-11 the extension is their canonical home.
Toolkit conventions referenced (not copied): mxcli-project-toolkit `a6c135f`.
mx-office behaviour referenced (not copied): mx-office `02cae77`.

## Imported from MxAgile

| Path | Why |
|---|---|
| `products/MxMocketeer/**` | The Mocketeer product. Its files are the physical source of the Microsoft Copilot agent (prompt length limit, two-field skill frontmatter, `.txt` golden asset), so they are not condensed or reworded. |
| `.mxagile/schemas/business-flow.schema.json` | `verify_functional_contract.py` reads it at runtime (`parents[3]/.mxagile/schemas/…`); without it, flow checks degrade silently. |
| `.mxagile/schemas/test-contract.schema.json` | Defines the proof-point shape the verifier emits; a product test validates against it. |
| `scripts/mermaid_generator.py` | Named in contracts' `_flows_note` as the way to render flows. |
| `scripts/apply-transformation-spec.ps1`, `tests/test-transformation-behavioral.ps1`, `tests/fixtures/transformation/` | The Phase 6 executor and its behavioural tests against a real mockup fixture. |

Two imported product tests still need MxAgile Core files the extension does not carry; `tests/run.py`
deselects them and prints them as NOT RUN with the reason:
`test_framework_keeps_only_canonical_mocketeer_sources` (Core projections and generator) and
`test_debt_generates_existing_tc_schema_candidates_without_html_authority` (Core skill
`verification-plan.md`).

Changed after import (the extension is canonical):
- `products/MxMocketeer/system-prompt.md`, `skills/mocketeer-refinement/SKILL.md`: the
  developer side is "the MxAgile Extension transformation tool", and the target becomes active
  only on developer acceptance — no "MxMocketeer Agent" there any more.
- `products/MxMocketeer/tests/test-transformations.ps1`: the Phase 6 assertions read
  `skills/mocketeer-transformation-handoff.md` instead of `.mxagile/agents/mocketeer-agent.md`;
  the revision_history assertion also accepts the skill's wording.

Not carried: `.mxagile/agents/mocketeer-agent.md`. It wrapped intake, revision acceptance and
Phase 6 in MxAgile Core's lifecycle. With the toolkit, intake and revisions are the two contract
skills, Phase 6 is the script plus `skills/mocketeer-transformation-handoff.md`, and acceptance
is `mocketeer-extract.py accept` (a pointer file instead of rewriting the accepted mockup, so
stored revisions stay immutable).

MxAgile installed the seven product skills into consumer projects' agent skill folders so that
coding agents could create and refine mockups there. The extension routes them instead, through
`skills/mocketeer-authoring.md`, which adds the repository-specific rules (working copy, checks,
acceptance, adopting a mockup without a contract).

## Condensed for the toolkit

### `skills/mocketeer-contract-intake.md` and `skills/mocketeer-contract-map.md`

From `.mxagile/policies/design-contract-intake.md` (652 lines), `mockup-lifecycle.md`,
`agents/mocketeer-agent.md`, and the Design Contract skill.

Kept:
- the three layers of a mockup and the rule to read the contract, not only the picture;
- exactly one `mocketeer-spec` block; malformed JSON stops intake; schema versions 1 / 1.0 / 1.1;
- source and project identity are separate; equal ids are a collision risk, never identity;
  source ids stay namespaced and live in an id map;
- the status mapping (confirmed, derived, recommendation, assumption, conflicting, open,
  accepted risk, rejected, superseded);
- `can[]` / `cannot[]` exactly as written; omitted = unknown; `cannot` → negative proof;
  no `System.UserRole.Name` string checks;
- the four-part decision qualification test;
- every source acceptance criterion is accounted for;
- `mendix_candidates` only when `confirmed: true`, as hints;
- handoff readiness is an upstream assertion; prototype PASS never proves the app;
  `required_consumer_verification` becomes test-plan debt;
- obsolete or superseded intent never authorises deleting built functionality;
- intake results COMPLETE / PARTIAL / FAILED / TRACEABILITY_ERROR;
- the mockup is read-only for the consuming agent.

Changed to fit the toolkit:
- story specifications, canonical REQ/SPEC/TASK files and `design_contract_provenance` →
  BRD use cases, `PROJECT.md` rows and `design/mockups/<id>/id-map.md`;
- "consume CONFIRMED_BY_STAKEHOLDER directly" → recorded as ASSUMED with the source cited and
  confirmed by the user at the next gate, because the toolkit counts a decision as CONFIRMED
  only when the user answered it in chat;
- revision impact propagation → one CR row per revision (`change-intake.md`);
- DECISION REQUIRED blockers → the gate's question batch; nothing blocks an agent.

Left behind (MxAgile Core lifecycle, not needed with the toolkit): canonical id allocation
algorithm, Refinement/Verifying phases, test-contract and verification-plan materialisation,
Doctor checks of the id map, `access_dimensions` vocabulary (M2/M3 did not need it).

## New in the extension

- `bin/mocketeer-extract.py` — written for the extension (MxAgile had extraction only inside
  `build_artifact_index.py` and `mermaid_generator.py`).
- `bin/vendor-into-brain.py`, `tests/` (except the imported behavioural suite), `examples/company-brain/`.
- `skills/mocketeer-transformation-handoff.md`, `skills/mocketeer-authoring.md`.
- `bin/harness-hook.py`, `bin/wire-copilot.py`, `skills/toolkit-on-copilot.md`. Written from the
  public VS Code documentation (microsoft/vscode-docs: agent-customization/hooks.md,
  custom-agents.md, migrate-customizations.md, reference/custom-agent-file-reference.md,
  approved 2026-12-09) and the GitHub Copilot hooks and custom-agents references (github/docs),
  fetched 2026-12-11. Toolkit behaviour (hook files, `install-claude-hooks.sh` registration,
  agent stubs) read at toolkit `a6c135f`; no toolkit file is copied or modified.
- `bin/parity.py`, `skills/mocketeer-parity.md` (M2). Rules restated, not copied, from MxAgile
  `93866ce` policies `ui-parity.md`, `observe-before-mutate.md`, `ui-element-selection.md`,
  `scss-engineering.md`: the seven dimensions, the status words, "visual PASS + content FAIL =
  FAIL", DOM text for content, no inference across proof levels, reverse-parity classes, the
  widget escalation ladder and theme-first styling. Left behind: MxAgile's evidence-layer names
  (STATIC … FRONTEND) and Doctor coupling; the toolkit's module review (stage 4d,
  `design-audit.js`, read at `a6c135f`) stays the design-quality check and is referenced, not
  duplicated.
- `mocketeer-extract.py stale` and `report` (M3, office view). From MxAgile `test-staleness.md`
  (CURRENT / STALE, never delete what went stale). Evidence strength is left to the toolkit's
  `coverage-ledger.md` and `journey-proof.md` instead of MxAgile's evidence levels.
- `skills/concord.md`, `bin/start-concord-mcp.py`, `templates/concord/` (M4). From MxAgile's
  `scripts/start-concord-mcp.ps1` (reads `.mcp.json`, sets env, runs the command) and its
  Concord delegation assessment (a tool integration, not an agent harness), plus the toolkit's
  `parallel-builds.md` merge order (`mxcli git merge`, `mx merge`, then Studio Pro). New: the
  project-root binding check and the refusal of a committed bridge token. No Concord server was
  available; only the launcher's behaviour is tested, with a fake server.
- `bin/mocketeer-compare.py`, `skills/mocketeer-compare.md`, the optional `mockup.variant_of`
  field (`products/MxMocketeer/skills/mocketeer-design-contract/SKILL.md`) and its check in
  `mocketeer-extract.py` (variant comparison). New; no counterpart in MxAgile or the toolkit.
  The rule that equal ids are a hint, never identity, is MxAgile's intake rule applied to screens.
