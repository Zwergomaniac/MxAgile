"""Real disposable Git + canonical Epoch writer; identity/metadata host fixtures are synthetic."""
from __future__ import annotations
import hashlib
import json
import subprocess
import sys
from unittest import TestCase, mock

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


class CommitBoundarySchemaTests(TestCase):
    def test_canonical_boundary_requires_metadata_only_type(self):
        from project_compatibility import schema_errors
        path = 'planning/tasks/TASK-901.yml'
        task = {'ID': 'TASK-901', 'spec': 'SPEC-901', 'action': 'verified metadata closure'}
        self.assertEqual(schema_errors(path, task), [])
        task['completion_boundary'] = 'COMMIT_METADATA_COMPLETE'
        self.assertTrue(schema_errors(path, task))
        task['type'] = 'entity'
        self.assertTrue(schema_errors(path, task))
        task['type'] = 'other'
        self.assertEqual(schema_errors(path, task), [])

    def test_legacy_boundary_preserves_untyped_items_but_rejects_model_work(self):
        from commit_finalization import _document_errors as schema_errors
        path = 'planning/checklists/W01-implementation-checklist.yaml'
        task = {'id': 'TASK-901', 'status': 'pending', 'completion_boundary': 'COMMIT_METADATA_COMPLETE'}
        checklist = {'wave_id': 'W01', 'tasks': [task]}
        self.assertEqual(schema_errors(path, checklist), [])
        task['type'] = 'entity'
        self.assertTrue(schema_errors(path, checklist))
        del task['completion_boundary']
        self.assertEqual(schema_errors(path, checklist), [])


class CommitBoundaryConsistencyTests(TestCase):
    def test_same_id_model_task_is_not_hidden_by_a_metadata_checklist_item(self):
        import commit_finalization as cf
        ordinary = {'ID': 'TASK-901', 'status': 'pending', 'type': 'entity'}
        metadata = {'id': 'TASK-901', 'status': 'pending', 'completion_boundary': cf.BOUNDARY}
        documents = [('planning/tasks/TASK-901.yml', ordinary, [ordinary]),
                     ('planning/checklists/W01-implementation-checklist.yaml', {'tasks': [metadata]}, [metadata])]
        with mock.patch.object(cf, '_task_documents', return_value=documents):
            self.assertEqual(cf.pending_commit_tasks(ROOT, 'W01'), set())
            ordinary.update(type='other', completion_boundary=cf.BOUNDARY)
            self.assertEqual(cf.pending_commit_tasks(ROOT, 'W01'), {'TASK-901'})
            ordinary['status'] = 'blocked'
            self.assertEqual(cf.pending_commit_tasks(ROOT, 'W01'), set())
            ordinary.update(status='done', type='entity')
            del ordinary['completion_boundary']
            self.assertEqual(cf.pending_commit_tasks(ROOT, 'W01'), {'TASK-901'})

    def test_approved_done_bytes_are_adopted_only_during_bound_publication(self):
        import base64
        import tempfile
        from pathlib import Path
        import commit_finalization as cf
        with tempfile.TemporaryDirectory(prefix='mxagile-cf-preimage-') as directory:
            root = Path(directory)
            relative = 'process-state.yaml'
            target = root / relative
            target.write_bytes(b'done')
            identity = {'project_root': str(root), 'git_dir': str(root / '.git'), 'branch': 'main', 'head': 'a' * 40}
            record = {'base': identity, 'stage': 'COMMIT_CREATED', 'closure_sha': 'b' * 40,
                      'proposal': {'state_binding': {'git_configuration': auth.digest('configuration')}},
                      'targets': {relative: base64.b64encode(b'done').decode()},
                      'originals': {relative: base64.b64encode(b'verifying').decode()}}
            def value(root, *args):
                return identity['head'] if args == ('rev-parse', 'HEAD') else relative if args[0] == 'diff' else ''
            with mock.patch.object(transition, 'identity', return_value=identity), \
                    mock.patch.object(auth, 'git', return_value='configuration'), mock.patch.object(cf, '_value', side_effect=value):
                with self.assertRaisesRegex(ValueError, 'CF_LIFECYCLE_USER_DRIFT'):
                    cf._preserved(root, record)
                record['stage'] = 'PUBLICATION_READY'
                cf._preserved(root, record)
            self.assertEqual(target.read_bytes(), b'done')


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

    def test_native_preflight_requires_existing_current_typed_scope(self):
        from copilot_native_host import commit_preflight
        plan = self.prepare()
        proposal = plan['proposal']
        host, payload = self.host(), self.payload()
        with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_AUTHORITY_NOT_ATTESTED'):
            commit_preflight(self.root, proposal['proposal_id'], RUN, evidence=host, payload=payload)
        actor = transition._commit_actor(self.root, RUN, host, payload)
        auth.grant_main_commit(self.root, proposal['proposal_id'], host.authorize_main_commit(proposal, actor),
                              lambda value: transition._validate_commit_proposal(self.root, value))
        self.assertEqual(commit_preflight(self.root, proposal['proposal_id'], RUN,
                                         evidence=host, payload=payload)['decision'], 'allow')
        foreign = enforcement.HostBoundaryEvidence(attest_execution_identity=lambda request:
            ExecutionIdentity(request, 'MAIN', 'FOREIGN-HOST', 'FOREIGN-CALL'))
        with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_HOST_SCOPE_MISMATCH'):
            commit_preflight(self.root, proposal['proposal_id'], RUN, evidence=foreign, payload=payload)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def native_action(self, action, *, role='MAIN', evidence=None, **arguments):
        import copilot_native_host as native
        from datetime import datetime, timezone
        call = {'requestId': 'REQUEST-' + action, 'toolCallId': 'CALL-' + action,
                'toolName': native.TOOL, 'arguments': {'action': action, 'run_id': RUN, **arguments}}
        start = {'type': 'tool.execution_start', 'timestamp': datetime.now(timezone.utc).isoformat(),
                 'data': {key: call[key] for key in ('toolCallId', 'toolName', 'arguments')}}
        if role == 'SUBAGENT':
            start.update(agentId='AGENT-child')
            start['data'].update(ownerNativeSessionId='SESSION-child', parentToolCallId='CALL-parent')
        events = [{'type': 'session.start', 'data': {'sessionId': 'SESSION-main',
            'context': {'cwd': str(self.root), 'gitRoot': str(self.root)}}}]
        if role != 'UNKNOWN':
            events.append(start)
        rpc = mock.Mock(runtime_id='SYNTHETIC-native-runtime')
        def request(method, params, **kwargs):
            self.assertEqual(method, 'session.getMessages', 'Local MAIN commits must not request UI or push')
            return {'events': events}
        rpc.request.side_effect = request
        return native.NativeHost(self.root, 'SESSION-main', rpc, evidence=evidence).handle(call)

    def test_native_main_scope_commits_without_authorize_or_dialog(self):
        prepared = self.native_action('prepare', paths=['payload.txt'], message='feat: scoped native checkpoint')
        self.assertEqual(prepared['decision'], 'allow', prepared)
        result = self.native_action('execute', proposal_id=prepared['proposal_id'])
        self.assertEqual(result['decision'], 'allow', result)
        self.assertEqual(result['result']['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'), 'payload.txt')
        self.assertEqual((self.root / 'user.txt').read_text(), 'unrelated user change\n')
        self.assertEqual((self.root / 'unrelated.txt').read_text(), 'untracked user input\n')
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')
        self.assertEqual(auth.load(self.root, prepared['proposal_id'])['state'], 'CONSUMED')
        self.assert_next_write()

    def test_native_main_can_create_multiple_checkpoints_without_renewed_human_approval(self):
        commits = []
        for number in (1, 2):
            self.write('payload.txt', f'checkpoint {number}\n')
            plan = self.native_action('prepare', paths=['payload.txt'], message=f'feat: native checkpoint {number}')
            self.assertEqual(plan['decision'], 'allow', plan)
            result = self.native_action('execute', proposal_id=plan['proposal_id'])
            self.assertEqual(result['decision'], 'allow', result)
            commits.append(_git(self.root, 'rev-parse', 'HEAD'))
            self.assert_next_write()
        self.assertNotEqual(*commits)
        self.assertEqual((self.root / 'user.txt').read_text(), 'unrelated user change\n')
        self.assertEqual((self.root / 'unrelated.txt').read_text(), 'untracked user input\n')

    def test_native_child_unknown_and_foreign_issuer_cannot_commit(self):
        plan = self.prepare()
        for role in ('SUBAGENT', 'UNKNOWN'):
            with self.subTest(role=role):
                result = self.native_action('execute', role=role, proposal_id=plan['proposal']['proposal_id'])
                self.assertEqual(result['decision'], 'deny')
        issuer = enforcement.HostBoundaryEvidence(authorize_main_commit=lambda proposal, actor:
            (_ for _ in ()).throw(ValueError('ISSUER_SCOPE_MISMATCH')))
        result = self.native_action('execute', evidence=issuer, proposal_id=plan['proposal']['proposal_id'])
        self.assertEqual(result['reason'], 'ISSUER_SCOPE_MISMATCH')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_native_main_preserves_partial_foreign_staging_and_rejects_index_drift(self):
        _git(self.root, 'add', '--', 'user.txt')
        self.write('user.txt', 'unrelated unstaged tail\n')
        index = _git(self.root, 'ls-files', '--stage')
        blocked = self.native_action('prepare', paths=['payload.txt'], message='must not include foreign stage')
        self.assertEqual(blocked['decision'], 'deny')
        self.assertEqual(_git(self.root, 'ls-files', '--stage'), index)
        _git(self.root, 'reset', '--', 'user.txt')
        plan = self.prepare()
        _git(self.root, 'add', '--', 'user.txt')
        index = _git(self.root, 'ls-files', '--stage')
        blocked = self.native_action('execute', proposal_id=plan['proposal']['proposal_id'])
        self.assertEqual(blocked['reason'], 'AUTHORIZATION_STALE')
        self.assertEqual(_git(self.root, 'ls-files', '--stage'), index)
        self.assertEqual((self.root / 'user.txt').read_text(), 'unrelated unstaged tail\n')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)

    def test_native_partial_owned_stage_and_protected_paths_cannot_bypass_custody(self):
        _git(self.root, 'add', '--', 'payload.txt')
        self.write('payload.txt', 'unstaged additional bytes\n')
        index = _git(self.root, 'ls-files', '--stage')
        result = self.native_action('prepare', paths=['payload.txt'], message='must not adopt partial stage')
        self.assertEqual(result['reason'], 'STAGED_CONTENT_MISMATCH')
        self.assertEqual(_git(self.root, 'ls-files', '--stage'), index)
        _git(self.root, 'reset', '--', 'payload.txt')
        protected = '.mxagile/tools/synthetic-protected.py'
        self.write(protected, 'not agent-owned product scope\n')
        result = self.native_action('prepare', paths=[protected], message='must not grant protected scope')
        self.assertEqual(result['reason'], 'COMMIT_PROTECTED_SCOPE')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_native_main_rejects_postprepare_payload_or_proposal_changes(self):
        plan = self.prepare()
        self.write('payload.txt', 'foreign post-prepare change\n')
        blocked = self.native_action('execute', proposal_id=plan['proposal']['proposal_id'])
        self.assertEqual(blocked['reason'], 'AUTHORIZATION_STALE')
        self.write('payload.txt', 'implementation\n')
        record_path = auth._path(self.root, plan['proposal']['proposal_id'])
        changed = json.loads(record_path.read_bytes())
        changed['proposal']['allowed_paths'] = ['user.txt']
        record_path.write_text(json.dumps(changed))
        blocked = self.native_action('execute', proposal_id=plan['proposal']['proposal_id'])
        self.assertEqual(blocked['reason'], 'AUTHORIZATION_STALE')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_native_declared_rename_deletion_and_untracked_preserve_foreign_work(self):
        (self.root / 'payload.txt').rename(self.root / 'renamed.txt')
        (self.root / 'user.txt').rename(self.root / 'foreign-renamed.txt')
        self.write('new-owned.txt', 'new declared content\n')
        plan = self.native_action('prepare', paths=['payload.txt', 'renamed.txt', 'new-owned.txt'],
                                  message='feat: bounded rename and new file')
        self.assertEqual(plan['decision'], 'allow', plan)
        result = self.native_action('execute', proposal_id=plan['proposal_id'])
        self.assertEqual(result['decision'], 'allow', result)
        committed = set(_git(self.root, 'diff-tree', '--no-commit-id', '--name-only', '--no-renames', '-r', 'HEAD').splitlines())
        self.assertEqual(committed, {'payload.txt', 'renamed.txt', 'new-owned.txt'})
        self.assertEqual(_git(self.root, 'show', 'HEAD:user.txt'), 'user baseline')
        self.assertFalse((self.root / 'user.txt').exists())
        self.assertEqual((self.root / 'foreign-renamed.txt').read_text(), 'unrelated user change\n')
        self.assertEqual((self.root / 'unrelated.txt').read_text(), 'untracked user input\n')
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_native_commit_keeps_secret_hook_rejection_effective(self):
        self.write('payload.txt', 'SYNTHETIC_SECRET_BLOCK\n')
        hook = self.root / '.git' / 'hooks' / 'pre-commit'
        hook.write_text('#!/bin/sh\nif git diff --cached | grep -q SYNTHETIC_SECRET_BLOCK; then\n'
                        '  echo SYNTHETIC_SECRET_REJECTED >&2\n'
                        '  echo rejected > .git/synthetic-secret-rejected\n  exit 1\nfi\n')
        plan = self.native_action('prepare', paths=['payload.txt'], message='must fail secret gate')
        self.assertEqual(plan['decision'], 'allow', plan)
        result = self.native_action('execute', proposal_id=plan['proposal_id'])
        self.assertEqual(result['decision'], 'deny')
        self.assertEqual(result['reason'], 'UNEXPECTED_COMMIT_HEAD_TRANSITION')
        self.assertEqual((self.root / '.git' / 'synthetic-secret-rejected').read_text().strip(), 'rejected')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)
        self.assertEqual((self.root / 'payload.txt').read_text(), 'SYNTHETIC_SECRET_BLOCK\n')
        self.assertEqual((self.root / 'user.txt').read_text(), 'unrelated user change\n')

    def test_native_preflight_keeps_approved_preimage_and_index_checks(self):
        from copilot_native_host import commit_preflight
        plan = self.prepare()
        proposal = plan['proposal']
        host, payload = self.host(), self.payload()
        actor = transition._commit_actor(self.root, RUN, host, payload)
        auth.grant_main_commit(self.root, proposal['proposal_id'], host.authorize_main_commit(proposal, actor),
                              lambda value: transition._validate_commit_proposal(self.root, value))
        _git(self.root, 'add', '--', 'user.txt')
        index = _git(self.root, 'ls-files', '--stage')
        with self.assertRaisesRegex(ValueError, 'AUTHORIZATION_STALE'):
            commit_preflight(self.root, proposal['proposal_id'], RUN, evidence=host, payload=payload)
        self.assertEqual(_git(self.root, 'ls-files', '--stage'), index)
        self.write('payload.txt', 'foreign postimage\n')
        with self.assertRaisesRegex(ValueError, 'AUTHORIZATION_STALE'):
            commit_preflight(self.root, proposal['proposal_id'], RUN, evidence=host, payload=payload)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.before)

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


class WaveFinalizationTests(GuardFixture):
    """Real Git/Epoch; synthetic host/Notes. A shared committed seed avoids repeated setup."""
    host = CommitTransactionTests.host
    payload = CommitTransactionTests.payload

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        import yaml
        cls.seed = GuardFixture('runTest')
        cls.seed.setUp()
        seed = cls.seed
        seed.set_wave('verifying')
        seed.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        seed.write('app.mpr', 'synthetic marker; not native Mendix acceptance\n')
        seed.write('payload.txt', 'baseline\n')
        seed.write('user.txt', 'user-owned baseline\n')
        evidence = seed.write('planning/evidence/verified.txt', 'verified fixture scope\n')
        refs = [{'path': 'planning/evidence/verified.txt', 'sha256': hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        process = yaml.safe_load((seed.root / 'planning/lifecycle/process-state.yaml').read_text())
        process['waves']['W01']['gates'].update({n: {'result': 'passed', 'evidence': {'references': refs}}
            for n in ('quality_gate', 'ui_verification', 'acceptance_gate')})
        seed.write_yaml('planning/lifecycle/process-state.yaml', process)
        seed.write_yaml('planning/checklists/W01-implementation-checklist.yaml', {'wave_id': 'W01', 'tasks': [
            {'id': 'TASK-262', 'status': 'done', 'action': 'verified implementation'},
            {'id': 'TASK-263', 'status': 'in_progress', 'action': 'commit metadata completion',
             'completion_boundary': 'COMMIT_METADATA_COMPLETE'}]})
        _git(seed.root, 'config', 'user.name', 'fixture')
        _git(seed.root, 'config', 'user.email', 'fixture@example.invalid')
        _git(seed.root, 'add', '-A')
        _git(seed.root, 'commit', '-qm', 'verified wave seed')
        seed.resync()
        cls.before_seed = tempfile.TemporaryDirectory(prefix='mxagile-cf-seed-')
        shutil.copytree(seed.root, cls.before_seed.name, dirs_exist_ok=True)
        seed.write('payload.txt', 'verified implementation\n')
        plan = transition.prepare_commit(seed.root, ['payload.txt'], 'feat: verified product', RUN)
        def note(root, mpr, sha):
            _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(VALID), sha)
        with mock.patch.object(transition, '_write_mendix_note', side_effect=note):
            cls.product = transition.execute(seed.root, ['commit', plan['proposal']['proposal_id']], RUN,
                evidence=CommitTransactionTests.host(seed), payload=CommitTransactionTests.payload(seed))

    @classmethod
    def tearDownClass(cls):
        cls.seed.tearDown()
        from temp_cleanup import cleanup_temporary_directory
        cleanup_temporary_directory(cls.before_seed, expected_prefix='mxagile-cf-seed-')

    def setUp(self):
        import shutil
        import tempfile
        import yaml
        self.temporary = tempfile.TemporaryDirectory(prefix='mxagile-cp-')
        from pathlib import Path
        self.root = Path(self.temporary.name)
        baseline = (self._testMethodName.startswith('test_cf_04') or self._testMethodName.startswith('test_cf_05')
                    or self._testMethodName == 'test_cf_08_product_commit_failure_fresh_approval')
        origin = Path(self.before_seed.name) if baseline else self.seed.root
        shutil.copytree(origin, self.root, dirs_exist_ok=True)
        epoch_path = self.root / '.concord/context-epoch.yaml'
        epoch = yaml.safe_load(epoch_path.read_text())
        epoch['scope']['project'] = str(self.root)
        self.write_yaml('.concord/context-epoch.yaml', epoch)
        if not baseline:
            # Rebind synthetic host receipts only; copied Git product object/metadata stay unchanged.
            def rebind(value):
                if isinstance(value, str):
                    return value.replace(str(self.seed.root), str(self.root)).replace(self.seed.root.as_posix(), self.root.as_posix())
                if isinstance(value, list):
                    return [rebind(v) for v in value]
                if isinstance(value, dict):
                    return {k: rebind(v) for k, v in value.items()}
                return value
            state = self.root / '.mxagile/state/runs/head-transition.json'
            record = rebind(json.loads(state.read_text()))
            lease_path = self.root / auth.STORE / (record['proposal']['proposal_id'] + '.json')
            lease = rebind(json.loads(lease_path.read_text()))
            lease['proposal_hash'] = auth.digest(lease['proposal'])
            lease_path.write_text(json.dumps(lease))
            record['proposal'] = lease['proposal']
            transition._save(self.root, record)
            checkpoint = self.root / '.mxagile/state/runs/head-transition-checkpoint.json'
            receipt = json.loads(checkpoint.read_text())
            receipt['after_sha256'] = hashlib.sha256(epoch_path.read_bytes()).hexdigest()
            checkpoint.write_text(json.dumps(receipt))
        import commit_finalization
        self.cf = commit_finalization
        self.notes = []

    def note(self, root, mpr, sha):
        import yaml
        epoch = yaml.safe_load((root / '.concord/context-epoch.yaml').read_text())
        self.assertTrue(sha.startswith(epoch['repository']['commit']))
        process = yaml.safe_load((root / 'planning/lifecycle/process-state.yaml').read_text())
        self.assertEqual(process['waves']['W01']['phase'], 'verifying')
        self.notes.append(sha)
        _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(VALID), sha)

    def prepare_close(self):
        return self.cf.prepare(self.root, self.product['transition_id'], RUN)

    def close(self, plan):
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            try:
                return self.cf.execute(self.root, plan['id'], evidence=self.host(), payload=self.payload())
            except Exception:
                path = self.cf._path(self.root, plan['id'])
                if path.is_file():
                    receipt = json.loads(path.read_text())
                    print(json.dumps({key: receipt.get(key) for key in ('stage', 'epoch_results', 'failures')}, indent=2))
                raise

    def assert_not_done(self):
        import yaml
        process = yaml.safe_load((self.root / 'planning/lifecycle/process-state.yaml').read_text())
        checklist = yaml.safe_load((self.root / 'planning/checklists/W01-implementation-checklist.yaml').read_text())
        self.assertEqual(process['waves']['W01']['phase'], 'verifying')
        self.assertEqual(checklist['tasks'][-1]['status'], 'in_progress')
        committed = yaml.safe_load(_git(self.root, 'show', 'HEAD:planning/lifecycle/process-state.yaml'))
        self.assertEqual(committed['waves']['W01']['phase'], 'verifying')

    def test_cf_01_normal_truthful_stable_completion(self):
        import yaml
        plan = self.prepare_close()
        result = self.close(plan)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'status', '--porcelain', '--untracked-files=all'), '')
        process = yaml.safe_load((self.root / 'planning/lifecycle/process-state.yaml').read_text())
        self.assertEqual(process['waves']['W01']['phase'], 'done')
        epoch = yaml.safe_load((self.root / '.concord/context-epoch.yaml').read_text())
        self.assertTrue(result['head'].startswith(epoch['repository']['commit']))
        self.assertEqual(epoch['lifecycle']['current_phase'], 'done')
        self.assertEqual(_git(self.root, 'rev-list', '--count', self.product['head'] + '..HEAD'), '1')
        self.assertEqual(transition.note_inventory(self.root, [self.product['head'], result['head']])[1]['state'], 'NOTE_VALID')

    def test_cf_02_exact_note_sha_and_cf_03_no_phase_rollback(self):
        plan = self.prepare_close()
        result = self.close(plan)
        self.assertEqual(self.notes, [result['head']])
        self.assertNotEqual(result['head'], self.product['head'])
        self.assertEqual(self.cf.load(self.root, plan['id'])['history'].count('COMMIT_CREATED'), 1)

    def test_cf_04_commit_interrupted_before_epoch(self):
        self.write('payload.txt', 'verified implementation\n')
        plan = transition.prepare_commit(self.root, ['payload.txt'], 'feat: verified product', RUN)
        before = (self.root / '.concord/context-epoch.yaml').read_bytes()
        with mock.patch.object(transition, '_finish', side_effect=KeyboardInterrupt('boundary after commit')):
            with self.assertRaises(KeyboardInterrupt):
                transition.execute(self.root, ['commit', plan['proposal']['proposal_id']], RUN,
                    evidence=self.host(), payload=self.payload())
        record = transition.status(self.root)
        self.assertEqual(record['state'], 'RESYNC_REQUIRED')
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), before)
        self.assert_not_done()
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            product = transition.resume(self.root, record['transition_id'], evidence=self.host(), payload=self.payload('resume'))
            final = self.cf.prepare(self.root, product['transition_id'], RUN)
            self.cf.execute(self.root, final['id'], evidence=self.host(), payload=self.payload())
        self.assertEqual(_git(self.root, 'rev-list', '--count', record['base']['head'] + '..HEAD'), '2')

    def test_cf_04_native_commit_survives_missing_poststate(self):
        import subprocess
        self.write('payload.txt', 'verified implementation\n')
        script = '\n'.join([
            'import sys,os,subprocess', 'from pathlib import Path',
            'root,source=sys.argv[1:]',
            "sys.path[:0]=[str(Path(source)/'tests'),str(Path(source)/'scripts'),str(Path(source)/'experiments/control-plane')]",
            'import test_commit_transaction as fixture',
            "host=fixture.CommitTransactionTests('runTest');host.root=Path(root)",
            "plan=fixture.transition.prepare_commit(host.root,['payload.txt'],'feat: verified product',fixture.RUN)",
            'original=subprocess.run',
            'def killed_after_commit(command,*args,**kwargs):',
            '    result=original(command,*args,**kwargs)',
            "    if isinstance(command,list) and 'commit' in command and '--cleanup=verbatim' in command and result.returncode==0: os._exit(71)",
            '    return result',
            'subprocess.run=killed_after_commit',
            "fixture.transition.execute(host.root,['commit',plan['proposal']['proposal_id']],fixture.RUN,evidence=host.host(),payload=host.payload())"])
        result = subprocess.run([sys.executable, '-c', script, str(self.root), str(ROOT)],
                                capture_output=True, text=True, timeout=900)
        self.assertEqual(result.returncode, 71, result.stderr)
        record = transition.status(self.root)
        self.assertEqual(record['state'], 'RUNNING')
        self.assertNotIn('expected_tree', record)
        self.assertNotIn('post_identity', record)
        sha = _git(self.root, 'rev-parse', 'HEAD')
        self.assertNotEqual(sha, record['base']['head'])
        self.assert_not_done()
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            recovered = self.cf.resume_product(self.root, record['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(recovered['head'], sha)
        final = transition.status(self.root)
        self.assertFalse(final['product_recovery']['native_exit_observed'])
        self.assertEqual(final['product_recovery']['kind'], 'BOUNDED_OWNED_COMMIT_PROOF')
        self.assertEqual(_git(self.root, 'rev-list', '--count', record['base']['head'] + '..HEAD'), '1')

    def test_cf_05_epoch_interrupted_before_note(self):
        self.write('payload.txt', 'verified implementation\n')
        plan = transition.prepare_commit(self.root, ['payload.txt'], 'feat: verified product', RUN)
        with mock.patch.object(transition, '_finish_commit_metadata', side_effect=KeyboardInterrupt('before note')):
            with self.assertRaises(KeyboardInterrupt):
                transition.execute(self.root, ['commit', plan['proposal']['proposal_id']], RUN,
                    evidence=self.host(), payload=self.payload())
        record = transition.status(self.root)
        self.assert_not_done()
        self.assertEqual(transition.note_inventory(self.root, [record['post_identity']['head']])[0]['state'], 'NOTE_MISSING')
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            transition.resume(self.root, record['transition_id'], evidence=self.host(), payload=self.payload('resume'))
        self.assertEqual(_git(self.root, 'rev-list', '--count', record['base']['head'] + '..HEAD'), '1')

    def test_cf_06_note_success_before_lifecycle_finalization(self):
        self.assertEqual(transition.note_inventory(self.root, [self.product['head']])[0]['state'], 'NOTE_VALID')
        self.assert_not_done()
        plan = self.prepare_close()
        with mock.patch.object(self.cf, '_publish', side_effect=KeyboardInterrupt('before task publication')):
            with self.assertRaises(KeyboardInterrupt):
                self.close(plan)
        self.assert_not_done()
        self.assertEqual(self.cf.load(self.root, plan['id'])['stage'], 'PUBLICATION_READY')
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')

    def test_cf_07_twice_does_not_recommit_or_rewrite_notes(self):
        plan = self.prepare_close()
        first = self.close(plan)
        with mock.patch.object(transition, '_write_mendix_note') as writer:
            second = self.cf.execute(self.root, plan['id'], evidence=self.host(), payload=self.payload())
        self.assertEqual(second['state'], 'ALREADY_COMPLETED')
        self.assertEqual(first['head'], second['head'])
        writer.assert_not_called()

    def test_cf_08_commit_failure_keeps_verifying_and_supports_retry(self):
        plan = self.prepare_close()
        original = self.cf._git
        def reject(root, *args, **kwargs):
            if args[:1] == ('commit',):
                import subprocess
                return subprocess.CompletedProcess(args, 1, b'', b'fixture precommit failure')
            return original(root, *args, **kwargs)
        with mock.patch.object(self.cf, '_git', side_effect=reject), self.assertRaisesRegex(ValueError, 'CF_COMMIT_FAILED'):
            self.close(plan)
        self.assert_not_done()
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.product['head'])
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')

    def test_cf_08_product_commit_failure_fresh_approval(self):
        import subprocess
        self.write('payload.txt', 'verified implementation\n')
        before = (self.root / 'payload.txt').read_bytes()
        plan = transition.prepare_commit(self.root, ['payload.txt'], 'feat: verified product', RUN)
        original = subprocess.run
        def reject_commit(command, *args, **kwargs):
            if isinstance(command, list) and 'commit' in command and '--cleanup=verbatim' in command:
                return subprocess.CompletedProcess(command, 1, '', 'fixture precommit failure')
            return original(command, *args, **kwargs)
        with mock.patch.object(subprocess, 'run', side_effect=reject_commit), self.assertRaises(transition.TransitionError):
            transition.execute(self.root, ['commit', plan['proposal']['proposal_id']], RUN,
                               evidence=self.host(), payload=self.payload())
        failed = transition.status(self.root)
        self.assertEqual(failed['state'], 'TRANSITION_INCOMPLETE')
        aborted = self.cf.abort_product(self.root, failed['transition_id'], evidence=self.host(), payload=self.payload('abort'))
        self.assertEqual(aborted['state'], 'ABORTED')
        self.assertEqual((self.root / 'payload.txt').read_bytes(), before)
        self.assertEqual(auth.load(self.root, plan['proposal']['proposal_id'])['state'], 'FAILED')
        self.assert_not_done()
        fresh = transition.prepare_commit(self.root, ['payload.txt'], 'feat: verified product', RUN)
        self.assertNotEqual(fresh['proposal']['proposal_id'], plan['proposal']['proposal_id'])
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            result = transition.execute(self.root, ['commit', fresh['proposal']['proposal_id']], RUN,
                                        evidence=self.host(), payload=self.payload())
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(auth.load(self.root, plan['proposal']['proposal_id'])['state'], 'FAILED')
        self.assertEqual(auth.load(self.root, fresh['proposal']['proposal_id'])['state'], 'CONSUMED')

    def test_cf_09_epoch_failure_is_resumable(self):
        plan = self.prepare_close()
        with mock.patch.object(self.cf, '_epoch', side_effect=ValueError('CF_EPOCH_WRITE_FAILED')):
            with self.assertRaisesRegex(ValueError, 'CF_EPOCH_WRITE_FAILED'):
                self.close(plan)
        self.assert_not_done()
        sha = self.cf.load(self.root, plan['id'])['closure_sha']
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.product['head'])
        self.assertEqual(self.close(plan)['head'], sha)

    def test_cf_10_note_write_failure_is_resumable(self):
        plan = self.prepare_close()
        with mock.patch.object(transition, '_write_mendix_note', side_effect=RuntimeError('note provider failed')):
            with self.assertRaisesRegex(RuntimeError, 'note provider failed'):
                self.cf.execute(self.root, plan['id'], evidence=self.host(), payload=self.payload())
        self.assert_not_done()
        sha = self.cf.load(self.root, plan['id'])['closure_sha']
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.product['head'])
        self.assertEqual(self.close(plan)['head'], sha)

    def test_cf_11_note_verification_failure_never_promotes(self):
        plan = self.prepare_close()
        def invalid(root, mpr, sha):
            _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(PLACEHOLDER), sha)
        with mock.patch.object(transition, '_write_mendix_note', side_effect=invalid):
            with self.assertRaisesRegex(ValueError, 'CF_NOTE_VERIFICATION_FAILED'):
                self.cf.execute(self.root, plan['id'], evidence=self.host(), payload=self.payload())
        self.assert_not_done()
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')

    def test_cf_12_unrelated_product_dirtiness_is_not_adopted(self):
        self.write('payload.txt', 'unrelated later work\n')
        before = (self.root / 'payload.txt').read_bytes()
        with self.assertRaisesRegex(ValueError, 'CF_PREEXISTING_WORKTREE_CHANGES'):
            self.prepare_close()
        self.assertEqual((self.root / 'payload.txt').read_bytes(), before)
        self.assert_not_done()

    def test_cf_13_preexisting_consumer_lifecycle_changes_preserved(self):
        import yaml
        relative = 'planning/lifecycle/process-state.yaml'
        process = yaml.safe_load((self.root / relative).read_text())
        process['waves']['W01']['phase'] = 'done'
        self.write_yaml(relative, process)
        before = (self.root / relative).read_bytes()
        with self.assertRaisesRegex(ValueError, 'CF_PREEXISTING_WORKTREE_CHANGES'):
            self.prepare_close()
        self.assertEqual((self.root / relative).read_bytes(), before)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.product['head'])

    def test_cf_14_subagent_cannot_finalize(self):
        plan = self.prepare_close()
        with self.assertRaisesRegex(ValueError, 'SUBAGENT_COMMIT_DENIED'):
            self.cf.execute(self.root, plan['id'], evidence=self.host('SUBAGENT'), payload=self.payload())
        self.assert_not_done()
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')

    def test_cf_15_main_scope_approval_is_consumed_only_once(self):
        plan = self.prepare_close()
        self.close(plan)
        lease = auth.load(self.root, plan['proposal_id'])
        self.assertEqual(lease['state'], 'CONSUMED')
        approvals = [event['actor'] for event in lease['audit'] if event['state'] == 'AUTHORIZED']
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0]['execution_identity']['execution_role'], 'MAIN')

    def test_cf_16_missing_commit_authorization_denied(self):
        plan = self.prepare_close()
        host = enforcement.HostBoundaryEvidence(attest_execution_identity=self.host().attest_execution_identity)
        with self.assertRaisesRegex(ValueError, 'CF_EXPLICIT_COMMIT_AUTHORIZATION_REQUIRED'):
            self.cf.execute(self.root, plan['id'], evidence=host, payload=self.payload())
        self.assert_not_done()
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), self.product['head'])

    def test_cf_17_incomplete_gates_fail_closed(self):
        import yaml
        path = 'planning/lifecycle/process-state.yaml'
        process = yaml.safe_load((self.root / path).read_text())
        process['waves']['W01']['gates']['quality_gate']['result'] = 'failed'
        self.write_yaml(path, process)
        with self.assertRaisesRegex(ValueError, 'CF_EXIT_GATE_INCOMPLETE'):
            self.cf._targets(self.root)
        self.assert_not_done()

    def test_cf_18_typed_commit_task_can_remain_pending_during_verification(self):
        facts = transition.guard.load_project_facts(self.root)
        facts.process_state['waves']['W01']['phase'] = 'implementing'
        request = {'mission_id': facts.mission['mission_id'], 'wave_id': 'W01', 'target_phase': 'verifying',
            'implementation_completion': {'state': 'implementation_terminal', 'evidence_references': []}}
        self.assertEqual(transition.guard.can_transition(facts, request)['verdict'], 'pass')
        self.assert_not_done()
        plan = self.prepare_close()
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')

    def test_cf_19_resume_after_process_restart(self):
        import subprocess
        plan = self.prepare_close()
        with mock.patch.object(self.cf, '_publish', side_effect=KeyboardInterrupt('process boundary')):
            with self.assertRaises(KeyboardInterrupt):
                self.close(plan)
        self.assert_not_done()
        script = "\n".join([
            'import sys,json',
            'from pathlib import Path',
            'root,source,identifier=sys.argv[1:]',
            "sys.path[:0]=[str(Path(source)/'tests'),str(Path(source)/'scripts'),str(Path(source)/'experiments/control-plane')]",
            'import test_commit_transaction as fixture',
            'import commit_finalization as cf',
            "host=fixture.CommitTransactionTests('runTest');host.root=Path(root)",
            'print(json.dumps(cf.execute(Path(root),identifier,evidence=host.host(),payload=host.payload())))'])
        result = subprocess.run([sys.executable, '-c', script, str(self.root), str(ROOT), plan['id']],
                                capture_output=True, text=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'status', '--porcelain'), '')

    def test_cf_20_push_authority_absent_and_parent_receipt_preserved(self):
        plan = self.prepare_close()
        before = (self.root / '.mxagile/state/runs/head-transition.json').read_bytes()
        result = self.close(plan)
        self.assertFalse(result['push_authorized'])
        self.assertEqual((self.root / '.mxagile/state/runs/head-transition.json').read_bytes(), before)
        payload = {'tool_name': 'Bash', 'tool_input': {'command': 'git push'}, 'session_id': 'SESSION-main', 'tool_use_id': 'TOOL-push'}
        self.assertNotEqual(enforcement.decide(self.root, payload, evidence=self.host())['decision'], 'allow')

    def test_typed_task_cannot_be_completed_or_untyped_by_ordinary_write(self):
        import yaml
        path = self.root / 'planning/checklists/W01-implementation-checklist.yaml'
        original = yaml.safe_load(path.read_text())
        for strip_boundary in (False, True):
            candidate = __import__('copy').deepcopy(original)
            candidate['tasks'][-1]['status'] = 'done'
            if strip_boundary:
                del candidate['tasks'][-1]['completion_boundary']
            payload = {'tool_name': 'Write', 'tool_input': {'file_path': str(path), 'content': yaml.safe_dump(candidate)}}
            result = enforcement._prevalidate_candidate(self.root, payload)
            self.assertEqual(result['reason'], 'CANONICAL_FINALIZATION_REQUIRED', result)
        self.assert_not_done()

    def test_pending_closure_blocks_prevalidated_mutation(self):
        self.prepare_close()
        payload = {'tool_name': 'Edit', 'tool_input': {'file_path': str(self.root / 'planning/lifecycle/process-state.yaml')},
                   'session_id': 'SESSION-main', 'tool_use_id': 'TOOL-edit', 'cwd': str(self.root)}
        with mock.patch.object(enforcement, '_prevalidate_candidate', return_value={'decision': 'allow'}) as validator:
            result = enforcement.decide(self.root, payload, evidence=self.host())
        self.assertEqual(result['decision'], 'deny')
        self.assertEqual(result['reason'], 'COMMIT_FINALIZATION_PENDING')
        validator.assert_not_called()
        self.assert_not_done()

    def test_completed_metadata_repair_requires_fresh_scope_preserves_user_work(self):
        plan = self.prepare_close()
        completed = self.close(plan)
        original = (self.root / auth.STORE / (plan['proposal_id'] + '.json')).read_bytes()
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(PLACEHOLDER), completed['head'])
        self.assertTrue(self.cf.completed_metadata_degraded(self.root, completed['head']))
        edit = {'tool_name': 'Edit', 'tool_input': {'file_path': str(self.root / 'planning/lifecycle/process-state.yaml')},
                'session_id': 'SESSION-main', 'tool_use_id': 'TOOL-edit', 'cwd': str(self.root)}
        with mock.patch.object(enforcement, '_prevalidate_candidate', return_value={'decision': 'allow'}) as validator:
            decision = enforcement.decide(self.root, edit, evidence=self.host())
        self.assertEqual(decision['reason'], 'COMMIT_FINALIZATION_METADATA_DEGRADED')
        validator.assert_not_called()
        self.write('app.mpr', 'unrelated future local model\n')
        self.write('user-later.txt', 'later user work\n')
        _git(self.root, 'add', 'app.mpr')
        before = {p: (self.root / p).read_bytes() for p in ('app.mpr', 'user-later.txt', '.concord/context-epoch.yaml',
                  'planning/lifecycle/process-state.yaml', 'planning/mission/mission-state.yaml')}
        index = transition._git_bytes(self.root, 'ls-files', '--stage', '-z')
        host = enforcement.HostBoundaryEvidence(attest_execution_identity=self.host().attest_execution_identity)
        with self.assertRaisesRegex(ValueError, 'CF_FRESH_METADATA_APPROVAL_REQUIRED'):
            self.cf.repair_metadata(self.root, plan['id'], RUN, evidence=host, payload=self.payload('repair'))
        calls = []
        def historical_note(root, mpr, sha):
            calls.append(sha)
            _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(VALID), sha)
        with mock.patch.object(transition, '_write_mendix_note', side_effect=historical_note):
            result = self.cf.repair_metadata(self.root, plan['id'], RUN, evidence=self.host(), payload=self.payload('repair'))
        self.assertEqual(result['state'], 'METADATA_REPAIRED')
        self.assertFalse(self.cf.completed_metadata_degraded(self.root, completed['head']))
        self.assertEqual(calls, [completed['head']])
        self.assertEqual((self.root / auth.STORE / (plan['proposal_id'] + '.json')).read_bytes(), original)
        self.assertEqual(transition._git_bytes(self.root, 'ls-files', '--stage', '-z'), index)
        self.assertEqual({p: (self.root / p).read_bytes() for p in before}, before)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), completed['head'])
        with mock.patch.object(transition, '_write_mendix_note') as writer:
            replay = self.cf.repair_metadata(self.root, plan['id'], RUN, evidence=self.host(), payload=self.payload('repair'))
        self.assertEqual(replay['state'], 'ALREADY_METADATA_COMPLETE')
        writer.assert_not_called()

    def test_private_commit_before_receipt_reuses_owned_object(self):
        plan = self.prepare_close()
        with mock.patch.object(self.cf, '_accept_commit', side_effect=KeyboardInterrupt('commit before receipt')):
            with self.assertRaises(KeyboardInterrupt):
                self.close(plan)
        receipt = self.cf.load(self.root, plan['id'])
        self.assertEqual(receipt['stage'], 'COMMIT_READY')
        self.assert_not_done()
        prospective = self.cf._value(self.root, 'rev-parse', 'HEAD', env=self.cf._private_environment(self.root, receipt))
        result = self.close(plan)
        self.assertEqual(result['head'], prospective)
        self.assertEqual(_git(self.root, 'rev-list', '--count', self.product['head'] + '..HEAD'), '1')

    def test_partial_lifecycle_publication_resumes_without_overwrite(self):
        import yaml
        plan = self.prepare_close()
        original = self.cf.atomic_replace
        process_path = self.root / 'planning/lifecycle/process-state.yaml'
        def interrupt(path, data):
            if path == process_path:
                raise KeyboardInterrupt('after task before wave file')
            return original(path, data)
        with mock.patch.object(self.cf, 'atomic_replace', side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.close(plan)
        receipt = self.cf.load(self.root, plan['id'])
        self.assertEqual(receipt['stage'], 'PUBLICATION_READY')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), receipt['closure_sha'])
        self.assertEqual(yaml.safe_load(process_path.read_text())['waves']['W01']['phase'], 'verifying')
        self.assertEqual(yaml.safe_load((self.root / 'planning/checklists/W01-implementation-checklist.yaml').read_text())['tasks'][-1]['status'], 'done')
        self.assertEqual(transition.note_inventory(self.root, [receipt['closure_sha']])[0]['state'], 'NOTE_VALID')
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'status', '--porcelain'), '')

    def test_consumed_lease_before_final_receipt_is_idempotent(self):
        plan = self.prepare_close()
        original = auth.finish
        def after_finish(root, proposal, lease, result, **kwargs):
            value = original(root, proposal, lease, result, **kwargs)
            if proposal == plan['proposal_id'] and kwargs.get('complete'):
                raise KeyboardInterrupt('after consume before receipt')
            return value
        with mock.patch.object(auth, 'finish', side_effect=after_finish):
            with self.assertRaises(KeyboardInterrupt):
                self.close(plan)
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'CONSUMED')
        self.assertEqual(self.close(plan)['state'], 'COMPLETED')
        lease = auth.load(self.root, plan['proposal_id'])
        self.assertEqual(sum(item['state'] == 'CONSUMED' for item in lease['audit']), 1)
        self.assertFalse((__import__('pathlib').Path(transition.identity(self.root)['git_dir']) / 'index.lock').exists())

    def test_receipt_stage_cannot_replace_consumed_scope_authority(self):
        plan = self.prepare_close()
        plan['stage'] = 'AUTHORIZED'
        plan['lease_id'] = 'caller-invented-lease'
        self.cf._save(self.root, plan)
        with self.assertRaisesRegex(ValueError, 'CF_ACTIVE_LEASE_REQUIRED'):
            self.close(plan)
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'PROPOSED')
        self.assert_not_done()

    def test_preparation_interruption_leaves_inert_proposal_and_fresh_retry(self):
        captured = []
        original = auth.propose
        def observe(root, proposal):
            result = original(root, proposal)
            captured.append(result['proposal']['proposal_id'])
            return result
        with mock.patch.object(auth, 'propose', side_effect=observe), \
             mock.patch.object(self.cf, '_save', side_effect=KeyboardInterrupt('proposal before receipt')):
            with self.assertRaises(KeyboardInterrupt):
                self.prepare_close()
        self.assertFalse(auth.active(self.root))
        self.assertEqual(auth.load(self.root, captured[0])['state'], 'PROPOSED')
        recovered = self.prepare_close()
        self.assertNotEqual(recovered['proposal_id'], captured[0])
        self.assertEqual(self.close(recovered)['state'], 'COMPLETED')

    def test_metadata_repair_authorized_before_consume_resumes_without_regrant(self):
        plan = self.prepare_close()
        completed = self.close(plan)
        _git(self.root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(PLACEHOLDER), completed['head'])
        with mock.patch.object(auth, 'consume', side_effect=KeyboardInterrupt('approval before consume')):
            with self.assertRaises(KeyboardInterrupt):
                self.cf.repair_metadata(self.root, plan['id'], RUN, evidence=self.host(), payload=self.payload('repair'))
        proposal = auth.active(self.root)['proposal']['proposal_id']
        self.assertEqual(auth.load(self.root, proposal)['state'], 'AUTHORIZED')
        def historical_note(root, mpr, sha):
            _git(root, 'notes', '--ref=mx_metadata', 'add', '-f', '-m', json.dumps(VALID), sha)
        with mock.patch.object(transition, '_write_mendix_note', side_effect=historical_note), \
             mock.patch.object(auth, 'grant_main_commit') as grant:
            result = self.cf.repair_metadata(self.root, plan['id'], RUN, evidence=self.host(), payload=self.payload('repair'))
        self.assertEqual(result['state'], 'METADATA_REPAIRED')
        grant.assert_not_called()

    def test_unused_preparation_cancel_preserves_bytes_and_allows_fresh_approval(self):
        plan = self.prepare_close()
        before = {p: (self.root / p).read_bytes() for p in plan['targets']}
        self.assertEqual(self.cf.cancel(self.root, plan['id'], evidence=self.host(), payload=self.payload('cancel'))['state'], 'REVOKED')
        self.assertEqual({p: (self.root / p).read_bytes() for p in before}, before)
        self.assertFalse(self.cf.pending(self.root))
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'STALE')
        fresh = self.prepare_close()
        self.assertNotEqual(fresh['id'], plan['id'])
        self.assertEqual(self.close(fresh)['state'], 'COMPLETED')

    def fail_atomic_publish(self, phase='verifying'):
        from epoch_publish_fault import EpochPublishFault
        plan = self.prepare_close()
        probe = EpochPublishFault(self.root, plan['id'], phase)
        self.addCleanup(probe.cleanup)
        before_epoch = (self.root / '.concord/context-epoch.yaml').read_bytes()
        originals = {path: (self.root / path).read_bytes() for path in plan['targets']}
        with probe, self.assertRaisesRegex(ValueError, 'CF_EPOCH_WRITE_FAILED'):
            self.close(plan)
        failed = self.cf.load(self.root, plan['id'])
        self.assertEqual(failed['stage'], 'COMMIT_CREATED' if phase == 'verifying' else 'METADATA_VERIFIED')
        self.assertEqual(failed['failures'][-1]['kind'], 'FAILED_RESUMABLE')
        self.assertNotIn('COMPLETED', failed['history'])
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'INCOMPLETE')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), plan['base']['head'])
        self.assertEqual({path: (self.root / path).read_bytes() for path in originals}, originals)
        self.assertEqual((self.root / 'user.txt').read_text(), 'user-owned baseline\n')
        self.assert_not_done()
        checkpoint = self.cf._directory(self.root, plan) / ('checkpoint-' + phase + '.json')
        witness = json.loads(checkpoint.read_text())
        self.assertEqual(witness['transition_id'], plan['id'])
        self.assertEqual(witness['head'], failed['closure_sha'])
        self.assertEqual(witness['before_sha256'], failed['epoch_before'])
        self.assertNotEqual(witness['before_sha256'], witness['after_sha256'])
        self.assertEqual(len(probe.attempts()), 1 if phase == 'verifying' else 2)
        self.assertFalse(probe.marker.exists())
        self.assertIn('TEST_ONLY_ATOMIC_EPOCH_PUBLISH_FAILED', probe.native_results[-1]['stderr'])
        self.assertNotEqual(probe.native_results[-1]['exit_code'], 0)
        self.assertNotIn('Checkpoint written:', probe.native_results[-1]['stdout'])
        if phase == 'verifying':
            self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), before_epoch)
            self.assertEqual(self.notes, [])
        return plan, probe

    def resume_close(self, plan):
        with mock.patch.object(transition, '_write_mendix_note', side_effect=self.note):
            return self.cf.controlled_call(self.root, ['--project-root', str(self.root), 'resume', '--id', plan['id']],
                                           evidence=self.host(), payload=self.payload('resume'))

    def assert_publish_resume_once(self, plan, probe):
        import yaml
        failed = self.cf.load(self.root, plan['id'])
        closure = failed['closure_sha']
        with probe, mock.patch.object(auth, 'grant_main_commit') as grant:
            resumed = self.resume_close(plan)
            self.assertEqual(resumed, 'canonical_wave_finalization')
            before_notes = _git(self.root, 'rev-parse', 'refs/notes/mx_metadata')
            record = self.cf.load(self.root, plan['id'])
            self.assertEqual(record['stage'], 'COMPLETED')
            self.assertEqual(self.cf.execute(self.root, plan['id'], evidence=self.host(),
                                             payload=self.payload('resume'))['state'], 'ALREADY_COMPLETED')
            self.assertEqual(self.cf.load(self.root, plan['id']), record)
            self.assertEqual(_git(self.root, 'rev-parse', 'refs/notes/mx_metadata'), before_notes)
            grant.assert_not_called()
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), closure)
        self.assertEqual(_git(self.root, 'rev-list', '--count', plan['base']['head'] + '..HEAD'), '1')
        self.assertEqual(len(probe.attempts()), 3)
        self.assertEqual(self.notes, [closure])
        for stage in ('COMMIT_CREATED', 'EPOCH_WRITTEN', 'METADATA_VERIFIED', 'PUBLICATION_READY', 'COMPLETED'):
            self.assertEqual(record['history'].count(stage), 1, stage)
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'CONSUMED')
        self.assertEqual(_git(self.root, 'status', '--porcelain'), '')
        self.assertEqual((self.root / 'user.txt').read_text(), 'user-owned baseline\n')
        self.assertEqual(yaml.safe_load((self.root / 'planning/lifecycle/process-state.yaml').read_text())['waves']['W01']['phase'], 'done')
        epoch = (self.root / '.concord/context-epoch.yaml').read_text()
        self.assertIn('current_phase: done', epoch)
        push_payload = {'tool_name': 'Bash', 'tool_input': {'command': 'git push'},
                        'session_id': 'SESSION-main', 'tool_use_id': 'TOOL-push-after-resume'}
        self.assertNotEqual(enforcement.decide(self.root, push_payload, evidence=self.host())['decision'], 'allow')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), closure)
        self.assertEqual(_git(self.root, 'rev-parse', 'refs/notes/mx_metadata'), before_notes)
        self.assertEqual(self.cf.load(self.root, plan['id']), record)

    def test_cf_atomic_publish_failure_explicit_resume_and_duplicate_once(self):
        plan, probe = self.fail_atomic_publish()
        self.assert_publish_resume_once(plan, probe)

    def test_cf_done_publish_failure_does_not_complete_public_lifecycle(self):
        plan, probe = self.fail_atomic_publish('done')
        self.assert_publish_resume_once(plan, probe)

    def assert_drift_resume_closed(self, plan, probe, error):
        paths = list(plan['targets']) + ['user.txt', '.concord/context-epoch.yaml']
        receipt = self.cf._directory(self.root, plan) / 'checkpoint-verifying.json'
        before = {path: (self.root / path).read_bytes() for path in paths}
        checkpoint = receipt.read_bytes()
        head = _git(self.root, 'rev-parse', 'HEAD')
        notes = _git(self.root, 'rev-parse', 'refs/notes/mx_metadata')
        attempts = len(probe.attempts())
        with probe, self.assertRaisesRegex(ValueError, error):
            self.resume_close(plan)
        self.assertEqual({path: (self.root / path).read_bytes() for path in paths}, before)
        self.assertEqual(receipt.read_bytes(), checkpoint)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), head)
        self.assertEqual(_git(self.root, 'rev-parse', 'refs/notes/mx_metadata'), notes)
        self.assertEqual(len(probe.attempts()), attempts)
        self.assertEqual(self.notes, [])
        self.assert_not_done()

    def test_cf_publish_resume_rejects_head_drift(self):
        plan, probe = self.fail_atomic_publish()
        _git(self.root, 'commit', '--allow-empty', '-qm', 'own fixture HEAD drift')
        self.assert_drift_resume_closed(plan, probe, 'CF_HEAD_DRIFT')

    def test_cf_publish_resume_rejects_epoch_drift(self):
        plan, probe = self.fail_atomic_publish()
        epoch = self.root / '.concord/context-epoch.yaml'
        epoch.write_bytes(epoch.read_bytes() + b'\n# own fixture epoch drift\n')
        self.assert_drift_resume_closed(plan, probe, 'CF_EPOCH_USER_DRIFT')

    def test_cf_publish_resume_rejects_lifecycle_drift(self):
        plan, probe = self.fail_atomic_publish()
        lifecycle = self.root / 'planning/lifecycle/process-state.yaml'
        lifecycle.write_bytes(lifecycle.read_bytes() + b'\n ')
        self.assert_drift_resume_closed(plan, probe, 'CF_LIFECYCLE_USER_DRIFT')

    def test_cf_publish_resume_rejects_receipt_identity_drift(self):
        plan, probe = self.fail_atomic_publish()
        path = self.cf._path(self.root, plan['id'])
        record = json.loads(path.read_text())
        record['id'] = 'CF-' + '0' * 32
        path.write_text(json.dumps(record))
        self.assert_drift_resume_closed(plan, probe, 'CF_BINDING_INVALID')

    def test_cf_publish_resume_preserves_and_rejects_user_work_drift(self):
        plan, probe = self.fail_atomic_publish()
        (self.root / 'user.txt').write_text('preserve user work after interrupted publish\n')
        self.assert_drift_resume_closed(plan, probe, 'CF_UNRELATED_WORKTREE_DRIFT')

    def test_cf_publish_resume_rejects_private_commit_witness_drift(self):
        plan, probe = self.fail_atomic_publish()
        path = self.cf._path(self.root, plan['id'])
        record = json.loads(path.read_text())
        record['closure_sha'] = plan['base']['head']
        path.write_text(json.dumps(record))
        self.assert_drift_resume_closed(plan, probe, 'CF_COMMIT_WITNESS_DRIFT')

    def test_cf_publish_resume_rejects_checkpoint_identity_drift(self):
        plan, probe = self.fail_atomic_publish()
        path = self.cf._directory(self.root, plan) / 'checkpoint-verifying.json'
        checkpoint = json.loads(path.read_text())
        checkpoint['transition_id'] = 'CF-' + '0' * 32
        path.write_text(json.dumps(checkpoint))
        self.assert_drift_resume_closed(plan, probe, 'CF_CHECKPOINT_WITNESS_DRIFT')

    def test_cf_publish_resume_across_fresh_process(self):
        plan, probe = self.fail_atomic_publish()
        closure = self.cf.load(self.root, plan['id'])['closure_sha']
        child = '''
import json, sys
from pathlib import Path
from unittest import mock
import test_commit_transaction as fixture
import commit_finalization as cf
from epoch_publish_fault import EpochPublishFault
case = fixture.WaveFinalizationTests('runTest')
case.root, case.cf, case.notes = Path(sys.argv[1]), cf, []
with EpochPublishFault.attach(Path(sys.argv[3])), mock.patch.object(fixture.transition, '_write_mendix_note', side_effect=case.note):
    result = case.resume_close({'id': sys.argv[2]})
print(json.dumps({'result': result, 'state': cf.load(case.root, sys.argv[2])['stage'], 'notes': case.notes}))
'''
        result = subprocess.run([sys.executable, '-c', child, str(self.root), plan['id'], str(probe.directory)],
                                cwd=ROOT / 'tests', capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        resumed = json.loads(result.stdout.splitlines()[-1])
        self.assertEqual(resumed['result'], 'canonical_wave_finalization')
        self.assertEqual(resumed['state'], 'COMPLETED')
        self.assertEqual(resumed['notes'], [closure])
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), closure)
        self.assertEqual(_git(self.root, 'rev-list', '--count', plan['base']['head'] + '..HEAD'), '1')
        self.assertEqual(len(probe.attempts()), 3)
        before_notes = _git(self.root, 'rev-parse', 'refs/notes/mx_metadata')
        record = self.cf.load(self.root, plan['id'])
        with probe:
            self.assertEqual(self.cf.execute(self.root, plan['id'], evidence=self.host(),
                                             payload=self.payload('resume'))['state'], 'ALREADY_COMPLETED')
        self.assertEqual(self.cf.load(self.root, plan['id']), record)
        self.assertEqual(_git(self.root, 'rev-parse', 'refs/notes/mx_metadata'), before_notes)
        self.assertEqual(len(probe.attempts()), 3)
        self.assertEqual(self.notes, [])

    def bounded_probe(self, plan, limits, *, crash=False):
        from epoch_publish_fault import EpochPublishFault
        probe = EpochPublishFault(self.root, plan['id'], native_plan=limits, crash_after_1175=crash)
        self.addCleanup(probe.cleanup)
        return probe

    def assert_finalization_once(self, plan):
        record = self.cf.load(self.root, plan['id'])
        self.assertEqual(record['stage'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), record['closure_sha'])
        self.assertEqual(_git(self.root, 'rev-list', '--count', plan['base']['head'] + '..HEAD'), '1')
        for stage in ('COMMIT_CREATED', 'EPOCH_WRITTEN', 'METADATA_VERIFIED', 'PUBLICATION_READY', 'COMPLETED'):
            self.assertEqual(record['history'].count(stage), 1, stage)
        before_notes = _git(self.root, 'rev-parse', 'refs/notes/mx_metadata')
        with mock.patch.object(transition, '_write_mendix_note') as notes:
            self.assertEqual(self.cf.execute(self.root, plan['id'], evidence=self.host(), payload=self.payload('resume'))['state'], 'ALREADY_COMPLETED')
            notes.assert_not_called()
        self.assertEqual(self.cf.load(self.root, plan['id']), record)
        self.assertEqual(_git(self.root, 'rev-parse', 'refs/notes/mx_metadata'), before_notes)
        self.assertEqual((self.root / 'user.txt').read_text(), 'user-owned baseline\n')
        self.assertEqual(_git(self.root, 'status', '--porcelain'), '')
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'CONSUMED')

    def assert_retry_evidence(self, kind, count):
        groups = []
        for path in (self.root / '.concord/atomic-replace-attempts').glob('*-' + kind + '.jsonl'):
            entries = [json.loads(line) for line in path.read_text().splitlines()]
            groups.append(entries)
        self.assertTrue(any(sum(e['outcome'] == 'STARTED' for e in g) == count and g[-1]['outcome'] == 'REPLACED' for g in groups), groups)
        self.assertTrue(all(e['attempt'] <= 3 and e['max_attempts'] == 3 for g in groups for e in g))

    def test_retry_k_private_receipt_1175_then_success(self):
        plan, _ = self.fail_atomic_publish()
        probe = self.bounded_probe(plan, {'verifying:receipt': 1})
        with probe:
            self.assertEqual(self.resume_close(plan), 'canonical_wave_finalization')
        self.assert_retry_evidence('receipt', 2)
        self.assertEqual(self.notes, [self.cf.load(self.root, plan['id'])['closure_sha']])
        self.assert_finalization_once(plan)

    def test_retry_l_epoch_1175_then_success(self):
        plan = self.prepare_close()
        probe = self.bounded_probe(plan, {'verifying:epoch': 1})
        with probe:
            self.assertEqual(self.close(plan)['state'], 'COMPLETED')
        self.assert_retry_evidence('epoch', 2)
        self.assertEqual(self.notes, [self.cf.load(self.root, plan['id'])['closure_sha']])
        self.assert_finalization_once(plan)

    def test_retry_m_receipt_recovers_epoch_exhausts_explicit_resume(self):
        plan, _ = self.fail_atomic_publish()
        probe = self.bounded_probe(plan, {'verifying:receipt': 1, 'verifying:epoch': 3})
        before = (self.root / '.concord/context-epoch.yaml').read_bytes()
        with probe, self.assertRaisesRegex(ValueError, 'CF_EPOCH_WRITE_FAILED'):
            self.resume_close(plan)
        self.assert_not_done()
        failed = self.cf.load(self.root, plan['id'])
        self.assertEqual(failed['stage'], 'COMMIT_CREATED')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), plan['base']['head'])
        self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), before)
        self.assertEqual(self.notes, [])
        self.assertEqual(auth.load(self.root, plan['proposal_id'])['state'], 'INCOMPLETE')
        self.assert_retry_evidence('receipt', 2)
        groups = [[json.loads(line) for line in p.read_text().splitlines()] for p in (self.root / '.concord/atomic-replace-attempts').glob('*-epoch.jsonl')]
        self.assertTrue(any(sum(e['outcome'] == 'STARTED' for e in g) == 3 and g[-1]['outcome'] == 'FAILED_CLOSED' for g in groups))
        with probe:
            self.assertEqual(self.resume_close(plan), 'canonical_wave_finalization')
        self.assert_finalization_once(plan)

    def test_retry_n_receipt_and_epoch_recover_exactly_once(self):
        plan, _ = self.fail_atomic_publish()
        probe = self.bounded_probe(plan, {'verifying:receipt': 2, 'verifying:epoch': 2})
        with probe:
            self.assertEqual(self.resume_close(plan), 'canonical_wave_finalization')
        self.assert_retry_evidence('receipt', 3)
        self.assert_retry_evidence('epoch', 3)
        self.assertEqual(self.notes, [self.cf.load(self.root, plan['id'])['closure_sha']])
        self.assert_finalization_once(plan)

    @staticmethod
    def retry_child_script():
        return '''
import json,sys
from pathlib import Path
import test_commit_transaction as fixture
import commit_finalization as cf
from epoch_publish_fault import EpochPublishFault
case=fixture.WaveFinalizationTests('runTest')
case.root,case.cf,case.notes=Path(sys.argv[1]),cf,[]
with EpochPublishFault.attach(Path(sys.argv[3])):
    result=case.resume_close({'id':sys.argv[2]})
print(json.dumps({'marker':result,'state':cf.load(case.root,sys.argv[2])['stage'],'notes':case.notes}))
'''

    def test_retry_j_process_exit_after_1175_fresh_resume(self):
        plan = self.prepare_close()
        probe = self.bounded_probe(plan, {'verifying:epoch': 1}, crash=True)
        with probe, self.assertRaisesRegex(ValueError, 'CF_EPOCH_WRITE_FAILED'):
            self.close(plan)
        self.assert_not_done()
        self.assertEqual(self.cf.load(self.root, plan['id'])['stage'], 'COMMIT_CREATED')
        self.assertEqual(probe.native_results[-1]['exit_code'], 77)
        records = [json.loads(line) for p in (self.root / '.concord/atomic-replace-attempts').glob('*-epoch.jsonl') for line in p.read_text().splitlines()]
        self.assertTrue(any(e['outcome'] == '1175_RETRY_PENDING' and e['hresult'] == '0x80070497' for e in records))
        result = subprocess.run([sys.executable, '-c', self.retry_child_script(), str(self.root), plan['id'], str(probe.directory)], cwd=ROOT / 'tests', capture_output=True, text=True, timeout=450)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        value = json.loads(result.stdout.splitlines()[-1])
        self.assertEqual(value['marker'], 'canonical_wave_finalization')
        self.assertEqual(value['state'], 'COMPLETED')
        self.assertEqual(value['notes'], [self.cf.load(self.root, plan['id'])['closure_sha']])
        self.assert_finalization_once(plan)

    def test_retry_i_concurrent_resumes_one_mutating_finalization(self):
        plan = self.prepare_close()
        probe = self.bounded_probe(plan, {'verifying:epoch': 1})
        command = [sys.executable, '-c', self.retry_child_script(), str(self.root), plan['id'], str(probe.directory)]
        children = [subprocess.Popen(command, cwd=ROOT / 'tests', stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        results = []
        try:
            for child in children:
                stdout, stderr = child.communicate(timeout=450)
                results.append((child.returncode, stdout, stderr))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        success = [json.loads(out.splitlines()[-1]) for code, out, err in results if code == 0]
        self.assertGreaterEqual(len(success), 1, results)
        self.assertEqual(sum(len(row['notes']) for row in success), 1, results)
        for code, out, err in results:
            if code:
                self.assertIn('LOCK_TIMEOUT', err)
        self.assert_finalization_once(plan)
