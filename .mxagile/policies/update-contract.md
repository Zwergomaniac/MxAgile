# MxAgile Core Update Contract

Policy governing how consumer agents discover, verify, and update MxAgile Core.

---

## 1. Core Installation Identity

After every fresh install or Core update, the consumer project contains a machine-readable
provenance record at `.mxagile/state/core-provenance.json` with the following canonical fields:

| Field | Semantics |
|---|---|
| `schema_version` | Always `"1"` |
| `flavor` | Backward-compatible semantic flavor; preserves an established product flavor instead of replacing it with generic `company-layer` |
| `product_flavor` | Established semantic product flavor, or `null` when unknown; never guessed from a Core ref or Layer name |
| `installation_flavor` | `core` or `company-layer`, independent of product identity |
| `artifact_contract` / `previous_artifact_contract` | Current/prior normalized installed-schema snapshot and fingerprint; missing current identity is unobservable |
| `recovery_tools` | Installed Python tools and Epoch Writer SHA256 hashes binding the narrowly scoped recovery helpers |
| `source` | Distribution URL or local path used during installation |
| `source_type` | `"git"` or `"local"` |
| `ref` | Git branch/tag used (e.g. `"main"`); empty for local sources |
| `commit` | Full 40-char SHA of the installed distribution commit; `null` when unavailable |
| `version` | Framework version string from `.mxagile/version.yaml` (e.g. `"1.1"`) |
| `installed_at` | ISO8601 timestamp of install/update |
| `install_mode` | `"install"` (first install) or `"update"` (Core sync) |
| `previous_commit` | Prior commit SHA, populated on update |
| `previous_version` | Prior version string, populated on update |
| `previous_installed_at` | Prior install timestamp, populated on update |
| `distribution.canonical_url` | Authoritative MxAgile distribution URL |
| `distribution.update_entry_point` | Script that owns Core update |
| `distribution.update_flag` | Required flag for update mode |
| `distribution.distribution_owned` | List of distribution-owned scripts (see §3) |

On update: the current fields are written fresh from the actual update source.
Stale source-path fields from prior installs are NOT preserved into the new record.
`previous_*` fields capture only the immediately prior state, not a full history.

Projects installed before this contract was introduced will have no `core-provenance.json`.
This is expected. The absence does not indicate a broken installation.

---

## 2. Commit Hash Is the Primary Currency Signal

Version strings (e.g. `"1.1"`) are human-readable labels. They are NOT sufficient to
determine whether a consumer project is current:

- Two distinct commits may carry the same version string.
- A consumer at version 1.1 installed three months ago may lack substantial content
  that was added to the 1.1 line after their install date.

**Rule**: Currency is determined by comparing the installed `commit` SHA against the
upstream `commit` SHA at the distribution source for the configured `ref`.

Checking procedure: `git ls-remote <source> <ref>` (read-only, no clone needed).

**Null semantics** — explicit, non-negotiable:

| installed `commit` | upstream SHA | Currency verdict |
|---|---|---|
| non-null SHA | same SHA | CURRENT |
| non-null SHA | different SHA | UPDATE_AVAILABLE |
| `null` | any | PROVENANCE_INCOMPLETE / UNVERIFIED — **never CURRENT** |
| any | unavailable | SOURCE_UNAVAILABLE / UNVERIFIED — **never CURRENT** |

`null == null` is **not** proof of currency. Two unknowns cannot be compared.

Similarly for projections: `generated_from_core_commit == null` means projection currency
is UNKNOWN — never CURRENT.

Distribution currency, artifact-contract compatibility and product/Company identity are
separate. A same-version or same-commit schema delta still requires current contract
reconciliation. A commit-only update with unchanged contract and sources does not restart a
completed artifact migration, but still invalidates loaded session context. Core `ref`/commit
never replace Company Layer provenance. Unknown prior product identity remains unknown.

---

### Controlled Candidate Distribution and Publication Hygiene

A controlled consumer approval must identify one full commit and a stable, neutral
Distribution Ref. Prepare a create-once tag such as `consumer-candidate-<sha8>` for
that exact commit; never move, force-update or delete it. Git tags alone do not prove
server-enforced immutability. Publishing a tag is a separate Distribution action and
requires explicit human push approval; preparing it locally does not authorize a push.

The canonical `framework_update_recovery.py` path requires the requested commit to
be the current tip of the explicit ref. Use `refs/tags/<tag>` for tags and compare an
annotated tag's peeled commit, not its tag-object SHA. A moving branch can cease to
address an approved historical pin; do not bypass the exact-tip check to recover it.
Before handoff, verify `ref -> approved commit` and canonical read-only `check` and
`preflight`. The consumer must still produce and approve its own current `plan_hash`.

Before publication, audit the complete current distribution tree, including examples,
fixtures, negative-test labels and generated projections, for excluded real customer
or project references. Use synthetic names without removing forbidden categories or
weakening assertions. Keep a private restricted-name audit outside published sources
when real excluded words cannot appear in those sources; synthetic literal guards
alone do not recognize arbitrary real names. Audit newly reachable commits, trees,
blobs and tag metadata too. Stop if publication would newly expose problematic private
history. Already public historical content remains a separately declared hygiene track;
a sanitized current tree is not a claim of sanitized repository history.

Controlled update eligibility is not complete Framework release certification.
Unrun Impact/Full/Release gates and native MPR acceptance remain NOT RUN or PENDING;
no candidate ref changes the semantics of `CAP_UPDATE_READY`.

## 3. Distribution vs Consumer Ownership

The following scripts are **distribution-owned** — they live in the MxAgile distribution
repository, not in consumer projects. Their absence in a consumer project is **correct and
expected**, never a defect:

- `scripts/install-core.ps1` — Core installer/updater
- `scripts/setup-agent-system.ps1` — Agent system orchestrator
- `scripts/generate-mxagile-platform-skills.ps1` — Platform projection generator

The `distribution.distribution_owned` array in `core-provenance.json` is the authoritative
list for the installed version.

**Consumer-owned** artifacts (never touched by Core update):
- `.mxagile/layers/` — Company Layer content
- `.mxagile/migration/` — Migration history
- `.mxagile/state/` — Framework-internal state (including provenance files)
- `planning/lifecycle/process-state.yaml` — Durable lifecycle state
- `requirements/`, `specs/`, `planning/tasks/` — Project artifacts

**Generated projections** (regenerated by setup, owned by the distribution mechanism):
- `.claude/skills/mxagile-*/`, `.claude/agents/mxagile-*.md`
- `.github/skills/mxagile-*/`
- `.agents/skills/mxagile/`, `.grok/skills/mxagile/`, `.opencode/skills/mxagile/`, `.hermes/skills/mxagile/`

---

## 4. No-Filesystem-Guessing Invariant

MxAgile Core source discovery **must** come from `core-provenance.json` or explicit
installer configuration. Agents MUST NOT search arbitrary local filesystem locations for:

- Historical repository names (MxAi-Dev-System, DFC-AI, MxAgile-Dev, etc.)
- Guessed development repositories on the local machine
- Machine-specific absolute paths
- Any path not referenced in authoritative provenance

If authoritative source provenance is absent or invalid:
- Report `SOURCE_UNAVAILABLE` or `PROVENANCE_INCOMPLETE`
- Do not compensate through broad filesystem search
- Prompt the user to run setup with the explicit `-DistributionSource` parameter

## 5. Update Lifecycle, Partial State, and Context Invalidation

The Company Layer setup is a multi-stage update. The canonical recovery record is
`.mxagile/state/update-transaction.json` while a transaction is active; the installed
files and their current provenance remain the source of truth for what is actually
installed. `.mxagile/state/last-update-result.json` is only the last attempt's handoff,
not current state. Compare its `installed_at`/commit and transaction ID with current
`core-provenance.json` and Company Layer `provenance.json` before relying on it.
Each result is written afresh for its `update_attempt_id`; historical fields are never
merged into a new generation. `framework.commit`/`installed_at` describe observed Core
provenance, while `update_transaction.target_core` describes the requested target.
Core completion rejects a handoff from another attempt, even at the same commit.
A successful framework result is not proof of current compatibility or loaded contracts.

Update states:

| State | Meaning | Delivery |
|---|---|---|
| `BLOCKED_BEFORE_MUTATION` | Preflight or host permission stopped the operation before project mutation. A host-level denial may not be persistable because the installer never ran. | No update occurred; inspect current provenance, then retry only through the authorized host path. |
| `UPDATE_IN_PROGRESS` | A transaction was persisted before Core mutation and has not reached a terminal update result. | Read-only diagnosis only; do not write or spawn a write-capable child. Resume only with the same source/ref target and `-ResumeUpdate`. |
| `PARTIAL_UPDATE` | Core and Company Layer are at different targets, or a stage failed without a verified cross-layer rollback. | Delivery and delegation are blocked until the same-target resume or explicitly approved recovery completes. |
| `UPDATE_FAILED_ROLLED_BACK` | A failed Layer stage restored its prior Layer projection and manifest; this does not imply Core rollback. | Reconcile current provenance; if Core changed, the overall transaction remains `PARTIAL_UPDATE`. |
| `UPDATE_INSTALLED_RESTART_REQUIRED` | All requested update stages installed; the current session's loaded contracts are stale. | No new delivery write/delegation until the installed contracts and lifecycle are re-read. Restart only when the host cannot safely re-read them in-session. |
| `COMPATIBILITY_NOT_VERIFIED` | Current Doctor evidence is missing, invalid, stale, or unavailable. | No compatibility claim; run the current installed Doctor and resolve the re-sync boundary before delivery. |
| `READY` | Session-derived state after current provenance, final Doctor, installed contracts, and lifecycle re-sync are all verified. | Delivery may proceed within the re-synced mission/wave/scope. `READY` is not inferred from a historical handoff. |

The canonical cross-layer strategy is resumable partial update, not automatic Core rollback.

Before the first Core mutation, the existing generator renders the future payload and
preflights every supported host, source, schema and target inventory. The generator's
`projection_io.py` backend stages captured bytes and rechecks ownership before apply;
it is filesystem support, not a second renderer or transaction registry.
`TARGET_EMPTY_UNOWNED` includes recursively directory-only trees, including empty
`assets/` and nested or sibling directories. Every entry is inventoried: any file
(including zero-byte, hidden or ownership metadata), symlink, junction, reparse point
or unsupported entry excludes unowned-empty adoption. Validated empty subtrees are
preserved through apply and repeat generation without ignoring later foreign files.
Preflight and apply share this classifier. Foreign assets, invalid targets, reparse
points and mixed ownership block the whole plan. No conflicting target is deleted.
A preflight conflict leaves Core provenance and the projection manifest unchanged,
does not start contract migration and does not require a partial-update transaction.

The existing `update-transaction.json` has an optional `projection` record with input
fingerprint, prior asset ownership proofs, Core-applied state, projection completion and
migration/Doctor execution. Core provenance remains observable as
`CORE_APPLIED_PROJECTIONS_PENDING` until projection validation; only then is activation
`ACTIVE`. The manifest commits last, after all output hashes and inventories validate.
An unexpected apply failure retains the old manifest and a resumable `PARTIAL_UPDATE`;
per-file atomic replacement is not whole-Core rollback. Migration and ordinary Doctor
completion must not run across an incomplete mandatory projection boundary.

`install-core.ps1 -IsUpdate $true -ResumeUpdate` repairs the verified installed Core's
projections, rather than reinstalling the repair runner's newer Core. Its schema snapshot,
recovery-tool hashes and canonical skills/agents must match their bound identity; the runner
must have the installed commit's Git objects available for source verification. Existing
transaction targets remain pinned. Explicit resume can also adopt an observable legacy
Core-new/manifest-old state with no transaction into that same registry; absence alone is
never proof of prior success. Without a recorded pending Company Layer target, preserve
installed Layers instead of inventing an update. Known pending Layer work must continue
through the enclosing Company bootstrap. A completed repeat resume verifies the disk plan
read-only and does not rewrite Core identity, manifest timestamps or the prior handoff.

After requested Core/Layer stages complete: observe contract delta -> persist scoped contract
plan -> report source repairs/review/real decisions -> final Doctor -> invalidate/re-read context
-> canonical lifecycle re-sync. Installer completion uses `migrate --apply-safe --contract-only`:
it persists reconciliation and applies only the existing lossless versioned Decision-alias and
typed-inspect normalizations. It never silently derives Task/Wave assignments or applies ordinary
project-source repairs. `--record-only` persists reconciliation without any source changes.
A separate explicitly authorized migration/repair mission may apply its deterministic safe plan;
a SAFE_DETERMINISTIC classification alone is not installer authority to change a Task's Wave.
Projection-only resume of a pinned older Core uses that installed producer's own migration
contract when it predates `--contract-only`; never pass newer runner flags or replace the old
producer merely to make resume work. This is preservation of the pinned Core's existing behavior,
not proof that it implements the current Core's narrower source-repair contract.
`doctor.executed` records actual invocation, not successful validation. Invalid/unavailable
output keeps compatibility NOT_VERIFIED and repair counts unknown.
The existing migration state holds a nested contract record; historical root `complete`
flags do not prove current compatibility. NEEDS_HUMAN is an intentional unresolved decision,
not failed installation. No ordinary delivery or Epoch write may bypass that boundary.

Core updates replace shared generated contracts and may touch consumer/host projections; the
Company Layer updater owns a bounded backup/rollback only for the Layer directory and its state
manifest. There is no safe repository-wide Core rollback. If Core succeeds and Layer fails,
preserve the new Core, retain the previous Layer after its local rollback, persist `PARTIAL_UPDATE`,
and allow only an explicit same-target resume or a reviewed recovery path. Never label this overall
operation `UPDATE_SUCCESS`.

The transaction records previous/target Core identity, previous/target Layer identity, completed
stages, failed stage and exact failure, generated artifact paths, migrations, rollback/backup state,
compatibility status, context state, and resume availability. The Layer updater writes the resolved
target version/commit before applying artifacts and records rollback outcome. A new session checks
the active transaction before normal work; `UPDATE_IN_PROGRESS` or `PARTIAL_UPDATE` is a mandatory
delivery/child-write guard, not a suggestion.

Context-invalidating events include Core/Company/Project Layer update, generated agent/skill/policy
or schema replacement, branch/HEAD change, lifecycle-state change, external repository changes,
conversation compaction, and newly consumed child-agent results. Use the existing lifecycle re-sync
and source-fingerprint checks; do not create a second lifecycle state machine. A successful update
sets the context stale and requires re-sync. If the host cannot safely reload the installed context,
report `UPDATE_INSTALLED_RESTART_REQUIRED`; otherwise re-read, re-sync, and derive `READY` for that
session. `COMPATIBILITY_NOT_VERIFIED` remains separate from the update installation outcome.

---

## 5. Update Discovery

A consumer agent can determine the update procedure entirely from `core-provenance.json`:

```
distribution.canonical_url      → where to fetch the distribution
distribution.update_entry_point → which script to run (scripts/install-core.ps1)
distribution.update_flag        → -IsUpdate $true
```

Conceptually:
```
pwsh -File scripts/install-core.ps1 -ProjectRoot <project> -IsUpdate $true
  [+ ProvenanceCoreSource, ProvenanceCoreRef, ProvenanceCoreCommit from setup script]
```

The public entry point is `mxagile-setup.ps1` (or the Company Layer variant), which
handles distribution acquisition, commit resolution, and invokes `install-core.ps1`.
Use that public entry point for "MxAgile updaten"; do not invoke the installer
with only `-ProjectRoot`, which defaults to fresh-install semantics and loses
previous provenance. Direct distribution invocations must pass the recorded
update flag and resolved source/ref/commit parameters.
From Bash, prefer `pwsh -NoProfile -File <distribution>/mxagile-setup.ps1
-ProjectRoot <project> -DistributionSource <source> -NonInteractive`.
Do not pass an unquoted PowerShell `$true` through Bash: shell expansion can
silently select install mode instead of update mode.

Do NOT create a second competing update mechanism. Do NOT create a second Core distribution
channel. Extend the existing mechanism only.

### Mandatory post-update compatibility and agent completion

This contract also applies to follow-up verification such as "ist mxagile korrekt
aktualisiert?". Commit equality answers Core currency only, never project health.
Read this contract and current compatibility evidence again before answering.

A plain request such as "MxAgile updaten" includes the read-only post-update
Doctor without another user question. The completion sequence is:
`FRAMEWORK_INSTALLED` -> Doctor -> `PROJECT_COMPATIBILITY_CHECKED` -> agent report.
Installer exit 0 means framework installation succeeded, NOT project compatibility.
The same check runs on repeated updates, even when the Core commit is unchanged.

After setup, read `.mxagile/state/last-update-result.json`, the installer-owned
handoff for this invocation. Check it against the current Core provenance and
the observed installer outcome; a prior result is not proof of this run. It is
diagnostic evidence only, never lifecycle authority. If the result is absent
(for example, updating from an older distribution), run the installed Doctor
directly with `doctor --project-root . --format json` and consume its result.
Never infer compatibility from framework version, commit, installer exit 0,
migration completion, or a previous Doctor result.
Do not filter completion output to version/commit or `[OK] Core` lines and then
infer overall success. Read the structured handoff even if a log filter shows
framework installation succeeded; compatibility and session re-sync are required.

The final agent response MUST contain:
- Framework: previous and new version/commit (UNKNOWN when unavailable), and
  update successful YES/NO from the installer outcome.
- Project Compatibility: Doctor executed YES/NO, compatibility state
  (`COMPATIBLE`, `PARTIAL`, `BLOCKED`, or `NOT_VERIFIED`), and `repair_status`.
- Blocking diagnostics: redacted category and relative source path, plus
  SAFE_DETERMINISTIC, AGENT_REPAIRABLE, DECISION_REQUIRED, and UNSUPPORTED counts. These count
  diagnostic findings, not distinct files or approved repair operations.

Keep a compatible result compact (no diagnostic dump). For incompatible results,
include UNASSIGNED tasks and other nonblocking diagnostics needed to explain the
state; reference the handoff for remaining details. Do not copy secret values or
source contents. If Python, dependencies, schemas, or valid Doctor output are
unavailable, report `NOT_VERIFIED` with the concrete reason, never PASS. Framework
installation may still be successful. A failed installer remains a failed update;
do not use an older successful handoff to override it.

### Bound self-update recovery while Delivery is BLOCKED

The installed `framework_update_recovery.py` provides only `UPDATE_DISCOVERY` and bound
`UPDATE_RECOVERY` for the current Consumer, existing authorized Git source, explicit ref,
pinned commit and approved preflight/payload plan. It delegates to this existing transaction
and canonical installer, preserving Company/Product provenance. Projection preflight and
apply use the same verified distribution source roots; Consumer runtime locks/state are
not treated as canonical distribution inputs. Ownership/foreign-target validation remains
unchanged. No arbitrary shell, setup filename, ordinary Delivery/Lifecycle write or
publication authority follows from this recovery grant.

A recorded `source_type: local` origin is additionally eligible only as an independently
verified, clean Git-backed source at the exact reviewed commit. The external Operator must
verify the bootstrap helper/dependencies before invocation and independently supply expected
Source/target/ref/commit, separate physical Source and acquired committed payload/tool/contract
fingerprints, reviewed Git EOL rule/metadata and current Core fingerprint through
`--source-evidence <JSON>`. Read-only EOL handling accepts verified CRLF Source/LF payload
without normalization writes, while raw Source byte drift still denies. The data also binds the approved
operations and existing Human/run references; neither a path nor `human-confirmed` alone is
verification. These expected values must not be generated by the candidate as its own trust.
The helper rejects missing/mismatched evidence and revalidates before distribution code.
The local source path/type remains unchanged; genuinely new origins remain excluded.

Already shipped legacy guards still deny the new command grammar. Only an explicitly
confirmed, one-time visible maintainer terminal bootstrap may invoke the verified new
distribution's recovery helper; no Hook-Off, guard/settings patch or hidden agent process.
See [the bounded recovery and legacy bootstrap contract](project-compatibility.md#framework-self-update-recovery-and-legacy-bootstrap).

This dedicated path has a **mandatory restart barrier**, overriding the same-session
read-only re-sync exception below. The ignored existing run store records the bound update
identity before Core mutation. The canonical handoff sets `restart_required: true` and
`session_contract.state: SESSION_RESTART_REQUIRED`; partial updates remain resumable and
blocked. Updated files/host registration do not prove that a running host reloaded code.
At fresh-session startup, the installed helper's read-only `restart-status` discovers the
persistent Update identity and pending recovery stages automatically. After an actual host
restart, ask one simple genuine confirmation ("Diese neue Session erfuellt den Restart.
Recovery fortsetzen?") and call `acknowledge-restart --project-root <absolute-root>
--human-confirmed`. Do not ask the User to copy an Update ID, invent a Run ID or operate the
framework CLI. The helper generates Run/audit IDs and verifies current tool/contract
provenance; a new Run or Python process alone is not restart evidence. It clears only the
operational barrier, exactly once per Update ID. Legacy explicit selectors remain valid.

Then explicitly read the returned contract paths and active recovery agent/skills. Invoke
`recover-session --project-root <absolute-root> --contracts-reloaded` to run fresh Doctor and
the existing preserve-evidence Epoch/Lifecycle Re-Sync. Missing Migration/Human decisions,
Doctor availability or canonical scope produce concrete reconciliation blockers, not another
restart. Contract-read confirmation is recorded as DECLARED; no automatic host reload or
cryptographic host attestation is claimed. Ordinary Delivery still needs its existing gates.

The operational receipt's six `restart_progress` stages supersede historical installer
restart flags after acknowledgement. Later fresh sessions continue remaining stages without
new confirmation; a later real update has a new Update ID and a new restart boundary.
`RESTART_RECOVERY_LOOP` identifies an acknowledged Update ID being made restart-required
again; record it as a Framework finding and inspect/reconcile rather than prescribe only
another restart. A fabricated confirmation is never permissible.

### Same-session contract re-sync before completion

Installing files does not reload instructions already loaded by the agent host.
`projections_currency: CURRENT` proves disk generation only, not loaded session
currency. Treat pre-update policies, skills and managed instructions as stale,
including when setup was invoked by an old session without this contract loaded.
The installer emits `RE_SYNC_REQUIRED` as a handoff, not proof of a reload.

Before the same session reports completion:
1. Re-read the installed `.mxagile/state/core-provenance.json` and
  `.mxagile/state/projections-manifest.json`; verify their non-null commit match.
2. Explicitly read the installed `.mxagile/policies/update-contract.md`,
  `.mxagile/policies/project-compatibility.md`, `.mxagile/policies/lifecycle-resync.md`,
  `AGENT.md`, and the active harness managed instruction projection (for example
  `.github/copilot-instructions.md`, `CLAUDE.md` or `AGENTS.md`). Re-read any
  active MxAgile agent/skill used for this update or verification from disk.
  Previously loaded text and a regenerated manifest are not these read operations.
3. Apply the existing Lifecycle Re-Sync read-only, preserving delivery state.
  Report `CONTRACTS_RE_SYNCED` only after these observed reads succeed; do not
  write a session attestation into the installer-owned result.
4. Consume the invocation-bound Doctor handoff as above (or run Doctor if missing),
  then report Framework Update and Project Compatibility separately, with Doctor
  executed, blocking diagnostic count and all four repairability counts. Unknown
  counts are UNKNOWN, never zero. Report repair need via `repair_status`; it must
  not disappear behind a CURRENT commit or a nonblocking compatibility state.

If the host cannot safely apply the re-read contracts, required reads fail, or
projection identity cannot be verified, report `UPDATE_INSTALLED_RESTART_REQUIRED`:
Framework update SUCCESS when installation succeeded; Project compatibility
NOT_VERIFIED for this session, with the concrete reload/re-sync gap. Preserve any
observed Doctor result as separate diagnostic evidence, not an overall healthy
verdict. Request explicit reload/re-sync or a new session only for this gap.
No unconditional restart is required when the read-only re-sync succeeds.

The automatic step runs Doctor only, never repair. SAFE_DETERMINISTIC availability
is not a green result before repair. Actual repairs follow the existing
project-compatibility and mission/autonomy contracts; DECISION_REQUIRED never
authorizes an automatic business decision. No lifecycle/wave changes, evidence
promotion, or finding closure are authorized by an update or Doctor result.

---

## 6. Offline and Network-Degraded Behavior

When upstream cannot be queried during system-check:

- Do NOT claim `CURRENT`
- Report `installed_commit: <known SHA>` (the locally stored commit)
- Report `upstream_commit: UNKNOWN`
- Report `currency: UNVERIFIED — SOURCE_UNAVAILABLE`

An unverified currency status does NOT mean the installation is out of date. It means
currency is unverifiable from the current network context.

---

## 7. Projections Currency

Generated platform projections carry their generation provenance in
`.mxagile/state/projections-manifest.json`:

| Field | Semantics |
|---|---|
| `generated_at` | ISO8601 timestamp of last generation |
| `generated_from_core_commit` | Core commit at generation time |
| `generated_from_core_version` | Core version at generation time |
| `generator` | Generator script name |
| `generator_owned_by` | Always `"distribution"` |
| `projection_version` | `"2"` for validated file-bound generation; legacy aggregate manifests remain readable |
| `outputs` | Verified target/source/host-family/SHA256 bindings for the complete output plan |

If `generated_from_core_commit` differs from the installed `commit` in
`core-provenance.json`, projections are **stale**. Inspect the transaction and use explicit
installed-Core resume; do not silently reinstall a newer Core. A pending activation,
invalid file hash or missing mandatory host coverage also blocks migration/re-sync and
delivery. `PROJECTION_RECOVERY_REQUIRED` / `resume_projection` takes priority over
migration, human resolution and re-sync until that boundary is complete.

If no manifest exists, projections currency is **UNKNOWN** — they may or may not be current.

## 8. Multi-Layer Update Transaction and Recovery

The Company Layer setup updates Core before the installed Company Layer. Core and Layer do not
share a safe repository-wide rollback: `update-layer.ps1` can restore only the Layer-owned directory
and its state manifest. Therefore the canonical strategy is **resumable partial update**, not
automatic Core rollback.

`.mxagile/state/update-transaction.json` is the active operational transaction marker. It is not
pipeline lifecycle authority and is removed only after all requested update stages, final Doctor,
and last-result handoff have completed. `.mxagile/state/last-update-result.json` remains the
last-attempt handoff; it is not current installed state. Current Core/Layer provenance and a fresh
read-only Doctor outrank any historical handoff. A failed/in-progress transaction must be compared
against those current records before resume.

| State | Meaning and allowed work |
|---|---|
| `BLOCKED_BEFORE_MUTATION` | Preflight failed before Core/Layer mutation. Read-only diagnosis and correction of the blocking precondition are allowed. A host Permission denial that prevents the installer process from starting cannot be persisted by MxAgile; report the host's denial as observed evidence, not an installer result. |
| `UPDATE_IN_PROGRESS` | Active transaction with persisted targets/stages. Read-only inspection only; no delivery writes or write-capable delegation. Resume only with the same Core source/ref/commit and Company Layer repository/ref using `-ResumeUpdate`. |
| `PARTIAL_UPDATE` | Core and Company Layer differ, or a stage failed before cross-layer completion. Delivery and write delegation are prohibited. Preserve current provenance, Layer backup/rollback evidence, and exact failure; resume only the recorded target or perform an explicitly reviewed recovery. |
| `UPDATE_FAILED_ROLLED_BACK` | A component updater restored its own prior projection. This is a component result; if Core already advanced, the overall transaction remains `PARTIAL_UPDATE`. |
| `UPDATE_INSTALLED_RESTART_REQUIRED` | All requested update stages completed, but the currently loaded host context is stale. Re-read installed contracts and perform lifecycle Re-Sync in-session when safe; restart only when the host cannot safely reload them. No delivery write/delegation before that boundary. |
| `COMPATIBILITY_NOT_VERIFIED` | Current Doctor could not produce a valid result. Installation status and compatibility remain separate; no healthy/READY claim. |
| `READY` | Session-derived only after current Core/Layer provenance, final Doctor, installed contracts, and lifecycle position are verified. Never derive READY from the last-result handoff alone. |

The transaction records previous and target Core/Layer identities, completed and failed stages,
exact failure, affected generated artifact paths, migrations, Doctor/compatibility status,
context-invalidated state, restart/Re-Sync requirements, and component rollback/resume evidence.
Layer target version/commit is recorded after target manifest resolution and before Layer mutation.
If the process ends with an active marker, the next session must detect it before normal delivery.

Context-invalidating events include Core, Company Layer, or Project Layer updates; regeneration of
agent/skill/policy/schema projections; branch/HEAD changes; lifecycle changes; external changes;
conversation compaction; and child-agent results. Use the existing lifecycle Re-Sync and source
fingerprints rather than introducing a second lifecycle state machine. A same-session re-read may
be sufficient when the host safely exposes the installed contracts; otherwise the state remains
`UPDATE_INSTALLED_RESTART_REQUIRED` until a fresh session performs Re-Sync.

---

## 8. Content Fingerprint — Architectural Decision

A commit hash is sufficient for normal distributed installs from the canonical Git source.

A content fingerprint (hash of `.mxagile/` directory contents) would add value for:
- Detecting local drift (modified `.mxagile/` files after install)
- Damaged installations where files were edited or deleted

**Decision**: Content fingerprinting is NOT implemented in this version. The commit hash
provides sufficient integrity for the primary consumer update use case. If local drift
detection becomes a production requirement, a `content_hash` field can be added to
`core-provenance.json` at `schema_version: "2"` without breaking existing consumers.
