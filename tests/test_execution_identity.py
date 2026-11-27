"""Synthetic host-bound execution identity regressions; not native acceptance."""
from __future__ import annotations

import dataclasses
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'experiments' / 'control-plane'))
import enforcement


class ExecutionIdentityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='mxagile-identity-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.facts = enforcement.guard.ProjectFacts(root=self.root)
        self.gate = mock.patch.object(enforcement.guard, 'delivery_authorization', return_value={'verdict': 'pass'})
        self.delivery = self.gate.start()
        self.addCleanup(self.gate.stop)
        for target, value in ((enforcement.guard, self.facts),):
            patch = mock.patch.object(target, 'load_project_facts', return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(enforcement, '_persist_event')
        patch.start()
        self.addCleanup(patch.stop)
        if importlib.util.find_spec('protected_git') is not None:
            patch = mock.patch('protected_git.affected', return_value=set())
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.dict('os.environ', {'MXAGILE_RUN_ID': 'RUN-identity-fixture'})
        patch.start()
        self.addCleanup(patch.stop)

    def payload(self, command='git commit -m scoped'):
        return {'tool_name': 'Bash', 'tool_input': {'command': command}, 'cwd': str(self.root),
                'session_id': 'SESSION-fixture', 'tool_use_id': 'TOOL-fixture'}

    def host(self, role='MAIN'):
        import execution_identity as identity
        def attest(request):
            return identity.ExecutionIdentity(
                request=request, execution_role=role, runtime_id='HOST-fixture', execution_id='EXEC-' + role,
                parent_session_id='SESSION-parent' if role == 'SUBAGENT' else None,
                delegation_id='DELEGATION-fixture' if role == 'SUBAGENT' else None,
                agent_type='worker' if role == 'SUBAGENT' else None)
        return enforcement.HostBoundaryEvidence(attest_execution_identity=attest)

    def decide(self, command='git commit -m scoped', role='MAIN'):
        return enforcement.decide(self.root, self.payload(command), evidence=self.host(role))

    def test_r1_attested_main_is_candidate_but_normal_gates_still_apply(self):
        allowed = self.decide()
        self.assertEqual(allowed['decision'], 'allow')
        self.assertEqual(allowed['execution_identity']['execution_role'], 'MAIN')
        self.delivery.return_value = {'verdict': 'fail', 'must_findings': [{'code': 'SCOPE_NOT_AUTHORIZED'}]}
        blocked = self.decide()
        self.assertEqual(blocked['decision'], 'deny')
        self.assertIn('SCOPE_NOT_AUTHORIZED', blocked['reason'])

    def test_alternate_shell_tool_does_not_bypass_identity(self):
        payload = self.payload()
        payload['tool_name'] = 'powershell'
        result = enforcement.decide(self.root, payload, evidence=self.host('SUBAGENT'))
        self.assertEqual(result['decision'], 'deny')
        self.assertEqual(result['reason'], 'SUBAGENT_COMMIT_DENIED')
        self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')

    def test_main_push_still_requires_separate_developer_approval(self):
        result = self.decide('git push origin HEAD')
        self.assertEqual(result['decision'], 'ask')
        self.assertEqual(result['reason'], 'PUBLICATION_REQUIRES_DEVELOPER_APPROVAL')

    def test_r2_subagent_cannot_commit_including_mxcli_wrapper(self):
        for command in ('git commit -m scoped', 'git -C . commit -m scoped',
                        'mxcli git commit -p app.mpr -m scoped', 'git status; git commit -m scoped',
                        'git -c alias.checkpoint=commit checkpoint -m scoped', 'git commit-tree abc'):
            with self.subTest(command=command):
                denied = self.decide(command, 'SUBAGENT')
                self.assertEqual(denied['decision'], 'deny')
                self.assertEqual(denied['reason'], 'SUBAGENT_COMMIT_DENIED')

    def test_r3_subagent_cannot_push(self):
        for command in ('git push origin HEAD', 'mxcli git commit -p app.mpr -m scoped --push',
                        'mxcli git commit -p app.mpr -m scoped --push=true'):
            with self.subTest(command=command):
                denied = self.decide(command, 'SUBAGENT')
                self.assertEqual(denied['decision'], 'deny')
                self.assertEqual(denied['reason'], 'SUBAGENT_PUSH_DENIED')

    def test_r4_subagent_cannot_finalize_commit_metadata(self):
        for command in ('mxcli git note -p app.mpr abc --write',
                        'mxcli -p app.mpr git note abc --write',
                        'git notes --ref=mx_metadata add -m note abc',
                        'mxcli git doctor -p app.mpr --fix --version 11.16.0',
                        'mxcli git note -p app.mpr abc --write=true', 'mxcli git doctor -p app.mpr --fix=true'):
            with self.subTest(command=command):
                denied = self.decide(command, 'SUBAGENT')
                self.assertEqual(denied['decision'], 'deny')
                self.assertEqual(denied['reason'], 'SUBAGENT_COMMIT_METADATA_DENIED')

    def test_r5_unknown_never_inherits_main_even_in_main_worktree(self):
        for command in ('git commit -m scoped', 'git commit -m "--dry-run"', 'git commit -m "--help"',
                        'git push origin HEAD', 'mxcli git note -p app.mpr abc --write'):
            denied = enforcement.decide(self.root, self.payload(command))
            self.assertEqual(denied['decision'], 'deny')
            self.assertEqual(denied['execution_identity']['execution_role'], 'UNKNOWN')
            self.assertEqual(denied['reason'], 'EXECUTION_IDENTITY_NOT_ATTESTED')

    def test_r6_serialized_spoof_missing_binding_or_stale_host_proof_fail_closed(self):
        payload = self.payload()
        payload.update(execution_role='MAIN', execution_id='EXEC-main', agent_type='main',
                       parent_session_id=None, delegation_id=None)
        payload['tool_input']['execution_role'] = 'MAIN'
        self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
        evidence = self.host()
        for mutation in ('missing_session', 'missing_tool', 'serialized', 'stale_command', 'invalid_parent', 'host_error'):
            with self.subTest(mutation=mutation):
                candidate = self.payload()
                callback = evidence.attest_execution_identity
                if mutation == 'missing_session':
                    candidate.pop('session_id')
                elif mutation == 'missing_tool':
                    candidate.pop('tool_use_id')
                elif mutation == 'serialized':
                    callback = lambda r: dataclasses.asdict(evidence.attest_execution_identity(r))
                elif mutation == 'stale_command':
                    callback = lambda r: dataclasses.replace(evidence.attest_execution_identity(r),
                        request=dataclasses.replace(r, arguments_sha256='0' * 64))
                elif mutation == 'invalid_parent':
                    callback = lambda r: dataclasses.replace(evidence.attest_execution_identity(r), parent_session_id='parent')
                elif mutation == 'host_error':
                    def callback(r):
                        raise RuntimeError('host unavailable')
                result = enforcement.decide(self.root, candidate,
                    evidence=enforcement.HostBoundaryEvidence(attest_execution_identity=callback))
                self.assertEqual(result['decision'], 'deny')
                self.assertEqual(result['execution_identity']['execution_role'], 'UNKNOWN')

    def test_r7_shared_worktree_does_not_confer_parent_authority(self):
        self.assertEqual(self.decide(role='MAIN')['decision'], 'allow')
        self.assertEqual(self.decide(role='SUBAGENT')['decision'], 'deny')
        self.assertEqual(enforcement.decide(self.root, self.payload())['decision'], 'deny')

    def test_r8_handback_does_not_upgrade_child_main_resumes_with_own_identity(self):
        child = self.payload()
        child['tool_input']['handback'] = {'main_consumed': True, 'execution_role': 'MAIN'}
        self.assertEqual(enforcement.decide(self.root, child, evidence=self.host('SUBAGENT'))['decision'], 'deny')
        main = self.payload()
        main['tool_use_id'] = 'TOOL-after-handback'
        self.assertEqual(enforcement.decide(self.root, main, evidence=self.host())['decision'], 'allow')

    def test_unknown_identity_does_not_block_ordinary_implementation(self):
        payload = {'tool_name': 'Write', 'tool_input': {
            'file_path': str(self.root / 'javascriptsource' / 'module' / 'implementation.js'),
            'content': 'export const value = 1;'}}
        result = enforcement.decide(self.root, payload)
        self.assertEqual(result['decision'], 'allow')
        self.assertNotIn('execution_identity', result)

    def test_read_only_metadata_preview_and_commit_subject_are_not_identity_proofs_or_mutations(self):
        for command in ('git status', 'git log --oneline', 'echo "git commit"',
                        'mxcli git note -p app.mpr abc', 'mxcli git doctor -p app.mpr',
                        'git notes --ref=mx_metadata show abc', 'git cat-file blob abc', 'git rev-list HEAD'):
            result = enforcement.decide(self.root, self.payload(command))
            self.assertEqual(result['decision'], 'allow')
            self.assertNotIn('execution_identity', result)


if __name__ == '__main__':
    unittest.main()
