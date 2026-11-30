"""Main-only wave closure: verified product commit, prospective lifecycle commit, publication."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid

import yaml
import head_transition as head
import bounded_authorization as auth
from projection_io import atomic_replace, safe_path
from run_events import _FileLock

STORE = '.mxagile/state/runs/commit-finalizations'
BOUNDARY = 'COMMIT_METADATA_COMPLETE'
_SCOPE = ContextVar('wave_finalization_scope', default=None)


def fail(code):
    raise ValueError(code)


def _git(root, *args, data=None, index=None, check=True, env=None):
    if any(name in os.environ for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE',
                                           'GIT_COMMON_DIR', 'GIT_NAMESPACE',
                                           'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES')):
        fail('CF_UNBOUND_GIT_ENVIRONMENT')
    selected = dict(os.environ)
    selected.update(env or {})
    if index is not None:
        selected['GIT_INDEX_FILE'] = str(index)
    result = subprocess.run(['git', '-C', str(root), *args], input=data,
                            capture_output=True, env=selected, timeout=300)
    if check and result.returncode:
        fail('CF_GIT_FAILED:' + result.stderr.decode(errors='replace')[-2000:])
    return result


def _value(root, *args, **kwargs):
    return _git(root, *args, **kwargs).stdout.decode().strip()


def _path(root, identifier):
    if not re.fullmatch(r'CF-[a-f0-9]{32}', identifier or ''):
        fail('CF_IDENTIFIER_INVALID')
    return safe_path(root, STORE + '/' + identifier + '.json')


def _save(root, record, stage=None):
    if stage:
        record['stage'] = stage
        record.setdefault('history', []).append(stage)
        record.setdefault('events', []).append({'stage': stage, 'timestamp': auth.now().isoformat()})
    record['updated_at'] = auth.now().isoformat()
    path = _path(root, record['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_replace(path, json.dumps(record, sort_keys=True).encode())


def load(root, identifier):
    record = json.loads(_path(root, identifier).read_text())
    if record.get('root') != str(Path(root).resolve()) or record.get('id') != identifier:
        fail('CF_BINDING_INVALID')
    proposal = record['proposal']
    lease = auth.load(root, record['proposal_id'])
    if (lease['proposal'] != proposal or lease['proposal_hash'] != record['proposal_hash']
            or auth.digest(proposal) != record['proposal_hash']
            or set(record['targets']) != set(proposal['allowed_paths'])
            or set(record['originals']) != set(proposal['allowed_paths'])
            or record['base']['head'] != proposal['HEAD'] or record['run_id'] != proposal['run_id']
            or record['base']['git_dir'] != proposal['repository']
            or record['base']['branch'] != proposal['branch'] or record['base']['project_root'] != proposal['worktree']
            or auth.digest(bytes.fromhex(record['index_before'])) != proposal['state_binding']['staged_set']
            or auth.digest(record['product']) != proposal['validation_results']['product_record_hash']
            or record['product']['transition_id'] != proposal['validation_results']['product_transition_id']
            or record['product']['known_commits'] != proposal['validation_results']['required_product_notes']
            or any(auth.digest(base64.b64decode(v)) != proposal['target_hashes'].get(p)
                   for p, v in record['targets'].items())
            or any(auth.digest(base64.b64decode(v)) != proposal['expected_path_hashes'].get(p)
                   for p, v in record['originals'].items())):
        fail('CF_APPROVED_SNAPSHOT_DRIFT')
    return record


def pending(root):
    directory = safe_path(root, STORE)
    if not directory.exists():
        return False
    try:
        return any(load(root, p.stem)['stage'] not in {'COMPLETED', 'REVOKED'} for p in directory.glob('CF-*.json'))
    except (ValueError, OSError, KeyError):
        return True


def completed_metadata_degraded(root, current_head=None):
    directory = safe_path(root, STORE)
    if not directory.exists():
        return False
    current_head = current_head or _value(root, 'rev-parse', 'HEAD')
    for path in directory.glob('CF-*.json'):
        record = load(root, path.stem)
        if record['stage'] == 'COMPLETED' and record.get('closure_sha') == current_head and not _notes_verified(root, record):
            return True
    return False


def owned_scope(root):
    scope = _SCOPE.get()
    return bool(scope and scope[0] == str(Path(root).resolve()))


@contextmanager
def _scope(root, actor):
    from execution_identity import ExecutionIdentity
    if type(actor) is not ExecutionIdentity or actor.execution_role != 'MAIN':
        fail('CF_MAIN_REQUIRED')
    token = _SCOPE.set((str(Path(root).resolve()), actor))
    try:
        yield
    finally:
        _SCOPE.reset(token)


def _document_errors(relative, document):
    from project_compatibility import canonical_write_contract, schema_validator, SCHEMA_ROOT, projected_for_validation
    contract = canonical_write_contract(relative)
    if not contract:
        return ['SCHEMA_UNAVAILABLE']
    schema = 'implementation-checklist' if contract[0] == 'checklist' else contract[0]
    return list(schema_validator(SCHEMA_ROOT / (schema + '.schema.json')).iter_errors(
        projected_for_validation(relative, document)))


def _lease_result(lease):
    return next((event.get('result') or {} for event in reversed(lease.get('audit', []))
                 if event.get('state') == 'CONSUMED'), {})


def _document(root, relative):
    path = safe_path(root, relative)
    from project_compatibility import load_yaml
    document = load_yaml(path.read_text(encoding='utf-8-sig'))
    if not isinstance(document, dict) or _document_errors(relative, document):
        fail('CF_DOCUMENT_INVALID:' + relative)
    return document


def _task_documents(root, wave):
    from project_compatibility import assignment
    for path in sorted((root / 'planning/tasks').glob('*.yml')):
        relative = path.relative_to(root).as_posix()
        task = _document(root, relative)
        if assignment(root, task, {wave})[1] == wave:
            yield relative, task, [task]
    relative = f'planning/checklists/{wave}-implementation-checklist.yaml'
    if not safe_path(root, relative).is_file():
        return
    checklist = _document(root, relative)
    if checklist.get('wave_id', checklist.get('wave')) != wave:
        fail('CF_CHECKLIST_WAVE_MISMATCH')
    items = checklist.get('tasks', checklist.get('items'))
    if not isinstance(items, list) or not items or any(not isinstance(i, dict) for i in items):
        fail('CF_CHECKLIST_INVALID')
    yield relative, checklist, items


def pending_commit_tasks(root, wave):
    result, non_metadata = set(), set()
    for _, _, items in _task_documents(root, wave):
        for item in items:
            status = item.get('status', 'pending')
            if status in {'done', 'deferred'}:
                continue
            identifier = item.get('ID', item.get('id'))
            if (item.get('completion_boundary') == BOUNDARY and item.get('type') in {None, 'other'}
                    and status in {'pending', 'in_progress'}):
                result.add(identifier)
            else:
                non_metadata.add(identifier)
    # Mirrored IDs must not hide unfinished ordinary work in another artifact.
    return result - non_metadata


def completion_required(root, wave):
    record = head.status(root)
    if record.get('operation') == 'commit' and record.get('wave_id') == wave:
        return True
    return any(item.get('completion_boundary') == BOUNDARY
               for _, _, items in _task_documents(root, wave) for item in items)


def publication_authorized(root):
    if not owned_scope(root):
        return False
    for path in safe_path(root, STORE).glob('CF-*.json'):
        record = load(root, path.stem)
        if record['stage'] == 'PUBLICATION_READY' and record['run_id'] == _SCOPE.get()[1].request.run_id:
            lease = auth.load(root, record['proposal_id'])
            return (lease['state'] in {'EXECUTING', 'INCOMPLETE'}
                    and lease.get('lease_id') == record.get('lease_id') and _notes_verified(root, record))
    return False


def task_completion_requires_finalization(relative, before, after):
    if not (relative.startswith('planning/tasks/') or relative.startswith('planning/checklists/')):
        return False
    def items(document):
        if not isinstance(document, dict):
            return {}
        values = [document] if relative.startswith('planning/tasks/') else document.get('tasks', document.get('items', []))
        return {item.get('ID', item.get('id')): item for item in values if isinstance(item, dict)}
    previous, proposed = items(before), items(after)
    for identifier, item in proposed.items():
        old = previous.get(identifier, {})
        if (item.get('completion_boundary') == BOUNDARY and item.get('status') == 'done'
                and (old.get('completion_boundary') != BOUNDARY or old.get('status') != 'done')):
            return True
    return any(item.get('completion_boundary') == BOUNDARY and item.get('status', 'pending') != 'done'
               and proposed.get(identifier, {}).get('completion_boundary') != BOUNDARY
               for identifier, item in previous.items())


def implementation_terminal(root, wave):
    observed = False
    for _, _, items in _task_documents(root, wave):
        observed = True
        for item in items:
            status = item.get('status', 'pending')
            if status in {'done', 'deferred'}:
                continue
            if (item.get('completion_boundary') != BOUNDARY or item.get('type') not in {None, 'other'}
                    or status not in {'pending', 'in_progress'}):
                return False
    return observed


def _targets(root):
    facts = head.guard.load_project_facts(root)
    bounded = getattr(facts, 'bounded_operation', {})
    if (owned_scope(root) and bounded.get('proposal', {}).get('operation_type') == 'MAIN_WAVE_FINALIZATION'
            and bounded['proposal'].get('run_id') == _SCOPE.get()[1].request.run_id):
        facts.bounded_operation = {}
    verdict = head.guard.delivery_authorization(facts, 'CONTROLLED_MUTATION', require_implementing=False)
    if verdict['verdict'] != 'pass':
        fail('|'.join(f['code'] for f in verdict['must_findings']))
    mission = copy.deepcopy(facts.mission)
    wave = mission['active_wave']
    process = copy.deepcopy(facts.process_state)
    current = process['waves'][wave]
    if current['phase'] != 'verifying':
        fail('CF_VERIFIED_WAVE_REQUIRED')
    gates = copy.deepcopy(current['gates'])
    for result in gates.values():
        result['evidence_references'] = result.get('evidence', {}).get('references', [])
    for name in ('quality_gate', 'ui_verification', 'acceptance_gate'):
        if gates.get(name, {}).get('result') != 'passed' or not gates[name].get('evidence_references'):
            fail('CF_EXIT_GATE_INCOMPLETE:' + name)
    gate = head.guard.can_transition(facts, {'mission_id': mission['mission_id'], 'wave_id': wave,
        'target_phase': 'done', 'gate_results': gates, 'commit_finalization': True})
    findings = [f['code'] for f in gate['must_findings']
                if f['code'] not in {'IMPLEMENTATION_NOT_COMPLETE', 'CANONICAL_FINALIZATION_REQUIRED'}]
    if findings:
        fail('|'.join(findings))
    targets = {}
    closing = set()
    for relative, document, items in _task_documents(root, wave):
        changed = False
        for item in items:
            status = item.get('status', 'pending')
            if status in {'done', 'deferred'}:
                continue
            if (item.get('completion_boundary') != BOUNDARY or item.get('type') not in {None, 'other'}
                    or status not in {'pending', 'in_progress'}):
                fail('CF_ORDINARY_TASK_INCOMPLETE')
            identity = item.get('ID', item.get('id'))
            if not isinstance(identity, str) or not identity:
                fail('CF_TASK_ID_REQUIRED')
            closing.add(identity)
            item['status'] = 'done'
            changed = True
        if changed:
            targets[relative] = document
    current['phase'] = 'done'
    targets['planning/lifecycle/process-state.yaml'] = process
    scope = mission.get('waves_in_scope', [wave])
    if all(process['waves'].get(w, {}).get('phase') == 'done' for w in scope):
        criteria = mission['criteria']['lifecycle_derived']
        derived = {'implementation', 'verification', 'acceptance'}
        for key, criterion in criteria.items():
            if criterion.get('required') and criterion.get('status') != 'complete':
                if key not in derived:
                    fail('CF_MISSION_CRITERION_INCOMPLETE:' + key)
                criterion['status'] = 'complete'
        if any(i.get('status') not in {'complete', 'deferred'} or (i.get('required') and i.get('status') != 'complete')
               for i in mission['criteria'].get('additional', [])):
            fail('CF_ADDITIONAL_CRITERION_INCOMPLETE')
        mission.setdefault('progress', {})['mission'] = 'complete'
    targets['planning/mission/mission-state.yaml'] = mission
    if any(_document_errors(p, d) for p, d in targets.items()):
        fail('CF_TARGET_SCHEMA_INVALID')
    return facts, {p: yaml.safe_dump(d, sort_keys=False).encode() for p, d in targets.items()}


def _clean(root):
    if _value(root, 'status', '--porcelain', '--untracked-files=all'):
        fail('CF_PREEXISTING_WORKTREE_CHANGES')
    if head.unsettled(root):
        fail('CF_GIT_OPERATION_IN_PROGRESS')


def _product(root, identifier):
    record = head.status(root)
    if (record.get('transition_id') != identifier or record.get('operation') != 'commit'
            or record.get('state') != 'COMPLETED' or not record.get('post_verified')):
        fail('CF_PRODUCT_COMMIT_INCOMPLETE')
    lease = auth.load(root, record['proposal']['proposal_id'])
    if (lease.get('state') != 'CONSUMED' or lease.get('lease_id') != record.get('lease_id')
            or lease.get('proposal') != record['proposal'] or lease['proposal_hash'] != auth.digest(record['proposal'])
            or record['proposal'].get('worktree') != str(root)):
        fail('CF_PRODUCT_LEASE_INVALID')
    if head.identity(root) != record['post_identity'] or not head._checkpoint_written(root, record):
        fail('CF_PRODUCT_HEAD_EPOCH_INVALID')
    if record.get('mpr') and any(i['state'] != 'NOTE_VALID' for i in head.note_inventory(root, record['known_commits'])):
        fail('CF_PRODUCT_METADATA_INCOMPLETE')
    return record


def prepare(root, product_transition_id, run_id):
    root = Path(root).resolve()
    if pending(root):
        fail('CF_FINALIZATION_ALREADY_PENDING')
    _clean(root)
    product = _product(root, product_transition_id)
    facts, targets = _targets(root)
    for path in sorted(targets):
        head._blob_for_path(root, path)
    snapshot = auth.snapshot(root, sorted(targets))
    proposal = {'proposal_id': 'BOP-' + uuid.uuid4().hex, 'operation_type': 'MAIN_WAVE_FINALIZATION',
        **{k: snapshot[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')},
        'allowed_paths': sorted(targets), 'expected_path_hashes': snapshot['files'],
        'desired_staged_set': sorted(targets), 'forbidden_paths': ['PRODUCT_WRITES', 'PUSH', 'OTHER_NOTES_REFS'],
        'command_class': 'VERIFIED_WAVE_CLOSE', 'commit_message': f'chore: finalize {facts.mission["active_wave"]} lifecycle\n\nProduct-commit: {snapshot["HEAD"]}\n',
        'authority': 'ATTESTED_MAIN_AND_EXPLICIT_SCOPE_APPROVAL', 'guard_blocker': 'POST_COMMIT_LIFECYCLE_PERSISTENCE',
        'validation_results': {'product_transition_id': product_transition_id, 'product_sha': snapshot['HEAD'],
                               'required_product_notes': product['known_commits'], 'product_record_hash': auth.digest(product)},
        'postconditions': ['EXACT_SHA_NOTES', 'HEAD_EQUALS_EPOCH', 'DONE_AFTER_METADATA', 'CLEAN_WORKTREE'],
        'expiry': auth.expiry(), 'one_shot': True, 'run_id': run_id,
        'target_hashes': {p: auth.digest(v) for p, v in targets.items()}}
    authorization = auth.propose(root, proposal)
    identifier = 'CF-' + uuid.uuid4().hex
    record = {'id': identifier, 'root': str(root), 'stage': 'PREPARED', 'history': [], 'proposal_id': proposal['proposal_id'],
        'proposal_hash': authorization['proposal_hash'], 'run_id': run_id, 'base': head.identity(root),
        'mission_id': facts.mission['mission_id'], 'wave_id': facts.mission['active_wave'],
        'product': product, 'proposal': authorization['proposal'], 'epoch_before': snapshot['context_epoch'],
        'targets': {p: base64.b64encode(v).decode() for p, v in targets.items()},
        'originals': {p: base64.b64encode(safe_path(root, p).read_bytes()).decode() for p in targets},
        'index_before': head._git_bytes(root, 'ls-files', '--stage', '-z').hex()}
    _save(root, record)
    return record


def _validator(root, record, proposal):
    if proposal != record['proposal'] or proposal['operation_type'] != 'MAIN_WAVE_FINALIZATION':
        fail('CF_PROPOSAL_INVALID')
    _clean(root)
    _product(root, record['product']['transition_id'])
    _, targets = _targets(root)
    if {p: auth.digest(v) for p, v in targets.items()} != proposal['target_hashes']:
        fail('CF_TARGET_DRIFT')


def _directory(root, record, *, create=True):
    gitdir = Path(record['base']['git_dir'])
    directory = safe_path(gitdir, 'mxagile-commit-finalization/' + record['id'])
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    return directory


def _preserved(root, record):
    identity = head.identity(root)
    if any(identity[k] != record['base'][k] for k in ('project_root', 'git_dir', 'branch')):
        fail('CF_REPOSITORY_BINDING_DRIFT')
    if auth.digest(auth.git(root, 'config', '--list', '--show-origin')) != record['proposal']['state_binding']['git_configuration']:
        fail('CF_GIT_CONFIGURATION_DRIFT')
    expected_heads = {record['base']['head']}
    if record['stage'] == 'COMPLETED':
        expected_heads = {record['closure_sha']}
    elif record['stage'] == 'PUBLICATION_READY':
        expected_heads.add(record['closure_sha'])
    observed = _value(root, 'rev-parse', 'HEAD')
    if observed not in expected_heads:
        fail('CF_HEAD_DRIFT')
    if observed != record['base']['head'] and record['id'] not in head._reflog(root):
        fail('CF_PUBLICATION_NOT_ATTESTED')
    for path, target in record['targets'].items():
        raw = safe_path(root, path).read_bytes()
        allowed = {base64.b64decode(record['originals'][path])}
        if record['stage'] in {'PUBLICATION_READY', 'COMPLETED'}:
            allowed.add(base64.b64decode(target))
        if raw not in allowed:
            fail('CF_LIFECYCLE_USER_DRIFT')
    changed = set(_value(root, 'diff', '--name-only', 'HEAD').splitlines())
    changed.update(_value(root, 'diff', '--cached', '--name-only').splitlines())
    if changed - set(record['targets']) or _value(root, 'ls-files', '--others', '--exclude-standard'):
        fail('CF_UNRELATED_WORKTREE_DRIFT')


def _prepare_index(root, record):
    index = _directory(root, record) / 'index'
    _git(root, 'read-tree', record['base']['head'], index=index)
    for path, encoded in record['targets'].items():
        entry = _value(root, 'ls-files', '--stage', '--', path).split()
        if len(entry) < 3 or entry[0] not in {'100644', '100755'} or entry[2] != '0':
            fail('CF_TRACKED_REGULAR_FILE_REQUIRED')
        blob = _value(root, 'hash-object', '-w', '--stdin', data=base64.b64decode(encoded))
        _git(root, 'update-index', '--add', '--cacheinfo', entry[0], blob, path, index=index)
    tree = _value(root, 'write-tree', index=index)
    if record.get('tree') and record['tree'] != tree:
        fail('CF_TREE_DRIFT')
    record['tree'] = tree
    _save(root, record, 'COMMIT_READY')
    return index


def _private_environment(root, record, *, create=True):
    directory = safe_path(_directory(root, record, create=create), 'git')
    if create:
        directory.mkdir(exist_ok=True)
    elif not directory.is_dir():
        fail('CF_COMMIT_WITNESS_DRIFT')
    common = directory / 'commondir'
    common_path = Path(_value(root, 'rev-parse', '--git-common-dir'))
    if not common_path.is_absolute():
        common_path = root / common_path
    common_bytes = (str(common_path.resolve()) + '\n').encode()
    if common.exists() and common.read_bytes() != common_bytes:
        fail('CF_PRIVATE_GIT_DIRECTORY_DRIFT')
    if not common.exists():
        if not create:
            fail('CF_COMMIT_WITNESS_DRIFT')
        atomic_replace(common, common_bytes)
    worktree_config = Path(record['base']['git_dir']) / 'config.worktree'
    private_config = safe_path(directory, 'config.worktree')
    if worktree_config.is_file():
        if private_config.exists() and private_config.read_bytes() != worktree_config.read_bytes():
            fail('CF_PRIVATE_GIT_CONFIGURATION_DRIFT')
        if not private_config.exists():
            if not create:
                fail('CF_PRIVATE_GIT_CONFIGURATION_DRIFT')
            atomic_replace(private_config, worktree_config.read_bytes())
    elif private_config.exists():
        fail('CF_PRIVATE_GIT_CONFIGURATION_DRIFT')
    private_head = directory / 'HEAD'
    if not private_head.exists():
        if not create:
            fail('CF_COMMIT_WITNESS_DRIFT')
        atomic_replace(private_head, (record['base']['head'] + '\n').encode())
    if not re.fullmatch('[a-f0-9]{40}', private_head.read_text().strip()):
        fail('CF_PRIVATE_HEAD_NOT_DETACHED')
    return {'GIT_DIR': str(directory), 'GIT_WORK_TREE': str(root),
            'GIT_INDEX_FILE': str(_directory(root, record) / 'index')}


def _attested_commit(root, record):
    private = _private_environment(root, record, create=False)
    sha = _value(root, 'rev-parse', 'HEAD', env=private)
    if (_value(root, 'show', '-s', '--format=%P', sha).split() != [record['base']['head']]
            or _value(root, 'rev-parse', sha + '^{tree}') != record['tree']
            or _value(root, 'show', '-s', '--format=%B', sha) != record['proposal']['commit_message'].rstrip('\n')
            or record['id'] not in _value(root, 'reflog', 'show', '-1', '--format=%H%x00%gs', env=private)):
        fail('CF_COMMIT_NOT_ATTESTED')
    return sha


def _accept_commit(root, record):
    record['closure_sha'] = _attested_commit(root, record)
    _save(root, record, 'COMMIT_CREATED')


def _commit_witness(root, record):
    if _attested_commit(root, record) != record.get('closure_sha'):
        fail('CF_COMMIT_WITNESS_DRIFT')


def _required_notes(record):
    return list(dict.fromkeys(record['product']['known_commits'] + [record['closure_sha']]))


def _notes_verified(root, record):
    return not record['product'].get('mpr') or all(i['state'] == 'NOTE_VALID' for i in head.note_inventory(root, _required_notes(record)))


def checkpoint_preflight(root, identifier, expected_head, before_hash, phase):
    root = Path(root).resolve()
    record = load(root, identifier)
    lease = auth.load(root, record['proposal_id'])
    if (lease.get('lease_id') != record.get('lease_id') or lease.get('state') not in {'EXECUTING', 'INCOMPLETE'}
            or lease['proposal_hash'] != record['proposal_hash'] or phase not in {'verifying', 'done'}
            or expected_head != record['base']['head'] or not record.get('closure_sha')
            or before_hash != record['epoch_before']):
        fail('CF_CHECKPOINT_AUTHORITY_INVALID')
    if phase == 'done' and record['stage'] not in {'METADATA_VERIFIED', 'PUBLICATION_READY'}:
        fail('CF_METADATA_NOT_VERIFIED')
    _preserved(root, record)
    _commit_witness(root, record)
    if phase == 'done':
        if not _notes_verified(root, record):
            fail('CF_METADATA_NOT_VERIFIED')
        for path, encoded in record['targets'].items():
            committed = head._git_bytes(root, 'show', record['closure_sha'] + ':' + path)
            if committed != base64.b64decode(encoded):
                fail('CF_COMMITTED_TARGET_DRIFT')
    mission = yaml.safe_load(base64.b64decode(record['targets']['planning/mission/mission-state.yaml']))
    return {'state': 'READY_FOR_RESYNC', 'mission_id': record['mission_id'], 'wave_id': record['wave_id'],
            'phase': phase, 'commit': record['closure_sha'],
            'mission_status': mission['progress']['mission'] if phase == 'done' else 'active'}


def _checkpoint_witness(path, record):
    try:
        witness = json.loads(path.read_text())
    except (OSError, ValueError):
        fail('CF_CHECKPOINT_WITNESS_DRIFT')
    if (not isinstance(witness, dict)
            or set(witness) != {'transition_id', 'head', 'before_sha256', 'after_sha256'}
            or witness['transition_id'] != record['id'] or witness['head'] != record['closure_sha']
            or witness['before_sha256'] != record['epoch_before']
            or any(not isinstance(witness[key], str) or not re.fullmatch('[a-f0-9]{64}', witness[key])
                   for key in ('before_sha256', 'after_sha256'))):
        fail('CF_CHECKPOINT_WITNESS_DRIFT')
    return witness


def _epoch(root, record, phase):
    path = _directory(root, record) / ('checkpoint-' + phase + '.json')
    current = auth.file_hash(root, '.concord/context-epoch.yaml')
    if path.exists():
        witness = _checkpoint_witness(path, record)
        if witness['before_sha256'] == record['epoch_before'] and witness['after_sha256'] == current:
            return
    if current != record['epoch_before']:
        fail('CF_EPOCH_USER_DRIFT')
    writer = root / '.mxagile/tools/Write-MxAgileEpochCheckpoint.ps1'
    if not writer.is_file():
        writer = head.guard.SCRIPTS_DIR / writer.name
    result = subprocess.run([shutil.which('pwsh') or 'pwsh', '-NoProfile', '-File', str(writer),
        '-ProjectRoot', str(root), '-MissionId', record['mission_id'], '-Wave', record['wave_id'],
        '-CurrentPhase', phase, '-PreserveEvidence', '-EpochId', record['id'],
        '-ExpectedHead', record['base']['head'], '-ExpectedCheckpointSha256', record['epoch_before'],
        '-FinalizationId', record['id']], capture_output=True, text=True, timeout=300)
    record.setdefault('epoch_results', []).append({'phase': phase, 'exit_code': result.returncode,
                                                 'stdout': result.stdout, 'stderr': result.stderr})
    _save(root, record)
    if result.returncode:
        fail('CF_EPOCH_WRITE_FAILED')
    epoch = head.guard.load_project_facts(root).context_epoch
    if not record['closure_sha'].startswith(epoch['repository']['commit']) or epoch['lifecycle']['current_phase'] != phase:
        fail('CF_EPOCH_VERIFICATION_FAILED')


def _publish(root, record):
    _preserved(root, record)
    if not _notes_verified(root, record):
        fail('CF_METADATA_NOT_VERIFIED')
    witness = _checkpoint_witness(_directory(root, record) / 'checkpoint-done.json', record)
    if (witness['before_sha256'] != record['epoch_before']
            or witness['after_sha256'] != auth.file_hash(root, '.concord/context-epoch.yaml')):
        fail('CF_EPOCH_USER_DRIFT')
    index_path = Path(record['base']['git_dir']) / 'index'
    current = head._git_bytes(root, 'ls-files', '--stage', '-z').hex()
    prospective = _directory(root, record) / 'index'
    target_index = _git(root, 'ls-files', '--stage', '-z', index=prospective).stdout.hex()
    if current not in {record['index_before'], target_index}:
        fail('CF_INDEX_USER_DRIFT')
    if _value(root, 'rev-parse', 'HEAD') == record['base']['head']:
        _git(root, 'update-ref', '-m', record['id'], 'refs/heads/' + record['base']['branch'],
             record['closure_sha'], record['base']['head'])
    for path, encoded in record['targets'].items():
        target = base64.b64decode(encoded)
        actual = safe_path(root, path)
        raw = actual.read_bytes()
        if raw not in {target, base64.b64decode(record['originals'][path])}:
            fail('CF_LIFECYCLE_USER_DRIFT')
        if raw != target:
            atomic_replace(actual, target)
    lock = index_path.with_name('index.lock')
    token = safe_path(_directory(root, record), 'index-lock-token')
    if not token.exists():
        atomic_replace(token, (record['id'] + ':' + record['proposal_hash']).encode())
    if lock.exists():
        if not os.path.samefile(lock, token):
            fail('CF_INDEX_USER_LOCK')
    else:
        try:
            os.link(token, lock)
        except FileExistsError:
            fail('CF_INDEX_USER_LOCK')
    try:
        if head._git_bytes(root, 'ls-files', '--stage', '-z').hex() not in {record['index_before'], target_index}:
            fail('CF_INDEX_USER_DRIFT')
        atomic_replace(index_path, prospective.read_bytes())
    finally:
        if lock.exists() and os.path.samefile(lock, token):
            lock.unlink()


def execute(root, identifier, *, evidence=None, payload=None):
    root = Path(root).resolve()
    record = load(root, identifier)
    actor = head._commit_actor(root, record['run_id'], evidence, payload)
    with _FileLock(_directory(root, record) / 'operation.lock'), _scope(root, actor):
        record = load(root, identifier)
        if record['stage'] == 'REVOKED':
            fail('CF_PREPARATION_REVOKED')
        if record['stage'] != 'PREPARED':
            lease = auth.load(root, record['proposal_id'])
            terminal_lease = (record['stage'] in {'PUBLICATION_READY', 'COMPLETED'} and lease['state'] == 'CONSUMED'
                              and _lease_result(lease).get('head') == record.get('closure_sha'))
            if (lease.get('lease_id') != record.get('lease_id') or not lease.get('lease_id')
                    or (lease['state'] not in {'EXECUTING', 'INCOMPLETE'} and not terminal_lease)
                    or (record['stage'] == 'COMPLETED' and not terminal_lease)):
                fail('CF_ACTIVE_LEASE_REQUIRED')
        if record['stage'] == 'COMPLETED':
            _preserved(root, record)
            _clean(root)
            epoch = head.guard.load_project_facts(root).context_epoch
            if (not record['closure_sha'].startswith(epoch.get('repository', {}).get('commit', 'INVALID'))
                    or epoch.get('lifecycle', {}).get('current_phase') != 'done'):
                fail('CF_COMPLETED_EPOCH_STALE')
            if not _notes_verified(root, record):
                fail('CF_COMPLETED_METADATA_DEGRADED')
            return {'state': 'ALREADY_COMPLETED', 'id': identifier, 'head': record['closure_sha']}
        if record['stage'] == 'PREPARED':
            validator = lambda p: _validator(root, record, p)
            lease = auth.load(root, record['proposal_id'])
            if lease['state'] in {'EXECUTING', 'INCOMPLETE'}:
                validator(record['proposal'])
            else:
                if lease['state'] != 'AUTHORIZED':
                    if not evidence or not evidence.authorize_main_commit:
                        fail('CF_EXPLICIT_COMMIT_AUTHORIZATION_REQUIRED')
                    approval = evidence.authorize_main_commit(record['proposal'], actor)
                    auth.grant_main_commit(root, record['proposal_id'], approval, validator)
                lease = auth.consume(root, record['proposal_id'], record['proposal_hash'], validator)
            record['lease_id'] = lease['lease_id']
            _save(root, record, 'AUTHORIZED')
        try:
            if record['stage'] in {'COMMIT_CREATED', 'EPOCH_WRITTEN', 'METADATA_VERIFIED', 'PUBLICATION_READY'}:
                _preserved(root, record)
                _commit_witness(root, record)
            if record['stage'] in {'METADATA_VERIFIED', 'PUBLICATION_READY'} and not _notes_verified(root, record):
                _preserved(root, record)
                lease = auth.load(root, record['proposal_id'])
                if lease['state'] not in {'EXECUTING', 'INCOMPLETE'}:
                    fail('CF_FRESH_METADATA_APPROVAL_REQUIRED')
                for sha in _required_notes(record):
                    if head.note_inventory(root, [sha])[0]['state'] != 'NOTE_VALID':
                        head._write_mendix_note(root, safe_path(root, record['product']['mpr']), sha)
                if not _notes_verified(root, record):
                    fail('CF_NOTE_VERIFICATION_FAILED')
                record.setdefault('events', []).append({'kind': 'PENDING_METADATA_REVERIFIED', 'timestamp': auth.now().isoformat()})
                _save(root, record)
            if record['stage'] == 'PUBLICATION_READY':
                other = auth.active(root)
                if other and other['proposal']['proposal_id'] != record['proposal_id']:
                    fail('CF_OTHER_AUTHORIZATION_PENDING')
            if record['stage'] in {'AUTHORIZED', 'COMMIT_READY'}:
                _preserved(root, record)
                private = _private_environment(root, record)
                if record['stage'] == 'COMMIT_READY' and _value(root, 'rev-parse', 'HEAD', env=private) != record['base']['head']:
                    _accept_commit(root, record)
                index = _prepare_index(root, record) if record['stage'] != 'COMMIT_CREATED' else _directory(root, record) / 'index'
                if _value(root, 'rev-parse', 'HEAD', env=private) == record['base']['head']:
                    result = _git(root, 'commit', '--cleanup=verbatim', '--file=-',
                        data=record['proposal']['commit_message'].encode(), index=index, check=False,
                        env={**private, 'GIT_REFLOG_ACTION': record['id'], 'GIT_TERMINAL_PROMPT': '0'})
                    record['commit_result'] = {'exit_code': result.returncode, 'stderr': result.stderr.decode(errors='replace')}
                    _save(root, record)
                    if result.returncode:
                        fail('CF_COMMIT_FAILED')
                if record['stage'] != 'COMMIT_CREATED':
                    _accept_commit(root, record)
            if record['stage'] == 'COMMIT_CREATED':
                _epoch(root, record, 'verifying')
                record['epoch_before'] = auth.file_hash(root, '.concord/context-epoch.yaml')
                _save(root, record, 'EPOCH_WRITTEN')
            if record['stage'] == 'EPOCH_WRITTEN':
                if record['product'].get('mpr'):
                    for sha in _required_notes(record):
                        if head.note_inventory(root, [sha])[0]['state'] != 'NOTE_VALID':
                            head._write_mendix_note(root, record['product']['mpr'], sha)
                    if not _notes_verified(root, record):
                        fail('CF_NOTE_VERIFICATION_FAILED')
                _save(root, record, 'METADATA_VERIFIED')
            if record['stage'] == 'METADATA_VERIFIED':
                _epoch(root, record, 'done')
                _save(root, record, 'PUBLICATION_READY')
            if record['stage'] == 'PUBLICATION_READY':
                _publish(root, record)
                _clean(root)
                lease = auth.load(root, record['proposal_id'])
                if lease['state'] != 'CONSUMED':
                    auth.finish(root, record['proposal_id'], record['lease_id'], {'head': record['closure_sha']}, complete=True)
                elif _lease_result(lease).get('head') != record['closure_sha']:
                    fail('CF_CONSUMED_RESULT_INVALID')
                _save(root, record, 'COMPLETED')
            return {'state': record['stage'], 'id': identifier, 'head': record['closure_sha'],
                    'product_head': record['base']['head'], 'repository_clean': True, 'push_authorized': False}
        except BaseException as exc:
            kind = 'INTERRUPTED_RESUMABLE' if isinstance(exc, (KeyboardInterrupt, SystemExit)) else (
                'HUMAN_REQUIRED' if 'DRIFT' in str(exc) or 'NOT_ATTESTED' in str(exc) else 'FAILED_RESUMABLE')
            record.setdefault('failures', []).append({'stage': record['stage'], 'reason': str(exc),
                                                     'kind': kind, 'timestamp': auth.now().isoformat()})
            _save(root, record)
            lease = auth.load(root, record['proposal_id'])
            if lease['state'] in {'EXECUTING', 'INCOMPLETE'}:
                auth.finish(root, record['proposal_id'], record['lease_id'], {'reason': str(exc)}, complete=False, incomplete=True)
            raise


def cancel(root, identifier, *, evidence=None, payload=None):
    root = Path(root).resolve()
    record = load(root, identifier)
    actor = head._commit_actor(root, record['run_id'], evidence, payload)
    with _FileLock(_directory(root, record) / 'operation.lock'), _scope(root, actor):
        record = load(root, identifier)
        if record['stage'] == 'REVOKED':
            return {'state': 'REVOKED', 'id': identifier}
        lease = auth.load(root, record['proposal_id'])
        if record['stage'] != 'PREPARED' or lease['state'] not in {'PROPOSED', 'AUTHORIZED', 'STALE', 'EXPIRED'}:
            fail('CF_ACTIVE_FINALIZATION_NOT_CANCELLABLE')
        auth.revoke(root, record['proposal_id'], record['proposal_hash'])
        _save(root, record, 'REVOKED')
        return {'state': 'REVOKED', 'id': identifier, 'product_and_lifecycle_bytes_preserved': True}


def repair_metadata(root, identifier, run_id, *, evidence=None, payload=None):
    root = Path(root).resolve()
    source = load(root, identifier)
    actor = head._commit_actor(root, run_id, evidence, payload, 'COMMIT_METADATA')
    source_lease = auth.load(root, source['proposal_id'])
    if (source['stage'] not in {'COMPLETED', 'PUBLICATION_READY'} or source_lease['state'] != 'CONSUMED'
            or _lease_result(source_lease).get('head') != source.get('closure_sha')
            or _value(root, 'rev-parse', 'HEAD') != source['closure_sha']
            or _value(root, 'rev-parse', 'HEAD^{tree}') != source['tree']
            or any(head.identity(root)[k] != source['base'][k] for k in ('project_root', 'git_dir', 'branch'))):
        fail('CF_METADATA_REPAIR_SOURCE_INVALID')
    directory = _directory(root, source)
    path = safe_path(directory, 'metadata-repair.json')
    with _FileLock(directory / 'operation.lock'), _scope(root, actor):
        repair = json.loads(path.read_text()) if path.exists() else None
        if _notes_verified(root, source) and (repair is None or repair['stage'] == 'COMPLETED'):
            return {'state': 'ALREADY_METADATA_COMPLETE', 'id': identifier}
        if repair and repair['stage'] == 'COMPLETED':
            atomic_replace(safe_path(directory, repair['proposal_id'] + '-metadata-repair.json'), path.read_bytes())
            repair = None
        if repair is None:
            mpr = source['product']['mpr']
            snapshot = auth.snapshot(root, [mpr])
            proposal = {'proposal_id': 'BOP-' + uuid.uuid4().hex, 'operation_type': 'MAIN_COMMIT_METADATA_REPAIR',
                **{k: snapshot[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')},
                'allowed_paths': [mpr], 'expected_path_hashes': snapshot['files'], 'desired_staged_set': [],
                'forbidden_paths': ['COMMIT', 'PUSH', 'PRODUCT_WRITES', 'LIFECYCLE_WRITES', 'OTHER_NOTES_REFS'],
                'command_class': 'EXACT_SHA_FINALIZATION_METADATA_REPAIR', 'commit_message': '',
                'authority': 'FRESH_ATTESTED_MAIN_SCOPE_APPROVAL', 'guard_blocker': 'CF_COMPLETED_METADATA_DEGRADED',
                'validation_results': {'finalization_id': identifier, 'source_hash': auth.digest(source),
                                       'required_notes': _required_notes(source)},
                'postconditions': ['EXACT_SHA_NOTES', 'HEAD_EPOCH_INDEX_AND_USER_BYTES_PRESERVED'],
                'expiry': auth.expiry(), 'one_shot': True, 'run_id': run_id}
            authorization = auth.propose(root, proposal)
            repair = {'stage': 'PREPARED', 'proposal_id': proposal['proposal_id'], 'proposal_hash': authorization['proposal_hash'],
                      'run_id': run_id, 'snapshot': snapshot, 'user_files': head._preserved_files(root, []), 'history': []}
            atomic_replace(path, json.dumps(repair).encode())
        if repair['run_id'] != run_id:
            fail('CF_METADATA_REPAIR_RUN_MISMATCH')
        def validate(proposal):
            if (proposal['state_binding'] != repair['snapshot']
                    or auth.digest(proposal) != repair['proposal_hash'] or proposal.get('run_id') != repair['run_id']
                    or proposal['validation_results'] != {'finalization_id': identifier, 'source_hash': auth.digest(source),
                                                   'required_notes': _required_notes(source)}
                    or auth.snapshot(root, [source['product']['mpr']]) != repair['snapshot']
                    or head._preserved_files(root, []) != repair['user_files']):
                fail('CF_METADATA_REPAIR_USER_DRIFT')
            facts = head.guard.load_project_facts(root)
            if facts.core_provenance:
                from framework_update_recovery import verify_recovery_tools
                verify_recovery_tools(root, facts.core_provenance)
        try:
            lease = auth.load(root, repair['proposal_id'])
            validate(lease['proposal'])
            if lease['state'] == 'CONSUMED':
                if _lease_result(lease).get('head') != source['closure_sha'] or not _notes_verified(root, source):
                    fail('CF_METADATA_REPAIR_CONSUMED_RESULT_INVALID')
                repair['stage'] = 'COMPLETED'
                atomic_replace(path, json.dumps(repair).encode())
                return {'state': 'METADATA_REPAIRED', 'id': identifier, 'original_completion_lease_preserved': True}
            if lease['state'] not in {'EXECUTING', 'INCOMPLETE'}:
                if lease['state'] != 'AUTHORIZED':
                    if not evidence or not evidence.authorize_main_commit:
                        fail('CF_FRESH_METADATA_APPROVAL_REQUIRED')
                    approval = evidence.authorize_main_commit(lease['proposal'], actor)
                    auth.grant_main_commit(root, repair['proposal_id'], approval, validate)
                lease = auth.consume(root, repair['proposal_id'], repair['proposal_hash'], validate)
            repair['lease_id'] = lease['lease_id']
            repair['stage'] = 'EXECUTING'
            atomic_replace(path, json.dumps(repair).encode())
            for sha in _required_notes(source):
                if head.note_inventory(root, [sha])[0]['state'] != 'NOTE_VALID':
                    head._write_mendix_note(root, safe_path(root, source['product']['mpr']), sha)
                    validate(lease['proposal'])
            if not _notes_verified(root, source):
                fail('CF_NOTE_VERIFICATION_FAILED')
            validate(lease['proposal'])
            auth.finish(root, repair['proposal_id'], repair['lease_id'], {'head': source['closure_sha']}, complete=True)
            repair['stage'] = 'COMPLETED'
            repair['history'].append({'kind': 'BOUNDED_METADATA_REPAIR', 'timestamp': auth.now().isoformat()})
            atomic_replace(path, json.dumps(repair).encode())
            return {'state': 'METADATA_REPAIRED', 'id': identifier, 'original_completion_lease_preserved': True}
        except BaseException as exc:
            repair['history'].append({'kind': 'INTERRUPTED_RESUMABLE' if isinstance(exc, (KeyboardInterrupt, SystemExit))
                                     else ('HUMAN_REQUIRED' if 'DRIFT' in str(exc) or 'APPROVAL' in str(exc) else 'FAILED_RESUMABLE'),
                                     'reason': str(exc), 'timestamp': auth.now().isoformat()})
            atomic_replace(path, json.dumps(repair).encode())
            lease = auth.load(root, repair['proposal_id'])
            if lease['state'] in {'EXECUTING', 'INCOMPLETE'}:
                auth.finish(root, repair['proposal_id'], lease['lease_id'], {'reason': str(exc)}, complete=False, incomplete=True)
            raise


def _product_operation_unsettled(root):
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')
    paths = _value(root, 'rev-parse', *(part for marker in markers for part in ('--git-path', marker))).splitlines()
    return bool(head._git_bytes(root, 'ls-files', '-u')) or any((root / path).exists() for path in paths)


def resume_product(root, transition_id, *, evidence=None, payload=None):
    root = Path(root).resolve()
    with _FileLock(head._transition_lock(root)):
        record = head.status(root)
        if record.get('transition_id') != transition_id or record.get('operation') != 'commit':
            fail('CF_PRODUCT_RECOVERY_BINDING_INVALID')
        head._commit_actor(root, record['run_id'], evidence, payload, 'COMMIT_METADATA')
        if record['state'] not in {'RUNNING', 'TRANSITION_INCOMPLETE'}:
            fail('CF_PRODUCT_RECOVERY_NOT_REQUIRED')
        lease = auth.load(root, record['proposal']['proposal_id'])
        proposal = record['proposal']
        identity = head.identity(root)
        if (lease['state'] not in {'EXECUTING', 'INCOMPLETE'} or lease.get('lease_id') != record['lease_id']
                or lease['proposal'] != proposal or lease['proposal_hash'] != auth.digest(proposal)
                or proposal['operation_type'] not in {'MAIN_COMMIT', 'FRAMEWORK_UPDATE_COMPLETION'}
                or any(identity[k] != record['base'][k] for k in ('project_root', 'git_dir', 'branch'))
                or identity['head'] == record['base']['head'] or _product_operation_unsettled(root)
                or auth.digest(auth.git(root, 'config', '--list', '--show-origin')) != proposal['state_binding']['git_configuration']
                or _value(root, 'show', '-s', '--format=%P', 'HEAD').split() != [record['base']['head']]
                or _value(root, 'show', '-s', '--format=%B', 'HEAD') != proposal['commit_message'].rstrip('\n')
                or record['transition_id'] not in head._reflog(root)
                or set(_value(root, 'diff', '--name-only', '--no-renames', record['base']['head'], 'HEAD').splitlines()) != set(proposal['desired_staged_set'])
                or head._staged_paths(root)):
            fail('CF_PRODUCT_COMMIT_NOT_ATTESTED')
        tree = _value(root, 'rev-parse', 'HEAD^{tree}')
        if record.get('expected_tree', tree) != tree:
            fail('CF_PRODUCT_TREE_DRIFT')
        recovered = copy.deepcopy(record)
        recovered.update(post_identity=identity, post_reflog=head._reflog(root), expected_tree=tree,
                         post_index=head._git_bytes(root, 'ls-files', '--stage', '-z').hex())
        head._commit_preserved(root, recovered)
        recovered['product_recovery'] = {'kind': 'BOUNDED_OWNED_COMMIT_PROOF', 'timestamp': auth.now().isoformat(),
            'original_state': record['state'], 'original_git_exit_code': record.get('git_exit_code'),
            'native_exit_observed': 'git_exit_code' in record, 'original_receipt_sha256': auth.digest(record)}
        # The existing postflight requires a successful operation result; native exit
        # observation is retained separately when the owning process was killed.
        recovered.update(git_exit_code=0, post_verified=True, state='RESYNC_REQUIRED')
        recovered['known_commits'] = list(dict.fromkeys(record.get('known_commits', []) + [identity['head']]))
        head._bound_postflight(root, recovered)
        head._save(root, recovered)
        return head._finish(root, recovered)


def abort_product(root, transition_id, *, evidence=None, payload=None):
    root = Path(root).resolve()
    with _FileLock(head._transition_lock(root)):
        record = head.status(root)
        if (record.get('transition_id') != transition_id or record.get('operation') != 'commit'
                or record['state'] not in {'RUNNING', 'TRANSITION_INCOMPLETE'}):
            fail('CF_PRODUCT_ABORT_BINDING_INVALID')
        head._commit_actor(root, record['run_id'], evidence, payload)
        lease = auth.load(root, record['proposal']['proposal_id'])
        if (lease['state'] not in {'EXECUTING', 'INCOMPLETE'} or lease['proposal'] != record['proposal']
                or lease.get('lease_id') != record['lease_id'] or head.identity(root) != record['base']
                or _product_operation_unsettled(root) or auth.file_hash(root, '.concord/context-epoch.yaml') != record['epoch_sha256']
                or head._preserved_files(root, record['proposal']['allowed_paths']) != record['preserved_files']
                or {p: auth.file_hash(root, p) for p in record['proposal']['allowed_paths']} != record['proposal']['expected_path_hashes']):
            fail('CF_PRODUCT_ABORT_USER_DRIFT')
        head._validate_staged(root, record['proposal'])
        record.setdefault('product_recovery', {}).update(kind='ABORTED_FOR_FRESH_APPROVAL', timestamp=auth.now().isoformat())
        auth.finish(root, record['proposal']['proposal_id'], record['lease_id'],
                    {'reason': 'NO_PRODUCT_COMMIT_CREATED; FRESH_APPROVAL_REQUIRED'}, complete=False)
        record['state'] = 'ABORTED'
        head._save(root, record)
        return {'state': 'ABORTED', 'next_action': 'prepare_new_commit_with_fresh_approval', 'product_bytes_preserved': True}


def parse(arguments=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--project-root', type=Path, required=True)
    commands = parser.add_subparsers(dest='action', required=True)
    prepare_parser = commands.add_parser('prepare')
    prepare_parser.add_argument('--product-transition-id', required=True)
    prepare_parser.add_argument('--run-id', required=True)
    for action in ('execute', 'resume', 'status', 'cancel'):
        commands.add_parser(action).add_argument('--id', required=True)
    for action in ('resume-product', 'abort-product'):
        commands.add_parser(action).add_argument('--transition-id', required=True)
    repair = commands.add_parser('repair-metadata')
    repair.add_argument('--id', required=True)
    repair.add_argument('--run-id', required=True)
    checkpoint = commands.add_parser('checkpoint-preflight')
    checkpoint.add_argument('--id', required=True)
    checkpoint.add_argument('--expected-head', required=True)
    checkpoint.add_argument('--before-hash', required=True)
    checkpoint.add_argument('--phase', required=True)
    return parser.parse_args(arguments)


def controlled_call(root, arguments, *, evidence=None, payload=None):
    try:
        request = parse(arguments)
    except SystemExit:
        return None
    if request.project_root.resolve() != root:
        return None
    if request.action == 'prepare':
        actor = head._commit_actor(root, request.run_id, evidence, payload)
        with _scope(root, actor):
            prepare(root, request.product_transition_id, request.run_id)
    elif request.action in {'execute', 'resume'}:
        execute(root, request.id, evidence=evidence, payload=payload)
    elif request.action == 'resume-product':
        resume_product(root, request.transition_id, evidence=evidence, payload=payload)
    elif request.action == 'abort-product':
        abort_product(root, request.transition_id, evidence=evidence, payload=payload)
    elif request.action == 'repair-metadata':
        repair_metadata(root, request.id, request.run_id, evidence=evidence, payload=payload)
    elif request.action == 'cancel':
        cancel(root, request.id, evidence=evidence, payload=payload)
    else:
        return None
    return 'canonical_wave_finalization'


def main():
    request = parse()
    root = request.project_root.resolve()
    if request.action == 'checkpoint-preflight':
        result = checkpoint_preflight(root, request.id, request.expected_head, request.before_hash, request.phase)
    elif request.action == 'status':
        result = load(root, request.id)
    elif request.action == 'prepare':
        matches = [load(root, p.stem) for p in safe_path(root, STORE).glob('CF-*.json')]
        matches = [r for r in matches if r['product']['transition_id'] == request.product_transition_id
                   and r['run_id'] == request.run_id and r['stage'] == 'PREPARED']
        if len(matches) != 1:
            fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        result = {'state': 'PREPARED', 'id': matches[0]['id'], 'proposal': matches[0]['proposal']}
    elif request.action in {'execute', 'resume'}:
        record = load(root, request.id)
        if record['stage'] != 'COMPLETED':
            fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        _preserved(root, record)
        _clean(root)
        epoch = head.guard.load_project_facts(root).context_epoch
        if epoch.get('repository', {}).get('commit') != record['closure_sha'] or not _notes_verified(root, record):
            fail('CF_COMPLETED_METADATA_DEGRADED')
        result = {'state': 'COMPLETED', 'id': record['id'], 'head': record['closure_sha'], 'push_authorized': False}
    elif request.action == 'cancel':
        record = load(root, request.id)
        if record['stage'] != 'REVOKED':
            fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        result = {'state': 'REVOKED', 'id': request.id}
    elif request.action == 'repair-metadata':
        record = load(root, request.id)
        if not _notes_verified(root, record):
            fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        result = {'state': 'METADATA_REPAIRED', 'id': request.id}
    elif request.action in {'resume-product', 'abort-product'}:
        record = head.status(root)
        expected = 'COMPLETED' if request.action == 'resume-product' else 'ABORTED'
        if record.get('transition_id') != request.transition_id or record.get('state') != expected:
            fail('HOST_CONTROLLED_EXECUTION_REQUIRED')
        result = {'state': expected, 'transition_id': request.transition_id}
    print(json.dumps(result))


if __name__ == '__main__':
    import sys
    main()
