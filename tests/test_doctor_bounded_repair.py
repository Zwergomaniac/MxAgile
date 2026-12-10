"""Anonymized eight-Requirement reality and fail-closed bounded recovery matrix."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

from test_control_plane_guard import GuardFixture, _git

CP = Path(__file__).resolve().parents[1] / 'experiments' / 'control-plane'
sys.path.insert(0, str(CP))
import doctor_repair as repair
import enforcement

RUN = 'RUN-bounded-repair'
IDS = ('REQ-003', 'REQ-025', 'REQ-026', 'REQ-027', 'REQ-034', 'REQ-040', 'REQ-042', 'REQ-043')


class BoundedRepairTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        self.original = {}
        for identity in IDS:
            relative = f'requirements/{identity}.yml'
            self.write(relative, f'ID: {identity}\ntitle: Anonymized requirement\ndescription: Fixture authority\nstatus: accepted\n')
            self.original[relative] = (self.root / relative).read_bytes()
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-qm', 'valid requirement baseline')
        self.resync()
        self.env = mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': RUN})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.actor_scope = repair.execution_scope(self.root, RUN, self.proof('tool-REQ-003'))
        self.actor_scope.__enter__()
        self.addCleanup(self.actor_scope.__exit__, None, None, None)

    def proof(self, tool_id):
        from execution_identity import ExecutionIdentity, IdentityRequest
        request = IdentityRequest(str(self.root), RUN, 'synthetic-main', tool_id, 'Write', '0' * 64)
        return ExecutionIdentity(request, 'MAIN', 'synthetic-runtime', 'synthetic-main-execution')

    def corrupt(self, paths=None):
        paths = list(paths or [next(iter(self.original))])
        # A legacy/batch host write exposed eight candidates before the bug materialized.
        for relative in paths:
            before = (self.root / relative).read_bytes()
            invalid = before.replace(b'status: accepted', b'status: ambiguous')
            with repair.execution_scope(self.root, RUN, self.proof('tool-' + Path(relative).stem)):
                repair.record_write(self.root, relative, RUN, repair.sha(invalid), 'tool-' + Path(relative).stem)
        for relative in paths:
            path = self.root / relative
            path.write_bytes(path.read_bytes().replace(b'status: accepted', b'status: ambiguous'))
            repair.attest_write(self.root, relative, RUN, 'tool-' + Path(relative).stem)
        return paths

    def plan(self, paths=None):
        return repair.propose(self.root, RUN, affected_paths=paths)

    def authorize(self, proposal=None):
        proposal = proposal or self.plan()
        return repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])

    def execute(self, proposal=None):
        proposal = proposal or self.plan()
        self.authorize(proposal)
        return repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])

    def pending_inventory(self):
        _git(self.root, 'update-index', '--index-version=2')
        relative = 'planning/ui-inventory/PAGE-CUSTODY.yaml'
        candidate = b'page_id: PAGE-CUSTODY\nsource_mockup: input-resources/ui-ux/fixture.html\npurpose: Observed fixture only\n'
        with repair.execution_scope(self.root, RUN, self.proof('tool-pending-inventory')):
            repair.record_write(self.root, relative, RUN, repair.sha(candidate), 'tool-pending-inventory',
                                host_session_id='synthetic-main')
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(candidate.replace(b'\n', b'\r\n'))
        # Existing Source17 journals have a shared Git snapshot, without per-write identity.
        journal = repair._json(self.root, repair.JOURNAL_PATH)
        for key in ('identity', 'run_id', 'binding'):
            journal['writes'][relative].pop(key, None)
        repair._save(self.root, repair.JOURNAL_PATH, journal)
        return relative, journal

    def change_index_representation(self):
        before = repair.identity(self.root)
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')
        _git(self.root, 'update-index', '--index-version=4')
        after = repair.identity(self.root)
        self.assertNotEqual(before['index_sha256'], after['index_sha256'])
        self.assertEqual({k: v for k, v in before.items() if k != 'index_sha256'},
                         {k: v for k, v in after.items() if k != 'index_sha256'})
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')
        return after

    def test_index_drift_preserves_pending_and_attests_only_new_independent_write(self):
        relative, before = self.pending_inventory()
        old_bytes = (self.root / relative).read_bytes()
        current = self.change_index_representation()
        other = list(self.original)[1]
        candidate = self.original[other].replace(b'Anonymized requirement', b'Independent fixture requirement')
        with repair.execution_scope(self.root, RUN, self.proof('tool-independent')):
            repair.record_write(self.root, other, RUN, repair.sha(candidate), 'tool-independent',
                                host_session_id='synthetic-main')
        after = repair._json(self.root, repair.JOURNAL_PATH)
        self.assertIn(relative, after['writes'])
        old_entry = after['writes'][relative]
        self.assertEqual({k: old_entry[k] for k in before['writes'][relative]}, before['writes'][relative])
        self.assertEqual(old_entry['identity'], before['identity'])
        self.assertEqual(after['identity'], current)
        self.assertEqual(after['writes'][other]['identity'], current)
        (self.root / other).write_bytes(candidate)
        repair.attest_write(self.root, other, RUN, 'tool-independent')
        self.assertEqual(repair._json(self.root, repair.JOURNAL_PATH)['writes'][other]['ownership_state'], 'ATTESTED_HOST_WRITE')
        self.assertEqual((self.root / relative).read_bytes(), old_bytes)
        with self.assertRaises(repair.RepairError):
            repair.attest_write(self.root, relative, RUN, 'tool-pending-inventory')

    def test_pending_same_target_after_index_drift_denied_without_journal_loss(self):
        relative, _ = self.pending_inventory()
        raw = (self.root / repair.JOURNAL_PATH).read_bytes()
        self.change_index_representation()
        with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
            repair.record_write(self.root, relative, RUN, repair.sha(b'next candidate'), 'tool-next')
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), raw)

    def test_meaningful_context_drift_denied_without_erasing_pending(self):
        relative, before = self.pending_inventory()
        raw = (self.root / repair.JOURNAL_PATH).read_bytes()
        fingerprint = repair.sha((self.root / relative).read_bytes())
        for field in ('project_root', 'git_dir', 'branch', 'head'):
            changed = {**before['identity'], field: 'different-' + field}
            with self.subTest(field=field), mock.patch.object(repair, 'identity', return_value=changed):
                with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
                    repair.record_write(self.root, relative, RUN, fingerprint, 'tool-other')
            self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), raw)
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': 'RUN-other-session'}):
            with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
                repair.record_write(self.root, relative, 'RUN-other-session', fingerprint, 'tool-other')
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), raw)
        with mock.patch.object(repair, '_binding', return_value={**before['binding'], 'wave_id': 'W99'}):
            with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
                repair.record_write(self.root, relative, RUN, fingerprint, 'tool-other')
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), raw)

    def legacy_process_write(self):
        relative = 'planning/lifecycle/process-state.yaml'
        before = (self.root / relative).read_bytes()
        candidate = before + b'# initial own process observation\r\n'
        payload = {'session_id': 'legacy-first-session', 'tool_use_id': 'tool-legacy-first',
                   'tool_name': 'Write', 'tool_input': {'path': str(self.root / relative),
                                                      'file_text': candidate.decode('utf-8')}}
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': ''}), repair.execution_scope(self.root, RUN, None):
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'allow', result)
            (self.root / relative).write_bytes(candidate)
            enforcement.observe_canonical_write(self.root, {**payload, 'hook_event_name': 'PostToolUse'})
        entry = copy.deepcopy(repair._json(self.root, repair.JOURNAL_PATH)['writes'][relative])
        self.assertEqual(entry['execution_identity']['execution_role'], 'UNKNOWN')
        self.assertEqual(entry['ownership_state'], 'ATTESTED_HOST_WRITE')
        return relative, candidate, payload, entry

    def test_fresh_legacy_host_forward_process_write_preserves_initial_snapshot(self):
        _git(self.root, 'update-index', '--index-version=2')
        relative, current, previous_call, original = self.legacy_process_write()
        self.change_index_representation()
        payload = {'session_id': 'legacy-fresh-session', 'tool_use_id': 'tool-legacy-forward',
                   'tool_name': 'Edit', 'tool_input': {'path': str(self.root / relative),
                                                     'old_str': 'phase: ready', 'new_str': 'phase: implementing'}}
        candidate = current.replace(b'phase: ready', b'phase: implementing')
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': ''}), repair.execution_scope(self.root, RUN, None):
            self.assertEqual(enforcement._prevalidate_candidate(self.root, payload)['decision'], 'prevalidated')
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'allow', result)
            pending = repair._json(self.root, repair.JOURNAL_PATH)['writes'][relative]
            self.assertEqual(pending['ownership_state'], 'PENDING_HOST_WRITE')
            self.assertNotEqual(pending['write_id'], original['write_id'])
            self.assertEqual(pending['run_id'], repair.technical_run(self.root, payload['session_id']))
            self.assertEqual(pending['execution_identity'], {'execution_role': 'UNKNOWN', 'attestation': 'NOT_OBSERVABLE'})
            for key in ('mission_before_content_b64', 'mission_before_sha256', 'head_sha256', 'initial_file_clean'):
                self.assertEqual(pending[key], original[key])
            self.assertEqual(pending['initial_context'], {key: original[key] for key in ('identity', 'run_id', 'binding')})
            self.assertEqual(repair.decode(pending['before_content_b64']), current)
            with self.assertRaisesRegex(repair.RepairError, 'HOST_WRITE_NOT_ATTESTED'):
                enforcement.observe_canonical_write(self.root, {**previous_call, 'hook_event_name': 'PostToolUse'})
            with self.assertRaisesRegex(repair.RepairError, 'HOST_WRITE_NOT_ATTESTED'):
                enforcement.observe_canonical_write(self.root, {**payload, 'hook_event_name': 'PostToolUse'})
            (self.root / relative).write_bytes(candidate)
            enforcement.observe_canonical_write(self.root, {**payload, 'hook_event_name': 'PostToolUse'})
            attested = repair._json(self.root, repair.JOURNAL_PATH)['writes'][relative]
            self.assertEqual(attested['ownership_state'], 'ATTESTED_HOST_WRITE')
            self.assertEqual(attested['authorized_sha256'], repair.sha(candidate))

    def test_legacy_forward_requires_current_callback_and_unchanged_owned_bytes(self):
        relative, current, previous_call, original = self.legacy_process_write()
        journal = (self.root / repair.JOURNAL_PATH).read_bytes()
        fresh_run = repair.technical_run(self.root, 'legacy-fresh-session')
        payload = {'session_id': 'legacy-fresh-session', 'tool_use_id': 'tool-legacy-forward',
                   'tool_name': 'Edit', 'tool_input': {'path': str(self.root / relative),
                                                     'old_str': 'phase: ready', 'new_str': 'phase: implementing'}}
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': original['run_id']}), repair.execution_scope(self.root, RUN, None):
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'deny', result)
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), journal)
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': 'RUN-other-current-snapshot'}), repair.execution_scope(self.root, RUN, None):
            with self.assertRaisesRegex(repair.RepairError, 'RUN_NOT_ATTESTED'):
                repair.record_write(self.root, relative, fresh_run, repair.sha(current), 'tool-legacy-forward',
                                    host_session_id='legacy-fresh-session')
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': fresh_run}), repair.execution_scope(self.root, RUN, None):
            with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
                repair.record_write(self.root, relative, fresh_run, repair.sha(current), 'tool-legacy-forward')
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': ''}), repair.execution_scope(self.root, RUN, None):
            invalid = {**payload, 'tool_input': {**payload['tool_input'], 'new_str': 'invalid-phase'}}
            self.assertEqual(enforcement.decide(self.root, invalid)['decision'], 'deny')
            (self.root / relative).write_bytes(current + b'# foreign observation\r\n')
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'deny', result)
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), journal)

    def test_stale_attested_entry_cannot_borrow_new_index_snapshot(self):
        _git(self.root, 'update-index', '--index-version=2')
        relative = self.corrupt()[0]
        original = copy.deepcopy(repair._json(self.root, repair.JOURNAL_PATH))
        self.change_index_representation()
        other = list(self.original)[1]
        repair.record_write(self.root, other, RUN, repair.sha(self.original[other]), 'tool-independent')
        after = repair._json(self.root, repair.JOURNAL_PATH)
        self.assertIn(relative, after['writes'])
        self.assertEqual(after['writes'][relative], original['writes'][relative])
        with self.assertRaisesRegex(repair.RepairError, 'HOST_WRITE_NOT_ATTESTED'):
            repair.attest_write(self.root, relative, RUN, 'tool-' + Path(relative).stem)
        self.assertFalse(repair.proposal_available(enforcement.guard.load_project_facts(self.root)))
        with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
            self.plan([relative])

    def test_same_target_foreign_bytes_and_session_cannot_be_recaptured(self):
        relative = list(self.original)[0]
        raw = self.original[relative]
        repair.record_write(self.root, relative, RUN, repair.sha(raw), 'tool-REQ-003', host_session_id='synthetic-main')
        repair.attest_write(self.root, relative, RUN, 'tool-REQ-003')
        journal = (self.root / repair.JOURNAL_PATH).read_bytes()
        with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
            repair.record_write(self.root, relative, RUN, repair.sha(raw), 'tool-next', host_session_id='foreign-session')
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), journal)
        (self.root / relative).write_bytes(raw + b'# foreign edit\n')
        with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
            repair.record_write(self.root, relative, RUN, repair.sha(raw), 'tool-next', host_session_id='synthetic-main')
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), journal)

    def test_reauthorization_requires_still_live_shared_capability(self):
        import bounded_authorization as authorization
        self.corrupt()
        proposal = self.plan()
        granted = self.authorize(proposal)
        repeated = self.authorize(proposal)
        self.assertEqual(repeated['authorization_status'], 'ALREADY_AUTHORIZED')
        authorization.revoke(self.root, proposal['repair_id'], granted['capability_hash'])
        with self.assertRaises(ValueError):
            self.authorize(proposal)
        self.assertFalse(repair.status(self.root)['authorization_open'])

    def test_unknown_requires_exact_typed_human_approval(self):
        from bounded_authorization import HostApproval
        self.corrupt()
        proposal = self.plan()
        with repair.execution_scope(self.root, RUN, None):
            with self.assertRaisesRegex(repair.RepairError, 'REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED'):
                self.authorize(proposal)
            with self.assertRaisesRegex(repair.RepairError, 'HUMAN_AUTHORIZATION_NOT_MATERIALIZED'):
                repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'],
                    human_approval={'source': 'agent-claimed-human', 'event_id': 'fake'})
            repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'],
                human_approval=HostApproval(proposal['repair_id'], proposal['proposal_hash'], 'synthetic-host', 'human-fixture'))
            result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS', result)

    def test_child_cannot_borrow_human_repair_authority(self):
        from bounded_authorization import HostApproval
        from execution_identity import ExecutionIdentity
        self.corrupt()
        proposal = self.plan()
        main = self.proof('tool-child-fixture')
        child = ExecutionIdentity(main.request, 'SUBAGENT', 'synthetic-runtime', 'synthetic-child',
                                  parent_session_id='synthetic-main', delegation_id='fixture-delegation')
        with repair.execution_scope(self.root, RUN, child):
            with self.assertRaisesRegex(repair.RepairError, 'REPAIR_SUBAGENT_DENIED'):
                repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'],
                    human_approval=HostApproval(proposal['repair_id'], proposal['proposal_hash'], 'synthetic-host', 'human-fixture'))
        self.assertFalse(repair.status(self.root)['authorization_open'])

    def hook(self, name, data):
        from execution_identity import ExecutionIdentity
        evidence = enforcement.HostBoundaryEvidence(attest_execution_identity=lambda request:
            ExecutionIdentity(request, 'MAIN', 'synthetic-runtime', 'synthetic-main-execution'))
        return enforcement.decide(self.root, {'session_id': 'synthetic-main', 'tool_use_id': 'tool-hook',
            'tool_name': name, 'tool_input': data}, evidence=evidence)

    def test_r1_cap_eight_own_status_hunks_restore_without_reconciliation(self):
        self.corrupt(list(self.original))
        before = enforcement.guard.load_project_facts(self.root)
        self.assertEqual(before.doctor_compatibility, 'BLOCKED')
        self.assertEqual(len([d for d in before.doctor_diagnostics if d['category'] == 'AUTHORITY_CONFLICT']), 8)
        proposal = self.plan()
        self.assertEqual(set(proposal['affected_entities']), set(IDS))
        self.assertTrue(all(len(op['hunks']) == 1 for op in proposal['repair_operations']))
        blocked = self.hook('Edit', {'file_path': str(self.root / 'requirements/REQ-003.yml'), 'old_string': 'ambiguous', 'new_string': 'accepted'})
        self.assertEqual(blocked['decision'], 'deny')
        result = self.execute(proposal)
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(result['state'], 'REPAIR_VERIFIED')
        self.assertNotEqual(result['doctor_after']['compatibility'], 'BLOCKED')
        for relative, raw in self.original.items():
            self.assertEqual((self.root / relative).read_bytes(), raw)
        self.assertFalse(repair.status(self.root)['authorization_open'])
        self.assertNotIn('DOCTOR_BLOCKED', {d['code'] for d in enforcement.guard.delivery_authorization(enforcement.guard.load_project_facts(self.root), 'DELIVERY_WRITE')['must_findings']})

    def test_r2_foreign_unstaged_after_own_write_rejects_file_restore(self):
        self.corrupt()
        path = self.root / next(iter(self.original))
        path.write_bytes(path.read_bytes() + b'# foreign unstaged change\n')
        with self.assertRaisesRegex(repair.RepairError, 'OWNERSHIP_NOT_PROVEN'):
            self.plan()

    def test_r3_extra_unaffected_path_rejected(self):
        paths = self.corrupt([next(iter(self.original))])
        with self.assertRaisesRegex(repair.RepairError, 'SCOPE_VIOLATION'):
            self.plan(paths + [list(self.original)[1]])

    def test_r4_authorization_expires_when_before_hash_changes(self):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        path = self.root / next(iter(self.original))
        path.write_bytes(path.read_bytes() + b'# changed after authorization\n')
        with self.assertRaisesRegex(repair.RepairError, 'PRECONDITION_CHANGED'):
            repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertFalse(repair.status(self.root)['authorization_open'])

    def test_r5_human_decision_and_unattested_authority_remain_blocked(self):
        self.corrupt()
        proposal = self.plan()
        for recovery_class in ('HUMAN_DECISION_REQUIRED', 'COMPLETE_REQUIRED_COMPANION_ARTIFACT'):
            tampered = copy.deepcopy(proposal)
            tampered['recovery_class'] = recovery_class
            with self.assertRaises(repair.RepairError):
                repair.validate_proposal(self.root, RUN, tampered)
        semantic = copy.deepcopy(proposal)
        semantic['repair_operations'][0]['after_content_b64'] = repair.encode(self.original[semantic['affected_paths'][0]].replace(b'accepted', b'draft'))
        with self.assertRaises(repair.RepairError):
            repair.validate_proposal(self.root, RUN, semantic)

    def test_r6_other_preexisting_blocker_remains_doctor_blocked(self):
        self.write('requirements/REQ-099.yml', 'ID: REQ-099\ntitle: Other\ndescription: Other authority\nstatus: ambiguous\n')
        self.corrupt()
        result = self.execute()
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(result['doctor_after']['compatibility'], 'BLOCKED')
        self.assertEqual(result['project_state'], 'DOCTOR_BLOCKED')
        self.assertTrue(result['remaining_blockers'])

    def test_r7_new_doctor_blocker_reports_regression_and_rolls_back(self):
        self.corrupt()
        original_doctor = repair.doctor
        calls = []
        def report(root):
            value = original_doctor(root)
            if all(b'ambiguous' not in (root / p).read_bytes() for p in self.original):
                value = copy.deepcopy(value)
                value['compatibility'] = 'BLOCKED'
                value['diagnostics'].append({'diagnostic_id': 'NEW-REGRESSION', 'category': 'AUTHORITY_CONFLICT', 'blocking': True, 'source_path': 'requirements/REQ-003.yml'})
                calls.append(True)
            return value
        with mock.patch.object(repair, 'doctor', side_effect=report):
            result = self.execute()
        self.assertTrue(calls)
        self.assertEqual(result['repair_result'], 'REGRESSION')
        self.assertEqual(result['project_state'], 'DOCTOR_BLOCKED')
        self.assertFalse(result['authorization_open'])
        self.assertIn(b'ambiguous', (self.root / next(iter(self.original))).read_bytes())

    def test_r8_evidence_is_local_ignored_structured_and_product_writes_denied(self):
        self.corrupt()
        proposal = self.plan()
        self.assertTrue((self.root / repair.STORE / 'active.json').exists())
        result = repair.record_evidence(self.root, RUN, proposal['repair_id'], {'evidence_refs': ['git:HEAD', 'doctor:AUTHORITY_CONFLICT'], 'classification': 'DOCTOR_BLOCKED_BOUNDED_REPAIR_UNAVAILABLE'})
        self.assertEqual(result['classification'], 'NOT_FOR_COMMIT')
        self.assertEqual(self.hook('Write', {'file_path': str(self.root / repair.STORE / 'active.json'), 'content': '{}'})['decision'], 'deny')
        self.assertEqual(self.hook('Write', {'file_path': str(self.root / '.concord/scratch/hidden-product.js'), 'content': 'product'})['decision'], 'deny')
        self.assertEqual(self.hook('Write', {'file_path': str(self.root / 'product.js'), 'content': 'product'})['decision'], 'deny')

    def test_r9_linked_worktree_cannot_consume_other_worktree_proposal(self):
        self.corrupt()
        proposal = self.plan()
        other = self.root / 'linked-fixture'
        _git(self.root, 'worktree', 'add', '-q', '-b', 'linked-repair', str(other), 'HEAD')
        try:
            self.assertNotEqual(repair.identity(self.root)['git_dir'], repair.identity(other)['git_dir'])
            with self.assertRaises(repair.RepairError):
                repair.validate_proposal(other, RUN, proposal)
            self.assertIn(b'ambiguous', (self.root / next(iter(self.original))).read_bytes())
        finally:
            _git(self.root, 'worktree', 'remove', '--force', str(other))

    def test_r10_active_git_operations_block_repair(self):
        self.corrupt()
        for marker in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'rebase-merge', 'rebase-apply'):
            path = Path(_git(self.root, 'rev-parse', '--absolute-git-dir')) / marker
            if 'rebase' in marker:
                path.mkdir()
            else:
                path.write_text('in-progress', encoding='utf-8')
            try:
                with self.assertRaisesRegex(repair.RepairError, 'GIT_OPERATION_IN_PROGRESS'):
                    self.plan()
            finally:
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink()

    def test_r11_full_file_restore_only_when_initial_file_clean_and_fully_owned(self):
        self.corrupt([next(iter(self.original))])
        proposal = self.plan()
        self.assertTrue(proposal['repair_operations'][0]['file_restore_safe'])
        self.assertEqual(self.execute(proposal)['repair_result'], 'PASS')

    def test_r12_preexisting_hunk_preserved_and_full_file_restore_not_granted(self):
        relative = next(iter(self.original))
        path = self.root / relative
        path.write_bytes(path.read_bytes() + b'# preexisting user hunk\n')
        before = path.read_bytes()
        self.corrupt([relative])
        proposal = self.plan()
        self.assertFalse(proposal['repair_operations'][0]['file_restore_safe'])
        self.assertEqual(proposal['repair_operations'][0]['operation'], 'REVERT_OWN_HUNKS')
        self.assertEqual(self.execute(proposal)['repair_result'], 'PASS')
        self.assertEqual(path.read_bytes(), before)

    def test_r13_second_execution_does_not_mutate_again(self):
        self.corrupt()
        proposal = self.plan()
        self.execute(proposal)
        result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['execution_status'], 'PRECONDITION_ALREADY_SATISFIED')
        self.write('requirements/REQ-099.yml', 'ID: REQ-099\ntitle: Later blocker\ndescription: Other authority\nstatus: ambiguous\n')
        result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(result['project_state'], 'DOCTOR_BLOCKED')

    def test_r14_event_audit_failure_visible_without_falsifying_doctor(self):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        with mock.patch.object(repair, 'append_event', side_effect=OSError('audit unavailable')):
            result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(result['audit_status'], 'UNAVAILABLE')
        self.assertNotEqual(result['doctor_after']['compatibility'], 'BLOCKED')
        self.assertEqual(result['project_state'], 'REPAIR_AUDIT_FAILURE')
        self.assertFalse(result['authorization_open'])

    def test_r15_commit_push_and_bare_restore_are_blocked(self):
        self.corrupt()
        self.authorize()
        for command in ('git commit -am repair', 'git push', 'git restore -- requirements/REQ-003.yml', 'git switch main'):
            result = self.hook('Bash', {'command': command})
            self.assertEqual(result['decision'], 'deny', (command, result))

    def test_proposal_hash_and_expiration_and_run_binding_fail_closed(self):
        self.corrupt()
        proposal = self.plan()
        with self.assertRaises(repair.RepairError):
            repair.authorize(self.root, RUN, proposal['repair_id'], 'unapproved')
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': 'RUN-other'}):
            with self.assertRaises(repair.RepairError):
                repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        with mock.patch.object(repair, 'now', return_value=repair.parse_time(proposal['expires_at']) + 1):
            with self.assertRaises(repair.RepairError):
                repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])

    def test_expired_proposal_preview_reaches_existing_terminal_revocation(self):
        self.corrupt()
        proposal = self.plan()
        args = ['authorize', '--project-root', str(self.root), '--run-id', RUN,
                '--repair-id', proposal['repair_id'], '--proposal-hash', proposal['proposal_hash']]
        state_before = (self.root / repair.STATE_PATH).read_bytes()
        journal_before = (self.root / repair.JOURNAL_PATH).read_bytes()
        artifacts_before = {path: (self.root / path).read_bytes() for path in self.original}
        with mock.patch.object(repair, 'now', return_value=repair.parse_time(proposal['expires_at']) + 1):
            self.assertEqual(repair.status(self.root)['state'], 'REPAIR_PROPOSED')
            self.assertEqual(repair.controlled_call(self.root, args), 'doctor_bounded_repair')
            self.assertEqual((self.root / repair.STATE_PATH).read_bytes(), state_before)
            with self.assertRaisesRegex(repair.RepairError, 'REPAIR_NOT_AUTHORIZED'):
                repair.controlled_call(self.root, ['execute', *args[1:]])
            with self.assertRaisesRegex(repair.RepairError, 'REPAIR_AUTHORIZATION_EXPIRED'):
                self.authorize(proposal)
        terminal = repair.status(self.root)
        self.assertEqual(terminal['state'], 'REPAIR_PRECONDITION_CHANGED')
        self.assertFalse(terminal['authorization_open'])
        self.assertEqual(terminal['audit_status'], 'RECORDED')
        self.assertEqual(terminal['failure_code'], 'REPAIR_AUTHORIZATION_EXPIRED')
        self.assertEqual(terminal['transitions'][-1]['state'], 'REPAIR_PRECONDITION_CHANGED')
        receipt = repair._json(self.root, repair.STORE + '/receipt-' + proposal['repair_id'] + '.json')
        self.assertEqual(receipt, terminal)
        self.assertEqual((self.root / repair.JOURNAL_PATH).read_bytes(), journal_before)
        self.assertEqual({path: (self.root / path).read_bytes() for path in self.original}, artifacts_before)

    def test_expired_proposal_preview_preserves_actor_and_selector_bindings(self):
        from execution_identity import ExecutionIdentity
        self.corrupt()
        proposal = self.plan()
        args = ['authorize', '--project-root', str(self.root), '--run-id', RUN,
                '--repair-id', proposal['repair_id'], '--proposal-hash', proposal['proposal_hash']]
        state_before = (self.root / repair.STATE_PATH).read_bytes()
        proof = self.proof('tool-other-actor')
        foreign = ExecutionIdentity(proof.request, 'MAIN', 'synthetic-runtime', 'synthetic-other-execution')
        child = ExecutionIdentity(proof.request, 'SUBAGENT', 'synthetic-runtime', 'synthetic-child',
                                  parent_session_id='synthetic-main', delegation_id='fixture-delegation')
        with mock.patch.object(repair, 'now', return_value=repair.parse_time(proposal['expires_at']) + 1):
            for actor, code in ((None, 'REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED'),
                                (foreign, 'REPAIR_OWNERSHIP_NOT_PROVEN'), (child, 'REPAIR_SUBAGENT_DENIED')):
                with self.subTest(actor=code), repair.execution_scope(self.root, RUN, actor):
                    with self.assertRaisesRegex(repair.RepairError, code):
                        repair.controlled_call(self.root, args)
            for flag, value, code in (('--run-id', 'RUN-other', 'REPAIR_RUN_NOT_ATTESTED'),
                                      ('--repair-id', 'REPAIR-' + '0' * 32, 'REPAIR_SCOPE_VIOLATION'),
                                      ('--proposal-hash', '0' * 64, 'REPAIR_SCOPE_VIOLATION'),
                                      ('--project-root', str(self.root / 'foreign'), 'REPAIR_SCOPE_VIOLATION')):
                changed = list(args)
                changed[changed.index(flag) + 1] = value
                with self.subTest(selector=flag), self.assertRaisesRegex(repair.RepairError, code):
                    repair.controlled_call(self.root, changed)
        self.assertEqual((self.root / repair.STATE_PATH).read_bytes(), state_before)

    def _assert_drift_revokes(self, change):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        change()
        with self.assertRaisesRegex(repair.RepairError, 'PRECONDITION_CHANGED'):
            repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertFalse(repair.status(self.root)['authorization_open'])

    def test_index_drift_revokes_authorization(self):
        self._assert_drift_revokes(lambda: _git(self.root, 'add', 'requirements/REQ-003.yml'))

    def test_head_drift_revokes_authorization(self):
        self._assert_drift_revokes(lambda: _git(self.root, 'commit', '--allow-empty', '-qm', 'external drift'))

    def test_branch_drift_revokes_authorization(self):
        self._assert_drift_revokes(lambda: _git(self.root, 'checkout', '-qb', 'external-branch'))

    def test_policy_drift_revokes_authorization(self):
        self._assert_drift_revokes(lambda: self.write('.mxagile/policies/project-compatibility.md', 'Changed repair policy'))

    def test_contract_drift_revokes_authorization(self):
        def change():
            path = self.root / '.mxagile/schemas/requirement.schema.json'
            value = json.loads(path.read_bytes())
            value['description'] += ' changed canonical policy'
            path.write_text(json.dumps(value), encoding='utf-8')
        self._assert_drift_revokes(change)

    def test_installed_attested_runner_and_hook_execute_real_repair(self):
        repo = CP.parents[1]
        tools = self.root / '.mxagile/tools'
        tools.mkdir(parents=True)
        for source in (repo / 'scripts').glob('*.py'):
            shutil.copy2(source, tools / source.name)
        shutil.copy2(repo / 'scripts/run-event.schema.json', tools / 'run-event.schema.json')
        for name in ('Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
            shutil.copy2(repo / 'scripts' / name, tools / name)
        shutil.copytree(CP, tools / 'control-plane', ignore=shutil.ignore_patterns('__pycache__', 'live'))
        from project_compatibility import contract_snapshot, reconcile_contract
        core = {'installed_at': '2020-01-01T00:00:00+00:00', 'commit': _git(self.root, 'rev-parse', 'HEAD'),
                'artifact_contract': contract_snapshot(self.root),
                'recovery_tools': {p.relative_to(tools).as_posix(): repair.sha(p.read_bytes()) for p in tools.rglob('*.py')}}
        for name in ('Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
            core['recovery_tools'][name] = repair.sha((tools / name).read_bytes())
        self.write('.mxagile/state/core-provenance.json', json.dumps(core))
        reconcile_contract(self.root, apply_safe=True)
        self.resync()
        self.corrupt()
        runner = tools / 'control-plane/doctor_repair.py'
        native_post = {'hook_event_name': 'PostToolUse', 'session_id': 'synthetic-main', 'cwd': str(self.root), 'tool_name': 'Write',
                       'tool_use_id': 'tool-REQ-003', 'tool_input': {'file_path': str(self.root / 'requirements/REQ-003.yml')},
                       'tool_response': {'is_error': False}}
        observed = subprocess.run(['python', '-B', str(tools / 'control-plane/enforcement.py'), '--post-tool-use'],
                                  input=json.dumps(native_post), capture_output=True, text=True,
                                  env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=120)
        self.assertEqual(observed.returncode, 0, observed.stderr)
        def call(operation, proposal=None, extra=()):
            args = ['python', '-B', str(runner), operation, '--project-root', str(self.root), '--run-id', RUN]
            if proposal:
                args += ['--repair-id', proposal['repair_id'], '--proposal-hash', proposal['proposal_hash']]
            args += list(extra)
            command = subprocess.list2cmdline(args)
            allowed = self.hook('Bash', {'command': command})
            self.assertEqual(allowed['decision'], 'allow', allowed)
            result = subprocess.run(args, capture_output=True, text=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=180)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            return json.loads(result.stdout)
        proposal = call('propose')
        self.assertEqual(self.hook('Bash', {'command': f'python -B "{runner}" status --project-root "{self.root}"'})['decision'], 'allow')
        for suffix in (' && git push', ' ; git restore -- requirements/REQ-003.yml'):
            self.assertEqual(self.hook('Bash', {'command': f'python -B "{runner}" propose --project-root "{self.root}" --run-id {RUN}' + suffix})['decision'], 'deny')
        automatic = subprocess.run(['python', '-B', str(runner), 'authorize', '--project-root', str(self.root),
            '--run-id', RUN, '--repair-id', proposal['repair_id'], '--proposal-hash', proposal['proposal_hash']],
            capture_output=True, text=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=180)
        self.assertNotEqual(automatic.returncode, 0, 'Standalone CLI must not infer MAIN from environment claims')
        self.assertEqual(json.loads(automatic.stdout)['code'], 'REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED')
        # Synthetic trusted-host approval; subprocess execution is not native identity acceptance.
        from bounded_authorization import HostApproval
        repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'],
            human_approval=HostApproval(proposal['repair_id'], proposal['proposal_hash'], 'synthetic-host', 'fixture-human-event'))
        self.assertTrue(all(op['after_content_b64'] == '[REDACTED]' for op in proposal['repair_operations']))
        alias = ['python', '-B', str(tools / 'project_compatibility.py'), 'repair-last-write', '--apply',
                 '--project-root', str(self.root), '--run-id', RUN, '--plan-hash', proposal['proposal_hash'], '--format', 'json']
        for shell in ('Bash', 'powershell', 'functions.powershell', 'run_in_terminal'):
            allowed = self.hook(shell, {'command': subprocess.list2cmdline(alias)})
            self.assertEqual(allowed['decision'], 'allow', allowed)
        executed = subprocess.run(alias, capture_output=True, text=True,
                                  env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=180)
        self.assertEqual(executed.returncode, 0, (executed.stdout, executed.stderr))
        result = json.loads(executed.stdout)
        self.assertEqual(result['result'], 'APPLIED')
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(call('execute', proposal)['execution_status'], 'PRECONDITION_ALREADY_SATISFIED')
        (runner).write_bytes(runner.read_bytes() + b'\n# modified recovery tool\n')
        self.assertEqual(self.hook('Bash', {'command': f'python -B "{runner}" propose --project-root "{self.root}" --run-id {RUN}'})['decision'], 'deny')

    def test_windows_case_alias_cannot_write_protected_store_even_when_delivery_passes(self):
        if os.name != 'nt':
            self.skipTest('Windows filesystem case-alias contract')
        with mock.patch.object(enforcement.guard, 'delivery_authorization', return_value={'verdict': 'pass'}):
            result = self.hook('Write', {'file_path': str(self.root / '.MXAGILE/STATE/RUNS/DOCTOR-REPAIR/fake.json'), 'content': '{}'})
        self.assertEqual(result['decision'], 'deny', result)
        self.assertEqual(result['reason'], 'BOUND_CANONICAL_REPAIR_REQUIRED')

    def test_normal_valid_write_after_repair_is_not_blocked_by_consumed_journal(self):
        self.corrupt()
        self.assertEqual(self.execute()['repair_result'], 'PASS')
        result = self.hook('Edit', {'file_path': str(self.root / 'requirements/REQ-003.yml'),
                                    'old_string': 'Anonymized requirement', 'new_string': 'Normal follow-up title'})
        self.assertEqual(result['decision'], 'allow', result)

    def test_expired_interrupted_repair_stays_blocked_even_if_artifact_is_valid(self):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        for op in proposal['repair_operations']:
            (self.root / op['path']).write_bytes(repair.decode(op['after_content_b64']))
        record = repair.status(self.root)
        record['state'] = 'REPAIR_EXECUTING'
        repair._save(self.root, repair.STATE_PATH, record)
        with mock.patch.object(repair, 'now', return_value=repair.parse_time(proposal['expires_at']) + 1):
            status = repair.status(self.root)
            self.assertFalse(status['authorization_open'])
            self.assertEqual(status['state'], 'REPAIR_INCOMPLETE')
            result = self.hook('Write', {'file_path': str(self.root / 'product.js'), 'content': 'product'})
            self.assertEqual(result['decision'], 'deny')
            self.assertIn('CANONICAL_REPAIR_INCOMPLETE', result['reason'])

    def test_receipt_audit_failure_is_separate_from_repair_result(self):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        original_save = repair._save
        def save(root, path, value):
            if '/receipt-' in path:
                raise OSError('receipt unavailable')
            return original_save(root, path, value)
        with mock.patch.object(repair, '_save', side_effect=save):
            result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS')
        self.assertEqual(result['audit_status'], 'UNAVAILABLE')
        self.assertNotEqual(result['doctor_after']['compatibility'], 'BLOCKED')
        self.assertTrue(any(f.get('store') == 'receipt' for f in result['audit_failures']))

    def test_no_posttooluse_receipt_or_wrong_tool_id_grants_no_ownership(self):
        relative = next(iter(self.original))
        path = self.root / relative
        invalid = path.read_bytes().replace(b'accepted', b'ambiguous')
        with repair.execution_scope(self.root, RUN, self.proof('tool-own-write')):
            repair.record_write(self.root, relative, RUN, repair.sha(invalid), 'tool-own-write')
        path.write_bytes(invalid)
        with self.assertRaisesRegex(repair.RepairError, 'HOST_WRITE_NOT_ATTESTED'):
            self.plan()
        with self.assertRaisesRegex(repair.RepairError, 'HOST_WRITE_NOT_ATTESTED'):
            repair.attest_write(self.root, relative, RUN, 'tool-other-write')
        enforcement.observe_canonical_write(self.root, {
            'hook_event_name': 'PostToolUse', 'session_id': 'synthetic-main', 'tool_name': 'Write', 'tool_use_id': 'tool-own-write',
            'tool_input': {'file_path': str(path)}, 'tool_response': {'is_error': False}})
        self.assertEqual(self.execute()['repair_result'], 'PASS')

    def test_blocked_guard_surfaces_proposal_without_authorizing_normal_writes(self):
        self.corrupt()
        blocked = self.hook('Edit', {'file_path': str(self.root / 'requirements/REQ-003.yml'), 'old_string': 'ambiguous', 'new_string': 'accepted'})
        self.assertEqual(blocked['decision'], 'deny')
        self.assertEqual(blocked['recovery'], 'propose_bounded_repair')
        self.assertFalse(repair.status(self.root))

    def test_prior_valid_own_change_is_not_rewound_with_invalid_hunk(self):
        relative = next(iter(self.original))
        path = self.root / relative
        earlier = path.read_bytes().replace(b'Anonymized requirement', b'Earlier valid own title')
        with repair.execution_scope(self.root, RUN, self.proof('tool-prior-valid-write')):
            repair.record_write(self.root, relative, RUN, repair.sha(earlier), 'tool-prior-valid-write')
        path.write_bytes(earlier)
        repair.attest_write(self.root, relative, RUN, 'tool-prior-valid-write')
        self.corrupt([relative])
        proposal = self.plan()
        self.assertEqual(len(proposal['repair_operations'][0]['hunks']), 1)
        self.assertEqual(self.execute(proposal)['repair_result'], 'PASS')
        self.assertEqual(path.read_bytes(), earlier)

    def test_concurrent_transition_and_tampered_operations_fail_closed(self):
        self.corrupt()
        proposal = self.plan()
        self.authorize(proposal)
        with self.assertRaisesRegex(repair.RepairError, 'CONCURRENT'):
            self.plan()
        for operation in ('COMMIT', 'PUSH', 'FILE_RESTORE'):
            tampered = copy.deepcopy(proposal)
            tampered['repair_operations'][0]['operation'] = operation
            with self.assertRaises(repair.RepairError):
                repair.validate_proposal(self.root, RUN, tampered)
