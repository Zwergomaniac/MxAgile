# MxAgile Injection Contract

```
schema_version: 1
framework_version: 1.1
```

---

## Overview

The Injection Contract defines the authoritative ownership, update behavior, and rerun semantics for every file and directory that MxAgile touches during installation and agent setup.

It answers the question: "Who owns this file, who writes it, and what happens when the installer runs again?"

Consumers of this contract include:

- **Installers** (`install-core.ps1`, `mxagile-init.ps1`, `setup-agent-system.ps1`) — must respect ownership boundaries
- **Generators** (`apply-project-agent-instructions.ps1`, `generate-mxagile-platform-skills.ps1`) — must implement idempotent rerun semantics
- **Agents** — must understand which files they may edit and which are managed or generated
- **Tests** — validate that actual installer/generator behavior matches this contract

---

## Artifact Classification

| Category | Definition |
|----------|-----------|
| `CREATE` | Created once (on init) from a template or as empty placeholder. NOT overwritten on rerun if it already exists. |
| `COPY` | Copied from a source location. Overwritten on rerun. |
| `GENERATE` | Produced by a generator script from canonical source. Always overwritten on rerun. Do not manually edit. |
| `MANAGED_BLOCK` | File is shared: user content is preserved; MxAgile writes only within its managed block. Block is replaced on every run. |
| `PRESERVE` | Read but never overwritten by MxAgile tooling. |
| `RUNTIME` | Downloaded/installed at runtime (e.g., mxcli binary). Not in source control. |
| `NEVER_TOUCH` | MxAgile must never read or write these files. |

---

## Artifact Table

**Install vs Update semantics:** `mxcli init --all-tools` is skipped on UPDATE when its output files (CLAUDE.md, AGENTS.md, AGENT.md) already exist. Rows marked `FIRST_INSTALL_ONLY` are only generated when these files are absent. See `scripts/install-core.ps1` — Step 1b.

| Path | Category | Source | Producer | Ownership | Update Behavior | Rerun Behavior |
|------|----------|--------|----------|-----------|-----------------|----------------|
| `.mxagile/` | COPY | `MxAi-Dev-System/.mxagile/` | `mxagile-init.ps1` creates dirs; framework NOT copied by installer | MxAgile Framework | Recreated if missing | Idempotent (dirs only, no content overwrite) |
| `AGENT.md` | CREATE (FIRST_INSTALL_ONLY) | mxcli generated | `mxcli init --all-tools` | mxcli / Project | Preserved if exists; only generated when missing | Skip on UPDATE if exists |
| `AGENTS.md` | MANAGED_BLOCK | `AGENT.md` content (full) | `apply-project-agent-instructions.ps1` | Shared: user owns file, MxAgile owns managed block | Replace block content | Replace block, preserve surrounding user content |
| `CLAUDE.md` | MANAGED_BLOCK | mxcli base + MxAgile block | `mxcli init` base + `apply-project-agent-instructions.ps1` block | Shared: mxcli base, MxAgile managed block, user content | Replace MxAgile block; mxcli base skipped on UPDATE | Replace block, preserve surrounding |
| `.claude/settings.json` | SHARED / STRUCTURALLY NORMALIZED | mxcli `init` hook registration | mxcli generates; `Normalize-MxcliSessionStart.ps1` normalizes | mxcli owns its generated provisioning/bootstrap SessionStart hook; MxAgile owns control-plane/recovery groups; project owns other hooks and JSON fields | After mxcli init and on every install/update, remove only unambiguous mxcli-owned provisioning/bootstrap hooks; invalid or mixed ownership fails without writing | Idempotent; unrelated hooks, events, group metadata, and additional JSON fields are preserved |
| `.mcp.json`, `.vscode/mcp.json`, `.agents/mcp_config.json`, `.cortex/mcp.json` | HOST_OWNED / UNKNOWN | External agent host or project configuration; producer is not established by Core | No Core producer | Host/project-owned unless an exact producer/version proves otherwise | Never overwrite or merge by guess. If `mxcli init --all-tools` would be required while one exists, fail before project mutation with `HOST_CONFIG_CONFLICT` | Preserve bytes; resolve ownership/configuration explicitly before retry |
| `.devcontainer/` | CREATE (FIRST_INSTALL_ONLY) | mxcli generated | `mxcli init --all-tools` | mxcli | Only generated on NEW INSTALL; not regenerated on UPDATE when already present | Skip on UPDATE |
| `.github/copilot-instructions.md` | MANAGED_BLOCK | `AGENT.md` content (full) | `apply-project-agent-instructions.ps1` | Shared: user owns file, MxAgile owns managed block | Replace block content | Replace block, preserve surrounding user content |
| `.claude/skills/mxagile-*/SKILL.md` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.github/skills/mxagile-*/SKILL.md` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.claude/agents/mxagile-*.md` | GENERATE | `.mxagile/agents/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.agents/skills/mxagile/` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.grok/skills/mxagile/` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.opencode/skills/mxagile/` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `.hermes/skills/mxagile/` | GENERATE | `.mxagile/skills/*.md` | `generate-mxagile-platform-skills.ps1` | MxAgile (generated — do not edit) | Overwrite on rerun | Always regenerated |
| `update-mxcli.ps1` | COPY | `MxAi-Dev-System/scripts/install-mxcli.ps1` | `install-core.ps1` | MxAgile | Overwrite on rerun | Always copied |
| `.mxagile/tools/Resolve-MxAgileMxcli.ps1` | COPY | `scripts/Resolve-MxAgileMxcli.ps1` | `install-core.ps1` | MxAgile | Overwrite on install/update | Always copied |
| `.mxagile/tools/Write-MxAgileEpochCheckpoint.ps1` | COPY | `scripts/Write-MxAgileEpochCheckpoint.ps1` | `install-core.ps1` | MxAgile | Overwrite on install/update; contract-aware canonical re-sync preflight | Recovery uses PreserveEvidence; no canonical Mission/Process rewrite |
| `.mxagile/tools/MxAgileAtomicReplace.ps1` | COPY | `scripts/MxAgileAtomicReplace.ps1` | `install-core.ps1` | MxAgile | Shared Receipt/Epoch Replace boundary; included in recovery tool fingerprint inventory | Only exact IOException/HRESULT 0x80070497 admits up to three witness-checked attempts; no weaker fallback or authority |
| `.mxagile/migration/state.yaml` | GENERATE | Current installed contract and scoped repair results | `project_compatibility.py` via `install-core.ps1` | MxAgile (nested contract_migration only) / Project (history) | Surgically update only contract_migration; retain root DFC/canonicalization/history fields | Equal-contract completed reconciliation is idempotent |
| `.mxagile/tools/projection_io.py` | COPY | `scripts/projection_io.py` | `install-core.ps1` | MxAgile | Overwrite on install/update; shared safe-path/reparse protection for bound recovery | Included in recovery-tool integrity fingerprints |
| `.mxagile/tools/copilot_native_host.py` | COPY | `scripts/copilot_native_host.py` | `install-core.ps1` | MxAgile | Overwrite on Core sync; included in recovery-tool fingerprints | Exclusive Windows native SDK protocol-3 client callback; current owner is resolved live; identity and typed commit scope remain separate; default scope producer is deterministic approval of the responsible MAIN's exact declared normal MAIN_COMMIT scope; trusted project issuers take precedence; no commit UI or push grant |
| `.mxagile/tools/copilot-native-extension.mjs` | COPY | `scripts/copilot-native-extension.mjs` | `install-core.ps1` | MxAgile | Overwrite on Core sync; included in recovery-tool fingerprints | Transport factory only; no SDK reader or forwarded role/event JSON; explicit trusted operator entry, not automatic project-extension or issuer installation |
| `.mxagile/tools/wave_ids.py` | COPY | `scripts/wave_ids.py` | `install-core.ps1` | MxAgile | Overwrite on Core sync; included in recovery-tool integrity fingerprints | Reads canonical Task Wave-ID grammar; preserves complete identifiers; plan parsing never registers lifecycle state |
| `.mxagile/tools/framework_update_recovery.py` | COPY | `scripts/framework_update_recovery.py` | `install-core.ps1` | MxAgile | Overwrite through canonical Core install; included in recovery-tool integrity fingerprints | Exact source/ref/commit/root/approved-plan recovery only; delegates installation to existing transaction and projection preflight |
| `.mxagile/tools/dependency_health.py` | COPY | `scripts/dependency_health.py` | `install-core.ps1` | MxAgile | Overwrite through Core install; included in recovery-tool integrity fingerprints | Bounded host-bound installation/current-probe health, visible summary and deferred 24h release check; no plugin updates or Delivery authority |
| `.mxagile/state/runs/dependency-update-cache.json` | GENERATE | Public release metadata / attempted-check lease | Installed `dependency_health.py` | Project runtime, framework-operated | Preserve on Core sync under existing run-store contract | Release information only; never current-host tool/health evidence; failed checks remain UNKNOWN/STALE |
| `.mxagile/state/runs/framework-update-recovery.json` | GENERATE | Confirmed bound Framework update/restart | Installed `framework_update_recovery.py` or explicitly authorized legacy operator bootstrap | Project runtime, framework-operated | Preserve on Core sync; ignored by existing run-store contract | Operational restart barrier/audit only; no Delivery/Lifecycle authority; acknowledgment requires actual Human restart evidence and current tool/contract provenance |
| `.mxagile/state/runs/auxiliary-interruption.json` | GENERATE | Confirmed bounded Auxiliary assignment | Installed `project_compatibility.py auxiliary` | Project runtime, framework-operated | Preserve on Core sync; ignored by Git with existing run store | Operational resume watermark only; never Mission/Wave authority; newer canonical Epoch re-sync clears the derived barrier |
| `.mxagile/tools/git_index_integrity.py` | COPY | `scripts/git_index_integrity.py` | `install-core.ps1` | MxAgile | Overwrite on install/update; read-only preflight before project mutation | Never repairs index or removes locks |
| `.mxagile/tools/mendix_merge_preflight.py` | COPY | `scripts/mendix_merge_preflight.py` | `install-core.ps1` | MxAgile | Overwrite on install/update; read-only Mendix merge preflight, strategy resolver and post-merge integrity gate (`policies/mendix-integration.md`) | Never merges, restores, deletes or writes the index; imports `git_index_integrity.py` from the same tools directory |
| `.mxagile/tools/test_harness_cleanup.py` | COPY | `scripts/test_harness_cleanup.py` | `install-core.ps1` | MxAgile | Overwrite on install/update; read-only cleanup plan, explicit harness ownership in worktree-local `.mxagile/state/test-harness/` | Never deletes/restores; canonical `mprcontents/**/*.mxunit` never classified by extension |
| `.mxagile/tools/reconcile_external_changes.py` | COPY | `scripts/reconcile_external_changes.py` | `install-core.ps1` | MxAgile | Read-only report; explicit baseline adoption writes only ignored worktree-local state | Never scans historical commits during adoption |
| `.mxagile/tools/reconciliation_git.py` | COPY | `scripts/reconciliation_git.py` | `install-core.ps1` | MxAgile | Deterministic parent-aware Git delta and Change-Set verification | No project mutation |
| `.mxagile/tools/resolve_impact.py` | COPY | `scripts/resolve_impact.py` | `install-core.ps1` | MxAgile | Existing canonical Artifact Index fingerprint and impact-resolution helper | Reconciliation calls only its read-only fingerprint function |
| `mxcli.exe` | RUNTIME | mxcli download service | `install-mxcli.ps1` (via `mxagile-init.ps1`) | MxAgile | Update via `update-mxcli.ps1` | Skip if exists and up-to-date |
| `.mxagile/layers/{id}/` | COPY (from Git/Local) | Company Layer Git/Local source | `fetch-layer.ps1` or `install-core.ps1` | Company Layer | Replace on reinstall | Replace existing |
| `.mxagile/layers/{id}/provenance.json` | GENERATE | Installation metadata | `fetch-layer.ps1` / `install-core.ps1` | MxAgile | Overwrite on reinstall | Always regenerated |
| `.mxagile/state/last-update-result.json` | GENERATE | Current Core provenance and read-only Doctor result | `install-core.ps1` | MxAgile | Replace after successful install/update; diagnostic handoff, not lifecycle authority | Doctor runs again; bound to current provenance `installed_at` |
| `.mxagile/state/manifest.{id}.md` | GENERATE | Layer install metadata | `fetch-layer.ps1` | MxAgile | Overwrite on reinstall | Always regenerated |
| `requirements/` | CREATE | Empty directory | `mxagile-init.ps1` | Project | Never overwrite content | Idempotent (skip if exists) |
| `specs/` | CREATE | Empty directory | `mxagile-init.ps1` | Project | Never overwrite content | Idempotent (skip if exists) |
| `planning/tasks/` | CREATE | Empty directory | `mxagile-init.ps1` | Project | Never overwrite content | Idempotent (skip if exists) |
| `.gitignore` entries | MANAGED | N/A | `apply-project-agent-instructions.ps1` | Shared | Append missing entries | Idempotent (no duplicates appended) |
| Git common-dir `info/exclude`, `MXAGILE LOCAL CONCORD RUNTIME` block | MANAGED LOCAL | `scripts/local_runtime_exclusions.py` | `install-core.ps1`; lazy epoch provisioning; bound HEAD runner | MxAgile block; Git/developer owns surrounding file | Exact `/.concord/context-epoch.yaml`, `/.concord/epoch-publish.lock`, `/.concord/atomic-replace-attempts/`, `/.concord/delegation-handoffs/` and `/.mxagile/state/runs/` only; no project commit or broad namespace rule | Idempotent, preserves unowned entries; shared by linked worktrees, runtime files remain checkout-local; incoming `.gitignore` changes cannot expose local run evidence |
| `.concord/context-epoch.yaml`, `.concord/delegation-handoffs/`, `.concord/epoch-publish.lock`, `.concord/atomic-replace-attempts/` | LOCAL RUNTIME | Canonical epoch/handoff writers and shared atomic Replace boundary | Runtime tools | Checkout/session; attempt records are diagnostic, without mission/completion/gate authority | Excluded locally, never implicitly untracked or moved into shared Git metadata | HEAD-introduced tracking requires exact preimages and MAIN + explicit host Human authorization for bounded prerequisite repair; pre-existing tracking remains explicit ownership reconciliation |
| `.mxagile/tools/local_runtime_exclusions.py` | COPY | `scripts/local_runtime_exclusions.py` | `install-core.ps1` | MxAgile | Included in recovery tool fingerprint inventory | Canonical install/update only |
| `.mxagile/tools/control-plane/head_transition.py` | COPY | `experiments/control-plane/head_transition.py` | `install-core.ps1` | MxAgile | Bound HEAD execution/recovery; included in recovery tool fingerprint inventory | Experimental Core only; not a generic HEAD authorization bypass |
| `.mxagile/tools/runtime_transition_recovery.py` | COPY | `scripts/runtime_transition_recovery.py` | `install-core.ps1` | MxAgile | Fixed runtime-collision prerequisite capability; included in recovery tool fingerprints | Shared runtime ownership + one-shot authorization, MAIN and explicit host Human consent; never arbitrary staging/untracking |
| Worktree-specific Git-dir `mxagile-runtime-recovery/` | LOCAL RUNTIME | Bound HEAD receipts, bytehash-bound original failure, protected byte/mode preimages, complete absence inventory, immutable revisions and runtime-repair authorization | HEAD runner / shared bounded authorization | Worktree runtime, framework-operated | Preserve on Core sync; outside the repository index; never ordinary Write/Edit targets | Protected evidence only, not runtime-file relocation, full NTFS ACL backup or Mission/Wave/Gate authority; exact administrative deletion delta is separated from product staging and may retire only against attested current HEAD/Epoch |
| `.mxagile/state/runs/head-transition.json`, `head-transition-checkpoint.json` | LOCAL RUNTIME | Bound Git operation and canonical epoch write-ahead receipt | Installed HEAD runner / epoch writer | Worktree runtime, framework-operated | Preserve on Core sync under existing locally excluded run-store contract; HEAD receipt additionally protected in worktree Git-dir | Tracked-runtime collision routes to explicit prerequisite repair; receipt remains incomplete until canonical checkpoint and consumed authorization reconcile; redacted writer failures persist; later metadata degradation uses a fresh SHA/ref-only MAIN repair lease, never reactivates the original commit lease |
| `.mxagile/tools/control-plane/doctor_repair.py` | COPY | `experiments/control-plane/doctor_repair.py` | `install-core.ps1` | MxAgile | Canonical last-write recovery; included in recovery tool fingerprint inventory | Exact own-change reversal only; no Doctor or HEAD-transition bypass |
| `.mxagile/state/runs/doctor-repair/` | LOCAL RUNTIME | Host PreToolUse snapshots and bound successful PostToolUse receipts, structured proposal, transition receipts and evidence | Installed enforcement adapter / bounded repair runner | Worktree runtime, framework-operated | Preserve on Core sync; ignored and absent from index; NOT_FOR_COMMIT | Agent Write/Edit/shell writes denied; runner alone materializes bounded recovery records; incomplete transition/audit failure blocks delivery |

---

## Opt-in native Copilot commit transport

Core sync installs only the two transport files above. It does **not** install a project
extension, discover an issuer, or grant commit/push authority. A trusted operator owns the
opt-in project extension. The smallest supported entry lets the host-attested responsible
MAIN commit its exact declared normal work scope without a per-commit human dialog;
no separate Python issuer is required:

```javascript
import { pathToFileURL } from 'node:url';
const root = String.raw`D:\Mendix\ApprovedProject`;
const { launchNativeHost } = await import(pathToFileURL(
    `${root}\\.mxagile\\tools\\copilot-native-extension.mjs`).href);
launchNativeHost(root);
```

The normal route is `prepare` with exact declared paths and message → `execute`.
Execution materializes the existing typed MAIN scope grant automatically, without UI
or an extra authorization round. `authorize`/`preflight` remain compatible optional actions.
A self-selected path list describes desired scope, never extra project or protected-path
permission. The same active tool call must be freshly host-attested (at most 60 seconds
old) before and after issuance; changed identity/events/arguments are DENY. The existing
proposal hash, raw file bytes, HEAD, index, configuration, Epoch, expiry, one-shot lease,
secret checks and hooks remain mandatory. Unselected foreign work remains untouched.
The default does not approve metadata repair, Wave finalization, framework recovery or
push. Installing the transport is not permission; SUBAGENT and UNKNOWN cannot commit.
An explicit mandatory project-review rule requires a trusted project scope issuer;
the Core no longer supplies a built-in human commit dialog or dialog timeout mechanism.

An existing independently trusted delegation provider can instead use a fixed Python
issuer entry. For example:

```javascript
import { pathToFileURL } from 'node:url';
const root = String.raw`D:\Mendix\ApprovedProject`;
const { launchNativeHost } = await import(pathToFileURL(
    `${root}\\.mxagile\\tools\\copilot-native-extension.mjs`).href);
launchNativeHost(root, String.raw`C:\Operator\current_main_commit_issuer.py`);
```

The entry imports the installed transport from this exact Core tools directory, creates
`NativePipe()` **before operational Core/issuer imports**, and passes the existing
`HostBoundaryEvidence(authorize_main_commit=...)` to `NativeRpc(boundary).serve(...)`.
The callback returns an existing typed `MainCommitApproval` only for genuine operator
permission inputs: exact resolved project/Git roots, branch, HEAD, run, message, allowed
paths and raw postimage SHA256 values, plus the independently authenticated **current**
native runtime/session. Windows path spellings may differ; root equality uses canonical
resolved Windows paths. Postimage bytes are never newline-normalized. A pinned operator
input hash protects integrity only; it is not a user witness, actor, or approval source.
Neither entry/config paths nor approvals may originate in model tool arguments.

The same guarded native tool delegates `prepare` → canonical `execute`, with automatic
typed MAIN scope issuance. A configured independent issuer still takes precedence and
its denial cannot fall back to declared scope. Missing current identity or valid scope
remains DENY; all existing
Core, phase, authority, preimage, index and metadata gates remain active. No push action
or grant is provided, and a standalone hook DENY is never overridden by an SDK ALLOW.

The current protocol-3 ABI requires client-task capability, `hasHandler` for the actually
implemented tool, and a top-level object input schema. These are function-registration
fields, never MAIN/approval evidence. Native pipe producer verification includes OS
endpoint/process-mode checks and the existing Windows GitHub publisher check; the signed
SDK JavaScript worker uses the same executable and must still fail the native-mode test.

Reader failures are retained in the existing native RPC object and propagated to later
requests and the serving loop, so the existing stderr/exit boundary reports the original
error rather than replacing it with a generic disconnect. EOF and host disconnection
remain fail-closed at failed requests and serving-loop termination. This preserves
diagnostics without new logging stores, retries or authority. An actual EOF still does not identify
why the host closed its stream, and this handling is not a registration or approval grant.
Execution role comes only from the exact active incoming toolcall joined to live native
`session.getMessages` owner data. A joined Root session ID alone cannot exclude a Child.
The Node launcher has no SDK reader; Python retains private noninheritable RPC streams,
uses NUL/stderr for ordinary subprocess stdio, and never accepts forwarded role/event
JSON as an attestor. Unsupported/unverifiable native ABI is not verified acceptance.

## Explicit bound MAIN push permission

Core installs `push_authority.py` with the existing bounded authorization tools and
fingerprints it in Core recovery provenance. This is a thin publication consumer of the
existing proposal/HostApproval/locked grant/one-shot lease, not a new approval engine or
JSON transport. The native commit tool never auto-pushes and exposes no implicit push grant.

A trusted host first calls `push_authority.prepare(root, remote, target_branch, run_id,
evidence=..., payload=..., review=...)` for a fresh MAIN. The proposal includes the exact
repository/Gitdir, branch/HEAD, remote/effective push URL/target/remote HEAD, commit/path
range and review (`tests_status`, `risks`, `secret_privacy`). Only independently observed
explicit user permission may produce the existing typed `HostApproval` for that exact
proposal ID/hash via `HostBoundaryEvidence.authorize_push`. Existing autonomous commit
approval, environment flags, model JSON and a prior unrelated user message are not consent.

The MAIN executes the exact shell tool call only after `enforcement.decide` returns ALLOW:
`git -C "<absolute approved root>" push <remote> <immutable HEAD>:refs/heads/<target>`.
The trusted host must supply a typed `PushExecutionContext` via
`attest_push_execution_context`, bound to that current IdentityRequest and the actual
Git namespace/environment of the pending shell execution. Its `git_overrides` tuple must
match all relevant inherited Git overrides, including `GIT_CONFIG_KEY_*`/`GIT_CONFIG_VALUE_*`
entries; configuration remains bound by the prepared fingerprint and namespace overrides
are denied. The Core does not invent this context from tool-supplied cwd or from a
session-start root. Missing evidence is DENY.

HEAD, branch, URL, target, remote HEAD, repository/config/index/bytes and proposal hash
are rechecked. Implicit follow-tags/submodule/mirror/push-option expansion is rejected;
force requires separate force=True consent and a complete exact force-with-lease value.
The same still-valid permission needs no second human confirmation. Its admission receipt
is consumed once before tool execution, not a success claim; a failed push requires new
permission. Actual native CLI/remote publication integration remains separately observable.

## mxcli SessionStart Hook Ownership

`Normalize-MxcliSessionStart.ps1` treats `.claude/settings.json` as structured JSON. It removes only a `SessionStart` command hook that is unambiguously an mxcli bootstrap script invocation or an mxcli local `run`/setup command. Provisioning-free hooks, foreign hooks, other hook events, unknown JSON fields, and group metadata are preserved. Invalid JSON or a provisioning-like command with mixed/unclear shell ownership fails closed before any file write. The normalizer runs after `mxcli init` and on every Core install/update, so installer-driven reinitialization cannot leave the generated provisioning hook active.

An explicit `mxcli init` run outside MxAgile's installer can regenerate its hook registration; the next MxAgile install/update normalizes it again. Runtime provisioning is on demand through the canonical MxAgile resolver, never from a normal SessionStart.

### MxAgile Control-Plane Hook Ownership

`Register-MxAgileControlPlaneHook.ps1` also manages one MxAgile-owned `PreToolUse` group
(bound enforcement adapter) and one `SessionStart` group (installed
`framework_update_recovery.py session-start`). It preserves foreign groups, fields and
other events; mixed ownership or malformed arrays fail before writing. Remove/update is
idempotent. The SessionStart producer has a 15-second host timeout, supplies read-only
recovery/context priority and cached dependency health, and performs no provisioning,
network check, restart acknowledgement or automatic host reload. Other platforms consume
the same injected startup order and run `restart-status` themselves when no current hook
snapshot is observable.

Native mxcli suppression capability is `NOT_VERIFIED` in this framework repository because no
downstream project's pinned mxcli binary is available here. Do not assume an undocumented init
option exists. During downstream integration, inspect `init` help from the exact selected binary;
prefer a documented native option only if it reliably suppresses the provisioning hook. Until
then, retain the structured normalizer.

---

## Mocketeer Product Ownership

`products/MxMocketeer/skills/mocketeer-*/` is the sole canonical Mocketeer skill source,
including its Golden HTML asset. Mocketeer is an upstream product, not an additional
copy of the general `.mxagile/skills/*.md` framework source.

| Path | Category | Producer | Scope and rerun behavior |
|---|---|---|---|
| Consumer `.mxagile/skills/mocketeer-*/` | COPY | `install-core.ps1` | Stage the same seven product directories on Fresh Install and Core update |
| Consumer `.claude/skills/mocketeer-*/` | GENERATE | `generate-mxagile-platform-skills.ps1` | Generate from staged consumer source; identical inputs reproduce identical skill/asset bytes |
| Consumer `.github/skills/mocketeer-*/` | GENERATE | Same generator | Same canonical content; no simplified Microsoft Copilot semantics |
| Consumer `.agents/skills/mocketeer-*/` | GENERATE | Same generator | Same canonical content for portable/Concord discovery |

The framework repository does not retain these Mocketeer host copies. Packaging and
tests stage canonical sources in disposable consumer fixtures and use the same
generator; there is no direct `products/` fallback in framework generation. This
exception does not remove or change deliberately versioned general `mxagile-*`
projections. `TARGET_EMPTY_UNOWNED` includes structurally empty trees: recursive
inventory contains only normal directories and no files of any size, hidden files,
ownership metadata, symlinks, junctions or reparse points. These trees are adoptable
only after complete all-host inventory preflight. Validated empty subdirectories are
preserved during apply and repeat generation; they do not authorize files added later.
Preflight and apply use the same classifier and recheck the entire inventory before
writing. Nonempty unknown/foreign trees, hidden files, foreign assets,
file/directory conflicts and reparse points fail with
`SKILL_PROJECTION_CONFLICT` without overwriting their content. Only a known legacy
bundle with complete manifest/hash and directory proof may be replaced.

The canonical renderer delegates filesystem ownership, staged I/O and final file-bound
manifest publication to distribution-owned `scripts/projection_io.py`; it remains the
only projection engine. `scripts/update-transaction.ps1` shares the existing update
registry between the canonical installer and Company bootstrap. Preflight fingerprints
and old asset proofs survive Core source replacement. An apply failure keeps the old
manifest and accurately records partial Core/projection activation; recovery must not
claim a whole-install rollback or run migration before mandatory projections complete.
Explicit installed-Core resume preserves existing Core/Company identity and verifies
source bytes against the installed commit rather than adopting the runner's target.

---

## Managed Block Contract

### Marker Format

```
<!-- MXAGILE:MANAGED:START -->
[MxAgile-managed content here]
<!-- MXAGILE:MANAGED:END -->
```

### Legacy Markers (Backward Compatibility)

Old markers detected and migrated automatically on the next run of `apply-project-agent-instructions.ps1`:

```
<!-- BEGIN PROJECT AGENT INSTRUCTIONS -->
[old managed content]
<!-- END PROJECT AGENT INSTRUCTIONS -->
```

When old markers are detected, the script:
1. Removes the old block
2. Re-inserts the content using the new canonical markers
3. Preserves all user content outside the block

### Semantics

| State | Condition | Behavior |
|-------|-----------|----------|
| `MISSING` | 0 START + 0 END | Insert block at end of existing user content |
| `VALID` | 1 START + 1 END | Replace block in-place (new or old markers) |
| `DUPLICATE` | >1 START or >1 END | **FAIL** — script exits non-zero with diagnostic message |
| `MALFORMED` | START count ≠ END count (but not duplicate) | **FAIL** — script exits non-zero with diagnostic message |

### Never-Touch Invariant

User content outside the managed block MUST NEVER be modified. This applies to:
- Content before `<!-- MXAGILE:MANAGED:START -->`
- Content after `<!-- MXAGILE:MANAGED:END -->`

The only permitted operation on these regions is preserving them verbatim.

### Content by Target File

| Target File | Managed Block Content |
|-------------|----------------------|
| `AGENTS.md` | Full content of `AGENT.md` |
| `CLAUDE.md` | `@AGENT.md` (Claude-specific include syntax) |
| `.github/copilot-instructions.md` | Full content of `AGENT.md` (Copilot does not support `@`-includes) |

---

## Company Layer Contract

Company Layers are external extensions of MxAgile Core installed into `.mxagile/layers/{layer-id}/`.

### Required Files in Layer Source

| File | Required | Description |
|------|----------|-------------|
| `layer.json` | YES | Must contain `id` (string, no spaces) and `name` (string) fields |
| `provenance.json` | Generated by installer | Written by `fetch-layer.ps1` or `install-core.ps1`; contains `source_type` and `source` (plus `resolved_revision` for Git sources) |

### Optional Files in Layer Source

| File/Dir | Description |
|----------|-------------|
| `glossary.yml` | Domain-specific glossary |
| `modules/` | Mendix module definitions |
| `platform-modules.yml` | Platform module declarations |

### Installation Rules

1. **Destination**: `.mxagile/layers/{layer-id}/` where `layer-id` comes from `layer.json`.
2. **`.git/` directory**: The installer MUST strip any nested `.git/` directory. Presence of `.git/` in an installed layer is a **contract violation**.
3. **Provenance**: `provenance.json` is written by the installer — never committed in the layer source.
4. **State manifest**: `.mxagile/state/manifest.{layer-id}.md` is written after successful installation.

### Detecting a Violation

The `mxagile-system-check` skill checks for nested `.git/` in installed layers and reports `FAIL` if found.

---

## Platform Projection Naming

| Platform | Skill Directory | Agent Directory | Skill Name Prefix |
|----------|----------------|-----------------|-------------------|
| Claude Code | `.claude/skills/mxagile-{name}/SKILL.md` | `.claude/agents/mxagile-{name}.md` | `mxagile-` |
| GitHub Copilot | `.github/skills/mxagile-{name}/SKILL.md` | N/A | `mxagile-` |
| OpenAI Codex | `.agents/skills/mxagile/{name}.md` | N/A | (file name only) |
| Grok | `.grok/skills/mxagile/{name}.md` | N/A | (file name only) |
| OpenCode | `.opencode/skills/mxagile/{name}.md` | N/A | (file name only) |
| Hermes | `.hermes/skills/mxagile/{name}.md` | N/A | (file name only) |

Note: The directory name `dfc/` is a **stale legacy naming** that was superseded by `mxagile/`. Old installs may have `.agents/skills/dfc/` etc. — these should be treated as stale and migrated.

---

## NEVER_TOUCH Paths

MxAgile tooling must never read or modify these paths:

| Path | Reason |
|------|--------|
| `*.mpr` | Mendix project database — binary, tool-managed |
| `requirements/**` | Project requirements content — user-owned |
| `specs/**` | Project specifications — user-owned |
| `planning/**` | Project planning content — user-owned |
| `input-resources/**` | User-provided input artifacts |
| User content outside MxAgile managed blocks | Ownership invariant |
| `.concord/` | Local runtime state |

---

## Known Issues and Notes

### example-company layer `.git/` in dev repo (tracked in git status as staged for deletion)

The development repository temporarily contained a nested `.git/` inside the `company-layers/example-company/` directory. This was staged for deletion and has no impact on installed projects — `install-core.ps1` strips `.git/` on install (`-Exclude ".git"` in `Copy-Item`). The `mxagile-system-check` skill will flag this as a violation if found in any installed layer.

### `dfc/` → `mxagile/` directory naming migration

Skills generated for Codex, Grok, OpenCode, and Hermes used `dfc/` directory naming in earlier versions. The canonical naming is `mxagile/`. Projects installed with older versions may have stale `dfc/` directories. Rerunning `generate-mxagile-platform-skills.ps1` generates the correct `mxagile/` directories. Old `dfc/` directories should be removed manually or via cleanup tooling.
