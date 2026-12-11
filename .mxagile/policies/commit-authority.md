# Commit Authority Policy

Governs autonomous local checkpoints by the responsible MAIN agent and separately
approved publication. Applies to all agents on all platforms; SUBAGENT and UNKNOWN
cannot commit or push.

This policy supplements but does not replace `policies/safety-rules.md`.
All universal safety rules apply at all times.

## Technical Execution Identity

Local commit authority and final Mendix commit-metadata ownership belong exclusively to
an attested **MAIN** execution. A **SUBAGENT** may implement/test within its handoff but
must hand back changes: commit, push and final `mx_metadata` completion are denied.
Working in the parent's working tree does not transfer the parent's authority. After
handback, Main resumes integration with its own independently attested execution identity;
a handback receipt never upgrades the Child's role.

Commit-critical checks require a trusted runtime/host adapter to attest an explicit role,
runtime and execution identity, and the exact project/run/session/tool-call/argument binding.
Child evidence additionally binds its parent session and delegation. Technical `agent_type`
may supplement this evidence but never determines the role. Display names, agent names,
prompt text, model names, environment-only role flags and serialized tool-input declarations
are not identity authority.

Absent, malformed, stale or unattestable evidence yields `execution_identity = UNKNOWN`.
UNKNOWN never inherits MAIN rights, including after human commit approval. Commit, final
commit-metadata completion and push fail closed; ordinary read/implementation/test operations
remain subject to their existing guards. No implicit Compatibility fallback grants Main.
The standalone stdin hook currently has no trusted identity provider. Final commit-metadata
completion and push remain blocked until a supported host bridge is available. A **plain local
`git commit`** (no global options, no chaining, no `--no-verify`/`-n`) issued by the main session
is returned to the host as `ask` (`COMMIT_REQUIRES_HOST_CONFIRMATION`): the host permission
dialog is answered by the human, never by the model, and is the witness for that one commit.
This does not make UNKNOWN into MAIN. All other gates (scope, staging, mission authorization)
still apply before the dialog. A call that carries self-declared identity fields, a subagent
marker or a supplied but failing attestation stays denied.

Attested Main is only a **local commit candidate**, not a scope/gate/lifecycle bypass.
Existing deterministic staging, secrets, repository controls and mission authorization still
apply. Push always has separate authority. A normal Main commit must use the bound lifecycle:
commit → capture explicit SHA → attest expected HEAD transition → automatically reconcile
Epoch → canonical mxcli metadata for that SHA → semantic validation → audit → next write.
Native identity acceptance must remain `BLOCKED_NOT_OBSERVABLE` until directly observed;
passing synthetic tests cannot promote it to PASS.

### Supported native autonomous checkpoints

Default: the host-attested responsible **MAIN** agent commits its exact declared work
scope without a human confirmation per local checkpoint. Its selected path list is the
desired commit scope, not additional project, protected-path, secret or hook authority.
The normal `MAIN_COMMIT` proposal binds project/worktree, branch, HEAD, run, exact paths,
raw postimage hashes, index/state and message. A trusted independent scope issuer, when
configured, takes precedence; an issuer denial or scope mismatch never falls back to
self-declared scope. SUBAGENT and UNKNOWN remain DENY.

Use `mxagile_native_commit`: `prepare` with exact declared paths → `execute`.
The existing execution path materializes the typed MAIN grant and consumes its one-shot
lease automatically; no artificial human authorization round is required. Explicit
`authorize` and `preflight` remain compatible but are not required for the default.
Before and after scope issuance, the same active host tool call must remain freshly
attested (at most 60 seconds old), with unchanged session/start events and arguments.
The proposal hash, repository, HEAD, index, raw bytes, configuration, Epoch and expiry
remain validated by the existing transaction. Only declared paths are staged/committed;
foreign dirty, partially staged and untracked work must remain excluded and preserved.
Never bypass a hook, include unknown staging, disable secrets checks, or infer push rights.

This default approves only normal `MAIN_COMMIT`, not metadata repair, Wave finalization,
framework recovery or push. Those special-operation scope contracts remain unchanged.
The built-in human dialog and its wait/timeout mechanisms are removed. Projects with an
explicit mandatory pre-commit review rule must use their trusted project-specific scope
issuer; that rule is not inferred from arbitrary model arguments or silently bypassed.

`NATIVE_MAIN_SUBAGENT_IDENTITY_NOT_OBSERVABLE` describes unavailable identity evidence.
`NATIVE_SUBAGENT_MODEL_UNAVAILABLE` describes a separate harness/model-routing failure
(such as `No supported model available`), not a disproven role contract. Do not repair it by
changing global model settings. Requested profile and actual spawned model must be observed
separately before declaring HIGH/Opus or MID/Sonnet routing accepted.

## Canonical Commit Finalization

`MAIN_WAVE_FINALIZATION` closes an already verified, commit-backed Wave. It composes
with the existing Main product-commit/Epoch/mxcli route, without replacing approval,
execution identity or Checkpoint B recovery. It requires a separate exact lifecycle-only
commit approval. No Child, UNKNOWN, generic model write or serialized
`commit_finalization: true` flag confers closure authority. No push, new Wave activation,
model mutation, history rewrite or consumer-WIP adoption is included.

A metadata-only final task may explicitly declare
`completion_boundary: COMMIT_METADATA_COMPLETE`. A canonical Task must have `type: other`;
a legacy checklist item may omit type. Never infer this from prose or use it to disguise
unfinished implementation. Only these pending/in-progress tasks may remain open when
implementation enters verifying; failed, blocked and ordinary unfinished tasks still block.

### Closure ordering

1. Finish the authorized product commit through the existing canonical route: captured
   SHA, Epoch, native Notes, verification and consumed lease. Keep the Wave verifying and
   commit-dependent tasks nonterminal; never roll back to implementing for permission.
2. Prepare a schema-valid lifecycle target from passed, fingerprinted exit gates. Reject
   pre-existing WIP and non-regular targets. Approve its exact paths, preimages and hashes.
3. Create the closure commit using native Git and normal hooks on an owned private
   detached HEAD and private index. Objects are shared, but no product branch or worktree
   is created and public HEAD does not advance.
4. Write a bound prospective Epoch for the closure SHA. Produce and verify canonical
   `mx_metadata` for every bound product SHA and the closure SHA; no implicit HEAD,
   agent-generated version/format, alternate Notes ref or force fallback.
5. Prepare the final done Epoch against the unchanged public HEAD and approved target,
   preserving evidence. This is a write-ahead projection, not public Wave completion.
6. Revalidate Notes, Epoch witness, identity, user bytes and index. Publish the branch
   by compare-and-swap, then exact lifecycle files/index. Consume the closure lease and
   record completion only after the repository is clean and HEAD == Epoch.

Until publication, working files and the public Git tree remain verifying. A private
commit object is not operational Done. Epoch may temporarily reference the future closure
SHA, while the pending bound receipt blocks delivery writes, publication and next-Wave
activation. Git, files and Epoch are not one atomic filesystem transaction: their declared
ordering and persistent witnesses support partial publication without a false phase rollback.

Mission-derived completion applies only after all declared scoped Waves are done. Additional
required criteria must already be explicitly complete. Closure does not invent criterion
success, close other scoped Waves or move canonical tracked lifecycle into runtime-only state.

### Recovery and native boundary

Use installed `control-plane/commit_finalization.py` through a trusted host bridge:
`prepare`, `execute`, `resume` and read-only `status`. Mutating SDK calls require bound
HostBoundaryEvidence. Standalone CLI cannot manufacture MAIN rights; it only reports an
already host-controlled prepared/completed result. Unavailable native identity remains
BLOCKED_NOT_OBSERVABLE; synthetic identity/Notes fixtures cannot establish native acceptance.

- Product commit before poststate/Epoch receipt: `resume-product` verifies original Main
  lease, exact parent/message/scope/tree, owning reflog and preserved bytes, then resumes
  canonical postflight. Native exit lost to process death remains explicitly unobserved;
  successful operation proof is separate from that observation.
- Failed product commit without HEAD advancement: `abort-product` preserves staged/product
  bytes and failed evidence, terminates the lease, and requires a fresh commit approval.
- Expired or abandoned preparation before lease execution: Main `cancel` revokes only
  the unused preparation, without changing project bytes. A new preparation requires
  fresh approval; an already executing closure is resumed, not cancelled.
- Private closure commit before receipt: attest private HEAD/tree/reflog and reuse the object.
- Epoch replaced before stage save: reuse its exact write-ahead hash witness.
- Note write/verification incomplete: inspect bound SHAs, write via the canonical producer
  and verify again. Lifecycle remains pre-finalization; do not grant generic model rights.
- Partial publication: accept only approved old/new bytes and owned branch CAS; resume
  remaining files/index. Never overwrite unrelated edits or delete a foreign Git lock.
  An owned hardlinked index-lock token supports process restart.
- Lease consumed before completion receipt: verify the exact result and save completion
  without consuming again. Completed replay checks current Notes/Epoch, not just history.
- Metadata degraded after completion: `repair-metadata` requires a new typed Main scope
  approval, bound to the terminal closure and exact historical SHAs. It preserves HEAD,
  Epoch, user files/staging and the original consumed completion lease.

Receipts distinguish interrupted/resumable, failed/resumable, bounded recovery and
human-required drift. Unreadable native Notes, changed HEAD/configuration, foreign locks,
evidence drift and user edits fail closed. Manual receipt edits are not supported recovery.
Unknown ownership requires an explicit decision, not cleanup or a fabricated PASS.

The optional task boundary adds no mandatory migration and no new public Wave phase.
Already-done dirty lifecycle files are not auto-adoptable by `prepare`. Core update must
preserve consumer bytes and ownership. CAP's W24 checklist/process/Mission changes remain
historical evidence pending separately approved normalization; no CAP migration is implicit.

### Repairing post-completion mx_metadata degradation

Fetch may degrade canonical Notes after a commit has completed. `resume` must not report
`ALREADY_COMPLETED` solely from the old receipt when current metadata is incomplete.
The auxiliary `MAIN_COMMIT_METADATA_REPAIR` operation requires a **new** typed MAIN scope
approval through the existing commit-authorization mechanism. The original consumed commit
lease remains unchanged. Repair binds that source proposal, lease, terminal original SHA
result, mission, wave, phase and current HEAD, not a caller-supplied arbitrary commit list.

Only canonical mxcli Notes for those explicit SHAs on `refs/notes/mx_metadata` are allowed.
No commit, staging, HEAD/Epoch change, product writes or arbitrary Notes refs. Current local
MPR changes and product staging are independently preserved for each attempt; the native
producer derives ModelerVersion/MPRFormat from the specified historical commit, not a later
live model. No agent version/format/`--force` fallback. Separate metadata-recovery history
and audit identify `BOUNDED_METADATA_REPAIR`; original commit evidence is not replaced.
An interrupted repair may resume its own new lease. Attested MAIN identity alone is not
scope approval, and prior tool success is never a grant.

Native producer tests prove historical-SHA metadata generation only; they cannot satisfy
native MAIN/Subagent host-identity acceptance. Unreadable existing non-placeholder Notes
that the canonical producer refuses to replace require explicit unresolved ownership
reconciliation, not a fabricated PASS or automatic force overwrite.

## Three Operation Types

### LOCAL_CHECKPOINT_COMMIT
- Creates a new commit in the local working tree only
- Records a coherent intermediate repository state
- Reversible through normal subsequent commits or `git revert`
- No effect on remote repositories
- Permitted under bounded autonomous delegation when all preconditions pass

A local checkpoint commit is a repository-history operation, not a delivery or verification
claim. It may be created while verification or runtime evidence is pending if the checkpoint
preconditions below pass. The report must identify the pending evidence; the commit must not be
described as completion-ready, acceptance-ready, or parity-verified on that basis.

### PUSH
- Transmits local commits to a remote repository
- Changes shared/remote repository state
- Cannot be recalled once accepted by the remote
- **ALWAYS requires explicit user authorization** — never inferred from commit authority

### Bound explicit MAIN publication

MAIN may execute the push itself after explicit user permission; the user need not run
Git manually. Work/commit authority never implies publication authority. Without a genuine
user witness, MAIN is DENY; SUBAGENT and UNKNOWN are always DENY. Before permission,
report repository, branch, named remote and effective push URL, target ref, local HEAD,
remote HEAD, exact commit/path range, tests/status, open risks and secret/privacy findings.
A change of repository, branch, remote, target, local/remote HEAD or published scope makes
the old permission unusable. Recheck immediately before execution; no unnecessary second
human confirmation when the same concrete permission remains valid.

The existing `HostBoundaryEvidence.authorize_push` supplies a typed `HostApproval` only
for observed explicit user consent to a prepared `MAIN_PUSH` proposal. The existing
bounded-authorization store, locked grant and one-shot consume are reused, not a new engine.
The host must also attest the actual pending Git execution namespace through
`attest_push_execution_context`; tool JSON or an assumed shell CWD is not that evidence.
The allowed command selects the exact absolute project with `git -C`, names an immutable
HEAD object and a single `refs/heads/` target. Git namespace overrides are denied; inherited
Git configuration overrides must match the actual host-attested execution environment,
including config key/value entries, and the prepared configuration fingerprint. Implicit
follow-tags, recursive submodule pushes, mirror mode and nonempty push options are denied.
No wrapper, extra command, hidden `-c`, `--no-verify`, delete/all-ref or unbound force flag
may widen the scope. A force update needs separate force=True user permission and an exact
`--force-with-lease=target:remote_HEAD`; ordinary permission cannot authorize it.

Permission is consumed once when the exact MAIN tool call is admitted. This receipt is
not proof of completed remote publication. The normal Git execution still runs its hooks
and handles server-side ref races/non-fast-forward rejection; failed execution never
silently reuses a consumed permission. Missing host identity/context/consent is DENY,
including in a standalone hook. No push is performed by the commit transport or by the
permission module itself.

### DESTRUCTIVE_HISTORY_OPERATION
- `git reset --hard`
- `git rebase` of shared history
- `git commit --amend` of published commits
- `git push --force` / `git push --force-with-lease`
- `git clean -f`
- Any history rewriting that removes or replaces existing commits
- **ALWAYS prohibited** unless explicitly requested by the user in the same turn

Push authority is never implied by commit authority.
Destructive operation authority is never implied by commit or push authority.

## Controlled Recovery Exception

CONTROLLED_RECOVERY follows `policies/safety-rules.md`, not normal checkpoint
authority. An explicit current request to abort a proven failed merge or rebuild
a proven damaged empty index authorizes that bounded recovery after preflight;
do not refuse it solely because normal Git writes are restricted. Generic
workflow defaults must not make legitimate recovery impossible. Mandatory
repository/compliance controls remain in force; unresolved conflicts require a
specific escalation, not an invented permission.

A HEAD-introduced tracked-runtime collision uses the explicitly authorized fixed
`repair-runtime` prerequisite capability in `policies/lifecycle-resync.md`. It requires
attested MAIN identity plus typed host Human approval; an autonomous product mission
alone does not authorize untracking runtime. Its exact administrative index deletions
are attested separately from product scope and carried into a later independently
approved MAIN commit without staging local runtime bytes. Recovery preserves the merge
HEAD, original failed receipt, preimages and explicit bounded-resolution evidence.

Recovery grants no commit, push, destructive reset or history-rewrite authority.
Unrelated changes must be preserved. A failed unlink, lock or partial abort never
authorizes deleting files, killing unknown processes or reset --hard. After the
post-check, RECOVERY_SUCCESS still requires lifecycle/project re-sync before
resuming. All ordinary commit preconditions continue to apply afterwards.

---

## Authority Levels

### INTERACTIVE_COMMIT_APPROVAL

**Use when:**
- No authorized implementation mission or bounded declared work scope exists
- The repository or project rules explicitly require human review before commit
- The proposed commit includes changes outside the authorized scope
- The staged diff cannot be confidently bounded to the current mission
- Risk cannot be deterministically assessed

**Behavior:**
1. Prepare the commit message and staged diff description
2. Present as a commit proposal to the developer
3. Continue unrelated safe read/analysis/preparation work while awaiting confirmation
4. Stop only mutations that depend on the uncommitted checkpoint

### AUTONOMOUS_CHECKPOINT_COMMITS

**Use when ALL of the following hold:**
- The responsible MAIN has a valid authorized project mission and exact declared work scope
- Local checkpoints preserve all project, safety, hook and custody controls; a separate
  per-commit human confirmation is not required for normal MAIN implementation work
- The repository is on an appropriate working branch
- The staged diff is bounded to the authorized mission scope
- No unrelated user changes are included
- All required preconditions in this policy pass
- No push follows
- No destructive history operation is performed

**Behavior:**
1. Validate all preconditions (see Autonomous Commit Preconditions below)
2. Create the local checkpoint commit
3. Record the commit hash in the mission state
4. Continue to the next deterministic action without waiting for confirmation
5. Include all commit hashes in the final mission report
6. Do NOT produce a final mission report merely because a commit was created

### COMMIT_BLOCKED

**Use when ANY of the following hold:**
- Staged content contains unrelated or unknown changes that cannot be excluded
- Required validation for the current checkpoint fails without explicit WIP baseline classification
- Branch protection or repository policy prohibits local commits
- Secrets or sensitive data are detected in staged content
- Commit signing or another mandatory repository control cannot be satisfied
- Repository state is internally inconsistent (e.g., unresolved merge conflict markers)
- A higher-priority safety/compliance/repository rule explicitly prohibits the commit

**Behavior:**
1. Do NOT create the commit
2. Report the specific blocker clearly
3. Continue safe unblocked work where possible
4. Do not bundle the blocked changes with unrelated safe changes

---

## Precedence Rules

The following sources are ordered from highest to lowest priority:

1. **Mandatory repository controls** — branch protection, signing enforcement,
   compliance/legal requirements. These cannot be overridden by any user delegation.

2. **Organizational security rules** — `policies/safety-rules.md` destructive-operation
   and secrets prohibitions. These cannot be overridden.

3. **Project AGENT.md / CLAUDE.md / AGENTS.md commit instructions** — project-specific
   confirmation requirements. These apply by default.

4. **Explicit current user mission delegation** — when the user explicitly authorizes
   autonomous local checkpoint commits for the active mission, this overrides
   project-level default "confirm before commit" instructions, subject to rules 1–2.

5. **Agent defaults** — AUTONOMOUS_CHECKPOINT_COMMITS for an attested responsible MAIN
   with valid project scope and passed safety checks. SUBAGENT and UNKNOWN remain DENY;
   orchestration instructions cannot substitute for missing host identity.

**Key principle:** A project instruction may require confirmation by default.
An explicit current user mission may authorize bounded local checkpoint commits
unless a higher-priority security, compliance, or repository rule prohibits them.

The agent MUST NOT ignore explicit autonomous checkpoint authority merely because
a generic project template contains a "confirm before commit" instruction.

However, user delegation CANNOT override:
- Mandatory branch protection
- Secret/credential protection
- Signing enforcement
- Destructive-operation restrictions

---

## User Prompt Interpretation

The following phrases count as bounded autonomous checkpoint authority when no higher
rule prohibits it:

- "work autonomously"
- "use cohesive commits" / "use checkpoints"
- "do not stop for deterministic steps"
- "continue until scope is complete"
- "no need for confirmation before commits"
- "do not push"
- "autonomous mission" / "autonomous execution" / "autonomous delivery"

The framework does NOT require one exact magic sentence. Context and intent matter.

The following do NOT imply commit authority:
- "take a look"
- "investigate"
- "analyze"
- "check" / "review"
- Any request that does not explicitly delegate execution authority

---

## Autonomous Commit Preconditions

Before every autonomous checkpoint commit, all of the following must be verified:

0. **Git index integrity** - run the read-only index guard from safety-rules.md
   before staging and again before commit. GIT_INDEX_INTEGRITY_FAILURE, locks or
   unavailable verification block staging, commit and dependent mutations. Never
   recover the index or remove a lock merely to satisfy this precondition.

0a. **Mendix model merge evidence** — a commit that completes a Mendix model merge requires a `PASS` post-merge integrity gate
   (`python .mxagile/tools/mendix_merge_preflight.py postcheck`, see policies/mendix-integration.md). `INCOMPLETE` or `FAIL` blocks the commit.

1. **Branch identified** — current branch name is known and is a working branch
2. **Working tree classified** — `git status` has been read; all changes are
   identified as belonging to the authorized mission scope
3. **Authorized scope confirmed** — staged changes correspond to a coherent
   completed phase of the current mission
4. **Unrelated user changes excluded** — any changes outside the authorized scope
   are unstaged and preserved; they must not be committed
5. **Generated/runtime/cache files excluded** — build outputs, compiled binaries,
   `.concord/scratch/` state, and other non-repository artifacts are not staged
6. **Secrets scan passes** — no credentials, tokens, passwords, PATs, or API keys
   in staged content; `.env.mendix`, `.mcp.json`, and similar files are not staged
7. **Required validation passes** — model/build/lint/tests required for this
   checkpoint have passed, or known failures are explicitly baseline-classified
   with a documented rationale
8. **Staged diff reviewed** — the agent has read the full staged diff and confirms
   it matches the intended checkpoint state
9. **Commit message accurate** — the message describes the completed work; it does
   not reference future plans, callers, or ephemeral task identifiers
10. **Lifecycle state consistent** — internal process-state is coherent with the
    claimed checkpoint; no open gates that this commit falsely implies are closed
11. **No push follows** — confirmed that no `git push` command will follow this commit

If any precondition fails:
- Do not include the failing changes in the commit
- Continue unrelated safe work where possible
- Report the specific precondition failure

---

## Commit Granularity

Checkpoint commits must be coherent and independently resumable.

**Suitable granularity:**
- Core update / reconciliation complete
- Lifecycle / architecture / Wave planning cluster
- One coherent implementation cluster
- One parity-repair cluster
- Verification and evidence cluster
- Final acceptance state

**Avoid:**
- One commit per trivial file change
- One giant commit mixing unrelated lifecycle phases
- Committing knowingly inconsistent partial transitions
- Ending an autonomous mission with all changes staged but uncommitted
  without a documented blocker

An interrupted autonomous session must leave either:
- A clean committed checkpoint at the last coherent boundary, OR
- Explicitly classified uncommitted work with machine-readable resume status
  in `process-state.yaml`

Staged-only state (changes staged but not committed) is NOT a valid terminal
state for an unattended autonomous mission without a documented blocker.

---

## Continue After Commit

A successful local checkpoint commit is NOT a user-interaction gate.

After committing, the agent MUST:
1. Record the commit hash
2. Perform a lifecycle re-sync if required by the mission state
3. Identify the next deterministic action
4. Continue the mission without waiting for user confirmation

The agent MUST NOT produce a final mission report merely because a commit was created.
Stop only when the mission's genuine stop conditions are reached.

The agent MUST run the Terminal-State Guard (`policies/mission-completion.md`) before
producing any final mission report. A commit hash, a wave report, or an
implementation report does NOT satisfy the guard. Only `MISSION_COMPLETE` from the
Terminal-State Guard permits an unqualified terminal report.

---

## Report Semantics (Non-Terminal)

Creating any of the following does NOT establish mission completion or justify stopping:

- An implementation report / wave delivery notes
- A file with "delivery-report" in its name
- A wave report in `planning/wave-reports/`
- An acceptance campaign result file
- A verification evidence manifest

These are lifecycle artifacts. They record evidence. They do NOT advance
`planning/lifecycle/process-state.yaml` to `phase: done` by themselves.

Lifecycle state remains authoritative. `planning/mission/mission-state.yaml`
(when present) is the mission-level completion register.

See `policies/mission-completion.md § Reporting Semantics` for the full table.

---

## Project Instruction Generation

Project instruction templates (AGENT.md, CLAUDE.md, AGENTS.md, copilot-instructions.md)
MUST NOT contain an unconditional "ask before every git commit" rule that does not
acknowledge autonomous mission delegation.

Generated project instructions MUST use conditional wording such as:

```
## Git Commit Authority

Default: an attested responsible MAIN commits exact declared, validated project work
as local checkpoints without a human confirmation per commit. SUBAGENT and UNKNOWN
hand back work and cannot commit. An explicit mandatory project review rule still applies.

When the current user mission explicitly delegates autonomous local checkpoint commits:
- Commit coherent validated changes without waiting for confirmation.
- Never push without separate explicit authorization.
- Never perform destructive history operations (reset --hard, rebase of shared
  history, amend of published commits, force push).
- List all commit hashes in the final mission report.
- See policies/commit-authority.md for the complete authority model.
```

Existing projects receive the corrected wording through normal Core update /
projection regeneration, without overwriting unrelated project instructions.

---

## Integration with Operating Mode Detection

`CLOSED_AUTONOM` (Studio Pro closed, full filesystem access) permits bounded local
checkpoint commits when the current mission delegates them. This mode MUST NOT
be used as a reason to block local commits that fall within bounded mission scope.

`STUDIO_PRO_ACTIVE_CURRENT_PROJECT` may restrict model-level mutations but MUST NOT
block commits of safe planning, documentation, or lifecycle work.

`AMBIGUOUS_STUDIO_PRO_STATE` MUST block only conflict-prone model mutations,
not all repository checkpointing.

These operating modes must not create contradictory autonomy models that prevent
safe local checkpoint commits within bounded mission scope.
