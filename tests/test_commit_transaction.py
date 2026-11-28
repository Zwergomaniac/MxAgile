"""Real disposable Git + canonical Epoch writer; identity/metadata host fixtures are synthetic."""
from __future__ import annotations
import hashlib
import json
import sys
from unittest import mock

from test_control_plane_guard import GuardFixture, ROOT, _git

sys.path.insert(0, str(ROOT / 'experiments' / 'control-plane'))
sys.path.insert(0, str(ROOT / 'scripts'))
import head_transition as transition
import enforcement
import bounded_authorization as auth
from execution_identity import ExecutionIdentity

RUN = 'RUN-main-commit-fixture'
VALID = {'ModelerVersion': '11.16.0', 'HasModelerVersion': True, 'MPRFormatVersion': 'Version2'}
PLACEHOLDER = {'ModelerVersion': '(unknown)', 'HasModelerVersion': False}


class CommitTransactionTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.set_wave('implementing')
        self.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        self.write('payload.txt', 'baseline\n')
        self.write('user.txt', 'user baseline\n')
        _git(self.root, 'config', 'user.name', 'fixture')
        _git(self.root, 'config', 'user.email', 'fixture@example.invalid')
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-qm', 'fixture ready')
        self.resync()
        self.write('payload.txt', 'implementation\n')
        self.write('user.txt', 'unrelated user change\n')
        self.write('unrelated.txt', 'untracked user input\n')
        self.before = _git(self.root, 'rev-parse', 'HEAD')

    def host(self, role='MAIN'):
        def attest(request):
            return ExecutionIdentity(request, role, 'SYNTHETIC-HOST', 'EXEC-' + role,
                'SESSION-parent' if role == 'SUBAGENT' else None,
                'DELEGATION-fixture' if role == 'SUBAGENT' else None)
        def approve(proposal, identity):
            return auth.MainCommitApproval(proposal['proposal_id'], auth.digest(proposal),
                                           'MISSION-fixture-autonomous-commit', identity)
        return enforcement.HostBoundaryEvidence(attest_execution_identity=attest, authorize_main_commit=approve)

    def payload(self, action='execute'):
        return {'tool_name': 'Bash', 'tool_input': {'action': action},
                'session_id': 'SESSION-main', 'tool_use_id': 'TOOL-' + action, 'cwd': str(self.root)}

    def prepare(self):
        return transition.prepare_commit(self.root, ['payload.txt'], 'feat: bounded fixture', RUN)

    def execute(self, plan, role='MAIN'):
        return transition.execute(self.root, ['commit', plan['proposal']['proposal_id']], RUN,
                                  evidence=self.host(role), payload=self.payload())

    def fake_note(self, root, mpr, sha):
        epoch = transition.guard.load_project_facts(root).context_epoch
        self.assertTrue(sha.startswith(epoch['repository']['commit']))
        self.assertEqual(transition.status(root)['state'], 'METADATA_PENDING')
        denied = transition.guard.delivery_authorization(transition.guard.load_project_facts(root), 'IMPLEMENTATION_WRITE')
        self.assertNotEqual(denied['verdict'], 'pass')
        _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(VALID), sha)

    def assert_next_write(self):
        facts = transition.guard.load_project_facts(self.root)
        result = transition.guard.delivery_authorization(facts, 'IMPLEMENTATION_WRITE')
        self.assertEqual(result['verdict'], 'pass', result['must_findings'])

    def test_commit_advances_epoch_and_preserves_unrelated_dirty_files(self):
        plan = self.prepare()
        result = self.execute(plan)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertNotEqual(result['head'], self.before)
        self.assertEqual(_git(self.root, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'), 'payload.txt')
        self.assertEqual((self.root / 'user.txt').read_text(), 'unrelated user change\n')
        self.assertEqual((self.root / 'unrelated.txt').read_text(), 'untracked user input\n')
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')
        self.assertEqual(auth.load(self.root, plan['proposal']['proposal_id'])['state'], 'CONSUMED')
        self.assert_next_write()

    def test_metadata_runs_after_epoch_for_explicit_sha_and_second_commit_needs_no_manual_resync(self):
        self.write('app.mpr', 'synthetic MPR marker, not native-model evidence\n')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note) as writer:
            first = self.execute(self.prepare())
            self.assertEqual(writer.call_args.args[2], first['head'])
            self.assertEqual(transition.note_inventory(self.root, [first['head']])[0]['state'], 'NOTE_VALID')
            self.write('payload.txt', 'cleanup fixture\n')
            second = self.execute(self.prepare())
            self.assertEqual(writer.call_args.args[2], second['head'])
        self.assertNotEqual(first['head'], second['head'])
        self.assertEqual(transition.status(self.root)['known_commits'], [first['head'], second['head']])
        self.assert_next_write()

    def test_metadata_failure_preserves_commit_and_epoch_resume_does_not_commit_again(self):
        self.write('app.mpr', 'synthetic MPR marker\n')
        plan = self.prepare()
        with mock.patch.object(transition, '_write_mendix_note', side_effect=ValueError('provider unavailable')):
            with self.assertRaisesRegex(ValueError, 'MENDIX_COMMIT_METADATA_INCOMPLETE'):
                self.execute(plan)
        state = transition.status(self.root)
        self.assertEqual(state['state'], 'MENDIX_COMMIT_METADATA_INCOMPLETE')
        sha = state['post_identity']['head']
        self.assertNotEqual(sha, self.before)
        epoch = transition.guard.load_project_facts(self.root).context_epoch
        self.assertTrue(sha.startswith(epoch['repository']['commit']))
        self.assertEqual(auth.load(self.root, plan['proposal']['proposal_id'])['state'], 'INCOMPLETE')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            result = transition.resume(self.root, state['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), sha)
        self.assertEqual(_git(self.root, 'rev-list', '--count', self.before + '..HEAD'), '1')
        self.assert_next_write()

    def test_child_and_unknown_cannot_consume_or_stage_prepared_commit(self):
        plan = self.prepare()
        for role in ('SUBAGENT', 'UNKNOWN'):
            with self.subTest(role=role):
                with self.assertRaisesRegex(ValueError, 'SUBAGENT_COMMIT_DENIED|EXECUTION_IDENTITY_NOT_ATTESTED'):
                    self.execute(plan, role)
                self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
                self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_foreign_staging_and_payload_drift_do_not_change_head_or_index(self):
        _git(self.root, 'add', 'user.txt')
        index = _git(self.root, 'write-tree')
        with self.assertRaisesRegex(ValueError, 'STAGED_SCOPE_MISMATCH'):
            self.prepare()
        self.assertEqual(_git(self.root, 'write-tree'), index)
        _git(self.root, 'restore', '--staged', 'user.txt')
        plan = self.prepare()
        self.write('payload.txt', 'drift after proposal\n')
        with self.assertRaisesRegex(ValueError, 'AUTHORIZATION_STALE'):
            self.execute(plan)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)

    def test_fetch_degradation_health_and_explicit_recovery_outside_upstream_range(self):
        self.write('app.mpr', 'synthetic MPR marker\n')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            committed = self.execute(self.prepare())
        sha = committed['head']
        _git(self.root, 'branch', 'fixture-upstream', 'HEAD')
        _git(self.root, 'branch', '--set-upstream-to=fixture-upstream')
        self.assertEqual(_git(self.root, 'rev-list', '@{upstream}..HEAD'), '')
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(PLACEHOLDER), sha)
        self.assertEqual(transition.note_inventory(self.root, [sha])[0]['state'], 'NOTE_PLACEHOLDER_UNKNOWN')
        original = transition.status(self.root)
        source = auth.load(self.root, original['proposal']['proposal_id'])
        epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        self.write('user.txt', 'later staged user input\n')
        self.write('app.mpr', 'later live model, not the committed model\n')
        _git(self.root, 'add', 'user.txt')
        index = transition._git_bytes(self.root, 'ls-files', '--stage', '-z')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            result = transition.resume(self.root, committed['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(result['resolution'], 'BOUNDED_METADATA_REPAIR')
        self.assertFalse(result['epoch_advanced'])
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), sha)
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), epoch)
        self.assertEqual((self.root / 'user.txt').read_text(), 'later staged user input\n')
        self.assertEqual((self.root / 'app.mpr').read_text(), 'later live model, not the committed model\n')
        self.assertEqual(transition._git_bytes(self.root, 'ls-files', '--stage', '-z'), index)
        self.assertEqual(auth.load(self.root, original['proposal']['proposal_id']), source)
        recovery = transition.status(self.root)['metadata_recovery']
        self.assertNotEqual(recovery['proposal_id'], original['proposal']['proposal_id'])
        self.assertEqual(auth.load(self.root, recovery['proposal_id'])['state'], 'CONSUMED')
        self.assert_next_write()

    def test_metadata_repair_requires_fresh_main_scope_and_rejects_foreign_sha(self):
        self.write('app.mpr', 'synthetic MPR marker\n')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            committed = self.execute(self.prepare())
        _git(self.root, 'notes', '--ref=mx_metadata', 'remove', committed['head'])
        original = transition.status(self.root)
        source = auth.load(self.root, original['proposal']['proposal_id'])
        with mock.patch.object(transition, '_write_mendix_note') as writer:
            for role in ('SUBAGENT', 'UNKNOWN'):
                with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'SUBAGENT_COMMIT_METADATA_DENIED|EXECUTION_IDENTITY_NOT_ATTESTED'):
                    transition.resume(self.root, committed['transition_id'], evidence=self.host(role), payload=self.payload('resume'))
            no_scope = enforcement.HostBoundaryEvidence(attest_execution_identity=self.host().attest_execution_identity)
            with self.assertRaisesRegex(ValueError, 'METADATA_REPAIR_AUTHORITY_NOT_ATTESTED'):
                transition.resume(self.root, committed['transition_id'], evidence=no_scope, payload=self.payload('resume'))
            writer.assert_not_called()
        pending = transition.status(self.root)
        plan = auth.load(self.root, pending['metadata_recovery']['proposal_id'])
        for field, value in (('known_commits', [self.before]), ('allowed_paths', ['user.txt']),
                             ('desired_staged_set', ['user.txt']), ('note_ref', 'refs/notes/other')):
            widened = {**plan['proposal'], field: value}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'METADATA_REPAIR_SCOPE_INVALID'):
                transition._validate_metadata_repair(self.root, pending, widened)
        with self.assertRaisesRegex(ValueError, 'COMMIT_PROPOSAL_OPERATION_INVALID'):
            transition._validate_commit_proposal(self.root, plan['proposal'])
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            result = transition.resume(self.root, committed['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(auth.load(self.root, original['proposal']['proposal_id']), source)

    def test_metadata_repair_interruption_resumes_same_lease_without_recommit_or_restaging(self):
        self.write('app.mpr', 'synthetic MPR marker\n')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            committed = self.execute(self.prepare())
        _git(self.root, 'notes', '--ref=mx_metadata', 'remove', committed['head'])
        with mock.patch.object(transition, '_write_mendix_note', side_effect=RuntimeError('interrupted metadata provider')):
            with self.assertRaisesRegex(RuntimeError, 'interrupted metadata provider'):
                transition.resume(self.root, committed['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        pending = transition.status(self.root)
        recovery = pending['metadata_recovery']
        self.assertEqual(auth.load(self.root, recovery['proposal_id'])['state'], 'INCOMPLETE')
        self.write('user.txt', 'bounded intermediate user input\n')
        _git(self.root, 'add', 'user.txt')
        index = transition._git_bytes(self.root, 'ls-files', '--stage', '-z')
        epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.fake_note):
            result = transition.resume(self.root, committed['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(result['state'], 'COMPLETED')
        after = transition.status(self.root)['metadata_recovery']
        self.assertEqual(after['proposal_id'], recovery['proposal_id'])
        self.assertEqual(after['lease_id'], recovery['lease_id'])
        self.assertEqual(transition._git_bytes(self.root, 'ls-files', '--stage', '-z'), index)
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), epoch)
        self.assertEqual(_git(self.root, 'rev-list', '--count', self.before + '..HEAD'), '1')
        with mock.patch.object(transition, '_write_mendix_note') as writer:
            transition.resume(self.root, committed['transition_id'], evidence=self.host(), payload=self.payload('resume'))
            writer.assert_not_called()

    def test_note_states_and_valid_studio_note_are_preserved(self):
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-m', json.dumps(VALID), self.before)
        note = _git(self.root, 'notes', '--ref=mx_metadata', 'show', self.before)
        self.assertEqual(transition.note_inventory(self.root, [self.before])[0]['state'], 'NOTE_VALID')
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(PLACEHOLDER), self.before)
        self.assertEqual(transition.note_inventory(self.root, [self.before])[0]['state'], 'NOTE_PLACEHOLDER_UNKNOWN')
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', '{broken', self.before)
        self.assertEqual(transition.note_inventory(self.root, [self.before])[0]['state'], 'NOTE_INVALID')
        _git(self.root, 'notes', '--ref=mx_metadata', 'remove', self.before)
        self.assertEqual(transition.note_inventory(self.root, [self.before])[0]['state'], 'NOTE_MISSING')
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-m', note, self.before)
        self.assertEqual(_git(self.root, 'notes', '--ref=mx_metadata', 'show', self.before), note)
