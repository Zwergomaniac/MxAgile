"""Whole native hook process, real tool integrity, synthetic SDK stdin; never CAP evidence."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

from test_diagnostic_resolution_repair import DiagnosticResolutionTests, SOURCE
from test_maintainer_recovery_material import copy_installed_projection_proof
import diagnostic_repair as diagnostic
import doctor_repair as repair
import project_compatibility as compatibility

ROOT = Path(__file__).resolve().parents[1]


class NativeHookBudgetTests(unittest.TestCase):
    def test_five_operations_whole_hook_with_real_integrity_and_fresh_host(self):
        source = os.environ.get('MXAGILE_OLD_CORE_FIXTURE')
        if not source:
            self.skipTest('verified baseline payload unavailable; whole native hook NOT_RUN')
        source = Path(source)
        case = DiagnosticResolutionTests('test_five_operation_fresh_host_apply_completes_within_hook_budget')
        case.setUp()
        self.addCleanup(case.doCleanups)
        root = case.root.resolve()
        case.secondary_context()
        (root / SOURCE).unlink()
        candidates = {}
        for index in range(3):
            page = copy.deepcopy(case.page)
            page_id = f'PAGE-NATIVE-{index}'
            page.update(page_id=page_id, page_name=f'Fixture.Native{index}')
            page['revision_binding'].update(page_id=page_id, page_name=page['page_name'])
            candidates[f'planning/ui-inventory/{page_id}.yaml'] = page
            case.fixture.write_yaml(f'planning/scenarios/SCN-NATIVE-{index}.yaml',
                dict(case.scenario, scenario_id=f'SCN-NATIVE-{index}', screen_id=page_id))
        for index in range(2):
            path = f'planning/scenarios/SCN-NATIVE-UPDATE-{index}.yaml'
            scenario = dict(case.scenario, scenario_id=f'SCN-NATIVE-UPDATE-{index}', screen_id=f'PAGE-MISSING-{index}')
            case.fixture.write_yaml(path, scenario)
            candidates[path] = dict(scenario, screen_id='PAGE-FIXTURE')
        for name in ('tools', 'schemas', 'policies'):
            shutil.copytree(source / '.mxagile' / name, root / '.mxagile' / name, dirs_exist_ok=True)
        shutil.copy2(source / '.mxagile/lifecycle.yaml', root / '.mxagile/lifecycle.yaml')
        tools = root / '.mxagile/tools'
        inputs = {}
        overlays = {
            'experiments/control-plane/diagnostic_repair.py': 'control-plane/diagnostic_repair.py',
            'experiments/control-plane/doctor_repair.py': 'control-plane/doctor_repair.py',
            'scripts/bounded_authorization.py': 'bounded_authorization.py',
            'scripts/project_compatibility.py': 'project_compatibility.py',
        }
        for original, installed in overlays.items():
            raw = (ROOT / original).read_bytes()
            (tools / installed).write_bytes(raw)
            inputs[original] = hashlib.sha256(raw).hexdigest()
        core = json.loads((source / '.mxagile/state/core-provenance.json').read_text())
        # This is a local development fixture, not an unchanged or promoted 4b5 release.
        core.update(source=str(ROOT), source_type='local', ref='', development_fixture={
            'base_commit': core['commit'], 'runtime_input_sha256': inputs,
            'authority': 'SYNTHETIC_FIXTURE_ONLY_NOT_PUBLICATION_OR_HUMAN_EXECUTION'})
        core['recovery_tools'] = {path.relative_to(tools).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in tools.rglob('*.py')}
        for name in ('Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
            core['recovery_tools'][name] = hashlib.sha256((tools / name).read_bytes()).hexdigest()
        (root / '.mxagile/state').mkdir(parents=True, exist_ok=True)
        (root / '.mxagile/state/core-provenance.json').write_text(json.dumps(core), encoding='utf-8')
        copy_installed_projection_proof(source, root, core)
        self.assertTrue(compatibility.projection_integrity(root, core)['ready'])
        session = 'synthetic-whole-native-five-operation'
        run = repair.technical_run(root, session)
        report = repair.doctor(root)
        request = {'project_root': str(root), 'run_id': run, 'source_fingerprint': report['source_fingerprint'], 'candidates': []}
        for path, artifact in candidates.items():
            findings = [d for d in report['diagnostics'] if d.get('blocking') and path in (d.get('source_path'), d.get('resolution_target'))]
            self.assertTrue(findings, path)
            request['candidates'].append({'target': path, 'schema': compatibility.contract_for(path)[1],
                'diagnostic_ids': sorted(d['diagnostic_id'] for d in findings),
                'artifact_id': diagnostic.identity(path, json.dumps(artifact).encode())[0], 'artifact': artifact})
        encoded = json.dumps(request)
        tool = tools / 'project_compatibility.py'
        payload = {'cwd': str(root), 'session_id': session, 'tool_use_id': 'whole-native-stage', 'tool_name': 'Bash',
            'tool_input': {'command': f'python -B "{tool}" repair --stage --project-root "{root}" --run-id {run} --format json --staging-request \'{encoded}\''}}
        environment = dict(os.environ)
        environment.pop('MXAGILE_RUN_ID', None)
        environment.pop('PYTHONPATH', None)
        environment['CLAUDE_PROJECT_DIR'] = str(root)

        evidence_dir = os.environ.get('MXAGILE_NATIVE_FIXTURE_EVIDENCE')
        if evidence_dir:
            evidence = {'scope': 'LOCAL_DEVELOPMENT_FIXTURE_NOT_CAP', 'root': str(root),
                'source_runtime_inputs': inputs, 'core': core, 'tool_file_sha256': core['recovery_tools'],
                'contract': compatibility.contract_snapshot(root),
                'python': {'path': sys.executable, 'sha256': hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()}}
            git = shutil.which('git')
            evidence['git'] = {'path': git, 'sha256': hashlib.sha256(Path(git).read_bytes()).hexdigest()}
            Path(evidence_dir, 'native-actually-bound-file-map.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')

        def hook():
            started = time.perf_counter()
            try:
                result = subprocess.run([sys.executable, '-B', str(tools / 'control-plane/enforcement.py')],
                    input=json.dumps(payload), capture_output=True, text=True, cwd=root, env=environment, timeout=60)
            except subprocess.TimeoutExpired:
                elapsed = time.perf_counter() - started
                timing = {'phase': payload['tool_use_id'], 'seconds': elapsed, 'budget': 60,
                          'reserve': 60 - elapsed, 'result': 'TIMEOUT', 'apply_complete': False}
                print('WHOLE_NATIVE_TIMING ' + json.dumps(timing), flush=True)
                if evidence_dir:
                    Path(evidence_dir, payload['tool_use_id'] + '.timing.json').write_text(json.dumps(timing), encoding='utf-8')
                raise
            elapsed = time.perf_counter() - started
            timing = {'phase': payload['tool_use_id'], 'seconds': elapsed, 'budget': 60,
                      'reserve': 60 - elapsed, 'exit': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
            print('WHOLE_NATIVE_TIMING ' + json.dumps(timing), flush=True)
            if evidence_dir:
                Path(evidence_dir, payload['tool_use_id'] + '.timing.json').write_text(json.dumps(timing), encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads(result.stdout)
            self.assertEqual(output['hookSpecificOutput']['permissionDecision'], 'allow', output)
            self.assertLess(elapsed, 60, 'Whole hook includes process startup and unchanged real integrity checks')
            return elapsed

        stage_seconds = hook()
        stage_facade = subprocess.run([sys.executable, '-B', str(tool), 'repair', '--stage',
            '--project-root', str(root), '--run-id', run, '--format', 'json', '--staging-request', encoded],
            capture_output=True, text=True, cwd=root, env=environment)
        self.assertEqual(stage_facade.returncode, 0, stage_facade.stderr + stage_facade.stdout)
        staged = json.loads(stage_facade.stdout)
        payload['tool_use_id'] = 'whole-native-apply'
        payload['tool_input']['command'] = f'python -B "{tool}" repair --apply --project-root "{root}" --candidate-dir "{staged["candidate_dir"]}" --format json --run-id {run} --plan-hash {staged["plan_hash"]}'
        apply_seconds = hook()
        apply_facade = subprocess.run([sys.executable, '-B', str(tool), 'repair', '--apply',
            '--project-root', str(root), '--candidate-dir', staged['candidate_dir'], '--run-id', run,
            '--plan-hash', staged['plan_hash'], '--format', 'json'], capture_output=True, text=True,
            cwd=root, env=environment)
        self.assertEqual(apply_facade.returncode, 0, apply_facade.stderr + apply_facade.stdout)
        receipt = json.loads(apply_facade.stdout)
        self.assertEqual(receipt['state'], 'REPAIR_VERIFIED', receipt)
        self.assertEqual(len(receipt['changed_artifacts']), 5)
        self.assertFalse([d for d in receipt['doctor_after']['diagnostics'] if d.get('blocking')])
        for operation in receipt['changed_artifacts']:
            self.assertEqual(diagnostic.current_hash(root, operation['path']), operation['after_sha256'])
        self.assertFalse((root / repair.JOURNAL_PATH).exists())
        self.assertNotIn('MXAGILE_RUN_ID', environment)
        self.assertEqual({original: hashlib.sha256((ROOT / original).read_bytes()).hexdigest() for original in overlays}, inputs)
        print('WHOLE_NATIVE_FIXTURE ' + json.dumps({'stage_seconds': stage_seconds, 'apply_seconds': apply_seconds,
            'budget_seconds': 60, 'operations': 5, 'state': receipt['state'], 'runtime_inputs': inputs,
            'source_kind': 'LOCAL_DEVELOPMENT_CONTENT_BOUND', 'sdk_stdin': 'SYNTHETIC', 'tool_integrity': 'UNMOCKED',
            'cap_result': 'NOT_RUN'}), flush=True)
