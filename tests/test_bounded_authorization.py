"""Generic capability boundaries; no serialized flag or tool success proves human consent."""
import json
from pathlib import Path
import sys
import uuid

from test_control_plane_guard import GuardFixture, ROOT, _git

sys.path.insert(0, str(ROOT / 'scripts'))
import bounded_authorization as bounded


class AuthorizationTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.write('.gitignore', '.concord/\n.mxagile/state/\n')
        self.write('owned.txt', 'Agent-owned candidate\n')
        self.write('other.txt', 'Unrelated user file\n')
        _git(self.root, 'add', '.gitignore')
        _git(self.root, 'commit', '-qm', 'local store exclusions')
        self.resync()

    def prepare(self):
        binding = bounded.snapshot(self.root, ['owned.txt'])
        proposal = {k: binding[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')}
        proposal.update(proposal_id='BOP-' + uuid.uuid4().hex, operation_type='FRAMEWORK_UPDATE_COMPLETION',
            allowed_paths=['owned.txt'], expected_path_hashes=binding['files'], desired_staged_set=['owned.txt'],
            forbidden_paths=['other.txt', '.concord/', bounded.STORE], command_class='BOUND_UPDATE_COMPLETION',
            commit_message='Attested fixture update', authority={'fixture': 'immutable payload proof'},
            guard_blocker='PROTECTED_UPDATE_PAYLOAD', validation_results={'scope': 'PASS'},
            postconditions=['exact commit', 'HEAD == Epoch'], expiry=bounded.expiry(), one_shot=True)
        return bounded.propose(self.root, proposal)

    @staticmethod
    def validate(proposal):
        if proposal['allowed_paths'] != ['owned.txt']:
            raise ValueError('SCOPE_CHANGED')

    def approve(self, record):
        approval = bounded.HostApproval(record['proposal']['proposal_id'], record['proposal_hash'],
                                        'TRUSTED_HOST_TEST_CALLBACK', 'USER-EVENT-fixture')
        return bounded.grant_human(self.root, approval.proposal_id, approval, self.validate)

    def test_serialized_human_flag_is_not_authority(self):
        record = self.prepare()
        with self.assertRaisesRegex(ValueError, 'HUMAN_AUTHORIZATION_NOT_MATERIALIZED'):
            bounded.grant_human(self.root, record['proposal']['proposal_id'],
                                {'human_confirmed': True, 'user_said_yes': True}, self.validate)
        self.assertEqual(bounded.load(self.root, record['proposal']['proposal_id'])['state'],
                         'PREPARED_FOR_HUMAN_AUTHORIZATION')

    def test_exact_grant_is_one_shot_and_audited(self):
        record = self.approve(self.prepare())
        proposal_id = record['proposal']['proposal_id']
        lease = bounded.consume(self.root, proposal_id, record['proposal_hash'], self.validate)
        finished = bounded.finish(self.root, proposal_id, lease['lease_id'], {'scope': 'owned.txt'}, complete=True)
        self.assertEqual(finished['state'], 'CONSUMED')
        self.assertGreaterEqual(len(finished['audit']), 4)
        self.assertFalse(bounded.active(self.root))
        with self.assertRaisesRegex(ValueError, 'AUTHORIZATION_ALREADY_USED'):
            bounded.consume(self.root, proposal_id, record['proposal_hash'], self.validate)

    def test_hash_head_and_staged_set_drift_revoke_the_grant(self):
        for mutation in ('file', 'head', 'index', 'proposal_binding'):
            with self.subTest(mutation=mutation):
                record = self.approve(self.prepare())
                proposal_id = record['proposal']['proposal_id']
                if mutation == 'file':
                    self.write('owned.txt', 'Changed after approval\n')
                elif mutation == 'head':
                    _git(self.root, 'commit', '--allow-empty', '-qm', 'external head')
                elif mutation == 'index':
                    _git(self.root, 'add', 'other.txt')
                else:
                    path = bounded._path(self.root, proposal_id)
                    raw = json.loads(path.read_bytes())
                    raw['binding']['HEAD'] = '0' * 40
                    path.write_text(json.dumps(raw))
                with self.assertRaisesRegex(ValueError, 'AUTHORIZATION_STALE'):
                    bounded.consume(self.root, proposal_id, record['proposal_hash'], self.validate)
                if mutation == 'proposal_binding':
                    path.write_text(json.dumps(record))
                    bounded._save(self.root, record, 'STALE')
                self.write('owned.txt', 'Agent-owned candidate\n')
                _git(self.root, 'reset', '--quiet', '--', 'other.txt')
                self.resync()

    def test_successful_tool_receipt_alone_does_not_materialize_human_approval(self):
        record = self.prepare()
        proposal_id = record['proposal']['proposal_id']
        bounded.request_human(self.root, proposal_id, 'SESSION-fixture', 'TOOL-fixture', self.validate)
        payload = {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash', 'session_id': 'SESSION-fixture',
                   'tool_use_id': 'TOOL-fixture', 'tool_response': {
                       'stdout': json.dumps(bounded.authorization_carrier(self.root, proposal_id))}}
        with self.assertRaisesRegex(ValueError, 'HUMAN_AUTHORIZATION_NOT_MATERIALIZED'):
            bounded.attest_host_request(self.root, proposal_id, payload, self.validate)
        self.assertNotEqual(bounded.load(self.root, proposal_id)['state'], 'AUTHORIZED')
