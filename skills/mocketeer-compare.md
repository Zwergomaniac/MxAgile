# Mocketeer Compare — several mockup variants of one base, side by side

**Applies to:** any coding agent asked to compare MxMocketeer mockup variants, to set up a
comparison set, or to help choose between variants.
**Tool:** `bin/mocketeer-compare.py` (check / build). Set files live at
`design/mockups/compare/<set>/compare-set.json`; the built pages go next to them in `out/`.
**Never replaces:** `mocketeer-extract.py diff` (what changed between two revisions of ONE
mockup) or `skills/mocketeer-parity.md` (does the built app match the accepted target).

## 1. Variant or revision — decide first

| You have | It is | Use |
|---|---|---|
| the same `mockup.id`, a higher `revision` | a revision: the mockup developed further | `mocketeer-extract.py diff` |
| a new `mockup.id` with `mockup.variant_of` = the base `{mockup_id, revision}` | a variant: another UX for the same requirements | this skill |
| two mockups without `variant_of` and different requirements | two independent mockups | neither; say so |

Rules (written down in `mocketeer-design-contract`, section Variants):

- A variant takes a new id (e.g. `MOCKUP-SALES-VB`), starts at revision 1, and names its base in
  `mockup.variant_of`. The base itself may sit in a set as one of the variants.
- A variant keeps the base's requirements unchanged. Screens, navigation, layout and flows are
  free. Equal screen ids across variants are a hint, never identity.
- Each variant is stored like any mockup: `design/mockups/<variant-id>/r<rev>/`
  (`mocketeer-extract.py extract`). It grows its own revisions afterwards.
- Variants that were not chosen are kept, never deleted. An idea taken over from one of them
  becomes a new revision of the chosen variant; its `change_scope` names the variant it came from.

## 2. The set file

```json
{
  "title": "Order entry variants",
  "base": {"mockup_id": "MOCKUP-SALES", "revision": 3},
  "variants": [
    {"label": "A", "path": "../../../../input/sales/mockup.html"},
    {"label": "B", "path": "../../MOCKUP-SALES-VB/r1/source.html", "status": "candidate"},
    {"label": "C", "path": "../../MOCKUP-SALES-VC/r1/source.html", "status": "not_chosen"}
  ],
  "mappings": [{"from": "A:SCREEN-004", "to": ["B:SCREEN-011"]}],
  "no_counterpart": [{"screen": "C:SCREEN-030", "reason": "guided tour exists only in C"}]
}
```

- `path` is relative to the set file and points at a mockup (`.html` or `.txt` with exactly one
  `mocketeer-spec` block). Pointing at the stored `source.html` pins the revision.
- `status`: `candidate` (default), `chosen`, `not_chosen`. At most one `chosen`.
- `mappings` fix a correspondence the contracts do not show (both directions). `no_counterpart`
  says a screen intentionally has none. Add either only from what the user or the contracts say.

## 3. How screens are matched

For every screen of every variant, against every other variant, from these signals in order:

1. a fixed mapping or `no_counterpart` in the set file — `fixed`;
2. requirement overlap — `requirements`. A screen's requirements are its own links: its
   `requirement_refs`, the `req_refs` of its actions and the flow steps on it. `screen_refs` on a
   requirement count only for a screen without own links, because a variant inherits them from
   the base and so from the base's layout;
3. the same screen id — `hint`;
4. the same name (letters and digits, case ignored) — `hint`.

| Kind | Meaning | Switching to that variant |
|---|---|---|
| `SAME` | the other screen covers exactly these requirements | opens it |
| `MERGED` | the other screen covers these and more | opens it; other screens with a share are offered |
| `SPLIT` | several screens cover these together | opens the best and offers all, with coverage |
| `PARTIAL` | only part is covered anywhere (`coverage`) | opens the best part and offers the rest |
| `NONE` | no counterpart | stays where it was and says so |

Limits, to say plainly to the user:

- Matching is only as good as the contracts' requirement links. A screen without requirement
  refs, actions with `req_refs` or flow steps can only be matched by id or name, and those
  matches are marked unsure. `check` lists every unsure match. When there are many, propose
  adding requirement refs in the mockups (through `skills/mocketeer-authoring.md`) or fixed
  mappings — do not guess them.
- Coverage counts requirements, not quality. Two screens covering the same requirements can be
  very different to use; that is what the person looks at in the switcher.

## 4. Steps

1. **Check.** `python3 -I <ext>/bin/mocketeer-compare.py check design/mockups/compare/<set>/compare-set.json --store design/mockups`

   | Finding | Means | Do |
   |---|---|---|
   | `BASE_MISMATCH` | a variant was made from another base or base revision | rebase the variant or take it out of the set |
   | `SAME_LINE` | two revisions of one mockup | use `mocketeer-extract.py diff` instead |
   | `REQUIREMENTS_MISSING / EXTRA / CHANGED` | a variant does not carry the base's requirements unchanged | report; the comparison is unfair until fixed |
   | `NEWER_REVISION` | the set compares an older revision of a variant | point the set at the newer one, or say why not |
   | `BASE_NEWER` | the base moved on; the differing requirements are listed | variants need a revision with them first |
   | `MULTIPLE_ACTIVE` | more than one variant is the accepted build target | stop; one target per set, the user decides |
   | `UNKNOWN_SCREEN` | the set file names a screen that does not exist | fix the set file |

   Exit 0 = no errors, 1 = errors (`--strict`: also warnings), 2 = unreadable input.
2. **Build.** `python3 -I <ext>/bin/mocketeer-compare.py build <set file> --store design/mockups --out design/mockups/compare/<set>/out`
   Refuses when `check` has errors, and refuses an `--out` folder it did not build. Writes:
   - `compare.html` — top bar with variant, screen and role. Switching the variant opens the
     corresponding screen, offers a choice for split or partial screens, and says when there is
     no counterpart;
   - `matrix.html` — requirements × variants with the screens per cell, screens without a
     counterpart, flows per variant, unsure matches, check findings;
   - `<label>/index.html` — a copy of each mockup with its local assets and a small bridge script.
     The source mockups are never changed; the build verifies their hashes.
3. **Show it.** Open `compare.html` in a browser (works from `file://`). If the agent can run a
   browser, switch through the variants for the screens the user cares about and report what
   matched and what did not, with screenshots.
4. **Record the choice — the comparison decides nothing.** When the user chooses, write the
   decision where the project keeps decisions (with the variants compared and why), set
   `status` in the set file, then accept the chosen variant's revision with
   `mocketeer-extract.py accept` after the user's yes. Never accept a variant on your own.

## 5. How the switcher shows a screen

The bridge tries, in order:

1. `window.mocketeer.showScreen(screenId, roleId)` — the documented hook. A mockup that needs
   setup to show a screen (log-in state, a selected record) should offer it;
2. the mockup's own navigation: `app.switchRole(<role without ROLE->)` and `app.navigate(<element id>)`
   when a global `app` has them (a top-level `const app` counts);
3. a fallback that unhides the screen's `[data-mx-screen]` element and hides its siblings.

The fallback can show a screen that the mockup would render with data first; then the screen
looks empty. Say so instead of calling it a difference between the variants.

## 6. Never

- Never edit a variant mockup to make the comparison look better; the copies in `out/` are rebuilt.
- Never delete a variant that was not chosen, or its stored revisions.
- Never treat a `hint` match as a correspondence in a decision record.
- Never accept two variants of one set as build target.
