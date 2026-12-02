"""Diagnostic candidate repair, separate from Delivery and own-write inversion."""
from __future__ import annotations

import copy
import contextvars
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import uuid

import doctor_repair as repair
import bounded_authorization as authorization
from projection_io import atomic_replace, safe_path
import project_compatibility as compatibility

OPERATIONS = {'UPDATE_DIAGNOSED_SOURCE', 'UPDATE_DIAGNOSED_RESOLUTION_TARGET',
              'CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET'}
ARTIFACTS = {'requirement', 'spec', 'task', 'decision', 'finding', 'page',
             'verification-scenario', 'test-contract', 'verification-plan'}
CONTEXT_PATHS = ('planning/mission/mission-state.yaml', 'planning/lifecycle/process-state.yaml',
                 'planning/execution-waves.md', '.concord/context-epoch.yaml',
                 '.mxagile/migration/state.yaml', 'mxagile-project.yaml',
                 '.mxagile/policies/project-compatibility.md', '.mxagile/policies/verification-scenario.md')
RECOVERY_BLOCKERS = {'DOCTOR_BLOCKED', 'CONTRACT_MIGRATION_REQUIRED', 'CONTRACT_MIGRATION_PENDING',
                     'CONTEXT_STALE_AFTER_UPDATE', 'CANONICAL_REPAIR_INCOMPLETE',
                     'EPOCH_CHECKPOINT_TIMEZONE_MIGRATION_REQUIRED',
                     'AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', 'CONTEXT_STALE_AFTER_HUMAN_RESOLUTION'}
STAGING_ROOT = '.mxagile/state/runs/diagnostic-repair-candidates'
_HOST_REQUEST = contextvars.ContextVar('diagnostic_repair_host_request', default=None)
_HOST_REQUEST_SEAL = object()


def _bind_host_request(request):
    return (request, tuple(vars(request).items()), _HOST_REQUEST_SEAL) if request is not None else None


def exact_path(root, relative):
    if (not isinstance(relative, str) or relative != PurePosixPath(relative).as_posix()
            or any(c in relative for c in ('\\', ':', '%', '#'))
            or relative.endswith('/') or any(p in ('', '.', '..') for p in relative.split('/'))
            or (compatibility.contract_for(relative) or ('',))[0] not in ARTIFACTS):
        repair.fail('REPAIR_SCOPE_VIOLATION')
    try:
        return safe_path(root, relative)
    except ValueError:
        repair.fail('REPAIR_SCOPE_VIOLATION')


def current_hash(root, relative):
    path = exact_path(root, relative)
    if not path.exists():
        return 'ABSENT'
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > repair.MAX_BYTES:
        repair.fail('REPAIR_SCOPE_VIOLATION')
    return repair.sha(path.read_bytes())


def context(root):
    repair._git_operation(root)
    facts = repair.guard.load_project_facts(root)
    binding = repair._binding(root)
    saved = facts.canonical_repair
    facts.canonical_repair = {}
    findings, _, _ = repair.guard._base_checks(facts, binding)
    facts.canonical_repair = saved
    if (facts.doctor_compatibility != 'BLOCKED' or facts.load_issues
            or any(f['disposition'] != 'advisory' and f['code'] not in RECOVERY_BLOCKERS for f in findings)):
        repair.fail('REPAIR_RECOVERY_CONTEXT_BLOCKED')
    return binding, facts.doctor_report


def candidate_inventory(directory):
    directory = Path(directory).absolute()
    safe_path(Path(directory.anchor), directory.relative_to(directory.anchor).as_posix())
    if not directory.is_dir():
        repair.fail('REPAIR_CANDIDATE_INVALID')
    files = {}
    for path in directory.rglob('*'):
        relative = path.relative_to(directory).as_posix()
        safe_path(directory, relative)
        if path.is_dir():
            continue
        if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > repair.MAX_BYTES:
            repair.fail('REPAIR_CANDIDATE_INVALID')
        if relative.casefold() in {p.casefold() for p in files}:
            repair.fail('REPAIR_SCOPE_VIOLATION')
        files[relative] = path.read_bytes()
        if len(files) > repair.MAX_PATHS:
            repair.fail('REPAIR_SCOPE_VIOLATION')
    if not files:
        repair.fail('REPAIR_CANDIDATE_INVALID')
    return directory, files


def identity(relative, raw):
    try:
        value = compatibility.load_yaml(raw.decode('utf-8-sig'))
    except (UnicodeError, ValueError, compatibility.yaml.YAMLError):
        repair.fail('REPAIR_CANDIDATE_INVALID')
    if not isinstance(value, dict):
        repair.fail('REPAIR_CANDIDATE_INVALID')
    kind = compatibility.contract_for(relative)[0]
    key = {'page': 'page_id', 'verification-scenario': 'scenario_id'}.get(kind, 'ID')
    return value.get(key), value


def protected_candidate(root, relative, before, after):
    entity, value = identity(relative, after)
    if not compatibility.prevalidate_canonical_write(root, relative, after)['valid']:
        repair.fail('REPAIR_CANDIDATE_INVALID')
    if compatibility.raw_schema_errors(relative, value):
        repair.fail('REPAIR_CANDIDATE_INVALID')
    protected = compatibility.protected_values(value)
    if before is not None:
        try:
            _, previous = identity(relative, before)
        except repair.RepairError:
            repair.fail('REPAIR_BEFORE_IDENTITY_UNAVAILABLE')
        if compatibility.protected_values(previous) != protected:
            repair.fail('REPAIR_PROTECTED_VALUES_CHANGED')
    elif any(path[-1].lower() != 'id' and val not in ('draft', 'proposed', 'pending', None)
             for path, val in protected.items()):
        repair.fail('REPAIR_PROTECTED_VALUES_CHANGED')
    # No evidence production/promotion: only existing references, with their real hashes.
    def evidence(node, old):
        if isinstance(node, dict):
            old = old if isinstance(old, dict) else {}
            for key, child in node.items():
                if key in {'actual_evidence', 'verification_result', 'parity_result', 'claim_provenance'}:
                    if child != old.get(key):
                        repair.fail('REPAIR_EVIDENCE_AUTHORITY_UNAVAILABLE')
                if key == 'identity_evidence':
                    if (not isinstance(child, dict) or not isinstance(child.get('path'), str)
                            or compatibility.safe_file(root, child['path']) is None
                            or compatibility.digest(safe_path(root, child['path']).read_bytes()) != child.get('sha256')):
                        repair.fail('REPAIR_EVIDENCE_AUTHORITY_UNAVAILABLE')
                evidence(child, old.get(key))
        elif isinstance(node, list):
            old = old if isinstance(old, list) else []
            for index, child in enumerate(node):
                evidence(child, old[index] if index < len(old) else None)
    evidence(value, previous if before is not None else None)
    return entity


def build_plan(root, directory, files):
    root = Path(root).resolve()
    binding, report = context(root)
    allowed = {}
    blocked = set()
    for finding in report['diagnostics']:
        if not finding.get('blocking'):
            continue
        source = finding.get('source_path')
        target = finding.get('resolution_target')
        if finding.get('repairability') != 'AGENT_REPAIRABLE' or finding.get('category') in {'REFERENCE_AMBIGUOUS', 'DUPLICATE_ID', 'AUTHORITY_CONFLICT'}:
            blocked.update(p for p in (source, target) if isinstance(p, str))
            continue
        for relative in dict.fromkeys(p for p in (source, target) if isinstance(p, str)):
            try:
                exact_path(root, relative)
            except repair.RepairError:
                continue  # Hints and fragments never confer file authority.
            if relative == source and current_hash(root, relative) == 'ABSENT' and relative != target:
                continue
            allowed.setdefault(relative, []).append(finding)
    operations = []
    for relative, after in sorted(files.items()):
        path = exact_path(root, relative)
        if relative not in allowed or relative in blocked or path == directory / relative:
            repair.fail('REPAIR_SCOPE_VIOLATION')
        before_hash = current_hash(root, relative)
        before = path.read_bytes() if before_hash != 'ABSENT' else None
        findings = allowed[relative]
        is_source = before is not None and any(d.get('source_path') == relative for d in findings)
        operation = ('UPDATE_DIAGNOSED_SOURCE' if is_source else
                     'CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET' if before is None else 'UPDATE_DIAGNOSED_RESOLUTION_TARGET')
        expected_ids = {d.get('resolution_artifact_id') for d in findings if d.get('resolution_target') == relative}
        expected_ids.discard(None)
        if before is not None:
            old_id, _ = identity(relative, before)
            expected_ids.add(old_id)
        if not expected_ids:
            expected_ids.add(PurePosixPath(relative).stem)
        entity = protected_candidate(root, relative, before, after)
        if len(expected_ids) != 1 or entity not in expected_ids or not isinstance(entity, str):
            repair.fail('REPAIR_ARTIFACT_ID_MISMATCH')
        if before_hash == repair.sha(after):
            repair.fail('REPAIR_CANDIDATE_UNCHANGED')
        operations.append({'path': relative, 'entity_id': entity, 'operation': operation,
            'before_sha256': before_hash, 'after_sha256': repair.sha(after),
            'before_content_b64': repair.encode(before or b''), 'after_content_b64': repair.encode(after),
            'diagnostic_ids': sorted(d['diagnostic_id'] for d in findings)})
    snapshot = authorization.snapshot(root, [op['path'] for op in operations])
    value = {'schema_version': 1, 'repair_operation': 'DIAGNOSTIC_CANDIDATE_REPAIR',
        'identity': repair.identity(root), 'binding': binding, 'state_binding': snapshot,
        'context_hashes': {p: authorization.file_hash(root, p) for p in CONTEXT_PATHS},
        'contract': compatibility.contract_snapshot(root), 'source_fingerprint': report['source_fingerprint'],
        'doctor_before': copy.deepcopy(report), 'candidate_dir': str(directory),
        'candidate_hashes': {p: repair.sha(raw) for p, raw in sorted(files.items())},
        'affected_paths': [op['path'] for op in operations], 'repair_operations': operations,
        'doctor_finding_id': sorted({d for op in operations for d in op['diagnostic_ids']}),
        'forbidden_paths': ['ALL_OTHER_PROJECT_PATHS', 'GIT_INDEX', 'MODEL_MUTATION'], 'one_shot': True}
    value['plan_hash'] = repair.sha(json.dumps(value, sort_keys=True).encode())
    return value


def _staging_directory(root, run_id, request_hash):
    record = repair.status(root)
    retired = record.get('interrupted_reconciliation') or record.get('maintainer_retirement', {})
    if (record.get('state') == 'REPAIR_FAILED' and record.get('audit_status') == 'RECORDED'
            and record.get('failure_code') in {'REPAIR_HOST_INTERRUPTED', 'REPAIR_OPERATOR_INTERRUPTED_RETIREMENT'}
            and record.get('proposal', {}).get('run_id') == run_id
            and retired.get('staging_request_hash') == request_hash):
        generation = repair.sha((request_hash + ':' + record['proposal']['proposal_hash']).encode())
    else:
        generation = request_hash
    return safe_path(root, f'{STAGING_ROOT}/{run_id}/STAGE-{generation[:32]}')


def staging_record(root, directory, *, allow_expired=False):
    parent = safe_path(root, STAGING_ROOT)
    if not directory.is_relative_to(parent):
        return None  # Existing externally supplied candidates confer no staging write authority.
    relative = directory.relative_to(parent)
    if len(relative.parts) != 2 or not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', relative.parts[0]) or not re.fullmatch(r'STAGE-[a-f0-9]{32}', relative.parts[1]):
        repair.fail('REPAIR_STAGING_INVALID')
    path = safe_path(root, directory.relative_to(root).as_posix() + '.json')
    try:
        record = json.loads(path.read_bytes())
        if (record['record_hash'] != repair.sha(json.dumps({k: v for k, v in record.items() if k != 'record_hash'}, sort_keys=True).encode())
                or record['run_id'] != relative.parts[0] or record['identity'] != repair.identity(root)
                or (not allow_expired and repair.now() >= repair.parse_time(record['expiry']))):
            repair.fail('REPAIR_STAGING_INVALID')
        return record
    except (OSError, ValueError, TypeError, KeyError):
        repair.fail('REPAIR_STAGING_INVALID')


def plan(root, candidate_dir):
    root = Path(root).resolve()
    directory, files = candidate_inventory(candidate_dir)
    value = build_plan(root, directory, files)
    record = staging_record(root, directory)
    if record is not None and record['plan'] != value:
        repair.fail('REPAIR_PRECONDITION_CHANGED')
    return value


def stage(root, run_id, encoded):
    root = Path(root).resolve()
    request, observed = actor(root, run_id)
    if observed.get('kind') != 'HOST_BOUND_DIAGNOSTIC_REQUEST':
        repair._run(run_id, root)
    try:
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError('duplicate staging key')
                value[key] = item
            return value
        if not isinstance(encoded, str) or len(encoded) > repair.MAX_BYTES * 2:
            repair.fail('REPAIR_STAGING_INVALID')
        value = json.loads(encoded if encoded.lstrip().startswith('{') else repair.decode(encoded), object_pairs_hook=unique)
        if (set(value) != {'project_root', 'run_id', 'source_fingerprint', 'candidates'}
                or value['project_root'] != str(root) or value['run_id'] != run_id
                or not isinstance(value['candidates'], list) or not 1 <= len(value['candidates']) <= repair.MAX_PATHS):
            repair.fail('REPAIR_STAGING_INVALID')
        files, entries = {}, {}
        for item in value['candidates']:
            common = {'target', 'diagnostic_ids', 'schema', 'artifact_id'}
            if set(item) not in (common | {'sha256', 'content_b64'}, common | {'artifact'}):
                repair.fail('REPAIR_STAGING_INVALID')
            relative = item['target']
            exact_path(root, relative)
            if relative.casefold() in {p.casefold() for p in files}:
                repair.fail('REPAIR_SCOPE_VIOLATION')
            if 'artifact' in item:
                if not isinstance(item['artifact'], dict):
                    repair.fail('REPAIR_STAGING_INVALID')
                raw = (json.dumps(item['artifact'], ensure_ascii=False, indent=2) + '\n').encode()
            else:
                raw = repair.decode(item['content_b64'])
                if repair.sha(raw) != item['sha256']:
                    repair.fail('REPAIR_STAGING_INVALID')
            if len(raw) > repair.MAX_BYTES or compatibility.contract_for(relative)[1] != item['schema']:
                repair.fail('REPAIR_STAGING_INVALID')
            files[relative], entries[relative] = raw, item
    except (ValueError, TypeError, KeyError):
        repair.fail('REPAIR_STAGING_INVALID')
    request_hash = repair.sha(json.dumps(value, sort_keys=True).encode())
    with repair._lock(root):
        directory = _staging_directory(root, run_id, request_hash)
        active = repair.status(root)
        if active and (active['state'] not in repair.TERMINAL or active.get('audit_status') != 'RECORDED'):
            repair.fail('REPAIR_CONCURRENT_TRANSITION')
        proposed = build_plan(root, directory, files)
        if proposed['source_fingerprint'] != value['source_fingerprint']:
            repair.fail('REPAIR_PRECONDITION_CHANGED')
        for operation in proposed['repair_operations']:
            item = entries[operation['path']]
            if item['artifact_id'] != operation['entity_id'] or item['diagnostic_ids'] != operation['diagnostic_ids']:
                repair.fail('REPAIR_STAGING_INVALID')
        manifest = safe_path(root, directory.relative_to(root).as_posix() + '.json')
        if directory.exists() or manifest.exists():
            repair.fail('REPAIR_STAGING_REPLAY')
        record = {'schema_version': 1, 'run_id': run_id, 'identity': repair.identity(root),
                  'session_id': request.session_id, 'request_hash': request_hash,
                  'expiry': authorization.expiry(), 'candidate_dir': str(directory),
                  'schemas': {p: entries[p]['schema'] for p in files}, 'plan': proposed}
        record['record_hash'] = repair.sha(json.dumps(record, sort_keys=True).encode())
        directory.mkdir(parents=True, exist_ok=False)
        try:
            for relative, raw in files.items():
                path = safe_path(directory, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(safe_path(directory, relative), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
            if build_plan(root, directory, candidate_inventory(directory)[1]) != proposed:
                repair.fail('REPAIR_PRECONDITION_CHANGED')
            repair._save(root, manifest.relative_to(root).as_posix(), record)
        except Exception:
            # Only files produced by this exact request may be removed; foreign bytes remain untouched.
            for relative, raw in files.items():
                path = safe_path(directory, relative)
                if path.is_file() and path.read_bytes() == raw:
                    path.unlink()
            raise
    return {'state': 'DIAGNOSTIC_CANDIDATES_STAGED', 'run_id': run_id, 'candidate_dir': str(directory),
            'candidate_hashes': proposed['candidate_hashes'], 'plan_hash': proposed['plan_hash'],
            'request_hash': request_hash, 'delivery_authorized': False}


def staged_receipt(root, run_id, encoded):
    try:
        value = json.loads(encoded if encoded.lstrip().startswith('{') else repair.decode(encoded))
        request_hash = repair.sha(json.dumps(value, sort_keys=True).encode())
        directory = _staging_directory(root, run_id, request_hash)
        record = staging_record(root, directory)
        if record is None or record['request_hash'] != request_hash or value['project_root'] != str(Path(root).resolve()) or value['run_id'] != run_id:
            repair.fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        current = plan(root, directory)
        return {'state': 'DIAGNOSTIC_CANDIDATES_STAGED', 'run_id': run_id, 'candidate_dir': str(directory),
                'candidate_hashes': current['candidate_hashes'], 'plan_hash': current['plan_hash'],
                'request_hash': request_hash, 'delivery_authorized': False}
    except (ValueError, TypeError, KeyError):
        repair.fail('HOST_CONTROLLED_EXECUTION_REQUIRED')


def validate(root, value):
    if plan(root, value['candidate_dir']) != value:
        repair.fail('REPAIR_PRECONDITION_CHANGED')


def propose(root, run_id, candidate_dir, expected_hash):
    request, _ = actor(root, run_id)
    staged = staging_record(Path(root).resolve(), Path(candidate_dir).absolute())
    if staged is not None and (staged['run_id'] != run_id or staged['session_id'] != request.session_id):
        repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND')
    if os.environ.get('MXAGILE_RUN_ID') not in (None, '', run_id):
        repair.fail('REPAIR_RUN_NOT_ATTESTED')
    with repair._lock(root):
        active = repair.status(root)
        if active and (active['state'] not in repair.TERMINAL or active.get('audit_status') != 'RECORDED'):
            repair.fail('REPAIR_CONCURRENT_TRANSITION')
        value = plan(root, candidate_dir)
        if value['plan_hash'] != expected_hash:
            repair.fail('REPAIR_PRECONDITION_CHANGED')
        snapshot = value['state_binding']
        proposal = {**value, 'repair_id': 'REPAIR-' + uuid.uuid4().hex, 'run_id': run_id,
            'expiry': authorization.expiry(), 'authority': {'kind': 'BOUND_DIAGNOSTIC_REPAIR', 'plan_hash': expected_hash}}
        proposal['expires_at'] = proposal['expiry']
        proposal['proposal_hash'] = repair.sha(json.dumps(proposal, sort_keys=True).encode())
        capability = {k: snapshot[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')}
        capability.update(proposal_id=proposal['repair_id'], operation_type='DOCTOR_REPAIR', run_id=run_id,
            allowed_paths=value['affected_paths'], expected_path_hashes=snapshot['files'], desired_staged_set=[],
            forbidden_paths=value['forbidden_paths'], command_class='CANONICAL_REPAIR', commit_message='',
            authority=proposal['authority'], guard_blocker=value['doctor_finding_id'], validation_results=['SCHEMA_ID_REFERENCE_PREVALIDATED'],
            postconditions='DOCTOR_FINDINGS_CLEARED_NO_NEW_BLOCKER', expiry=proposal['expiry'], one_shot=True,
            doctor_proposal_hash=proposal['proposal_hash'])
        granted = authorization.propose(root, capability)
        record = {'schema_version': 1, 'proposal': proposal, 'capability_hash': granted['proposal_hash'],
                  'authorization_open': False, 'audit_status': 'RECORDED', 'transitions': []}
        repair._transition(root, record, 'REPAIR_PROPOSED')
        return record


def validator(root, record):
    proposal = record['proposal']
    def check(value):
        if value.get('doctor_proposal_hash') != proposal['proposal_hash'] or value.get('authority') != proposal['authority']:
            repair.fail('REPAIR_SCOPE_VIOLATION')
        original = {k: v for k, v in proposal.items() if k not in {'repair_id', 'run_id', 'expiry', 'expires_at', 'authority', 'proposal_hash'}}
        validate(root, original)
    return check


def actor(root, run_id):
    from execution_identity import ExecutionIdentity, IdentityRequest, resolve_identity, summary
    proof = repair._EXECUTION_IDENTITY.get()
    if proof is not None:
        if (type(proof) is not ExecutionIdentity or resolve_identity(proof.request, lambda request: proof) is None
                or proof.execution_role != 'MAIN' or proof.request.project_root != str(Path(root).resolve())
                or proof.request.run_id != run_id):
            repair.fail('REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED')
        return proof.request, summary(proof)
    binding = _HOST_REQUEST.get()
    if type(binding) is not tuple or len(binding) != 3 or binding[2] is not _HOST_REQUEST_SEAL:
        repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND')
    request, fields, _ = binding
    if (type(request) is not IdentityRequest or tuple(vars(request).items()) != fields
            or request.project_root != str(Path(root).resolve()) or request.run_id != run_id
            or run_id != (os.environ.get('MXAGILE_RUN_ID') or repair.technical_run(root, request.session_id))):
        repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND')
    return request, {'kind': 'HOST_BOUND_DIAGNOSTIC_REQUEST', 'session_id': request.session_id,
                     'tool_use_id': request.tool_use_id, 'arguments_sha256': request.arguments_sha256,
                     'execution_role': 'UNKNOWN'}


def authorize(root, record):
    request, observed = actor(root, record['proposal']['run_id'])
    check = validator(root, record)
    approval = authorization.DiagnosticRepairApproval(record['proposal']['repair_id'], record['capability_hash'], request)
    authorization.grant_diagnostic_repair(root, approval.proposal_id, approval, check)
    record['authorizing_actor'] = observed
    record['authorization_open'] = True
    repair._transition(root, record, 'REPAIR_AUTHORIZED')
    if record['audit_status'] != 'RECORDED':
        repair.fail('REPAIR_AUDIT_UNAVAILABLE')
    return record


def rollback(root, written):
    conflicts = []
    for op in reversed(written):
        try:
            if current_hash(root, op['path']) != op['after_sha256']:
                conflicts.append(op['path'])
            elif op['before_sha256'] == 'ABSENT':
                exact_path(root, op['path']).unlink()
            else:
                atomic_replace(exact_path(root, op['path']), repair.decode(op['before_content_b64']))
        except (ValueError, OSError):
            conflicts.append(op['path'])
    return conflicts


def execute(root, record):
    with repair._lock(root):
        stored = repair.status(root)
        if (stored != record or record['state'] != 'REPAIR_AUTHORIZED' or not record['authorization_open']
                or record['audit_status'] != 'RECORDED'):
            repair.fail('REPAIR_NOT_AUTHORIZED')
        proposal = record['proposal']
        _, observed = actor(root, proposal['run_id'])
        if observed != record.get('authorizing_actor'):
            repair.fail('REPAIR_EXECUTION_IDENTITY_NOT_ATTESTED')
        try:
            lease = authorization.consume(root, proposal['repair_id'], record['capability_hash'], validator(root, record))
        except Exception as exc:
            repair._revoke(root, record, exc)
            repair.fail('REPAIR_PRECONDITION_CHANGED')
        written = []
        try:
            repair._transition(root, record, 'REPAIR_EXECUTING')
            if record['audit_status'] != 'RECORDED':
                repair.fail('REPAIR_AUDIT_UNAVAILABLE')
            for op in proposal['repair_operations']:
                if (current_hash(root, op['path']) != op['before_sha256']
                        or authorization.snapshot(root, proposal['affected_paths'])['staged_set'] != proposal['state_binding']['staged_set']
                        or repair.identity(root) != proposal['identity']):
                    repair.fail('REPAIR_PRECONDITION_CHANGED')
                path = exact_path(root, op['path'])
                raw = repair.decode(op['after_content_b64'])
                if repair.sha(raw) != op['after_sha256']:
                    repair.fail('REPAIR_SCOPE_VIOLATION')
                if op['operation'] == 'CREATE_MISSING_DIAGNOSED_RESOLUTION_TARGET':
                    path.parent.mkdir(parents=True, exist_ok=True)
                    exact_path(root, op['path'])
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    written.append(op)
                    with os.fdopen(fd, 'wb') as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                elif op['operation'] in OPERATIONS:
                    atomic_replace(path, raw)
                    written.append(op)
                else:
                    repair.fail('REPAIR_SCOPE_VIOLATION')
            record['authorization_open'] = False
            repair._transition(root, record, 'DOCTOR_RECHECK_REQUIRED')
            after = repair.doctor(root)
            before_blockers, after_blockers = repair._blocking(proposal['doctor_before']), repair._blocking(after)
            after_binding = authorization.snapshot(root, proposal['affected_paths'])
            if (set(proposal['doctor_finding_id']) & after_blockers.keys()
                    or after_blockers.keys() - before_blockers.keys()
                    or any(current_hash(root, op['path']) != op['after_sha256'] for op in written)
                    or repair.identity(root) != proposal['identity']
                    or compatibility.contract_snapshot(root) != proposal['contract']
                    or any(after_binding[k] != proposal['state_binding'][k]
                           for k in ('framework_authority', 'git_configuration', 'context_epoch'))
                    or {p: authorization.file_hash(root, p) for p in CONTEXT_PATHS} != proposal['context_hashes']):
                repair.fail('REPAIR_POSTCHECK_FAILED')
            record.update(repair_result='PASS', doctor_after=after, changed_artifacts=copy.deepcopy(written),
                          project_state='DOCTOR_BLOCKED' if after_blockers else 'NORMAL_CONTROL_PLANE_STATE')
            repair._transition(root, record, 'REPAIR_VERIFIED')
            if record['audit_status'] != 'RECORDED':
                repair.fail('REPAIR_AUDIT_UNAVAILABLE')
        except Exception as exc:
            conflicts = rollback(root, written)
            record.update(authorization_open=False, repair_result='FAILED', project_state='DOCTOR_BLOCKED',
                          failure_code=getattr(exc, 'code', type(exc).__name__),
                          rollback={'result': 'INCOMPLETE' if conflicts else 'COMPLETED', 'conflicting_paths': conflicts})
            repair._transition(root, record, 'REPAIR_INCOMPLETE' if conflicts else 'REPAIR_FAILED')
        finally:
            record['authorization_open'] = False
            authorization.finish(root, proposal['repair_id'], lease['lease_id'], record.get('repair_result'),
                                 complete=record.get('repair_result') == 'PASS' and record.get('audit_status') == 'RECORDED',
                                 incomplete=record.get('state') == 'REPAIR_INCOMPLETE')
            repair._save(root, repair.STATE_PATH, record)
            repair._receipt(root, record)
        return record


def controlled_call(root, args, *, payload=None):
    if not args or args[0] != 'repair':
        repair.fail('REPAIR_SCOPE_VIOLATION')
    flags = args[1:]
    if '--stage' in flags:
        if flags.count('--stage') != 1:
            repair.fail('REPAIR_SCOPE_VIOLATION')
        selectors = [x for x in flags if x != '--stage']
        if len(selectors) != 8:
            repair.fail('REPAIR_SCOPE_VIOLATION')
        pairs = dict(zip(selectors[::2], selectors[1::2]))
        if (len(pairs) != 4 or set(pairs) != {'--project-root', '--run-id', '--format', '--staging-request'}
                or pairs['--format'] != 'json' or not Path(pairs['--project-root']).is_absolute()
                or Path(pairs['--project-root']).resolve() != root):
            repair.fail('REPAIR_SCOPE_VIOLATION')
        from execution_identity import identity_request
        request = identity_request(root, pairs['--run-id'], payload) if isinstance(payload, dict) else None
        if request is not None:
            host_run = os.environ.get('MXAGILE_RUN_ID', '')
            if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', host_run):
                host_run = repair.technical_run(root, request.session_id)
            if request.run_id != host_run or request.tool_name not in {'Bash', 'powershell', 'functions.powershell', 'run_in_terminal'}:
                repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND')
        token = _HOST_REQUEST.set(_bind_host_request(request))
        try:
            stage(root, pairs['--run-id'], pairs['--staging-request'])
        finally:
            _HOST_REQUEST.reset(token)
        return 'doctor_bounded_repair'
    action = [x for x in flags if x in {'--apply', '--dry-run'}]
    if len(action) != 1:
        repair.fail('REPAIR_SCOPE_VIOLATION')
    pairs_list = [x for x in flags if x not in {'--apply', '--dry-run'}]
    if len(pairs_list) % 2:
        repair.fail('REPAIR_SCOPE_VIOLATION')
    pairs = dict(zip(pairs_list[::2], pairs_list[1::2]))
    required = {'--project-root', '--candidate-dir', '--format'}
    if action != ['--dry-run']:
        required |= {'--run-id', '--plan-hash'}
    if (len(pairs) * 2 != len(pairs_list) or set(pairs) != required or pairs['--format'] != 'json'
            or not Path(pairs['--project-root']).is_absolute() or Path(pairs['--project-root']).resolve() != root
            or not Path(pairs['--candidate-dir']).is_absolute()):
        repair.fail('REPAIR_SCOPE_VIOLATION')
    if action == ['--dry-run']:
        plan(root, pairs['--candidate-dir'])
    else:
        from execution_identity import identity_request
        request = identity_request(root, pairs['--run-id'], payload) if isinstance(payload, dict) else None
        if request is not None:
            if request.tool_name not in {'Bash', 'powershell', 'functions.powershell', 'run_in_terminal'}:
                repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND')
            host_run = os.environ.get('MXAGILE_RUN_ID', '')
            if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', host_run):
                host_run = repair.technical_run(root, request.session_id)
            if request.run_id != host_run:
                repair.fail('REPAIR_HOST_REQUEST_NOT_BOUND', 'run differs from native host request')
        token = _HOST_REQUEST.set(_bind_host_request(request))
        try:
            actor(root, pairs['--run-id'])
            record = propose(root, pairs['--run-id'], pairs['--candidate-dir'], pairs['--plan-hash'])
            try:
                record = authorize(root, record)
            except Exception as exc:
                repair._revoke(root, record, exc)
                raise
            result = execute(root, record)
            if result.get('repair_result') != 'PASS':
                repair.fail(result.get('failure_code', 'REPAIR_FAILED'))
        finally:
            _HOST_REQUEST.reset(token)
    return 'doctor_bounded_repair'


def applied_receipt(root, run_id, expected_hash, candidate_dir):
    """The trusted host already executed; the shell facade never acquires authority."""
    record = repair.status(root)
    proposal = record.get('proposal', {})
    if (record.get('state') != 'REPAIR_VERIFIED' or record.get('audit_status') != 'RECORDED'
            or proposal.get('repair_operation') != 'DIAGNOSTIC_CANDIDATE_REPAIR'
            or proposal.get('run_id') != run_id or proposal.get('plan_hash') != expected_hash
            or proposal.get('candidate_dir') != str(Path(candidate_dir).absolute())
            or repair.identity(root) != proposal['identity']
            or any(current_hash(root, op['path']) != op['after_sha256'] for op in proposal['repair_operations'])):
        repair.fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
    return record
