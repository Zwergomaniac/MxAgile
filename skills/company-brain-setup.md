# Company Brain Setup — build the brain, then bring it into an existing project

**Applies to:** whoever sets up a company's private brain for toolkit projects that use this
extension, and whoever brings that brain into a Mendix project for the first time.
**Companions:** the toolkit's `skills/company-brain.md` (the brain's shape and governance) and
`skills/existing-app-change.md` (changing an app the toolkit never built). This guide adds only
what the extension needs; where the toolkit already says it, it points there.

## 1. Order — always toolkit, then brain, then extension

1. Clone the mxcli-project-toolkit once per machine.
2. Create the brain with the toolkit: `<toolkit>/bin/init-company-brain.sh <brain> --name "<Company>"`.
   It writes the toolkit's template (README, ROUTING, `skills/`, `components/`, `lint-rules/`,
   `inbox/`, …) and never overwrites. Put the folder in a **private** Git repository.
3. Vendor the extension into it:
   `python3 <extension>/bin/vendor-into-brain.py <brain> --ref <tag> --toolkit <toolkit>`.
   It refuses without a toolkit or a brain and names the command that is missing.
4. Commit the brain. Updating later is step 3 with a newer `--ref`, then a reviewed commit.

## 2. What goes into the brain

Next to the toolkit's template folders:

```
ROUTING.md                 company rows first, then the vendored extension block (do not edit it)
glossary.md                business terms
modules/<Module>.md        one file per reusable Mendix module
processes/<process>.md     software and delivery processes, text first
processes/img/             the pictures those files show
mocketeer/                 company knowledge for MxMocketeer (§3)
skills/house-*.md          company rules that refine a toolkit or extension rule
ext/mxagile/               the vendored extension: replaced on every update, never edited
```

**Glossary** — one table: business term (the language users speak), model name (English,
PascalCase, as it appears in the domain model), meaning in one sentence, not to be confused with.
It doubles as the naming rule for entities, so keep it to terms that are actually used.

**Module descriptions** — per module: purpose, what it owns, what it deliberately does not own,
entry points other modules may use, when to reuse it and when not, owner. Do not list entities,
attributes or microflows: mxcli reads those from the model and a copy only goes stale.

**Process pictures** — every picture gets a `.md` next to it with the same content as text or a
Mermaid diagram: agents search and route by text, a picture alone is rarely found. Prefer SVG
(its text is searchable); keep files small.

**Routing rows** — one row per file, trigger first, e.g.:

| When (trigger) | Read this |
|---|---|
| An unfamiliar business term, or naming an entity, attribute or enumeration | `glossary.md` |
| Deciding whether a feature belongs in an existing company module, or calling into one | `modules/README.md` (index of the module files) |
| Planning delivery steps, releases or handovers for a company project | `processes/README.md` |
| Creating or refining a MxMocketeer mockup — before the extension's authoring skill | `skills/house-mockup-sources.md` |

Company rows sit **above** the extension block; a company rule that refines an extension rule
says so in its title (see `examples/company-brain/skills/house-mockup-storage.md`).

## 3. Company knowledge for MxMocketeer

The same facts reach MxMocketeer by two routes; keep one source in `mocketeer/` and use it for both.

- **Mockups in the repository** (`mocketeer-authoring.md`): a house skill, e.g.
  `skills/house-mockup-sources.md`, that lists the company's approved sources and links (design
  system, style guide, standard texts, legal pages) and how to cite them in the contract
  (`sources[]` with status `CONFIRMED_BY_SOURCE`). Route it as in the table above.
- **The Microsoft Copilot agent**: publish the company's own copy of the agent from
  `ext/mxagile/products/MxMocketeer/` (`agent-builder-setup.md`) and add the files in `mocketeer/`
  as extra knowledge. Do **not** add company text to `system-prompt.md`: it is at its size limit,
  and an edited copy cannot be updated from the extension. Republish after each update.

Links and sources only: no credentials, no personal data, no customer records — this holds for
the whole brain (`bin/leak-check.sh` from the template checks it).

## 4. First time in an existing project

Work on a branch of the project, with Studio Pro closed.

1. **Decide which process leads.** If the project already carries another agent framework or
   hand-written agent rules, decide whether the toolkit replaces or sits beside them. Two
   processes giving different orders is worse than either one. Existing rules are not deleted by
   the toolkit; resolve contradictions by hand and record the decision.
2. **Set the project up:** `<toolkit>/bin/init-project.sh <project> --company <brain>`. It only
   adds what is missing (`CLAUDE.local.md`, `PROJECT.md`, `intake.md`, …), never overwrites, and
   writes the brain pointer into every agent instruction file the project has.
3. **Check:** `python3 <extension>/bin/vendor-into-brain.py <brain> --ref <tag> --toolkit <toolkit> --project <project>`
   must report the project as wired to this brain. Run it from the extension checkout, not from
   the copy in `ext/mxagile/`: the script vendors from its own Git repository.
4. **Agents:** the toolkit's `bin/wire-agents.sh` for the harnesses it supports; for GitHub
   Copilot also `skills/toolkit-on-copilot.md`.
5. **Start from the model, not from history.** Follow the toolkit's `existing-app-change.md`:
   the knowledge base is the live model, and stages run over the change being made, not the
   whole app.
6. **Existing mockups:** a MxMocketeer mockup goes through `mocketeer-contract-intake.md`; an
   older prototype without a contract is adopted with `mocketeer-authoring.md` §7. Then
   `extract`, the user's acceptance, `accept`, and the id map — before any page is built from it.
7. **Secrets:** move any committed tokens or local paths out of tracked files (`.mcp.json` is
   the usual one; see `skills/concord.md`) and rotate the token. Add such files to `.gitignore`.
8. Review the diff and commit on the branch; merge the way the project merges.

## Never

- Never edit `ext/mxagile/` in the brain, or the vendored routing block; refine above it.
- Never copy brain content into the public extension or the toolkit; promotion to the toolkit is
  the toolkit's explicit-decision process.
- Never put a picture into the brain without the text that says the same.
