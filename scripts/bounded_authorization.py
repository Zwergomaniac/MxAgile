"""Worktree-local, one-shot capabilities. JSON/tool arguments never attest human consent."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

from projection_io import atomic_replace, safe_path
from run_events import _FileLock

STORE = '.mxagile/state/runs/bounded-authorizations'
ACTIVE = STORE + '/active.json'
_RUNTIME_STORE = ContextVar('runtime_repair_authorization_store', default=None)


@contextmanager
def runtime_store(root):
    root = Path(root).resolve()
    if any(name in os.environ for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE',
                                           'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES')):
        fail('AUTHORIZATION_REPOSITORY_UNAVAILABLE')
    if Path(git(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != root:
        fail('AUTHORIZATION_REPOSITORY_UNAVAILABLE')
    directory = Path(git(root, 'rev-parse', '--absolute-git-dir').decode().strip())
    safe_path(Path(directory.anchor), directory.relative_to(directory.anchor).as_posix())
    safe_path(directory, 'mxagile-runtime-recovery')
    token = _RUNTIME_STORE.set((str(root), directory / 'mxagile-runtime-recovery'))
    try:
        yield
    finally:
        _RUNTIME_STORE.reset(token)


def _storage_root(root):
    selected = _RUNTIME_STORE.get()
    if selected is None:
        return root
    if selected[0] != str(Path(root).resolve()):
        fail('AUTHORIZATION_REPOSITORY_UNAVAILABLE')
    return selected[1]


LIVE = {'HUMAN_AUTHORIZATION_PENDING', 'AUTHORIZED', 'EXECUTING', 'INCOMPLETE'}
REQUIRED = {'proposal_id', 'operation_type', 'repository', 'worktree', 'branch', 'HEAD',
            'context_epoch', 'allowed_paths', 'expected_path_hashes', 'desired_staged_set',
            'forbidden_paths', 'command_class', 'commit_message', 'authority', 'guard_blocker',
            'validation_results', 'postconditions', 'expiry', 'one_shot'}


class AuthorizationError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def fail(code):
    raise AuthorizationError(code)


def digest(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def now():
    return datetime.now(timezone.utc)


def expiry():
    return (now() + timedelta(minutes=15)).isoformat()


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                            env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}, timeout=30)
    if result.returncode:
        fail('AUTHORIZATION_REPOSITORY_UNAVAILABLE')
    return result.stdout


def file_hash(root, relative):
    path = safe_path(root, relative)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_nlink != 1:
        fail('AUTHORIZATION_PATH_UNSAFE')
    return digest(path.read_bytes())


def snapshot(root, paths):
    root = Path(root).resolve()
    queries = (('rev-parse', '--absolute-git-dir', 'HEAD', '--abbrev-ref', 'HEAD'),
               ('ls-files', '--stage', '-z'), ('config', '--list', '--show-origin'))
    with ThreadPoolExecutor(max_workers=3) as pool:
        observed, index, configuration = list(pool.map(lambda args: git(root, *args), queries))
    identity = observed.decode().strip().splitlines()
    if len(identity) != 3:
        fail('AUTHORIZATION_REPOSITORY_UNAVAILABLE')
    return {'repository': identity[0], 'worktree': str(root), 'branch': identity[2],
            'HEAD': identity[1], 'staged_set': digest(index),
            'git_configuration': digest(configuration),
            'context_epoch': file_hash(root, '.concord/context-epoch.yaml'),
            'framework_authority': {p: file_hash(root, p) for p in (
                '.mxagile/state/core-provenance.json', '.mxagile/state/projections-manifest.json',
                '.mxagile/state/last-update-result.json', '.mxagile/state/runs/framework-update-recovery.json')},
            'files': {p: file_hash(root, p) for p in paths}}


def _path(root, proposal_id):
    if not re.fullmatch(r'(?:BOP|REPAIR)-[a-f0-9]{32}', proposal_id or ''):
        fail('AUTHORIZATION_PROPOSAL_INVALID')
    return safe_path(_storage_root(root), STORE + '/' + proposal_id + '.json')


@contextmanager
def locked(root):
    path = safe_path(_storage_root(root), STORE + '/transition.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    if _RUNTIME_STORE.get() is None:
        if git(root, 'ls-files', '-z', '--', STORE):
            fail('AUTHORIZATION_STORE_FOR_COMMIT')
        ignored = subprocess.run(['git', '-C', str(root), 'check-ignore', '--quiet', '--', ACTIVE])
        if ignored.returncode:
            fail('AUTHORIZATION_STORE_NOT_IGNORED')
    with _FileLock(path, timeout=0.2):
        yield


def load(root, proposal_id):
    try:
        record = json.loads(_path(root, proposal_id).read_bytes())
        if (record['proposal']['proposal_id'] != proposal_id
                or record['proposal_hash'] != digest(record['proposal'])
                or record['binding'] != record['proposal']['state_binding']
                or record['proposal']['worktree'] != str(Path(root).resolve())):
            fail('AUTHORIZATION_STALE')
        return record
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        fail('AUTHORIZATION_UNAVAILABLE')


def _save(root, record, state, actor=None, result=None):
    path = _path(root, record['proposal']['proposal_id'])
    if _RUNTIME_STORE.get() is None and subprocess.run(
            ['git', '-C', str(root), 'check-ignore', '--quiet', '--', str(path)]).returncode:
        fail('AUTHORIZATION_STORE_NOT_IGNORED')
    record['state'] = state
    record.setdefault('audit', []).append({'at': now().isoformat(), 'state': state, 'actor': actor, 'result': result})
    atomic_replace(_path(root, record['proposal']['proposal_id']), (json.dumps(record, indent=2) + '\n').encode())
    if state in LIVE:
        atomic_replace(safe_path(_storage_root(root), ACTIVE), json.dumps({'proposal_id': record['proposal']['proposal_id']}).encode())
    return record


def active(root, *, already_locked=False):
    path = safe_path(_storage_root(root), ACTIVE)
    if not path.exists():
        return {}
    try:
        record = load(root, json.loads(path.read_bytes())['proposal_id'])
        if record['state'] in {'HUMAN_AUTHORIZATION_PENDING', 'AUTHORIZED'} and now() >= datetime.fromisoformat(record['proposal']['expiry']):
            if already_locked:
                record = _save(root, record, 'EXPIRED')
            else:
                with locked(root):
                    record = load(root, record['proposal']['proposal_id'])
                    if record['state'] in {'HUMAN_AUTHORIZATION_PENDING', 'AUTHORIZED'}:
                        record = _save(root, record, 'EXPIRED')
        return record if record['state'] in LIVE else {}
    except Exception:
        return {'state': 'INVALID'}


def propose(root, proposal):
    root = Path(root).resolve()
    proposal = copy.deepcopy(proposal)
    if not REQUIRED <= proposal.keys() or proposal['one_shot'] is not True:
        fail('AUTHORIZATION_PROPOSAL_INVALID')
    allowed = {'RUNTIME_COLLISION_REPAIR'} if _RUNTIME_STORE.get() is not None else {
        'FRAMEWORK_UPDATE_COMPLETION', 'DOCTOR_REPAIR', 'MAIN_COMMIT', 'MAIN_COMMIT_METADATA_REPAIR', 'MAIN_WAVE_FINALIZATION'}
    if proposal['operation_type'] not in allowed:
        fail('AUTHORIZATION_OPERATION_UNSUPPORTED')
    if set(proposal['allowed_paths']) != set(proposal['expected_path_hashes']):
        fail('AUTHORIZATION_SCOPE_MISMATCH')
    binding = snapshot(root, proposal['allowed_paths'])
    if any(proposal[k] != binding[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')):
        fail('AUTHORIZATION_STALE')
    if proposal['expected_path_hashes'] != binding['files']:
        fail('AUTHORIZATION_STALE')
    proposal['state_binding'] = binding
    with locked(root):
        current = active(root, already_locked=True)
        if current:
            fail('AUTHORIZATION_OPERATION_IN_PROGRESS')
        if _path(root, proposal['proposal_id']).exists():
            fail('AUTHORIZATION_PROPOSAL_EXISTS')
        record = {'schema_version': 1, 'proposal': proposal, 'proposal_hash': digest(proposal),
                  'binding': binding, 'created_at': now().isoformat(), 'audit': []}
        return _save(root, record, 'PREPARED_FOR_HUMAN_AUTHORIZATION' if proposal['operation_type'] == 'FRAMEWORK_UPDATE_COMPLETION' else 'PROPOSED')


def validate(root, record, validator):
    if now() >= datetime.fromisoformat(record['proposal']['expiry']):
        fail('AUTHORIZATION_EXPIRED')
    if snapshot(root, record['proposal']['allowed_paths']) != record['binding']:
        fail('AUTHORIZATION_STALE')
    if validator is None:
        fail('AUTHORIZATION_VALIDATOR_UNAVAILABLE')
    validator(record['proposal'])


@dataclass(frozen=True)
class HostApproval:
    """Created by the trusted host adapter, not deserialized from tool_input."""
    proposal_id: str
    proposal_hash: str
    source: str
    event_id: str


def _grant(root, record, actor, validator):
    if record['state'] not in {'PROPOSED', 'PREPARED_FOR_HUMAN_AUTHORIZATION', 'HUMAN_AUTHORIZATION_PENDING'}:
        fail('AUTHORIZATION_ALREADY_USED')
    validate(root, record, validator)
    return _save(root, record, 'AUTHORIZED', actor=actor)


def grant_human(root, proposal_id, approval, validator):
    with locked(root):
        record = load(root, proposal_id)
        if (not isinstance(approval, HostApproval) or approval.proposal_id != proposal_id
                or approval.proposal_hash != record['proposal_hash'] or not approval.source or not approval.event_id):
            fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
        return _grant(root, record, {'kind': 'HOST_HUMAN_APPROVAL', 'source': approval.source,
                                    'event_id': approval.event_id}, validator)


@dataclass(frozen=True)
class MainCommitApproval:
    """Trusted host proof of existing autonomous mission/scope authority, not human consent."""
    proposal_id: str
    proposal_hash: str
    authority_reference: str
    execution_identity: object


def grant_main_commit(root, proposal_id, approval, validator):
    from execution_identity import ExecutionIdentity, summary
    with locked(root):
        record = load(root, proposal_id)
        if (type(approval) is not MainCommitApproval or approval.proposal_id != proposal_id
                or approval.proposal_hash != record['proposal_hash'] or not approval.authority_reference
                or record['proposal']['operation_type'] not in {'MAIN_COMMIT', 'MAIN_COMMIT_METADATA_REPAIR', 'MAIN_WAVE_FINALIZATION'}
                or type(approval.execution_identity) is not ExecutionIdentity
                or approval.execution_identity.execution_role != 'MAIN'
                or approval.execution_identity.request.project_root != str(Path(root).resolve())
                or approval.execution_identity.request.run_id != record['proposal'].get('run_id')):
            fail('MAIN_COMMIT_AUTHORITY_NOT_ATTESTED')
        return _grant(root, record, {'kind': 'HOST_MAIN_COMMIT_DELEGATION',
                                    'reference': approval.authority_reference,
                                    'execution_identity': summary(approval.execution_identity)}, validator)


def grant_own_repair(root, proposal_id, authority, validator, *, execution_identity=None):
    from execution_identity import ExecutionIdentity, resolve_identity
    proof = execution_identity
    if (type(proof) is not ExecutionIdentity or resolve_identity(proof.request, lambda request: proof) is None
            or proof.execution_role != 'MAIN' or proof.request.project_root != str(Path(root).resolve())):
        fail('AUTHORIZATION_EXECUTION_IDENTITY_NOT_ATTESTED')
    with locked(root):
        record = load(root, proposal_id)
        if (record['proposal'].get('run_id') != proof.request.run_id or record['proposal']['operation_type'] != 'DOCTOR_REPAIR'
                or authority.get('kind') != 'BOUND_MISSION_OWN_WRITE_AUTHORITY'):
            fail('AUTHORIZATION_AUTHORITY_MISMATCH')
        return _grant(root, record, authority, validator)


@dataclass(frozen=True)
class DiagnosticRepairApproval:
    """Native host request binding, not a human approval or a MAIN role assertion."""
    proposal_id: str
    proposal_hash: str
    request: object


def grant_diagnostic_repair(root, proposal_id, approval, validator):
    from execution_identity import IdentityRequest
    if (type(approval) is not DiagnosticRepairApproval or type(approval.request) is not IdentityRequest
            or approval.proposal_id != proposal_id or approval.request.project_root != str(Path(root).resolve())
            or not approval.request.session_id or not approval.request.tool_use_id
            or not re.fullmatch(r'[a-f0-9]{64}', approval.request.arguments_sha256)):
        fail('AUTHORIZATION_HOST_REQUEST_NOT_BOUND')
    with locked(root):
        record = load(root, proposal_id)
        if (record['proposal'].get('run_id') != approval.request.run_id
                or record['proposal_hash'] != approval.proposal_hash
                or record['proposal']['operation_type'] != 'DOCTOR_REPAIR'
                or record['proposal']['authority'].get('kind') != 'BOUND_DIAGNOSTIC_REPAIR'):
            fail('AUTHORIZATION_AUTHORITY_MISMATCH')
        return _grant(root, record, {'kind': 'HOST_DIAGNOSTIC_REPAIR',
            'authority': record['proposal']['authority'], 'session_id': approval.request.session_id,
            'tool_use_id': approval.request.tool_use_id, 'tool_name': approval.request.tool_name,
            'arguments_sha256': approval.request.arguments_sha256}, validator)


def request_human(root, proposal_id, session_id, tool_use_id, validator):
    if not session_id or not tool_use_id:
        fail('HUMAN_AUTHORIZATION_HOST_UNAVAILABLE')
    with locked(root):
        record = load(root, proposal_id)
        validate(root, record, validator)
        if record['state'] not in {'PREPARED_FOR_HUMAN_AUTHORIZATION', 'HUMAN_AUTHORIZATION_PENDING'}:
            fail('AUTHORIZATION_ALREADY_USED')
        record['host_request'] = {'session_id': session_id, 'tool_use_id': tool_use_id, 'nonce': uuid.uuid4().hex}
        return _save(root, record, 'HUMAN_AUTHORIZATION_PENDING')


def authorization_carrier(root, proposal_id):
    record = load(root, proposal_id)
    if record['state'] != 'HUMAN_AUTHORIZATION_PENDING':
        fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
    return {'state': 'AWAITING_HOST_AUTHORIZATION', 'proposal_id': proposal_id,
            'proposal_hash': record['proposal_hash'], 'nonce': record['host_request']['nonce']}


def attest_host_request(root, proposal_id, payload, validator, *, approval=None):
    # Tool success proves execution, not whether a human or an automatic policy approved it.
    record = load(root, proposal_id)
    request = record.get('host_request', {})
    response = payload.get('tool_response') or {}
    if (payload.get('hook_event_name') != 'PostToolUse' or payload.get('tool_name') != 'Bash'
            or payload.get('session_id') != request.get('session_id')
            or payload.get('tool_use_id') != request.get('tool_use_id') or not request
            or payload.get('is_error') or not isinstance(response, dict)
            or response.get('is_error') or response.get('isError') or response.get('interrupted')):
        fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
    try:
        receipt = json.loads(response['stdout'])
    except (KeyError, TypeError, ValueError):
        fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
    if receipt != authorization_carrier(root, proposal_id):
        fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
    if not isinstance(approval, HostApproval):
        fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
    return grant_human(root, proposal_id, approval, validator)


def consume(root, proposal_id, proposal_hash, validator):
    with locked(root):
        record = load(root, proposal_id)
        if record['proposal_hash'] != proposal_hash:
            fail('AUTHORIZATION_STALE')
        if record['state'] != 'AUTHORIZED':
            fail('AUTHORIZATION_ALREADY_USED' if record['state'] in {'EXECUTING', 'CONSUMED', 'FAILED', 'INCOMPLETE'} else 'HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
        try:
            validate(root, record, validator)
        except Exception:
            _save(root, record, 'STALE')
            raise
        record['lease_id'] = uuid.uuid4().hex
        return _save(root, record, 'EXECUTING')


def revoke(root, proposal_id, proposal_hash):
    with locked(root):
        record = load(root, proposal_id)
        if record['proposal_hash'] != proposal_hash:
            fail('AUTHORIZATION_STALE')
        if record['state'] in {'EXECUTING', 'INCOMPLETE'}:
            fail('AUTHORIZATION_LEASE_ACTIVE')
        return _save(root, record, 'STALE')


def finish(root, proposal_id, lease_id, result, *, complete, incomplete=False):
    with locked(root):
        record = load(root, proposal_id)
        if record.get('lease_id') != lease_id or record['state'] not in {'EXECUTING', 'INCOMPLETE'}:
            fail('AUTHORIZATION_LEASE_MISMATCH')
        return _save(root, record, 'CONSUMED' if complete else ('INCOMPLETE' if incomplete else 'FAILED'), result=result)
