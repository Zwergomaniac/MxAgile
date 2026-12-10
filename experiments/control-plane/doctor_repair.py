"""Attested canonical last-write recovery, not a Doctor or Git-transition bypass.

Only the host recorder can supply ownership. Agent inputs select recorded paths, never
replacement bytes, shell commands or semantic decisions. The protected local store is
part of the host enforcement boundary, not authority supplied by an agent tool payload.
"""
from __future__ import annotations

import argparse
import base64
import copy
import contextvars
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import guard

sys.path.insert(0, str(guard.SCRIPTS_DIR))
from projection_io import atomic_replace, safe_path
from run_events import _FileLock, append_event

STORE = '.mxagile/state/runs/doctor-repair'
STATE_PATH = STORE + '/active.json'
JOURNAL_PATH = STORE + '/own-writes.json'
CLASSES = {
    'RESTORE_LAST_KNOWN_VALID_STATE', 'REVERT_AGENT_OWN_CHANGE',
    'COMPLETE_REQUIRED_COMPANION_ARTIFACT', 'CORRECT_INVALID_ENUM_OR_STATUS',
    'REMOVE_CONFIRMED_TRANSIENT_CORRUPTION', 'REPAIR_REFERENCE_TO_EXISTING_AUTHORITY',
    'HUMAN_DECISION_REQUIRED',
}
AUTOMATIC_CLASSES = {'RESTORE_LAST_KNOWN_VALID_STATE', 'REVERT_AGENT_OWN_CHANGE'}
TERMINAL = {'REPAIR_VERIFIED', 'REPAIR_SCOPE_VIOLATION', 'REPAIR_PRECONDITION_CHANGED',
            'REPAIR_FAILED', 'REPAIR_DID_NOT_CLEAR_BLOCKER', 'ADDITIONAL_BLOCKER_FOUND'}
STATES = TERMINAL | {'REPAIR_PROPOSED', 'REPAIR_VALIDATED', 'REPAIR_AUTHORIZED',
                     'REPAIR_EXECUTING', 'REPAIR_APPLIED', 'DOCTOR_RECHECK_REQUIRED', 'REPAIR_INCOMPLETE'}
FORBIDDEN = ['CANONICAL_DELETE', 'CREATE_FILE', 'FILE_RESTORE_WITH_MIXED_OWNERSHIP',
             'SEMANTIC_RECONCILIATION', 'WRITE_OUTSIDE_SCOPE', 'GIT_HISTORY_REWRITE',
             'COMMIT', 'PUSH', 'BRANCH_CHANGE', 'SHELL_EXECUTION']
MAX_BYTES = 262144
MAX_PATHS = 64
LIFETIME_SECONDS = 900


class RepairError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def fail(code):
    raise RepairError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(raw):
    return base64.b64encode(raw).decode('ascii')


def decode(value):
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > MAX_BYTES:
            fail('REPAIR_SCOPE_VIOLATION')
        return raw
    except (ValueError, TypeError):
        fail('REPAIR_STATE_INVALID')


def now():
    return time.time()


def timestamp(moment=None):
    return datetime.fromtimestamp(now() if moment is None else moment, timezone.utc).isoformat()


def parse_time(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            fail('REPAIR_STATE_INVALID')
        return parsed.timestamp()
    except (TypeError, ValueError):
        fail('REPAIR_STATE_INVALID')


def git(root, *args, raw=False):
    result = subprocess.run([shutil.which('git') or 'git', '-C', str(root), *args],
                            capture_output=True, check=True,
                            env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'})
    return result.stdout if raw else result.stdout.decode('utf-8').strip()


def identity(root):
    root = Path(root).resolve()
    values = git(root, 'rev-parse', '--path-format=absolute', '--show-toplevel', '--absolute-git-dir', '--git-path', 'index', 'HEAD').splitlines()
    if len(values) != 4 or Path(values[0]).resolve() != root:
        fail('REPAIR_WORKTREE_ROOT_REQUIRED')
    index = Path(values[2])
    return {'project_root': str(root), 'git_dir': str(Path(values[1]).resolve()),
            'branch': git(root, 'rev-parse', '--abbrev-ref', 'HEAD'), 'head': values[3],
            'index_sha256': sha(index.read_bytes()) if index.is_file() else 'ABSENT'}


def _git_operation(root, observed=None):
    git_dir = Path((observed or identity(root))['git_dir'])
    for marker in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer', 'index.lock'):
        if (git_dir / marker).exists():
            fail('REPAIR_GIT_OPERATION_IN_PROGRESS')


_EXECUTION_IDENTITY = contextvars.ContextVar('doctor_repair_execution_identity', default=None)


@contextmanager
def execution_scope(root, run_id, proof):
    """Trusted host adapter scope; no serialized role or CLI flag can enter it."""
    from execution_identity import resolve_identity
    if proof is not None:
        verified = resolve_identity(proof.request, lambda request: proof)
        if (verified is None or proof.request.project_root != str(Path(root).resolve())
                or proof.request.run_id != run_id):
            fail('REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED')
    token = _EXECUTION_IDENTITY.set(proof)
    try:
        yield
    finally:
        _EXECUTION_IDENTITY.reset(token)


def _run(run_id, root=None):
    if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', run_id or ''):
        fail('REPAIR_RUN_NOT_ATTESTED')
    environment_run = os.environ.get('MXAGILE_RUN_ID')
    proof = _EXECUTION_IDENTITY.get()
    if environment_run:
        if environment_run != run_id:
            fail('REPAIR_RUN_NOT_ATTESTED')
    elif proof is not None:
        if proof.request.run_id != run_id or (root is not None and proof.request.project_root != str(Path(root).resolve())):
            fail('REPAIR_RUN_NOT_ATTESTED')
    elif root is not None:
        journal = _json(root, JOURNAL_PATH)
        if not journal or journal.get('run_id') != run_id or journal.get('identity') != identity(root):
            fail('REPAIR_RUN_NOT_ATTESTED')
        # A protected originating-operation binding permits inspection, never Main authority.
    else:
        fail('REPAIR_RUN_NOT_ATTESTED')


def _actor(record, *, authorizing=False):
    from execution_identity import summary
    proof = _EXECUTION_IDENTITY.get()
    if proof is not None and proof.execution_role != 'MAIN':
        fail('REPAIR_SUBAGENT_DENIED')
    observed = summary(proof)
    if not authorizing and record.get('authorizing_actor', {}).get('kind') == 'HOST_HUMAN_APPROVAL':
        return observed
    if proof is None:
        fail('REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED')
    if any(entry.get('execution_identity') != observed for entry in record['ownership_evidence'].values()):
        fail('REPAIR_OWNERSHIP_NOT_PROVEN')
    return observed


def _json(root, relative):
    path = safe_path(root, relative)
    return json.loads(path.read_bytes()) if path.is_file() else None


def _save(root, relative, value):
    atomic_replace(safe_path(root, relative), (json.dumps(value, sort_keys=True, indent=2) + '\n').encode())


def _scope(root, relative, *, allow_absent=False):
    from project_compatibility import is_canonical_write_target
    if (not isinstance(relative, str) or relative != relative.replace('\\', '/')
            or not is_canonical_write_target(relative)):
        fail('REPAIR_SCOPE_VIOLATION')
    path = safe_path(root, relative)
    if allow_absent and not path.exists():
        return path
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > MAX_BYTES:
        fail('REPAIR_SCOPE_VIOLATION')
    return path


def _current_sha(root, relative):
    path = _scope(root, relative, allow_absent=True)
    return sha(path.read_bytes()) if path.is_file() else 'ABSENT'


def _runtime_fingerprints(root):
    return {relative: sha(path.read_bytes()) if (path := safe_path(root, relative)).is_file() else 'ABSENT'
            for relative in ('.mxagile/state/core-provenance.json', '.mxagile/policies/project-compatibility.md')}


def _binding(root):
    from project_compatibility import load_yaml
    value = load_yaml(safe_path(root, 'planning/mission/mission-state.yaml').read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict) or not value.get('mission_id') or not value.get('active_wave'):
        fail('REPAIR_MISSION_NOT_ATTESTED')
    return {'mission_id': value['mission_id'], 'wave_id': value['active_wave']}


def _store_check(root):
    # The store must remain local, ignored and absent from the index, including linked worktrees.
    paths = (STATE_PATH, JOURNAL_PATH, STORE + '/transition.lock')
    for relative in paths:
        safe_path(root, relative)
    expected = b''.join(relative.encode() + b'\0' for relative in paths)
    ignored = subprocess.run(['git', '-C', str(root), 'check-ignore', '-z', '--stdin'],
                             input=expected, capture_output=True)
    if ignored.returncode or ignored.stdout != expected:
        fail('REPAIR_STORE_NOT_IGNORED')
    if git(root, 'ls-files', '--', STORE):
        fail('REPAIR_STORE_TRACKED')


@contextmanager
def _lock(root):
    _store_check(root)
    directory = safe_path(root, STORE)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with _FileLock(safe_path(root, STORE + '/transition.lock'), timeout=0.2):
            yield
    except TimeoutError:
        fail('REPAIR_CONCURRENT_TRANSITION')


def doctor(root):
    from build_project_status import build_status
    report = build_status(root)['compatibility']
    if report.get('compatibility') not in {'COMPATIBLE', 'PARTIAL', 'BLOCKED'} or not isinstance(report.get('diagnostics'), list):
        fail('REPAIR_DOCTOR_UNAVAILABLE')
    return report


def _blocking(report):
    return {d['diagnostic_id']: d for d in report['diagnostics'] if d.get('blocking')}


def _hunks(before, after):
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    return [{'before_lines': [i, j], 'after_lines': [k, l],
             'before_sha256': sha(b''.join(old[i:j])), 'after_sha256': sha(b''.join(new[k:l]))}
            for tag, i, j, k, l in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if tag != 'equal']


def technical_run(root, session_id):
    if not isinstance(session_id, str) or not session_id or len(session_id) > 256 or any(char.isspace() for char in session_id):
        fail('REPAIR_RUN_NOT_ATTESTED')
    return 'RUN-' + sha((str(Path(root).resolve()) + '\0' + session_id).encode())[:40]


def _write_context(journal, entry):
    return {key: entry.get(key, journal[key]) for key in ('identity', 'run_id', 'binding')}


def _journal_context(journal):
    return {key: journal[key] for key in ('identity', 'run_id', 'binding')}


def record_write(root, relative, run_id, authorized_fingerprint, tool_use_id=None, *, host_session_id=None):
    """Host-only before-call capture; no CLI route and no agent-writable journal.

    A pending write is causal only if its exact candidate subsequently exists. Missing
    snapshots, denied calls, external edits and unavailable run bindings grant nothing.
    """
    from project_compatibility import prevalidate_canonical_write
    root = Path(root).resolve()
    relative = relative.replace('\\', '/')
    if not re.fullmatch(r'(?:sha256:)?[a-f0-9]{64}', authorized_fingerprint or ''):
        return
    if not os.environ.get('MXAGILE_RUN_ID') and _EXECUTION_IDENTITY.get() is None and host_session_id:
        if run_id != technical_run(root, host_session_id) or not tool_use_id:
            fail('REPAIR_RUN_NOT_ATTESTED')
    else:
        _run(run_id, root)
    path = _scope(root, relative, allow_absent=True)
    existed = path.is_file()
    before = path.read_bytes() if existed else b''
    before_hash = sha(before) if existed else 'ABSENT'
    if existed and not prevalidate_canonical_write(root, relative, before)['valid']:
        return  # No known-valid rollback authority exists for this before snapshot.
    with _lock(root):
        current_identity, binding = identity(root), _binding(root)
        active = status(root)
        if active and (active['state'] not in TERMINAL or active.get('audit_status') == 'UNAVAILABLE'):
            fail('REPAIR_CONCURRENT_TRANSITION')
        current_context = {'identity': current_identity, 'run_id': run_id, 'binding': binding}
        journal = _json(root, JOURNAL_PATH)
        if journal is None:
            journal = {'schema_version': 1, **current_context, 'writes': {}}
        elif (journal.get('schema_version') != 1 or not isinstance(journal.get('writes'), dict)
                or not isinstance(journal.get('identity'), dict)
                or any(journal['identity'].get(key) != current_identity[key] for key in ('project_root', 'git_dir'))):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        prior = journal['writes'].get(relative)
        capture_proof = _EXECUTION_IDENTITY.get()
        current_session = host_session_id or (capture_proof.request.session_id if capture_proof else None)
        if (capture_proof and host_session_id and capture_proof.request.session_id != host_session_id):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        prior_context = _write_context(journal, prior) if prior else None
        if prior and (prior.get('ownership_state') != 'ATTESTED_HOST_WRITE'
                or prior['authorized_sha256'] != before_hash
                or (prior_context['run_id'] == run_id and prior.get('host_session_id')
                    and prior['host_session_id'] != current_session)):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        if prior and prior_context != current_context:
            # Only a current host callback can capture a new forward write, not revive old repair authority.
            if (not current_session or not isinstance(tool_use_id, str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{4,160}', tool_use_id)
                    or (capture_proof and capture_proof.request.tool_use_id != tool_use_id)):
                fail('REPAIR_OWNERSHIP_NOT_PROVEN')
            technical_run(root, current_session)  # Validate callback metadata without claiming execution identity.
        if prior:
            entry = prior
            entry.setdefault('initial_context', copy.deepcopy(prior_context))
            # Revert only this write, retaining earlier valid own work in the same Mission.
            entry.update(before_content_b64=encode(before), before_sha256=before_hash, before_existed=existed, captured_at=timestamp())
        else:
            try:
                head_raw = git(root, 'show', 'HEAD:' + relative, raw=True)
            except subprocess.CalledProcessError:
                head_raw = None
            if not existed and head_raw is not None:
                return  # A foreign deletion of a tracked artifact is not an own-created-file snapshot.
            clean = head_raw is not None and subprocess.run(
                ['git', '-C', str(root), 'diff', '--quiet', '--no-ext-diff', '--no-textconv', 'HEAD', '--', relative],
                capture_output=True, env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}).returncode == 0
            entry = {'before_content_b64': encode(before), 'before_sha256': before_hash, 'before_existed': existed,
                     'mission_before_content_b64': encode(before), 'mission_before_sha256': before_hash,
                     'head_sha256': sha(head_raw) if head_raw is not None else 'ABSENT',
                     'initial_file_clean': clean, 'captured_at': timestamp()}
        from execution_identity import summary
        proof = _EXECUTION_IDENTITY.get()
        if proof is not None and proof.request.tool_use_id != tool_use_id:
            proof = None
        if _journal_context(journal) != current_context:
            # Pin historical evidence before an independent write refreshes the current header.
            for captured in journal['writes'].values():
                for key, value in _journal_context(journal).items():
                    captured.setdefault(key, copy.deepcopy(value))
            journal.update(current_context)
        entry.update(copy.deepcopy(current_context))
        entry['write_id'] = 'WRITE-' + uuid.uuid4().hex
        entry['execution_identity'] = summary(proof)
        entry['host_session_id'] = host_session_id or (proof.request.session_id if proof else None)
        entry['authorized_sha256'] = authorized_fingerprint.removeprefix('sha256:')
        entry['tool_use_id'] = tool_use_id
        entry['ownership_state'] = 'PENDING_HOST_WRITE'
        journal['writes'][relative] = entry
        if len(journal['writes']) > MAX_PATHS:
            fail('REPAIR_SCOPE_VIOLATION')
        _save(root, JOURNAL_PATH, journal)


def attest_write(root, relative, run_id, tool_use_id):
    """Host PostToolUse only: bind successful execution to the prior exact tool call."""
    root = Path(root).resolve()
    _run(run_id, root)
    if not isinstance(tool_use_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{4,160}', tool_use_id):
        fail('REPAIR_HOST_WRITE_NOT_ATTESTED')
    with _lock(root):
        journal = _json(root, JOURNAL_PATH)
        entry = journal.get('writes', {}).get(relative) if isinstance(journal, dict) else None
        if (not entry or journal.get('run_id') != run_id or journal.get('identity') != identity(root)
                or _write_context(journal, entry) != _journal_context(journal)
                or journal.get('binding') != _binding(root) or entry.get('tool_use_id') != tool_use_id
                or sha(_scope(root, relative).read_bytes()) != entry['authorized_sha256']):
            fail('REPAIR_HOST_WRITE_NOT_ATTESTED')
        entry.update(ownership_state='ATTESTED_HOST_WRITE', executed_at=timestamp())
        _save(root, JOURNAL_PATH, journal)


def status(root):
    try:
        value = _json(Path(root).resolve(), STATE_PATH)
        if value is None:
            return {}
        if not isinstance(value, dict) or not isinstance(value.get('proposal'), dict):
            fail('REPAIR_STATE_INVALID')
        proposal = value['proposal']
        unhashed = {key: item for key, item in proposal.items() if key != 'proposal_hash'}
        if (value.get('schema_version') != 1 or value.get('state') not in STATES
                or type(value.get('authorization_open')) is not bool
                or value.get('audit_status') not in {'RECORDED', 'UNAVAILABLE'}
                or proposal.get('identity', {}).get('project_root') != str(Path(root).resolve())
                or not re.fullmatch(r'REPAIR-[a-f0-9]{32}', proposal.get('repair_id', ''))
                or proposal.get('proposal_hash') != sha(json.dumps(unhashed, sort_keys=True).encode())
                or (value['state'] == 'REPAIR_VERIFIED' and (value['authorization_open'] or value.get('repair_result') != 'PASS'))):
            fail('REPAIR_STATE_INVALID')
        if value['authorization_open'] and now() >= parse_time(value['proposal']['expires_at']):
            expired_state = 'REPAIR_INCOMPLETE' if value['state'] in {'REPAIR_EXECUTING', 'REPAIR_APPLIED', 'DOCTOR_RECHECK_REQUIRED'} else 'REPAIR_PRECONDITION_CHANGED'
            value.update(state=expired_state, authorization_open=False,
                         failure_code='REPAIR_AUTHORIZATION_EXPIRED')
        return value
    except (ValueError, TypeError, KeyError, OSError):
        return {'state': 'REPAIR_INCOMPLETE', 'authorization_open': False, 'audit_status': 'UNAVAILABLE'}


def proposal_available(facts):
    """Read-only recovery advice, never an authorization or substitute for validation."""
    try:
        root = facts.root
        run_id = os.environ.get('MXAGILE_RUN_ID') or (_json(root, JOURNAL_PATH) or {}).get('run_id', '')
        _run(run_id, root)
        if facts.doctor_compatibility != 'BLOCKED':
            return False
        active = status(facts.root)
        if active and (active['state'] not in TERMINAL or active.get('audit_status') == 'UNAVAILABLE'):
            return False
        journal = _json(facts.root, JOURNAL_PATH)
        if (not journal or journal.get('run_id') != run_id or journal.get('identity') != identity(facts.root)
                or journal.get('binding') != _binding(facts.root)):
            return False
        for diagnostic in facts.doctor_diagnostics:
            relative = diagnostic.get('source_path')
            entry = journal.get('writes', {}).get(relative)
            if (entry and _write_context(journal, entry) == _journal_context(journal)
                    and entry.get('ownership_state') == 'ATTESTED_HOST_WRITE'
                    and sha(_scope(facts.root, relative).read_bytes()) == entry['authorized_sha256']):
                before = decode(entry['before_content_b64'])
                before_hash = sha(before) if entry.get('before_existed', True) else 'ABSENT'
                if before_hash == entry['before_sha256'] and before_hash != entry['authorized_sha256']:
                    return True
        return False
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
        return False


def _context(root, run_id):
    _run(run_id, root)
    _git_operation(root)
    facts = guard.load_project_facts(root)
    # Doctor itself is expected to block. No update/migration/HEAD recovery is borrowed.
    saved = facts.doctor_compatibility
    facts.doctor_compatibility = 'COMPATIBLE'
    facts.doctor_blocking = []
    facts.doctor_diagnostics = []
    facts.canonical_repair = {}
    findings, _, _ = guard._base_checks(facts, _binding(root))
    if saved != 'BLOCKED' or any(f['disposition'] != 'advisory' for f in findings) or facts.load_issues:
        fail('REPAIR_RECOVERY_CONTEXT_BLOCKED')
    current = identity(root)
    journal = _json(root, JOURNAL_PATH)
    if (not journal or journal.get('schema_version') != 1 or journal.get('run_id') != run_id
            or journal.get('identity') != current or journal.get('binding') != _binding(root)):
        fail('REPAIR_OWNERSHIP_NOT_PROVEN')
    return journal, facts.doctor_report


def _build(root, run_id, paths, repair_id, expires_at):
    from project_compatibility import prevalidate_canonical_write, load_yaml, contract_snapshot
    from yaml import YAMLError
    journal, report = _context(root, run_id)
    blocking = _blocking(report)
    if not paths:
        paths = sorted({d['source_path'] for d in blocking.values() if d['source_path'] in journal['writes']})
    if not paths or len(paths) > MAX_PATHS or len(set(paths)) != len(paths):
        fail('REPAIR_SCOPE_VIOLATION')
    operations, ids, diagnostics = [], [], []
    for relative in sorted(paths):
        path = _scope(root, relative)
        affected = [d for d in blocking.values() if d.get('source_path') == relative]
        if not affected or relative not in journal['writes']:
            fail('REPAIR_SCOPE_VIOLATION')
        entry = journal['writes'][relative]
        if entry.get('ownership_state') != 'ATTESTED_HOST_WRITE':
            fail('REPAIR_HOST_WRITE_NOT_ATTESTED')
        if _write_context(journal, entry) != _journal_context(journal):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        before, invalid = decode(entry['before_content_b64']), path.read_bytes()
        existed = entry.get('before_existed', True)
        before_hash = sha(before) if existed else 'ABSENT'
        if before_hash != entry['before_sha256'] or sha(invalid) != entry['authorized_sha256'] or (existed and before == invalid):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        if ((existed and not prevalidate_canonical_write(root, relative, before)['valid'])
                or (not existed and (before or entry['head_sha256'] != 'ABSENT'))
                or prevalidate_canonical_write(root, relative, invalid)['valid']):
            fail('REPAIR_DETERMINISTIC_AUTHORITY_UNAVAILABLE')
        try:
            entity = load_yaml((before if existed else invalid).decode('utf-8-sig'))
        except (UnicodeError, ValueError, YAMLError):
            entity = {}
        entity = entity if isinstance(entity, dict) else {}
        entity_id = entity.get('ID') or entity.get('id') or entity.get('page_id') or Path(relative).stem
        if not isinstance(entity_id, str) or entity_id in ids:
            fail('REPAIR_SCOPE_VIOLATION')
        ids.append(entity_id)
        diagnostics.extend(d['diagnostic_id'] for d in affected)
        operations.append({'path': relative, 'entity_id': entity_id,
                           'operation': 'REVERT_OWN_HUNKS' if existed else 'REVERT_OWN_CREATED_FILE',
                           'before_sha256': sha(invalid), 'after_sha256': before_hash,
                           'after_content_b64': encode(before), 'invalid_content_b64': encode(invalid),
                           'hunks': _hunks(invalid, before), 'file_restore_safe': entry['initial_file_clean'],
                           'head_sha256': entry['head_sha256']})
    proposal = {
        'schema_version': 1, 'repair_id': repair_id, 'doctor_finding_id': sorted(diagnostics),
        'blocking_diagnostic_code': sorted({blocking[d]['category'] for d in diagnostics}),
        'recovery_class': 'REVERT_AGENT_OWN_CHANGE', 'affected_paths': [op['path'] for op in operations],
        'affected_entities': ids, 'affected_entity_ids': ids, 'classification': 'NOT_FOR_COMMIT',
        'identity': journal['identity'], 'binding': journal['binding'], 'run_id': run_id,
        'expected_before_state': {op['path']: op['after_sha256'] for op in operations},
        'observed_invalid_state': {op['path']: op['before_sha256'] for op in operations},
        'intended_after_state': {op['path']: op['after_sha256'] for op in operations},
        'authority': {'kind': 'HOST_OWN_CHANGE_SNAPSHOT', 'journal_sha256': sha(safe_path(root, JOURNAL_PATH).read_bytes()),
                      'contract_snapshot': contract_snapshot(root), 'runtime_fingerprints': _runtime_fingerprints(root),
                      'invariant': 'valid before; invalid own candidate; exact inverse diff'},
        'repair_operations': operations, 'forbidden_operations': FORBIDDEN,
        'validation_steps': ['identity/index/contract/mission', 'own candidate hashes', 'schema prevalidation', 'current Doctor', 'automatic Doctor recheck'],
        'rollback_plan': {'operation': 'RESTORE_INVALID_BYTES_IF_UNCHANGED', 'scope': [op['path'] for op in operations]},
        'evidence_refs': [JOURNAL_PATH, 'doctor:source_fingerprint:' + report['source_fingerprint'], 'git:HEAD:' + journal['identity']['head']],
        'originating_write_id': [journal['writes'][path].get('write_id') for path in paths],
        'execution_identity': {path: journal['writes'][path].get('execution_identity', {'execution_role': 'UNKNOWN'}) for path in paths},
        'authority_source': JOURNAL_PATH, 'allowed_paths': [op['path'] for op in operations], 'forbidden_paths': ['ALL_OTHER_PROJECT_PATHS'],
        'before_fingerprint': {op['path']: op['after_sha256'] for op in operations},
        'invalid_after_fingerprint': {op['path']: op['before_sha256'] for op in operations},
        'expected_repaired_fingerprint': {op['path']: op['after_sha256'] for op in operations},
        'repair_operation': 'EXACT_OWN_LAST_WRITE_INVERSE', 'postcheck': 'CANONICAL_DOCTOR_RECHECK', 'one_shot': True,
        'expires_at': expires_at, 'expiry': expires_at, 'operation_lifetime': 'single execution',
        'doctor_before': {key: copy.deepcopy(report[key]) for key in ('compatibility', 'diagnostics', 'source_fingerprint')},
    }
    proposal['proposal_hash'] = sha(json.dumps(proposal, sort_keys=True).encode())
    return proposal


def validate_proposal(root, run_id, proposal):
    root = Path(root).resolve()
    _run(run_id, root)
    if proposal.get('recovery_class') not in CLASSES or not re.fullmatch(r'REPAIR-[a-f0-9]{32}', proposal.get('repair_id', '')):
        fail('REPAIR_SCOPE_VIOLATION')
    if proposal['recovery_class'] == 'HUMAN_DECISION_REQUIRED':
        fail('REPAIR_HUMAN_DECISION_REQUIRED')
    if proposal['recovery_class'] not in AUTOMATIC_CLASSES:
        fail('REPAIR_CLASS_UNSUPPORTED')
    if now() >= parse_time(proposal.get('expires_at')):
        fail('REPAIR_AUTHORIZATION_EXPIRED')
    expected = _build(root, run_id, proposal.get('affected_paths'), proposal['repair_id'], proposal['expires_at'])
    if proposal != expected:
        fail('REPAIR_SCOPE_VIOLATION')
    return proposal


def _audit(root, record, phase):
    try:
        append_event(root, 'recovery_required', run_id=record['proposal']['run_id'],
                     mission_id=record['proposal']['binding']['mission_id'], wave_id=record['proposal']['binding']['wave_id'],
                     actor='doctor_bounded_repair', host='mxagile',
                     payload={'repair_id': record['proposal']['repair_id'], 'state': phase,
                              'proposal_hash': record['proposal']['proposal_hash'], 'repair_result': record.get('repair_result')})
    except Exception as exc:
        record['audit_status'] = 'UNAVAILABLE'
        record.setdefault('audit_failures', []).append({'phase': phase, 'type': type(exc).__name__, 'at': timestamp()})


def _receipt(root, record):
    try:
        _save(root, STORE + '/receipt-' + record['proposal']['repair_id'] + '.json', record)
    except OSError as exc:
        record['audit_status'] = 'UNAVAILABLE'
        record.setdefault('audit_failures', []).append({'phase': record['state'], 'store': 'receipt', 'type': type(exc).__name__, 'at': timestamp()})
        _save(root, STATE_PATH, record)


def _transition(root, record, state):
    record.update(state=state, updated_at=timestamp())
    record.setdefault('transitions', []).append({'state': state, 'at': record['updated_at']})
    _audit(root, record, state)
    _save(root, STATE_PATH, record)
    _receipt(root, record)


def propose(root, run_id, *, affected_paths=None):
    root = Path(root).resolve()
    _run(run_id, root)
    with _lock(root):
        active = status(root)
        if active and (active['state'] not in TERMINAL or active.get('audit_status') == 'UNAVAILABLE'):
            fail('REPAIR_CONCURRENT_TRANSITION')
        proposal = _build(root, run_id, affected_paths, 'REPAIR-' + uuid.uuid4().hex, timestamp(now() + LIFETIME_SECONDS))
        journal = _json(root, JOURNAL_PATH)
        record = {'schema_version': 1, 'proposal': proposal, 'authorization_open': False, 'audit_status': 'RECORDED', 'transitions': [],
                  'ownership_evidence': {path: copy.deepcopy(journal['writes'][path]) for path in proposal['affected_paths']}}
        capability = _capability(root, proposal)
        record['capability_hash'] = capability['proposal_hash']
        _transition(root, record, 'REPAIR_PROPOSED')
        if record['audit_status'] == 'UNAVAILABLE':
            fail('REPAIR_AUDIT_UNAVAILABLE')
        return proposal


def _selected(root, run_id, repair_id, proposal_hash):
    _run(run_id, root)
    record = status(root)
    proposal = record.get('proposal', {})
    if proposal.get('run_id') != run_id or proposal.get('repair_id') != repair_id or proposal.get('proposal_hash') != proposal_hash:
        fail('REPAIR_SCOPE_VIOLATION')
    return record


def _revoke(root, record, exc):
    import bounded_authorization as authorization
    try:
        authorization.revoke(root, record['proposal']['repair_id'], record['capability_hash'])
    except Exception:
        record['audit_status'] = 'UNAVAILABLE'
    record.update(authorization_open=False, failure_code=getattr(exc, 'code', type(exc).__name__),
                  repair_result='FAILED', project_state='DOCTOR_BLOCKED')
    state = 'REPAIR_SCOPE_VIOLATION' if getattr(exc, 'code', None) == 'REPAIR_SCOPE_VIOLATION' else 'REPAIR_PRECONDITION_CHANGED'
    _transition(root, record, state)


def _capability(root, proposal):
    import bounded_authorization as authorization
    snapshot = authorization.snapshot(root, proposal['allowed_paths'])
    value = {key: snapshot[key] for key in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')}
    value.update(proposal_id=proposal['repair_id'], operation_type='DOCTOR_REPAIR',
        allowed_paths=proposal['allowed_paths'], expected_path_hashes=snapshot['files'],
        desired_staged_set=[], forbidden_paths=proposal['forbidden_paths'], command_class='CANONICAL_REPAIR',
        commit_message='', authority=proposal['authority'], guard_blocker=proposal['blocking_diagnostic_code'],
        validation_results=proposal['validation_steps'], postconditions=proposal['postcheck'],
        expiry=proposal['expiry'], one_shot=True, doctor_proposal_hash=proposal['proposal_hash'], run_id=proposal['run_id'])
    return authorization.propose(root, value)


def _capability_validator(root, proposal):
    def validate(value):
        if value.get('doctor_proposal_hash') != proposal['proposal_hash'] or value.get('operation_type') != 'DOCTOR_REPAIR':
            fail('REPAIR_SCOPE_VIOLATION')
        validate_proposal(root, proposal['run_id'], proposal)
    return validate


def authorize(root, run_id, repair_id, proposal_hash, *, human_approval=None):
    root = Path(root).resolve()
    with _lock(root):
        record = _selected(root, run_id, repair_id, proposal_hash)
        if record['state'] == 'REPAIR_AUTHORIZED' and record['authorization_open'] and human_approval is None:
            _actor(record)
            import bounded_authorization as authorization
            try:
                if record.get('audit_status') != 'RECORDED':
                    fail('REPAIR_AUDIT_UNAVAILABLE')
                with authorization.locked(root):
                    capability = authorization.load(root, repair_id)
                    if (capability['state'] != 'AUTHORIZED'
                            or capability['proposal_hash'] != record['capability_hash']):
                        fail('REPAIR_AUTHORIZATION_UNAVAILABLE')
                    authorization.validate(root, capability, _capability_validator(root, record['proposal']))
            except Exception as exc:
                _revoke(root, record, exc)
                raise
            return {**record, 'authorization_status': 'ALREADY_AUTHORIZED'}
        if record['state'] != 'REPAIR_PROPOSED' or record.get('audit_status') == 'UNAVAILABLE':
            fail('REPAIR_AUTHORIZATION_UNAVAILABLE')
        proof = _EXECUTION_IDENTITY.get()
        if proof is not None and proof.execution_role != 'MAIN':
            fail('REPAIR_SUBAGENT_DENIED')
        actor = _actor(record, authorizing=True) if human_approval is None else None
        import bounded_authorization as authorization
        validator = _capability_validator(root, record['proposal'])
        if human_approval is not None:
            if (type(human_approval) is not authorization.HostApproval or human_approval.proposal_id != repair_id
                    or human_approval.proposal_hash != proposal_hash):
                fail('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
            approval = authorization.HostApproval(repair_id, record['capability_hash'], human_approval.source, human_approval.event_id)
        try:
            if human_approval is not None:
                granted = authorization.grant_human(root, repair_id, approval, validator)
            else:
                granted = authorization.grant_own_repair(root, repair_id,
                    {'kind': 'BOUND_MISSION_OWN_WRITE_AUTHORITY', 'run_id': run_id,
                     'mission_id': record['proposal']['binding']['mission_id'], 'execution_identity': actor}, validator,
                    execution_identity=proof)
        except Exception as exc:
            _revoke(root, record, exc)
            raise
        _transition(root, record, 'REPAIR_VALIDATED')
        if record['audit_status'] == 'UNAVAILABLE':
            fail('REPAIR_AUDIT_UNAVAILABLE')
        record['authorizing_actor'] = granted['audit'][-1]['actor']
        record['authorization_open'] = True
        _transition(root, record, 'REPAIR_AUTHORIZED')
        if record['audit_status'] == 'UNAVAILABLE':
            record['authorization_open'] = False
            _transition(root, record, 'REPAIR_INCOMPLETE')
            fail('REPAIR_AUDIT_UNAVAILABLE')
        return record



def _rollback(root, record, written):
    failures = []
    for op in reversed(written):
        try:
            path = _scope(root, op['path'], allow_absent=True)
            if _current_sha(root, op['path']) != op['after_sha256']:
                failures.append(op['path'])
                continue
            atomic_replace(path, decode(op['invalid_content_b64']))
        except (OSError, ValueError):
            failures.append(op['path'])
    record['rollback'] = {'result': 'INCOMPLETE' if failures else 'COMPLETED', 'conflicting_paths': failures}
    return failures


def execute(root, run_id, repair_id, proposal_hash):
    root = Path(root).resolve()
    with _lock(root):
        record = _selected(root, run_id, repair_id, proposal_hash)
        proposal = record['proposal']
        _actor(record)
        if record['state'] == 'REPAIR_VERIFIED':
            if (identity(root) != proposal['identity'] or _binding(root) != proposal['binding']
                    or _runtime_fingerprints(root) != proposal['authority']['runtime_fingerprints']
                    or any(_current_sha(root, op['path']) != op['after_sha256'] for op in proposal['repair_operations'])):
                fail('REPAIR_PRECONDITION_CHANGED')
            current = doctor(root)
            project_state = 'REPAIR_AUDIT_FAILURE' if record['audit_status'] == 'UNAVAILABLE' else ('DOCTOR_BLOCKED' if _blocking(current) else 'NORMAL_CONTROL_PLANE_STATE')
            return {**record, 'execution_status': 'PRECONDITION_ALREADY_SATISFIED',
                    'current_doctor': current, 'project_state': project_state}
        if record['state'] != 'REPAIR_AUTHORIZED' or not record['authorization_open']:
            fail('REPAIR_NOT_AUTHORIZED')
        import bounded_authorization as authorization
        try:
            lease = authorization.consume(root, repair_id, record['capability_hash'], _capability_validator(root, proposal))
        except Exception as exc:
            _revoke(root, record, exc)
            fail('REPAIR_PRECONDITION_CHANGED')
        record['authorization_lease'] = lease['lease_id']
        written = []
        try:
            _transition(root, record, 'REPAIR_EXECUTING')
            for op in proposal['repair_operations']:
                # Recheck each write immediately; never overwrite a concurrently changed file.
                observed = identity(root)
                _git_operation(root, observed)
                if observed != proposal['identity'] or _runtime_fingerprints(root) != proposal['authority']['runtime_fingerprints']:
                    fail('REPAIR_PRECONDITION_CHANGED')
                path = _scope(root, op['path'])
                if sha(path.read_bytes()) != op['before_sha256']:
                    fail('REPAIR_PRECONDITION_CHANGED')
                if op['operation'] == 'REVERT_OWN_CREATED_FILE':
                    path.unlink()
                else:
                    atomic_replace(path, decode(op['after_content_b64']))
                written.append(op)
            record['changed_artifacts'] = [{k: op[k] for k in ('path', 'entity_id', 'before_sha256', 'after_sha256', 'hunks')} for op in written]
            _transition(root, record, 'REPAIR_APPLIED')
            record['authorization_open'] = False
            _transition(root, record, 'DOCTOR_RECHECK_REQUIRED')
            after = doctor(root)
            from project_compatibility import contract_snapshot
            core = _json(root, '.mxagile/state/core-provenance.json')
            if core:
                from framework_update_recovery import verify_recovery_tools
                verify_recovery_tools(root, core)
            if (identity(root) != proposal['identity'] or _binding(root) != proposal['binding']
                    or _runtime_fingerprints(root) != proposal['authority']['runtime_fingerprints']
                    or contract_snapshot(root) != proposal['authority']['contract_snapshot']
                    or any(_current_sha(root, op['path']) != op['after_sha256'] for op in written)):
                fail('REPAIR_PRECONDITION_CHANGED')
            record['doctor_after'] = after
            previous, remaining = _blocking(proposal['doctor_before']), _blocking(after)
            unresolved = set(proposal['doctor_finding_id']) & remaining.keys()
            introduced = remaining.keys() - previous.keys()
            record['remaining_blockers'] = sorted(remaining)
            if introduced or unresolved:
                record.update(repair_result='REGRESSION' if introduced else 'FAILED', project_state='DOCTOR_BLOCKED',
                              new_blockers=sorted(introduced), unresolved_blockers=sorted(unresolved))
                conflicts = _rollback(root, record, written)
                record['doctor_after_rollback'] = doctor(root)
                _transition(root, record, 'REPAIR_INCOMPLETE' if conflicts else ('ADDITIONAL_BLOCKER_FOUND' if introduced else 'REPAIR_DID_NOT_CLEAR_BLOCKER'))
            else:
                journal = _json(root, JOURNAL_PATH)
                if sha(safe_path(root, JOURNAL_PATH).read_bytes()) != proposal['authority']['journal_sha256']:
                    fail('REPAIR_PRECONDITION_CHANGED')
                for path in proposal['affected_paths']:
                    journal['writes'].pop(path)
                _save(root, JOURNAL_PATH, journal)
                record.update(repair_result='PASS', project_state='DOCTOR_BLOCKED' if remaining else 'NORMAL_CONTROL_PLANE_STATE')
                _transition(root, record, 'REPAIR_VERIFIED')
                if record['audit_status'] == 'UNAVAILABLE':
                    record['project_state'] = 'REPAIR_AUDIT_FAILURE'
                    _save(root, STATE_PATH, record)
            return record
        except Exception as exc:
            record.update(authorization_open=False, repair_result='FAILED', project_state='DOCTOR_BLOCKED',
                          failure_code=getattr(exc, 'code', type(exc).__name__))
            conflicts = _rollback(root, record, written)
            try:
                record['doctor_after_failure'] = doctor(root)
            except Exception as check_exc:
                record['doctor_recheck_failure'] = type(check_exc).__name__
            _transition(root, record, 'REPAIR_INCOMPLETE' if conflicts else 'REPAIR_FAILED')
            return record
        finally:
            record['authorization_open'] = False
            try:
                authorization.finish(root, repair_id, lease['lease_id'], record.get('repair_result'),
                    complete=record.get('repair_result') == 'PASS' and record.get('audit_status') == 'RECORDED')
            except Exception as exc:
                record.update(audit_status='UNAVAILABLE', failure_code=getattr(exc, 'code', type(exc).__name__))
            _save(root, STATE_PATH, record)
            _receipt(root, record)


def validate_evidence(evidence):
    if (not isinstance(evidence, dict) or set(evidence) != {'evidence_refs', 'classification'}
            or not isinstance(evidence['classification'], str) or len(evidence['classification']) > 120
            or not re.fullmatch(r'[A-Z0-9_]+', evidence['classification'])
            or not isinstance(evidence['evidence_refs'], list) or len(evidence['evidence_refs']) > 32
            or any(not isinstance(ref, str) or len(ref) > 512 or not ref.startswith(('git:', 'doctor:', 'policy:', 'schema:')) for ref in evidence['evidence_refs'])):
        fail('REPAIR_EVIDENCE_SCOPE_VIOLATION')
    return evidence


def record_evidence(root, run_id, repair_id, evidence):
    root = Path(root).resolve()
    validate_evidence(evidence)
    _run(run_id, root)
    with _lock(root):
        record = status(root)
        if record.get('proposal', {}).get('repair_id') != repair_id or record['proposal']['run_id'] != run_id:
            fail('REPAIR_SCOPE_VIOLATION')
        value = {'schema_version': 1, 'repair_id': repair_id, 'run_id': run_id, 'classification': 'NOT_FOR_COMMIT',
                 'evidence': evidence, 'recorded_at': timestamp()}
        _save(root, STORE + '/evidence-' + repair_id + '.json', value)
        return value


def last_write_proposal(root, *, run_id=None, target_path=None):
    root = Path(root).resolve()
    journal = _json(root, JOURNAL_PATH)
    if not journal or not journal.get('writes'):
        fail('REPAIR_OWNERSHIP_NOT_PROVEN')
    selected = target_path or max(journal['writes'], key=lambda path: journal['writes'][path].get('executed_at', ''))
    if selected not in journal['writes']:
        fail('REPAIR_SCOPE_VIOLATION')
    run_id = run_id or journal['run_id']
    _run(run_id, root)
    active = status(root)
    if active and active['state'] not in TERMINAL:
        proposal = active['proposal']
        if proposal['run_id'] != run_id or proposal['affected_paths'] != [selected]:
            fail('REPAIR_SCOPE_VIOLATION')
        validate_proposal(root, run_id, proposal)
        return proposal
    return propose(root, run_id, affected_paths=[selected])


def compatibility_call(root, args):
    if not args or args[0] != 'repair-last-write':
        fail('REPAIR_SCOPE_VIOLATION')
    selectors = args[1:]
    apply = '--apply' in selectors
    dry_run = '--dry-run' in selectors
    if selectors.count('--apply') > 1 or selectors.count('--dry-run') > 1 or (apply and dry_run):
        fail('REPAIR_SCOPE_VIOLATION')
    selectors = [item for item in selectors if item not in {'--apply', '--dry-run'}]
    if len(selectors) % 2:
        fail('REPAIR_SCOPE_VIOLATION')
    pairs = dict(zip(selectors[::2], selectors[1::2]))
    allowed = {'--project-root', '--format', '--run-id', '--plan-hash', '--target-path'}
    if (len(pairs) * 2 != len(selectors) or not {'--project-root'} <= set(pairs) or not set(pairs) <= allowed
            or pairs.get('--format', 'json') not in {'json', 'human'}
            or not Path(pairs['--project-root']).is_absolute() or Path(pairs['--project-root']).resolve() != root):
        fail('REPAIR_SCOPE_VIOLATION')
    if not apply:
        if '--plan-hash' in pairs:
            fail('REPAIR_SCOPE_VIOLATION')
        journal = _json(root, JOURNAL_PATH)
        if not journal or not journal.get('writes'):
            fail('REPAIR_OWNERSHIP_NOT_PROVEN')
        _context(root, pairs.get('--run-id') or journal['run_id'])
    else:
        if not {'--run-id', '--plan-hash'} <= set(pairs):
            fail('REPAIR_SCOPE_VIOLATION')
        record = status(root)
        proposal = record.get('proposal', {})
        _selected(root, pairs['--run-id'], proposal.get('repair_id'), pairs['--plan-hash'].removeprefix('sha256:'))
        if len(proposal['affected_paths']) != 1 or (pairs.get('--target-path') and proposal['affected_paths'] != [pairs['--target-path']]):
            fail('REPAIR_SCOPE_VIOLATION')
        _actor(record, authorizing=record['state'] == 'REPAIR_PROPOSED')
        if record['state'] != 'REPAIR_VERIFIED':
            validate_proposal(root, pairs['--run-id'], proposal)
    return 'doctor_bounded_repair'


def controlled_call(root, args):
    """Strict installed runner grammar. No command chains, generated scripts or path restores."""
    if len(args) < 3 or args[0] not in {'propose', 'authorize', 'execute', 'evidence'} or len(args[1:]) % 2:
        fail('REPAIR_SCOPE_VIOLATION')
    pairs = dict(zip(args[1::2], args[2::2]))
    required = {'--project-root', '--run-id'}
    extra = {'propose': set(), 'authorize': {'--repair-id', '--proposal-hash'},
             'execute': {'--repair-id', '--proposal-hash'}, 'evidence': {'--repair-id', '--evidence-json'}}[args[0]]
    if len(pairs) * 2 != len(args) - 1 or set(pairs) != required | extra or not Path(pairs['--project-root']).is_absolute() or Path(pairs['--project-root']).resolve() != root:
        fail('REPAIR_SCOPE_VIOLATION')
    _run(pairs['--run-id'], root)
    if args[0] == 'propose':
        _context(root, pairs['--run-id'])
    else:
        record = status(root)
        if record.get('proposal', {}).get('repair_id') != pairs['--repair-id']:
            fail('REPAIR_SCOPE_VIOLATION')
        if args[0] != 'evidence':
            _selected(root, pairs['--run-id'], pairs['--repair-id'], pairs['--proposal-hash'])
            _actor(record, authorizing=args[0] == 'authorize' and record['state'] == 'REPAIR_PROPOSED')
            if args[0] == 'execute' and record['state'] == 'REPAIR_VERIFIED':
                proposal = record['proposal']
                if identity(root) != proposal['identity'] or any(_current_sha(root, op['path']) != op['after_sha256'] for op in proposal['repair_operations']):
                    fail('REPAIR_PRECONDITION_CHANGED')
            else:
                permitted = {'REPAIR_PROPOSED', 'REPAIR_AUTHORIZED'} if args[0] == 'authorize' else {'REPAIR_AUTHORIZED'}
                if record['state'] not in permitted:
                    fail('REPAIR_NOT_AUTHORIZED')
                try:
                    validate_proposal(root, pairs['--run-id'], record['proposal'])
                except RepairError as exc:
                    # Only the bound authorize runner may persist the existing expiry revocation.
                    if not (args[0] == 'authorize' and record['state'] == 'REPAIR_PROPOSED'
                            and not record['authorization_open'] and exc.code == 'REPAIR_AUTHORIZATION_EXPIRED'):
                        raise
        else:
            # A preview cannot write; execution below repeats all evidence scope checks.
            validate_evidence(json.loads(pairs['--evidence-json']))
    return 'doctor_bounded_repair'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('propose', 'authorize', 'execute', 'status', 'evidence'))
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--run-id')
    parser.add_argument('--repair-id')
    parser.add_argument('--proposal-hash')
    parser.add_argument('--evidence-json')
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        # Installed execution re-attests the entire Core toolset, not only the hook preview.
        provenance = _json(root, '.mxagile/state/core-provenance.json')
        if not isinstance(provenance, dict) or not provenance:
            fail('REPAIR_TOOL_IDENTITY_UNAVAILABLE')
        from framework_update_recovery import verify_recovery_tools
        verify_recovery_tools(root, provenance)
        if args.operation == 'status':
            result = status(root)
        elif args.operation == 'propose':
            result = propose(root, args.run_id)
        elif args.operation == 'evidence':
            result = record_evidence(root, args.run_id, args.repair_id, json.loads(args.evidence_json))
        else:
            result = globals()[args.operation](root, args.run_id, args.repair_id, args.proposal_hash)
        from project_compatibility import public_recovery_view
        print(json.dumps(public_recovery_view(result), sort_keys=True))
        return 0 if result.get('repair_result', 'PASS') == 'PASS' and result.get('audit_status') != 'UNAVAILABLE' else 2
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({'result': 'BLOCKED', 'code': getattr(exc, 'code', type(exc).__name__)}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
