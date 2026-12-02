"""External operator-led retirement; never installed over the old Core tool map."""
from __future__ import annotations

import argparse
import contextlib
import copy
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import uuid

OLD_CORE = '4b5feddeee46d7d95ff12413ed846709e21f52ce'
STORE = '.mxagile/state/runs/doctor-repair/maintainer-recovery'
_APPROVAL_SEAL = object()
_WINDOW_SEAL = object()
_ORPHAN_WINDOW_SEAL = object()
ORPHAN_CLASS = 'CURRENT_OPERATOR_HELD_QUIESCENCE_V1'


def is_orphan(request):
    return request.get('schema_version') == 2 and request.get('evidence_class') == ORPHAN_CLASS


def operation_action(request, resume=False):
    return ('orphan-resume' if resume else 'orphan-retire') if is_orphan(request) else ('resume' if resume else 'retire')


@dataclass(frozen=True)
class OperatorApproval:
    actor_fields: tuple
    request_hash: str
    seal: object


@dataclass(frozen=True)
class WindowApproval:
    request_hash: str
    proof_json: str
    check_callback: object
    seal: object

    @property
    def proof(self):
        return json.loads(self.proof_json)

    def check(self):
        self.check_callback()


class Denied(ValueError):
    pass


def deny(code):
    raise Denied(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def read_json(path, expected=None):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        deny('UNSAFE_INPUT')
    raw = path.read_bytes()
    if expected is not None and sha(raw) != expected:
        deny('INPUT_HASH_MISMATCH')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                deny('DUPLICATE_INPUT_KEY')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def verify_bundle(path, expected):
    manifest = read_json(path, expected)
    if set(manifest) != {'schema_version', 'source', 'ref', 'commit', 'files', 'runtime_files'} or manifest['schema_version'] != 1:
        deny('BUNDLE_INVALID')
    if not re.fullmatch('[a-f0-9]{40}', manifest['commit']) or not manifest['source'] or not manifest['ref']:
        deny('BUNDLE_ORIGIN_INVALID')
    base = Path(path).resolve().parent
    entry = Path(__file__).resolve()
    if not entry.is_relative_to(base):
        deny('ENTRY_OUTSIDE_BUNDLE')
    relative_entry = entry.relative_to(base).as_posix()
    if relative_entry not in manifest['files']:
        deny('ENTRY_NOT_MANIFESTED')
    for relative, expected_hash in manifest['files'].items():
        target = base / relative
        if '\\' in relative or Path(relative).is_absolute() or any(p in ('', '.', '..') for p in relative.split('/')):
            deny('BUNDLE_PATH_INVALID')
        if target.is_symlink() or not target.is_file() or sha(target.read_bytes()) != expected_hash:
            deny('BUNDLE_CONTENT_CHANGED')
    runtime = manifest['runtime_files']
    if str(Path(sys.executable).resolve()) not in runtime:
        deny('INTERPRETER_NOT_MANIFESTED')
    for filename, expected_hash in runtime.items():
        target = Path(filename)
        if not target.is_absolute() or target.is_symlink() or not target.is_file() or sha(target.read_bytes()) != expected_hash:
            deny('RUNTIME_CONTENT_CHANGED')
    return manifest


def load_runtime(root, bundle):
    if Path(__file__).resolve().is_relative_to(root):
        deny('ENTRY_MUST_REMAIN_EXTERNAL')
    tools = root / '.mxagile/tools'
    core = read_json(root / '.mxagile/state/core-provenance.json')
    if core.get('commit') != OLD_CORE:
        deny('ORIGINAL_CORE_REQUIRED')
    sources = {core.get('source'), core.get('distribution', {}).get('canonical_url')}
    if bundle['source'] not in sources:
        deny('ENTRY_SOURCE_NOT_ADOPTED')
    actual = {p.relative_to(tools).as_posix(): sha(p.read_bytes()) for p in tools.rglob('*.py')}
    for name in ('Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
        target = tools / name
        if target.is_file():
            actual[name] = sha(target.read_bytes())
    if actual != core.get('recovery_tools'):
        deny('OLD_TOOL_MAP_CHANGED')
    for p in tools.rglob('*'):
        if p.is_symlink():
            deny('UNSAFE_INSTALLED_TOOL')
    # Do not read potentially stale bytecode from either the project or site packages.
    sys.pycache_prefix = str(Path(__file__).parent / '.maintainer-unread-bytecode')
    if Path(sys.pycache_prefix).exists():
        deny('BYTECODE_PREFIX_OCCUPIED')
    own_scripts = str(Path(__file__).parent)
    sys.path[:] = [p for p in sys.path if p not in ('', own_scripts, str(root))]
    sys.path[:0] = [str(tools / 'control-plane'), str(tools)]
    modules = {name: importlib.import_module(name) for name in (
        'doctor_repair', 'diagnostic_repair', 'bounded_authorization', 'project_compatibility', 'framework_update_recovery',
        'projection_io', 'run_events')}
    modules['framework_update_recovery'].verify_recovery_tools(root, core)
    verify_loaded_dependencies(root, bundle)
    return modules


def verify_loaded_dependencies(root, bundle):
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if filename and 'site-packages' in str(filename).lower():
            path = Path(filename).resolve()
            if bundle['runtime_files'].get(str(path)) != sha(path.read_bytes()):
                deny('DEPENDENCY_NOT_MANIFESTED')


def actor(bundle):
    pwsh = next((p for p in bundle['runtime_files'] if Path(p).name.lower() == 'pwsh.exe'), None)
    if pwsh is None:
        deny('OPERATOR_RUNTIME_NOT_MANIFESTED')
    result = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command',
        '$i=[System.Security.Principal.WindowsIdentity]::GetCurrent(); @{sid=$i.User.Value;name=$i.Name}|ConvertTo-Json -Compress'],
        capture_output=True, text=True, timeout=15, check=True)
    return json.loads(result.stdout)


def process_rows(root, host_pid, bundle, *, held_handles=None):
    pwsh = next((p for p in bundle['runtime_files'] if Path(p).name.lower() == 'pwsh.exe'), None)
    if pwsh is None:
        deny('PROCESS_RUNTIME_NOT_MANIFESTED')
    escaped = str(root).replace("'", "''").replace('\\', '/')
    entry = str(Path(__file__).resolve()).replace("'", "''").replace('\\', '/')
    script = """$ErrorActionPreference='Stop'; $root='ROOT'.ToLowerInvariant(); $entry='ENTRY'.ToLowerInvariant(); $all=@(Get-CimInstance Win32_Process); $ids=@(HOST);
    do { $before=$ids.Count; $ids=@($ids + @($all | Where-Object {$_.ParentProcessId -in $ids} | ForEach-Object {$_.ProcessId}) | Select-Object -Unique) } while($ids.Count -ne $before);
    $unknown=@($all | Where-Object {$_.Name -match '^python|^py[.]exe$' -and -not $_.CommandLine});
    $rows=@($all | Where-Object {$_.ProcessId -in $ids -or ($_.CommandLine -and ($_.CommandLine.Replace('\\','/').ToLowerInvariant().Contains($root) -or $_.CommandLine.Replace('\\','/').ToLowerInvariant().Contains($entry)) -and ($_.Name -match '^python|^py[.]exe$|^claude|^node'))} | ForEach-Object {@{pid=[int]$_.ProcessId;parent=[int]$_.ParentProcessId;name=$_.Name;image=$_.ExecutablePath;command=$_.CommandLine}});
    @{rows=$rows;unknown=@($unknown | ForEach-Object {$_.ProcessId})}|ConvertTo-Json -Depth 6 -Compress"""
    script = script.replace('HOST', str(host_pid)).replace('ENTRY', entry).replace('ROOT', escaped)
    result = subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, text=True, timeout=15, check=True)
    value = json.loads(result.stdout)
    held = held_handles or {}
    exited = set()
    for pid in value['unknown']:
        handle = held.get(pid)
        if (type(handle) is ProcessHandle and handle.handle and handle.command_observed
                and handle.identity['pid'] == pid and not handle.alive()):
            exited.add(pid)
    unresolved = [pid for pid in value['unknown'] if pid not in exited]
    if unresolved:
        details = [{'pid':pid, 'in_host_scope':any(row['pid'] == pid for row in value['rows']),
                    'held_identity':held[pid].identity if pid in held else None,
                    'positive_kernel_exit':not held[pid].alive() if pid in held else None}
                   for pid in unresolved]
        deny('SCOPED_WRITER_IDENTITY_UNOBSERVABLE:' + json.dumps(
            {'operator_pid':os.getpid(), 'original_host_pid':host_pid, 'unknown':details}, sort_keys=True))
    return [row for row in value['rows'] if row['pid'] != os.getpid() and row['pid'] not in exited]


class ProcessHandle:
    def __init__(self, row):
        if os.name != 'nt':
            deny('POSITIVE_EXIT_PROOF_REQUIRES_WINDOWS')
        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel = k
        self.handle = k.OpenProcess(0x1000 | 0x100000, False, row['pid'])
        if not self.handle:
            deny('WRITER_HANDLE_UNOBSERVABLE')
        times = [wintypes.FILETIME() for _ in range(4)]
        image = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(image))
        if not k.GetProcessTimes(self.handle, *(ctypes.byref(t) for t in times)) or not k.QueryFullProcessImageNameW(self.handle, 0, image, ctypes.byref(size)):
            self.close()
            deny('WRITER_IDENTITY_UNOBSERVABLE')
        birth = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        self.command_observed = bool(row.get('command'))
        self.identity = {'pid': row['pid'], 'parent': row['parent'], 'birth': str(birth),
                         'image': image.value, 'image_sha256': sha(Path(image.value).read_bytes()),
                         'command_sha256': sha((row['command'] or '').encode())}
        if not self.alive():
            self.close()
            deny('WRITER_NOT_OBSERVED_ALIVE')

    @classmethod
    def from_observed(cls, identity):
        handle = cls({'pid':identity['pid'], 'parent':identity['parent'], 'command':None})
        if any(handle.identity[name] != identity[name] for name in ('pid', 'birth', 'image', 'image_sha256')):
            handle.close()
            deny('OBSERVED_WRITER_INSTANCE_CHANGED')
        handle.identity = dict(identity)
        handle.command_observed = identity['command_sha256'] != sha(b'')
        return handle

    def alive(self):
        status = self.kernel.WaitForSingleObject(self.handle, 0)
        if status not in (0, 0x102):
            deny('WRITER_EXIT_UNOBSERVABLE')
        return status == 0x102

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


class MaintenanceWindow:
    """Positive process exit plus an explicitly approved operator-held admission HOLD."""
    def __init__(self, root, host, bundle, *, observed_writers, timeout=120):
        self.root, self.host, self.bundle, self.timeout = root, host, bundle, timeout
        self.expected = {row['pid']: row for row in observed_writers}
        self.handles = {}
        self.closed = False
        self.started_closure = False

    def __enter__(self):
        try:
            for identity in self.expected.values():
                handle = ProcessHandle.from_observed(identity)
                self.handles[identity['pid']] = handle
            self.capture()
            handle = self.handles.get(self.host['pid'])
            if handle is None or handle.identity != self.host:
                deny('ORIGINAL_HOST_NOT_OBSERVED_ALIVE')
            if {pid:h.identity for pid,h in self.handles.items()} != self.expected:
                deny('OBSERVED_WRITER_SET_CHANGED_REINSPECT_REQUIRED')
            self.started_closure = True
            print('OPERATOR_CLOSE_REQUIRED ' + json.dumps([h.identity for h in self.handles.values()]), file=sys.stderr, flush=True)
            deadline = time.monotonic() + self.timeout
            while any(h.alive() for h in self.handles.values()):
                self.capture()
                if time.monotonic() >= deadline:
                    deny('MAINTENANCE_WINDOW_NOT_CLOSED')
                time.sleep(0.1)
            self.closed = True
            self.check()
            return self
        except BaseException:
            self.__exit__()
            raise

    def capture(self):
        for row in process_rows(self.root, self.host['pid'], self.bundle, held_handles=self.handles):
            if row['pid'] not in self.handles:
                if self.started_closure:
                    deny('NEW_WRITER_AFTER_OPERATOR_CLOSURE_STARTED')
                self.handles[row['pid']] = ProcessHandle(row)
            # Held Windows process handles keep the observed process object identifiable through exit.
            # A stale CIM row is not a new writer; new PIDs must acquire their own positive live handle.

    def check(self):
        if not self.closed or any(h.alive() for h in self.handles.values()):
            deny('WRITER_STILL_ACTIVE')
        rows = process_rows(self.root, self.host['pid'], self.bundle, held_handles=self.handles)
        if any(row['pid'] not in self.handles or self.handles[row['pid']].alive() for row in rows):
            deny('NEW_OR_UNKNOWN_WRITER_DURING_HOLD')

    @property
    def proof(self):
        return {'kind': 'POSITIVE_WINDOWS_HANDLE_EXIT', 'writers': [h.identity for h in self.handles.values()],
                'admission': 'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD', 'observed_at': datetime.now(timezone.utc).isoformat()}

    def __exit__(self, *unused):
        for handle in self.handles.values():
            handle.close()


def validate_orphan_evidence(request):
    root = Path(request['root'])
    history = request['original_host_history']
    scope = request['scope_inventory']
    if (not isinstance(history, dict) or set(history) != {'pid', 'host_exit', 'descendant_exit'}
            or type(history['pid']) is not int or history['pid'] <= 0
            or history['host_exit'] != 'UNKNOWN' or history['descendant_exit'] != 'UNKNOWN'):
        deny('ORPHAN_HISTORY_MUST_REMAIN_UNKNOWN')
    if (not isinstance(scope, dict) or set(scope) != {'root', 'original_run_id', 'operator', 'launch_paths', 'process_names'}
            or scope['root'] != request['root'] or scope['original_run_id'] != request['original_run_id']
            or scope['operator'] != request['operator']
            or not isinstance(scope['launch_paths'], list) or not scope['launch_paths']
            or not isinstance(scope['process_names'], list) or not scope['process_names']
            or any(not isinstance(p, str) or not Path(p).is_absolute() or str(Path(p).resolve()) != p
                   for p in scope['launch_paths'])
            or any(not isinstance(n, str) or not re.fullmatch(r'[a-z0-9_.-]+[.]exe', n)
                   for n in scope['process_names'])):
        deny('ORPHAN_CURRENT_SCOPE_REQUIRED')
    evidence = request['orphan_evidence']
    if not isinstance(evidence, dict) or set(evidence) != {'history', 'scope'}:
        deny('ORPHAN_EXTERNAL_EVIDENCE_REQUIRED')
    for name, value in (('history', {'root':request['root'], 'original_run_id':request['original_run_id'], **history}),
                        ('scope', scope)):
        pointer = evidence[name]
        if (not isinstance(pointer, dict) or set(pointer) != {'path','sha256'}
                or not isinstance(pointer['path'], str) or not Path(pointer['path']).is_absolute()
                or Path(pointer['path']).resolve().is_relative_to(root)
                or not isinstance(pointer['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', pointer['sha256'])
                or Path(pointer['path']).resolve() in {Path(p) for p in request['window_capture'].values()}):
            deny('ORPHAN_EXTERNAL_EVIDENCE_REQUIRED')
        if read_json(pointer['path'], pointer['sha256']) != value:
            deny('ORPHAN_EXTERNAL_EVIDENCE_CHANGED')


def orphan_process_rows(request, bundle, *, held_handles=None):
    validate_orphan_evidence(request)
    pwsh = next((p for p in bundle['runtime_files'] if Path(p).name.lower() == 'pwsh.exe'), None)
    if pwsh is None:
        deny('PROCESS_RUNTIME_NOT_MANIFESTED')
    scope = request['scope_inventory']
    literals = [request['root'], str(Path(__file__).resolve()), *scope['launch_paths']]
    needles = ','.join("'" + p.replace("'", "''").replace('\\', '/').lower() + "'" for p in literals)
    names = ','.join("'" + n + "'" for n in scope['process_names'])
    script = """$ErrorActionPreference='Stop'; $needles=@(NEEDLES); $names=@(NAMES);
    $all=@(Get-CimInstance Win32_Process | Where-Object {$_.ProcessId -ne $PID});
    $ids=@($all | Where-Object {$c=$_.CommandLine; $_.Name.ToLowerInvariant() -in $names -or ($c -and @($needles | Where-Object {$c.Replace('\\','/').ToLowerInvariant().Contains($_)}).Count -gt 0)} | ForEach-Object {$_.ProcessId});
    do {$before=$ids.Count; $ids=@($ids + @($all | Where-Object {$_.ParentProcessId -in $ids} | ForEach-Object {$_.ProcessId}) | Select-Object -Unique)} while($before -ne $ids.Count);
    $unknown=@($all | Where-Object {-not $_.CommandLine -and ($_.Name -match '^python|^py[.]exe$' -or $_.Name.ToLowerInvariant() -in $names -or $_.ProcessId -in $ids)} | ForEach-Object {$_.ProcessId});
    @{historical_pid_present=@($all | Where-Object {$_.ProcessId -eq HISTORICAL}).Count -gt 0;
      unknown=$unknown;rows=@($all | Where-Object {$_.ProcessId -in $ids} | ForEach-Object {@{pid=[int]$_.ProcessId;parent=[int]$_.ParentProcessId;name=$_.Name;image=$_.ExecutablePath;command=$_.CommandLine}})} | ConvertTo-Json -Depth 6 -Compress"""
    script = script.replace('NEEDLES', needles).replace('NAMES', names).replace('HISTORICAL', str(request['original_host_history']['pid']))
    value = json.loads(subprocess.run([pwsh, '-NoProfile', '-NonInteractive', '-Command', script],
        capture_output=True, text=True, timeout=15, check=True).stdout)
    if value['historical_pid_present']:
        deny('ORPHAN_HISTORICAL_PID_PRESENT_UNBOUND')
    held = held_handles or {}
    exited = {pid for pid,h in held.items() if type(h) is ProcessHandle and h.handle and h.command_observed and not h.alive()}
    if any(pid not in exited for pid in value['unknown']):
        deny('ORPHAN_CURRENT_WRITER_UNOBSERVABLE')
    return [row for row in value['rows'] if row['pid'] != os.getpid() and row['pid'] not in exited]


class OrphanMaintenanceWindow:
    """Current handle exits; historical host/descendant exit deliberately stays UNKNOWN."""
    def __init__(self, request, bundle, timeout=120):
        self.request, self.bundle, self.timeout = request, bundle, timeout
        self.expected = {row['pid']:row for row in request['observed_writers']}
        self.handles = {}
        self.closed = False

    def __enter__(self):
        try:
            for row in self.expected.values():
                self.handles[row['pid']] = ProcessHandle.from_observed(row)
            rows = orphan_process_rows(self.request, self.bundle, held_handles=self.handles)
            if {row['pid'] for row in rows} != set(self.expected):
                deny('ORPHAN_CURRENT_WRITER_SET_CHANGED')
            for row in rows:
                handle = ProcessHandle(row)
                try:
                    if handle.identity != self.expected[row['pid']]:
                        deny('ORPHAN_CURRENT_WRITER_IDENTITY_CHANGED')
                finally:
                    handle.close()
            if self.handles:
                print('OPERATOR_CLOSE_REQUIRED ' + json.dumps(list(self.expected.values())), file=sys.stderr, flush=True)
            deadline = time.monotonic() + self.timeout
            while any(h.alive() for h in self.handles.values()):
                if any(row['pid'] not in self.handles for row in orphan_process_rows(self.request, self.bundle, held_handles=self.handles)):
                    deny('ORPHAN_NEW_WRITER_DURING_CLOSURE')
                if time.monotonic() >= deadline:
                    deny('ORPHAN_CURRENT_WRITER_STILL_ACTIVE')
                time.sleep(0.1)
            self.closed = True
            self.check()
            return self
        except BaseException:
            self.__exit__()
            raise

    def check(self):
        if not self.closed or any(h.alive() for h in self.handles.values()):
            deny('ORPHAN_CURRENT_WRITER_STILL_ACTIVE')
        if orphan_process_rows(self.request, self.bundle, held_handles=self.handles):
            deny('ORPHAN_NEW_OR_UNKNOWN_WRITER_DURING_HOLD')

    @property
    def proof(self):
        return {'kind':ORPHAN_CLASS, 'writers':list(self.expected.values()),
                'admission':'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD',
                'original_host_history':self.request['original_host_history'],
                'scope_hash':digest(self.request['scope_inventory']),
                'observed_at':datetime.now(timezone.utc).isoformat()}

    def __exit__(self, *unused):
        for handle in self.handles.values():
            handle.close()


def orphan_window_approval(request, window):
    if (not is_orphan(request) or type(window) is not OrphanMaintenanceWindow or not window.closed
            or list(window.expected.values()) != request['observed_writers']
            or set(window.handles) != set(window.expected)
            or any(type(h) is not ProcessHandle or h.identity != window.expected[pid] or h.alive()
                   for pid,h in window.handles.items())):
        deny('VALIDATED_CURRENT_ORPHAN_WINDOW_REQUIRED')
    window.check()
    validate_window_proof(request, window.proof)
    return WindowApproval(request['request_hash'], json.dumps(window.proof, sort_keys=True), window.check, _ORPHAN_WINDOW_SEAL)


def paths(nonce, repair_id, audit_hashes=None, audit_month=None):
    base = f'{STORE}/{nonce}'
    result = {'journal': base + '/journal.json', 'active': '.mxagile/state/runs/doctor-repair/active.json',
              'receipt': '.mxagile/state/runs/doctor-repair/receipt-' + repair_id + '.json',
              'capability': '.mxagile/state/runs/bounded-authorizations/' + repair_id + '.json',
              'original_active': base + '/original-active.json', 'original_receipt': base + '/original-receipt.json',
              'original_capability': base + '/original-capability.json',
              'doctor_lock': '.mxagile/state/runs/doctor-repair/transition.lock',
              'capability_lock': '.mxagile/state/runs/bounded-authorizations/transition.lock'}
    if audit_month is not None:
        result.update(audit=f'.mxagile/state/runs/events-RUN_AUDIT-{audit_month}.jsonl',
                      audit_lock='.mxagile/state/runs/append.lock',
                      audit_stream_lock=f'.mxagile/state/runs/events-RUN_AUDIT-{audit_month}.lock')
        for filename in sorted(audit_hashes or {}):
            result['original_audit:' + filename] = base + '/original-audit/' + filename
    return result


def validate_capture_paths(root, capture):
    if not isinstance(capture, dict) or set(capture) != {'packet_path', 'ack_path'}:
        deny('EXACT_EXTERNAL_CAPTURE_DESTINATIONS_REQUIRED')
    paths = []
    for value in capture.values():
        if not isinstance(value, str):
            deny('EXACT_EXTERNAL_CAPTURE_DESTINATIONS_REQUIRED')
        path = Path(value)
        if (not path.is_absolute() or str(path.resolve()) != value
                or path.resolve().is_relative_to(root) or not path.parent.is_dir()
                or any(parent.is_symlink() or parent.is_junction() for parent in (path, *path.parents))):
            deny('UNSAFE_EXTERNAL_CAPTURE_DESTINATION')
        paths.append(path)
    if paths[0] == paths[1]:
        deny('DISTINCT_CAPTURE_ACK_DESTINATIONS_REQUIRED')


def validate_request(request, bundle):
    fields = {'schema_version', 'nonce', 'root', 'repair_id', 'original_run_id', 'proposal_hash',
              'plan_hash', 'bundle', 'operator', 'write_paths', 'original_hashes', 'host',
              'observed_writers', 'request_hash', 'read_paths', 'audit_hashes', 'audit_month', 'window_capture'}
    orphan = isinstance(request, dict) and is_orphan(request)
    if orphan:
        fields = (fields - {'host'}) | {'evidence_class', 'original_host_history', 'scope_inventory', 'orphan_evidence'}
    if (not isinstance(request, dict) or set(request) != fields
            or request['schema_version'] != (2 if orphan else 1)):
        deny('REQUEST_GRAMMAR_INVALID')
    for name, pattern in (('nonce', r'[a-f0-9]{32}'), ('repair_id', r'REPAIR-[a-f0-9]{32}'),
                          ('original_run_id', r'RUN-[A-Za-z0-9-]{4,80}'),
                          ('proposal_hash', r'[a-f0-9]{64}'), ('plan_hash', r'[a-f0-9]{64}')):
        if not isinstance(request[name], str) or not re.fullmatch(pattern, request[name]):
            deny('REQUEST_BINDING_GRAMMAR_INVALID')
    root = Path(request['root'])
    if not root.is_absolute() or str(root.resolve()) != request['root']:
        deny('EXACT_CANONICAL_ROOT_REQUIRED')
    validate_capture_paths(root, request['window_capture'])
    if (not isinstance(request['audit_hashes'], dict)
            or any(not re.fullmatch(r'events-[A-Z_]+-\d{4}-(?:0[1-9]|1[0-2])[.]jsonl', filename)
                   or not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value)
                   for filename,value in request['audit_hashes'].items())
            or not isinstance(request['audit_month'], str)
            or not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', request['audit_month'])):
        deny('AUDIT_SCOPE_INVALID')
    if request['write_paths'] != paths(request['nonce'], request['repair_id'], request['audit_hashes'], request['audit_month']):
        deny('METADATA_SCOPE_MISMATCH')
    if (set(request['read_paths']) != {'core', 'stage'}
            or request['read_paths']['core'] != '.mxagile/state/core-provenance.json'
            or not re.fullmatch(r'[.]mxagile/state/runs/diagnostic-repair-candidates/'
                + re.escape(request['original_run_id']) + r'/STAGE-[a-f0-9]{32}[.]json', request['read_paths']['stage'])):
        deny('ORIGINAL_READ_SCOPE_INVALID')
    if (set(request['original_hashes']) != {'active', 'receipt', 'capability', 'core', 'stage'}
            or any(not isinstance(h, str) or not re.fullmatch('[a-f0-9]{64}', h)
                   for h in request['original_hashes'].values())):
        deny('ORIGINAL_HASH_GRAMMAR_INVALID')
    if (request['bundle'] != bundle or request['request_hash'] != digest(
            {k:v for k,v in request.items() if k != 'request_hash'})):
        deny('REQUEST_OR_CODE_CHANGED')
    identity_fields = {'pid', 'parent', 'birth', 'image', 'image_sha256', 'command_sha256'}
    if (not isinstance(request['observed_writers'], list) or (not orphan and not request['observed_writers'])
            or any(not isinstance(row, dict) or set(row) != identity_fields
                   or type(row['pid']) is not int or row['pid'] <= 0
                   for row in request['observed_writers'])
            or len({row['pid'] for row in request['observed_writers']}) != len(request['observed_writers'])
            or (not orphan and request['host'] not in request['observed_writers'])):
        deny('COMPLETE_OBSERVED_WRITER_IDENTITIES_REQUIRED')
    if orphan:
        validate_orphan_evidence(request)
        if any(type(row['parent']) is not int or row['parent'] < 0
               or not isinstance(row['birth'], str) or not re.fullmatch(r'[1-9][0-9]*', row['birth'])
               or not isinstance(row['image'], str) or not Path(row['image']).is_absolute()
               or str(Path(row['image']).resolve()) != row['image']
               or any(not isinstance(row[name], str) or not re.fullmatch('[a-f0-9]{64}', row[name])
                      for name in ('image_sha256','command_sha256'))
               for row in request['observed_writers']):
            deny('ORPHAN_CURRENT_WRITER_IDENTITIES_INVALID')
        if any(row['pid'] == request['original_host_history']['pid'] for row in request['observed_writers']):
            deny('ORPHAN_HISTORICAL_HOST_CANNOT_BE_CURRENT_WRITER')
    return root


def audit_snapshot(root, runtime):
    result = {}
    for path in sorted((root / '.mxagile/state/runs').glob('events-*.jsonl')):
        if not re.fullmatch(r'events-[A-Z_]+-\d{4}-(?:0[1-9]|1[0-2])[.]jsonl', path.name):
            deny('UNBOUND_AUDIT_STREAM')
        runtime['doctor_repair'].safe_path(root, path.relative_to(root).as_posix())
        raw = path.read_bytes()
        if raw and not raw.endswith(b'\n'):
            deny('ORIGINAL_AUDIT_PARTIAL_TAIL')
        for line in raw.splitlines():
            event = json.loads(line)
            if runtime['run_events'].validate_event(event):
                deny('ORIGINAL_AUDIT_INVALID')
        result[path.name] = sha(raw)
    return result


def assert_read_bindings(root, request, runtime):
    for name,relative in request['read_paths'].items():
        target = runtime['doctor_repair'].safe_path(root, relative)
        read_json(target, request['original_hashes'][name])
    core = read_json(root / request['read_paths']['core'])
    if core.get('commit') != OLD_CORE:
        deny('ORIGINAL_CORE_REQUIRED')
    runtime['framework_update_recovery'].verify_recovery_tools(root, core)


def original_capability(root, request, record, runtime, *, cap=None):
    cap = runtime['bounded_authorization'].load(root, request['repair_id']) if cap is None else cap
    if (cap['state'] != 'PROPOSED' or cap.get('lease_id') or cap.get('authorization_lease')
            or cap['proposal_hash'] != record['capability_hash']
            or cap['binding'] != record['proposal']['state_binding']
            or cap['proposal'].get('doctor_proposal_hash') != request['proposal_hash']
            or [entry.get('state') for entry in cap.get('audit', [])] != ['PROPOSED']):
        deny('CAPABILITY_NOT_ORIGINAL_NO_LEASE')
    return cap


def existing_retirement(root, request):
    for path in (root / STORE).glob('*/journal.json'):
        if path.parent.name != request['nonce']:
            journal = read_json(path)
            if journal.get('request', {}).get('repair_id') == request['repair_id']:
                deny('EXISTING_RETIREMENT_EXACT_RESUME_REQUIRED')


def current_state(root, request, runtime, *, original=None):
    repair, auth, diag = (runtime[n] for n in ('doctor_repair', 'bounded_authorization', 'diagnostic_repair'))
    record = read_json(root / paths(request['nonce'], request['repair_id'])['active']) if original is None else original
    proposal = record['proposal']
    if (proposal.get('repair_id') != request['repair_id'] or proposal.get('run_id') != request['original_run_id']
            or proposal.get('proposal_hash') != request['proposal_hash'] or proposal.get('plan_hash') != request['plan_hash']
            or proposal.get('repair_operation') != 'DIAGNOSTIC_CANDIDATE_REPAIR'
            or proposal['proposal_hash'] != repair.sha(json.dumps({k:v for k,v in proposal.items() if k != 'proposal_hash'}, sort_keys=True).encode())
            or repair.identity(root) != proposal['identity']
            or repair.now() < repair.parse_time(proposal['expires_at'])):
        deny('ORIGINAL_BINDING_OR_EXPIRY_MISMATCH')
    if (record['state'] != 'REPAIR_PROPOSED' or record['authorization_open'] is not False
            or record['audit_status'] != 'RECORDED' or record.get('authorizing_actor') or record.get('repair_result')
            or [t['state'] for t in record['transitions']] != ['REPAIR_PROPOSED']):
        deny('NOT_INTERRUPTED_NO_LEASE_PROPOSED')
    directory, files = diag.candidate_inventory(proposal['candidate_dir'])
    if not directory.is_relative_to(root / diag.STAGING_ROOT):
        deny('ORIGINAL_STAGING_REQUIRED')
    stage = read_json(str(directory) + '.json')
    if (repair.now() < repair.parse_time(stage['expiry'])
            or stage['record_hash'] != repair.sha(json.dumps({k:v for k,v in stage.items() if k != 'record_hash'}, sort_keys=True).encode())
            or stage['run_id'] != request['original_run_id'] or stage['identity'] != proposal['identity']
            or repair.technical_run(root, stage['session_id']) != request['original_run_id']):
        deny('ORIGINAL_STAGING_BINDING_MISMATCH')
    plan = {k:v for k,v in proposal.items() if k not in {'repair_id','run_id','expiry','expires_at','authority','proposal_hash'}}
    if stage['plan'] != plan or diag.build_plan(root, directory, files) != plan:
        deny('ORIGINAL_SOURCE_CONTRACT_CANDIDATE_PREIMAGE_CHANGED')
    pointer = root / auth.ACTIVE
    if pointer.exists():
        active = auth.load(root, read_json(pointer)['proposal_id'])
        if active['state'] in auth.LIVE:
            deny('ACTIVE_AUTHORIZATION_OR_WRITER')
    verify_loaded_dependencies(root, request['bundle'])
    return record


def inspect(root, repair_id, run_id, proposal_hash, plan_hash, host_pid, bundle, *, packet_path, ack_path):
    capture = {'packet_path':str(packet_path), 'ack_path':str(ack_path)}
    validate_capture_paths(root, capture)
    runtime = load_runtime(root, bundle)
    nonce = uuid.uuid4().hex
    audit_hashes = audit_snapshot(root, runtime)
    month = datetime.now(timezone.utc).strftime('%Y-%m')
    pathmap = paths(nonce, repair_id, audit_hashes, month)
    original = read_json(runtime['doctor_repair'].safe_path(root, pathmap['active']))
    stage_path = Path(original['proposal']['candidate_dir'] + '.json').relative_to(root).as_posix()
    request = {'schema_version':1, 'nonce':nonce, 'root':str(root), 'repair_id':repair_id,
               'original_run_id':run_id, 'proposal_hash':proposal_hash, 'plan_hash':plan_hash, 'bundle':bundle,
               'operator':actor(bundle), 'write_paths':pathmap, 'audit_hashes':audit_hashes, 'audit_month':month,
               'window_capture':capture,
               'read_paths':{'core':'.mxagile/state/core-provenance.json', 'stage':stage_path}}
    existing_retirement(root, request)
    record = current_state(root, request, runtime)
    original_capability(root, request, record, runtime)
    request['original_hashes'] = {name:sha(runtime['doctor_repair'].safe_path(root, relative).read_bytes())
        for name,relative in {**request['read_paths'], **{name:pathmap[name] for name in ('active','receipt','capability')}}.items()}
    if read_json(root / pathmap['receipt']) != record:
        deny('ORIGINAL_RECEIPT_MISMATCH')
    rows = process_rows(root, host_pid, bundle)
    if not any(row['pid'] == host_pid for row in rows):
        deny('HOST_NOT_OBSERVED_ALIVE')
    with contextlib.ExitStack() as stack:
        handles = []
        for row in rows:
            handle = ProcessHandle(row)
            stack.callback(handle.close)
            handles.append(handle)
        request['host'] = next(h.identity for h in handles if h.identity['pid'] == host_pid)
        request['observed_writers'] = [h.identity for h in handles]
    request['request_hash'] = digest(request)
    validate_request(request, bundle)
    return request


def orphan_inspect(root, repair_id, run_id, proposal_hash, plan_hash, bundle, *,
                   history_path, history_hash, scope_path, scope_hash, packet_path, ack_path):
    history = read_json(history_path, history_hash)
    scope = read_json(scope_path, scope_hash)
    if (not isinstance(history, dict)
            or set(history) != {'root','original_run_id','pid','host_exit','descendant_exit'}
            or history['root'] != str(root) or history['original_run_id'] != run_id):
        deny('ORPHAN_ORIGINAL_HISTORY_BINDING_MISMATCH')
    capture = {'packet_path':str(packet_path), 'ack_path':str(ack_path)}
    validate_capture_paths(root, capture)
    runtime = load_runtime(root, bundle)
    nonce = uuid.uuid4().hex
    audit_hashes = audit_snapshot(root, runtime)
    month = datetime.now(timezone.utc).strftime('%Y-%m')
    pathmap = paths(nonce, repair_id, audit_hashes, month)
    original = read_json(runtime['doctor_repair'].safe_path(root, pathmap['active']))
    stage_path = Path(original['proposal']['candidate_dir'] + '.json').relative_to(root).as_posix()
    request = {'schema_version':2, 'evidence_class':ORPHAN_CLASS, 'nonce':nonce, 'root':str(root),
               'repair_id':repair_id, 'original_run_id':run_id, 'proposal_hash':proposal_hash, 'plan_hash':plan_hash,
               'bundle':bundle, 'operator':actor(bundle), 'write_paths':pathmap, 'audit_hashes':audit_hashes,
               'audit_month':month, 'window_capture':capture,
               'read_paths':{'core':'.mxagile/state/core-provenance.json', 'stage':stage_path},
               'original_host_history':{k:history[k] for k in ('pid','host_exit','descendant_exit')},
               'scope_inventory':scope,
               'orphan_evidence':{'history':{'path':str(Path(history_path).resolve()),'sha256':history_hash},
                                  'scope':{'path':str(Path(scope_path).resolve()),'sha256':scope_hash}}}
    validate_orphan_evidence(request)
    existing_retirement(root, request)
    record = current_state(root, request, runtime)
    original_capability(root, request, record, runtime)
    request['original_hashes'] = {name:sha(runtime['doctor_repair'].safe_path(root, relative).read_bytes())
        for name,relative in {**request['read_paths'], **{name:pathmap[name] for name in ('active','receipt','capability')}}.items()}
    if read_json(root / pathmap['receipt']) != record:
        deny('ORIGINAL_RECEIPT_MISMATCH')
    with contextlib.ExitStack() as stack:
        handles = []
        for row in orphan_process_rows(request, bundle):
            handle = ProcessHandle(row)
            stack.callback(handle.close)
            handles.append(handle)
        request['observed_writers'] = [h.identity for h in handles]
    request['request_hash'] = digest(request)
    validate_request(request, bundle)
    return request


def approve(request, approval_path, approval_hash, confirmed, human_reference, bundle):
    validate_capture_paths(Path(request['root']), request['window_capture'])
    approval = read_json(approval_path, approval_hash)
    if (set(approval) != {'schema_version','decision','human_reference','request_hash','nonce','operator','bundle_hash','expires_at','caller_decision_evidence','no_new_writers_hold','action','journal_sha256','original_window_evidence','window_capture'}
            or approval['schema_version'] != 1 or approval['decision'] is not True or confirmed is not True
            or not re.fullmatch(r'USER-[A-Za-z0-9-]{4,120}', human_reference or '')
            or approval['human_reference'] != human_reference or approval['request_hash'] != request['request_hash']
            or approval['nonce'] != request['nonce'] or approval['operator'] != actor(bundle)
            or approval['operator'] != request['operator'] or approval['bundle_hash'] != digest(bundle)
            or approval['window_capture'] != request['window_capture']
            or approval['no_new_writers_hold'] is not True
            or approval['action'] not in {operation_action(request), operation_action(request, True)}
            or (approval['action'] == operation_action(request) and (approval['journal_sha256'] is not None or approval['original_window_evidence'] is not None))
            or (approval['action'] == operation_action(request, True) and (not isinstance(approval['journal_sha256'], str)
                or not re.fullmatch('[a-f0-9]{64}', approval['journal_sha256'])))):
        deny('ACTUAL_OPERATOR_APPROVAL_REQUIRED')
    evidence = approval['caller_decision_evidence']
    if (not isinstance(evidence, dict) or set(evidence) != {'reference','path','sha256'}
            or evidence['reference'] != human_reference):
        deny('CALLER_DECISION_EVIDENCE_REQUIRED')
    root = Path(request['root'])
    if Path(approval_path).resolve().is_relative_to(root) or Path(evidence['path']).resolve().is_relative_to(root):
        deny('CALLER_EVIDENCE_MUST_BE_EXTERNAL')
    if any(Path(path).resolve() in {Path(approval_path).resolve(), Path(evidence['path']).resolve()}
           for path in request['window_capture'].values()):
        deny('CAPTURE_DESTINATION_ALIASES_CALLER_EVIDENCE')
    decision = read_json(evidence['path'], evidence['sha256'])
    if (set(decision) != {'reference', 'decision', 'request_hash', 'operator', 'root', 'nonce',
                         'original_run_id', 'observed_writers_hash', 'no_new_writers_hold', 'caller_reference',
                         'action', 'journal_sha256', 'original_window_evidence', 'window_capture'}
            or decision['window_capture'] != request['window_capture']
            or not isinstance(decision['caller_reference'], str) or not decision['caller_reference']
            or decision.get('reference') != human_reference or decision.get('decision') is not True
            or decision.get('request_hash') != request['request_hash'] or decision.get('operator') != request['operator']
            or decision['root'] != request['root'] or decision['nonce'] != request['nonce']
            or decision['original_run_id'] != request['original_run_id']
            or decision['observed_writers_hash'] != digest(request['observed_writers'])
            or decision['no_new_writers_hold'] is not True or decision['action'] != approval['action']
            or decision['journal_sha256'] != approval['journal_sha256']
            or decision['original_window_evidence'] != approval['original_window_evidence']):
        deny('CALLER_DECISION_EVIDENCE_MISMATCH')
    expiry = datetime.fromisoformat(approval['expires_at'])
    if expiry.tzinfo is None or datetime.now(timezone.utc) >= expiry:
        deny('OPERATOR_APPROVAL_EXPIRED')
    packet = None
    if approval['action'] == operation_action(request, True):
        witness = approval['original_window_evidence']
        if (not isinstance(witness, dict) or set(witness) != {'path','sha256'}
                or witness['path'] != request['window_capture']['packet_path']
                or Path(witness['path']).resolve().is_relative_to(root)):
            deny('INDEPENDENT_ORIGINAL_WINDOW_EVIDENCE_REQUIRED')
        packet = read_json(witness['path'], witness['sha256'])
        validate_window_packet(request, packet)
    fields = {'kind':'EXPLICIT_HUMAN_OPERATOR', **request['operator'], 'human_reference':human_reference,
              'approval_sha256':approval_hash, 'caller_decision_evidence_sha256':evidence['sha256'],
              'action':approval['action'], 'expires_at':approval['expires_at'], 'journal_sha256':approval['journal_sha256'],
              'original_window_json':json.dumps(packet, sort_keys=True),
              'approval_path':str(Path(approval_path).resolve()), 'caller_decision_evidence':evidence,
              'caller_reference':decision['caller_reference'], 'window_capture':request['window_capture'],
              'original_window_evidence':approval['original_window_evidence']}
    return OperatorApproval(tuple(fields.items()), request['request_hash'], _APPROVAL_SEAL)


def refresh_operator(request, operator):
    if (type(operator) is not OperatorApproval or operator.seal is not _APPROVAL_SEAL
            or operator.request_hash != request['request_hash']):
        deny('VALIDATED_OPERATOR_APPROVAL_REQUIRED')
    fields = dict(operator.actor_fields)
    fresh = approve(request, fields['approval_path'], fields['approval_sha256'], True,
                    fields['human_reference'], request['bundle'])
    if fresh != operator:
        deny('CALLER_APPROVAL_CHANGED_DURING_CAPTURE')
    return fields


def capture_ack_value(request, packet, fields, packet_hash):
    return {'schema_version':1, 'action':'retire-window-capture', 'request_hash':request['request_hash'],
            'root':request['root'], 'nonce':request['nonce'], 'original_run_id':request['original_run_id'],
            'bundle_hash':digest(request['bundle']), 'operator':request['operator'],
            'human_reference':fields['human_reference'], 'caller_reference':fields['caller_reference'],
            'caller_decision_evidence':fields['caller_decision_evidence'],
            'window_capture':request['window_capture'], 'capture_challenge':packet['capture_challenge'],
            'packet_sha256':packet_hash, 'expires_at':fields['expires_at']}


def persist_window_capture(request, packet, operator):
    """Trusted EXTERNAL caller API, never invoked by the retiring helper itself.

    The caller must receive the packet from its independently verified child's pipe;
    this API does not authenticate arbitrary packet provenance or mint human consent.
    Return the descriptor to that child's stdin only after both exclusive writes/fsyncs.
    """
    validate_request(request, request['bundle'])
    fields = refresh_operator(request, operator)
    if fields['action'] != operation_action(request):
        deny('OPERATOR_APPROVAL_ACTION_MISMATCH')
    validate_window_packet(request, packet)
    if packet['caller_reference'] != fields['caller_reference']:
        deny('CALLER_CAPTURE_REFERENCE_MISMATCH')
    capture = request['window_capture']
    if any(Path(path).exists() for path in capture.values()):
        deny('CAPTURE_DESTINATION_ALREADY_EXISTS')
    raw = json.dumps(packet, sort_keys=True, separators=(',', ':')).encode()
    ack = capture_ack_value(request, packet, fields, sha(raw))
    def persist(path, content):
        # Exclusive immutable destinations; failed/partial capture never yields an ACK.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    persist(capture['packet_path'], raw)
    refresh_operator(request, operator)
    ack_raw = json.dumps(ack, sort_keys=True, separators=(',', ':')).encode()
    persist(capture['ack_path'], ack_raw)
    if read_json(capture['packet_path'], sha(raw)) != packet or read_json(capture['ack_path'], sha(ack_raw)) != ack:
        deny('DURABLE_CAPTURE_CHANGED')
    return {'action':'retire-window-capture', 'ack_path':capture['ack_path'], 'ack_sha256':sha(ack_raw)}


def read_capture_ack(boundary):
    replies = queue.Queue(maxsize=1)
    def receive():
        try:
            replies.put(sys.stdin.readline(65537))
        except (OSError, ValueError) as exc:
            replies.put(exc)
    threading.Thread(target=receive, daemon=True).start()
    deadline = time.monotonic() + 120
    while True:
        boundary()
        if time.monotonic() >= deadline:
            deny('EXTERNAL_CAPTURE_ACK_TIMEOUT')
        try:
            response = replies.get(timeout=0.1)
            break
        except queue.Empty:
            pass
    if not isinstance(response, str) or not response or len(response) > 65536:
        deny('EXTERNAL_CAPTURE_ACK_REQUIRED')
    return json.loads(response)


def verify_capture_evidence(request, packet, fields, descriptor):
    read_json(fields['approval_path'], fields['approval_sha256'])
    caller = fields['caller_decision_evidence']
    read_json(caller['path'], caller['sha256'])
    capture = request['window_capture']
    validate_capture_paths(Path(request['root']), capture)
    if (not isinstance(descriptor, dict) or set(descriptor) != {'action','ack_path','ack_sha256'}
            or descriptor['action'] != 'retire-window-capture' or descriptor['ack_path'] != capture['ack_path']
            or not isinstance(descriptor['ack_sha256'], str)
            or not re.fullmatch('[a-f0-9]{64}', descriptor['ack_sha256'])):
        deny('SCOPE_BOUND_CALLER_ACK_REQUIRED')
    ack = read_json(capture['ack_path'], descriptor['ack_sha256'])
    if not isinstance(ack, dict) or not isinstance(ack.get('packet_sha256'), str):
        deny('CALLER_CAPTURE_ACK_INVALID')
    captured = read_json(capture['packet_path'], ack['packet_sha256'])
    if captured != packet or ack != capture_ack_value(request, packet, fields, ack['packet_sha256']):
        deny('CALLER_CAPTURE_ACK_SCOPE_OR_PACKET_MISMATCH')
    return {'packet_path':capture['packet_path'], 'packet_sha256':ack['packet_sha256'],
            'ack_path':capture['ack_path'], 'ack_sha256':descriptor['ack_sha256']}


def capture_before_prepare(request, operator, window, boundary, callback):
    fields = refresh_operator(request, operator)
    if any(Path(path).exists() for path in request['window_capture'].values()):
        deny('CAPTURE_DESTINATION_ALREADY_EXISTS')
    packet = {'root':request['root'], 'nonce':request['nonce'], 'request_hash':request['request_hash'],
              'original_run_id':request['original_run_id'], 'bundle_hash':digest(request['bundle']),
              'window':window.proof, 'caller_reference':fields['caller_reference'], 'capture_challenge':uuid.uuid4().hex}
    validate_window_packet(request, packet)
    print('MAINTENANCE_WINDOW_PROOF ' + json.dumps(packet, sort_keys=True), file=sys.stderr, flush=True)
    descriptor = callback(packet) if callback is not None else read_capture_ack(boundary)
    boundary()
    fields = refresh_operator(request, operator)
    return packet, verify_capture_evidence(request, packet, fields, descriptor)


def validate_window_packet(request, packet):
    if (not isinstance(packet, dict) or set(packet) != {'root','nonce','request_hash','original_run_id','bundle_hash','window','caller_reference','capture_challenge'}
            or packet['root'] != request['root'] or packet['nonce'] != request['nonce']
            or packet['request_hash'] != request['request_hash'] or packet['original_run_id'] != request['original_run_id']
            or packet['bundle_hash'] != digest(request['bundle']) or not packet['caller_reference']
            or not isinstance(packet['capture_challenge'], str)
            or not re.fullmatch('[a-f0-9]{32}', packet['capture_challenge'])):
        deny('ORIGINAL_WINDOW_WITNESS_SCOPE_MISMATCH')
    validate_window_proof(request, packet['window'])


def validate_window_proof(request, proof):
    if is_orphan(request):
        if (not isinstance(proof, dict)
                or set(proof) != {'kind','writers','admission','observed_at','original_host_history','scope_hash'}
                or proof['kind'] != ORPHAN_CLASS or proof['writers'] != request['observed_writers']
                or proof['original_host_history'] != request['original_host_history']
                or proof['scope_hash'] != digest(request['scope_inventory'])
                or proof['admission'] != 'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD'):
            deny('ORPHAN_CURRENT_WINDOW_EVIDENCE_REQUIRED')
        validate_orphan_evidence(request)
        observed = datetime.fromisoformat(proof['observed_at'])
        if observed.tzinfo is None or observed > datetime.now(timezone.utc):
            deny('ORIGINAL_WINDOW_OBSERVATION_INVALID')
        return
    if (not isinstance(proof, dict) or set(proof) != {'kind','writers','admission','observed_at'}
            or proof['kind'] != 'POSITIVE_WINDOWS_HANDLE_EXIT'
            or proof['writers'] != request['observed_writers']
            or proof['admission'] != 'EXPLICIT_OPERATOR_NO_NEW_WRITER_HOLD'):
        deny('ORIGINAL_POSITIVE_KERNEL_EXIT_PROOF_REQUIRED')
    observed = datetime.fromisoformat(proof['observed_at'])
    if observed.tzinfo is None or observed > datetime.now(timezone.utc):
        deny('ORIGINAL_WINDOW_OBSERVATION_INVALID')


def native_window_approval(request, window):
    if (type(window) is not MaintenanceWindow or not window.closed
            or any(type(handle) is not ProcessHandle or handle.alive() for handle in window.handles.values())
            or [handle.identity for handle in window.handles.values()] != request['observed_writers']):
        deny('LIVE_NATIVE_WINDOW_PROOF_REQUIRED')
    window.check()
    proof = window.proof
    validate_window_proof(request, proof)
    return WindowApproval(request['request_hash'], json.dumps(proof, sort_keys=True), window.check, _WINDOW_SEAL)


def resume_window_approval(request, operator, journal, bundle):
    if (type(operator) is not OperatorApproval or operator.seal is not _APPROVAL_SEAL
            or operator.request_hash != request['request_hash']):
        deny('VALIDATED_OPERATOR_APPROVAL_REQUIRED')
    fields = dict(operator.actor_fields)
    if fields['action'] != operation_action(request, True):
        deny('OPERATOR_APPROVAL_ACTION_MISMATCH')
    packet = json.loads(fields['original_window_json'])
    validate_window_packet(request, packet)
    if packet['window'] != journal['window'] or journal['request'] != request:
        deny('INDEPENDENT_WINDOW_WITNESS_MISMATCH')
    verify_journal_capture(request, journal, fields)
    def check():
        rows = orphan_process_rows(request, bundle) if is_orphan(request) else process_rows(Path(request['root']), request['host']['pid'], bundle)
        if rows:
            deny('NEW_OR_UNKNOWN_WRITER_DURING_RESUME_HOLD')
    check()
    seal = _ORPHAN_WINDOW_SEAL if is_orphan(request) else _WINDOW_SEAL
    return WindowApproval(request['request_hash'], json.dumps(packet['window'], sort_keys=True), check, seal)


def encoded_store(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def immutable(path, raw, replace):
    if path.exists():
        if path.read_bytes() != raw:
            deny('IMMUTABLE_ORIGINAL_CONFLICT')
        return
    replace(path, raw)


def transaction_values(root, request, original, cap, operator, stamp, audit_originals, runtime):
    terminal = copy.deepcopy(original)
    terminal.update(state='REPAIR_FAILED', authorization_open=False, repair_result='FAILED', project_state='DOCTOR_BLOCKED',
                    audit_status='RECORDED', updated_at=stamp, failure_code='REPAIR_OPERATOR_INTERRUPTED_RETIREMENT',
                    maintainer_retirement={'nonce':request['nonce'], 'request_hash':request['request_hash'], 'operator':operator,
                        'original_receipt_path':request['write_paths']['original_receipt'],
                        'original_receipt_sha256':request['original_hashes']['receipt'],
                        'staging_request_hash':read_json(root / request['read_paths']['stage'])['request_hash']})
    if is_orphan(request):
        terminal['failure_code'] = 'REPAIR_LEGACY_ORPHAN_RETIRED'
        terminal['maintainer_retirement'].update(evidence_class=ORPHAN_CLASS,
                                               original_host_history=request['original_host_history'])
    terminal['transitions'].append({'state':'REPAIR_FAILED','at':stamp})
    revoked = copy.deepcopy(cap)
    revoked['state'] = 'STALE'
    revoked['audit'].append({'at':stamp, 'state':'STALE', 'actor':operator,
                            'result':{'retirement':'NONPASS_RETIRED','request_hash':request['request_hash'],'nonce':request['nonce']}})
    sequence = 0
    for raw in audit_originals.values():
        for line in raw.splitlines():
            event = json.loads(line)
            if event['run_id'] == request['original_run_id']:
                sequence = max(sequence, event['sequence'])
    events = runtime['run_events']
    event = {'schema_version':events.SCHEMA_VERSION, 'event_id':'EVT-' + request['nonce'],
             'event_type':'recovery_required', 'event_class':'RUN_AUDIT', 'occurred_at':stamp, 'sequence':sequence+1,
             'run_id':request['original_run_id'], 'parent_run_id':None, 'project_identity':events.project_identity(root),
             'mission_id':original['proposal']['binding']['mission_id'], 'wave_id':original['proposal']['binding']['wave_id'],
             'actor':'human_operator:' + operator['sid'], 'capability':None, 'host':'mxagile', 'correlation':{},
             'payload':{'repair_id':request['repair_id'], 'proposal_hash':request['proposal_hash'], 'state':'REPAIR_FAILED',
                        'repair_result':'FAILED','retirement_request_hash':request['request_hash'],
                        'human_reference':operator['human_reference'],'retirement':'NONPASS_RETIRED'}}
    if is_orphan(request):
        event['payload'].update(evidence_class=ORPHAN_CLASS, original_host_history=request['original_host_history'])
        revoked['audit'][-1]['result'].update(evidence_class=ORPHAN_CLASS,
                                            original_host_history=request['original_host_history'])
    if events.validate_event(event):
        deny('RETIREMENT_EVENT_INVALID')
    return revoked, terminal, event


def audit_bytes(event):
    return (json.dumps(event, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode()


def check_intermediates(root, request, original, cap, revoked, terminal, event, audit_originals, phase, runtime):
    allowed = {'PREPARED','CAPABILITY_REVOKED','AUDIT_RECORDED','ACTIVE_TERMINAL','RECEIPT_TERMINAL','COMMITTED'}
    if phase not in allowed:
        deny('RECOVERY_PHASE_INVALID')
    classifications = {}
    for name,expected in (('capability',revoked),('active',terminal),('receipt',terminal)):
        path = runtime['doctor_repair'].safe_path(root, request['write_paths'][name])
        read_json(path)
        raw = path.read_bytes()
        if sha(raw) == request['original_hashes'][name]:
            classifications[name] = 'ORIGINAL'
        elif raw == encoded_store(expected):
            classifications[name] = 'TERMINAL'
        else:
            deny('INCOMPATIBLE_' + name.upper() + '_INTERMEDIATE')
    if (classifications['capability'] == 'ORIGINAL' and
            (classifications['active'] != 'ORIGINAL' or classifications['receipt'] != 'ORIGINAL')):
        deny('DOCTOR_AHEAD_OF_CAPABILITY')
    if classifications['receipt'] == 'TERMINAL' and classifications['active'] != 'TERMINAL':
        deny('RECEIPT_AHEAD_OF_ACTIVE')
    target = Path(request['write_paths']['audit']).name
    present = audit_snapshot(root, runtime)
    if set(present) - set(audit_originals) - {target}:
        deny('AUDIT_STREAM_SET_CHANGED')
    recorded = False
    for filename in set(audit_originals) | {target}:
        path = runtime['doctor_repair'].safe_path(root, '.mxagile/state/runs/' + filename)
        raw = path.read_bytes() if path.exists() else b''
        before = audit_originals.get(filename, b'')
        if raw == before:
            continue
        if filename == target and raw == before + audit_bytes(event):
            recorded = True
        else:
            deny('ORIGINAL_AUDIT_OR_FOREIGN_APPEND_CHANGED')
    if classifications['active'] == 'TERMINAL' and not recorded:
        deny('DOCTOR_WITHOUT_RETIREMENT_AUDIT')
    requirements = {'CAPABILITY_REVOKED':('capability',), 'AUDIT_RECORDED':('capability',),
                    'ACTIVE_TERMINAL':('capability','active'), 'RECEIPT_TERMINAL':('capability','active','receipt'),
                    'COMMITTED':('capability','active','receipt')}
    if any(classifications[name] != 'TERMINAL' for name in requirements.get(phase, ())):
        deny('RECOVERY_PHASE_STATE_REGRESSION')
    if phase in {'AUDIT_RECORDED','ACTIVE_TERMINAL','RECEIPT_TERMINAL','COMMITTED'} and not recorded:
        deny('RECOVERY_PHASE_AUDIT_MISSING')
    runtime['bounded_authorization'].load(root, request['repair_id'])
    return classifications, recorded


def orphan_outcome(request):
    return {'evidence_class':ORPHAN_CLASS, 'original_host_history':request['original_host_history']} if is_orphan(request) else {}


def retirement_status(root, request):
    journal_path = root / request['write_paths']['journal']
    if not journal_path.exists():
        return {'phase':'NOT_STARTED','request_hash':request['request_hash'],'PRODUCT_HOLD':True, **orphan_outcome(request)}
    journal = read_json(journal_path)
    if journal.get('request') != request or journal.get('request_hash') != request['request_hash']:
        deny('RECOVERY_OPERATION_MISMATCH')
    if journal.get('phase') not in {'PREPARED','CAPABILITY_REVOKED','AUDIT_RECORDED','ACTIVE_TERMINAL','RECEIPT_TERMINAL','COMMITTED'}:
        deny('RECOVERY_PHASE_INVALID')
    if journal['phase'] == 'COMMITTED':
        for name,field in (('receipt','expected_terminal'),('capability','expected_capability')):
            if (root / request['write_paths'][name]).read_bytes() != encoded_store(journal[field]):
                deny('COMMITTED_RECEIPT_OR_CAPABILITY_CHANGED')
    return {'phase':journal['phase'],'request_hash':request['request_hash'],
            'retirement_result':'NONPASS_RETIRED' if journal['phase'] == 'COMMITTED' else 'HOLD_INCOMPLETE',
            'repair_result':'FAILED' if journal['phase'] == 'COMMITTED' else None,'historical_only':True,'PRODUCT_HOLD':True,
            **orphan_outcome(request)}


def verify_journal_capture(request, journal, fields):
    evidence = journal['window_capture_evidence']
    witness = fields['original_window_evidence']
    if (witness != {'path':evidence['packet_path'], 'sha256':evidence['packet_sha256']}
            or fields['caller_reference'] != journal['operator']['caller_reference']):
        deny('INDEPENDENT_WINDOW_WITNESS_MISMATCH')
    packet = read_json(evidence['packet_path'], evidence['packet_sha256'])
    validate_window_packet(request, packet)
    if packet != json.loads(fields['original_window_json']) or packet['window'] != journal['window']:
        deny('INDEPENDENT_WINDOW_WITNESS_MISMATCH')
    actual = verify_capture_evidence(request, packet, journal['operator'],
        {'action':'retire-window-capture', 'ack_path':evidence['ack_path'], 'ack_sha256':evidence['ack_sha256']})
    if actual != evidence:
        deny('ORIGINAL_CAPTURE_ACK_CHANGED')


def retire(request, runtime, operator, window, *, resume=False, capture_callback=None):
    root = validate_request(request, request['bundle'])
    if (type(operator) is not OperatorApproval or operator.seal is not _APPROVAL_SEAL
            or operator.request_hash != request['request_hash']):
        deny('VALIDATED_OPERATOR_APPROVAL_REQUIRED')
    expected_seal = _ORPHAN_WINDOW_SEAL if is_orphan(request) else _WINDOW_SEAL
    if (type(window) is not WindowApproval or window.seal is not expected_seal
            or window.request_hash != request['request_hash']):
        deny('VALIDATED_NATIVE_OR_WITNESSED_WINDOW_REQUIRED')
    validated_operator = operator
    operator = dict(operator.actor_fields)
    if operator['action'] != operation_action(request, resume):
        deny('OPERATOR_APPROVAL_ACTION_MISMATCH')
    repair, auth, io = runtime['doctor_repair'], runtime['bounded_authorization'], runtime['projection_io']
    pathmap = request['write_paths']
    journal_path = repair.safe_path(root, pathmap['journal'])
    capture_check = None
    def boundary():
        window.check()
        if datetime.now(timezone.utc) >= datetime.fromisoformat(operator['expires_at']):
            deny('OPERATOR_APPROVAL_EXPIRED')
        if resume:
            read_json(operator['approval_path'], operator['approval_sha256'])
            caller = operator['caller_decision_evidence']
            read_json(caller['path'], caller['sha256'])
        if capture_check is not None:
            capture_check()
    with repair._lock(root), auth.locked(root):
        boundary()
        assert_read_bindings(root, request, runtime)
        if journal_path.exists():
            journal = read_json(journal_path)
            if journal.get('request_hash') != request['request_hash'] or journal.get('request') != request:
                deny('RECOVERY_OPERATION_MISMATCH')
            if journal.get('phase') == 'COMMITTED':
                deny('ALREADY_RETIRED_USE_READ_ONLY_STATUS')
            if not resume:
                deny('EXACT_OPERATION_RESUME_REQUIRED')
            if sha(journal_path.read_bytes()) != operator['journal_sha256']:
                deny('APPROVED_RECOVERY_JOURNAL_CHANGED')
            packet = json.loads(operator['original_window_json'])
            validate_window_packet(request, packet)
            if packet['window'] != journal['window']:
                deny('INDEPENDENT_WINDOW_WITNESS_MISMATCH')
            refresh_operator(request, validated_operator)
            verify_journal_capture(request, journal, operator)
            capture_check = lambda: verify_journal_capture(request, journal, operator)
        else:
            if resume:
                deny('RESUME_NOT_AVAILABLE')
            existing_retirement(root, request)
            original = current_state(root, request, runtime)
            cap = original_capability(root, request, original, runtime)
            for name in ('active','receipt','capability'):
                if sha(repair.safe_path(root, pathmap[name]).read_bytes()) != request['original_hashes'][name]:
                    deny('ORIGINAL_RECEIPT_OR_CAPABILITY_CHANGED')
            if read_json(root / pathmap['receipt']) != original:
                deny('ORIGINAL_RECEIPT_MISMATCH')
            if audit_snapshot(root, runtime) != request['audit_hashes']:
                deny('ORIGINAL_AUDIT_CHANGED')
            originals = {filename:(root / '.mxagile/state/runs' / filename).read_bytes() for filename in request['audit_hashes']}
            packet, captured = capture_before_prepare(request, validated_operator, window, boundary, capture_callback)
            capture_check = lambda: verify_capture_evidence(request, packet, operator,
                {'action':'retire-window-capture', 'ack_path':captured['ack_path'], 'ack_sha256':captured['ack_sha256']})
            boundary()
            refresh_operator(request, validated_operator)
            assert_read_bindings(root, request, runtime)
            original = current_state(root, request, runtime)
            cap = original_capability(root, request, original, runtime)
            for name in ('active','receipt','capability'):
                read_json(repair.safe_path(root, pathmap[name]), request['original_hashes'][name])
            if read_json(root / pathmap['receipt']) != original or audit_snapshot(root, runtime) != request['audit_hashes']:
                deny('ORIGINAL_RECEIPT_OR_AUDIT_CHANGED_AFTER_CAPTURE')
            proof = packet['window']
            stamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
            if datetime.fromisoformat(stamp).strftime('%Y-%m') != request['audit_month']:
                deny('APPROVED_AUDIT_MONTH_CHANGED_REINSPECT_REQUIRED')
            revoked, terminal, event = transaction_values(root, request, original, cap, operator, stamp, originals, runtime)
            journal = {'schema_version':1, 'request':request, 'request_hash':request['request_hash'], 'phase':'PREPARED',
                       'operator':operator, 'window':proof, 'window_capture_evidence':captured,
                       'prepared_at':stamp, 'approval_history':[operator],
                       'expected_capability':revoked, 'expected_terminal':terminal, 'expected_event':event}
            boundary()
            if captured != verify_capture_evidence(request, packet, operator,
                    {'action':'retire-window-capture', 'ack_path':captured['ack_path'], 'ack_sha256':captured['ack_sha256']}):
                deny('ORIGINAL_CAPTURE_ACK_CHANGED')
            repair._save(root, pathmap['journal'], journal)
        validate_window_proof(request, journal['window'])
        for name in ('active','receipt','capability'):
            archive = repair.safe_path(root, pathmap['original_' + name])
            source = archive if archive.exists() else repair.safe_path(root, pathmap[name])
            raw = source.read_bytes()
            if sha(raw) != request['original_hashes'][name]:
                deny('ORIGINAL_ARCHIVE_CHANGED')
            boundary()
            immutable(archive, raw, io.atomic_replace)
        originals = {}
        for filename,expected_hash in request['audit_hashes'].items():
            archive = repair.safe_path(root, pathmap['original_audit:' + filename])
            source = archive if archive.exists() else repair.safe_path(root, '.mxagile/state/runs/' + filename)
            raw = source.read_bytes()
            if sha(raw) != expected_hash:
                deny('ORIGINAL_AUDIT_ARCHIVE_CHANGED')
            boundary()
            immutable(archive, raw, io.atomic_replace)
            originals[filename] = raw
        original = read_json(root / pathmap['original_active'])
        cap = read_json(root / pathmap['original_capability'])
        current_state(root, request, runtime, original=original)
        original_capability(root, request, original, runtime, cap=cap)
        revoked, terminal, event = transaction_values(root, request, original, cap, journal['operator'],
                                                     journal['prepared_at'], originals, runtime)
        if (revoked != journal['expected_capability'] or terminal != journal['expected_terminal'] or event != journal['expected_event']):
            deny('RECOVERY_JOURNAL_EXPECTED_STATE_CHANGED')
        boundary()
        classifications, recorded = check_intermediates(root, request, original, cap, revoked, terminal, event, originals, journal['phase'], runtime)
        if resume and operator not in journal['approval_history']:
            journal['approval_history'].append(operator)
            repair._save(root, pathmap['journal'], journal)
        def checkpoint(phase):
            boundary()
            check_intermediates(root, request, original, cap, revoked, terminal, event, originals, phase, runtime)
            order = ['PREPARED','CAPABILITY_REVOKED','AUDIT_RECORDED','ACTIVE_TERMINAL','RECEIPT_TERMINAL','COMMITTED']
            if order.index(phase) > order.index(journal['phase']):
                journal['phase'] = phase
                repair._save(root, pathmap['journal'], journal)
        if classifications['capability'] == 'ORIGINAL':
            boundary()
            repair._save(root, pathmap['capability'], revoked)
        checkpoint('CAPABILITY_REVOKED')
        if not recorded:
            boundary()
            events = runtime['run_events']
            with events._FileLock(repair.safe_path(root, pathmap['audit_lock'])), events._FileLock(repair.safe_path(root, pathmap['audit_stream_lock'])):
                boundary()
                check_intermediates(root, request, original, cap, revoked, terminal, event, originals, 'CAPABILITY_REVOKED', runtime)
                audit_path = repair.safe_path(root, pathmap['audit'])
                old_bytes = originals.get(audit_path.name, b'')
                encoded = old_bytes + audit_bytes(event)
                if len(encoded) > events.MAX_STREAM_BYTES:
                    deny('RETIREMENT_AUDIT_STREAM_LIMIT')
                total = sum(path.stat().st_size for path in (root / '.mxagile/state/runs').glob('events-*.jsonl'))
                if total + len(audit_bytes(event)) > events.MAX_EVENT_STORE_BYTES:
                    deny('RETIREMENT_AUDIT_STORE_LIMIT')
                io.atomic_replace(audit_path, encoded)
        checkpoint('AUDIT_RECORDED')
        if classifications['active'] == 'ORIGINAL':
            boundary()
            repair._save(root, pathmap['active'], terminal)
        checkpoint('ACTIVE_TERMINAL')
        if classifications['receipt'] == 'ORIGINAL':
            boundary()
            repair._save(root, pathmap['receipt'], terminal)
        checkpoint('RECEIPT_TERMINAL')
        boundary()
        current_state(root, request, runtime, original=original)
        assert_read_bindings(root, request, runtime)
        check_intermediates(root, request, original, cap, revoked, terminal, event, originals, 'COMMITTED', runtime)
        journal.update(phase='COMMITTED', committed_at=datetime.now(timezone.utc).isoformat(), result='NONPASS_RETIRED')
        repair._save(root, pathmap['journal'], journal)
        return {'state':'COMMITTED','repair_result':'FAILED','retirement_result':'NONPASS_RETIRED',
                'request_hash':request['request_hash'],'original_run_id':request['original_run_id'],'PRODUCT_HOLD':True,
                **orphan_outcome(request)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('action', choices=('inspect','retire','status','orphan-inspect','orphan-retire','orphan-status'))
    p.add_argument('--bundle-manifest', type=Path, required=True)
    p.add_argument('--bundle-sha256', required=True)
    p.add_argument('--project-root', type=Path)
    p.add_argument('--repair-id')
    p.add_argument('--original-run-id')
    p.add_argument('--proposal-hash')
    p.add_argument('--plan-hash')
    p.add_argument('--host-pid', type=int)
    p.add_argument('--history-file', type=Path)
    p.add_argument('--history-sha256')
    p.add_argument('--scope-file', type=Path)
    p.add_argument('--scope-sha256')
    p.add_argument('--window-packet-file', type=Path)
    p.add_argument('--window-ack-file', type=Path)
    p.add_argument('--request-file', type=Path)
    p.add_argument('--request-sha256')
    p.add_argument('--approval-file', type=Path)
    p.add_argument('--approval-sha256')
    p.add_argument('--human-confirmed', action='store_true')
    p.add_argument('--human-reference')
    p.add_argument('--resume', action='store_true')
    args = p.parse_args(argv)
    try:
        bundle = verify_bundle(args.bundle_manifest, args.bundle_sha256)
        orphan_args = (args.history_file,args.history_sha256,args.scope_file,args.scope_sha256)
        if args.action in ('inspect','orphan-inspect'):
            common = (args.project_root,args.repair_id,args.original_run_id,args.proposal_hash,args.plan_hash,args.window_packet_file,args.window_ack_file)
            selectors = orphan_args if args.action == 'orphan-inspect' else (args.host_pid,)
            forbidden = (args.host_pid,) if args.action == 'orphan-inspect' else orphan_args
            if not all((*common,*selectors)) or any((*forbidden,args.request_file,args.request_sha256,args.approval_file,args.approval_sha256,args.human_confirmed,args.human_reference,args.resume)):
                deny('INSPECT_GRAMMAR_INVALID')
            if args.action == 'orphan-inspect':
                result = orphan_inspect(args.project_root.resolve(), args.repair_id, args.original_run_id, args.proposal_hash, args.plan_hash, bundle,
                    history_path=args.history_file, history_hash=args.history_sha256,
                    scope_path=args.scope_file, scope_hash=args.scope_sha256,
                    packet_path=args.window_packet_file, ack_path=args.window_ack_file)
            else:
                result = inspect(args.project_root.resolve(), args.repair_id, args.original_run_id, args.proposal_hash, args.plan_hash, args.host_pid, bundle,
                                 packet_path=args.window_packet_file, ack_path=args.window_ack_file)
        else:
            if not args.request_file or not args.request_sha256:
                deny('EXACT_REQUEST_REQUIRED')
            request = read_json(args.request_file, args.request_sha256)
            root = validate_request(request, bundle)
            if is_orphan(request) != args.action.startswith('orphan-'):
                deny('REQUEST_EVIDENCE_CLASS_ACTION_MISMATCH')
            if any((args.project_root, args.repair_id, args.original_run_id, args.proposal_hash, args.plan_hash, args.host_pid,
                    args.window_packet_file, args.window_ack_file, *orphan_args)):
                deny('REQUEST_ACTION_GRAMMAR_INVALID')
            if args.action in ('status','orphan-status'):
                if any((args.approval_file,args.approval_sha256,args.human_confirmed,args.human_reference,args.resume)):
                    deny('STATUS_IS_READ_ONLY')
                result = retirement_status(root, request)
            else:
                if not args.approval_file or not args.approval_sha256:
                    deny('CALLER_APPROVAL_REQUIRED')
                operator = approve(request, args.approval_file, args.approval_sha256, args.human_confirmed, args.human_reference, bundle)
                runtime = load_runtime(root, bundle)
                if args.resume:
                    # A new current approval must explicitly authorize the same operation's HOLD and resume.
                    journal = read_json(root / request['write_paths']['journal'])
                    if journal['request_hash'] != request['request_hash']:
                        deny('RECOVERY_OPERATION_MISMATCH')
                    window = resume_window_approval(request, operator, journal, bundle)
                    result = retire(request, runtime, operator, window, resume=True)
                else:
                    if any(Path(path).exists() for path in request['window_capture'].values()):
                        deny('CAPTURE_DESTINATION_ALREADY_EXISTS')
                    if is_orphan(request):
                        with OrphanMaintenanceWindow(request, bundle) as window:
                            result = retire(request, runtime, operator, orphan_window_approval(request, window))
                    else:
                        with MaintenanceWindow(root, request['host'], bundle, observed_writers=request['observed_writers']) as window:
                            result = retire(request, runtime, operator, native_window_approval(request, window))
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({'error':str(exc), 'PRODUCT_HOLD':True, 'next_action':'STOP; verify exact source/approval/writer proof or scope-identical recovery status'}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
