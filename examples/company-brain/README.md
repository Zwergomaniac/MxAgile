# Example Co company brain (synthetic example)

A private company brain in the toolkit's shape (`templates/company-brain/` of the
mxcli-project-toolkit), showing how the public MxAgile Extension sits inside it.
"Example Co" is invented; a real brain lives in a private repository of its own.

- `ROUTING.md` — the brain's rows first (they win), then the vendored extension block.
- `skills/` — company rules; here one that refines an extension rule.
- `ext/mxagile/` — created by `python3 <extension>/bin/vendor-into-brain.py <this-folder> --ref <tag> --toolkit <toolkit>`;
  never edited by hand, replaced on every vendoring.

Precedence: project decision (PROJECT.md) > company brain rows > extension rows > toolkit.
