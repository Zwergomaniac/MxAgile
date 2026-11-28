"""Bound prerequisite repair for HEAD-introduced runtime ownership collisions."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import uuid

import bounded_authorization as authorization
from local_runtime_exclusions import OWNERS, classification, configure, tracked_runtime
from projection_io import atomic_replace, safe_path


def _transition():
    import head_transition
    return head_transition


def directory(root):
    transition = _transition()
    root = Path(root).resolve()
    if Path(transition._git_bytes(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != root:
        raise ValueError('RUNTIME_REPAIR_REPOSITORY_NOT_BOUND')
    git_dir = Path(transition._git_bytes(root, 'rev-parse', '--absolute-git-dir').decode().strip())
    safe_path(Path(git_dir.anchor), git_dir.relative_to(git_dir.anchor).as_posix())
    return safe_path(git_dir, 'mxagile-runtime-recovery')


def _json_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_replace(path, (json.dumps(value, indent=2) + '\n').encode())


def save_record(root, record):
    primary = safe_path(root, _transition().STATE_PATH)
    previous = hashlib.sha256(primary.read_bytes()).hexdigest() if primary.is_file() else None
    if record.get('failure') == 'TRACKED_RUNTIME_COLLISION' and not record.get('runtime_recovery'):
        original = safe_path(directory(root), record['transition_id'] + '/original-failed-receipt.json')
        if not original.exists():
            _json_write(original, record)
            record['original_failure_sha256'] = hashlib.sha256(original.read_bytes()).hexdigest()
        elif hashlib.sha256(original.read_bytes()).hexdigest() != record.get('original_failure_sha256'):
            raise ValueError('RUNTIME_REPAIR_EVIDENCE_INVALID')
    projected = (json.dumps(record, indent=2) + '\n').encode()
    value = {'record': record, 'sha256': authorization.digest(record),
             'projection_sha256': hashlib.sha256(projected).hexdigest(),
             'previous_projection_sha256': previous}
    _json_write(safe_path(directory(root), record['transition_id'] + '/history/' + uuid.uuid4().hex + '.json'), value)
    _json_write(safe_path(directory(root), 'head-transition.json'), value)


def load_record(root):
    path = safe_path(directory(root), 'head-transition.json')
    if not path.exists():
        return None
    value = json.loads(path.read_bytes())
    if value.get('sha256') != authorization.digest(value.get('record')):
        raise ValueError('RUNTIME_REPAIR_RECEIPT_INVALID')
    primary = safe_path(root, _transition().STATE_PATH)
    if primary.is_file() and _transition().STATE_PATH not in tracked_runtime(root):
        actual = hashlib.sha256(primary.read_bytes()).hexdigest()
        if actual not in {value.get('projection_sha256'), value.get('previous_projection_sha256')}:
            raise ValueError('RUNTIME_REPAIR_RECEIPT_INVALID')
    return value['record']


def capture(root, record):
    paths = set(tracked_runtime(root, record['target']))
    prospective = set(paths)
    if record['operation'] in {'merge', 'pull'}:
        try:
            tree = _transition()._git_bytes(root, 'merge-tree', '--write-tree', record['base']['head'], record['target']).splitlines()[0].decode()
            prospective.update(tracked_runtime(root, tree))
            paths.update(prospective)
            record['prospective_runtime_tree'] = tree
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
    directories = set()
    for prefix, owner in OWNERS:
        path = safe_path(root, prefix.rstrip('/'))
        if prefix.endswith('/') and path.is_dir():
            directories.add(prefix.rstrip('/'))
            for item in path.rglob('*'):
                relative = item.relative_to(root).as_posix()
                safe_path(root, relative)
                if item.is_dir():
                    directories.add(relative)
                elif item.is_file():
                    paths.add(relative)
                else:
                    raise ValueError('RUNTIME_PREIMAGE_UNSAFE')
        elif path.is_file() and not prefix.endswith('/'):
            paths.add(prefix)
        elif path.exists():
            raise ValueError('RUNTIME_PREIMAGE_UNSAFE')
    preimages = {}
    total = 0
    for relative in sorted(paths):
        if relative.endswith('.lock'):
            if relative in tracked_runtime(root, record['target']):
                raise ValueError('RUNTIME_OWNERSHIP_UNSUPPORTED')
            continue
        path = safe_path(root, relative)
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError('RUNTIME_PREIMAGE_UNSAFE')
        data = path.read_bytes() if path.exists() else None
        total += len(data or b'')
        if total > 16 * 1024 * 1024 or len(preimages) >= 4096:
            raise ValueError('RUNTIME_PREIMAGE_LIMIT_EXCEEDED')
        preimages[relative] = {'owner': classification(relative), 'content': data.hex() if data is not None else None,
                              'mode': stat.S_IMODE(path.stat().st_mode) if data is not None else None,
                              'sha256': hashlib.sha256(data).hexdigest() if data is not None else None}
    if len(directories) > 4096:
        raise ValueError('RUNTIME_PREIMAGE_LIMIT_EXCEEDED')
    value = {'transition_id': record['transition_id'], 'base': record['base'], 'target': record['target'],
             'preimages': preimages, 'complete_runtime_inventory': True, 'local_directories': sorted(directories)}
    path = safe_path(directory(root), record['transition_id'] + '/preimages.json')
    if path.exists():
        raise ValueError('RUNTIME_PREIMAGE_ALREADY_EXISTS')
    _json_write(path, value)
    record['runtime_preimages'] = {'path': str(path), 'sha256': authorization.digest(value)}
    record['prospective_runtime_collisions'] = sorted(prospective)


def _preimages(root, record):
    expected = safe_path(directory(root), record['transition_id'] + '/preimages.json')
    binding = record.get('runtime_preimages', {})
    if binding.get('path') != str(expected):
        raise ValueError('RUNTIME_PREIMAGE_BINDING_INVALID')
    value = json.loads(expected.read_bytes())
    if (authorization.digest(value) != binding.get('sha256') or value['transition_id'] != record['transition_id']
            or value['base'] != record['base'] or value['target'] != record['target']):
        raise ValueError('RUNTIME_PREIMAGE_BINDING_INVALID')
    for relative, image in value['preimages'].items():
        if not classification(relative) or image['owner'] != classification(relative):
            raise ValueError('RUNTIME_PREIMAGE_BINDING_INVALID')
        content = bytes.fromhex(image['content']) if image['content'] is not None else None
        if ((hashlib.sha256(content).hexdigest() if content is not None else None) != image['sha256']
                or content is None and image.get('mode') is not None
                or content is not None and (type(image.get('mode')) is not int or not 0 <= image['mode'] <= 0o7777)):
            raise ValueError('RUNTIME_PREIMAGE_BINDING_INVALID')
    if value.get('complete_runtime_inventory') is True:
        for relative in set(record.get('runtime_collisions', {})) - set(value['preimages']):
            if (not classification(relative) or relative.endswith('.lock')
                    or relative in value['local_directories']
                    or any(relative.startswith(path + '/') and image['content'] is not None
                           for path, image in value['preimages'].items())):
                raise ValueError('RUNTIME_COLLISION_PREIMAGE_UNAVAILABLE')
            value['preimages'][relative] = {'owner': classification(relative), 'content': None, 'mode': None,
                                           'sha256': None, 'absent_from_complete_inventory': True}
    return value['preimages']


def detect(root, record):
    collisions = {**tracked_runtime(root, 'HEAD'), **tracked_runtime(root)}
    if not collisions:
        return False
    record['runtime_collisions'] = collisions
    preimages = _preimages(root, record)
    if not set(collisions) <= set(preimages):
        raise ValueError('RUNTIME_COLLISION_PREIMAGE_UNAVAILABLE')
    record['runtime_post_index'] = _transition()._git_bytes(root, 'ls-files', '--stage', '-z').hex()
    record['runtime_post_hashes'] = {p: authorization.file_hash(root, p) for p in collisions
                                    if p != _transition().STATE_PATH}
    return True


def _without_runtime(index, paths):
    return b''.join(entry + b'\0' for entry in index.split(b'\0')
                    if entry and os.fsdecode(entry.split(b'\t', 1)[1]) not in paths)


def _product_clean(root, paths):
    raw = _transition()._git_bytes(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    for entry in raw.split(b'\0'):
        if entry and (len(entry) < 4 or os.fsdecode(entry[3:]) not in paths):
            raise ValueError('RUNTIME_REPAIR_PRODUCT_DIRTY')
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')
    if any((root / _transition().git(root, 'rev-parse', '--git-path', marker)).exists() for marker in markers):
        raise ValueError('RUNTIME_REPAIR_GIT_OPERATION_IN_PROGRESS')


def validate(root, record, *, repairing=False):
    transition = _transition()
    paths = set(record.get('runtime_collisions', {}))
    if not paths or any(not classification(path) for path in paths):
        raise ValueError('RUNTIME_REPAIR_SCOPE_INVALID')
    images = _preimages(root, record)
    if not paths <= images.keys() or record.get('git_exit_code') != 0 or not record.get('post_verified'):
        raise ValueError('RUNTIME_REPAIR_RECEIPT_INVALID')
    if transition.identity(root) != record['post_identity'] or transition._reflog(root) != record['post_reflog']:
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    _product_clean(root, paths)
    before = bytes.fromhex(record['runtime_post_index'])
    after = _without_runtime(before, paths)
    index = transition._git_bytes(root, 'ls-files', '--stage', '-z')
    recovery = record.get('runtime_recovery', {})
    if index != before and not (repairing and recovery.get('lease_id') and index == after):
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    for path, expected in record['runtime_post_hashes'].items():
        actual = authorization.file_hash(root, path)
        accepted = {expected, images[path]['sha256']} if repairing and recovery.get('lease_id') else {expected}
        if actual not in accepted:
            if not (path == '.concord/context-epoch.yaml' and recovery.get('stage') == 'APPLIED'
                    and transition._checkpoint_written(root, record)):
                raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    return images


def administrative_delta(root, record):
    recovery = record.get('runtime_recovery', {})
    if recovery.get('stage') != 'APPLIED':
        return False
    validate(root, record, repairing=True)
    actual = _transition()._git_bytes(root, 'ls-files', '--stage', '-z')
    if actual != _without_runtime(bytes.fromhex(record['runtime_post_index']), set(record['runtime_collisions'])):
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    return True


def pending_delta(root):
    transition = _transition()
    record = transition.status(root)
    if record.get('state') != 'COMPLETED' or record.get('resolution') != 'BOUNDED_RUNTIME_REPAIR':
        return {}
    paths = sorted(record.get('runtime_collisions', {}))
    if not paths or record.get('runtime_recovery', {}).get('stage') != 'APPLIED':
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    _preimages(root, record)
    _original_evidence(root, record)
    with authorization.runtime_store(root):
        lease = authorization.load(root, record['runtime_recovery']['proposal_id'])
        _repair_scope(record, lease['proposal'])
        if (lease['state'] != 'CONSUMED' or lease.get('lease_id') != record['runtime_recovery']['lease_id']
                or (lease['audit'][-1].get('result') or {}).get('head') != record['post_identity']['head']):
            raise ValueError('RUNTIME_REPAIR_AUTHORIZATION_INVALID')
    index = transition._git_bytes(root, 'ls-files', '--stage', '-z')
    current = transition.identity(root)
    if tracked_runtime(root):
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    retired = current != record['post_identity'] or transition._reflog(root) != record['post_reflog']
    if retired:
        facts = transition.guard.load_project_facts(root)
        checkpoint = facts.context_epoch.get('repository') or {}
        verdict = transition.guard.delivery_authorization(facts, 'CONTROLLED_MUTATION', require_implementing=False)
        if (tracked_runtime(root, 'HEAD') or verdict['verdict'] != 'pass'
                or checkpoint.get('branch') != current['branch']
                or not current['head'].startswith(str(checkpoint.get('commit') or 'INVALID'))):
            raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    elif set(tracked_runtime(root, 'HEAD')) != set(paths):
        raise ValueError('RUNTIME_REPAIR_STATE_CHANGED')
    return {'transition_id': record['transition_id'], 'HEAD': current['head'],
            'original_head': record['post_identity']['head'], 'retired': retired,
            'paths': [] if retired else paths, 'index_sha256': hashlib.sha256(index).hexdigest(),
            'receipt_sha256': authorization.digest(record), 'evidence': record['recovery_evidence']}


def _original_evidence(root, record):
    original = safe_path(directory(root), record['transition_id'] + '/original-failed-receipt.json')
    raw = original.read_bytes()
    value = json.loads(raw)
    if (hashlib.sha256(raw).hexdigest() != record.get('original_failure_sha256')
            or value.get('transition_id') != record['transition_id'] or value.get('base') != record['base']
            or value.get('post_identity') != record['post_identity'] or value.get('state') != 'RESYNC_REQUIRED'
            or value.get('failure') != 'TRACKED_RUNTIME_COLLISION'
            or value.get('runtime_preimages') != record['runtime_preimages']
            or value.get('runtime_collisions') != record['runtime_collisions']):
        raise ValueError('RUNTIME_REPAIR_EVIDENCE_INVALID')
    return original


def _repair_scope(record, proposal):
    if (proposal['operation_type'] != 'RUNTIME_COLLISION_REPAIR'
            or proposal['transition_id'] != record['transition_id']
            or proposal['allowed_paths'] != sorted(record['runtime_collisions'])
            or proposal['desired_staged_set'] != sorted(record['runtime_collisions'])
            or proposal['command_class'] != 'UNTRACK_EXACT_RUNTIME_AND_CANONICAL_RESYNC'
            or proposal['preimages'] != record['runtime_preimages']
            or proposal.get('original_receipt_sha256') != record.get('original_failure_sha256')):
        raise ValueError('RUNTIME_REPAIR_SCOPE_INVALID')


def _validate_proposal(root, record, proposal):
    validate(root, record)
    _original_evidence(root, record)
    _repair_scope(record, proposal)


def _finalize(root, record, lease):
    transition = _transition()
    recovery = record['runtime_recovery']
    _repair_scope(record, lease['proposal'])
    result = (lease['audit'][-1].get('result') or {})
    if (lease['state'] != 'CONSUMED' or lease.get('lease_id') != recovery.get('lease_id')
            or result.get('state') != 'COMPLETED' or result.get('head') != record['post_identity']['head']
            or not recovery.get('postflight_complete') or not transition._checkpoint_written(root, record)):
        raise ValueError('RUNTIME_REPAIR_AUTHORIZATION_INVALID')
    administrative_delta(root, record)
    transition._bound_postflight(root, record)
    if record['state'] != 'COMPLETED':
        record['state'] = 'COMPLETED'
        recovery['lease_completed'] = True
        transition._save(root, record)
    return {**result, 'resolution': 'BOUNDED_RUNTIME_REPAIR'}


def repair(root, transition_id, *, evidence=None, payload=None):
    from execution_identity import summary
    transition = _transition()
    root = Path(root).resolve()
    record = transition.status(root)
    if (record.get('transition_id') != transition_id or not record.get('runtime_collisions')
            or record['state'] not in {'RESYNC_REQUIRED', 'COMPLETED'}):
        raise ValueError('RUNTIME_REPAIR_RECEIPT_INVALID')
    actor = transition._commit_actor(root, record['run_id'], evidence, payload)
    original = _original_evidence(root, record)
    with authorization.runtime_store(root):
        recovery = record.get('runtime_recovery', {})
        lease = authorization.load(root, recovery['proposal_id']) if recovery else None
        if lease and lease['state'] == 'CONSUMED':
            was_completed = record['state'] == 'COMPLETED'
            result = _finalize(root, record, lease)
            return {**result, 'state': 'ALREADY_COMPLETED' if was_completed else 'COMPLETED'}
        if record['state'] == 'COMPLETED':
            raise ValueError('RUNTIME_REPAIR_AUTHORIZATION_INVALID')
        if not recovery.get('lease_id'):
            validate(root, record)
            if lease is None:
                paths = sorted(record['runtime_collisions'])
                binding = authorization.snapshot(root, paths)
                proposal = {'proposal_id': 'BOP-' + uuid.uuid4().hex, 'operation_type': 'RUNTIME_COLLISION_REPAIR',
                            **{k: binding[k] for k in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')},
                            'run_id': record['run_id'], 'transition_id': transition_id, 'allowed_paths': paths,
                            'expected_path_hashes': binding['files'], 'desired_staged_set': paths,
                            'forbidden_paths': ['PRODUCT_FILES', 'UNRELATED_INDEX_ENTRIES'],
                            'command_class': 'UNTRACK_EXACT_RUNTIME_AND_CANONICAL_RESYNC', 'commit_message': None,
                            'authority': 'EXPLICIT_HOST_HUMAN_APPROVAL_MAIN_ONLY', 'guard_blocker': 'TRACKED_RUNTIME_COLLISION',
                            'validation_results': {'post_verified': True}, 'preimages': record['runtime_preimages'],
                            'original_receipt_sha256': record['original_failure_sha256'],
                            'postconditions': ['PRESERVE_HEAD', 'PRESERVE_EVIDENCE', 'CANONICAL_RESYNC'],
                            'expiry': authorization.expiry(), 'one_shot': True}
                lease = authorization.propose(root, proposal)
                recovery = {'proposal_id': proposal['proposal_id'], 'stage': 'PROPOSED', 'execution_identity': summary(actor)}
                record['runtime_recovery'] = recovery
                save_record(root, record)
            validator = lambda value: _validate_proposal(root, record, value)
            _repair_scope(record, lease['proposal'])
            if lease['state'] == 'PROPOSED':
                approver = getattr(evidence, 'authorize_runtime_repair', None)
                if approver is None:
                    raise ValueError('HUMAN_AUTHORIZATION_NOT_MATERIALIZED')
                approval = approver(lease['proposal'], actor)
                lease = authorization.grant_human(root, recovery['proposal_id'], approval, validator)
            if lease['state'] == 'AUTHORIZED':
                lease = authorization.consume(root, recovery['proposal_id'], lease['proposal_hash'], validator)
            if lease['state'] not in {'EXECUTING', 'INCOMPLETE'}:
                raise ValueError('RUNTIME_REPAIR_AUTHORIZATION_INVALID')
            recovery.update(lease_id=lease['lease_id'], stage='PREPARED')
            record['recovery_evidence'] = str(original)
            transition._save(root, record)
        images = validate(root, record, repairing=True)
        _repair_scope(record, lease['proposal'])
        if lease.get('lease_id') != recovery['lease_id'] or lease['state'] not in {'EXECUTING', 'INCOMPLETE'}:
            raise ValueError('RUNTIME_REPAIR_AUTHORIZATION_INVALID')
        try:
            if recovery['stage'] != 'APPLIED':
                transition._git_bytes(root, '--literal-pathspecs', 'update-index', '--force-remove', '--',
                                      *sorted(record['runtime_collisions']))
                for path in sorted(record['runtime_collisions']):
                    if path == transition.STATE_PATH:
                        continue
                    target = safe_path(root, path)
                    content = images[path]['content']
                    if target.is_file() and not target.stat().st_mode & stat.S_IWUSR:
                        target.chmod(stat.S_IMODE(target.stat().st_mode) | stat.S_IWUSR)
                    if content is None:
                        if target.exists():
                            target.unlink()
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        atomic_replace(target, bytes.fromhex(content))
                        target.chmod(images[path]['mode'])
                configure(root)
                recovery['stage'] = 'APPLIED'
                record['resolution'] = 'BOUNDED_RUNTIME_REPAIR'
                transition._save(root, record)
            administrative_delta(root, record)
            result = transition._finish(root, record)
            authorization.finish(root, recovery['proposal_id'], recovery['lease_id'], result, complete=True)
            return _finalize(root, record, authorization.load(root, recovery['proposal_id']))
        except BaseException as exc:
            latest = authorization.load(root, recovery['proposal_id'])
            if latest['state'] in {'EXECUTING', 'INCOMPLETE'}:
                authorization.finish(root, recovery['proposal_id'], recovery['lease_id'], {'reason': str(exc)},
                                     complete=False, incomplete=True)
            raise
