"""Actual installed 4b5 payload and original bindings; synthetic caller/window adapter only.
The independent native process/window proof is not repeated here.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import maintainer_recovery as recovery


def fixture_runtime_files():
    from importlib import metadata
    packages = [importlib.import_module(name) for name in
                ('yaml', 'jsonschema', 'referencing', 'jsonschema_specifications', 'attrs', 'attr', 'rpds')]
    git = shutil.which('git')
    if git is None:
        raise recovery.Denied('FIXTURE_GIT_RUNTIME_MISSING')
    paths = {Path(sys.executable).resolve(), Path(git).resolve()}
    prefix = Path(sys.base_prefix).resolve()
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if filename:
            path = Path(filename)
            if 'site-packages' in str(path).lower() or path.resolve().is_relative_to(prefix):
                paths.add(path)
    # Only these actual dependency packages can supply lazy imports, extensions and schema resources.
    for module in packages:
        for directory in module.__path__:
            paths.update(path for path in Path(directory).rglob('*')
                         if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc')
    for name in ('PyYAML', 'jsonschema', 'referencing', 'jsonschema-specifications', 'attrs', 'rpds-py'):
        distribution = metadata.distribution(name)
        if distribution.files is None:
            raise recovery.Denied('FIXTURE_DEPENDENCY_RECORD_MISSING')
        paths.update(Path(distribution.locate_file(path)) for path in distribution.files
                     if any(part.endswith('.dist-info') for part in path.parts)
                     and '__pycache__' not in path.parts)
    for name in (f'python{sys.version_info.major}{sys.version_info.minor}.dll',
                 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        path = prefix / name
        if path.is_file():
            paths.add(path)
    files = {}
    for path in sorted(paths, key=lambda path: str(path).casefold()):
        if path.is_symlink() or not path.is_file():
            raise recovery.Denied('UNSAFE_FIXTURE_RUNTIME_DEPENDENCY')
        files[str(path.resolve())] = recovery.sha(path.read_bytes())
    recovery.verify_loaded_dependencies(None, {'runtime_files': files})
    return files


def copy_installed_projection_proof(source, root, core):
    relative = '.mxagile/state/projections-manifest.json'
    raw = (source / relative).read_bytes()
    manifest = json.loads(raw)
    if manifest.get('generated_from_core_commit') != core['commit']:
        raise recovery.Denied('FIXTURE_ORIGINAL_PROJECTION_CORE_MISMATCH')
    for output in manifest['outputs']:
        path = output['target']
        original, target = source / path, root / path
        if not original.resolve().is_relative_to(source.resolve()) or not target.resolve().is_relative_to(root.resolve()):
            raise recovery.Denied('FIXTURE_PROJECTION_PATH_UNSAFE')
        content = original.read_bytes()
        if recovery.sha(content) != output['sha256']:
            raise recovery.Denied('FIXTURE_ORIGINAL_PROJECTION_CHANGED')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    (root / relative).write_bytes(raw)


class RuntimeClosureTests(unittest.TestCase):
    def test_required_user_site_dependency_missing_or_changed_is_denied(self):
        files = fixture_runtime_files()
        package = importlib.import_module('jsonschema')
        dependency = str(Path(package.__file__).resolve())
        self.assertEqual(files[dependency], recovery.sha(Path(dependency).read_bytes()))
        specifications = importlib.import_module('jsonschema_specifications')
        data_root = Path(specifications.__file__).resolve().parent
        self.assertTrue(any(Path(path).is_relative_to(data_root) and Path(path).suffix == '.json' for path in files))
        for mutation in ('missing', 'changed'):
            bad = dict(files)
            if mutation == 'missing':
                bad.pop(dependency)
            else:
                bad[dependency] = '0' * 64
            with self.subTest(mutation=mutation), self.assertRaisesRegex(recovery.Denied, 'DEPENDENCY_NOT_MANIFESTED'):
                recovery.verify_loaded_dependencies(None, {'runtime_files': bad})


class MaterialRetirementTests(unittest.TestCase):
    @staticmethod
    def report_context_failure(error):
        seen = set()
        exception = error
        while exception is not None and id(exception) not in seen:
            seen.add(id(exception))
            trace = exception.__traceback__
            while trace is not None:
                frame = trace.tb_frame
                facts = frame.f_locals.get('facts')
                if frame.f_code.co_name == 'context' and facts is not None:
                    blockers = frame.f_globals.get('RECOVERY_BLOCKERS', ())
                    print('MATERIAL_EXACT_FAILURE_CONTEXT ' + json.dumps({
                        'phase':frame.f_code.co_name, 'source':frame.f_code.co_filename,
                        'line':trace.tb_lineno, 'error':str(exception),
                        'load_issues':facts.load_issues, 'doctor':facts.doctor_compatibility,
                        'unsupported_findings':[item for item in frame.f_locals.get('findings', [])
                            if item['disposition'] != 'advisory' and item['code'] not in blockers]}), flush=True)
                trace = trace.tb_next
            exception = exception.__cause__ or exception.__context__

    def _callTestMethod(self, method):
        try:
            return super()._callTestMethod(method)
        except BaseException as error:
            self.report_context_failure(error)
            raise

    def test_actual_old_toolmap_and_five_preimages_survive_nonpass_retirement(self):
        source = os.environ.get('MXAGILE_OLD_CORE_FIXTURE')
        if not source:
            self.skipTest('independently verified installed 4b5 fixture not supplied; material proof NOT_RUN')
        source = Path(source).resolve()
        original_core = json.loads((source / '.mxagile/state/core-provenance.json').read_text())
        self.assertEqual(original_core['commit'], recovery.OLD_CORE)
        sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'experiments/control-plane')]
        from test_diagnostic_resolution_repair import DiagnosticResolutionTests, SOURCE, TARGET
        case = DiagnosticResolutionTests('test_five_operation_fresh_host_apply_completes_within_hook_budget')
        case.setUp()
        self.addCleanup(case.doCleanups)
        root = case.root.resolve()
        (root / SOURCE).unlink()
        candidates = {}
        for index in range(3):
            page = copy.deepcopy(case.page)
            page_id = f'PAGE-MATERIAL-{index}'
            page.update(page_id=page_id, page_name=f'Fixture.Material{index}')
            page['revision_binding'].update(page_id=page_id, page_name=page['page_name'])
            candidates[f'planning/ui-inventory/{page_id}.yaml'] = page
            case.fixture.write_yaml(f'planning/scenarios/SCN-MATERIAL-{index}.yaml',
                dict(case.scenario, scenario_id=f'SCN-MATERIAL-{index}', screen_id=page_id))
        for index in range(2):
            relative = f'planning/scenarios/SCN-MATERIAL-UPDATE-{index}.yaml'
            scenario = dict(case.scenario, scenario_id=f'SCN-MATERIAL-UPDATE-{index}', screen_id=f'PAGE-MISSING-{index}')
            case.fixture.write_yaml(relative, scenario)
            candidates[relative] = dict(scenario, screen_id='PAGE-FIXTURE')
        for name in ('tools', 'schemas', 'policies'):
            shutil.copytree(source / '.mxagile' / name, root / '.mxagile' / name, dirs_exist_ok=True)
        shutil.copy2(source / '.mxagile/lifecycle.yaml', root / '.mxagile/lifecycle.yaml')
        (root / '.mxagile/state').mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / '.mxagile/state/core-provenance.json', root / '.mxagile/state/core-provenance.json')
        copy_installed_projection_proof(source, root, original_core)
        stems = {path.stem for path in (root / '.mxagile/tools').rglob('*.py')}
        for name,module in tuple(sys.modules.items()):
            filename = getattr(module, '__file__', None)
            if name in stems and filename and Path(filename).resolve().is_relative_to(ROOT):
                sys.modules.pop(name)
        bundle = {'source':original_core['source'], 'runtime_files':fixture_runtime_files(),
                  'fixture':'SYNTHETIC_CALLER_NOT_PUBLICATION'}
        runtime = recovery.load_runtime(root, bundle)
        repair, auth, diag = (runtime[name] for name in ('doctor_repair','bounded_authorization','diagnostic_repair'))
        enforcement = importlib.import_module('enforcement')
        compat = runtime['project_compatibility']
        self.assertTrue(compat.projection_integrity(root, original_core)['ready'])
        before_tools = {path.relative_to(root / '.mxagile/tools').as_posix():recovery.sha(path.read_bytes())
                        for path in (root / '.mxagile/tools').rglob('*') if path.is_file()}
        before_core = (root / '.mxagile/state/core-provenance.json').read_bytes()
        preimages = {path:(root/path).read_bytes() if (root/path).exists() else None for path in candidates}
        session = 'synthetic-material-old-binding'
        run = repair.technical_run(root, session)
        report = repair.doctor(root)
        stage_request = {'project_root':str(root), 'run_id':run, 'source_fingerprint':report['source_fingerprint'], 'candidates':[]}
        for path,artifact in candidates.items():
            findings = [d for d in report['diagnostics'] if d.get('blocking') and path in (d.get('source_path'),d.get('resolution_target'))]
            self.assertTrue(findings, path)
            stage_request['candidates'].append({'target':path,'schema':compat.contract_for(path)[1],
                'diagnostic_ids':sorted(d['diagnostic_id'] for d in findings),
                'artifact_id':diag.identity(path,json.dumps(artifact).encode())[0], 'artifact':artifact})
        encoded = json.dumps(stage_request)
        tool = root / '.mxagile/tools/project_compatibility.py'
        payload = {'session_id':session,'tool_use_id':'material-stage','tool_name':'Bash',
                   'tool_input':{'command':f'python -B "{tool}" repair --stage --project-root "{root}" --run-id {run} --format json --staging-request \'{encoded}\''}}
        past = datetime.now(timezone.utc)-timedelta(minutes=16)
        with patch.dict(os.environ), repair.execution_scope(root,run,None), patch.object(repair,'now',return_value=past.timestamp()), patch.object(auth,'now',return_value=past):
            os.environ.pop('MXAGILE_RUN_ID',None)
            result = enforcement.decide(root,payload)
            if result['decision'] != 'allow':
                facts = repair.guard.load_project_facts(root)
                findings = repair.guard._base_checks(facts, repair._binding(root))[0]
                print('MATERIAL_CONTEXT_DENIAL ' + json.dumps({'load_issues':facts.load_issues,
                    'doctor':facts.doctor_compatibility,
                    'unsupported_findings':[item for item in findings if item['disposition'] != 'advisory'
                                            and item['code'] not in diag.RECOVERY_BLOCKERS]}), flush=True)
            self.assertEqual(result['decision'],'allow',result)
            staged = diag.staged_receipt(root,run,encoded)
            payload['tool_use_id'] = 'material-interrupted-apply'
            payload['tool_input']['command'] = f'python -B "{tool}" repair --apply --project-root "{root}" --candidate-dir "{staged["candidate_dir"]}" --format json --run-id {run} --plan-hash {staged["plan_hash"]}'
            with patch.object(diag,'authorize',side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                enforcement.decide(root,payload)
        original = repair.status(root)
        self.assertEqual(original['state'],'REPAIR_PROPOSED')
        audit_hashes = recovery.audit_snapshot(root,runtime)
        nonce = '5'*32
        pathmap = recovery.paths(nonce,original['proposal']['repair_id'],audit_hashes,datetime.now(timezone.utc).strftime('%Y-%m'))
        host = {'pid':123,'parent':122,'birth':'123456','image':str(Path(sys.executable).resolve()),
                'image_sha256':recovery.sha(Path(sys.executable).read_bytes()),'command_sha256':'6'*64}
        request = {'schema_version':1,'nonce':nonce,'root':str(root),'repair_id':original['proposal']['repair_id'],
                   'original_run_id':run,'proposal_hash':original['proposal']['proposal_hash'],'plan_hash':original['proposal']['plan_hash'],
                   'bundle':bundle,'operator':{'sid':'SYNTHETIC-SID','name':'fixture'},'write_paths':pathmap,
                   'read_paths':{'core':'.mxagile/state/core-provenance.json',
                                 'stage':Path(staged['candidate_dir']+'.json').relative_to(root).as_posix()},
                   'audit_hashes':audit_hashes,'audit_month':datetime.now(timezone.utc).strftime('%Y-%m'),
                   'window_capture':{'packet_path':str(root.parent / 'material-window.json'),
                                     'ack_path':str(root.parent / 'material-window-ack.json')},
                   'host':host,'observed_writers':[host]}
        request['original_hashes'] = {name:recovery.sha((root/relative).read_bytes())
            for name,relative in {**request['read_paths'], **{name:pathmap[name] for name in ('active','receipt','capability')}}.items()}
        request['request_hash'] = recovery.digest(request)
        recovery.current_state(root,request,runtime)
        recovery.assert_read_bindings(root,request,runtime)
        recovery.original_capability(root,request,original,runtime)
        proof = {'kind':'POSITIVE_WINDOWS_HANDLE_EXIT','writers':[host],'admission':'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD',
                 'observed_at':datetime.now(timezone.utc).isoformat()}
        # Mechanical synthetic caller transport update; historical787 evidence is NOT rerun/rebound.
        reference = 'USER-synthetic-material'
        decision = {'reference':reference,'decision':True,'request_hash':request['request_hash'],
                    'operator':request['operator'],'root':str(root),'nonce':nonce,'original_run_id':run,
                    'observed_writers_hash':recovery.digest([host]),'no_new_writers_hold':True,
                    'caller_reference':'SYNTHETIC_MATERIAL_ONLY','action':'retire','journal_sha256':None,
                    'original_window_evidence':None,'window_capture':request['window_capture']}
        decision_path = root.parent / 'material-caller-decision.json'
        decision_path.write_text(json.dumps(decision),encoding='utf-8')
        approval = {'schema_version':1,'decision':True,'human_reference':reference,'request_hash':request['request_hash'],
                    'nonce':nonce,'operator':request['operator'],'bundle_hash':recovery.digest(bundle),
                    'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
                    'caller_decision_evidence':{'reference':reference,'path':str(decision_path),
                                              'sha256':recovery.sha(decision_path.read_bytes())},
                    'no_new_writers_hold':True,'action':'retire','journal_sha256':None,'original_window_evidence':None,
                    'window_capture':request['window_capture']}
        approval_path = root.parent / 'material-approval.json'
        approval_path.write_text(json.dumps(approval),encoding='utf-8')
        window = recovery.WindowApproval(request['request_hash'],json.dumps(proof),lambda:None,recovery._WINDOW_SEAL)
        with patch.object(recovery,'actor',return_value=request['operator']):
            operator = recovery.approve(request,approval_path,recovery.sha(approval_path.read_bytes()),True,reference,bundle)
            result = recovery.retire(request,runtime,operator,window,
                capture_callback=lambda packet:recovery.persist_window_capture(request,packet,operator))
        self.assertEqual(result['retirement_result'],'NONPASS_RETIRED')
        self.assertEqual(result['repair_result'],'FAILED')
        self.assertEqual({path:(root/path).read_bytes() if (root/path).exists() else None for path in candidates},preimages)
        self.assertEqual((root / '.mxagile/state/core-provenance.json').read_bytes(),before_core)
        self.assertEqual({path.relative_to(root / '.mxagile/tools').as_posix():recovery.sha(path.read_bytes())
                          for path in (root / '.mxagile/tools').rglob('*') if path.is_file()},before_tools)
        runtime['framework_update_recovery'].verify_recovery_tools(root,original_core)
        self.assertEqual(repair.status(root)['proposal'],original['proposal'])
        self.assertEqual(repair.status(root)['state'],'REPAIR_FAILED')
        self.assertEqual(len([d for d in repair.doctor(root)['diagnostics'] if d.get('blocking')]),5)
        self.assertFalse((root / repair.JOURNAL_PATH).exists())
        print('MATERIAL_OLD_BINDINGS ' + json.dumps({'core':recovery.OLD_CORE,'targets':5,'tools':len(before_tools),
              'result':'NONPASS_RETIRED','caller':'SYNTHETIC','writer_proof':'REUSED_SEPARATE_UNCHANGED_PROOF'}),flush=True)


if __name__ == '__main__':
    unittest.main()
