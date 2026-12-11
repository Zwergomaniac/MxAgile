"""Experimental control-plane guard: pass, refusal, legacy, migration and re-sync contracts."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from jsonschema import Draft7Validator
from temp_cleanup import cleanup_temporary_directory

ROOT = Path(__file__).resolve().parents[1]
GUARD_DIR = ROOT / "experiments" / "control-plane"
_spec = importlib.util.spec_from_file_location("control_plane_guard", GUARD_DIR / "guard.py")
guard = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = guard
_spec.loader.exec_module(guard)
VERDICT_SCHEMA = json.loads((GUARD_DIR / "control-plane-verdict.schema.json").read_text(encoding="utf-8"))

MISSION = "MISSION-2026-11-11-cp"
AUTHORIZED = {"status": "confirmed", "reference": "user-message:2026-11-11T10:00"}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout.strip()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class GuardFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="mxagile-cp-")
        self.root = Path(self.temporary.name)
        shutil.copytree(ROOT / ".mxagile" / "schemas", self.root / ".mxagile" / "schemas")
        shutil.copy2(ROOT / ".mxagile" / "lifecycle.yaml", self.root / ".mxagile" / "lifecycle.yaml")
        self.write_yaml("planning/mission/mission-state.yaml", {
            "schema_version": 1, "mission_id": MISSION, "created_at": "2026-11-11",
            "objective": "Control plane fixture", "completion_boundary": "WAVE_IMPLEMENTATION_COMPLETE",
            "criteria": {"lifecycle_derived": {"implementation": {"required": True, "status": "pending"}}},
            "active_wave": "W01", "progress": {"mission": "active"},
        })
        self.set_wave("ready")
        self.write("planning/execution-waves.md", "# Execution Waves\n\n## Wave W01 - Fixture\n")
        _git(self.root, "init", "-q")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "fixture")
        self.resync()

    def tearDown(self) -> None:
        cleanup_temporary_directory(self.temporary, expected_prefix="mxagile-cp-")

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def write_yaml(self, relative: str, value: dict) -> Path:
        return self.write(relative, yaml.safe_dump(value, sort_keys=False))

    def set_wave(self, phase: str, *, testability: bool = True, **extra) -> None:
        gates = {"gate_to_refinement": {"result": "passed"}, "gate_to_ready": {"result": "passed"}}
        if testability:
            gates["testability_gate"] = {"result": "passed"}
        self.write_yaml("planning/lifecycle/process-state.yaml", {"waves": {"W01": {"phase": phase, "gates": gates, **extra}}})

    def resync(self, when: datetime | None = None) -> None:
        moment = (when or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        self.write_yaml(".concord/context-epoch.yaml", {
            "schema_version": "1.0",
            "mission": {"id": MISSION, "objective": "fixture", "status": "active"},
            "scope": {"project": str(self.root)},
            "lifecycle": {"current_phase": "ready", "active_context_epoch": "EPOCH-001"},
            "repository": {"branch": _git(self.root, "rev-parse", "--abbrev-ref", "HEAD"),
                           "commit": _git(self.root, "rev-parse", "--short", "HEAD"), "checkpoint_time": moment},
            "context": {"epoch_id": "EPOCH-001"},
        })

    def evaluate(self, request: dict) -> dict:
        result = guard.evaluate(self.root, {"mission_id": MISSION, "wave_id": "W01", **request})
        self.assertEqual(list(Draft7Validator(VERDICT_SCHEMA).iter_errors(result)), [])
        return result

    @staticmethod
    def codes(result: dict) -> set[str]:
        return {finding["code"] for finding in result["must_findings"]}

    def delivery_context(self, authorization: str, write_scope: list[str]) -> dict:
        return {
            "wave_id": "W01", "work_package_id": "WP-1", "project_root": str(self.root),
            "branch": _git(self.root, "rev-parse", "--abbrev-ref", "HEAD"), "worktree": None,
            "base_head": _git(self.root, "rev-parse", "HEAD"), "operating_mode": "CLOSED-AUTONOM",
            "authorization": authorization, "write_scope": write_scope, "forbidden_scope": [],
            "required_artifacts": [], "verification_expectations": [], "commit_expectation": "no_commit",
            "resync_conditions": [], "required_skills": [], "loaded_skills": [], "required_capabilities": [],
            "available_capabilities": [], "required_evidence_sources": [], "evidence_destinations": [],
            "output_artifacts": [], "requested_model_profile": "MID", "resolved_model": None,
            "effective_model": None, "effective_model_status": "not_observable",
        }


class TransitionTests(GuardFixture):
    def test_declared_transition_with_gates_and_authorization_passes(self):
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED})
        self.assertEqual(result["verdict"], "pass", result["must_findings"])

    def test_missing_user_authorization_needs_human(self):
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing"})
        self.assertEqual(result["verdict"], "needs_human")
        self.assertIn("USER_AUTHORIZATION_NOT_OBSERVED", self.codes(result))

    def test_undeclared_transition_fails(self):
        self.set_wave("discovery")
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED})
        self.assertEqual(result["verdict"], "fail")
        self.assertIn("TRANSITION_NOT_ALLOWED", self.codes(result))

    def test_legacy_wave_without_optional_testability_gate_is_tolerated(self):
        self.set_wave("ready", testability=False)
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED})
        self.assertEqual(result["verdict"], "pass", result["must_findings"])
        self.assertIn("LEGACY_GATE_NOT_RECORDED", {f["code"] for f in result["should_findings"]})

    def test_return_transition_needs_reason_and_scope(self):
        self.set_wave("implementing")
        result = self.evaluate({"gate_type": "transition", "target_phase": "refinement", "authorization": AUTHORIZED})
        self.assertEqual(result["verdict"], "needs_human")
        self.assertIn("RETURN_SCOPE_REQUIRED", self.codes(result))


class LifecycleIntegrityTests(GuardFixture):
    request = {"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED}

    def test_partial_update_blocks_delivery_with_resume_recovery(self):
        self.write(".mxagile/state/update-transaction.json", json.dumps({"state": "PARTIAL_UPDATE"}))
        result = self.evaluate(self.request)
        self.assertEqual(result["verdict"], "fail")
        finding = next(f for f in result["must_findings"] if f["code"] == "UPDATE_NOT_READY")
        self.assertEqual(finding["recovery"], "resume")

    def test_migration_in_progress_and_partial_canonicalization_block_delivery(self):
        self.write_yaml(".mxagile/migration/state.yaml", {"status": "in_progress"})
        self.assertIn("MIGRATION_IN_PROGRESS", self.codes(self.evaluate(self.request)))
        self.write_yaml(".mxagile/migration/state.yaml", {"status": "complete", "artifact_canonicalization": "in_progress"})
        result = self.evaluate(self.request)
        self.assertEqual(result["verdict"], "fail")
        self.assertIn("MIGRATION_PARTIAL", self.codes(result))

    def test_hybrid_mode_after_completed_migration_is_valid(self):
        self.write_yaml(".mxagile/migration/state.yaml", {"status": "complete", "artifact_canonicalization": "pending"})
        result = self.evaluate(self.request)
        self.assertEqual(result["verdict"], "pass", result["must_findings"])
        self.assertIn("HYBRID_ARTIFACTS", {f["code"] for f in result["should_findings"]})

    def test_update_invalidates_context_until_resync(self):
        later = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.write(".mxagile/state/core-provenance.json", json.dumps({"installed_at": later.isoformat(), "commit": _git(self.root, 'rev-parse', 'HEAD')}))
        stale = self.evaluate(self.request)
        self.assertEqual(stale["verdict"], "unavailable")
        self.assertEqual(next(f for f in stale["must_findings"] if f["code"] == "CONTEXT_STALE_AFTER_UPDATE")["recovery"], "resync")
        self.resync(later + timedelta(seconds=1))
        self.assertEqual(self.evaluate(self.request)["verdict"], "pass")

    def test_project_without_mission_state_names_a_recovery_instead_of_schema_error(self):
        (self.root / "planning/mission/mission-state.yaml").unlink()
        result = self.evaluate(self.request)
        finding = next(f for f in result["must_findings"] if f["code"] == "CANONICAL_SOURCE_MISSING")
        self.assertEqual((result["verdict"], finding["recovery"]), ("needs_human", "human_resolution"))

    def test_stale_head_blocks(self):
        self.write("src/later.py", "x = 1\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "later")
        self.assertIn("HEAD_STALE", self.codes(self.evaluate(self.request)))


class MutationTests(GuardFixture):
    def mutation(self, paths: list[str], **overrides) -> dict:
        request = {
            "gate_type": "mutation", "operation": "file_write", "authorization": AUTHORIZED,
            "scope": {"summary": "fixture", "paths": paths},
            "delivery_context": self.delivery_context("authorized_write", ["src/"]),
            "observations": {"operating_mode": "CLOSED-AUTONOM", "project_identity_confirmed": True},
        }
        request.update(overrides)
        return self.evaluate(request)

    def setUp(self) -> None:
        super().setUp()
        self.set_wave("implementing")

    def test_bounded_write_passes(self):
        self.assertEqual(self.mutation(["src/a.py"])["verdict"], "pass")

    def test_scope_escape_fails(self):
        result = self.mutation(["planning/lifecycle/process-state.yaml"])
        self.assertEqual(result["verdict"], "fail")
        self.assertIn("SCOPE_ESCAPE", self.codes(result))

    def test_wrong_phase_and_read_only_context_fail(self):
        self.set_wave("ready")
        result = self.mutation(["src/a.py"], delivery_context=self.delivery_context("read_only", ["src/"]))
        self.assertTrue({"MUTATION_PHASE_BLOCKED", "WRITE_AUTHORIZATION_MISSING"} <= self.codes(result))

    def test_model_write_requires_mode_compatible_route(self):
        result = self.mutation(["Module.Entity"], operation="model_write",
                               delivery_context=self.delivery_context("authorized_write", ["Module.*"]),
                               observations={"operating_mode": "CLOSED-AUTONOM", "project_identity_confirmed": True,
                                             "tool_route": {"id": "studio_pro_mcp", "state": "supported", "same_project": True}})
        self.assertIn("MODEL_TOOL_ROUTE_UNAVAILABLE", self.codes(result))


class DelegationTests(GuardFixture):
    def route_and_handoff(self, authorization: str, write_scope: list[str]) -> tuple[str, dict]:
        source = self.root / "planning/execution-waves.md"
        fingerprints = [{"path": "planning/execution-waves.md", "sha256": _sha(source)}]
        scope = {"summary": "analyze wave plan", "paths": ["planning/execution-waves.md"]}
        resolution = {"model_selection": "unknown", "profile_resolution": "unknown", "resolution": "not_requested",
                      "resolved_model": None, "requested_reasoning_effort": None, "fallback_used": False, "fallback_reason": None}
        route = {
            "schema_version": "1.0", "mission_id": MISSION, "decision_id": "ROUTE-1",
            "recorded_at": "2026-11-11T10:00:00Z", "session_identity": None, "work_package": "WP-1",
            "requested_agent_type": "analyst", "work_class": "bounded_semantic", "scope": scope, "artifact_count": 1,
            "semantic": True, "deterministic": False, "capability_state": "supported", "requested_profile": "MID",
            "route": "DELEGATE", "reason": "bounded analysis", "fallback_reason": None, "delegation_attempted": False,
            "spawn_outcome": "pending", "delegation_id": "DELEGATION-1", "result_reference": None,
            "main_consumed": False, "compaction_occurred": False, "result_reused": False,
            "stale_result_rejected": False, "batch_restarted": False,
            "source_fingerprints": [{**item, "identity": ""} for item in fingerprints],
        }
        self.write(".concord/routing-decisions/ROUTE-1.json", json.dumps(route))
        handoff = {
            "schema_version": "1.3", "mission_id": MISSION,
            "delivery_context": self.delivery_context(authorization, write_scope),
            "delegation_id": "DELEGATION-1", "task": "Analyze", "agent_type": "analyst", "scope": scope,
            "authority_references": [], "artifact_paths": ["planning/execution-waves.md"],
            "source_fingerprints": fingerprints, "allowed_tools": ["read"], "forbidden_mutations": ["*"],
            "expected_result_schema": "delegation-result/1.1", "model_profile": "MID", "model_resolution": resolution,
        }
        return ".concord/routing-decisions/ROUTE-1.json", handoff

    def delegation(self, authorization: str, write_scope: list[str], visible: bool = True) -> dict:
        route, handoff = self.route_and_handoff(authorization, write_scope)
        return self.evaluate({"gate_type": "delegation", "route_decision_reference": route, "handoff": handoff,
                              "authorization": AUTHORIZED,
                              "observations": {"operating_mode": "CLOSED-AUTONOM", "spawn_tool_visible": visible,
                                               "project_identity_confirmed": True}})

    def test_bounded_read_only_delegation_passes(self):
        result = self.delegation("read_only", [])
        self.assertEqual(result["verdict"], "pass", result["must_findings"])

    def test_unobserved_spawn_tool_is_not_a_pass(self):
        self.assertEqual(self.delegation("read_only", [], visible=False)["verdict"], "fail")

    def test_child_cannot_receive_lifecycle_authority(self):
        self.set_wave("implementing")
        result = self.delegation("authorized_write", ["planning/lifecycle/process-state.yaml"])
        self.assertEqual(result["verdict"], "fail")
        self.assertIn("LIFECYCLE_AUTHORITY_DELEGATED", self.codes(result))

    def test_source_change_after_routing_invalidates_delegation(self):
        route, handoff = self.route_and_handoff("read_only", [])
        self.write("planning/execution-waves.md", "# Execution Waves\n\n## Wave W01 - Changed\n")
        result = self.evaluate({"gate_type": "delegation", "route_decision_reference": route, "handoff": handoff,
                                "observations": {"operating_mode": "CLOSED-AUTONOM", "spawn_tool_visible": True}})
        self.assertIn("SOURCE_FINGERPRINT_STALE", self.codes(result))


class LocalConcordRuntimeTests(GuardFixture):
    """LOCAL_CONCORD_RUNTIME_STATE_NOT_EXCLUDED is part of the HEAD-transition contract."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(ROOT / 'scripts'))

    def writer(self, root=None):
        completed = subprocess.run(['pwsh', '-NoProfile', '-File', str(ROOT / 'scripts/Write-MxAgileEpochCheckpoint.ps1'),
                                    '-ProjectRoot', str(root or self.root), '-MissionId', MISSION, '-PreserveEvidence'],
                                   capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_fresh_provisioned_epoch_and_handoff_are_local_without_gitignore_or_commit(self):
        head = _git(self.root, 'rev-parse', 'HEAD')
        self.writer()
        self.write('.concord/delegation-handoffs/HANDOFF-local.json', '{}\n')
        self.assertEqual(_git(self.root, 'status', '--porcelain', '--untracked-files=all'), '')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), head)
        self.assertFalse((self.root / '.gitignore').exists())

    def test_replace_lock_and_attempt_evidence_are_local_without_hiding_user_files(self):
        import local_runtime_exclusions as local
        head = _git(self.root, 'rev-parse', 'HEAD')
        local.configure(self.root)
        runtime = {'.concord/epoch-publish.lock': 'epoch_publish_lock',
                   '.concord/atomic-replace-attempts/00000000000000000000000000000001-epoch.jsonl': 'atomic_replace_diagnostic'}
        for path, owner in runtime.items():
            self.write(path, '{}\n')
            self.assertEqual(local.classification(path), owner)
            _git(self.root, 'check-ignore', '--quiet', '--', path)
            self.assertEqual(_git(self.root, 'ls-files', '--', path), '')
        self.assertEqual(_git(self.root, 'status', '--porcelain', '--untracked-files=all'), '')
        for path in ('.concord/user-notes.txt', '.concord/epoch-publish.lock.backup',
                     '.concord/atomic-replace-attempts-user.txt'):
            self.write(path, 'user work\n')
            self.assertIsNone(local.classification(path))
            self.assertIn(path, _git(self.root, 'status', '--porcelain', '--untracked-files=all'))
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), head)
        self.assertFalse((self.root / '.gitignore').exists())

    def test_tracked_publish_lock_collision_remains_fail_closed(self):
        import local_runtime_exclusions as local
        path = '.concord/epoch-publish.lock'
        self.write(path, 'tracked collision\n')
        _git(self.root, 'add', '-f', path)
        before = _git(self.root, 'write-tree')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_OWNERSHIP_UNSAFE'):
            local.configure(self.root)
        self.assertEqual(_git(self.root, 'write-tree'), before)
        self.assertEqual((self.root / path).read_text(), 'tracked collision\n')

    def test_tracked_attempt_evidence_is_not_silently_untracked(self):
        import local_runtime_exclusions as local
        path = '.concord/atomic-replace-attempts/00000000000000000000000000000001-epoch.jsonl'
        self.write(path, '{}\n')
        _git(self.root, 'add', '-f', path)
        before = _git(self.root, 'write-tree')
        result = local.configure(self.root)
        self.assertEqual(result['state'], 'TRACKED_RUNTIME')
        self.assertIn(path, result['tracked_runtime'])
        self.assertEqual(_git(self.root, 'write-tree'), before)
        _git(self.root, 'ls-files', '--error-unmatch', path)

    def test_managed_exclusion_is_idempotent_and_preserves_unowned_entries(self):
        self.writer()
        import local_runtime_exclusions as local
        result = local.configure(self.root)
        exclude = Path(result['exclude_path'])
        exclude.write_bytes(exclude.read_bytes() + b'# developer-owned\n/local-cache/\n')
        snapshot = exclude.read_bytes()
        self.assertEqual(local.configure(self.root)['state'], 'CONFIGURED')
        self.assertEqual(exclude.read_bytes(), snapshot)
        for pattern in local.PATTERNS:
            self.assertEqual(exclude.read_text().splitlines().count(pattern), 1)

    def test_tracked_concord_project_artifact_remains_visible_when_modified(self):
        self.writer()
        self.write('.concord/project-decision.md', 'tracked project knowledge\n')
        _git(self.root, 'add', '.concord/project-decision.md')
        _git(self.root, 'commit', '-qm', 'tracked Concord artifact')
        self.write('.concord/project-decision.md', 'modified project knowledge\n')
        self.assertIn('.concord/project-decision.md', _git(self.root, 'status', '--porcelain'))
        _git(self.root, 'ls-files', '--error-unmatch', '.concord/project-decision.md')

    def test_linked_worktree_gets_local_epoch_without_changing_the_other_checkpoint(self):
        self.writer()
        epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        linked = self.root / 'linked'
        _git(self.root, 'worktree', 'add', '-qb', 'local-concord-linked', str(linked), 'HEAD')
        self.writer(linked)
        handoff = linked / '.concord/delegation-handoffs/HANDOFF-local.json'
        handoff.parent.mkdir(parents=True)
        handoff.write_text('{}\n')
        self.assertEqual(_git(linked, 'status', '--porcelain', '--untracked-files=all'), '')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), epoch)
        _git(self.root, 'worktree', 'remove', '--force', str(linked))

    def test_already_tracked_runtime_is_reported_not_silently_untracked(self):
        _git(self.root, 'add', '.concord/context-epoch.yaml')
        _git(self.root, 'commit', '-qm', 'legacy tracked runtime')
        import local_runtime_exclusions as local
        result = local.configure(self.root)
        self.assertEqual(result['state'], 'TRACKED_RUNTIME')
        self.assertIn('.concord/context-epoch.yaml', result['tracked_runtime'])
        _git(self.root, 'ls-files', '--error-unmatch', '.concord/context-epoch.yaml')


class HeadTransitionTests(GuardFixture):
    """RF-RICK-01: authorized pull changed HEAD but left the operational epoch stale."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(GUARD_DIR))
        import head_transition
        self.transition = head_transition
        self.set_wave('implementing')
        self.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        _git(self.root, 'config', 'user.name', 't')
        _git(self.root, 'config', 'user.email', 't@example.invalid')
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-qm', 'authorize implementing fixture')
        self.resync()
        self.original_epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()

    def branch_commit(self, text='remote', conflict=False):
        base = _git(self.root, 'branch', '--show-current')
        _git(self.root, 'checkout', '-qb', 'incoming')
        self.write('payload.txt', text + '\n')
        _git(self.root, 'add', 'payload.txt')
        _git(self.root, 'commit', '-qm', 'incoming change')
        target = _git(self.root, 'rev-parse', 'HEAD')
        _git(self.root, 'checkout', '-q', base)
        if conflict:
            self.write('payload.txt', 'local\n')
            _git(self.root, 'add', 'payload.txt')
            _git(self.root, 'commit', '-qm', 'local change')
            self.resync()
            self.original_epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        return target

    def assert_allowed(self):
        verdict = self.transition.guard.delivery_authorization(self.transition.guard.load_project_facts(self.root), 'IMPLEMENTATION_WRITE')
        self.assertEqual(verdict['verdict'], 'pass', verdict['must_findings'])

    def test_R1_conflict_free_pull_advances_epoch_and_allows_next_write(self):
        target = self.branch_commit()
        self.write('local-only.txt', 'local independent change\n')
        _git(self.root, 'add', 'local-only.txt')
        _git(self.root, 'commit', '-qm', 'local independent change')
        self.resync()
        self.original_epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        _git(self.root, 'remote', 'add', 'fixture-origin', str(self.root))
        result = self.transition.execute(self.root, ['pull', '--no-rebase', 'fixture-origin', 'incoming'], 'RUN-rick-r1')
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertIn(target, _git(self.root, 'show', '-s', '--format=%P', 'HEAD').split())
        self.assertNotEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        import run_events
        events = run_events.read_events(self.root)['events']
        for event_type in ('lifecycle_resync_started', 'lifecycle_resync_completed'):
            self.assertEqual(sum(event['event_type'] == event_type for event in events), 1)
        self.assert_allowed()

    def test_conflict_free_merge_creates_commit_and_advances_epoch_without_manual_resync(self):
        target = self.branch_commit()
        old = _git(self.root, 'rev-parse', 'HEAD')
        result = self.transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], 'RUN-merge-commit')
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'show', '-s', '--format=%P', 'HEAD').split(), [old, target])
        self.assertNotEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assert_allowed()

    def test_writer_audit_works_in_windows_powershell_and_pwsh_with_empty_wave(self):
        import run_events
        self.write_yaml('planning/lifecycle/process-state.yaml', {'waves': {}})
        for shell in ('powershell.exe', 'pwsh'):
            if not shutil.which(shell):
                self.skipTest(shell + ' unavailable')
            completed = subprocess.run([shell, '-NoProfile', '-File', str(ROOT / 'scripts/Write-MxAgileEpochCheckpoint.ps1'),
                                        '-ProjectRoot', str(self.root), '-MissionId', MISSION, '-PreserveEvidence'],
                                       capture_output=True, text=True, timeout=60)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertNotIn('NameError', completed.stderr)
            outcome = json.loads(next(line for line in completed.stdout.splitlines() if line.startswith('{')))
            self.assertEqual(outcome['audit'], {'started': 'RECORDED', 'completed': 'RECORDED'})
        events = run_events.read_events(self.root)
        self.assertGreaterEqual(events['total_valid'], 4)
        self.assertFalse(list((self.root / '.concord').glob('*.tmp')))

    def test_transition_preserves_failed_evidence_but_invalidates_old_verified_claims(self):
        checkpoint = yaml.safe_load(self.original_epoch)
        checkpoint.update(verified=['old-head assertion'], failed=['known failure'], unverified=['unknown'])
        self.write_yaml('.concord/context-epoch.yaml', checkpoint)
        target = self.branch_commit()
        self.transition.execute(self.root, ['merge', '--ff-only', target], 'RUN-evidence-stale')
        actual = yaml.safe_load((self.root / '.concord/context-epoch.yaml').read_text())
        self.assertEqual(actual['verified'], [])
        self.assertEqual(actual['failed'], ['known failure'])
        self.assertIn('old-head assertion', actual['unverified'])
        self.assertIn('unknown', actual['unverified'])

    def test_cherry_pick_attests_only_the_bound_target(self):
        target = self.branch_commit()
        result = self.transition.execute(self.root, ['cherry-pick', target], 'RUN-cherry-target')
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual((self.root / 'payload.txt').read_text(), 'remote\n')
        self.assert_allowed()

    def test_rebase_attests_rewritten_head(self):
        target = self.branch_commit()
        self.write('local-only.txt', 'local\n')
        _git(self.root, 'add', 'local-only.txt')
        _git(self.root, 'commit', '-qm', 'local change')
        self.resync()
        result = self.transition.execute(self.root, ['rebase', target], 'RUN-rebase-target')
        self.assertEqual(result['state'], 'COMPLETED')
        _git(self.root, 'merge-base', '--is-ancestor', target, 'HEAD')
        self.assert_allowed()

    def test_interrupt_after_atomic_checkpoint_uses_exact_write_ahead_receipt(self):
        from unittest.mock import patch
        target = self.branch_commit()
        save = self.transition._save
        failed = False
        def interrupt(root, record):
            nonlocal failed
            if record['state'] == 'COMPLETED' and not failed:
                failed = True
                raise OSError('fixture interruption after checkpoint replacement')
            save(root, record)
        with patch.object(self.transition, '_save', side_effect=interrupt):
            with self.assertRaises(OSError):
                self.transition.execute(self.root, ['merge', '--ff-only', target], 'RUN-atomic-interrupt')
        record = self.transition.status(self.root)
        self.assertEqual(record['state'], 'RESYNC_REQUIRED')
        before_resume = (self.root / '.concord/context-epoch.yaml').read_bytes()
        result = self.transition.resume(self.root, record['transition_id'])
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(result['epoch_audit'], 'NOT_OBSERVABLE')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), before_resume)
        self.assert_allowed()

    def test_repeated_post_resync_is_idempotent_without_new_epoch_or_audit(self):
        target = self.branch_commit()
        result = self.transition.execute(self.root, ['merge', '--ff-only', target], 'RUN-repeat-resync')
        snapshot = {path.relative_to(self.root): path.read_bytes() for path in (self.root / '.mxagile/state/runs').glob('*.json*')}
        epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        repeated = self.transition.resume(self.root, result['transition_id'])
        self.assertEqual(repeated['state'], 'ALREADY_COMPLETED')
        self.assertFalse(repeated['epoch_advanced'])
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), epoch)
        self.assertEqual({path.relative_to(self.root): path.read_bytes() for path in (self.root / '.mxagile/state/runs').glob('*.json*')}, snapshot)
        self.assert_allowed()

    def test_writer_audit_failure_reports_successful_checkpoint_separately(self):
        self.write('.mxagile/tools/control-plane/run_events.py', 'raise SystemExit(2)\n')
        completed = subprocess.run(['powershell.exe' if os.name == 'nt' else 'pwsh', '-NoProfile', '-File', str(ROOT / 'scripts/Write-MxAgileEpochCheckpoint.ps1'),
                                    '-ProjectRoot', str(self.root), '-MissionId', MISSION, '-PreserveEvidence'],
                                   capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        outcome = json.loads(next(line for line in completed.stdout.splitlines() if line.startswith('{')))
        self.assertEqual(outcome['checkpoint_state'], 'WRITTEN')
        self.assertEqual(outcome['audit'], {'started': 'UNAVAILABLE', 'completed': 'UNAVAILABLE'})
        self.assertTrue((self.root / '.concord/context-epoch.yaml').is_file())
        self.assertFalse(list((self.root / '.concord').glob('*.tmp')))

    def test_R2_conflicting_merge_never_finalizes_epoch(self):
        target = self.branch_commit(conflict=True)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', '--no-edit', target], 'RUN-rick-r2')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assertEqual(self.transition.status(self.root)['state'], 'TRANSITION_INCOMPLETE')
        verdict = self.transition.guard.delivery_authorization(self.transition.guard.load_project_facts(self.root), 'IMPLEMENTATION_WRITE')
        self.assertIn('HEAD_TRANSITION_INCOMPLETE', self.codes(verdict))

    def test_R3_aborted_merge_does_not_advance_epoch(self):
        target = self.branch_commit(conflict=True)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', target], 'RUN-rick-r3')
        record = self.transition.status(self.root)
        result = self.transition.abort(self.root, record['transition_id'])
        self.assertEqual(result['state'], 'ABORTED')
        self.assertFalse(result['epoch_advanced'])
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assert_allowed()

    def test_raw_abort_does_not_falsely_restore_write_authority(self):
        target = self.branch_commit(conflict=True)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', target], 'RUN-raw-abort')
        _git(self.root, 'merge', '--abort')
        verdict = self.transition.guard.delivery_authorization(self.transition.guard.load_project_facts(self.root), 'IMPLEMENTATION_WRITE')
        self.assertIn('HEAD_TRANSITION_INCOMPLETE', self.codes(verdict))
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)

    def test_rebase_conflict_abort_is_bound_even_while_head_is_detached(self):
        target = self.branch_commit(conflict=True)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['rebase', target], 'RUN-rebase-conflict')
        record = self.transition.status(self.root)
        self.assertEqual(record['state'], 'TRANSITION_INCOMPLETE')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.transition.abort(self.root, record['transition_id'])
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assert_allowed()

    def test_unexpected_merge_tree_is_not_attested_even_with_matching_parents(self):
        target = self.branch_commit()
        hook = self.root / '.git/hooks/post-merge'
        hook.write_text(
            '#!/bin/sh\nset -e\nprintf "unexpected\\n" > foreign.txt\ngit add foreign.txt\n'
            'tree=$(git write-tree)\nset -- $(git show -s --format=%P HEAD)\n'
            'replacement=$(printf "unexpected merge\\n" | git commit-tree "$tree" -p "$1" -p "$2")\n'
            'git update-ref -m "$GIT_REFLOG_ACTION: unexpected merge" HEAD "$replacement"\n',
            encoding='utf-8')
        hook.chmod(0o755)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], 'RUN-unexpected-tree')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        record = self.transition.status(self.root)
        self.assertEqual(record['state'], 'TRANSITION_INCOMPLETE')
        self.assertEqual(record['failure'], 'UNEXPECTED_HEAD_CHANGE')
        self.assertIn(record['transition_id'], record['post_reflog'])
        self.assertEqual(_git(self.root, 'show', '-s', '--format=%P', 'HEAD').split(), [record['base']['head'], target])

    def test_missing_git_attestation_capability_blocks_before_head_changes(self):
        from unittest.mock import patch
        target = self.branch_commit()
        original = self.transition.git
        def legacy_git(root, *args, **kwargs):
            return 'git version 2.30.0' if args == ('--version',) else original(root, *args, **kwargs)
        head = _git(self.root, 'rev-parse', 'HEAD')
        with patch.object(self.transition, 'git', side_effect=legacy_git):
            with self.assertRaisesRegex(self.transition.TransitionError, 'HEAD_TRANSITION_GIT_UNSUPPORTED'):
                self.transition.execute(self.root, ['merge', target], 'RUN-unsupported-git')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), head)
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assertFalse(self.transition.status(self.root))

    def test_dirty_git_state_cannot_start_a_transition(self):
        target = self.branch_commit()
        self.write('planning/execution-waves.md', 'uncommitted state\n')
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', target], 'RUN-dirty-base')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assertFalse(self.transition.status(self.root))

    def test_R4_unexpected_external_head_remains_stale(self):
        target = self.branch_commit()
        _git(self.root, 'merge', '--ff-only', target)
        verdict = self.transition.guard.delivery_authorization(self.transition.guard.load_project_facts(self.root), 'IMPLEMENTATION_WRITE')
        self.assertIn('HEAD_STALE', self.codes(verdict))
        with self.assertRaises(self.transition.TransitionError):
            self.transition.execute(self.root, ['merge', target], 'RUN-rick-r4')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)

    def test_R6_linked_worktree_advances_only_own_epoch(self):
        target = self.branch_commit()
        linked = self.root / 'linked'
        _git(self.root, 'worktree', 'add', '-qb', 'linked-fixture', str(linked), 'HEAD')
        shutil.copytree(self.root / '.concord', linked / '.concord')
        linked_epoch = yaml.safe_load((linked / '.concord/context-epoch.yaml').read_text())
        linked_epoch['repository']['branch'] = 'linked-fixture'
        (linked / '.concord/context-epoch.yaml').write_text(yaml.safe_dump(linked_epoch), encoding='utf-8')
        result = self.transition.execute(linked, ['merge', '--ff-only', target], 'RUN-rick-r6')
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        self.assertNotEqual((linked / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        _git(self.root, 'worktree', 'remove', '--force', str(linked))

    def test_R7_audit_failure_is_separate_from_lifecycle_completion(self):
        from unittest.mock import patch
        target = self.branch_commit()
        with patch.object(self.transition, 'append_event', side_effect=OSError('fixture audit unavailable')):
            result = self.transition.execute(self.root, ['merge', '--ff-only', target], 'RUN-rick-r7')
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(result['audit_started'], 'UNAVAILABLE')
        self.assertEqual(result['audit_completed'], 'UNAVAILABLE')
        self.assert_allowed()

    def test_interrupted_post_resync_is_bound_and_not_generic_head_adoption(self):
        from unittest.mock import patch
        target = self.branch_commit()
        with patch.object(self.transition, '_finish', side_effect=self.transition.TransitionError('fixture interruption')):
            with self.assertRaises(self.transition.TransitionError):
                self.transition.execute(self.root, ['merge', '--ff-only', target], 'RUN-interrupted')
        record = self.transition.status(self.root)
        self.assertEqual(record['state'], 'RESYNC_REQUIRED')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), self.original_epoch)
        with self.assertRaises(self.transition.TransitionError):
            self.transition.resume(self.root, 'HEADTX-' + 'f' * 32)
        result = self.transition.resume(self.root, record['transition_id'])
        self.assertEqual(result['state'], 'COMPLETED')
        self.assert_allowed()


if __name__ == "__main__":
    unittest.main()
