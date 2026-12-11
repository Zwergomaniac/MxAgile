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
<!-- MXAGILE-EXT:ROWS:END -->
