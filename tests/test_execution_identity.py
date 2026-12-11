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
        self.assertEqual(result['decision'], 'deny')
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
        for command in ('git commit -m "--dry-run" --no-verify', 'git -c core.hooksPath=/dev/null commit -m scoped',
                        'git status; git commit -m scoped',
                        'git push origin HEAD', 'mxcli git note -p app.mpr abc --write'):
            with self.subTest(command=command):
                denied = enforcement.decide(self.root, self.payload(command))
                self.assertEqual(denied['decision'], 'deny')
                self.assertEqual(denied['execution_identity']['execution_role'], 'UNKNOWN')
                self.assertEqual(denied['reason'], 'EXECUTION_IDENTITY_NOT_ATTESTED')

    def test_r5b_unattested_plain_commit_asks_the_human_instead_of_inheriting_main(self):
        # Without a host identity provider the host permission dialog is the human witness
        # for a plain local commit. It never becomes an automatic allow.
        for command in ('git commit -m scoped', 'git commit -m "--help"'):
            with self.subTest(command=command):
                result = enforcement.decide(self.root, self.payload(command))
                self.assertEqual(result['decision'], 'ask')
                self.assertEqual(result['execution_identity']['execution_role'], 'UNKNOWN')
                self.assertEqual(result['reason'], 'COMMIT_REQUIRES_HOST_CONFIRMATION')
                self.assertEqual(enforcement.hook_output(result)['hookSpecificOutput']['permissionDecision'], 'ask')
        subagent = self.payload()
        subagent['agent_id'] = 'AGENT-child'
        self.assertEqual(enforcement.decide(self.root, subagent)['decision'], 'deny')
        self.delivery.return_value = {'verdict': 'fail', 'must_findings': [{'code': 'SCOPE_NOT_AUTHORIZED'}]}
        self.assertEqual(enforcement.decide(self.root, self.payload())['decision'], 'deny')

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
        self.assertEqual(enforcement.decide(self.root, self.payload())['decision'], 'ask')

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


class CopilotNativeHostTests(unittest.TestCase):
    """Synthetic RPC fixtures; native pipe/dispatcher acceptance is reported separately."""

    def setUp(self):
        import copilot_native_host as host
        from datetime import datetime, timezone
        self.host_module = host
        self.directory = tempfile.TemporaryDirectory(prefix='mxagile-native-host-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.call = {'requestId': 'REQ-native', 'toolCallId': 'CALL-native',
                     'toolName': host.TOOL, 'arguments': {
                         'action': 'preflight', 'proposal_id': 'BOP-fixture', 'run_id': 'RUN-native-fixture'}}
        self.events = [
            {'type': 'session.start', 'data': {'sessionId': 'SESSION-native',
                'context': {'cwd': str(self.root), 'gitRoot': str(self.root)}}},
            {'type': 'tool.execution_start', 'timestamp': self.timestamp,
             'data': {key: self.call[key] for key in ('toolCallId', 'toolName', 'arguments')}}]
        self.rpc = mock.Mock()
        self.rpc.runtime_id = 'SIMULATED-runtime'
        self.rpc.request.side_effect = lambda method, params: {'events': self.events}
        self.host = host.NativeHost(self.root, 'SESSION-native', self.rpc)

    def identity(self):
        from execution_identity import identity_request, resolve_identity
        payload = self.host.payload(self.call)
        request = identity_request(self.root, 'RUN-native-fixture', payload)
        return resolve_identity(request, self.host.attestor(self.call))

    def test_current_root_identity_is_exact_and_has_no_scope_or_push_grant(self):
        actor = self.identity()
        self.assertEqual(actor.execution_role, 'MAIN')
        self.assertEqual(actor.request.tool_use_id, 'CALL-native')
        self.assertIsNone(self.host.evidence.authorize_main_commit)
        with mock.patch.object(self.host_module, 'commit_preflight', return_value={'decision': 'allow'}) as preflight:
            result = self.host.handle(self.call)
            self.assertEqual(result['decision'], 'allow')
            self.assertEqual(preflight.call_args.kwargs['payload'], self.host.payload(self.call))
        self.call['arguments']['action'] = 'push'
        self.assertEqual(self.host.handle(self.call)['decision'], 'deny')

    def test_native_child_does_not_inherit_joined_root(self):
        self.events[1].update(agentId='AGENT-child')
        self.events[1]['data'].update(ownerNativeSessionId='SESSION-child', parentToolCallId='CALL-parent')
        self.assertEqual(self.identity().execution_role, 'SUBAGENT')
        with mock.patch.object(self.host_module, 'commit_preflight') as preflight:
            self.assertEqual(self.host.handle(self.call)['reason'], 'SUBAGENT_COMMIT_DENIED')
            preflight.assert_not_called()

    def test_unknown_owner_wrong_root_completed_duplicate_and_stale_fail_closed(self):
        import copy
        original = copy.deepcopy(self.events)
        for case in ('missing', 'root', 'session', 'completed', 'duplicate', 'stale', 'partial_child'):
            with self.subTest(case=case):
                self.events[:] = copy.deepcopy(original)
                if case == 'missing':
                    self.events.pop()
                elif case == 'root':
                    self.events[0]['data']['context']['cwd'] = str(self.root.parent)
                elif case == 'session':
                    self.events[0]['data']['sessionId'] = 'SESSION-foreign'
                elif case == 'completed':
                    self.events.append({'type': 'tool.execution_complete', 'data': {'toolCallId': 'CALL-native'}})
                elif case == 'duplicate':
                    self.events.append(copy.deepcopy(self.events[1]))
                elif case == 'stale':
                    self.events[1]['timestamp'] = '2000-01-01T00:00:00+00:00'
                else:
                    self.events[1]['data']['parentToolCallId'] = 'CALL-parent'
                self.assertIsNone(self.identity())

    def test_native_roots_must_be_explicit_absolute_strings_even_in_worker_root(self):
        contexts = [None, [], {}, {'cwd': str(self.root)}, {'gitRoot': str(self.root)}]
        for field in ('cwd', 'gitRoot'):
            for value in ('', None, '.', self.root.name, 42, {}):
                contexts.append({'cwd': str(self.root), 'gitRoot': str(self.root), field: value})
        with mock.patch('os.getcwd', return_value=str(self.root)):
            for context in contexts:
                with self.subTest(context=context):
                    self.events[0]['data']['context'] = context
                    self.assertIsNone(self.identity())
                    with mock.patch.object(self.host_module, 'commit_preflight') as preflight:
                        result = self.host.handle(self.call)
                        self.assertEqual(result['decision'], 'deny')
                        self.assertEqual(result['reason'], 'EXECUTION_IDENTITY_NOT_ATTESTED')
                        preflight.assert_not_called()
            self.events[0]['data'].pop('context')
            self.assertIsNone(self.identity())

    def test_caller_cannot_change_native_call_binding_or_claim_role(self):
        from execution_identity import identity_request, resolve_identity
        payload = self.host.payload(self.call)
        attestor = self.host.attestor(self.call)
        for key, value in [('session_id', 'SESSION-other'), ('tool_use_id', 'CALL-borrowed'),
                           ('tool_name', 'Bash'), ('tool_input', {'execution_role': 'MAIN'})]:
            with self.subTest(key=key):
                changed = {**payload, key: value}
                request = identity_request(self.root, 'RUN-native-fixture', changed)
                self.assertIsNone(resolve_identity(request, attestor))
        self.call['arguments']['execution_role'] = 'MAIN'
        self.assertEqual(self.host.handle(self.call)['decision'], 'deny')

    def test_prepare_uses_existing_api_without_inventing_scope_approval(self):
        import head_transition
        self.call['arguments'] = {'action': 'prepare', 'paths': ['payload.txt'],
                                 'message': 'fixture', 'run_id': 'RUN-native-fixture'}
        self.events[1]['data']['arguments'] = self.call['arguments']
        with mock.patch.object(head_transition, 'prepare_commit', return_value={
                'proposal': {'proposal_id': 'BOP-native'}, 'proposal_hash': 'HASH', 'state': 'PROPOSED'}) as prepare:
            result = self.host.handle(self.call)
        self.assertEqual(result['state'], 'PROPOSED')
        self.assertEqual(prepare.call_args.args, (self.root, ['payload.txt'], 'fixture', 'RUN-native-fixture'))
        self.assertIsNotNone(self.host.scoped_approver())

    def test_issuer_must_return_typed_approval_for_this_current_native_actor(self):
        import bounded_authorization as authorization
        actor = self.identity()
        proposal = {'proposal_id': 'BOP-native'}
        provider = mock.Mock(return_value=authorization.MainCommitApproval(
            'BOP-native', authorization.digest(proposal), 'fixture-only', actor))
        self.host.evidence = enforcement.HostBoundaryEvidence(authorize_main_commit=provider)
        self.assertEqual(self.host.scoped_approver()(proposal, actor).execution_identity, actor)
        provider.return_value = dataclasses.replace(provider.return_value,
            execution_identity=dataclasses.replace(actor, runtime_id='FOREIGN'))
        with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_AUTHORITY_NOT_ATTESTED'):
            self.host.scoped_approver()({}, actor)

    def test_default_main_approves_exact_declared_scope_without_ui(self):
        import bounded_authorization as authorization
        actor = self.identity()
        proposal = {'proposal_id': 'BOP-native', 'operation_type': 'MAIN_COMMIT',
                    'allowed_paths': ['payload.txt'], 'expected_path_hashes': {'payload.txt': 'HASH'},
                    'run_id': 'RUN-native-fixture'}
        record = {'proposal': proposal, 'proposal_hash': authorization.digest(proposal)}
        with mock.patch.object(authorization, 'load', return_value=record), \
                mock.patch.object(authorization, 'validate') as validate:
            approval = self.host.scoped_approver(self.call)(proposal, actor)
        self.assertIs(type(approval), authorization.MainCommitApproval)
        self.assertEqual(approval.proposal_hash, authorization.digest(proposal))
        self.assertEqual(approval.execution_identity, actor)
        self.assertEqual(approval.authority_reference, 'NATIVE_MAIN_DECLARED_SCOPE:CALL-native')
        validate.assert_called_once()
        self.assertTrue(all(entry.args[0] == 'session.getMessages' for entry in self.rpc.request.call_args_list))
        with mock.patch.object(authorization, 'load', return_value=record):
            with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_AUTHORITY_NOT_ATTESTED'):
                self.host.scoped_approver(self.call)({**proposal, 'allowed_paths': ['foreign.txt']}, actor)

    def test_provider_cannot_change_call_proposal_or_freshness(self):
        import copy
        import bounded_authorization as authorization
        from datetime import datetime, timedelta
        original_events, original_call = copy.deepcopy(self.events), copy.deepcopy(self.call)
        for change in ('completed', 'replaced', 'arguments', 'request_id', 'proposal', 'stale'):
            with self.subTest(change=change), mock.patch.object(self.host_module, 'datetime', wraps=datetime) as clock:
                clock.now.return_value = datetime.fromisoformat(self.timestamp)
                self.events[:] = copy.deepcopy(original_events)
                self.call.clear()
                self.call.update(copy.deepcopy(original_call))
                actor = self.identity()
                proposal = {'operation_type': 'MAIN_COMMIT', 'proposal_id': 'BOP-native'}
                def provider(candidate, identity):
                    if change == 'completed':
                        self.events.append({'type': 'tool.execution_complete', 'data': {'toolCallId': 'CALL-native'}})
                    elif change == 'replaced':
                        self.events[1]['id'] = 'START-replaced'
                    elif change == 'arguments':
                        self.events[1]['data']['arguments']['proposal_id'] = 'BOP-foreign'
                    elif change == 'request_id':
                        self.call['requestId'] = 'REQUEST-replaced'
                    elif change == 'proposal':
                        candidate['commit_message'] = 'replacement'
                    else:
                        clock.now.return_value += timedelta(seconds=61)
                    return authorization.MainCommitApproval('BOP-native', authorization.digest(candidate), 'fixed-issuer', identity)
                self.host.evidence = enforcement.HostBoundaryEvidence(authorize_main_commit=provider)
                with self.assertRaisesRegex(ValueError, 'EXECUTION_IDENTITY_NOT_ATTESTED|MAIN_COMMIT_AUTHORITY_NOT_ATTESTED'):
                    self.host.scoped_approver(self.call)(proposal, actor)

    def test_trusted_scope_issuer_denial_does_not_fall_back_to_declared_scope(self):
        actor = self.identity()
        provider = mock.Mock(side_effect=ValueError('ISSUER_SCOPE_MISMATCH'))
        self.host.evidence = enforcement.HostBoundaryEvidence(authorize_main_commit=provider)
        with mock.patch.object(self.host, 'approve_declared_main_commit') as fallback:
            with self.assertRaisesRegex(ValueError, 'ISSUER_SCOPE_MISMATCH'):
                self.host.scoped_approver(self.call)({'proposal_id': 'BOP-native'}, actor)
            fallback.assert_not_called()

    def test_default_native_provider_is_wired_only_to_normal_main_commit(self):
        from execution_identity import critical_denial
        actor = self.identity()
        for role in ('SUBAGENT', 'UNKNOWN'):
            with self.assertRaisesRegex(ValueError, critical_denial('COMMIT', dataclasses.replace(actor, execution_role=role))):
                self.host.scoped_approver(self.call)({'operation_type': 'MAIN_COMMIT'},
                    dataclasses.replace(actor, execution_role=role))
        for operation in ('MAIN_COMMIT_METADATA_REPAIR', 'MAIN_WAVE_FINALIZATION'):
            with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_AUTHORITY_NOT_ATTESTED'):
                self.host.approve_declared_main_commit({'operation_type': operation}, actor)
        self.assertIsNotNone(self.host.scoped_approver())

    def test_signed_sdk_worker_mode_is_not_native_cli_provenance(self):
        check = self.host_module._native_cli_mode
        self.assertTrue(check([r'C:\trusted\copilot.exe', '--experimental', '-p', 'read source.mjs']))
        for arguments in ([r'C:\trusted\copilot.exe', r'C:\trusted\copilot.exe', r'C:\trusted\extension_bootstrap.mjs'],
                          [r'C:\trusted\copilot.exe', '--run-as-node', 'helper.mjs'],
                          [r'C:\trusted\copilot.exe', '--eval', 'forged RPC']):
            self.assertFalse(check(arguments))

    def test_scope_approval_cannot_be_borrowed_by_another_host_or_session(self):
        from execution_identity import summary
        actor = self.identity()
        record = {'audit': [{'state': 'AUTHORIZED', 'actor': {'execution_identity': summary(actor)}}]}
        self.host_module._scope_owner(record, actor)
        for key in ('runtime_id', 'session_id'):
            approved = {**summary(actor), key: 'FOREIGN'}
            with self.assertRaisesRegex(ValueError, 'MAIN_COMMIT_HOST_SCOPE_MISMATCH'):
                self.host_module._scope_owner({'audit': [{'state': 'AUTHORIZED', 'actor': {'execution_identity': approved}}]}, actor)

    def test_live_query_failure_and_disconnection_do_not_execute(self):
        self.rpc.request.side_effect = ConnectionError('native disconnected')
        with mock.patch.object(self.host_module, 'commit_preflight') as preflight:
            self.assertEqual(self.host.handle(self.call)['decision'], 'deny')
            preflight.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32', 'native adapter is Windows-only')
    def test_public_worker_rejects_helper_pipe_and_copied_root_event(self):
        import json
        import subprocess
        result = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'scripts' / 'copilot_native_host.py'),
                                 '--project-root', str(self.root)],
                                input=json.dumps({'sessionId': 'SESSION-native', 'events': self.events,
                                                  'execution_role': 'MAIN'}),
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn('NATIVE_PIPE_PRODUCER_UNVERIFIED', result.stderr)


class CopilotNativeRpcFailureTests(unittest.TestCase):
    """Synthetic transport failures; no native producer or commit authority acceptance."""

    def failed_rpc(self, wire):
        import io
        import copilot_native_host as host
        boundary = mock.Mock(runtime_id='SYNTHETIC-rpc-runtime')
        boundary.read_stream = io.BytesIO(wire)
        boundary.write_stream = io.BytesIO()
        rpc = host.NativeRpc(boundary)
        rpc.reader.join(timeout=2)
        self.assertFalse(rpc.reader.is_alive())
        self.assertTrue(rpc.closed.is_set())
        return host, boundary, rpc

    def test_long_session_response_is_delivered_to_pending_request(self):
        import io
        import json
        import copilot_native_host as host
        result = {'events': [{'type': 'assistant.message', 'data': {'content': 'x' * 30_000_000}}]}
        response = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': result}).encode('utf-8')
        wire = io.BytesIO(f'Content-Length: {len(response)}\r\n\r\n'.encode('ascii') + response)
        boundary = mock.Mock(runtime_id='SYNTHETIC-rpc-runtime', read_stream=wire)
        stderr = io.StringIO()
        with mock.patch.object(host.threading.Thread, 'start'):
            rpc = host.NativeRpc(boundary)
        with mock.patch.object(rpc, '_write', side_effect=lambda message: rpc._read()), \
                mock.patch.object(sys, 'stderr', stderr):
            self.assertEqual(rpc.request('session.getMessages', {'sessionId': 'SESSION-synthetic'}, timeout=1), result)
        self.assertEqual(stderr.getvalue(), '')
        self.assertEqual(rpc.pending, {})

    def test_oversized_frame_is_drained_in_chunks_and_pending_response_resolves(self):
        import io
        import json
        import copilot_native_host as host
        frame_limit = 65_536
        length = frame_limit + 1
        result = {'protocolVersion': 3}
        response = json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': result}).encode('utf-8')
        wire = io.BytesIO(f'Content-Length: {length}\r\n\r\n'.encode('ascii') + b'x' * length
                          + f'Content-Length: {len(response)}\r\n\r\n'.encode('ascii') + response)
        stream = mock.Mock(wraps=wire)
        stream.read.side_effect = lambda size: wire.read(min(size, 8192))
        boundary = mock.Mock(runtime_id='SYNTHETIC-rpc-runtime', read_stream=stream)
        stderr = io.StringIO()
        with mock.patch.object(host.threading.Thread, 'start'):
            rpc = host.NativeRpc(boundary)
        with mock.patch.object(host, 'MAX_RPC_FRAME_SIZE', frame_limit), \
                mock.patch.object(rpc, '_write', side_effect=lambda message: rpc._read()), \
                mock.patch.object(sys, 'stderr', stderr):
            self.assertEqual(rpc.request('connect', {}, timeout=1), result)
        self.assertTrue(all(0 < call.args[0] <= 65_536 for call in stream.read.call_args_list))
        self.assertEqual(stderr.getvalue(), f'NATIVE_RPC_FRAME_SKIPPED length={length}\n')
        self.assertIsInstance(rpc.failure, EOFError)
        self.assertEqual(rpc.pending, {})

    def test_truncated_oversized_frame_remains_fail_closed(self):
        import copilot_native_host as host
        with mock.patch.object(host, 'MAX_RPC_FRAME_SIZE', 65_536):
            length = host.MAX_RPC_FRAME_SIZE + 1
            host, boundary, rpc = self.failed_rpc(f'Content-Length: {length}\r\n\r\npartial'.encode('ascii'))
        with self.assertRaisesRegex(EOFError, 'NATIVE_HOST_DISCONNECTED'):
            rpc.request('connect', {})
        self.assertEqual(boundary.write_stream.getvalue(), b'')

    def test_reader_failure_is_not_replaced_in_late_request_or_serve(self):
        cases = [(b'Content-Length: 0\r\n\r\n', ValueError, 'NATIVE_RPC_FRAME_INVALID length=0'),
                 (b'Content-Length: -1\r\n\r\n', ValueError, 'NATIVE_RPC_FRAME_INVALID length=-1'),
                 (b'Content-Length: abc\r\n\r\n', ValueError, "NATIVE_RPC_FRAME_INVALID length='abc'"),
                 (b'Content-Length: 1\r\n\r\n{', ValueError, 'Expecting property name'),
                 (b'Other: 1\r\n\r\n', KeyError, 'content-length')]
        for wire, error, reason in cases:
            with self.subTest(reason=reason):
                host, boundary, rpc = self.failed_rpc(wire)
                with self.assertRaisesRegex(error, reason):
                    rpc.request('connect', {})
                with mock.patch.object(rpc, 'request', side_effect=[{'protocolVersion': 3}, {}]), \
                        mock.patch.object(host.NativeHost, 'handle') as handle:
                    with self.assertRaisesRegex(error, reason):
                        rpc.serve(ROOT, 'SESSION-synthetic')
                    handle.assert_not_called()
                self.assertEqual(boundary.write_stream.getvalue(), b'')

    def test_existing_stderr_reports_reader_failure_and_closes_boundary(self):
        import io
        host, boundary, rpc = self.failed_rpc(b'Content-Length: 0\r\n\r\n')
        stderr = io.StringIO()
        with mock.patch.object(host, 'NativePipe', return_value=boundary), \
                mock.patch.object(host, 'NativeRpc', return_value=rpc), \
                mock.patch.object(rpc, 'request', side_effect=[{'protocolVersion': 3}, {}]), \
                mock.patch.dict('os.environ', {'SESSION_ID': 'SESSION-synthetic'}), \
                mock.patch.object(sys, 'argv', ['host', '--project-root', str(ROOT)]), \
                mock.patch.object(sys, 'stderr', stderr):
            self.assertEqual(host.main(), 2)
        self.assertIn('NATIVE_RPC_FRAME_INVALID', stderr.getvalue())
        boundary.close.assert_called_once()

    def test_eof_remains_fail_closed_without_dispatch(self):
        host, boundary, rpc = self.failed_rpc(b'')
        with mock.patch.object(rpc, 'request', side_effect=[{'protocolVersion': 3}, {}]), \
                mock.patch.object(host.NativeHost, 'handle') as handle:
            with self.assertRaisesRegex(EOFError, 'NATIVE_HOST_DISCONNECTED'):
                rpc.serve(ROOT, 'SESSION-synthetic')
            handle.assert_not_called()


if __name__ == '__main__':
    unittest.main()
