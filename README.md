# MxAgile Extension for the mxcli-project-toolkit

Status: **pilot**. This branch (`extension/toolkit-brain`) holds no MxAgile Core history; it is a
separate product that lives in the MxAgile repository while it is being tried out.

## What it is

The parts of MxAgile that the [mxcli-project-toolkit](https://github.com/MendixMau/mxcli-project-toolkit)
and mx-office do not cover, delivered as content an agent loads on demand: skills, small
small tools and the MxMocketeer product. It adds no stage, gate or installer of its own. It writes
only where a command says so: mockup records under `design/mockups/` (stored revisions, the
accepted target in `ACTIVE.json`, the id map), review pages under `design/ui-reviews/` and
`reports/`, and — only when you run `bin/wire-copilot.py` — Copilot registrations for the
toolkit's existing hooks and agents. The toolkit's process, `PROJECT.md` register and gates stay
in charge.

| Module | Status | What |
|---|---|---|
| M1a MxMocketeer | in (PO side) | The mockup agent (Product Owner side): system prompt, seven skills, golden mockup, tests. Canonical here since the import from MxAgile; these files build the Microsoft Copilot agent (`products/MxMocketeer/agent-builder-setup.md`). |
| M1a′ Mockups in the repository | in | A coding agent creates, refines or adopts a MxMocketeer mockup in the project with the user as Product Owner (`skills/mocketeer-authoring.md`), applies Transformation Specs only through `scripts/apply-transformation-spec.ps1` (`skills/mocketeer-transformation-handoff.md`), and makes a revision the build target only after the user's yes (`mocketeer-extract.py accept`). Replaces MxAgile's developer-side `mocketeer-agent` and the in-project projection of the seven skills. |
| M1b Contract intake | in | Takes a MxMocketeer mockup — prototype **and** its embedded Design Contract (requirements, decisions, roles, rules, flows, open questions, readiness) — into a toolkit project: `skills/mocketeer-contract-intake.md`, `skills/mocketeer-contract-map.md`, `bin/mocketeer-extract.py`. |
| M5 Toolkit on Copilot | in | The toolkit's hooks and agents under GitHub Copilot without copying them: `bin/wire-copilot.py` wires, `bin/harness-hook.py` translates each hook's input and output at runtime (`skills/toolkit-on-copilot.md`). Live Copilot session not verified. |
| M2 UI parity review | in | Seven-dimension parity of a built page against its screen in the accepted target (`skills/mocketeer-parity.md`, `bin/parity.py plan/check/html`), observe-before-mutate, reverse parity. Complements the toolkit's module review; the tool computes the overall, so a record cannot claim more than its evidence. Real-app parity not yet exercised. |
| M3 Staleness | in | `mocketeer-extract.py stale` marks id-map rows CURRENT / STALE / REMOVED against the active target and lists UNMAPPED elements; parity records bound to an older revision turn STALE. Evidence strength stays the toolkit's (coverage ledger, journey proof); no second scale. |
| M4 Concord | in | `skills/concord.md` (when Concord, when mxcli; configured ≠ healthy ≠ bound), `bin/start-concord-mcp.py` (binds only to this project, refuses a committed token, never prints it), `templates/concord/`. No live Concord server verified. |
| Variant comparison | in | Two or more mockup variants of one base (same requirements, different UX) side by side in one switcher that keeps the screen and role (`bin/mocketeer-compare.py check/build`, `skills/mocketeer-compare.md`); screens matched 1:1, merged, split, partly or not at all, from requirement overlap. Comparison only: choosing is a decision, then `accept`. |
| Office view | in | Zero-code mx-office integration: `mocketeer-extract.py report` and `parity.py html` write self-contained pages under `reports/` and `design/ui-reviews/` for its Documents view; decisions escalate through `office-workers escalate`. |

## Where it sits

| Tier | Repository | Visibility |
|---|---|---|
| Toolkit | MendixMau/mxcli-project-toolkit | public |
| **MxAgile Extension** | this branch | public — generic content and synthetic examples only |
| Company brain | a private repository of your organisation | private — house conventions, design system, components, client-specific patterns |
| Project | the app's repository | private |

The toolkit wires exactly one company brain per project, and mx-office only follows routed files
inside it. So the extension is **vendored into the company brain**, never wired on its own:

```bash
python3 bin/vendor-into-brain.py /path/to/company-brain --ref <tag-or-commit> \
    [--toolkit /path/to/mxcli-project-toolkit] [--project /path/to/app]
```

It refuses to install on its own: without a toolkit checkout (`--toolkit`, `MXTK_TOOLKIT_ROOT`,
or the toolkit path in the brain README), without a brain, or — with `--project` — into a
project the toolkit did not set up. Each refusal names the toolkit command that closes the gap
(`init-company-brain.sh`, `init-project.sh`, `wire-company-brain.sh`); the extension never runs
them or creates a brain itself. Updating is the same command with a newer `--ref`.

That copies the extension to `<brain>/ext/mxagile/` (with `VERSION`) and writes its routing rows
into the brain's `ROUTING.md` between markers. Company rules that refine an extension rule go in
the brain's own rows, above the block. Precedence: project decision > company brain > extension >
toolkit. Then wire the brain as usual (toolkit `bin/wire-company-brain.sh`, or mx-office
*Clients › Connect brain*). See `examples/company-brain/` for a synthetic brain and
`skills/company-brain-setup.md` for building a brain and bringing it into an existing project.

The extension never names a company, client or project. Knowledge flows upward only after
anonymisation: project → brain `inbox/` → (if generic) a pull request here.

## Using it without a brain (trying it out)

Read `ROUTING.md` and follow the row that fires. The tool needs Python 3.9+ and nothing else:

```bash
python3 -I bin/mocketeer-extract.py index path/to/mockup.html
```

## Layout

```
ROUTING.md                trigger → file; the rows between the markers are what gets vendored
skills/                   the extension's own skills
bin/mocketeer-extract.py  read a mockup's contract: check, index, get, anchors, screen, diff,
                          handoff, extract, accept, stale, report
bin/parity.py             page-vs-mockup parity records: plan, check, html
bin/mocketeer-compare.py  compare mockup variants of one base: check, build (switcher + matrix)
bin/start-concord-mcp.py  start Concord MCP for this project only, from a local untracked config
templates/concord/        .mcp.json and VS Code mcp.json examples without secrets
bin/vendor-into-brain.py  copy the extension into a company brain and route it
bin/wire-copilot.py       register the toolkit's hooks and agents for GitHub Copilot
bin/harness-hook.py       run a Claude Code hook under Copilot's hook runtime
products/MxMocketeer/     the MxMocketeer product: source of the Microsoft Copilot agent
.mxagile/schemas/         two schemas the Mocketeer verifier reads at runtime
scripts/apply-transformation-spec.ps1  applies a Copilot Transformation Spec (PowerShell 7)
scripts/mermaid_generator.py  flow diagrams from a contract
ORIGIN.json               which files came from MxAgile, and their hashes at import
tests/run.py              every check; reports PASS, FAIL, UNAVAILABLE and NOT RUN separately
examples/company-brain/   a synthetic company brain
PROVENANCE.md             where each piece came from, and what was left behind
```

## MxMocketeer lives here now

`products/MxMocketeer/`, the two schemas and the two scripts came from MxAgile (commit and hashes
at import in `ORIGIN.json`). The extension is their canonical home: change them here.
MxAgile Core is not maintained further for now. What it did for mockups on the developer side —
the seven skills projected into the coding agents, and the `mocketeer-agent` for intake,
acceptance and Transformation Specs — is covered by `skills/mocketeer-authoring.md`, the two
contract skills and `skills/mocketeer-transformation-handoff.md`.

**Republish the Copilot agent** after any change to `products/MxMocketeer/system-prompt.md` or
`products/MxMocketeer/skills/**` (`agent-builder-setup.md`). The import changed the system prompt
and the refinement skill: they no longer name a "MxMocketeer Agent" on the developer side.

## Licence

MIT (`LICENSE`), copyright "The MxAgile Extension contributors" — a collective holder, so no
personal name is published; each contributor keeps the copyright in their own contributions. The toolkit publishes no licence; this
extension only refers to it by path and copies none of its files.
