# MxAgile Extension — routing

Loaded on demand. Rows are trigger conditions; the file holds the content. Paths are relative to
this extension's root (`ext/mxagile/` once vendored into a company brain — `bin/vendor-into-brain.py`
rewrites them). Edit the rows between the markers; the vendor script copies exactly those rows.

<!-- MXAGILE-EXT:ROWS:BEGIN -->
| When (trigger) | Read this |
|---|---|
| A MxMocketeer mockup arrives (a file with `id="mocketeer-spec"`, or a Copilot `.txt` export), or a new revision of one — before reading its screens | `skills/mocketeer-contract-intake.md` |
| Looking up what a MxMocketeer mockup says about a requirement, decision, role, rule, flow or open question, or where it belongs in the BRD, PROJECT.md or wireframes | `skills/mocketeer-contract-map.md` |
| A MxMocketeer answer from Copilot contains a Transformation Spec (`id="mocketeer-transformation-spec"`, `MXMOCKETEER TRANSFORMATION HANDOFF`) instead of a full mockup | `skills/mocketeer-transformation-handoff.md` |
| Interpreting any field of a Design Contract (`#mocketeer-spec`) — meaning, ids, statuses, revisions | `products/MxMocketeer/skills/mocketeer-design-contract/SKILL.md` |
| Creating, refining or adopting a MxMocketeer mockup in the repository with a coding agent (the user as Product Owner), or accepting a revision as the build target | `skills/mocketeer-authoring.md` |
| Discovering requirements with a Product Owner through a clickable prototype — the first of the seven Mocketeer skills | `products/MxMocketeer/skills/mocketeer-discovery/SKILL.md` |
| Deciding whether a mockup is ready for development, or preparing its handoff | `products/MxMocketeer/skills/mocketeer-handoff/SKILL.md` |
| Building or updating the MxMocketeer agent in Microsoft Copilot (Agent Builder) | `products/MxMocketeer/agent-builder-setup.md` |
| Working on a toolkit project with GitHub Copilot (VS Code Copilot harness, Copilot CLI, cloud agent), or toolkit hooks and agents do not take effect there | `skills/toolkit-on-copilot.md` |
| Reviewing, building or changing a Mendix page that has a screen in the accepted MxMocketeer target — does the page match it, and before SCSS, widget, structure, content or role-visible changes | `skills/mocketeer-parity.md` |
| A newer mockup revision was accepted: which mapped use cases, pages, journeys and parity records are now stale | `skills/mocketeer-contract-intake.md` |
| Showing stored mockup contracts or parity results to people (an HTML page, e.g. for mx-office's Documents view) | `skills/mocketeer-contract-map.md` |
| Concord (`concord-v2-mcp`) is installed, `mx merge` stops on model conflicts, or a model change must go through an open Studio Pro | `skills/concord.md` |
| Setting up a company brain (glossary, module descriptions, process pictures, company knowledge for MxMocketeer), updating the extension in it, or bringing brain and extension into an existing project for the first time | `skills/company-brain-setup.md` |
| Comparing two or more mockup variants (alternative UX for the same requirements), setting up a comparison set, or choosing between variants | `skills/mocketeer-compare.md` |
<!-- MXAGILE-EXT:ROWS:END -->
