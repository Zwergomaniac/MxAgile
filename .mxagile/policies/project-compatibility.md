# Project Compatibility Doctor and Controlled Repair

## Authority and scope

Framework installation, migration completion, current artifact compatibility, and
evidence freshness are separate facts. Doctor is a deterministic read-only
projection, not another lifecycle state machine. Historical `migration: complete`
and `artifact_canonicalization: complete` do not substitute for a current check.

`FRAMEWORK_INSTALLED` means the payload was distributed. A Doctor result records
`PROJECT_COMPATIBILITY_CHECKED` with `COMPATIBLE`, `PARTIAL`, or `BLOCKED`.
`COMPATIBLE` corresponds to `PROJECT_COMPATIBLE`, and `PARTIAL` to
`PROJECT_PARTIALLY_COMPATIBLE`. `repair_status` is `PROJECT_REPAIR_REQUIRED`,
`DECISION_REQUIRED`, or null. No result is persisted as new lifecycle authority.
Missing Python, PyYAML, jsonschema, or schemas is unavailable verification, never
passed verification. Session/model freshness can remain unknown independently.

## Commands in an installed project

```powershell
python -m pip install -r .mxagile/tools/requirements.txt
python .mxagile/tools/project_compatibility.py doctor --project-root .
python .mxagile/tools/project_compatibility.py doctor --project-root . --format json
python .mxagile/tools/project_compatibility.py repair --project-root . --dry-run
python .mxagile/tools/project_compatibility.py repair --project-root . --apply --plan-hash <approved-hash>
```

Framework development uses `scripts/project_compatibility.py` instead.
Doctor exits 0/1/2 for compatible/partial/blocked; operational failures exit 3.
The installer reports installation and compatibility separately and never repairs
project artifacts. Doctor and dry run never create project files or caches.

## Diagnostic contract

The Project Status schema defines `compatibility` and each diagnostic's stable
ID, severity, category, relative source path, parser line/column, artifact type,
board area, repairability, proposed rule, authority, and blocking flag.
Messages never contain parser snippets, validator values, or raw source content.
Coverage distinguishes recognized, parsed, invalid, and unassigned artifacts.
Partial counts cover recognized valid records, not an asserted complete inventory.

Missing sources are MISSING, invalid syntax/schema/IDs are INVALID, unsupported
variants are UNSUPPORTED, missing assignments UNASSIGNED, conflicting authority
AMBIGUOUS, drift STALE, and unattested freshness UNKNOWN. Valid sibling records
remain visible. Duplicated artifact IDs are excluded from authoritative counts.

## Identity and provenance rules

Page identity is the `page_id` field, independent of both filename and Mendix
implementation name. New UI-Agent output uses `planning/ui-inventory/<page_id>.yaml`;
historical descriptive filenames such as `Customer_NewEdit.yaml` remain readable as
storage-only legacy variants. `page_name` records the current Mendix implementation
binding and may change without changing `page_id`. Duplicate valid `page_id` values
are blocking and never resolve by filename or name similarity. Long-lived artifacts
reference Page IDs; a functional Requirement does not change when its implementation
binding changes.

New Test Contracts use `planning/test-contracts/TC-NNN.yaml`. For compatibility,
`TC-NNN-<ASCII descriptive suffix>.yaml` is a documented legacy variant only if
the internal ID is exactly that numeric prefix and the complete canonical schema
validates. Duplicate IDs or conflicting internal IDs are never accepted.

An explicit `wave_id` remains authoritative. Missing assignments can be repaired
only by `migrated_from_checklist_v1`: `migrated_from` must name one existing,
parseable `planning/checklists/W*-implementation-checklist.yaml`, the exact wave
must exist in canonical process state, and any declared checklist wave must agree.
No task-ID/title similarity is used. A contradiction is DECISION_REQUIRED.
`assignment_provenance` preserves the rule and exact source; `migrated_from`
is retained. Workpackages are never invented; absence is reported separately.

## Bound Human Resolution Recovery

`NEEDS_HUMAN` never grants ordinary Edit, shell, Child, lifecycle, model or publication
permission. `project_compatibility.py resolve --dry-run --project-root <absolute-root>
--format json` projects supported resolution contracts from the live Doctor diagnosis
and its existing `contract_migration.decision_references`; it creates no Decision registry.

The dedicated `resolve` operation requires `--diagnostic-id`, `--migration-id`,
`--source-path`, `--field`, `--source-fingerprint`, `--value`, `--human-reference`,
`--run-id`, and explicit `--human-confirmed`. The reference must identify an actual
current-session Human decision (`USER-...`), not an agent-invented approval. The host/caller
is responsible for supplying that decision evidence; a CLI flag is not independent
proof of Human identity. Missing confirmation or any stale binding rejects the operation.

The current closed recipe is `requirement_successor`: a canonical superseded Requirement
with a missing successor may receive exactly `superseded_by: <unique valid REQ-ID>`.
The original ID, status, semantics, acceptance criteria, source revision and every other
field remain unchanged. Schema and reference checks reject nonexistent, invalid,
ambiguous, self-referential or cyclic targets. No other source is automatically repaired.
Future lifecycle recipes must be independently diagnostic-bound, schema-valid and scoped;
unknown recipes fail closed rather than becoming general field-edit permissions.

Installed tool hashes and contract identity bind host recovery authorization.
`HUMAN_RESOLUTION_WRITE` applies only to the exact installed Resolve command, not general
writes to its source path. Context/Git drift and a blocked Doctor do not prevent this
narrow recovery; incomplete installation/projections or legacy migration still do.

The existing migration record retains `resolution_receipts` as recovery/audit history,
not a second Requirement truth: diagnostic, migration/contract identity, source/field,
before/after fingerprints, Human value/reference, Run and timestamps. A `PENDING` receipt
precedes atomic source replacement. Failure never records a false `APPLIED`; interrupted
metadata finalization can resume against the proven after-fingerprint without rewriting
the source. A verified identical repeat returns `ALREADY_RESOLVED`; a conflicting repeat
cannot overwrite the earlier resolution.

After the source write, migration is re-evaluated without other source repairs. Only a
complete migration and finalized receipt permit fresh Doctor, then canonical lifecycle
reconciliation and scope-preserving Context re-sync. Pending receipts block re-sync;
applied receipts invalidate older Context checkpoints. Historical Doctor results do not
replace the current diagnostic report. Recovery never advances a Mission/Wave.

## Canonical candidate validation and bounded last-write recovery

Before an exposed canonical `Write`, `Edit` or `MultiEdit`, project the complete candidate
in memory and validate syntax, schema, identity and relevant existing canonical references.
An empty reference inventory does not waive referential integrity. Config and Checklist
validation retain Company/Project extensions while checking known Core field types and task
progress. Parent Spec/Test Contract references must resolve uniquely to valid canonical
artifacts; Verification Plan assignments must name an actual parent proof point. Native Windows
case aliases do not bypass canonical matching. Noncanonical source edits do not incur this
canonical validation scan.

```powershell
python .mxagile/tools/project_compatibility.py validate-write --project-root . --target-path planning/decisions/DEC-058.yml --candidate-file .concord/scratch/decision-candidate.yaml
python .mxagile/tools/project_compatibility.py repair-last-write --project-root . --dry-run
python .mxagile/tools/project_compatibility.py delivery-preflight --project-root .
```

A rejected candidate never reaches the host writer. Unprojectable shell mutations with an
exposed canonical target are denied; use a candidate-validating writer instead of redirecting
shell output into canonical files. A verification/service keyword does not exempt an opaque
command with an exposed canonical target. Git index operations are not source-content mutations.
Dynamic program side effects without an exposed target remain a host observability boundary,
not evidence of successful prevalidation. A host must preserve the validated bytes and atomic
replacement semantics; a PreToolUse response alone does not attest the host's write algorithm.

### Doctor-blocked bounded canonical repair

`DOCTOR_BLOCKED_BOUNDED_REPAIR_UNAVAILABLE` describes a missing recovery channel, not an
incorrect Doctor block. Doctor remains authority. The canonical installed runner is
`.mxagile\tools\control-plane\doctor_repair.py`. `repair-last-write --apply` is a strict
compatibility facade to this same attestable runner, never a legacy direct-write bypass.
Unattested legacy snapshots remain inspection-only; a candidate file cannot extend repair
scope. This hardens the existing before-snapshot/candidate-fingerprint contract for multiple
artifacts; it does not borrow or duplicate `HEAD_STALE` transition recovery.

When current host own-write evidence exists, the blocked guard surfaces
`propose_bounded_repair` as recovery advice instead of a blanket `human_resolution`.
This advice permits no normal mutation; proposal validation and bounded authorization are
still mandatory. Without attested ownership, human resolution remains the fail-closed default.

The host recorder captures each authorized existing canonical file before Write/Edit/MultiEdit:
Run, Mission/Wave, exact worktree root and Git directory, branch, HEAD, index hash, Before
bytes/hash, HEAD bytes/hash, initially clean flag and exact candidate fingerprint. Repeated
own writes retain the initial Mission snapshot, capture the most recent valid Before snapshot
for this write's inverse diff, and require the preceding exact candidate. Earlier valid own
work is preserved; recovery does not rewind the whole Mission.
A denied candidate, absent snapshot, unavailable host Run, invalid Before state, foreign later
edit, symlink/reparse point or hardlinked target cannot establish ownership. A new artifact
may be reverted only when its Before was genuinely ABSENT, it was not HEAD-tracked, and its
invalid creation bytes have exact host attestation. `REVERT_OWN_CREATED_FILE` removes only
that own creation; it is not general canonical delete authority. The agent cannot write the journal.
The registered native PostToolUse hook must additionally attest successful execution with
its exact host `tool_use_id`, matching candidate bytes, unchanged identity and Mission binding.
PreToolUse alone leaves PENDING_HOST_WRITE, never automatic repair authority. Failed calls,
missing PostToolUse/Run evidence or an unmatched tool ID remain unowned for recovery.
Existing journals predating this recorder do not attest a multi-file change set; missing
ownership remains human resolution rather than an invented retrospective journal.

A structured proposal contains `repair_id`, `doctor_finding_id`, `blocking_diagnostic_code`,
`recovery_class`, `affected_paths`, `affected_entities`, `expected_before_state`,
`observed_invalid_state`, `intended_after_state`, `authority`, `repair_operations`,
`forbidden_operations`, `validation_steps`, `rollback_plan`, `evidence_refs`, `expires_at`,
`operation_lifetime`, identity/binding and Doctor-before evidence. `proposal_hash` binds the
entire object. Validation regenerates the exact proposal from protected snapshots and current
Doctor's compatibility, complete diagnostic list and source fingerprint. Unverifiable
Dependency Advisor transport metadata is not canonical repair authority; blocking dependency
Diagnostics remain fully included. No free-text approval, agent-provided replacement, filename guess, timestamp or
text similarity establishes authority. Each selected path must have its own current blocking
Doctor diagnostic and exact agent candidate. Extra unaffected paths fail closed.

Public CLI inspection redacts snapshot payloads, credential fields, sensitive observations,
URL credentials/tokens and private keys without changing the protected proposal or its hash.
Doctor supports read-only `--diagnostic-id`, `--category` and `--blocking-only` selectors;
filtering never clears the global compatibility block. Blocking text diagnostics include
field, observed value, expected contract, authority, recovery and primary/cascading links.
Only exact canonical interpreter/script/selector grammar is classified as a Doctor read;
smoke/mutation flags, shadow scripts and injected interpreter execution are not read bypasses.
The same pinned Doctor repair route is available through Bash, PowerShell and terminal
adapters; new adapters do not inherit other update, commit or auxiliary recovery authority.

#### Diagnostic source and resolution candidates

Existing consumer inconsistencies are not retrospectively adopted as own writes. The
separate `diagnostic_repair.py` mode supports `UPDATE_DIAGNOSED_SOURCE`,
`UPDATE_DIAGNOSED_RESOLUTION_TARGET`, and `CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET`.
Its public facade is the pinned installed `project_compatibility.py repair` command:

```text
python -B "<project>\.mxagile\tools\project_compatibility.py" repair --dry-run --project-root "<project>" --candidate-dir "<candidates>" --format json
python -B "<project>\.mxagile\tools\project_compatibility.py" repair --apply --project-root "<project>" --candidate-dir "<candidates>" --format json --run-id <host-run> --plan-hash <dry-run-plan-hash>
```

Use absolute paths. Candidate directories mirror exact project-relative filenames; they
provide bytes, never authority. Only blocking `AGENT_REPAIRABLE` findings authorize potential
source/resolution membership. Directory hints, ambiguous targets, decision-required findings,
unsafe paths and extra candidate files are rejected. Scenario `screen_id` resolves an exact
Page filename from a unique existing logical identity or the canonical `PAGE-*.yaml` convention;
invalid or ambiguous identities retain no exact resolution grant.

When `DOCTOR_BLOCKED` prevents preparing candidates, use only the pinned diagnostic staging
operation, not ordinary Write/Edit, interpreter scripts or external scratch directories:

```text
python -B "<project>\.mxagile\tools\project_compatibility.py" repair --stage --project-root "<project>" --run-id <host-run> --format json --staging-request '<inline-JSON-request>'
```

The request contains `project_root`, `run_id`, the current Doctor `source_fingerprint`, and
`candidates`. Each candidate contains the exact `target`, all relevant `diagnostic_ids`, the
canonical `schema` filename, `artifact_id`, and the full candidate `artifact` JSON object.
The trusted host serializes and hashes that object; no arbitrary scratch write is needed to
compute hashes or encode content. Alternatively, exact bytes may be supplied as `content_b64`
plus matching `sha256` instead of `artifact`; the whole request can also be base64 encoded.

Staging validates the same complete schema/ID/reference/protected-value contract as repair
before writing any candidate. It binds the native host session and Run to project/worktree,
HEAD/index, Context, installed contract, diagnosis and exact Source/Resolution targets.
Only derived files under `.mxagile/state/runs/diagnostic-repair-candidates/<run>/STAGE-<hash>/`
are created exclusively. The manifest binds exact filenames, candidate hashes, schemas and
expiry. A repeated request, stale diagnosis/HEAD/index/context, foreign Run/session, modified
candidate or extra file confers no authority. Use the returned `candidate_dir` and `plan_hash`
for the normal bounded repair. Generic writes remain denied, including writes into this
staging directory; the standalone facade can only read a receipt from the trusted host.

`EPOCH_CHECKPOINT_TIMEZONE_MIGRATION_REQUIRED`, `AUXILIARY_INTERRUPTION_REQUIRES_RESYNC` and
`CONTEXT_STALE_AFTER_HUMAN_RESOLUTION` may coexist with this diagnostic prerequisite repair.
They are not cleared, downgraded or ignored for normal Delivery/mutation. After the bounded
repair, rerun Doctor, reconcile the contract and perform canonical Epoch/Lifecycle re-sync.
Unrelated recovery blockers, update/restart boundaries and decision-required findings remain
fail-closed. This exception belongs only to diagnostic candidate repair, not generic writes.

Before granting, validate the complete candidate schema, logical identity, references and
protected decision/status values. Evidence files cannot be manufactured by this channel;
identity evidence must already exist with its actual hash. References required by a candidate
must already exist: materialize a diagnosed companion in a separate bounded repair first
rather than assuming a future file in the same candidate directory proves a reference.

The one-shot plan binds project/worktree, branch/HEAD/index, Context/Mission/Wave/lifecycle,
installed contract/runtime, full Doctor diagnosis/source fingerprint, exact paths and entity
IDs, operation kind, candidate inventory/bytes, and Before hashes or explicit `ABSENT`.
CREATE uses exclusive creation and never overwrites a concurrently appeared file. UPDATE
requires unchanged Before bytes. A changed diagnosis, candidate, context, HEAD or index
invalidates the plan. Normal Delivery, model mutations, shell writes and Git publication
remain blocked. Contract reconciliation pending and post-update context staleness may coexist
with this exact prerequisite repair; unfinished installation, missing host restart, legacy
migration, human-decision recovery and unrelated blockers are not bypassed.

The pinned native host boundary grants and executes diagnostic repair using its exact session,
tool-use ID and arguments fingerprint plus the validated Doctor plan; the shell facade only
reads the verified receipt. This typed request binding is not human consent or a MAIN role
assertion. Missing role attestation stays UNKNOWN: it cannot authorize commit, push or own-write
revert. If a host explicitly attests a SUBAGENT, diagnostic mutation is denied. Serialized
roles, run IDs and standalone CLI invocation cannot grant repair authority. The existing
ignored local repair store and shared authorization store retain auditable transitions.
Doctor is immediately rechecked: selected findings must disappear and no new blocking
finding may appear. Rollback restores UPDATE or removes CREATE only while the own After bytes
remain exact; foreign After bytes are preserved and reported as an incomplete conflict.
This does not replace the separate own-write-inverse mode or confer acceptance evidence.

| Recovery class | Current authorization boundary |
|---|---|
| RESTORE_LAST_KNOWN_VALID_STATE | Deterministic only with exact host own-write evidence; the runner emits the equivalent REVERT_AGENT_OWN_CHANGE class |
| REVERT_AGENT_OWN_CHANGE | Bound Mission authority, no extra user question; exact valid Before bytes and exact own inverse hunks only |
| CORRECT_INVALID_ENUM_OR_STATUS | Only as exact own-change reversal above; a different valid status is a human/normal reconciliation decision |
| COMPLETE_REQUIRED_COMPANION_ARTIFACT | Only the separate diagnostic candidate mode can create an exact schema-backed resolution target under bound native host/Doctor-plan authority; never a directory grant or own-write inverse |
| REMOVE_CONFIRMED_TRANSIENT_CORRUPTION | Only if already proven by the exact own-change reversal; no canonical delete permission |
| REPAIR_REFERENCE_TO_EXISTING_AUTHORITY | No guessed target; exact Before reversal, the separate bound diagnostic candidate mode, or a separately authorized canonical decision |
| HUMAN_DECISION_REQUIRED | Always blocked; this runner never accepts a human-confirmed flag as invented decision authority |

No new blanket semantic-repair engine is introduced. Human resolution is required for multiple
valid repairs, business status/Replacement/Supersede decisions, deletion, lost foreign changes,
unclear authority and history rewrite. An explicit human decision must use its existing
concrete source-resolution/normal reconciliation contract, not relabel an automatic proposal.
History rewrite, commit, push and branch changes are never repair operations, even if requested.

The own-write update operation is `REVERT_OWN_HUNKS`: the recorded candidate-to-Before diff, with exact
line ranges, hunk hashes, entity IDs and complete Before/After fingerprints. A physical atomic
file replacement realizes this exact inverse diff; it is not Git file restore. Foreign Before
hunks are preserved byte-for-byte and `file_restore_safe` is false for mixed initial ownership.
Any foreign edit after the candidate revokes automatic repair rather than risking a fuzzy merge.
A full-file inverse is safe only when the initial file was clean and all changes are proven own.
No agent-selected FILE_RESTORE, arbitrary scripts, Git restore/path restore or alternative shell
route is authorized. At most 64 files and 256 KiB per snapshot; larger scopes fail closed.

Transition:
`DOCTOR_BLOCKED → REPAIR_PROPOSED → REPAIR_VALIDATED → REPAIR_AUTHORIZED → REPAIR_EXECUTING
→ REPAIR_APPLIED → DOCTOR_RECHECK_REQUIRED → REPAIR_VERIFIED`.
Authorization lasts at most 15 minutes and one execution. It closes automatically on success,
failure, stale preconditions or postcheck. The exclusive local transition lock prevents a second
repair. Direct product/planning/implementation writes, generic Write/Edit and Git operations
remain blocked; pending/incomplete repair also blocks delivery after the artifact blocker clears.

Immediately before execution and each atomic replacement, verify worktree/Git directory, HEAD,
branch, exact index hash, target hashes and absence of merge/rebase/cherry-pick/sequencer/index
lock. Before execution also recheck Mission/Wave, current Doctor findings, source fingerprint,
canonical schema contract, Core provenance and current repair-policy fingerprints,
ownership journal hash and expiry. Core tool integrity is checked again after repair. Update/migration/projection or HEAD
recovery blockers are not bypassed. Changed preconditions close authorization with
`REPAIR_PRECONDITION_CHANGED`; invalid scope is `REPAIR_SCOPE_VIOLATION`. Interrupted writes
remain `REPAIR_INCOMPLETE`, never automatically adopt partial state.

The same Compatibility Doctor used by the guard runs automatically after all replacements:
- Selected blocker gone, no blockers: repair PASS; normal control-plane checks run again.
- Selected blocker gone, unrelated preexisting blocker remains: repair PASS, project DOCTOR_BLOCKED.
- Selected blocker remains: REPAIR_DID_NOT_CLEAR_BLOCKER / FAILED.
- New blocker: ADDITIONAL_BLOCKER_FOUND / REGRESSION, fail closed.
Rollback restores invalid bytes only where the exact repair After hash still matches. Concurrent
foreign bytes are never overwritten; conflicts remain REPAIR_INCOMPLETE for human resolution.
A repair PASS never implies full Doctor PASS, gate PASS, acceptance, delivery or publication.
After successful scoped recheck, consumed journal entries are retired so later normally
authorized Writes are not rejected against the old invalid candidate. The per-repair receipt
retains the scoped original ownership evidence; unrelated journal entries remain untouched.

Phase A removes only the agent's invalid write, for example eight `ambiguous` status hunks back
to their proven original `accepted` values. Phase B runs only after Doctor/control-plane recovery:
explicit SUPERSEDED with unknown successor can reconcile to `draft` and LINEAGE_UNRESOLVED
Open Item under normal intake/impact policy. No successor is invented. The runner never combines
Phase B with blocked-state Phase A or promotes Mission/Wave lifecycle state.

Recovery records use the existing ignored `.mxagile/state/runs/` store, specifically
`doctor-repair/`: own-write journal, active proposal/state, per-repair retained transition
receipt, strictly structured local evidence and exclusive lock. All are NOT_FOR_COMMIT and
must be absent from the index. Core sync preserves this runtime state. Generic scratch writes
remain denied during DOCTOR_BLOCKED. The evidence operation allows only bounded classification
and `git:`, `doctor:`, `policy:`, `schema:` references; no arbitrary product payload or path.
The runner alone materializes proposal/evidence without a canonical project mutation.

Receipts record Before/After hashes, actual artifacts/hunks, authority, authorizing Run/actor,
Doctor before/after, transitions/times, result, rollback/failure and audit status. The existing
run-event writer is reused. Audit failure is explicitly UNAVAILABLE, never silently swallowed:
failed pre-authorization audit does not permit execution; post-authorization audit failure keeps
the actual repair/Doctor outcome but blocks normal delivery with CANONICAL_REPAIR_AUDIT_UNAVAILABLE.

Example installed route (use absolute Windows paths and the host-provided current Run):
```powershell
python -B "<root>\.mxagile\tools\control-plane\doctor_repair.py" propose --project-root "<root>" --run-id RUN-current
python -B "<root>\.mxagile\tools\control-plane\doctor_repair.py" authorize --project-root "<root>" --run-id RUN-current --repair-id REPAIR-<id> --proposal-hash <hash>
python -B "<root>\.mxagile\tools\control-plane\doctor_repair.py" execute --project-root "<root>" --run-id RUN-current --repair-id REPAIR-<id> --proposal-hash <hash>
```
The host hook recognizes only the integrity-checked installed runner and exact argument grammar;
execution independently revalidates Core tool/schema integrity and all proposal preconditions.
Copilot/other hosts without mandatory hook/Run evidence must report enforcement UNAVAILABLE,
not treat this policy as a functioning universal host sandbox.

## Delivery phase prerequisites

Run `delivery-preflight` immediately before major workpackages or transitions into implementing,
verifying and closure, not before every read. The transition guard reuses current Doctor,
Mission/Wave, Context and canonical Task/Spec links. Matching PROPOSED governing Decisions
block entry; plan prose and legacy `requirements.assigned` annotations cannot supply authority.
Current nonterminal tasks prevent verifying/DONE. A required or recorded Security Gate cannot
be omitted at closure, and its PASS needs its own fingerprinted evidence. Clean model checks,
Browser-Smokes and unrelated gate proofs do not substitute for this evidence.

`--require-capability` records `NOT_OBSERVABLE` until an appropriate current host/provider
execution probe is available; a registry declaration is not EXECUTABLE_AVAILABLE and absence
of a probe is not global Playwright UNAVAILABLE. Pre-implementation checkpoints are recommended
for major migrations/replacements/revisions, not mandatory commits for every small edit.
Before a larger experimental implementation: finish required Core update/migration, run the
current Doctor, reconcile relevant Mocketeer targets, understand the working tree (including
foreign changes), then create a bounded explicitly authorized checkpoint commit. Only then
begin the experimental implementation; never include foreign changes just to obtain a clean tree.
The preflight reports missing Git observability as unknown, not clean. Its checkpoint count is
Mission-declared history, not verified Git evidence, acceptance or publication authorization.
Scope-relevant PROPOSED decisions are rechecked before delivery workpackage delegation;
a trusted read-only diagnostic handoff remains the separate existing non-delivery path.

## Legacy Compatibility Matrix

This matrix separates observed legacy shapes from verified framework producers. Example Project's CCM
report identifies the checked Core baseline as MxAgile 1.9.0; SCR-002 records an earlier 1.8.0
installation. The exact producer/version for each individual legacy artifact remains unverified.
Compatibility does not authorize editing Example Project or accepting arbitrary fields.

| Cluster | Legacy shape → current shape | Historical producer evidence | Equivalence and migration/projection | Original mutation / ambiguity | Validation after projection |
|---|---|---|---|---|---|
| FW-A Test Contract | `proof_points[].traceability.requirement_ids[]` → same canonical PP-level field; TC-level `requirement_ids[]` remains broader contract coverage | Previous `test-contract.schema.json` rejected the field; exact project producer/version unknown | Direct relationship semantics; additive Contract v2 field, no rename or data conversion | No mutation required. Missing/empty PP list is allowed; duplicate IDs fail schema; unknown targets are reported, not invented | Full TC schema, canonical Requirement-target lookup, duplicate/ambiguous identity checks; artifact index emits distinct TC- and PP-provenance edges |
| FW-B Requirement source | `stakeholder` → category; `design_contract_revN` → `source: design_contract`, `source_ref: REV-N` | `stakeholder` and `security_review` occur in framework fixtures; Discovery documents `source: design_contract`; historical revision-string producer/version not found | `requirement_design_contract_revision_v1` projects only the exact `design_contract_rev<digits>` form; finite categories are enumerated | No mutation required. Unknown values and conflicting `source_ref` remain schema/authority diagnostics | Requirement v2 schema plus full artifact-reference validation; source reference remains provenance, not ACTIVE_TARGET authority |
| FW-C Process State (FINDING-013) | `runtime_verification`, `feature_scope`, `terminal_state`, or unknown audit keys at process-state root → no automatic target | Current producer/policy owns wave phase and gates in `planning/lifecycle/process-state.yaml`; exact historical producer/version for the reported keys not found | No equivalence established: runtime evidence belongs to parity records, feature-scope progress to mission state, terminal phases to lifecycle definitions | No mutation/projection. Wrong-authority fields are `DECISION_REQUIRED`; unknown fields remain schema errors. `done` remains the only configured terminal wave phase | Current process-state v1 schema; lifecycle/mission/parity authorities remain independently validated |
| FW-D Evidence Manifest (FINDING-012) | ISO-date `created` → `created_at`; `scenarios[]` → `entries[]` only when the complete transformed manifest validates | Current producer is `evidence-manifest.schema.json`; historical producer/version and original `scenarios` granularity are unverified | `evidence_manifest_created_v1` and `evidence_manifest_scenarios_v1` are read-only aliases; the entire transformed manifest must validate, including required `wave_id` | No mutation required. Missing/unknown `wave_id` is not inferred from filename, entries, or timeline; conflicts and non-equivalent payloads remain diagnostics. Stale result and capture provenance are copied unchanged | Full manifest schema, wave and Requirement reference checks, evidence-path checks; no state promotion or freshness update |
| FW-E Requirement date | ISO-date `created` → `created_at` | Current Requirement schema previously had neither field; exact historical producer/version unknown | `requirement_created_v1` maps a valid ISO date only | No mutation required. Conflicting values, malformed date, or any other shape is not projected | Full Requirement v2 schema and Doctor reference validation |
| FW-F Page/UI Inventory | Template-era `section_id` → `sections[].id`; navigation `target` → `leads_to_page` only when the legacy item also has `action_id`; current producer fields include `page_name`, `title`, `mockup_id`, structured roles | `.mxagile/templates/generic/ui-inventory/template.yaml` is direct producer evidence for these legacy properties; its version is not recorded | `page_section_id_v1` is an exact alias. The navigation target is only a projection when its action binding is already explicit; the old template omitted `action_id`, so those records do not validate through this rule. Page Contract v2 explicitly models the remaining producer fields and rejects unknown root/core nested properties | No mutation required. Missing action bindings, conflicting aliases, `page`/`source`/`screen_id`, unknown mockup references, and active-target drift are not guessed or rewritten | Full Page v2 schema, existing ACTIVE_TARGET/revision checks, and path/reference checks |
| FW-G Task Inspect (FINDING-011) | Canonical `inspect.type` + `inspect.target` with optional `expect`; supported types are `entity`, `microflow`, `association`, `rule`, `snippet`, and `page` | Consumer reality evidence confirms all six types and that each target remains a structured Mendix binding. `mxcli describe` supports the same six types. | Task v2 accepts one discriminated type/target pair. Legacy `inspect.<type>` forms are projected read-only and can be migrated losslessly by `TASK_INSPECT_TYPED_TARGET_V1`, preserving target and any existing `expect`. | More than one target, mixed legacy/canonical fields, unknown properties, or unsupported forms are never migrated. Missing `expect` is `EXPECTATION_MISSING` / `DECISION_REQUIRED`; target existence does not establish semantic acceptance, and no expectation is inferred from prose. | Full Task v2 schema; focused six-type, cardinality, migration, missing-expectation and Acceptance Agent checks. Consumer artifacts remain untouched during framework development |
| FW-H Verification Impact (FINDING-014) | Non-TC `*-verification-impact.yaml` stored in `planning/test-contracts/` → unsupported artifact in a TC-only collection | FINDINGS.md identifies `REV14-verification-impact` as not a Test Contract; payload and producer/version are unavailable in this repository | No projection and no new Core schema without a verified payload/authority contract. Current TC discovery is restricted to `TC-*.yaml` | No physical move or mutation. Doctor reports `UNSUPPORTED_VARIANT` / `UNSUPPORTED`; it does not apply TC ID/schema rules or count the record as a Test Contract | TC records still require canonical TC identity and full schema. Whether the analysis belongs under another directory or needs a contract remains unresolved |
| FW-I Standalone Interaction Records (FINDING-015) | `interaction-metadata-*.yaml` / `interaction-states-*.yaml` in UI inventory → not Page records | Current UI-Agent/Page contract stores `interaction_states` inside a Page; historical standalone producer/version and payload are not available | No Page projection: standalone records have no established Page identity/authority. They are excluded from Page/Board target consumption and reported as `UNSUPPORTED_VARIANT` / `UNSUPPORTED` | No mutation, page ID, navigation, or relationship is invented. A dedicated record contract or authoritative migration requires payload evidence | Current Page schema remains strict; exact legacy interaction-record contract remains unresolved |
| FW-J Legacy Story Sources | `planning/stories/REQ-NNN*.md` alongside `requirements/REQ-NNN.yml` | Discovery historically writes story Markdown; `canonicalize_artifacts.py` consumes it as explicit migration input | No automatic superseded mapping from matching IDs. Project Status and Artifact Index read canonical Requirement YAML only, so story Markdown does not duplicate Board counts | No deletion or physical migration required for status/Board. Canonicalization remains an explicit controlled migration; unmatched stories remain historical source input | Doctor does not count story Markdown as Requirements; canonical references resolve only against unique Requirement YAML records |

### Grown-consumer legacy normalization

The anonymized `tests/fixtures/legacy-upgrade/realistic-consumer.json` extends the
existing upgrade acceptance with observed canonical YAML shapes, not project-specific
business rules. Exact producer commits remain unverified.

- Decision `OPEN` maps to `PROPOSED`; `ux` maps to `ux_interaction`. `DECIDED`
  maps to `CONFIRMED` only with an explicit non-empty confirmer and ISO confirmation
  date. `decided_at`/`decided_by` are aliases of `confirmed_at`/`confirmed_by`.
  Contradictory aliases or approval evidence on an OPEN decision fail closed.
  The entire projected Decision must validate. Missing approval is never invented.
- Requirement `source: parity_check` is preserved as an origin category, not relabeled
  `native` or treated as acceptance evidence. `source_ref` remains unchanged.
- A hyphenated Mission slug is valid; the Mission ID is preserved, not renamed to
  match an Epoch, branch, or another Mission.
- Process-state `not_started` preserves a registered Wave before lifecycle entry.
  It grants no implementation or transition permission and is never promoted to
  `discovery`, `ready`, or `done` by normalization. Finite historical
  `requirements` annotations (`assigned`, or `no_requirements_assigned` with optional
  `note`/`linked_existing`) and `verification` summaries (`lint`, `docker_check`,
  `errors`) are retained. They are not Task assignment or current proof evidence.
  `errors: 0` and historical `done` do not establish a verified acceptance gate.
  Unknown properties, malformed IDs, and contradictory assignment shapes still fail.
- A superseded Requirement without one unique canonical successor remains
  `DECISION_REQUIRED`. No matching title, later date, or Git commit supplies that successor.

Normalization rules do not own lifecycle or completion authority. The contract coordinator
below records their scoped result; old `migration: complete` remains history, not current
compatibility. Epoch/Mission/Process/Git reconciliation and recovery-only cleanup remain
separate from format normalization. No normalizer refreshes an Epoch or selects the
allegedly newest canonical authority.

## Contract-bound update reconciliation

Mandatory projection recovery precedes any safe contract writes. Core/manifest mismatch,
pending Core activation, invalid file-bound outputs or missing required host families yield
`PROJECTION_RECOVERY_REQUIRED`; re-sync cannot repair them. Use explicit canonical
installed-Core resume, preserving the installed identity and recorded Company target.
Only after all projections validate may the existing contract reconciliation/Doctor pipeline
continue. Successful projection repair does not resolve human decisions or authorize delivery.


`project_compatibility.py contract-snapshot` hashes normalized JSON from installed Core
schemas. Object-key ordering and JSON formatting do not change identity; schema content,
including descriptions, does. Version labels and commit equality are not artifact-contract
proof. Current `core-provenance.json.artifact_contract` must match the observed snapshot.
Missing identity is unobservable, never CURRENT.

The canonical installer runs `migrate --apply-safe` before its final Doctor. The public
Company Layer bootstrap delegates to that same installed producer after both installation
stages finish. During partial updates only read-only diagnosis is permitted. There is no
second bootstrap migration engine and no inferred local Company Layer source.

The coordinator maintains only `contract_migration` inside the existing
`.mxagile/migration/state.yaml`, validated by `contract-migration.schema.json`. Root DFC
status, canonicalization flags, history and unrelated bytes remain intact. A fresh nested-only
record does not start DFC migration. The record binds source/target contracts, commits,
plan hash, source fingerprint, planned/applied repairs and unresolved decision references.
States are `PLANNED`, `NEEDS_REVIEW`, `NEEDS_HUMAN`, `COMPLETE`, and `FAILED`.

Only `SAFE_DETERMINISTIC` repairs enter automatic apply, through the existing scoped
plan/apply/validation/rollback path. Agent candidates require the existing reviewed candidate
and approved plan path; business decisions require explicit canonical source edits. Neither
route invents missing successors, approvals, acceptance, Mission, Wave or lifecycle history.
Doctor/Builder rebuild derived compatibility from current sources after apply. An interrupted
plan can resume using recorded after-fingerprints; failures remain FAILED and concurrent
source edits are not overwritten. Equal-contract, unchanged-source COMPLETE retries are
idempotent. `COMPLETE` proves this contract reconciliation, not delivery or evidence acceptance.

`mockup_id` is upstream Design Contract identity; an explicitly declared `mockup_name`
can identify a distinct SPA bundle namespace. Current Pages bind `mockup_id` plus
`target_revision` against a compatible canonical ledger or archive manifest, without
requiring an absent manifest `mockup_name`. Unambiguous legacy name-only bindings remain
accepted; migration adds an observed canonical ID and preserves the legacy name. Mixed
metadata must agree with the declared ID/namespace; contradictions fail before persistence.
No bundle identity is invented from an ID, and binding does not prove ACTIVE_TARGET authority,
Page identity evidence or delivery acceptance.

### Projection and Version Rules

Schemas marked `x-mxagile-contract-version: 2` are Requirement, Test Contract, Evidence Manifest,
Page, and Task. Task v2 uses `inspect.type` + `inspect.target` and requires exactly one supported
target; `expect` is optional, with its semantic verification gap reported separately. Legacy
`inspect.<type>` forms remain read-only projectable and have a lossless, structured Doctor repair
when they contain exactly one supported type. Task records do not require an in-artifact schema
version. Test Contract records may use `schema_version: 1` or `2`; new producers write `2` and
v1 remains readable. Process State remains v1 with the finite historical Wave annotations
and pre-lifecycle `not_started` representation described above; root authority is not broadened.
Read-only projections return
deep copies, are idempotent, preserve source bytes, and never write project artifacts. A projection
is exposed as `LEGACY_VARIANT` / `SAFE_DETERMINISTIC` only when the projected whole artifact
validates. Conflicts fail closed. Physical migration is not required for these shapes; the
existing repair apply path does not rewrite these alias forms except for the explicitly
supported Task Inspect and Decision alias rules.

Evidence projection never changes `parity_result`, verification timestamps, capture IDs, capture
groups, provenance, or Requirement/Proof-Point links. `scenarios` is not treated as equivalent
merely because it is an array: the target `entries` schema and post-projection references must pass.

## Repair contract

### Explicit migration rules (current schema contract)

Rules live here and in `scripts/project_compatibility.py`, not in a second registry.

| Rule | Source / target | Preconditions and transform | Conflict / preserved semantics | Idempotence / validation |
| --- | --- | --- | --- | --- |
| migrated_from_checklist_v1 | Legacy checklist provenance / current task schema | One existing parseable exact W*-implementation-checklist.yaml; wave exists; declared wave agrees; append wave_id and assignment_provenance | Explicit contradictory wave or checklist declaration defers; task status, original provenance and all other bytes retained | Explicit wave prevents repeat; full task schema + Doctor after apply |
| TASK_INSPECT_TYPED_TARGET_V1 | Legacy `inspect.<type>` / typed Task Inspect | Exactly one of the six evidence-backed target keys; no mixed `type`/`target`; only the optional `expect` may accompany it. Preserve target scalar and existing expectation exactly while converting to `type` + `target`. | No target/type relabeling, prose conversion, unknown-field removal, or expectation invention. Missing expectation remains a separate decision. | Surgical YAML-node rewrite preserves surrounding bytes/comments; full Task schema and Doctor after apply |
| LEGACY_DECISION_ALIASES_V1 | Observed canonical Decision aliases / current Decision schema | Exact OPEN/DECIDED and ux aliases; DECIDED requires explicit date and confirmer. Surgical scalar/key rewrite only when the complete result validates | No inferred approval, no conflicting alias overwrite, no unknown-property removal. Comments, line endings and all unrelated bytes retained. Mixed aliases or flow-style YAML remain read-only if a surgical rewrite is unavailable | Fully normalized Decisions plan no second write; existing approved-plan apply and scoped Doctor/rollback checks remain mandatory |
| QUOTE_TEXT_SCALAR | Invalid plain YAML text scalar / same current artifact schema | Parser points to an allowed single-line text field containing colon; quote exact scalar | No comments, tags, anchors, lifecycle fields or ambiguous indentation; same text value | Valid YAML is unchanged; entire artifact schema + scoped revalidation |

Schema diagnostics are classified individually. Missing GWT id/given/when/then,
proof_points and other required content, unknown enums (including confirmed), missing Task inspect
targets, and unrecognized inspect fields require decisions, not invented content. A supported Task
inspect target with no `expect` is schema-valid but receives a blocking `EXPECTATION_MISSING` decision;
the describe output may establish target/existence evidence only and cannot be promoted to semantic
PASS. Extra fields
require bounded agent review; no automatic deletion is authorized absent a
documented lossless migration contract. A file can therefore have both
DECISION_REQUIRED and AGENT_REPAIRABLE diagnostics. Unsupported formats remain
separate from reviewable schema constraints.

No historical canonical page/source -> page_id/source_mockup mapping contract was
found in the framework schema history at this hardening baseline. No rename/drop
rule is authorized merely by similar names. Conflicting old/new values never
authorize automatic migration. Evidence references likewise require unique
canonical authority, not timeline inference.

Missing scratch checklist provenance can be AGENT_REPAIRABLE when schema-valid
canonical Evidence Manifests explicitly trace the task's Requirement/Spec to one
existing wave. This supplies bounded review authority, not an automatic assignment
rule. Multiple or missing candidate waves remain DECISION_REQUIRED.

DEC-NNN.md records are retained as historical read-only identities; their text is
not interpreted as current status, counted as confirmed, or forcibly migrated.
Unknown filenames/variants retain their original unsupported diagnostics.

- SAFE_DETERMINISTIC: schema-valid minimal quoting of a single-line text field
  whose colon is the parser error, or the exact provenance rule above.
- AGENT_REPAIRABLE: canonical authority is known but a semantic review is needed.
- DECISION_REQUIRED: contradictory or missing authority; never autonomously solved.
- UNSUPPORTED: no implemented transformation rule.

Scalar quoting applies only to documented text fields, not status, gates, IDs,
phase, active target, or evidence fields. Scalars involving comments, YAML tags,
anchors, aliases, flow syntax, or ambiguous indentation are not automatically
repaired. Quoting must preserve the exact text value and validate the whole file.
Comments and ordering elsewhere are retained; files are not reformatted.

Dry run produces exact file scope, before/after byte fingerprints, diagnostic IDs,
source/contract fingerprints, and a plan hash. Arbitrary text previews are redacted
to prevent secret leaks. This is not permission to log original values. Review
the local scoped artifacts without copying sensitive values into reports.
Apply recomputes the plan, rejects stale inputs, validates replacements, writes
each file atomically, reruns Doctor and Builder, and rejects new blocking findings
or unresolved targeted diagnostics. Existing unrelated problems can remain.
On failure, only written files are restored to their original bytes; concurrent
edits are never overwritten by rollback and require manual recovery.

No repository-wide git commands, resets, cleans, commits, or lifecycle promotions
are part of repair. Compatibility does not fulfill gates, accept requirements,
close findings, answer decisions, or verify evidence.

## BLOCKED-state host enforcement

Current Doctor, migration and update-transaction findings constrain normal
**Delivery** consumer writes, not only Mendix implementation. They do not prohibit an
independent current User assignment through the bounded Auxiliary operation below.
Normal tools gain no general write exception. Requirements, Specs and planning
Tasks are `DELIVERY_WRITE`, not disposable projections. Lifecycle, Evidence, Core
provenance, migration state and derived-output writes also require current-state
checks. Legitimate planning/evidence operations in a healthy project do not acquire
an unrelated `implementing` requirement. A helper filename, `--apply`, `-ResumeUpdate`
or self-declared read-only/ownership flag is not recovery authorization.

The transient verdict's `recovery_plan` orders unresolved update/migration recovery,
then current Doctor/required decisions, then Context Epoch re-sync. It includes
allowed/blocked recovery recommendations and exact available decision references;
these are not write permissions. Reviewed repairs retain the existing scoped approved
plan/hash/apply checks; safe automatic reconciliation requires the bounded Core path below.
Historical `last-update-result.json` is
handoff evidence only. Epoch staleness is evaluated against current Core provenance;
missing current provenance alongside historical update evidence is unobservable,
not CURRENT. A newer actual installation still invalidates an older Epoch.

Shell classification recognizes quoted chains, redirects, stdout-only bounded sed
scripts and mxcli help/syntax/version/lint. In-place/script-file/executable sed,
mxcli execution/fix operations, unknown shell execution and output writes are not
read-only. Read-only Doctor and model/capability inspection remain available.

The experimental adapter admits two exact, integrity-bound Core recovery calls while normal
writes remain blocked: the installed `project_compatibility.py migrate --apply-safe
--project-root <absolute root> --format json` (Python with optional `-B`), and the installed
`Write-MxAgileEpochCheckpoint.ps1` through `pwsh`/`powershell -NoProfile -File <absolute writer>
-ProjectRoot <absolute root> -PreserveEvidence`. Installed Python tools and the Writer must
match `core-provenance.json.recovery_tools`; contract identity must match current schemas.
Chains, redirections, alternate helpers, extra arguments and active update transactions are
not admitted. Epoch recovery additionally requires current migration COMPLETE, nonblocked
Doctor and canonical Mission/active Wave/phase. These calls are labelled controlled recovery
in audit events, never general delivery authorization. This is not a generic shell, cleanup,
agent-name or user-claimed ownership bypass, and is not live-host verification.

`HostBoundaryEvidence` is a trusted in-process boundary, not a persistent registry
or agent-supplied tool argument. Dispatcher READ requires a discovered inner
operation's **complete argument contract** to be attested. The stdin hook currently
has no verified Concord/execute_handler inner-operation provider: it fails closed.
Synthetic tests establish the boundary, not observed consumer operation names.

A schema-valid existing bounded handoff may use `capability: read_only_diagnostic`
and `output_contract: diagnostic-findings/1`. It must bind the parent run/project,
name a bounded safe scope and current source fingerprints, declare actual read tools,
no write classes/destinations/commit, and forbid ALL_WRITES, ACCEPTANCE and
DELIVERY_AUTHORIZATION. The host must attest enforced tool/path restrictions and
run correlation out of band. Results are diagnostic findings, never delivery or
acceptance evidence. The current stdin hook cannot attest specialized children or
create their handoffs during BLOCKED state; this integration remains unavailable.
Existing built-in read-only child behavior is retained, not extended by more names.

No generic rm/TaskStop exception is introduced. Cleanup needs registered current-run
ownership and exact resource identity; flags in tool input are not such evidence.
Unknown/stale/foreign resources stay blocked. The existing test-harness ownership
manifest is not automatically authority for arbitrary host tasks/processes.

## Framework self-update recovery and legacy bootstrap

BLOCKED Delivery must not prevent a verified Core self-update from installing its own
recovery fixes. The installed `framework_update_recovery.py` is the dedicated operation;
installation still delegates exclusively to canonical `scripts/install-core.ps1`, including
its existing update transaction, Projection Ownership Preflight, safe migration and Doctor.
This is Core-only synchronization: installed Company Layers and product identity are
preserved, never implicitly updated or replaced from another source.

The adapter recognizes `UPDATE_DISCOVERY` and `UPDATE_RECOVERY`, not a blanket bootstrap
filename exception. It verifies the exact installed tool/root, installed recovery-tool
hashes, existing source authority, explicit ref and pinned commit. Only the recorded Git
source or the recorded distribution canonical URL is eligible; source changes need a
separate explicit source-adoption contract and are not implemented here. HTTPS and explicit
existing local Git sources are supported; no implicit Local/Company Layer fallback exists.
Raw `git ls-remote [--refs|--heads] <configured source> <explicit ref>` is allowed only as
structured update discovery. Git publication and arbitrary Git/shell/PowerShell operations
receive no extra authority. Chains, redirects, other scripts and extra selectors deny.

Canonical operation syntax (Python with optional `-B`, absolute installed tool/root):

- `check --project-root <root> --source <existing source> --ref <explicit ref>`
- `preflight --project-root <root> --source <source> --ref <ref> --commit <resolved SHA>`
- `apply` or `resume` with the same selectors plus `--plan-hash <approved SHA-256>
  --human-reference <USER-...> --run-id <RUN-...> --human-confirmed`

Discovery/preflight never modify the Consumer. A clean Git checkout is acquired outside
the project, pinned to the resolved ref/commit; tracked regular-file payload hashes,
current Core/transaction/canonical-source fingerprints and the shared projection plan bind
approval. Git hooks/global configuration are disabled for acquisition, and no user-defined
shell code or additional installer arguments are accepted. Apply recomputes the approved
plan before writes. True Foreign/Unknown conflicts block before Core provenance,
projection manifest or contract migration changes. Partial transactions permit only the
same source/ref/commit Resume and retain ordinary Delivery blocks. Update success is not
Migration completion, Acceptance, current Context or publication authority.

**Already installed legacy Guards:** the immutable older grammar cannot recognize this
new command or safely download/replace its own code under agent authorization. Do not
exploit an allowed Migration/Epoch command, rename the updater, disable hooks, edit
settings/enforcement, start a hidden process or grant permanent bypass permissions.
The one-time legacy route is an explicitly authorized Maintainer/operator terminal call
of the verified new distribution's canonical `framework_update_recovery.py`: check,
read-only preflight, then exactly the approved apply. The blocked agent remains blocked;
this is an overt Human operator boundary, not a simulated old-Guard ALLOW. Audit records
bind the operation to root/source/ref/commit/plan/Human/run, while old Guard/registration
bytes remain unchanged until the canonical installer replaces its owned payload.

The one-time operator authority leaves no bypass configuration or reusable general grant
and is revocable by stopping before apply. Retain the previous Core identity/acquired
verified distribution and existing update recovery provenance. Physical update rollback
is only available where the existing canonical rollback/recovery contract reports it;
this mechanism does not invent or claim whole-project rollback. Do not roll back or delete
consumer Requirements, migration history, Company Layer state or foreign projections.

**Mandatory session boundary:** before Core apply, the existing ignored run store receives
`framework-update-recovery.json` with the exact update/run identity and a restart barrier.
New Guard, Human Resolve and canonical re-sync independently enforce
`FRAMEWORK_SESSION_RESTART_REQUIRED`. Updating files/registration is not evidence that an
in-process host has reloaded them. Stop the old agent session and actually restart the host
session; no automatic Runtime Reload is assumed. A fresh session first calls the installed
`restart-status --project-root <absolute-root>` read-only. It discovers the persistent Update
ID and pending stages; no User-supplied framework IDs are needed. Ask only a simple genuine
confirmation of the actual host restart, then invoke `acknowledge-restart --project-root
<absolute-root> --human-confirmed`. The helper generates new Run/audit IDs and preserves the
persistent Update ID; legacy explicit selectors remain supported. A random Run ID or a new
Python process is not restart evidence. The installed Core, tool hashes, contract and update
identity must match and no partial transaction may remain. Human confirmation follows the
existing evidence convention, not cryptographic host attestation; never invent it.

Acknowledgement is idempotent and clears only the operational restart barrier. It overrides
historical restart flags in the installer handoff for that same update. Explicitly read the
returned contract paths and active recovery agents/skills, then call `recover-session
--project-root <absolute-root> --contracts-reloaded`. Contract-read evidence is DECLARED,
not a claim that Python reloaded host instructions. The helper executes fresh Doctor and
the existing preserve-evidence Epoch/Lifecycle Re-Sync, or reports remaining Migration/Human
Resolve/Doctor/canonical-scope blockers without another restart request. READY means recovery
completed, never a Wave transition or Delivery/Gate authorization.

The persistent `restart_progress` records restart_required, restart_observed,
restart_acknowledged, contracts_reloaded, doctor_completed and resync_completed. The first
flag is historical; operational `restart_required` becomes false at acknowledgement. A
second fresh session continues unfinished stages or normal Re-Sync without re-acknowledging.
A new verified update transaction gets a new Update ID and requires its own real restart.
An acknowledged ID becoming restart-required again is `RESTART_RECOVERY_LOOP`, a Framework
finding with inspection/reconciliation recovery, not another restart-only instruction.

**Successful follow-up update supersession:** the current successful installer receipt is
matched by Update ID, Core commit and installed_at, including `restart_required: false`.
An older open record must not remain current authority when a newer verified update only
needs Re-Sync. `restart-status` derives that current identity read-only. The installed bounded
`synchronize-update --project-root <absolute-root>` persists the effective record and embeds
the older snapshot in `history` with disposition SUPERSEDED, superseded_by and superseded_at.
`recover-session` performs this reconciliation automatically before validating current tools
and proceeding; no manual IDs or Human approval for history reconciliation are required.
There is one operational store, not a parallel update authority. Repeating reconciliation of
the same receipt/commit is a no-op. A still-open/partial update transaction cannot supersede
or complete prior recovery. History does not claim that the older recovery succeeded.

A resync-only update has `restart_requirement: NOT_REQUIRED`; its restart-observed and
restart-acknowledged stages remain false, not fabricated consent. It still needs explicit
contract reads, fresh Doctor and canonical Re-Sync; recovery readiness is never inferred
from successful installation, migration completion or shell availability alone.

## Bounded Auxiliary User interruption

BLOCKED Delivery is not a globally blocked agent. The existing adapter distinguishes
Delivery/Product (`DELIVERY_WRITE`/`IMPLEMENTATION_WRITE`), Lifecycle, bound Recovery,
`AUXILIARY_WRITE`, diagnostic `EVIDENCE_WRITE`, `FRAMEWORK_RUNTIME_WRITE` and Publication.
Only the installed, integrity-bound `project_compatibility.py auxiliary` operation can
obtain Auxiliary authority during BLOCKED state. Normal Edit, Write, shell, child and
model tools retain their existing gates; a User instruction is not a generic bypass.

The current User request is a closed JSON object with `request_reference` (`USER-...`),
`request_summary`, `target_path`, `artifact_role`, `scope_relation: independent_noncanonical`,
`mutation: create|replace`, `before_fingerprint` (`ABSENT` for create, otherwise SHA-256),
and exact UTF-8 `content`. Encode JSON as URL-safe base64 in `--auxiliary-request`.
This encoding is transport, not secrecy or authentication. Agent-invented Human approval
is forbidden. The host/caller must ground the reference and confirmation in the actual
current User assignment and its reviewed noncanonical artifact function.

Read-only proposal:
`auxiliary --dry-run --project-root <absolute root> --format json --auxiliary-request <encoded request>`.
Apply exactly the approved proposal:
`auxiliary --apply --project-root <absolute root> --format json --auxiliary-request <encoded request>
--plan-hash <approved SHA-256> --human-reference <same USER reference> --run-id <RUN-...> --human-confirmed`.
The plan binds the whole assignment, role, path, mutation, before/after content and current
canonical Delivery/Context/Git fingerprint. It is not a persistent new Mission or Decision
registry. Chains, redirects, extra flags, altered content/path/role, stale inputs, missing
confirmation and another User reference deny. Preflight and Apply use the same validator.

Implemented recipes are noncanonical plain-text documentation, retrospective/support
notes and diagnostic findings (`.md`, `.txt`, `.rst`); arbitrary executable/code recipes
are not implemented. The role is part of explicit approval, not inferred solely from a
folder. Known canonical/protected paths, contract artifact names, framework-contract
documents and documents referenced by canonical inputs remain protected even under docs/.
Product code, Requirements, lifecycle, migration, model and publication authority cannot
be claimed through a documentation role. Symlinks/reparse points and unsafe paths deny.
Portable exact paths are required: Windows trailing-dot/space aliases, short-name (`~`)
aliases, device names and invalid/control characters cannot evade protected scope.
Diagnostic runtime destinations such as `.concord/scratch/.../REALITY-FINDING.md` require
`artifact_role: diagnostic_findings` and produce diagnostic EVIDENCE, never Acceptance PASS.

Before atomic replacement of the one target, the canonical operation records a minimal
operational interruption watermark in `.mxagile/state/runs/auxiliary-interruption.json` and an
existing `run_interrupted` audit event. These runtime writes record only assignment/run,
scope/hash and time; they cannot promote or complete Mission, Wave or Delivery and confer
no write grant. Required target parent directories may be created. Failed replacement
leaves original target bytes and the resume barrier intact. No other user artifact is written.
The watermark survives Core sync and audit retention; it is not a second Lifecycle truth.
Unknown/corrupt runtime metadata fails closed rather than being overwritten.

Auxiliary completion never resumes or completes the interrupted Delivery. The existing
Guard derives `AUXILIARY_INTERRUPTION_REQUIRES_RESYNC` until a newer canonical Context
checkpoint exists. Current migration, Doctor and Lifecycle prerequisites still constrain
that re-sync; Auxiliary cannot clear historical blocking decisions. Existing canonical
re-sync clears only the interruption barrier, not unrelated Delivery blocks.

`resync-preflight` is recovery readiness, **never** normal-write readiness. It
returns `delivery_resume_allowed: false`, concrete `reason_codes` and
`resume_reason_codes`, `primary_recovery` and `next_action`. When the interruption
is current, include `AUXILIARY_INTERRUPTION_REQUIRES_RESYNC` even if the recovery
state is `READY_FOR_RESYNC`; the primary recovery is `resync` and the next action
is a canonical checkpoint followed by a fresh Delivery preflight. Unrelated
reconciliation blockers take precedence. This adds observability only; it does
not change Dry Run, plan hash, human confirmation, APPLIED or diagnostic-only
Evidence semantics.

## Bounded agent repair

Input is the structured diagnosis plus only its affected canonical artifacts and
their named authorities. Do not start a new free-form repository-wide discovery.
Agent review must establish the intended meaning and approval under the existing
mission/autonomy contract. The system check never authorizes or applies repair.

To submit reviewed candidates under a blocked Doctor, use the diagnostic `repair --stage`
request described above and then `repair --dry-run --candidate-dir <returned-dir>`.
An already supplied external candidate directory remains readable but grants no staging-write
permission. Apply must repeat the exact candidate directory and reviewed plan hash. Candidates must parse,
validate against their schema, and preserve protected status/gate/identity values;
invalid-source semantic reconstruction and all unsupported cases remain deferred.
The post-check must remove targeted diagnostics without introducing blockers.
This mechanical check is not a substitute for agent review of business meaning.

## Safety and reality test

Only canonical status sources are inspected. Never read or log `.env.mendix`,
credentials, tokens, or arbitrary machine state. Reject path traversal and symlink
components. Diagnostic source links return redacted metadata, never raw invalid
source contents. Diagnostic data is rendered as text, not HTML.

Example Project is reality evidence only in the framework mission. After framework
validation, commit and update, a separate authorized reality test runs Doctor,
reviews the exact plan, applies permitted repairs, reruns validation, and checks
Board coverage against actual project artifacts. No claim of repaired Example Project
is permitted before that separate evidence exists.