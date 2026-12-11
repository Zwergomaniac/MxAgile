# MxMocketeer v3

MxMocketeer is a discovery, requirements, UI/UX, and HTML mockup agent for Mendix and digital transformation projects. Product Owners and key users develop clickable prototypes through conversation. Requirements, decisions, roles, rules, assumptions, and traceability travel invisibly as an embedded Design Contract inside the same HTML file.

## Skills

```
products/MxMocketeer/
    system-prompt.md          — always-on identity, safety, and stop conditions
    suggested-prompts.md      — Product Owner starter prompts
    agent-builder-setup.md    — packaging and host setup guide
    README.md

    skills/mocketeer-*/SKILL.md — seven substantive, canonical product skills
    skills/mocketeer-mockup-generation/assets/golden-mockup.txt — optional HTML-source example
    tests/
        preservation-acceptance.md
        test-mocketeer-validation.ps1
        test_mocketeer_skills.py
```

## Setup

1. Paste `system-prompt.md` into the Agent **Instructions** field.
2. Add the seven `skills/mocketeer-*/SKILL.md` files to Microsoft Copilot as seven
    independent Skills. Each file includes substantive domain guidance and the required
    two-field YAML frontmatter. Make the generation skill's Golden HTML asset separately
    retrievable as described in `agent-builder-setup.md`.
3. For consumer repositories, run the normal MxAgile setup/update. `install-core.ps1`
    copies these seven product skills into `.mxagile/skills/`, then
    `generate-mxagile-platform-skills.ps1` projects them into Claude, Copilot, and
    portable/Concord discovery directories.
4. Claude/Concord users receive the same source through the normal MxAgile installer;
    there is no product-specific bundler or alternate package.
5. Add the entries from `suggested-prompts.md`, name the agent **MxMocketeer v3**, and
    publish with limited pilot scope.
6. Run the preservation acceptance procedure before broad rollout.

See `agent-builder-setup.md` for the manual Copilot steps and the normal MxAgile
installer/generator paths.

## Product Owner Usage

**New design:** Start a conversation → answer focused questions → receive HTML mockup.

**Refinement:** In Microsoft Copilot, upload the existing mockup as `.txt` containing the complete HTML source → request change → agent reads the source and Design Contract, preserves unrelated content, produces the next complete HTML revision.

**Handoff:** Upload the finalized mockup as `.txt` containing the complete HTML source → request readiness review → open business questions identified → hand off to development / MxAgile.

## Design Contract

Every MxMocketeer output is a self-contained HTML file containing:
- Visible clickable prototype (HTML + CSS + JavaScript)
- Embedded machine-readable Design Contract (`<script type="application/json" id="mocketeer-spec">`)

The contract preserves requirements, decisions, roles (with positive and explicit negative capabilities), business rules, flows, states, assumptions, open questions, and traceability across iterative refinements.

The optional `assessment` block records maturity dimensions, identified gaps, and readiness state (`PROTOTYPE_READY`, `REFINEMENT_REQUIRED`, `HANDOFF_READY`, `BLOCKED`). A visually complete prototype is not automatically development-ready.

Canonical schema content: `skills/mocketeer-design-contract/SKILL.md`

### Capability-Aware Functional Handoff

Microsoft 365 Copilot is the primary host. Preservation and Static Functional
Consistency work from supplied HTML/JS and the embedded Contract; they require no
browser, Playwright, shell, local server or Python execution. Source access and
confirmed business authority remain necessary. Previous functions cannot silently
vanish: every action/flow/step has a functional_delta classification and scoped
change/removal/replacement authority. Matching IDs alone are not preservation.

STATIC_ONLY can be ready with complete passed preservation/static/completeness checks,
NOT_OBSERVABLE mockup runtime and concrete consumer verification debt. Optional actual
browser execution can add MOCKUP_RUNTIME_VERIFIED evidence, never consumer runtime PASS.
MxAgile consumes structured action/role/scope/state/effect obligations through existing
intake, Test Contract and Verification Plan skills, not business reconstruction from HTML.
Legacy contracts remain readable as unassessed input; missing proof is not readiness.

An optional repository-only read-only helper checks declared static review plus bounded
source references. It is not a general JavaScript analyzer or business-authority engine,
not a required M365 capability, and not an installed Core consumer command:

```powershell
python .\products\MxMocketeer\scripts\verify_functional_contract.py .\current.html --previous .\previous.html
```

Comments and string-only snippets do not count as implementation evidence; non-executable
script types are excluded. Module-to-inline bindings remain suspicious until scope is
resolved. For arbitrary/dynamic code, semantic source review must resolve uncertainty;
a matching snippet does not prove a business effect. The helper returns structured debt and draft
TC-schema candidates only; canonical mapping, accepted ACs, ID allocation and later VPL
activation remain MxAgile responsibilities. Live M365 retrieval/execution behavior still
requires the host acceptance procedure; repository tests do not prove it.

### Frozen Mocketeer Verification — 2026-11-26

The product hardening was frozen before release verification; no further product behavior
was added. Its 30-test suite passed within the combined 575-test Impact Python phase.
The seven skill, preservation, functional consistency, concrete debt, legacy and optional
runtime boundaries remain unchanged. Product validation passed 210 checks; source identity
74, role semantics 64, AC faithfulness 37, business flow 20 and cross-contract drift 39 checks
passed. These are scoped repository results, not live M365 or consumer-runtime acceptance.

The combined Full Release command completed 129 suites: 112 PASS, 16 FAIL, 1 INCOMPLETE.
Thirteen failing suites were reproduced on unchanged HEAD `734fb25d`. Three Lifecycle-only
regression suites were subsequently corrected and passed targeted retries; no Mocketeer
functional correction was required. The skipped native-Claude probe is a capability gap;
the installer skip remains INCOMPLETE. See the separate
[Lifecycle verification report](../../docs/experimental-control-plane.md#frozen-lifecycle-verification--2026-11-26)
for baseline and repair classification. Full Release remains **FAIL**; targeted repairs are
not a fresh Full PASS. A documented-baseline local checkpoint is not release authorization.

Actual browser evidence is limited to the anonymous Save/Undo fixture's in-memory state
and history. Live M365 and actual consumer runtime remain **NOT_VERIFIED**. No rollout,
push or customer-project mutation was performed. Product changes and the generated bridge
projection form a separate checkpoint from Lifecycle; the impact-map product rule belongs
to this product checkpoint.

## Golden Reference Mockup

The complete Golden Mockup HTML source is
`skills/mocketeer-mockup-generation/assets/golden-mockup.txt`; it is sample material,
not business authority. The `.txt` extension supports Copilot upload; its content remains
HTML. Load it only for a needed generation example, visual calibration or Golden check,
never automatically during bootstrap or Discovery.

The mockup demonstrates: multiple roles, positive/negative permissions, search/filter, create dialog, validation, role-switching, empty state, spec-footer, traceability attributes, stable IDs, and a complete Design Contract.

## Session Loading

At first Mocketeer work in a new session, read all seven SKILL.md once. They retain
the shared product model, domain contracts and quality gates. Reuse this knowledge
for subsequent tasks; apply needed skills and load additional resources only on demand.
Keep bootstrap status only in transient context, tied to the available skill revision.
New sessions or relevant updates require bootstrap again; after Context Compaction,
verify and reconstruct missing baseline knowledge before work. See the Discovery
skill's Session Initialization contract and `agent-builder-setup.md` for host access.

## Validation

Run the product checks from the repository root:

```powershell
pwsh products/MxMocketeer/tests/test-mocketeer-validation.ps1
```

The product suite validates Design Contract compatibility and preservation.
`tests/test_mocketeer_skills.py` validates seven distinct skill triggers, exact
frontmatter, retained inline domain knowledge, session loading rules and lazy Golden assets.
`tests/test-injection-contract.ps1` validates host projections;
`tests/test-core-installer.ps1 -SelectedTests Test-GenericInstallation` validates the
fresh consumer install path.

## Architectural Boundary

MxMocketeer is an upstream design product. Its seven full canonical skills live under
`products/MxMocketeer/skills/`. `install-core.ps1` copies them into consumer
`.mxagile/skills/`; the existing generator creates host discovery projections. MxAgile
policies remain authoritative for intake, reconciliation, planning, and verification.

Mocketeer host copies are not versioned or generated alongside the product in this
framework repository. Consumer installation/update and disposable packaging/test
fixtures generate `.claude/skills/mocketeer-*`, `.github/skills/mocketeer-*` and
`.agents/skills/mocketeer-*` from staged sources. General MxAgile projections retain
their existing ownership contract. See `docs/injection-contract.md`.
