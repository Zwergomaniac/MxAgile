# MxAgile Extension for the mxcli-project-toolkit

Status: **pilot**. This branch (`extension/toolkit-brain`) holds no MxAgile Core history; it is a
separate product that lives in the MxAgile repository while it is being tried out.

## What it is

The parts of MxAgile that the [mxcli-project-toolkit](https://github.com/MendixMau/mxcli-project-toolkit)
and mx-office do not cover, delivered as content an agent loads on demand: skills, small
read-only tools and the MxMocketeer product. It adds no stage, gate, hook, state file or
installer. The toolkit's process, `PROJECT.md` register and gates stay in charge.

| Module | Status | What |
|---|---|---|
| M1a MxMocketeer | in (PO side) | The mockup agent (Product Owner side): system prompt, seven skills, golden mockup, tests. Carried verbatim; these files build the Microsoft Copilot agent (`products/MxMocketeer/agent-builder-setup.md`). |
| M1a′ Developer-side mockup agent | open | MxAgile's `mocketeer-agent` (revision acceptance, Transformation Spec execution for targeted mockup edits in the repo). Not ported yet: it is German and bound to MxAgile Core policies; 9 assertions of `test-transformations.ps1` wait for it (`tests/run.py` shows them as PARTIAL). |
| M1b Contract intake | in | Takes a MxMocketeer mockup — prototype **and** its embedded Design Contract (requirements, decisions, roles, rules, flows, open questions, readiness) — into a toolkit project: `skills/mocketeer-contract-intake.md`, `skills/mocketeer-contract-map.md`, `bin/mocketeer-extract.py`. |
| M2 UI parity review | planned | Seven-dimension parity of built pages against the accepted target mockup. |
| M3 Evidence maturity | planned | Evidence levels and staleness on requirement change. |
| M4 Concord | planned | Model-conflict analysis through Concord MCP. |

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
python3 bin/vendor-into-brain.py /path/to/company-brain --ref <tag-or-commit>
```

That copies the extension to `<brain>/ext/mxagile/` (with `VERSION`) and writes its routing rows
into the brain's `ROUTING.md` between markers. Company rules that refine an extension rule go in
the brain's own rows, above the block. Precedence: project decision > company brain > extension >
toolkit. Then wire the brain as usual (toolkit `bin/wire-company-brain.sh`, or mx-office
*Clients › Connect brain*). See `examples/company-brain/` for a synthetic brain.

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
bin/mocketeer-extract.py  read a mockup's contract: check, index, get, anchors, screen, extract
bin/vendor-into-brain.py  copy the extension into a company brain and route it
bin/vendor-from-mxagile.py  re-take the verbatim MxAgile files from a MxAgile commit
products/MxMocketeer/     verbatim from MxAgile (see vendor.lock.json)
.mxagile/schemas/         two schemas the Mocketeer verifier reads at runtime, verbatim
scripts/mermaid_generator.py  flow diagrams from a contract, verbatim
tests/run.py              every check; reports PASS, FAIL, UNAVAILABLE and NOT RUN separately
examples/company-brain/   a synthetic company brain
PROVENANCE.md             where each piece came from, and what was left behind
```

## Verbatim files

`products/MxMocketeer/`, the two schemas and `scripts/mermaid_generator.py` are copies of MxAgile
files at the commit in `vendor.lock.json`. MxAgile stays their canonical home during the pilot:
change them there, then run `bin/vendor-from-mxagile.py`. `tests/check_extension.py` fails when a
copy drifts from the lock. MxAgile Core itself is not maintained further for now.

## Licence

MIT (`LICENSE`). The copyright holder line is still a placeholder and must be set by the owner
before this extension is shared outside the pilot. The toolkit publishes no licence; this
extension only refers to it by path and copies none of its files.
