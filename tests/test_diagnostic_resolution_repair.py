"""Synthetic diagnostic resolution repair: exact files, not directory authority."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_invalid_reference_repair as reference
import diagnostic_repair as diagnostic
import doctor_repair as repair
import enforcement
import bounded_authorization as authorization
import project_compatibility as compatibility
from execution_identity import ExecutionIdentity, IdentityRequest

TARGET = 'planning/ui-inventory/PAGE-RESOLUTION.yaml'
SOURCE = 'planning/scenarios/SCN-RESOLUTION.yaml'
RUN = reference.RUN


class DiagnosticResolutionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = reference.ReferenceRepairTests('test_r14_r15_evidence_first_then_reference_is_valid')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root
        self.temporary = tempfile.TemporaryDirectory(prefix='diagnostic-candidates-')
        self.addCleanup(self.temporary.cleanup)
        self.candidates = Path(self.temporary.name)
        self.scenario = {'scenario_id': 'SCN-RESOLUTION', 'screen_id': 'PAGE-RESOLUTION',
                         'role': 'FixtureRole', 'data_state': 'populated', 'verification_dimensions': ['structure', 'interaction']}
        self.fixture.write_yaml(SOURCE, self.scenario)
        self.page = copy.deepcopy(self.fixture.page)
        self.page.update(page_id='PAGE-RESOLUTION', page_name='Fixture.Resolution')
        self.page['revision_binding'].update(page_id='PAGE-RESOLUTION', page_name='Fixture.Resolution')
        self.stage(TARGET, self.page)

    def stage(self, relative, value):
        path = self.candidates / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def propose(self):
        value = diagnostic.plan(self.root, self.candidates)
        return diagnostic.propose(self.root, RUN, self.candidates, value['plan_hash'])

    def apply(self):
        return diagnostic.execute(self.root, diagnostic.authorize(self.root, self.propose()))

    def secondary_context(self):
        epoch = self.root / '.concord/context-epoch.yaml'
        value = compatibility.load_yaml(epoch.read_text())
        value['repository']['checkpoint_time'] = '1999-01-01T00:00:00'
        self.fixture.write_yaml('.concord/context-epoch.yaml', value)
        auxiliary = {key: 'synthetic-fixture' for key in ('request_reference', 'request_fingerprint', 'target_path',
            'artifact_role', 'mutation', 'before_fingerprint', 'after_fingerprint', 'context_fingerprint')}
        auxiliary['operation_class'] = 'AUXILIARY_WRITE'
        interruption = {**auxiliary, 'schema_version': 1, 'project_root': str(self.root), 'run_id': RUN,
            'interrupted_at': '2020-01-01T00:00:00Z', 'plan_hash': compatibility.digest(json.dumps(auxiliary, sort_keys=True).encode())}
        self.fixture.write('.mxagile/state/runs/auxiliary-interruption.json', json.dumps(interruption))
        path = self.root / '.mxagile/migration/state.yaml'
        migration = compatibility.load_yaml(path.read_text()) if path.exists() else {'status': 'complete', 'artifact_canonicalization': 'complete'}
        migration.setdefault('contract_migration', {}).setdefault('resolution_receipts', []).append({
            'result': 'APPLIED', 'applied_at': '2020-01-01T00:00:00Z', 'source_path': 'requirements/REQ-001.yml'})
        self.fixture.write_yaml('.mxagile/migration/state.yaml', migration)

    def staging_request(self):
        report = repair.doctor(self.root)
        findings = [d for d in report['diagnostics'] if d.get('blocking') and d.get('resolution_target') == TARGET]
        raw = json.dumps(self.page).encode()
        return {'project_root': str(self.root), 'run_id': RUN, 'source_fingerprint': report['source_fingerprint'],
                'candidates': [{'target': TARGET, 'diagnostic_ids': sorted(d['diagnostic_id'] for d in findings),
                    'schema': compatibility.contract_for(TARGET)[1], 'artifact_id': self.page['page_id'],
                    'sha256': repair.sha(raw), 'content_b64': repair.encode(raw)}]}

    def test_interrupted_retirement_requires_external_operator_entry(self):
        args = ['repair', '--reconcile-interrupted', '--project-root', str(self.root),
                '--candidate-dir', str(self.candidates), '--format', 'json', '--run-id', RUN,
                '--plan-hash', '1' * 64, '--repair-id', 'REPAIR-' + '2' * 32,
                '--proposal-hash', '3' * 64]
        with mock.patch.object(repair, '_save', side_effect=AssertionError('Native retirement cannot write')), \
                mock.patch.object(authorization, '_save', side_effect=AssertionError('Native retirement cannot revoke')):
            with self.assertRaisesRegex(repair.RepairError, 'REPAIR_SCOPE_VIOLATION'):
                diagnostic.controlled_call(self.root, args)
        import io
        import sys
        from contextlib import redirect_stderr
        with mock.patch.object(sys, 'argv', ['project_compatibility.py'] + args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            compatibility.main()
        self.assertEqual(error.exception.code, 2)

    def test_five_operation_fresh_host_apply_completes_within_hook_budget(self):
        import time
        self.secondary_context()
        (self.root / SOURCE).unlink()
        (self.candidates / TARGET).unlink()
        candidates = {}
        for index in range(3):
            page = copy.deepcopy(self.page)
            page_id = f'PAGE-BUDGET-{index}'
            page.update(page_id=page_id, page_name=f'Fixture.Budget{index}')
            page['revision_binding'].update(page_id=page_id, page_name=page['page_name'])
            candidates[f'planning/ui-inventory/{page_id}.yaml'] = page
            scenario = dict(self.scenario, scenario_id=f'SCN-BUDGET-{index}', screen_id=page_id)
            self.fixture.write_yaml(f'planning/scenarios/SCN-BUDGET-{index}.yaml', scenario)
        for index in range(2):
            relative = f'planning/scenarios/SCN-BUDGET-UPDATE-{index}.yaml'
            scenario = dict(self.scenario, scenario_id=f'SCN-BUDGET-UPDATE-{index}', screen_id=f'PAGE-UNRESOLVED-{index}')
            self.fixture.write_yaml(relative, scenario)
            candidates[relative] = dict(scenario, screen_id='PAGE-FIXTURE')
        session = 'synthetic-five-operation-budget'
        run = repair.technical_run(self.root, session)
        report = repair.doctor(self.root)
        request = {'project_root': str(self.root), 'run_id': run, 'source_fingerprint': report['source_fingerprint'], 'candidates': []}
        for path, artifact in candidates.items():
            findings = [d for d in report['diagnostics'] if d.get('blocking') and path in (d.get('source_path'), d.get('resolution_target'))]
            self.assertTrue(findings, path)
            request['candidates'].append({'target': path, 'schema': compatibility.contract_for(path)[1],
                'diagnostic_ids': sorted(d['diagnostic_id'] for d in findings),
                'artifact_id': diagnostic.identity(path, json.dumps(artifact).encode())[0], 'artifact': artifact})
        encoded = json.dumps(request)
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        payload = {'session_id': session, 'tool_use_id': 'five-budget-stage', 'tool_name': 'Bash',
            'tool_input': {'command': f'python -B "{tool}" repair --stage --project-root "{self.root}" --run-id {run} --format json --staging-request \'{encoded}\''}}
        with mock.patch.dict(os.environ), repair.execution_scope(self.root, run, None), mock.patch('framework_update_recovery.verify_recovery_tools'):
            os.environ.pop('MXAGILE_RUN_ID', None)
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'allow')
            staged = diagnostic.staged_receipt(self.root, run, encoded)
            payload['tool_use_id'] = 'five-budget-apply'
            payload['tool_input']['command'] = f'python -B "{tool}" repair --apply --project-root "{self.root}" --candidate-dir "{staged["candidate_dir"]}" --format json --run-id {run} --plan-hash {staged["plan_hash"]}'
            started = time.perf_counter()
            result = enforcement.decide(self.root, payload)
            elapsed = time.perf_counter() - started
            receipt = diagnostic.applied_receipt(self.root, run, staged['plan_hash'], staged['candidate_dir'])
            self.assertEqual(result['decision'], 'allow', result)
            self.assertEqual(receipt['state'], 'REPAIR_VERIFIED', receipt)
            self.assertEqual(len(receipt['changed_artifacts']), 5)
            self.assertFalse([d for d in receipt['doctor_after']['diagnostics'] if d.get('blocking')])
            for operation in receipt['changed_artifacts']:
                self.assertEqual(diagnostic.current_hash(self.root, operation['path']), operation['after_sha256'])
            self.assertFalse((self.root / repair.JOURNAL_PATH).exists())
            self.assertNotIn('MXAGILE_RUN_ID', os.environ)
            print('SYNTHETIC_HOST_BUDGET ' + json.dumps({'seconds': elapsed, 'budget_seconds': 60, 'operations': 5, 'state': receipt['state']}), flush=True)
            self.assertLess(elapsed, 60, 'Native hook budget stays 60 seconds; no skipped checks or increased deadline')

    def test_documented_repair_run_selector_keeps_facade_receipt_only(self):
        import io
        import sys
        from contextlib import redirect_stdout, redirect_stderr
        base = ['project_compatibility.py', 'repair', '--project-root', str(self.root), '--run-id', RUN, '--format', 'json']
        modes = [(['--stage', '--staging-request', '{}'], 'staged_receipt', {'state': 'DIAGNOSTIC_CANDIDATES_STAGED'}),
                 (['--apply', '--candidate-dir', str(self.candidates), '--plan-hash', 'bound'], 'applied_receipt', {'repair_result': 'PASS'})]
        for flags, method, expected in modes:
            with self.subTest(mode=flags[0]), mock.patch.object(sys, 'argv', base + flags), \
                    mock.patch.object(diagnostic, method, return_value=expected) as receipt, \
                    mock.patch.object(diagnostic, 'controlled_call', side_effect=AssertionError('Facade cannot authorize')), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(compatibility.main(), 0)
                receipt.assert_called_once()
            with mock.patch.object(sys, 'argv', base + flags), mock.patch.object(diagnostic, method, side_effect=repair.RepairError('HOST_CONTROLLED_EXECUTION_REQUIRED')), redirect_stdout(io.StringIO()):
                self.assertEqual(compatibility.main(), 3, 'A missing host receipt cannot become shell success')
            for human in ('--human-confirmed', '--human-reference', '--diagnostic-id'):
                extra = [human] if human == '--human-confirmed' else [human, 'foreign']
                with mock.patch.object(sys, 'argv', base + flags + extra), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    compatibility.main()
                self.assertEqual(error.exception.code, 2)

    def test_secondary_resync_deadlock_only_bound_staging_and_repair_then_resync(self):
        self.secondary_context()
        expected = {'EPOCH_CHECKPOINT_TIMEZONE_MIGRATION_REQUIRED', 'AUXILIARY_INTERRUPTION_REQUIRES_RESYNC',
                    'CONTEXT_STALE_AFTER_HUMAN_RESOLUTION'}
        facts = repair.guard.load_project_facts(self.root)
        codes = {f['code'] for f in repair.guard._base_checks(facts, repair._binding(self.root))[0]}
        self.assertTrue(expected <= codes, codes)
        self.assertIn('DOCTOR_BLOCKED', codes)
        for path in (self.root / TARGET, self.candidates / TARGET, self.root / 'scratch.txt'):
            self.assertEqual(enforcement.decide(self.root, {'tool_name': 'Write', 'tool_input': {
                'file_path': str(path), 'content': json.dumps(self.page)}})['decision'], 'deny')
        diagnostic.context(self.root)
        staged = diagnostic.stage(self.root, RUN, repair.encode(json.dumps(self.staging_request()).encode()))
        directory = Path(staged['candidate_dir'])
        value = diagnostic.plan(self.root, directory)
        record = diagnostic.propose(self.root, RUN, directory, value['plan_hash'])
        result = diagnostic.execute(self.root, diagnostic.authorize(self.root, record))
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking')])
        self.assertEqual(enforcement.decide(self.root, {'tool_name': 'Write', 'tool_input': {
            'file_path': str(self.root / 'scratch.txt'), 'content': 'still blocked'}})['decision'], 'deny')
        self.fixture.resync()
        findings = repair.guard._base_checks(repair.guard.load_project_facts(self.root), repair._binding(self.root))[0]
        self.assertFalse(expected & {f['code'] for f in findings}, findings)

    def test_staging_rejects_unbound_inputs_and_modified_staged_bytes(self):
        self.secondary_context()
        request = self.staging_request()
        variants = []
        for key, wrong in (('project_root', str(self.root.parent)), ('run_id', 'RUN-foreign'),
                           ('source_fingerprint', 'sha256:' + '0' * 64)):
            changed = copy.deepcopy(request); changed[key] = wrong; variants.append(changed)
        for key, wrong in (('target', 'planning/ui-inventory/PAGE-FOREIGN.yaml'), ('artifact_id', 'PAGE-FOREIGN'),
                           ('schema', 'task.schema.json'), ('sha256', '0' * 64), ('diagnostic_ids', ['DX-FOREIGN'])):
            changed = copy.deepcopy(request); changed['candidates'][0][key] = wrong; variants.append(changed)
        for changed in variants:
            with self.subTest(request=changed), self.assertRaises(ValueError):
                diagnostic.stage(self.root, RUN, json.dumps(changed))
        self.assertFalse((self.root / diagnostic.STAGING_ROOT).exists())
        encoded = json.dumps(request)
        staged = diagnostic.stage(self.root, RUN, encoded)
        path = Path(staged['candidate_dir']) / TARGET
        with self.assertRaises(ValueError):
            diagnostic.stage(self.root, RUN, encoded)
        original = path.read_bytes(); path.write_bytes(original + b'\n# unbound mutation\n')
        with self.assertRaises(ValueError):
            diagnostic.plan(self.root, staged['candidate_dir'])
        path.write_bytes(original)
        reference._git(self.root, 'commit', '--allow-empty', '-qm', 'stale staged HEAD')
        with self.assertRaises(ValueError):
            diagnostic.plan(self.root, staged['candidate_dir'])
        self.assertFalse((self.root / TARGET).exists())

    def test_inline_staging_native_host_facade_and_general_writes_remain_denied(self):
        self.secondary_context()
        request = self.staging_request()
        request['candidates'][0].pop('sha256'); request['candidates'][0].pop('content_b64')
        request['candidates'][0]['artifact'] = self.page
        encoded = json.dumps(request)
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        command = f'python -B "{tool}" repair --stage --project-root "{self.root}" --run-id {RUN} --format json --staging-request \'{encoded}\''
        payload = {'session_id': 'synthetic-main', 'tool_use_id': 'tool-bound-stage',
                   'tool_name': 'functions.powershell', 'tool_input': {'command': command}}
        evidence = enforcement.HostBoundaryEvidence(attest_execution_identity=lambda request:
            ExecutionIdentity(request, 'MAIN', 'synthetic-runtime', 'synthetic-main-execution'))
        with mock.patch('framework_update_recovery.verify_recovery_tools'):
            result = enforcement.decide(self.root, payload, evidence=evidence)
        self.assertEqual(result['decision'], 'allow', result)
        staged = diagnostic.staged_receipt(self.root, RUN, encoded)
        for path in (Path(staged['candidate_dir']) / TARGET, self.candidates / TARGET, self.root / SOURCE):
            self.assertEqual(enforcement.decide(self.root, {'tool_name': 'Write', 'tool_input': {
                'file_path': str(path), 'content': 'unbound'}})['decision'], 'deny')
        value = diagnostic.plan(self.root, staged['candidate_dir'])
        proposal = diagnostic.propose(self.root, RUN, staged['candidate_dir'], value['plan_hash'])
        self.assertEqual(diagnostic.execute(self.root, diagnostic.authorize(self.root, proposal))['repair_result'], 'PASS')

    def test_fresh_native_host_stages_and_applies_without_run_env_or_own_write_journal(self):
        self.secondary_context()
        session = 'synthetic-fresh-native'
        native_run = repair.technical_run(self.root, session)
        request = self.staging_request()
        request['run_id'] = native_run
        request['candidates'][0].pop('sha256'); request['candidates'][0].pop('content_b64')
        request['candidates'][0]['artifact'] = self.page
        encoded = json.dumps(request)
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        command = f'python -B "{tool}" repair --stage --project-root "{self.root}" --run-id {native_run} --format json --staging-request \'{encoded}\''
        payload = {'session_id': session, 'tool_use_id': 'fresh-native-stage',
                   'tool_name': 'Bash', 'tool_input': {'command': command}}
        with mock.patch.dict(os.environ), repair.execution_scope(self.root, native_run, None), \
                mock.patch('framework_update_recovery.verify_recovery_tools'):
            os.environ.pop('MXAGILE_RUN_ID', None)
            self.assertNotIn('MXAGILE_RUN_ID', os.environ)
            self.assertIsNone(repair._EXECUTION_IDENTITY.get())
            self.assertFalse((self.root / repair.JOURNAL_PATH).exists())
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'allow', result)
            staged = diagnostic.staged_receipt(self.root, native_run, encoded)
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            self.assertFalse((self.root / TARGET).exists())
            value = diagnostic.plan(self.root, staged['candidate_dir'])
            apply = f'python -B "{tool}" repair --apply --project-root "{self.root}" --candidate-dir "{staged["candidate_dir"]}" --format json --run-id {native_run} --plan-hash {value["plan_hash"]}'
            payload['tool_use_id'] = 'fresh-native-apply'
            payload['tool_input']['command'] = apply
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'allow', result)
            receipt = diagnostic.applied_receipt(self.root, native_run, value['plan_hash'], staged['candidate_dir'])
            self.assertEqual(receipt['repair_result'], 'PASS', receipt)
            self.assertEqual(receipt['authorizing_actor']['execution_role'], 'UNKNOWN')
            self.assertFalse((self.root / repair.JOURNAL_PATH).exists())
            self.assertNotIn('MXAGILE_RUN_ID', os.environ)
            self.assertIsNone(repair._EXECUTION_IDENTITY.get())
            self.assertIsNone(diagnostic._HOST_REQUEST.get())
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            normal = {'tool_name': 'Write', 'tool_input': {'file_path': str(self.root / 'scratch.txt'), 'content': 'unbound'}}
            self.assertEqual(enforcement.decide(self.root, normal)['decision'], 'deny')

    def test_fresh_native_host_identity_and_candidate_mutations_remain_denied(self):
        self.secondary_context()
        session = 'synthetic-fresh-negative'
        native_run = repair.technical_run(self.root, session)
        request = self.staging_request()
        request['run_id'] = native_run
        encoded = json.dumps(request)
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        command = f'python -B "{tool}" repair --stage --project-root "{self.root}" --run-id {native_run} --format json --staging-request \'{encoded}\''
        payload = {'session_id': session, 'tool_use_id': 'fresh-native-negative',
                   'tool_name': 'Bash', 'tool_input': {'command': command}}
        with mock.patch.dict(os.environ), repair.execution_scope(self.root, native_run, None), \
                mock.patch('framework_update_recovery.verify_recovery_tools'):
            os.environ.pop('MXAGILE_RUN_ID', None)
            raw_request = IdentityRequest(str(self.root), native_run, session, 'unchecked-request', 'Bash', '0' * 64)
            token = diagnostic._HOST_REQUEST.set(raw_request)
            try:
                with self.assertRaises(repair.RepairError):
                    diagnostic.actor(self.root, native_run)
            finally:
                diagnostic._HOST_REQUEST.reset(token)
            for key, value in (('session_id', 'foreign-session'), ('tool_use_id', ''), ('session_id', '')):
                changed = dict(payload, **{key: value})
                self.assertEqual(enforcement.decide(self.root, changed)['decision'], 'deny')
            def corrupt_bound_request(root, run_id, contents):
                bound = diagnostic._HOST_REQUEST.get()[0]
                object.__setattr__(bound, 'arguments_sha256', 'f' * 64)
                diagnostic.actor(root, run_id)
            with mock.patch.object(diagnostic, 'stage', side_effect=corrupt_bound_request):
                self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            self.assertFalse((self.root / diagnostic.STAGING_ROOT).exists())
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'allow')
            staged = diagnostic.staged_receipt(self.root, native_run, encoded)
            value = diagnostic.plan(self.root, staged['candidate_dir'])
            apply = f'python -B "{tool}" repair --apply --project-root "{self.root}" --candidate-dir "{staged["candidate_dir"]}" --format json --run-id {native_run} --plan-hash {value["plan_hash"]}'
            payload['tool_use_id'] = 'fresh-native-negative-apply'
            payload['tool_input']['command'] = apply
            foreign = dict(payload, session_id='foreign-session')
            self.assertEqual(enforcement.decide(self.root, foreign)['decision'], 'deny')
            candidate = Path(staged['candidate_dir']) / TARGET
            candidate.write_bytes(candidate.read_bytes() + b'\n# unbound mutation\n')
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            self.assertFalse((self.root / TARGET).exists())
            self.assertFalse((self.root / repair.JOURNAL_PATH).exists())
            self.assertIsNone(diagnostic._HOST_REQUEST.get())

    def test_secondary_context_bound_source_update_and_primary_blocker_denial(self):
        self.secondary_context()
        request = self.staging_request()
        raw = json.dumps(dict(self.scenario, screen_id='PAGE-FIXTURE')).encode()
        request['candidates'] = [{'target': SOURCE, 'diagnostic_ids': request['candidates'][0]['diagnostic_ids'],
            'schema': compatibility.contract_for(SOURCE)[1], 'artifact_id': self.scenario['scenario_id'],
            'content_b64': repair.encode(raw), 'sha256': repair.sha(raw)}]
        with repair.execution_scope(self.root, RUN, None), self.assertRaises(ValueError):
            diagnostic.stage(self.root, RUN, json.dumps(request))
        child = ExecutionIdentity(self.fixture.proof.request, 'SUBAGENT', 'synthetic-runtime', 'synthetic-child',
                                  parent_session_id='synthetic-main', delegation_id='synthetic-child-delegation')
        with repair.execution_scope(self.root, RUN, child), self.assertRaises(ValueError):
            diagnostic.stage(self.root, RUN, json.dumps(request))
        binding, report = diagnostic.context(self.root)
        original = repair.guard._base_checks
        def primary(facts, binding):
            findings, states, resume = original(facts, binding)
            return findings + [{'code': 'UPDATE_NOT_READY', 'disposition': 'fail'}], states, resume
        with mock.patch.object(repair.guard, '_base_checks', side_effect=primary), self.assertRaises(ValueError):
            diagnostic.stage(self.root, RUN, json.dumps(request))
        staged = diagnostic.stage(self.root, RUN, json.dumps(request))
        value = diagnostic.plan(self.root, staged['candidate_dir'])
        self.assertEqual(value['repair_operations'][0]['operation'], 'UPDATE_DIAGNOSED_SOURCE')
        proposal = diagnostic.propose(self.root, RUN, staged['candidate_dir'], value['plan_hash'])
        self.assertEqual(diagnostic.execute(self.root, diagnostic.authorize(self.root, proposal))['repair_result'], 'PASS')
        self.assertFalse((self.root / TARGET).exists())

    def test_missing_resolution_create_red_to_green_and_doctor_recheck(self):
        for i in range(1, 5):
            scenario = dict(self.scenario, scenario_id=f'SCN-RESOLUTION-{i}')
            self.fixture.write_yaml(f'planning/scenarios/SCN-RESOLUTION-{i}.yaml', scenario)
        report = repair.doctor(self.root)
        blockers = [d for d in report['diagnostics'] if d.get('blocking')]
        self.assertEqual(len(blockers), 5)
        self.assertTrue(all(d['repairability'] == 'AGENT_REPAIRABLE' for d in blockers))
        value = diagnostic.plan(self.root, self.candidates)
        self.assertEqual(value['affected_paths'], [TARGET])
        self.assertEqual(value['repair_operations'][0]['operation'], 'CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET')
        self.assertEqual(value['repair_operations'][0]['before_sha256'], 'ABSENT')
        result = self.apply()
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking')])
        self.assertEqual(json.loads((self.root / TARGET).read_bytes()), self.page)
        self.assertFalse(repair.status(self.root)['authorization_open'])
        self.assertEqual(authorization.load(self.root, result['proposal']['repair_id'])['state'], 'CONSUMED')

    def test_missing_source_is_creatable_only_when_it_is_the_exact_resolution_target(self):
        original = diagnostic.context
        def reported_context(root, exact):
            binding, report = original(root)
            report = copy.deepcopy(report)
            for finding in report['diagnostics']:
                if finding.get('blocking'):
                    finding['source_path'] = TARGET
                    finding['resolution_target'] = TARGET if exact else 'planning/ui-inventory/'
            return binding, report
        with mock.patch.object(diagnostic, 'context', lambda root: reported_context(root, False)):
            with self.assertRaises(repair.RepairError):
                diagnostic.plan(self.root, self.candidates)
        self.assertFalse((self.root / TARGET).exists())
        with mock.patch.object(diagnostic, 'context', lambda root: reported_context(root, True)):
            value = diagnostic.plan(self.root, self.candidates)
            self.assertEqual(value['repair_operations'][0]['operation'], 'CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET')
            self.assertEqual(value['repair_operations'][0]['before_sha256'], 'ABSENT')
            result = self.apply()
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking')])

    def test_resolution_update_does_not_require_a_source_path_field(self):
        self.fixture.write(TARGET, json.dumps(dict(self.page, unexpected_fixture_property=True)))
        original = diagnostic.context
        def reported_context(root):
            binding, report = original(root)
            report = copy.deepcopy(report)
            for finding in report['diagnostics']:
                if finding.get('blocking'):
                    finding.pop('source_path', None)
                    finding['resolution_target'] = TARGET
                    finding['resolution_artifact_id'] = self.page['page_id']
            return binding, report
        with mock.patch.object(diagnostic, 'context', reported_context):
            value = diagnostic.plan(self.root, self.candidates)
            self.assertEqual(value['repair_operations'][0]['operation'], 'UPDATE_DIAGNOSED_RESOLUTION_TARGET')
            result = self.apply()
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking')])

    def test_existing_source_update_preserves_reference_repair(self):
        (self.candidates / TARGET).unlink()
        scenario = dict(self.scenario, screen_id='PAGE-FIXTURE')
        self.stage(SOURCE, scenario)
        value = diagnostic.plan(self.root, self.candidates)
        self.assertEqual(value['repair_operations'][0]['operation'], 'UPDATE_DIAGNOSED_SOURCE')
        result = self.apply()
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking')])

    def test_existing_pure_resolution_target_update(self):
        broken = dict(self.page, unexpected_fixture_property=True)
        self.fixture.write(TARGET, json.dumps(broken))
        original = repair.doctor
        def report(root):
            value = original(root)
            # Only the Scenario finding supplies authority over this existing Page.
            value['diagnostics'] = [d for d in value['diagnostics'] if d['source_path'] != TARGET]
            return value
        with mock.patch.object(repair, 'doctor', side_effect=report), \
                mock.patch.object(repair.guard, 'load_project_facts', wraps=repair.guard.load_project_facts):
            # Use the real Doctor report for context but remove the Page source finding.
            original_context = diagnostic.context
            def context(root):
                binding, value = original_context(root)
                value['diagnostics'] = [d for d in value['diagnostics'] if d['source_path'] != TARGET]
                return binding, value
            with mock.patch.object(diagnostic, 'context', side_effect=context):
                value = diagnostic.plan(self.root, self.candidates)
                self.assertEqual(value['repair_operations'][0]['operation'], 'UPDATE_DIAGNOSED_RESOLUTION_TARGET')
                result = self.apply()
        self.assertEqual(result['repair_result'], 'PASS', result)

    def test_extra_candidate_wrong_identity_invalid_bytes_and_fabricated_evidence(self):
        cases = [
            ('extra', lambda: self.stage('planning/ui-inventory/PAGE-FOREIGN.yaml', self.page)),
            ('identity', lambda: self.stage(TARGET, dict(self.page, page_id='PAGE-WRONG'))),
            ('invalid', lambda: self.stage(TARGET, b'page_id: [unterminated')),
            ('evidence', lambda: self.stage(TARGET, {**self.page, 'revision_binding': {**self.page['revision_binding'],
                'identity_evidence': {'path': 'planning/evidence/identity/fixture.json', 'sha256': 'sha256:' + '0' * 64}}})),
        ]
        for name, change in cases:
            with self.subTest(case=name):
                change()
                with self.assertRaises(ValueError):
                    diagnostic.plan(self.root, self.candidates)
                for path in self.candidates.rglob('*'):
                    if path.is_file():
                        path.unlink()
                self.stage(TARGET, self.page)
        self.assertFalse((self.root / TARGET).exists())

    def test_directory_hint_ambiguous_decision_and_traversal_never_authorize(self):
        original = diagnostic.context
        for name in ('hint', 'ambiguous', 'decision', 'traversal'):
            with self.subTest(case=name):
                def context(root):
                    binding, report = original(root)
                    report = copy.deepcopy(report)
                    for finding in report['diagnostics']:
                        if finding['source_path'] != SOURCE:
                            continue
                        if name == 'hint':
                            finding['resolution_target'] = 'planning/ui-inventory/'
                        elif name == 'ambiguous':
                            finding['category'] = 'REFERENCE_AMBIGUOUS'
                        elif name == 'decision':
                            finding['repairability'] = 'DECISION_REQUIRED'
                        else:
                            finding['resolution_target'] = 'planning/ui-inventory/../ui-inventory/PAGE-RESOLUTION.yaml'
                    return binding, report
                with mock.patch.object(diagnostic, 'context', side_effect=context), self.assertRaises(repair.RepairError):
                    diagnostic.plan(self.root, self.candidates)
        with self.assertRaises(ValueError):
            diagnostic.exact_path(self.root, '../planning/ui-inventory/PAGE-RESOLUTION.yaml')

    def test_real_duplicate_page_identity_is_not_a_create_or_update_grant(self):
        self.fixture.write(TARGET, json.dumps(self.page))
        self.fixture.write('planning/ui-inventory/PAGE-DUPLICATE.yaml', json.dumps(self.page))
        with self.assertRaises(repair.RepairError):
            diagnostic.plan(self.root, self.candidates)

    def test_symlink_reparse_and_hardlink_targets_and_candidates_rejected_without_skips(self):
        original = Path.lstat
        target = self.root / TARGET
        def reparse(path):
            info = original(path)
            if path == target.parent:
                class Reparse:
                    st_mode = info.st_mode
                    st_file_attributes = 1024
                return Reparse()
            return info
        target.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(Path, 'lstat', reparse), self.assertRaises(ValueError):
            diagnostic.plan(self.root, self.candidates)
        # Real hardlinks are available on the fixture volume; failure is not skipped.
        linked = self.candidates / 'planning/ui-inventory/PAGE-LINK.yaml'
        os.link(self.candidates / TARGET, linked)
        with self.assertRaises(ValueError):
            diagnostic.plan(self.root, self.candidates)
        linked.unlink()
        with mock.patch.object(diagnostic, 'safe_path', side_effect=ValueError('synthetic symlink boundary')), self.assertRaises(ValueError):
            diagnostic.plan(self.root, self.candidates)

    def test_stale_diagnosis_candidate_head_index_context_and_create_conflict(self):
        cases = ('diagnosis', 'candidate', 'head', 'index', 'context', 'create')
        for name in cases:
            # Each case gets its own disposable repository and one-shot capability.
            with self.subTest(case=name):
                other = DiagnosticResolutionTests('test_missing_resolution_create_red_to_green_and_doctor_recheck')
                other.setUp()
                try:
                    record = diagnostic.authorize(other.root, other.propose())
                    if name == 'diagnosis':
                        other.fixture.write_yaml('planning/scenarios/SCN-NEW.yaml', dict(other.scenario, scenario_id='SCN-NEW'))
                    elif name == 'candidate':
                        other.stage(TARGET, dict(other.page, title='changed candidate'))
                    elif name == 'head':
                        reference._git(other.root, 'commit', '--allow-empty', '-qm', 'changed HEAD')
                    elif name == 'index':
                        reference._git(other.root, 'add', SOURCE)
                    elif name == 'context':
                        epoch = other.root / '.concord/context-epoch.yaml'
                        epoch.write_bytes(epoch.read_bytes() + b'\n# changed context\n')
                    else:
                        other.fixture.write(TARGET, 'foreign appeared file\n')
                    with self.assertRaises(repair.RepairError):
                        diagnostic.execute(other.root, record)
                    if name == 'create':
                        self.assertEqual((other.root / TARGET).read_text(), 'foreign appeared file\n')
                    else:
                        self.assertFalse((other.root / TARGET).exists())
                finally:
                    other.doCleanups()

    def test_stale_update_preserves_foreign_bytes(self):
        (self.candidates / TARGET).unlink()
        self.stage(SOURCE, dict(self.scenario, screen_id='PAGE-FIXTURE'))
        record = diagnostic.authorize(self.root, self.propose())
        foreign = (self.root / SOURCE).read_bytes() + b'\n# foreign update\n'
        (self.root / SOURCE).write_bytes(foreign)
        with self.assertRaises(repair.RepairError):
            diagnostic.execute(self.root, record)
        self.assertEqual((self.root / SOURCE).read_bytes(), foreign)

    def test_one_shot_reuse_is_rejected(self):
        result = self.apply()
        with self.assertRaises(repair.RepairError):
            diagnostic.execute(self.root, result)
        with self.assertRaises(authorization.AuthorizationError):
            authorization.consume(self.root, result['proposal']['repair_id'], result['capability_hash'], lambda _: None)

    def test_postcheck_failure_rolls_back_create_and_update_but_never_foreign_after_bytes(self):
        for create in (True, False):
            for foreign in (False, True):
                with self.subTest(create=create, foreign=foreign):
                    other = DiagnosticResolutionTests('test_missing_resolution_create_red_to_green_and_doctor_recheck')
                    other.setUp()
                    try:
                        relative = TARGET if create else SOURCE
                        before = None if create else (other.root / SOURCE).read_bytes()
                        if not create:
                            (other.candidates / TARGET).unlink()
                            other.stage(SOURCE, dict(other.scenario, screen_id='PAGE-FIXTURE'))
                        record = diagnostic.authorize(other.root, other.propose())
                        original_doctor = repair.doctor
                        def postcheck(root):
                            value = original_doctor(root)
                            if foreign:
                                (root / relative).write_bytes(b'foreign after bytes\n')
                            value['compatibility'] = 'BLOCKED'
                            value['diagnostics'].append({'diagnostic_id': 'DX-NEW-BLOCKER', 'blocking': True,
                                'category': 'REFERENCE_MISSING', 'source_path': relative})
                            return value
                        with mock.patch.object(repair, 'doctor', side_effect=postcheck):
                            result = diagnostic.execute(other.root, record)
                        self.assertEqual(result['repair_result'], 'FAILED')
                        if foreign:
                            self.assertEqual((other.root / relative).read_bytes(), b'foreign after bytes\n')
                            self.assertEqual(result['rollback']['conflicting_paths'], [relative])
                        elif create:
                            self.assertFalse((other.root / relative).exists())
                        else:
                            self.assertEqual((other.root / relative).read_bytes(), before)
                    finally:
                        other.doCleanups()

    def test_guard_exact_runner_and_normal_writes_stay_blocked(self):
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        value = diagnostic.plan(self.root, self.candidates)
        proof = self.fixture.proof
        normal = enforcement.decide(self.root, {'tool_name': 'Write', 'tool_input': {
            'file_path': str(self.root / TARGET), 'content': json.dumps(self.page)}})
        self.assertEqual(normal['decision'], 'deny')
        command = f'python -B "{tool}" repair --apply --project-root "{self.root}" --candidate-dir "{self.candidates}" --format json --run-id {RUN} --plan-hash {value["plan_hash"]}'
        evidence = enforcement.HostBoundaryEvidence(attest_execution_identity=lambda request:
            ExecutionIdentity(request, 'MAIN', 'synthetic-runtime', 'synthetic-main-execution'))
        payload = {'session_id': 'synthetic-main', 'tool_use_id': 'tool-diagnostic-repair',
                   'tool_name': 'functions.powershell', 'tool_input': {'command': command}}
        with mock.patch('framework_update_recovery.verify_recovery_tools'):
            result = enforcement.decide(self.root, payload, evidence=evidence)
        self.assertEqual(result['decision'], 'allow', result)
        self.assertEqual(result['controlled_recovery'], 'doctor_bounded_repair')
        receipt = diagnostic.applied_receipt(self.root, RUN, value['plan_hash'], self.candidates)
        self.assertEqual(receipt['repair_result'], 'PASS')

    def test_native_pinned_host_request_repairs_without_inventing_main_identity(self):
        tool = self.root / '.mxagile/tools/project_compatibility.py'
        value = diagnostic.plan(self.root, self.candidates)
        base = f'python -B "{tool}" repair --project-root "{self.root}" --candidate-dir "{self.candidates}" --format json'
        with mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': ''}), mock.patch('framework_update_recovery.verify_recovery_tools'):
            for shell in ('Bash', 'powershell', 'functions.powershell', 'run_in_terminal'):
                payload = {'session_id': 'synthetic-native', 'tool_use_id': 'native-preview',
                           'tool_name': shell, 'tool_input': {'command': base + ' --dry-run'}}
                preview = enforcement.decide(self.root, payload)
                self.assertEqual(preview['decision'], 'allow', preview)
                self.assertFalse((self.root / TARGET).exists())
            native_run = repair.technical_run(self.root, 'synthetic-native')
            wrong_run = base + f' --apply --run-id {RUN} --plan-hash {value["plan_hash"]}'
            wrong = {'session_id': 'synthetic-native', 'tool_use_id': 'native-wrong-run',
                     'tool_name': 'functions.powershell', 'tool_input': {'command': wrong_run}}
            self.assertEqual(enforcement.decide(self.root, wrong)['decision'], 'deny')
            self.assertFalse((self.root / TARGET).exists())
            command = base + f' --apply --run-id {native_run} --plan-hash {value["plan_hash"]}'
            payload = {'session_id': 'synthetic-native', 'tool_use_id': 'native-apply', 'execution_role': 'MAIN',
                       'tool_name': 'functions.powershell', 'tool_input': {'command': command}}
            result = enforcement.decide(self.root, payload)
            self.assertEqual(result['decision'], 'allow', result)
            record = diagnostic.applied_receipt(self.root, native_run, value['plan_hash'], self.candidates)
            self.assertEqual(record['authorizing_actor']['execution_role'], 'UNKNOWN')
            capability = authorization.load(self.root, record['proposal']['repair_id'])
            self.assertEqual(capability['audit'][-3]['actor']['kind'], 'HOST_DIAGNOSTIC_REPAIR')
            self.assertEqual(capability['state'], 'CONSUMED')
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            publication = enforcement.decide(self.root, {**payload, 'tool_input': {'command': 'git push'}})
            self.assertEqual(publication['decision'], 'deny')
            self.assertIn('EXECUTION_IDENTITY_NOT_ATTESTED', publication['reason'])

    def test_serialized_diagnostic_approval_is_not_a_host_grant(self):
        record = self.propose()
        with self.assertRaises(authorization.AuthorizationError):
            authorization.grant_diagnostic_repair(self.root, record['proposal']['repair_id'],
                {'proposal_id': record['proposal']['repair_id'], 'proposal_hash': record['capability_hash'],
                 'session_id': 'claimed-host', 'execution_role': 'MAIN'}, lambda _: None)
        self.assertFalse((self.root / TARGET).exists())

    def test_missing_host_identity_and_child_authority_are_denied(self):
        record = self.propose()
        with repair.execution_scope(self.root, RUN, None), self.assertRaises(ValueError):
            diagnostic.authorize(self.root, record)
        main = self.fixture.proof
        child = ExecutionIdentity(main.request, 'SUBAGENT', 'synthetic-runtime', 'synthetic-child',
                                  parent_session_id='synthetic-main', delegation_id='synthetic-delegation')
        with repair.execution_scope(self.root, RUN, child), self.assertRaises(ValueError):
            diagnostic.authorize(self.root, record)
        self.assertFalse((self.root / TARGET).exists())


if __name__ == '__main__':
    unittest.main()
