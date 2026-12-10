"""Exclusive native Copilot extension stdio -> existing Python commit boundary.

No role/event input is accepted from a shell worker. The entry point authenticates
its native pipe endpoints before reading RPC. MAIN commits its exact declared scope;
an independently trusted scope issuer takes precedence. This transport never grants push.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
from ctypes import wintypes
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'control-plane' if (HERE / 'control-plane').is_dir()
                       else HERE.parent / 'experiments' / 'control-plane'))
from execution_identity import ExecutionIdentity, critical_denial, identity_request, resolve_identity, summary

TOOL = 'mxagile_native_commit'
ARGUMENTS = {'action', 'proposal_id', 'run_id'}
PREPARE_ARGUMENTS = {'action', 'paths', 'message', 'run_id'}
MAX_CALL_AGE = 60
MAX_RPC_FRAME_SIZE = 512_000_000


def commit_preflight(root, proposal_id, run_id, *, evidence, payload):
    import bounded_authorization as authorization
    import head_transition
    actor = head_transition._commit_actor(root, run_id, evidence, payload)
    record = authorization.load(root, proposal_id)
    if record['proposal']['run_id'] != run_id:
        raise ValueError('COMMIT_RUN_MISMATCH')
    validator = lambda proposal: head_transition._validate_commit_proposal(root, proposal)
    authorization.validate(root, record, validator)
    if record['state'] != 'AUTHORIZED':
        raise ValueError('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
    _scope_owner(record, actor)
    head_transition._commit_gates(root, run_id, proposal_id)
    return {'decision': 'allow', 'reason': 'BOUND_MAIN_COMMIT_PREFLIGHT', 'proposal_id': proposal_id}


def _scope_owner(record, actor):
    grants = [entry.get('actor', {}) for entry in record.get('audit', []) if entry.get('state') == 'AUTHORIZED']
    approved = grants[0].get('execution_identity', {}) if len(grants) == 1 else {}
    current = summary(actor)
    if any(approved.get(key) != current.get(key) for key in ('runtime_id', 'session_id')):
        raise ValueError('MAIN_COMMIT_HOST_SCOPE_MISMATCH')


class NativeHost:
    def __init__(self, root, session_id, rpc, *, evidence=None):
        self.root = Path(root).resolve()
        self.session_id = session_id
        self.rpc = rpc
        import enforcement
        self.evidence = evidence or enforcement.HostBoundaryEvidence()

    def payload(self, call):
        return {'session_id': self.session_id, 'tool_use_id': call['toolCallId'],
                'tool_name': call['toolName'], 'tool_input': copy.deepcopy(call['arguments']),
                'cwd': str(self.root)}

    def attestor(self, native_call):
        # Capture only the callback selected by the native RPC dispatcher, never an
        # enclosing call ID or event selected in model-supplied tool arguments.
        call = copy.deepcopy(native_call)
        expected = identity_request(self.root, call['arguments'].get('run_id', ''), self.payload(call))
        binding = None

        def attest(request):
            nonlocal binding
            if expected is None or request != expected:
                return None
            events = self.rpc.request('session.getMessages', {'sessionId': self.session_id})['events']
            starts = [event for event in events if event.get('type') == 'session.start']
            if len(starts) != 1 or starts[0]['data'].get('sessionId') != self.session_id:
                return None
            context = starts[0]['data'].get('context')
            if not isinstance(context, dict) or any(
                    not isinstance(context.get(key), str) or not context[key]
                    or not Path(context[key]).is_absolute() for key in ('cwd', 'gitRoot')):
                return None
            if any(Path(context[key]).resolve() != self.root for key in ('cwd', 'gitRoot')):
                return None
            matching = [event for event in events if event.get('data', {}).get('toolCallId') == call['toolCallId']]
            active = [event for event in matching if event.get('type') == 'tool.execution_start']
            if len(active) != 1 or any(event.get('type') == 'tool.execution_complete' for event in matching):
                return None
            event = active[0]
            data = event['data']
            if data.get('toolName') != call['toolName'] or data.get('arguments') != call['arguments']:
                return None
            timestamp = datetime.fromisoformat(event['timestamp'].replace('Z', '+00:00'))
            age = (datetime.now(timezone.utc) - timestamp).total_seconds()
            if not 0 <= age <= MAX_CALL_AGE:
                return None
            current = (starts[0], event)
            if binding is None:
                binding = copy.deepcopy(current)
            elif current != binding:
                return None
            child = (event.get('agentId'), data.get('ownerNativeSessionId'), data.get('parentToolCallId'))
            if any(value is not None for value in child):
                if not all(isinstance(value, str) and value for value in child):
                    return None
                return ExecutionIdentity(request, 'SUBAGENT', self.rpc.runtime_id, call['toolCallId'],
                                         self.session_id, child[2])
            return ExecutionIdentity(request, 'MAIN', self.rpc.runtime_id, call['toolCallId'])
        return attest

    def approve_declared_main_commit(self, proposal, actor):
        import bounded_authorization as authorization
        import head_transition
        denial = critical_denial('COMMIT', actor)
        if denial:
            raise ValueError(denial)
        if (proposal.get('operation_type') != 'MAIN_COMMIT'
                or actor.request.project_root != str(self.root)
                or actor.request.run_id != proposal.get('run_id')):
            raise ValueError('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
        record = authorization.load(self.root, proposal['proposal_id'])
        proposal_hash = authorization.digest(proposal)
        if record['proposal'] != proposal or record['proposal_hash'] != proposal_hash:
            raise ValueError('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
        authorization.validate(self.root, record,
            lambda value: head_transition._validate_commit_proposal(self.root, value))
        return authorization.MainCommitApproval(proposal['proposal_id'], proposal_hash,
            'NATIVE_MAIN_DECLARED_SCOPE:' + actor.request.tool_use_id, actor)

    def scoped_approver(self, native_call=None):
        provider = self.evidence.authorize_main_commit or self.approve_declared_main_commit
        call = copy.deepcopy(native_call)
        def approve(proposal, actor):
            import bounded_authorization as authorization
            denial = critical_denial('COMMIT', actor)
            if denial:
                raise ValueError(denial)
            attest = self.attestor(call) if call is not None else None
            if call is not None and (native_call != call or resolve_identity(actor.request, attest) != actor):
                raise ValueError('EXECUTION_IDENTITY_NOT_ATTESTED')
            proposal_hash = authorization.digest(proposal)
            candidate = copy.deepcopy(proposal)
            result = provider(candidate, actor)
            if (type(result) is not authorization.MainCommitApproval or result.execution_identity != actor
                    or result.proposal_id != proposal.get('proposal_id') or result.proposal_hash != proposal_hash
                    or authorization.digest(candidate) != proposal_hash
                    or authorization.digest(proposal) != proposal_hash):
                raise ValueError('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
            if call is not None and (native_call != call or resolve_identity(actor.request, attest) != actor):
                raise ValueError('EXECUTION_IDENTITY_NOT_ATTESTED')
            return result
        return approve

    def handle(self, call):
        actor = None
        try:
            arguments = call['arguments']
            if (call['toolName'] != TOOL or not isinstance(arguments, dict)
                    or arguments.get('action') not in {'prepare', 'authorize', 'preflight', 'execute'}
                    or set(arguments) != (PREPARE_ARGUMENTS if arguments['action'] == 'prepare' else ARGUMENTS)):
                raise ValueError('NATIVE_CALL_CONTRACT_INVALID')
            payload = self.payload(call)
            evidence = replace(self.evidence, attest_execution_identity=self.attestor(call),
                               authorize_main_commit=self.scoped_approver(call))
            actor = resolve_identity(identity_request(self.root, arguments['run_id'], payload),
                                     evidence.attest_execution_identity)
            denial = critical_denial('COMMIT', actor)
            if denial:
                raise ValueError(denial)
            if arguments['action'] == 'prepare':
                import head_transition
                record = head_transition.prepare_commit(self.root, arguments['paths'], arguments['message'], arguments['run_id'])
                return {'decision': 'allow', 'proposal_id': record['proposal']['proposal_id'],
                        'proposal_hash': record['proposal_hash'], 'state': record['state'],
                        'execution_identity': summary(actor)}
            if arguments['action'] == 'authorize':
                import bounded_authorization as authorization
                import head_transition
                record = authorization.load(self.root, arguments['proposal_id'])
                if record['proposal']['run_id'] != arguments['run_id'] or not evidence.authorize_main_commit:
                    raise ValueError('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
                approval = evidence.authorize_main_commit(copy.deepcopy(record['proposal']), actor)
                record = authorization.grant_main_commit(self.root, arguments['proposal_id'], approval,
                    lambda proposal: head_transition._validate_commit_proposal(self.root, proposal))
                return {'decision': 'allow', 'state': record['state'], 'execution_identity': summary(actor)}
            if arguments['action'] == 'preflight':
                result = commit_preflight(self.root, arguments['proposal_id'], arguments['run_id'],
                                          evidence=evidence, payload=payload)
                return {**result, 'execution_identity': summary(actor)}
            import head_transition
            import bounded_authorization as authorization
            record = authorization.load(self.root, arguments['proposal_id'])
            if record['state'] == 'AUTHORIZED':
                _scope_owner(record, actor)
            result = head_transition.execute(self.root, ['commit', arguments['proposal_id']], arguments['run_id'],
                                             evidence=evidence, payload=payload)
            return {'decision': 'allow', 'result': result, 'execution_identity': summary(actor)}
        except Exception as exc:
            return {'decision': 'deny', 'reason': str(exc) or type(exc).__name__,
                    'execution_identity': summary(actor)}


def _process_arguments(process):
    class UnicodeString(ctypes.Structure):
        _fields_ = [('length', wintypes.USHORT), ('maximum', wintypes.USHORT), ('buffer', ctypes.c_void_p)]
    query = ctypes.WinDLL('ntdll').NtQueryInformationProcess
    query.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    query.restype = wintypes.LONG
    size = wintypes.ULONG()
    query(process, 60, None, 0, ctypes.byref(size))
    if not 0 < size.value <= 131072:
        raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
    buffer = ctypes.create_string_buffer(size.value)
    if query(process, 60, buffer, size.value, ctypes.byref(size)) != 0:
        raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
    value = UnicodeString.from_buffer(buffer)
    start = ctypes.addressof(buffer)
    if not start <= value.buffer <= start + len(buffer) - value.length:
        raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
    command = ctypes.wstring_at(value.buffer, value.length // 2)
    shell = ctypes.WinDLL('shell32')
    parse = shell.CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    arguments = parse(command, ctypes.byref(count))
    if not arguments:
        raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
    try:
        return [arguments[index] for index in range(count.value)]
    finally:
        free = ctypes.WinDLL('kernel32').LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(arguments)


def _native_cli_mode(arguments):
    # The same signed executable runs SDK JavaScript workers. Inspect the OS
    # launch mode before trusting its pipe; this is not execution-role evidence.
    for argument in arguments[1:]:
        if argument in {'-p', '--prompt'} or argument.startswith('--prompt='):
            break
        lower = argument.lower()
        if (lower in {'node', '--run-as-node', '--eval', '-e', '--preload', '--require', '-r', '--bun'}
                or lower.startswith(('--eval=', '--preload=', '--require='))
                or lower.endswith(('.js', '.mjs', '.cjs'))
                or Path(lower).name == 'copilot.exe'):
            return False
    return True


class NativePipe:
    """Windows OS endpoints plus existing vendor signature; neither determines role."""
    def __init__(self):
        if sys.platform != 'win32':
            raise ValueError('NATIVE_PIPE_PRODUCER_UNVERIFIED')
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel = kernel
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetFileType.argtypes = [wintypes.HANDLE]
        kernel.GetFileType.restype = wintypes.DWORD
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
        peers = set()
        for selector in (-10, -11):
            handle = kernel.GetStdHandle(selector & 0xffffffff)
            kind = kernel.GetFileType(handle)
            if kind != 3:
                raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: std={selector},type={kind},error={ctypes.get_last_error()}')
            for name in ('GetNamedPipeServerProcessId', 'GetNamedPipeClientProcessId'):
                function = getattr(kernel, name)
                function.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
                function.restype = wintypes.BOOL
                pid = wintypes.ULONG()
                if not function(handle, ctypes.byref(pid)) or not pid.value:
                    raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: std={selector},api={name},pid={pid.value},error={ctypes.get_last_error()}')
                peers.add(pid.value)
            if not kernel.SetHandleInformation(handle, 1, 0):
                raise ValueError('NATIVE_PIPE_INHERITANCE_UNAVAILABLE')
        if len(peers) != 1 or os.getpid() in peers:
            raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: endpoint_pids={sorted(peers)},worker={os.getpid()}')
        self.pid = peers.pop()
        self.process = kernel.OpenProcess(0x1000, False, self.pid)
        if not self.process:
            raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: OpenProcess={ctypes.get_last_error()}')
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not kernel.QueryFullProcessImageNameW(self.process, 0, buffer, ctypes.byref(size)):
                raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: QueryImage={ctypes.get_last_error()}')
            self.image = Path(buffer.value)
            if self.image.name.lower() != 'copilot.exe':
                raise ValueError(f'NATIVE_PIPE_PRODUCER_UNVERIFIED: image={self.image}')
            self.arguments = _process_arguments(self.process)
            if not _native_cli_mode(self.arguments):
                raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
            kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            kernel.GetProcessTimes.restype = wintypes.BOOL
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(self.process, *(ctypes.byref(value) for value in times)):
                raise ValueError('NATIVE_HOST_MODE_UNVERIFIED')
            creation = times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
            self.runtime_id = f'COPILOT-{self.pid}-{creation}'
            literal = str(self.image).replace("'", "''")
            kernel.GetSystemDirectoryW.argtypes = [wintypes.LPWSTR, wintypes.UINT]
            kernel.GetSystemDirectoryW.restype = wintypes.UINT
            system = ctypes.create_unicode_buffer(32768)
            length = kernel.GetSystemDirectoryW(system, len(system))
            if not 0 < length < len(system):
                raise ValueError('NATIVE_SIGNATURE_VERIFIER_UNAVAILABLE')
            powershell = Path(system.value) / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
            command = ("$ErrorActionPreference='Stop'; "
                       "Import-Module \"$PSHOME\\Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1\"; "
                       "Import-Module \"$PSHOME\\Modules\\Microsoft.PowerShell.Utility\\Microsoft.PowerShell.Utility.psd1\"; "
                       f"$s=Get-AuthenticodeSignature -LiteralPath '{literal}'; "
                       "@{status=[int]$s.Status;subject=$s.SignerCertificate.Subject}|ConvertTo-Json -Compress")
            result = subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', command],
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=20, close_fds=True)
            signature = json.loads(result.stdout)
            if signature != {'status': 0, 'subject': 'CN="GitHub, Inc.", O="GitHub, Inc.", L=San Francisco, S=California, C=US'}:
                raise ValueError('NATIVE_PIPE_PRODUCER_UNVERIFIED: signature=' + json.dumps(signature, ensure_ascii=True)
                                 + ';signature_error=' + (result.stderr or '').strip())
            self.check()
            self._private_stdio()
        except Exception:
            self.close()
            raise

    def _private_stdio(self):
        import msvcrt
        self.original_input, self.original_output = sys.stdin, sys.stdout
        self.read_stream, self.write_stream = sys.stdin.buffer, sys.stdout.buffer
        self.null_input = open(os.devnull, 'r')
        self.kernel.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
        self.kernel.SetStdHandle.restype = wintypes.BOOL
        for selector, stream in ((-10, self.null_input), (-11, sys.stderr)):
            if not self.kernel.SetStdHandle(selector & 0xffffffff, msvcrt.get_osfhandle(stream.fileno())):
                raise ValueError('NATIVE_PRIVATE_STDIO_UNAVAILABLE')
        # Canonical subprocesses/Core diagnostics must not inherit or write RPC.
        sys.stdin, sys.stdout = self.null_input, sys.stderr

    def check(self):
        code = wintypes.DWORD()
        if not self.kernel.GetExitCodeProcess(self.process, ctypes.byref(code)) or code.value != 259:
            raise ConnectionError('NATIVE_HOST_DISCONNECTED')

    def close(self):
        if self.process:
            self.kernel.CloseHandle(self.process)
            self.process = None


class NativeRpc:
    def __init__(self, boundary):
        self.boundary = boundary
        self.runtime_id = boundary.runtime_id
        self.pending = {}
        self.events = queue.Queue()
        self.lock = threading.Lock()
        self.serial = 0
        self.closed = threading.Event()
        self.failure = None
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _write(self, message):
        self.boundary.check()
        body = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
        with self.lock:
            self.boundary.write_stream.write(f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii') + body)
            self.boundary.write_stream.flush()

    def request(self, method, params, *, timeout=20):
        if self.closed.is_set():
            raise self.failure or ConnectionError('NATIVE_HOST_DISCONNECTED')
        self.serial += 1
        request_id = self.serial
        response = queue.Queue()
        self.pending[request_id] = response
        try:
            self._write({'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params})
            message = response.get(timeout=timeout)
            if isinstance(message, Exception):
                raise message
            if 'error' in message:
                raise ValueError('NATIVE_RPC_ERROR: ' + str(message['error']))
            return message['result']
        finally:
            self.pending.pop(request_id, None)

    def _read(self):
        try:
            stream = self.boundary.read_stream
            while True:
                headers = {}
                while (line := stream.readline()) not in (b'\r\n', b'\n'):
                    if not line:
                        raise EOFError('NATIVE_HOST_DISCONNECTED')
                    key, value = line.decode('ascii').strip().split(':', 1)
                    headers[key.lower()] = value.strip()
                try:
                    length = int(headers['content-length'])
                except ValueError as exc:
                    raise ValueError(f"NATIVE_RPC_FRAME_INVALID length={headers['content-length']!r}") from exc
                if length <= 0:
                    raise ValueError(f'NATIVE_RPC_FRAME_INVALID length={length}')
                if length > MAX_RPC_FRAME_SIZE:
                    remaining = length
                    while remaining:
                        chunk = stream.read(min(remaining, 65_536))
                        if not chunk:
                            raise EOFError('NATIVE_HOST_DISCONNECTED')
                        remaining -= len(chunk)
                    print(f'NATIVE_RPC_FRAME_SKIPPED length={length}', file=sys.stderr, flush=True)
                    continue
                body = bytearray()
                while len(body) < length:
                    chunk = stream.read(length - len(body))
                    if not chunk:
                        raise EOFError('NATIVE_HOST_DISCONNECTED')
                    body.extend(chunk)
                message = json.loads(body.decode('utf-8'), parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
                self.boundary.check()
                if message.get('method') == 'session.event' and 'id' not in message:
                    self.events.put(message['params'])
                elif 'method' in message and 'id' in message:
                    self._write({'jsonrpc': '2.0', 'id': message['id'],
                                 'error': {'code': -32601, 'message': 'Unsupported native adapter request'}})
                elif message.get('id') in self.pending:
                    self.pending[message['id']].put(message)
        except Exception as exc:
            self.failure = exc
            self.closed.set()
            for pending in list(self.pending.values()):
                pending.put(exc)
            self.events.put(None)

    def serve(self, root, session_id, *, evidence=None):
        protocol = self.request('connect', {'supportedTaskKinds': ['client']})
        if protocol.get('protocolVersion') != 3:
            raise ValueError('NATIVE_RPC_PROTOCOL_UNSUPPORTED')
        self.request('session.resume', {'sessionId': session_id, 'disableResume': True,
            'requestPermission': False, 'includeSubAgentStreamingEvents': True,
            'tools': [{'name': TOOL, 'description': 'Existing scoped Main commit preflight/execution; no scope or push grant.',
                       'hasHandler': True, 'parameters': {'type': 'object', 'oneOf': [
                           {'type': 'object', 'additionalProperties': False, 'required': sorted(PREPARE_ARGUMENTS),
                            'properties': {'action': {'const': 'prepare'}, 'paths': {'type': 'array', 'items': {'type': 'string'}},
                                           'message': {'type': 'string'}, 'run_id': {'type': 'string'}}},
                           {'type': 'object', 'additionalProperties': False, 'required': sorted(ARGUMENTS),
                            'properties': {'action': {'enum': ['authorize', 'preflight', 'execute']},
                                           'proposal_id': {'type': 'string'}, 'run_id': {'type': 'string'}}}]}}]})
        host = NativeHost(root, session_id, self, evidence=evidence)
        while (notification := self.events.get()) is not None:
            event = notification.get('event', {})
            if notification.get('sessionId') != session_id or event.get('type') != 'external_tool.requested':
                continue
            call = event['data']
            if call.get('toolName') != TOOL:
                continue
            result = host.handle(call)
            self.request('session.tools.handlePendingToolCall',
                         {'sessionId': session_id, 'requestId': call['requestId'],
                          'result': json.dumps(result, ensure_ascii=True, allow_nan=False)})
        raise self.failure or ConnectionError('NATIVE_HOST_DISCONNECTED')


def main(*, evidence=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--project-root', type=Path, required=True)
    args = parser.parse_args()
    boundary = None
    try:
        boundary = NativePipe()
        # SESSION_ID selects the native bootstrap's session; it is never role proof.
        session_id = os.environ.get('SESSION_ID', '')
        if not session_id:
            raise ValueError('NATIVE_SESSION_UNAVAILABLE')
        NativeRpc(boundary).serve(args.project_root.resolve(), session_id, evidence=evidence)
    except Exception as exc:
        print(str(exc) or type(exc).__name__, file=sys.stderr)
        return 2
    finally:
        if boundary:
            boundary.close()


if __name__ == '__main__':
    raise SystemExit(main())
