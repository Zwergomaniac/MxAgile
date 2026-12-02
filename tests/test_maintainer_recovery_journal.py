"""Transaction unit tests: synthetic caller/context, real local atomic stores and audit schema.
Material old-Core bindings and native writer admission are qualified separately.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'scripts'), str(ROOT / 'experiments/control-plane')]
import maintainer_recovery as recovery
import doctor_repair as repair
import bounded_authorization as authorization
import diagnostic_repair as diagnostic
import project_compatibility as compatibility
import projection_io
import run_events
from test_maintainer_recovery import MaintainerRecoveryTests


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.base = MaintainerRecoveryTests('test_plain_operator_dictionary_cannot_retire_or_write')
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.root, self.request = self.base.root, self.base.request
        actor_patch = patch.object(recovery, 'actor', return_value=self.request['operator'])
        actor_patch.start()
        self.addCleanup(actor_patch.stop)
        self.base.api_request()
        subprocess.run(['git', '-C', str(self.root), 'init', '--quiet'], check=True)
        (self.root / '.gitignore').write_text('.mxagile/state/runs/\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(self.root), 'add', '.gitignore'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '--quiet', '-m', 'transaction fixture'], check=True)
        self.candidate_dir = self.root / diagnostic.STAGING_ROOT / self.request['original_run_id'] / ('STAGE-'+'1'*32)
        self.candidate_dir.mkdir(parents=True)
        Path(str(self.candidate_dir)+'.json').write_text(json.dumps({'request_hash':'2'*64}), encoding='utf-8')
        self.product_paths = [f'planning/ui-inventory/PAGE-TRANSACTION-{n}.yaml' for n in range(3)]
        self.product_paths += [f'planning/scenarios/SCN-TRANSACTION-{n}.yaml' for n in range(2)]
        for path in self.product_paths[3:]:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'synthetic unchanged preimage\n')
        self.preimages = {path:(self.root/path).read_bytes() if (self.root/path).exists() else None for path in self.product_paths}
        proposal = {'repair_id':self.request['repair_id'], 'run_id':self.request['original_run_id'],
                    'proposal_hash':self.request['proposal_hash'], 'plan_hash':self.request['plan_hash'],
                    'candidate_dir':str(self.candidate_dir), 'state_binding':{'fixture':True},
                    'binding':{'mission_id':'M01', 'wave_id':'W01'}, 'affected_paths':self.product_paths}
        self.original = {'schema_version':1, 'state':'REPAIR_PROPOSED', 'authorization_open':False, 'audit_status':'RECORDED',
                         'proposal':proposal, 'capability_hash':'3'*64, 'transitions':[{'state':'REPAIR_PROPOSED','at':'2026-01-01T00:00:00Z'}]}
        cap_proposal = {'proposal_id':self.request['repair_id'], 'worktree':str(self.root), 'state_binding':proposal['state_binding'],
                        'doctor_proposal_hash':self.request['proposal_hash']}
        cap = {'proposal':cap_proposal, 'proposal_hash':authorization.digest(cap_proposal), 'binding':proposal['state_binding'],
               'state':'PROPOSED', 'audit':[{'at':'2026-01-01T00:00:00Z','state':'PROPOSED','actor':None,'result':None}]}
        self.original['capability_hash'] = cap['proposal_hash']
        for name,value in [('active',self.original),('receipt',self.original),('capability',cap)]:
            path = self.root / self.request['write_paths'][name]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value), encoding='utf-8')
            self.request['original_hashes'][name] = recovery.sha(path.read_bytes())
        core = self.root / '.mxagile/state/core-provenance.json'
        core.write_text(json.dumps({'commit':recovery.OLD_CORE,'fixture':'NOT_MATERIAL_CORE_PROOF'}), encoding='utf-8')
        self.request['original_hashes']['core'] = recovery.sha(core.read_bytes())
        self.request['original_hashes']['stage'] = recovery.sha(Path(str(self.candidate_dir)+'.json').read_bytes())
        self.runtime = {'doctor_repair':repair, 'bounded_authorization':authorization, 'diagnostic_repair':diagnostic,
                        'project_compatibility':compatibility, 'projection_io':projection_io, 'run_events':run_events,
                        'framework_update_recovery':SimpleNamespace(verify_recovery_tools=lambda *args:None)}
        self.window_proof = {'kind':'POSITIVE_WINDOWS_HANDLE_EXIT', 'writers':self.request['observed_writers'],
                             'admission':'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD',
                             'observed_at':datetime.now(timezone.utc).isoformat()}
        self.base.rehash()

    @property
    def window(self):
        # Synthetic adapter cookie tests storage invariants, not native admission or real human authority.
        return recovery.WindowApproval(self.request['request_hash'], json.dumps(self.window_proof), lambda:None, recovery._WINDOW_SEAL)

    def bind_audit(self):
        self.request['audit_hashes'] = recovery.audit_snapshot(self.root, self.runtime)
        self.base.api_request()

    def operator(self, *, resume=False):
        path, raw_hash, reference, evidence = self.base.approval_files(action='resume' if resume else 'retire',
            journal=self.root / self.request['write_paths']['journal'] if resume else None)
        with patch.object(recovery, 'actor', return_value=self.request['operator']):
            return recovery.approve(self.request, path, raw_hash, True, reference, self.request['bundle'])

    def assert_preimages(self):
        actual = {path:(self.root/path).read_bytes() if (self.root/path).exists() else None for path in self.product_paths}
        self.assertEqual(actual, self.preimages)

    def retire(self, *, operator=None, resume=False, callback=None):
        operator = self.operator(resume=resume) if operator is None else operator
        caller = callback if callback is not None else lambda packet: recovery.persist_window_capture(self.request, packet, operator)
        return recovery.retire(self.request, self.runtime, operator, self.window, resume=resume, capture_callback=caller)

    def test_plain_window_cannot_retire_even_with_validated_caller_transport(self):
        before = {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
        with self.assertRaisesRegex(recovery.Denied, 'VALIDATED_NATIVE_OR_WITNESSED_WINDOW_REQUIRED'):
            recovery.retire(self.request, self.runtime, self.operator(), SimpleNamespace(check=lambda:None, proof=self.window_proof))
        self.assertEqual(before, {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in before})

    def test_crash_between_stores_resumes_exact_operation_then_read_only_idempotency(self):
        save = repair._save
        original_receipt = (self.root / self.request['write_paths']['receipt']).read_bytes()
        observed_phases = []
        def crash(root, relative, value):
            if relative == self.request['write_paths']['journal'] and value.get('phase') == 'CAPABILITY_REVOKED':
                raise KeyboardInterrupt('fixture interrupted after capability store')
            return save(root, relative, value)
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
            with patch.object(repair, '_save', side_effect=crash), self.assertRaises(KeyboardInterrupt):
                self.retire()
            self.assertEqual(authorization.load(self.root, self.request['repair_id'])['state'], 'STALE')
            self.assertEqual(json.loads((self.root / self.request['write_paths']['active']).read_text())['state'], 'REPAIR_PROPOSED')
            old_approval = self.operator()
            with self.assertRaisesRegex(recovery.Denied, 'OPERATOR_APPROVAL_ACTION_MISMATCH'):
                recovery.retire(self.request, self.runtime, old_approval, self.window, resume=True)
            def observe(root, relative, value):
                if relative == self.request['write_paths']['journal']:
                    observed_phases.append(value['phase'])
                return save(root, relative, value)
            with patch.object(repair, '_save', side_effect=observe):
                result = self.retire(resume=True)
            self.assertEqual(result['retirement_result'], 'NONPASS_RETIRED')
            self.assertEqual(result['repair_result'], 'FAILED')
            order = ['PREPARED','CAPABILITY_REVOKED','AUDIT_RECORDED','ACTIVE_TERMINAL','RECEIPT_TERMINAL','COMMITTED']
            self.assertEqual([order.index(phase) for phase in observed_phases], sorted(order.index(phase) for phase in observed_phases))
            self.assertEqual((self.root / self.request['write_paths']['original_receipt']).read_bytes(), original_receipt)
            receipt = json.loads((self.root / self.request['write_paths']['receipt']).read_text())
            self.assertEqual(receipt['proposal'], self.original['proposal'])
            self.assertEqual(receipt['state'], 'REPAIR_FAILED')
            self.assertEqual((self.root / self.request['write_paths']['active']).read_bytes(), (self.root / self.request['write_paths']['receipt']).read_bytes())
            self.assertFalse(authorization.load(self.root, self.request['repair_id']).get('lease_id'))
            self.assert_preimages()
            before = {str(path.relative_to(self.root)):path.read_bytes() for path in (self.root / '.mxagile/state').rglob('*') if path.is_file()}
            first = recovery.retirement_status(self.root, self.request)
            self.assertEqual(first, recovery.retirement_status(self.root, self.request))
            self.assertEqual(first['phase'], 'COMMITTED')
            after = {str(path.relative_to(self.root)):path.read_bytes() for path in (self.root / '.mxagile/state').rglob('*') if path.is_file()}
            self.assertEqual(before, after, 'status/idempotency reads must not touch any store')
            with self.assertRaisesRegex(recovery.Denied, 'ALREADY_RETIRED_USE_READ_ONLY_STATUS'):
                recovery.retire(self.request, self.runtime, self.operator(resume=True), self.window, resume=True)

    def test_current_resume_approval_and_caller_mutation_in_fresh_doctor_denies_writes(self):
        save = repair._save
        def crash(root, relative, value):
            if relative == self.request['write_paths']['journal'] and value.get('phase') == 'CAPABILITY_REVOKED':
                raise KeyboardInterrupt('prepared fixture interrupted after capability store')
            return save(root, relative, value)
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
            with patch.object(repair, '_save', side_effect=crash), self.assertRaises(KeyboardInterrupt):
                self.retire()
        before = {str(path.relative_to(self.root)):path.read_bytes()
                  for path in (self.root / '.mxagile/state').rglob('*') if path.is_file()}
        for field in ('approval_path','caller_decision_evidence'):
            with self.subTest(field=field):
                operator = self.operator(resume=True)
                fields = dict(operator.actor_fields)
                path = Path(fields['approval_path'] if field == 'approval_path' else fields['caller_decision_evidence']['path'])
                def state(*args, **kwargs):
                    path.write_bytes(b'{}')
                    return copy.deepcopy(self.original)
                with patch.object(recovery, 'current_state', side_effect=state):
                    with patch.object(repair, '_save', wraps=save) as writes, self.assertRaisesRegex(recovery.Denied, 'INPUT_HASH_MISMATCH'):
                        self.retire(operator=operator, resume=True)
                    writes.assert_not_called()
                after = {str(path.relative_to(self.root)):path.read_bytes()
                         for path in (self.root / '.mxagile/state').rglob('*') if path.is_file()}
                self.assertEqual(before, after)
                self.assert_preimages()

    def test_foreign_doctor_intermediate_is_denied_before_capability_or_receipt_write(self):
        save = repair._save
        def crash_before_journal_phase(root, relative, value):
            if relative == self.request['write_paths']['journal'] and value.get('phase') == 'CAPABILITY_REVOKED':
                raise KeyboardInterrupt('fixture crash between stores')
            return save(root, relative, value)
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
            with patch.object(repair, '_save', side_effect=crash_before_journal_phase), self.assertRaises(KeyboardInterrupt):
                self.retire()
            foreign = dict(copy.deepcopy(self.original), state='REPAIR_FAILED', repair_result='FAILED',
                           failure_code='REPAIR_OPERATOR_INTERRUPTED_RETIREMENT',
                           maintainer_retirement={'request_hash':self.request['request_hash']}, unexpected_field='foreign')
            active = self.root / self.request['write_paths']['active']
            active.write_text(json.dumps(foreign), encoding='utf-8')
            cap = self.root / self.request['write_paths']['capability']
            receipt = self.root / self.request['write_paths']['receipt']
            before = (cap.read_bytes(), receipt.read_bytes())
            with self.assertRaises(recovery.Denied):
                recovery.retire(self.request, self.runtime, self.operator(resume=True), self.window, resume=True)
            self.assertEqual((cap.read_bytes(), receipt.read_bytes()), before)
            self.assert_preimages()

    def assert_no_retirement_write(self, before):
        self.assertFalse((self.root / self.request['write_paths']['journal']).exists())
        for name, raw in before.items():
            self.assertEqual((self.root / self.request['write_paths'][name]).read_bytes(), raw)
        self.assertEqual(recovery.audit_snapshot(self.root, self.runtime), self.request['audit_hashes'])
        self.assert_preimages()

    def test_missing_stdin_ack_denies_before_any_retirement_write(self):
        before = {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)), patch.object(sys, 'stdin', io.StringIO('')):
            with patch.object(repair, '_save', wraps=repair._save) as save, self.assertRaisesRegex(recovery.Denied, 'EXTERNAL_CAPTURE_ACK_REQUIRED'):
                recovery.retire(self.request, self.runtime, self.operator(), self.window)
            save.assert_not_called()
        self.assert_no_retirement_write(before)

    def test_stdin_ack_transport_uses_durable_external_capture_before_prepared(self):
        operator = self.operator()
        transcript = io.StringIO()
        request, runtime = self.request, self.runtime
        class SyntheticCallerPipe:
            def readline(self, limit):
                line = next(line for line in transcript.getvalue().splitlines() if line.startswith('MAINTENANCE_WINDOW_PROOF '))
                packet = json.loads(line.partition(' ')[2])
                descriptor = recovery.persist_window_capture(request, packet, operator)
                return json.dumps(descriptor)+'\n'
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)), patch.object(sys, 'stderr', transcript), patch.object(sys, 'stdin', SyntheticCallerPipe()):
            result = recovery.retire(request, runtime, operator, self.window)
        self.assertEqual(result['state'], 'COMMITTED')
        self.assert_preimages()

    def test_fsync_capture_then_ack_precedes_prepared_crash_and_external_resume(self):
        operator = self.operator()
        save = repair._save
        barriers = []
        real_fsync = os.fsync
        def fsync(fd):
            real_fsync(fd)
            barriers.append('fsync')
        def caller(packet):
            self.assertFalse((self.root / self.request['write_paths']['journal']).exists())
            with patch.object(os, 'fsync', side_effect=fsync):
                descriptor = recovery.persist_window_capture(self.request, packet, operator)
            self.assertEqual(len(barriers), 2)
            barriers.append('ack')
            return descriptor
        def prepared_crash(root, relative, value):
            if relative == self.request['write_paths']['journal'] and value['phase'] == 'PREPARED':
                self.assertEqual(barriers, ['fsync','fsync','ack'])
                recovery.verify_capture_evidence(self.request, recovery.read_json(self.request['window_capture']['packet_path']),
                    dict(operator.actor_fields), {'action':'retire-window-capture',
                    'ack_path':value['window_capture_evidence']['ack_path'],
                    'ack_sha256':value['window_capture_evidence']['ack_sha256']})
                save(root, relative, value)
                raise KeyboardInterrupt('crash immediately after durable PREPARED')
            return save(root, relative, value)
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
            with patch.object(repair, '_save', side_effect=prepared_crash), self.assertRaises(KeyboardInterrupt):
                self.retire(operator=operator, callback=caller)
            self.assertEqual(recovery.retirement_status(self.root, self.request)['phase'], 'PREPARED')
            witness = Path(self.request['window_capture']['packet_path'])
            retained = witness.read_bytes()
            resume_operator = self.operator(resume=True)
            journal = recovery.read_json(self.root / self.request['write_paths']['journal'])
            ack_path = Path(self.request['window_capture']['ack_path'])
            ack_raw = ack_path.read_bytes()
            ack_path.write_bytes(b'{}')
            before_resume = (self.root / self.request['write_paths']['journal']).read_bytes()
            with self.assertRaises(recovery.Denied):
                recovery.resume_window_approval(self.request, resume_operator, journal, self.request['bundle'])
            self.assertEqual((self.root / self.request['write_paths']['journal']).read_bytes(), before_resume)
            ack_path.write_bytes(ack_raw)
            witness.unlink()
            with self.assertRaisesRegex(recovery.Denied, 'UNSAFE_INPUT'):
                recovery.resume_window_approval(self.request, resume_operator, journal, self.request['bundle'])
            witness.write_bytes(retained)
            with patch.object(recovery, 'process_rows', return_value=[]):
                window = recovery.resume_window_approval(self.request, resume_operator, journal, self.request['bundle'])
                result = recovery.retire(self.request, self.runtime, resume_operator, window, resume=True)
            self.assertEqual(result['state'], 'COMMITTED')
            self.assertEqual(witness.read_bytes(), retained)
        self.assert_preimages()

    def test_ack_foreign_mutation_replay_missing_and_io_failure_never_prepare(self):
        for fault in ('flag','foreign_action','foreign_nonce','foreign_root','foreign_bundle','foreign_caller','caller_evidence_mutated','replay_challenge','packet_mutated','missing_ack','io_failure'):
            with self.subTest(fault=fault):
                for path in self.request['window_capture'].values():
                    Path(path).unlink(missing_ok=True)
                operator = self.operator()
                before = {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
                def caller(packet):
                    if fault == 'flag':
                        return True
                    if fault == 'io_failure':
                        with patch.object(os, 'fsync', side_effect=OSError('synthetic durable IO failure')):
                            return recovery.persist_window_capture(self.request, packet, operator)
                    descriptor = recovery.persist_window_capture(self.request, packet, operator)
                    ack_path = Path(descriptor['ack_path'])
                    ack = json.loads(ack_path.read_text())
                    if fault == 'foreign_action':ack['action'] = 'resume'
                    elif fault == 'foreign_nonce':ack['nonce'] = '0'*32
                    elif fault == 'foreign_root':ack['root'] = str(self.root.parent / 'foreign-root')
                    elif fault == 'foreign_bundle':ack['bundle_hash'] = '0'*64
                    elif fault == 'foreign_caller':ack['caller_reference'] = 'FOREIGN_SYNTHETIC'
                    elif fault == 'caller_evidence_mutated':
                        Path(dict(operator.actor_fields)['caller_decision_evidence']['path']).write_bytes(b'{}')
                    elif fault == 'replay_challenge':ack['capture_challenge'] = '0'*32
                    elif fault == 'packet_mutated':
                        changed = dict(packet, capture_challenge='0'*32)
                        Path(self.request['window_capture']['packet_path']).write_text(json.dumps(changed))
                        ack['packet_sha256'] = recovery.sha(Path(self.request['window_capture']['packet_path']).read_bytes())
                    elif fault == 'missing_ack':
                        ack_path.unlink()
                        return descriptor
                    ack_path.write_text(json.dumps(ack))
                    descriptor['ack_sha256'] = recovery.sha(ack_path.read_bytes())
                    return descriptor
                with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
                    with patch.object(repair, '_save', wraps=repair._save) as save, self.assertRaises((ValueError,OSError)):
                        self.retire(operator=operator, callback=caller)
                    save.assert_not_called()
                self.assert_no_retirement_write(before)

    def test_caller_evidence_mutation_inside_fresh_doctor_denies_before_prepared(self):
        operator = self.operator()
        before = {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
        calls = [0]
        def state(*args, **kwargs):
            calls[0] += 1
            if calls[0] == 2:
                Path(dict(operator.actor_fields)['caller_decision_evidence']['path']).write_bytes(b'{}')
            return copy.deepcopy(self.original)
        with patch.object(recovery, 'current_state', side_effect=state):
            with patch.object(repair, '_save', wraps=repair._save) as save, self.assertRaisesRegex(recovery.Denied, 'INPUT_HASH_MISMATCH'):
                self.retire(operator=operator)
            save.assert_not_called()
        self.assert_no_retirement_write(before)

    def test_post_ack_old_binding_window_and_expiry_changes_deny_before_prepared(self):
        for fault in ('core','window','expiry','ack_during_fresh_doctor'):
            with self.subTest(fault=fault):
                for path in self.request['window_capture'].values():Path(path).unlink(missing_ok=True)
                operator = self.operator()
                before = {name:(self.root / self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
                core = self.root / self.request['read_paths']['core']
                core_raw = core.read_bytes()
                closed = [True]
                clock_patch = None
                def caller(packet):
                    nonlocal clock_patch
                    descriptor = recovery.persist_window_capture(self.request, packet, operator)
                    if fault == 'core':core.write_bytes(b'{}')
                    elif fault == 'window':closed[0] = False
                    elif fault == 'expiry':
                        clock_patch = patch.object(recovery, 'datetime', wraps=datetime)
                        clock = clock_patch.start()
                        clock.now.return_value = datetime.now(timezone.utc)+timedelta(days=1)
                    return descriptor
                def check():
                    if not closed[0]:recovery.deny('NEW_OR_UNKNOWN_WRITER_DURING_HOLD')
                window = recovery.WindowApproval(self.request['request_hash'], json.dumps(self.window_proof), check, recovery._WINDOW_SEAL)
                calls = [0]
                def state(*args, **kwargs):
                    calls[0] += 1
                    if fault == 'ack_during_fresh_doctor' and calls[0] == 2:
                        Path(self.request['window_capture']['ack_path']).write_bytes(b'{}')
                    return copy.deepcopy(self.original)
                try:
                    with patch.object(recovery, 'current_state', side_effect=state):
                        with patch.object(repair, '_save', wraps=repair._save) as save, self.assertRaises((ValueError,OSError)):
                            recovery.retire(self.request, self.runtime, operator, window, capture_callback=caller)
                        save.assert_not_called()
                finally:
                    core.write_bytes(core_raw)
                    if clock_patch is not None:clock_patch.stop()
                self.assert_no_retirement_write(before)

    def test_retirement_never_prunes_or_rewrites_original_audit(self):
        event = run_events.append_event(self.root, 'recovery_required', run_id=self.request['original_run_id'],
                                       actor='synthetic_fixture', host='mxagile', payload={'state':'REPAIR_PROPOSED'})
        event.update(event_id='EVT-'+'4'*32, occurred_at='2010-01-01T00:00:00.000Z', sequence=2)
        old = self.root / '.mxagile/state/runs/events-RUN_AUDIT-2010-01.jsonl'
        old.write_bytes((json.dumps(event)+'\n').encode())
        before = old.read_bytes()
        self.bind_audit()
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.original)):
            result = self.retire()
        self.assertEqual(result['repair_result'], 'FAILED')
        self.assertTrue(old.exists(), 'retirement must not invoke retention pruning of original evidence')
        self.assertEqual(old.read_bytes(), before)
        self.assert_preimages()


class OrphanJournalTests(unittest.TestCase):
    """Synthetic authority/window adapters; actual stores, capture ACK and audit bytes."""
    def setUp(self):
        self.case = JournalTests('test_plain_window_cannot_retire_even_with_validated_caller_transport')
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.request = self.case.request
        self.root = self.case.root
        self.request.pop('host')
        self.request.update(schema_version=2, evidence_class=recovery.ORPHAN_CLASS, observed_writers=[],
            original_host_history={'pid':2147483647,'host_exit':'UNKNOWN','descendant_exit':'UNKNOWN'},
            scope_inventory={'root':str(self.root),'original_run_id':self.request['original_run_id'],
                             'operator':self.request['operator'],'launch_paths':[str(self.root)],
                             'process_names':['python.exe']})
        self.request['orphan_evidence'] = {}
        for name,value in (('history', {'root':str(self.root),'original_run_id':self.request['original_run_id'],
                                      **self.request['original_host_history']}),
                           ('scope', self.request['scope_inventory'])):
            path = self.case.base.directory / ('orphan-' + name + '.json')
            path.write_text(json.dumps(value), encoding='utf-8')
            self.request['orphan_evidence'][name] = {'path':str(path),'sha256':recovery.sha(path.read_bytes())}
        self.case.base.rehash()
        self.proof = {'kind':recovery.ORPHAN_CLASS,'writers':[],
                      'admission':'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD',
                      'original_host_history':self.request['original_host_history'],
                      'scope_hash':recovery.digest(self.request['scope_inventory']),
                      'observed_at':datetime.now(timezone.utc).isoformat()}

    def approval(self, resume=False):
        path, raw_hash, reference, evidence = self.case.base.approval_files(
            action='orphan-resume' if resume else 'orphan-retire',
            journal=self.root / self.request['write_paths']['journal'] if resume else None)
        return recovery.approve(self.request, path, raw_hash, True, reference, self.request['bundle'])

    def window(self):
        return recovery.WindowApproval(self.request['request_hash'], json.dumps(self.proof),
                                       lambda:None, recovery._ORPHAN_WINDOW_SEAL)

    def test_orphan_prepared_capture_crash_resume_preserves_history_and_originals(self):
        operator = self.approval()
        save = repair._save
        def crash(root, relative, value):
            saved = save(root, relative, value)
            if relative == self.request['write_paths']['journal'] and value['phase'] == 'PREPARED':
                self.assertTrue(Path(self.request['window_capture']['packet_path']).exists())
                self.assertTrue(Path(self.request['window_capture']['ack_path']).exists())
                raise KeyboardInterrupt('synthetic fixture after actual PREPARED save')
            return saved
        with patch.object(recovery, 'current_state', return_value=copy.deepcopy(self.case.original)):
            with patch.object(repair, '_save', side_effect=crash), self.assertRaises(KeyboardInterrupt):
                recovery.retire(self.request, self.case.runtime, operator, self.window(),
                    capture_callback=lambda packet:recovery.persist_window_capture(self.request, packet, operator))
            journal_path = self.root / self.request['write_paths']['journal']
            journal = recovery.read_json(journal_path)
            self.assertEqual(journal['phase'], 'PREPARED')
            packet = Path(self.request['window_capture']['packet_path']).read_bytes()
            ack = Path(self.request['window_capture']['ack_path']).read_bytes()
            resumed = self.approval(resume=True)
            with patch.object(recovery, 'orphan_process_rows', return_value=[]):
                window = recovery.resume_window_approval(self.request, resumed, journal, self.request['bundle'])
                result = recovery.retire(self.request, self.case.runtime, resumed, window, resume=True)
            self.assertEqual(result['state'], 'COMMITTED')
            self.assertEqual(result['original_host_history']['host_exit'], 'UNKNOWN')
            self.assertEqual(result['original_host_history']['descendant_exit'], 'UNKNOWN')
            self.assertEqual(Path(self.request['window_capture']['packet_path']).read_bytes(), packet)
            self.assertEqual(Path(self.request['window_capture']['ack_path']).read_bytes(), ack)
            final = recovery.read_json(journal_path)
            self.assertEqual(final['expected_terminal']['failure_code'], 'REPAIR_LEGACY_ORPHAN_RETIRED')
            self.assertEqual(final['expected_event']['payload']['original_host_history'], self.request['original_host_history'])
            for name in ('active','receipt','capability'):
                self.assertEqual(recovery.sha((self.root/self.request['write_paths']['original_'+name]).read_bytes()),
                                 self.request['original_hashes'][name])
            first = recovery.retirement_status(self.root, self.request)
            self.assertEqual(first, recovery.retirement_status(self.root, self.request))
            self.assertEqual(first['retirement_result'], 'NONPASS_RETIRED')
        self.case.assert_preimages()

    def test_public_orphan_inspect_is_readonly_and_rejects_replacement_host(self):
        argv = ['maintainer_recovery.py','orphan-inspect','--bundle-manifest','synthetic-manifest.json',
                '--bundle-sha256','0'*64,'--project-root',str(self.root),
                '--repair-id',self.request['repair_id'],'--original-run-id',self.request['original_run_id'],
                '--proposal-hash',self.request['proposal_hash'],'--plan-hash',self.request['plan_hash'],
                '--window-packet-file',self.request['window_capture']['packet_path'],
                '--window-ack-file',self.request['window_capture']['ack_path']]
        for name in ('history','scope'):
            pointer = self.request['orphan_evidence'][name]
            argv += ['--'+name+'-file',pointer['path'],'--'+name+'-sha256',pointer['sha256']]
        before = {path.relative_to(self.root):path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        for suffix,expected in (([],0),(['--host-pid','123'],2)):
            output, errors = io.StringIO(), io.StringIO()
            with patch.object(sys,'argv',argv+suffix), patch.object(sys,'stdout',output), patch.object(sys,'stderr',errors), \
                 patch.object(recovery,'verify_bundle',return_value=self.request['bundle']), \
                 patch.object(recovery,'load_runtime',return_value=self.case.runtime), \
                 patch.object(recovery,'current_state',return_value=copy.deepcopy(self.case.original)), \
                 patch.object(recovery,'orphan_process_rows',return_value=[]), \
                 patch.object(recovery,'actor',return_value=self.request['operator']):
                self.assertEqual(recovery.main(),expected,errors.getvalue())
            if expected == 0:
                public_request = json.loads(output.getvalue())
                self.assertEqual(public_request['evidence_class'],recovery.ORPHAN_CLASS)
                self.assertNotIn('host',public_request)
                self.assertEqual(public_request['original_host_history']['host_exit'],'UNKNOWN')
            else:self.assertIn('INSPECT_GRAMMAR_INVALID',errors.getvalue())
        self.assertEqual(before,{path.relative_to(self.root):path.read_bytes() for path in self.root.rglob('*') if path.is_file()})

    def test_public_status_rejects_cross_class_and_retires_only_with_orphan_approval(self):
        self.case.base.api_request()
        path = self.case.base.directory / 'public-orphan-request.json'
        path.write_text(json.dumps(self.request), encoding='utf-8')
        argv = ['maintainer_recovery.py','orphan-status','--bundle-manifest','synthetic-manifest.json',
                '--bundle-sha256','0'*64,'--request-file',str(path),
                '--request-sha256',recovery.sha(path.read_bytes())]
        for action,code in (('orphan-status',0),('status',2),('retire',2),('orphan-retire',2)):
            with self.subTest(action=action):
                current = list(argv); current[1] = action
                output, errors = io.StringIO(), io.StringIO()
                with patch.object(sys,'argv',current), patch.object(sys,'stdout',output), patch.object(sys,'stderr',errors), \
                     patch.object(recovery,'verify_bundle',return_value=self.request['bundle']), \
                     patch.object(recovery,'load_runtime',return_value=self.case.runtime), \
                     patch.object(recovery,'actor',return_value=self.request['operator']):
                    self.assertEqual(recovery.main(), code)
                if code == 0:
                    self.assertEqual(json.loads(output.getvalue())['original_host_history']['host_exit'],'UNKNOWN')
                elif action != 'orphan-retire':
                    self.assertIn('REQUEST_EVIDENCE_CLASS_ACTION_MISMATCH',errors.getvalue())
                else:self.assertIn('CALLER_APPROVAL_REQUIRED',errors.getvalue())

    def test_old_window_seal_and_wrong_action_cannot_open_orphan_transaction(self):
        operator = self.approval()
        before = {name:(self.root/self.request['write_paths'][name]).read_bytes() for name in ('active','receipt','capability')}
        with self.assertRaisesRegex(recovery.Denied, 'VALIDATED_NATIVE_OR_WITNESSED_WINDOW_REQUIRED'):
            recovery.retire(self.request, self.case.runtime, operator, self.case.window)
        path, raw_hash, reference, evidence = self.case.base.approval_files(action='retire')
        with self.assertRaisesRegex(recovery.Denied, 'ACTUAL_OPERATOR_APPROVAL_REQUIRED'):
            recovery.approve(self.request, path, raw_hash, True, reference, self.request['bundle'])
        self.case.assert_no_retirement_write(before)

    @unittest.skipUnless(sys.platform == 'win32' and shutil.which('pwsh'), 'Windows scoped handle fixture')
    def test_actual_current_handle_exit_and_new_writer_denial(self):
        pwsh = str(Path(shutil.which('pwsh')).resolve())
        bundle = {'runtime_files':{pwsh:recovery.sha(Path(pwsh).read_bytes())}}
        self.request['scope_inventory']['process_names'] = ['scoped-fixture-writer.exe']
        scope = Path(self.request['orphan_evidence']['scope']['path'])
        scope.write_text(json.dumps(self.request['scope_inventory']), encoding='utf-8')
        self.request['orphan_evidence']['scope']['sha256'] = recovery.sha(scope.read_bytes())
        child = subprocess.Popen([sys.executable,'-B','-c','import sys; sys.stdin.readline()',str(self.root)], stdin=subprocess.PIPE, text=True)
        self.addCleanup(lambda: child.poll() is None and child.terminate())
        ready = threading.Event()
        class OperatorNotice(io.StringIO):
            def write(inner, text):
                if text.startswith('OPERATOR_CLOSE_REQUIRED '):ready.set()
                return super().write(text)
        def close_owned_child():
            if ready.wait(20):
                child.stdin.write('\n')
                child.stdin.flush()
                child.wait(timeout=10)
        closer = None
        try:
            rows = recovery.orphan_process_rows(self.request, bundle)
            self.assertEqual({row['pid'] for row in rows}, {child.pid},
                             [(row['pid'],row['name'],row['parent']) for row in rows])
            row = next(row for row in rows if row['pid'] == child.pid)
            observed = recovery.ProcessHandle(row)
            try:self.request['observed_writers'] = [observed.identity]
            finally:observed.close()
            closer = threading.Thread(target=close_owned_child)
            closer.start()
            with patch.object(sys, 'stderr', OperatorNotice()):
                with recovery.OrphanMaintenanceWindow(self.request, bundle, timeout=20) as window:
                    self.assertFalse(window.handles[child.pid].alive())
                    self.assertEqual(child.wait(timeout=10), 0)
                    proof = recovery.orphan_window_approval(self.request, window)
                    self.assertEqual(json.loads(proof.proof_json)['original_host_history']['host_exit'], 'UNKNOWN')
                    late = subprocess.Popen([sys.executable,'-B','-c','import sys; sys.stdin.readline()',str(self.root)], stdin=subprocess.PIPE, text=True)
                    try:
                        with self.assertRaisesRegex(recovery.Denied, 'ORPHAN_NEW_OR_UNKNOWN_WRITER_DURING_HOLD'):
                            window.check()
                    finally:
                        late.stdin.write('\n'); late.stdin.flush()
                        self.assertEqual(late.wait(timeout=10), 0)
                        late.stdin.close()
                    window.check()
        finally:
            ready.set()
            if child.poll() is None:
                child.stdin.write('\n'); child.stdin.flush()
            child.wait(timeout=10)
            if closer:closer.join(timeout=25)
            child.stdin.close()

    def test_history_scope_and_current_writer_changes_deny(self):
        recovery.validate_request(self.request, self.request['bundle'])
        history = copy.deepcopy(self.request['original_host_history'])
        self.request['original_host_history']['host_exit'] = 'POSITIVE_WINDOWS_HANDLE_EXIT'
        self.case.base.rehash()
        with self.assertRaisesRegex(recovery.Denied, 'ORPHAN_HISTORY_MUST_REMAIN_UNKNOWN'):
            recovery.validate_request(self.request, self.request['bundle'])
        self.request['original_host_history'] = history
        self.case.base.rehash()
        scope = Path(self.request['orphan_evidence']['scope']['path'])
        scope_raw = scope.read_bytes()
        scope.write_bytes(b'{}')
        with self.assertRaisesRegex(recovery.Denied, 'INPUT_HASH_MISMATCH'):
            recovery.validate_request(self.request, self.request['bundle'])
        scope.write_bytes(scope_raw)
        with patch.object(recovery, 'orphan_process_rows', return_value=[{'pid':345}]):
            with self.assertRaisesRegex(recovery.Denied, 'ORPHAN_CURRENT_WRITER_SET_CHANGED'):
                with recovery.OrphanMaintenanceWindow(self.request, self.request['bundle']):
                    self.fail('new writer must deny')


if __name__ == '__main__':
    unittest.main()
