# Changelog

## [Unreleased]

### Fixed: Control-Plane Deadlocks in Consumer Projects

- Hook registration no longer embeds the absolute project root; a moved, cloned or
	uninstalled project reports the control plane as inactive instead of blocking every tool.
- New `-ControlPlaneMode Off|Advisory|Enforce` (default for new installs: Advisory),
	persisted in Core provenance; `MXAGILE_CONTROL_PLANE` is the human-only override.
- `project_compatibility.py mission-start` starts the next mission through a host
	confirmation dialog when the previous mission is complete, archived or missing.
- A plain local `git commit` is presented to the host as `ask`; push and metadata
	completion remain separately authorized.
- Local commits that leave lifecycle state untouched produce `HEAD_ADVANCED` (advisory)
	instead of `HEAD_STALE`; lifecycle state repair is not blocked by foreign Doctor findings.
- Writes that would orphan the active wave are rejected up front.
- Recovery-tool integrity tolerates CRLF checkouts; `reset-restart-loop` exits
	`RESTART_RECOVERY_LOOP`; every deny names a concrete `next:` step and the human override.
- Linux/macOS: the bash installer and the Epoch writer work without Windows-only APIs;
	a missing `python` is reported as `INACTIVE_NO_PYTHON`.

## [1.10.0] - 2026-11-01

### Compatibility Closure

- Task Inspect v2 uses one typed `type`/`target` pair for six evidence-backed mxcli describe
	types, with lossless legacy migration and a separate decision for missing expectations.
- Doctor and Artifact Index keep non-TC verification analysis and standalone
	interaction records out of Test Contract and Page projections while retaining
	visible unsupported-artifact diagnostics.
- Evidence aliases remain read-only and require the complete manifest contract,
	including explicit wave authority. Process State keeps lifecycle authority narrow.
- Repair plans track diagnostics individually; legacy story Markdown does not
	duplicate canonical Requirement counts in Project Status or the Board.
- Fresh installs and existing-project updates consume the current Core schemas,
	Doctor, Status Builder, and templates without physical migration of these records.

## [1.9.0] - 2026-10-31

### Added: Capability-Driven Bounded Delegation

- Harness-attested `subagent_spawn` capability with explicit `supported`,
	`unsupported`, and `unknown` states; no support is inferred across harnesses.
- Bounded handoff and compact result schemas; source fingerprints, mission binding,
	secret-pattern rejection, path confinement, and stale-result refusal.
- Context Epoch artifact references survive checkpoint/compaction rewrites, allowing
	completed results to be retrieved without rereading full reports or transcripts.
- `LIGHT`, `MID`, and `HIGH` mission profiles with harness-owned model resolution,
	dynamic batching constraints, conservative escalation, and main-agent authority.

## [1.8.0] - 2026-10-30

### Added: Deterministic Project Mission Control

- Read-only local board for portfolio, project overview, waves/workpackages,
	requirements, verification/evidence, findings, and decisions.
- Project Status Contract v2 and deterministic canonical-artifact builder without
	LLM calls or a second lifecycle authority.
- Per-bundle ACTIVE_TARGET references, explicit single-file authority, revision
	drift detection, and source deep links.
- Core installation and update distribution of board assets and tools.

### Security and Evidence Boundaries

- Loopback-only HTTP serving with allowlisted references and sources; no general
	filesystem access, traversal, symlink serving, or directory browsing.
- Target freshness is separate from model freshness; model freshness remains
	`UNKNOWN` until verification evidence has a reliable model fingerprint.

### Added: Compatibility Doctor and Controlled Repair

- Read-only post-install/update Doctor separates framework installation from
	current parser, schema, identity, reference and assignment compatibility.
- Structured, sanitized diagnostics expose positions, repairability and coverage;
	the board retains partial results and displays unassigned recognized tasks.
- Fingerprint-bound repair plans support conservative text-scalar quoting,
	exact checklist-provenance wave assignments, bounded reviewed candidates,
	per-file atomic writes and scoped rollback without lifecycle promotion.

## [1.7.1] — 2026-10-15

### Added: Autonomy-First Compaction Hardening

**Invariant:** `AUTONOMY HAS PRIORITY OVER OPTIONAL CONTEXT OPTIMIZATION.`

A useful or recommended compaction is never by itself a reason to interrupt
mission execution or request user action.

**Behavior for unsupported harnesses (generic, copilot):**
- Returns `COMPACTION_SKIPPED_UNSUPPORTED` (not `TRANSITION_BLOCKED`)
- `Success=true`, `MissionContinues=true`, `IsHumanGate=false`, `RequiredAction=""`
- No `/compact` user request. No new-session demand. Mission continues.
- Native harness auto-compaction applies if available.

**New diagnostic vocabulary (none of the first four are Human Gates):**
- `COMPACTION_USEFUL` — beneficial but not blocking
- `COMPACTION_AUTOMATABLE` — autonomous path available (OpenCode, Claude Code)
- `COMPACTION_SKIPPED_UNSUPPORTED` — skipped; not a gate; mission continues
- `HARNESS_NATIVE_COMPACTION` — harness handled compaction natively
- `CONTEXT_EXHAUSTION_BLOCKING` — only valid Human Gate (actual execution failure)

**Schema additions (additive):** `diagnostic_state`, `mission_continues`, `is_human_gate`
in `context_meta`; 5 new `transition_state` enum values.

**Tests:** `test-context-transition-autonomy-hardening.ps1` (tests 41-50, Tier 1 FastGate).

## [1.7] — 2026-10-14

### Added: Autonomous Context Transition (Compaction & Fresh Epoch)

MxAgile can now autonomously coordinate context compaction and fresh-epoch transitions
across supported harnesses, preserving Mission Truth through the transition.

**Architecture:**
- Generic coordinator: `Invoke-MxAgileContextTransition.ps1`
- Pre-compaction protocol (17 steps): `Invoke-MxAgilePreCompactionCheckpoint.ps1`
- Post-compaction Re-Sync: `Invoke-MxAgilePostCompactionResync.ps1`
- Capability resolver: `Get-MxAgileTransitionCapabilities.ps1`

**Harness adapters:**
- OpenCode: programmatic compact API (LIVE_HARNESS_UNVERIFIED)
- Claude Code: PreCompact hook + SessionStart Re-Sync (LOCALLY_VERIFIED)
- Copilot CLI: UNSUPPORTED (no verified compact API)
- Generic: EXTERNAL_ACTION_REQUIRED fallback

**Primary invariant:** Compaction summary cannot promote evidence, satisfy gates,
close a mission, or suppress Re-Sync. MxAgile checkpoint always wins on conflict.

**Tests:** 3 new test files, 40+ test scenarios (Tier 1 FastGate).

## Unreleased
- Initial productization.