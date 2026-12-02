"""Bounded maintainer tests. Caller decisions are synthetic, never real CAP authority."""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import maintainer_recovery as recovery
from run_events import _FileLock


class MaintainerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='mxagile-maintainer-')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.root = self.directory / 'project'
        self.root.mkdir()
        host = {'pid':123, 'parent':122, 'birth':'123456', 'image':str(Path(sys.executable).resolve()),
                'image_sha256':'a'*64, 'command_sha256':'b'*64}
        self.bundle = {'fixture':'SYNTHETIC_NOT_PUBLISHED'}
        self.request = {'schema_version':1, 'nonce':'a'*32, 'root':str(self.root), 'repair_id':'REPAIR-'+'b'*32,
                        'original_run_id':'RUN-synthetic-fixture', 'proposal_hash':'c'*64, 'plan_hash':'d'*64,
                        'bundle':self.bundle, 'operator':{'sid':'SYNTHETIC-SID', 'name':'fixture'},
                        'write_paths':recovery.paths('a'*32, 'REPAIR-'+'b'*32),
                        'original_hashes':{'active':'e'*64, 'receipt':'f'*64, 'capability':'0'*64},
                        'host':host, 'observed_writers':[host]}
        self.rehash()

    def rehash(self):
        self.request['request_hash'] = recovery.digest({k:v for k,v in self.request.items() if k != 'request_hash'})

    def api_request(self):
        self.request.setdefault('window_capture', {'packet_path':str(self.directory / 'original-window.json'),
                                                   'ack_path':str(self.directory / 'original-window-ack.json')})
        self.request.setdefault('audit_hashes', {})
        self.request.setdefault('audit_month', datetime.now(timezone.utc).strftime('%Y-%m'))
        self.request.setdefault('read_paths', {'core':'.mxagile/state/core-provenance.json',
            'stage':'.mxagile/state/runs/diagnostic-repair-candidates/' + self.request['original_run_id'] + '/STAGE-'+'1'*32+'.json'})
        self.request['original_hashes'].setdefault('core', '4'*64)
        self.request['original_hashes'].setdefault('stage', '5'*64)
        self.request['write_paths'] = recovery.paths(self.request['nonce'], self.request['repair_id'],
            self.request['audit_hashes'], self.request['audit_month'])
        self.rehash()

    def approval_files(self, *, action='retire', journal=None, window=None):
        self.api_request()
        reference = 'USER-synthetic-fixture'
        journal_hash = None
        witness = None
        if action in ('resume', 'orphan-resume'):
            journal_hash = recovery.sha(Path(journal).read_bytes())
            # Resume reads the earlier external capture, never manufactures one from journal.
            packet_path = Path(self.request['window_capture']['packet_path'])
            if window is not None:
                packet = json.loads(packet_path.read_text())
                packet['window'] = window
                packet_path.write_text(json.dumps(packet), encoding='utf-8')
            witness = {'path':str(packet_path),'sha256':recovery.sha(packet_path.read_bytes())}
        decision = {'reference':reference, 'decision':True, 'request_hash':self.request['request_hash'],
                    'operator':self.request['operator'], 'root':str(self.root), 'nonce':self.request['nonce'],
                    'original_run_id':self.request['original_run_id'],
                    'observed_writers_hash':recovery.digest(self.request['observed_writers']),
                    'no_new_writers_hold':True, 'caller_reference':'SYNTHETIC_TEST_ONLY',
                    'action':action, 'journal_sha256':journal_hash, 'original_window_evidence':witness,
                    'window_capture':self.request['window_capture']}
        stamp = str(time.time_ns())
        evidence = self.directory / ('decision-' + stamp + '.json')
        evidence.write_text(json.dumps(decision), encoding='utf-8')
        approval = {'schema_version':1, 'decision':True, 'human_reference':reference,
                    'request_hash':self.request['request_hash'], 'nonce':self.request['nonce'],
                    'operator':self.request['operator'], 'bundle_hash':recovery.digest(self.bundle),
                    'expires_at':(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat(),
                    'caller_decision_evidence':{'reference':reference, 'path':str(evidence),
                                              'sha256':recovery.sha(evidence.read_bytes())},
                    'no_new_writers_hold':True, 'action':action, 'journal_sha256':journal_hash,
                    'original_window_evidence':witness, 'window_capture':self.request['window_capture']}
        path = self.directory / ('approval-' + stamp + '.json')
        path.write_text(json.dumps(approval), encoding='utf-8')
        return path, recovery.sha(path.read_bytes()), reference, evidence

    def test_status_rejects_rehashed_foreign_metadata_and_extra_selectors(self):
        self.api_request()
        request_file = self.directory / 'request.json'
        for mutation in ('foreign_path', 'extra_field', 'foreign_nonce'):
            with self.subTest(mutation=mutation):
                request = json.loads(json.dumps(self.request))
                if mutation == 'foreign_path':
                    request['write_paths']['journal'] = '..\\outside.json'
                elif mutation == 'extra_field':
                    request['human_confirmed'] = True
                else:
                    request['nonce'] = '..\\outside'
                request['request_hash'] = recovery.digest({k:v for k,v in request.items() if k != 'request_hash'})
                request_file.write_text(json.dumps(request), encoding='utf-8')
                with patch.object(recovery, 'verify_bundle', return_value=self.bundle), contextlib.redirect_stderr(io.StringIO()):
                    result = recovery.main(['status', '--bundle-manifest', str(self.directory / 'bundle.json'),
                        '--bundle-sha256', 'a'*64, '--request-file', str(request_file),
                        '--request-sha256', recovery.sha(request_file.read_bytes())])
                self.assertEqual(result, 2)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_plain_operator_dictionary_cannot_retire_or_write(self):
        self.api_request()
        with self.assertRaisesRegex(recovery.Denied, 'VALIDATED_OPERATOR_APPROVAL_REQUIRED'):
            recovery.retire(self.request, {}, {'kind':'EXPLICIT_HUMAN_OPERATOR'}, object())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_confirmed_flag_without_exact_caller_scope_is_denied(self):
        path, raw_hash, reference, evidence = self.approval_files()
        decision = json.loads(evidence.read_text())
        decision['no_new_writers_hold'] = False
        evidence.write_text(json.dumps(decision), encoding='utf-8')
        approval = json.loads(path.read_text())
        approval['caller_decision_evidence']['sha256'] = recovery.sha(evidence.read_bytes())
        path.write_text(json.dumps(approval), encoding='utf-8')
        with patch.object(recovery, 'actor', return_value=self.request['operator']):
            with self.assertRaisesRegex(recovery.Denied, 'CALLER_DECISION_EVIDENCE_MISMATCH'):
                recovery.approve(self.request, path, recovery.sha(path.read_bytes()), True, reference, self.bundle)

    def test_validated_synthetic_approval_cannot_be_rebound(self):
        path, raw_hash, reference, evidence = self.approval_files()
        with patch.object(recovery, 'actor', return_value=self.request['operator']):
            approval = recovery.approve(self.request, path, raw_hash, True, reference, self.bundle)
        self.request['plan_hash'] = '1'*64
        self.rehash()
        with self.assertRaisesRegex(recovery.Denied, 'VALIDATED_OPERATOR_APPROVAL_REQUIRED'):
            recovery.retire(self.request, {}, approval, object())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_foreign_caller_identity_and_root_local_evidence_are_denied(self):
        path, raw_hash, reference, evidence = self.approval_files()
        with patch.object(recovery, 'actor', return_value={'sid':'OTHER', 'name':'other'}):
            with self.assertRaisesRegex(recovery.Denied, 'ACTUAL_OPERATOR_APPROVAL_REQUIRED'):
                recovery.approve(self.request, path, raw_hash, True, reference, self.bundle)
        local = self.root / 'local-decision.json'
        local.write_bytes(evidence.read_bytes())
        value = json.loads(path.read_text())
        value['caller_decision_evidence']['path'] = str(local)
        path.write_text(json.dumps(value), encoding='utf-8')
        with patch.object(recovery, 'actor', return_value=self.request['operator']):
            with self.assertRaisesRegex(recovery.Denied, 'CALLER_EVIDENCE_MUST_BE_EXTERNAL'):
                recovery.approve(self.request, path, recovery.sha(path.read_bytes()), True, reference, self.bundle)

    def test_capture_paths_and_caller_approval_cannot_rebind(self):
        self.api_request()
        original = json.loads(json.dumps(self.request))
        for capture in ({'packet_path':str(self.root / 'packet.json'), 'ack_path':str(self.directory / 'ack.json')},
                        {'packet_path':str(self.directory / 'same.json'), 'ack_path':str(self.directory / 'same.json')}):
            with self.subTest(capture=capture):
                self.request = json.loads(json.dumps(original))
                self.request['window_capture'] = capture
                self.rehash()
                with self.assertRaises(recovery.Denied):
                    recovery.validate_request(self.request, self.bundle)
        self.request = original
        path, raw_hash, reference, evidence = self.approval_files()
        approval = json.loads(path.read_text())
        approval['window_capture']['ack_path'] = str(self.directory / 'foreign-ack.json')
        path.write_text(json.dumps(approval))
        with patch.object(recovery, 'actor', return_value=self.request['operator']):
            with self.assertRaisesRegex(recovery.Denied, 'ACTUAL_OPERATOR_APPROVAL_REQUIRED'):
                recovery.approve(self.request, path, recovery.sha(path.read_bytes()), True, reference, self.bundle)
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == 'nt', 'Windows positive-handle-exit qualification')
    def test_old_4b5_late_revoke_crosses_doctor_lock_but_window_waits_for_exit(self):
        pwsh = shutil.which('pwsh')
        self.assertIsNotNone(pwsh, 'required PowerShell runtime unavailable')
        archived = subprocess.run(['git', '-C', str(ROOT), 'archive', '--format=zip', recovery.OLD_CORE,
                                   'scripts', 'experiments/control-plane', '.mxagile'], capture_output=True, check=True).stdout
        old_source = self.directory / 'verified-old-source'
        with zipfile.ZipFile(io.BytesIO(archived)) as archive:
            archive.extractall(old_source)
        blob = subprocess.run(['git', '-C', str(ROOT), 'show', recovery.OLD_CORE+':experiments/control-plane/doctor_repair.py'],
                              capture_output=True, check=True).stdout
        # git archive applies distribution EOL attributes; execute the exact original Git blob instead.
        (old_source / 'experiments/control-plane/doctor_repair.py').write_bytes(blob)
        self.assertEqual((old_source / 'experiments/control-plane/doctor_repair.py').read_bytes(), blob)
        subprocess.run(['git', '-C', str(self.root), 'init', '--quiet'], check=True)
        (self.root / '.gitignore').write_text('.mxagile/state/runs/\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(self.root), 'add', '.gitignore'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '--quiet', '-m', 'fixture'], check=True)
        gate, ready = self.directory / 'release-old-writer', self.directory / 'writer-ready'
        script = """import json,sys,time
from pathlib import Path
old,root,gate,ready=map(Path,sys.argv[1:])
sys.path[:0]=[str(old/'experiments/control-plane'),str(old/'scripts')]
import doctor_repair as repair
record={'proposal':{'repair_id':'REPAIR-'+'b'*32,'run_id':'RUN-old-physical-fixture','proposal_hash':'c'*64,
                    'binding':{'mission_id':'M01','wave_id':'W01'}},'capability_hash':'d'*64,
        'audit_status':'RECORDED','transitions':[],'old_writer_marker':True}
ready.write_text('ready')
while not gate.exists(): time.sleep(.02)
repair._revoke(root,record,ValueError('old interrupted path'))
"""
        bundle = {'runtime_files':{str(Path(pwsh).resolve()):recovery.sha(Path(pwsh).read_bytes())}}
        start_rows = recovery.process_rows(self.root, -1, bundle)
        self.assertEqual(start_rows, [], 'fresh fixture scope already has a writer')
        print('FRESH_START_CENSUS: no unobservable Python identities; no fixture writers', flush=True)
        process = subprocess.Popen([sys.executable, '-B', '-c', script, str(old_source), str(self.root), str(gate), str(ready)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        def reap_owned_fixture():
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=10)
        self.addCleanup(reap_owned_fixture)
        early = recovery.ProcessHandle({'pid':process.pid, 'parent':os.getpid(),
                                        'command':subprocess.list2cmdline(process.args)})
        self.addCleanup(early.close)
        print('FRESH_EARLY_KERNEL_IDENTITY: ' + json.dumps(early.identity, sort_keys=True), flush=True)
        deadline = time.monotonic()+20
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(ready.exists(), 'old writer did not become ready')
        rows = recovery.process_rows(self.root, process.pid, bundle, held_handles={process.pid:early})
        handles = []
        try:
            for row in rows:
                handles.append(recovery.ProcessHandle(row))
            identities = [handle.identity for handle in handles]
        finally:
            for handle in handles:
                handle.close()
        host = next(identity for identity in identities if identity['pid'] == process.pid)
        self.assertEqual(host, early.identity, 'metadata must identify the held original kernel instance')
        wrong_birth = dict(host, birth=str(int(host['birth'])+1))
        with self.assertRaisesRegex(recovery.Denied, 'OBSERVED_WRITER_INSTANCE_CHANGED'):
            recovery.ProcessHandle.from_observed(wrong_birth)
        for unknown_pid in (process.pid, 999999999):
            reply = subprocess.CompletedProcess([], 0, json.dumps({'rows':[], 'unknown':[unknown_pid]}), '')
            with patch.object(recovery.subprocess, 'run', return_value=reply):
                with self.assertRaisesRegex(recovery.Denied, 'SCOPED_WRITER_IDENTITY_UNOBSERVABLE'):
                    recovery.process_rows(self.root, process.pid, bundle, held_handles={process.pid:early})
        print('SAFETY_NEGATIVES: wrong creation, live missing identity, unbound missing identity denied', flush=True)
        closed_signal = threading.Event()
        class OperatorPrompt(io.StringIO):
            def write(self, value):
                if 'OPERATOR_CLOSE_REQUIRED' in value:
                    closed_signal.set()
                return super().write(value)
        def release():
            if closed_signal.wait(20):
                gate.write_text('operator-controlled fixture release')
        thread = threading.Thread(target=release)
        thread.start()
        lock = self.root / '.mxagile/state/runs/doctor-repair/transition.lock'
        lock.parent.mkdir(parents=True)
        try:
            with _FileLock(lock), contextlib.redirect_stderr(OperatorPrompt()):
                with recovery.MaintenanceWindow(self.root, host, bundle, observed_writers=identities, timeout=20) as window:
                    self.assertFalse(any(handle.alive() for handle in window.handles.values()))
                    actual = json.loads((lock.parent / 'active.json').read_text())
                    self.assertTrue(actual['old_writer_marker'])
                    self.assertEqual(actual['state'], 'REPAIR_PRECONDITION_CHANGED')
                    window.check()
                    self.assertFalse(early.alive(), 'the early held instance must have positive kernel exit')
                    print('FRESH_WINDOW_POSITIVE_KERNEL_EXIT: ' + json.dumps(window.proof, sort_keys=True), flush=True)
        except recovery.Denied as exc:
            raise recovery.Denied(str(exc) + '; observed_old_writer_pid=' + str(process.pid)) from exc
        finally:
            thread.join(timeout=21)
            if process.poll() is None:
                process.terminate()
            stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, stderr.decode(errors='replace'))


if __name__ == '__main__':
    unittest.main()
