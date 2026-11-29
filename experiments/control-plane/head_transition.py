"""Bounded Git HEAD transitions; no generic permission to adopt external drift."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

import guard

sys.path.insert(0, str(guard.SCRIPTS_DIR))
from projection_io import atomic_replace, safe_path
from run_events import _FileLock, append_event

STATE_PATH = '.mxagile/state/runs/head-transition.json'
TERMINAL = {'COMPLETED', 'ABORTED'}
INTEGRATION_OPERATIONS = {'pull', 'merge', 'rebase', 'cherry-pick'}
OPERATIONS = INTEGRATION_OPERATIONS | {'commit'}
COMMIT_STATES = {'METADATA_PENDING', 'MENDIX_COMMIT_METADATA_INCOMPLETE'}


class TransitionError(ValueError):
    pass


def git(root, *args, env=None):
    return subprocess.run([shutil.which('git') or 'git', '-C', str(root), *args],
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def identity(root):
    fields = git(root, 'rev-parse', '--absolute-git-dir', '--abbrev-ref', 'HEAD').splitlines()
    if len(fields) != 2:
        raise TransitionError('GIT_IDENTITY_NOT_OBSERVABLE')
    return {'project_root': str(root), 'git_dir': fields[0],
            'branch': fields[1], 'head': git(root, 'rev-parse', 'HEAD')}


def _git_operation_paths(root):
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')
    args = tuple(arg for marker in markers for arg in ('--git-path', marker))
    paths = _git_bytes(root, 'rev-parse', *args).decode().splitlines()
    if len(paths) != len(markers):
        raise TransitionError('GIT_OPERATION_PATHS_NOT_OBSERVABLE')
    return [Path(root) / path for path in paths]


def unsettled(root):
    return bool(git(root, 'status', '--porcelain', '--untracked-files=all')) or any(path.exists() for path in _git_operation_paths(root))


def status(root):
    root = Path(root).resolve()
    path = safe_path(root, STATE_PATH)
    try:
        from runtime_transition_recovery import load_record
        from local_runtime_exclusions import tracked_runtime
        protected = load_record(root)
        if protected:
            value = protected
        elif not path.exists():
            return {}
        else:
            value = json.loads(path.read_text(encoding='utf-8'))
            if protected and protected != value:
                raise ValueError('HEAD_TRANSITION_RECEIPT_CHANGED')
        if (value['schema_version'] != 1 or value['operation'] not in OPERATIONS
                or not re.fullmatch(r'HEADTX-[a-f0-9]{32}', value['transition_id'])
                or value['base']['project_root'] != str(root)
                or value['base']['git_dir'] != git(root, 'rev-parse', '--absolute-git-dir')
                or value['state'] not in TERMINAL | COMMIT_STATES | {'RUNNING', 'RESYNC_REQUIRED', 'TRANSITION_INCOMPLETE'}):
            raise ValueError('Invalid HEAD transition binding')
        return value
    except (ValueError, KeyError, TypeError):
        return {'state': 'INVALID'}


def arguments(args):
    if not args or args[0] not in INTEGRATION_OPERATIONS:
        raise TransitionError('HEAD_TRANSITION_OPERATION_REQUIRED')
    options = {'pull': {'--no-rebase', '--ff-only', '--no-edit'},
               'merge': {'--ff-only', '--no-ff', '--no-edit'},
               'rebase': set(), 'cherry-pick': set()}[args[0]]
    refs = []
    for arg in args[1:]:
        if arg.startswith('-'):
            if arg not in options:
                raise TransitionError('HEAD_TRANSITION_OPTION_UNSUPPORTED')
        elif not re.fullmatch(r'[A-Za-z0-9_./~^+-]+', arg) or '..' in arg or arg.startswith('.'):
            raise TransitionError('HEAD_TRANSITION_REF_INVALID')
        else:
            refs.append(arg)
    if (args[0] == 'pull' and len(refs) not in (0, 2)) or (args[0] != 'pull' and len(refs) != 1):
        raise TransitionError('HEAD_TRANSITION_TARGET_REQUIRED')
    return args[0], refs


def preflight(root, args, run_id):
    arguments(args)
    version = re.search(r'git version (\d+)\.(\d+)', git(root, '--version'))
    if not version or tuple(map(int, version.groups())) < (2, 38):
        raise TransitionError('HEAD_TRANSITION_GIT_UNSUPPORTED: merge-tree attestation requires Git 2.38+')
    if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', run_id):
        raise TransitionError('HEAD_TRANSITION_RUN_REQUIRED')
    if status(root).get('state') not in TERMINAL | {None}:
        raise TransitionError('HEAD_TRANSITION_INCOMPLETE')
    if identity(root)['branch'] == 'HEAD':
        raise TransitionError('HEAD_TRANSITION_DETACHED_BASE')
    from local_runtime_exclusions import tracked_runtime
    if tracked_runtime(root):
        raise TransitionError('TRACKED_RUNTIME_PREEXISTING: explicit ownership reconciliation required before integration')
    if unsettled(root):
        raise TransitionError('GIT_OPERATION_IN_PROGRESS')
    if subprocess.run(['git', '-C', str(root), 'check-ignore', '--quiet', '--', STATE_PATH]).returncode:
        raise TransitionError('HEAD_TRANSITION_STORE_NOT_IGNORED')
    facts = guard.load_project_facts(root)
    if facts.core_provenance:
        from framework_update_recovery import verify_recovery_tools
        verify_recovery_tools(root, facts.core_provenance)
    verdict = guard.delivery_authorization(facts, 'INTEGRATION_MUTATION', run_id, require_implementing=True)
    if verdict['verdict'] != 'pass':
        raise TransitionError('|'.join(item['code'] for item in verdict['must_findings']) or 'DELIVERY_NOT_AUTHORIZED')
    return facts


def _save(root, record):
    from runtime_transition_recovery import save_record
    save_record(root, record)
    atomic_replace(safe_path(root, STATE_PATH), (json.dumps(record, indent=2) + '\n').encode())


def _transition_lock(root):
    from runtime_transition_recovery import directory
    store = directory(root)
    store.mkdir(parents=True, exist_ok=True)
    return safe_path(store, 'transition.lock')


def _reflog(root):
    return git(root, 'reflog', 'show', '-1', '--format=%H%x00%gs')


def _patch_id(root, commit):
    patch = git(root, 'show', '--pretty=format:', '--binary', commit)
    result = subprocess.run(['git', 'patch-id', '--stable'], input=patch, capture_output=True, text=True, check=True)
    return result.stdout.split()[0] if result.stdout.strip() else None


def _audit(root, record, event_type):
    try:
        append_event(root, event_type, run_id='RUN-' + record['transition_id'], parent_run_id=record['run_id'],
                     mission_id=record['mission_id'], wave_id=record['wave_id'], actor='head_transition', host='mxagile',
                     payload={'transition_id': record['transition_id'], 'operation': record['operation']})
        return 'RECORDED'
    except Exception:
        return 'UNAVAILABLE'


def _checkpoint_written(root, record):
    path = safe_path(root, '.mxagile/state/runs/head-transition-checkpoint.json')
    if not path.is_file():
        return False
    receipt = json.loads(path.read_text(encoding='utf-8-sig'))
    actual = hashlib.sha256(safe_path(root, '.concord/context-epoch.yaml').read_bytes()).hexdigest()
    return (receipt.get('transition_id') == record['transition_id'] and receipt.get('head') == record['post_identity']['head']
            and receipt.get('before_sha256') == record['epoch_sha256'] and receipt.get('after_sha256') == actual)


def _transition_unsettled(root, record):
    if record.get('runtime_recovery', {}).get('stage') == 'APPLIED':
        from runtime_transition_recovery import administrative_delta
        if administrative_delta(root, record):
            return False
    if record['operation'] != 'commit':
        return unsettled(root)
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')
    return bool(_staged_paths(root)) or any((root / git(root, 'rev-parse', '--git-path', p)).exists() for p in markers)


def _bound_postflight(root, record):
    if record['operation'] == 'commit':
        _commit_preserved(root, record)
    if record.get('git_exit_code') != 0 or identity(root) != record.get('post_identity') or _transition_unsettled(root, record):
        raise TransitionError('HEAD_TRANSITION_POST_STATE_CHANGED')
    if _reflog(root) != record['post_reflog']:
        raise TransitionError('HEAD_TRANSITION_REFLOG_CHANGED')
    epoch = safe_path(root, '.concord/context-epoch.yaml')
    if hashlib.sha256(epoch.read_bytes()).hexdigest() != record['epoch_sha256'] and not _checkpoint_written(root, record):
        raise TransitionError('HEAD_TRANSITION_EPOCH_CHANGED')
    facts = guard.load_project_facts(root)
    if facts.mission.get('mission_id') != record['mission_id'] or facts.mission.get('active_wave') != record['wave_id']:
        raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
    # Only the owning runner, after exact post-state verification, evaluates the candidate epoch.
    facts.head_transition = {}
    facts.context_epoch = copy.deepcopy(facts.context_epoch)
    facts.context_epoch['repository'].update(branch=facts.branch, commit=facts.head)
    if record['operation'] == 'commit':
        bounded = getattr(facts, 'bounded_operation', {})
        if bounded and bounded.get('proposal', {}).get('proposal_id') == record['proposal']['proposal_id']:
            facts.bounded_operation = {}
        if facts.process_state['waves'][record['wave_id']]['phase'] != record['phase']:
            raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
    verdict = guard.delivery_authorization(facts, 'INTEGRATION_MUTATION', record['run_id'], require_implementing=record['operation'] != 'commit')
    if verdict['verdict'] != 'pass':
        raise TransitionError('|'.join(item['code'] for item in verdict['must_findings']) or 'POST_RESYNC_BLOCKED')


def _finish(root, record):
    _bound_postflight(root, record)
    writer = root / '.mxagile/tools/Write-MxAgileEpochCheckpoint.ps1'
    if not writer.is_file():
        writer = guard.SCRIPTS_DIR / 'Write-MxAgileEpochCheckpoint.ps1'
    unchanged = record['post_identity']['head'] == record['base']['head']
    if unchanged or _checkpoint_written(root, record):
        written = subprocess.CompletedProcess([], 0, '', '')
    else:
        written = subprocess.run([shutil.which('pwsh') or 'pwsh', '-NoProfile', '-File', str(writer),
                                  '-ProjectRoot', str(root), '-MissionId', record['mission_id'], '-Wave', record['wave_id'],
                                  '-CurrentPhase', record.get('phase', 'implementing'), '-PreserveEvidence',
                                  '-EpochId', record['transition_id'], '-ExpectedHead', record['post_identity']['head'],
                                  '-ExpectedCheckpointSha256', record['epoch_sha256']],
                                 capture_output=True, text=True, timeout=300)
        from project_compatibility import public_recovery_view
        def public_output(text):
            try:
                return json.loads(text)
            except ValueError:
                lines = []
                for line in text[-8192:].splitlines():
                    try:
                        lines.append(json.loads(line))
                    except ValueError:
                        lines.append(line)
                return lines
        record['epoch_writer'] = public_recovery_view({'exit_code': written.returncode,
                                                       'stdout': public_output(written.stdout),
                                                       'stderr': public_output(written.stderr)})
        if written.returncode:
            _save(root, record)
            raise TransitionError('HEAD_TRANSITION_RESYNC_FAILED')
    if identity(root) != record['post_identity'] or _transition_unsettled(root, record):
        raise TransitionError('HEAD_TRANSITION_POST_STATE_CHANGED')
    if record['operation'] == 'commit':
        for line in written.stdout.splitlines():
            try:
                outcome = json.loads(line)
                if outcome.get('checkpoint_state') == 'WRITTEN':
                    record['epoch_audit'] = outcome['audit']
            except (ValueError, AttributeError):
                continue
        _save(root, record)
        return _finish_commit_metadata(root, record)
    facts = guard.load_project_facts(root)
    checkpoint = str((facts.context_epoch.get('repository') or {}).get('commit') or '')
    if not checkpoint or not facts.head.startswith(checkpoint):
        raise TransitionError('HEAD_TRANSITION_EPOCH_NOT_ATTESTED')
    if facts.mission.get('mission_id') != record['mission_id'] or facts.mission.get('active_wave') != record['wave_id']:
        raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
    facts.head_transition = {}
    verdict = guard.delivery_authorization(facts, 'INTEGRATION_MUTATION', record['run_id'], require_implementing=True)
    if verdict['verdict'] != 'pass':
        raise TransitionError('|'.join(item['code'] for item in verdict['must_findings']) or 'POST_RESYNC_BLOCKED')
    record['state'] = 'RESYNC_REQUIRED' if record.get('runtime_recovery') else 'COMPLETED'
    if record.get('runtime_recovery'):
        record['runtime_recovery']['postflight_complete'] = True
    record['audit_completed'] = _audit(root, record, 'run_completed')
    record['epoch_audit'] = 'NOT_OBSERVABLE'
    for line in written.stdout.splitlines():
        try:
            outcome = json.loads(line)
            if outcome.get('checkpoint_state') == 'WRITTEN':
                record['epoch_audit'] = outcome['audit']
        except (ValueError, AttributeError):
            continue
    _save(root, record)
    return {'state': 'COMPLETED', 'transition_id': record['transition_id'], 'head': facts.head,
            'epoch_advanced': not unchanged, 'audit_started': record['audit_started'], 'audit_completed': record['audit_completed'],
            'epoch_audit': record['epoch_audit'], 'next_action': 'delivery_preflight'}


def _commit_actor(root, run_id, evidence, payload, operation='COMMIT'):
    from execution_identity import identity_request, resolve_identity, critical_denial
    actor = resolve_identity(identity_request(root, run_id, payload or {}),
                             evidence.attest_execution_identity if evidence else None)
    denial = critical_denial(operation, actor)
    if denial:
        raise TransitionError(denial)
    return actor


def _git_bytes(root, *args, input=None):
    if any(key in os.environ for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE',
                                         'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES')):
        raise TransitionError('GIT_CONTEXT_NOT_BOUND')
    result = subprocess.run(['git', '-C', str(root), *args], input=input, capture_output=True, check=True)
    return result.stdout


def _staged_paths(root):
    return {os.fsdecode(p) for p in _git_bytes(root, 'diff', '--cached', '--name-only', '--no-renames', '-z').split(b'\0') if p}


def _preserved_files(root, excluded):
    from bounded_authorization import file_hash
    paths = {os.fsdecode(p) for p in _git_bytes(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').split(b'\0') if p}
    return {p: file_hash(root, p) for p in sorted(paths - set(excluded))}


def _commit_gates(root, run_id, proposal_id=None):
    facts = guard.load_project_facts(root)
    if facts.core_provenance:
        from framework_update_recovery import verify_recovery_tools
        verify_recovery_tools(root, facts.core_provenance)
    bounded = getattr(facts, 'bounded_operation', {})
    if bounded and bounded.get('proposal', {}).get('proposal_id') == proposal_id:
        facts.bounded_operation = {}
    verdict = guard.delivery_authorization(facts, 'CONTROLLED_MUTATION', run_id, require_implementing=False)
    if verdict['verdict'] != 'pass':
        raise TransitionError('|'.join(f['code'] for f in verdict['must_findings']) or 'COMMIT_NOT_AUTHORIZED')
    return facts


def _blob_for_path(root, path):
    file = safe_path(root, path)
    if not file.exists():
        return None
    attributes = _git_bytes(root, 'check-attr', '-z', 'filter', 'working-tree-encoding', '--', path).split(b'\0')
    if any(value not in {b'unspecified', b'unset'} for value in attributes[2::3]):
        raise TransitionError('COMMIT_EXTERNAL_FILTER_NOT_SUPPORTED')
    return _git_bytes(root, 'hash-object', '--path=' + path, '--stdin', input=file.read_bytes()).decode().strip()


def _validate_staged(root, proposal, *, exact=False):
    desired = set(proposal['desired_staged_set'])
    staged = _staged_paths(root)
    if not staged <= desired or (exact and staged != desired):
        raise TransitionError('STAGED_SCOPE_MISMATCH')
    entries = {}
    for item in _git_bytes(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if not item:
            continue
        info, name = item.split(b'\t', 1)
        mode, blob, stage = info.decode().split()
        if stage != '0':
            raise TransitionError('GIT_OPERATION_IN_PROGRESS')
        entries[os.fsdecode(name)] = blob
    runtime_deletions = set(proposal.get('runtime_delta', {}).get('paths', []))
    for path in staged:
        expected = None if path in runtime_deletions else _blob_for_path(root, path)
        if entries.get(path) != expected:
            raise TransitionError('STAGED_CONTENT_MISMATCH')


def _validate_commit_proposal(root, proposal):
    from protected_git import protected
    if proposal['operation_type'] not in {'MAIN_COMMIT', 'FRAMEWORK_UPDATE_COMPLETION'}:
        raise TransitionError('COMMIT_PROPOSAL_OPERATION_INVALID')
    if proposal['operation_type'] == 'FRAMEWORK_UPDATE_COMPLETION':
        # Core scope must come from the canonical update attestation validator, never raw filenames.
        import framework_update_recovery
        validator = getattr(framework_update_recovery, 'validate_completion_proposal', None)
        if validator is None:
            raise TransitionError('UPDATE_COMPLETION_VALIDATOR_UNAVAILABLE')
        validator(root, proposal)
    from runtime_transition_recovery import pending_delta
    delta = pending_delta(root)
    if proposal.get('runtime_delta', {}) != delta:
        raise TransitionError('COMMIT_RUNTIME_DELTA_NOT_ATTESTED')
    runtime_deletions = set(delta.get('paths', []))
    paths = proposal['allowed_paths']
    if (not isinstance(paths, list) or not paths or len(set(paths)) != len(paths)
            or not set(proposal['desired_staged_set']) <= set(paths) | runtime_deletions
            or not runtime_deletions <= set(proposal['desired_staged_set'])):
        raise TransitionError('COMMIT_SCOPE_INVALID')
    for path in paths:
        if not isinstance(path, str) or Path(path).is_absolute() or path != Path(path).as_posix() or path.startswith('.git/') or path == '.git':
            raise TransitionError('COMMIT_SCOPE_INVALID')
        safe_path(root, path)
        if protected(path) and proposal['operation_type'] != 'FRAMEWORK_UPDATE_COMPLETION':
            raise TransitionError('COMMIT_PROTECTED_SCOPE')
    if Path(_git_bytes(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != Path(root).resolve():
        raise TransitionError('GIT_WORKTREE_NOT_BOUND')
    _validate_staged(root, proposal)
    _commit_gates(root, proposal['run_id'], proposal['proposal_id'])


def prepare_commit(root, paths, message, run_id):
    import bounded_authorization as authorization
    root = Path(root).resolve()
    if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', run_id):
        raise TransitionError('HEAD_TRANSITION_RUN_REQUIRED')
    if status(root).get('state') not in TERMINAL | {None}:
        raise TransitionError('HEAD_TRANSITION_INCOMPLETE')
    if identity(root)['branch'] == 'HEAD':
        raise TransitionError('HEAD_TRANSITION_DETACHED_BASE')
    if not isinstance(message, str) or not message.strip() or '\0' in message or len(message) > 16000:
        raise TransitionError('COMMIT_MESSAGE_INVALID')
    facts = _commit_gates(root, run_id)
    from runtime_transition_recovery import pending_delta
    delta = pending_delta(root)
    paths = sorted(paths)
    binding = authorization.snapshot(root, paths)
    proposal = {'proposal_id': 'BOP-' + uuid.uuid4().hex, 'operation_type': 'MAIN_COMMIT',
                **{key: binding[key] for key in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')},
                'run_id': run_id, 'allowed_paths': paths, 'expected_path_hashes': binding['files'],
                'desired_staged_set': sorted(set(paths) | set(delta.get('paths', []))), 'runtime_delta': delta,
                'forbidden_paths': ['.git/', '.mxagile/state/', '.concord/'],
                'command_class': 'MAIN_COMMIT_TRANSACTION', 'commit_message': message,
                'authority': 'TRUSTED_HOST_MISSION_DELEGATION_OR_HUMAN_APPROVAL', 'guard_blocker': None,
                'validation_results': {'mission_id': facts.mission['mission_id'], 'wave_id': facts.mission['active_wave'],
                                       'phase': facts.process_state['waves'][facts.mission['active_wave']]['phase']},
                'postconditions': ['EXPECTED_HEAD', 'EPOCH_RECONCILED', 'EXPLICIT_SHA_METADATA', 'NEXT_WRITE_ALLOWED'],
                'expiry': authorization.expiry(), 'one_shot': True}
    _validate_commit_proposal(root, proposal)
    for path in paths:
        _blob_for_path(root, path)
    return authorization.propose(root, proposal)


def note_inventory(root, commits):
    result = []
    for commit in dict.fromkeys(commits):
        if not re.fullmatch(r'[a-fA-F0-9]{7,64}', commit or ''):
            raise TransitionError('METADATA_EXPLICIT_SHA_REQUIRED')
        sha = git(root, 'rev-parse', '--verify', commit + '^{commit}')
        note = subprocess.run(['git', '-C', str(root), 'notes', '--ref=mx_metadata', 'show', sha], capture_output=True, text=True)
        if note.returncode == 1:
            state, version = 'NOTE_MISSING', None
        elif note.returncode:
            raise TransitionError('MENDIX_METADATA_NOT_OBSERVABLE')
        else:
            state, version = 'NOTE_INVALID', None
            try:
                value = json.loads(note.stdout)
                version = value.get('ModelerVersion') if isinstance(value, dict) else None
                if isinstance(version, str) and version.strip().lower() in {'unknown', '(unknown)'}:
                    state = 'NOTE_PLACEHOLDER_UNKNOWN'
                elif (isinstance(version, str) and re.fullmatch(r'\d+\.\d+\.\d+(?:\.\d+)?', version)
                      and value.get('HasModelerVersion') is True):
                    state = 'NOTE_VALID'
            except (ValueError, TypeError):
                pass
        result.append({'sha': sha, 'state': state, 'ModelerVersion': version,
                       'remote_state': 'NOT_OBSERVABLE'})
    return result


def _write_mendix_note(root, mpr, sha):
    resolver = root / '.mxagile/tools/Resolve-MxAgileMxcli.ps1'
    if not resolver.is_file():
        resolver = guard.SCRIPTS_DIR / 'Resolve-MxAgileMxcli.ps1'
    resolved = subprocess.run(['pwsh', '-NoProfile', '-File', str(resolver), '-ProjectRoot', str(root)],
                              capture_output=True, text=True, check=True, timeout=30)
    tool = json.loads(resolved.stdout)['path']
    # mxcli/teamserver-git is the only metadata producer. No format/version/force fallback.
    subprocess.run([tool, 'git', 'note', '-p', str(mpr), sha, '--write'], cwd=root,
                   capture_output=True, text=True, check=True, timeout=300)


def _commit_preserved(root, record):
    if _preserved_files(root, record['proposal']['allowed_paths']) != record['preserved_files']:
        raise TransitionError('COMMIT_UNRELATED_FILES_CHANGED')
    if _git_bytes(root, 'ls-files', '--stage', '-z').hex() != record['post_index']:
        raise TransitionError('COMMIT_INDEX_CHANGED')
    from bounded_authorization import file_hash
    if {p: file_hash(root, p) for p in record['proposal']['allowed_paths']} != record['proposal']['expected_path_hashes']:
        raise TransitionError('COMMIT_PAYLOAD_CHANGED')


def _finish_commit_metadata(root, record):
    import bounded_authorization as authorization
    _bound_postflight(root, record)
    if not _checkpoint_written(root, record):
        raise TransitionError('HEAD_TRANSITION_EPOCH_NOT_ATTESTED')
    record['state'] = 'METADATA_PENDING'
    _save(root, record)
    try:
        commits = record['known_commits']
        if record['mpr']:
            for item in note_inventory(root, commits):
                if item['state'] != 'NOTE_VALID':
                    _write_mendix_note(root, safe_path(root, record['mpr']), item['sha'])
                    _commit_preserved(root, record)
                    if identity(root) != record['post_identity']:
                        raise TransitionError('HEAD_TRANSITION_POST_STATE_CHANGED')
            record['metadata'] = note_inventory(root, commits)
            if any(item['state'] != 'NOTE_VALID' for item in record['metadata']):
                raise TransitionError('MENDIX_COMMIT_METADATA_INCOMPLETE')
        else:
            record['metadata'] = {'state': 'NOT_APPLICABLE_NO_MPR'}
        _bound_postflight(root, record)
        record['audit_completed'] = _audit(root, record, 'run_completed')
        if record['audit_started'] != 'RECORDED' or record['audit_completed'] != 'RECORDED':
            raise TransitionError('COMMIT_AUDIT_UNAVAILABLE')
        authorization.finish(root, record['proposal']['proposal_id'], record['lease_id'],
                             {'head': record['post_identity']['head'], 'metadata': record['metadata']}, complete=True)
        record['state'] = 'COMPLETED'
        record['completion_state'] = 'MENDIX_COMMIT_COMPLETE' if record['mpr'] else 'LOCAL_COMMIT_COMPLETE'
        _save(root, record)
        return {'state': 'COMPLETED', 'completion_state': record['completion_state'],
                'transition_id': record['transition_id'], 'head': record['post_identity']['head'],
                'epoch_advanced': True, 'metadata': record['metadata'], 'next_action': 'delivery_preflight'}
    except BaseException as exc:
        record['state'] = 'MENDIX_COMMIT_METADATA_INCOMPLETE'
        record['failure'] = str(exc)
        _save(root, record)
        authorization.finish(root, record['proposal']['proposal_id'], record['lease_id'],
                             {'head': record['post_identity']['head'], 'reason': str(exc)}, complete=False, incomplete=True)
        raise TransitionError('MENDIX_COMMIT_METADATA_INCOMPLETE: ' + str(exc)) from exc


def _metadata_repair_bound(root, record, proposal_id=None):
    import bounded_authorization as authorization
    source = authorization.load(root, record['proposal']['proposal_id'])
    source_metadata = ((source.get('audit') or [{}])[-1].get('result') or {}).get('metadata')
    if (source['state'] != 'CONSUMED'
            or source['proposal'].get('operation_type') not in {'MAIN_COMMIT', 'FRAMEWORK_UPDATE_COMPLETION'}
            or not isinstance(source_metadata, list) or any(not isinstance(item, dict) for item in source_metadata)
            or [item.get('sha') for item in source_metadata] != record.get('known_commits')
            or source.get('lease_id') != record['lease_id']
            or source['proposal_hash'] != authorization.digest(record['proposal'])
            or not source.get('audit') or source['audit'][-1].get('state') != 'CONSUMED'
            or (source['audit'][-1].get('result') or {}).get('head') != record['post_identity']['head']
            or record.get('operation') != 'commit' or not record.get('post_verified')
            or record.get('git_exit_code') != 0 or not record.get('mpr')
            or identity(root) != record['post_identity'] or _reflog(root) != record['post_reflog']
            or _git_bytes(root, 'rev-parse', 'HEAD^{tree}').decode().strip() != record['expected_tree']):
        raise TransitionError('METADATA_REPAIR_SOURCE_NOT_ATTESTED')
    safe_path(root, record['mpr'])
    facts = guard.load_project_facts(root)
    if (facts.mission.get('mission_id') != record['mission_id']
            or facts.mission.get('active_wave') != record['wave_id']
            or facts.process_state['waves'][record['wave_id']]['phase'] != record['phase']):
        raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
    if facts.core_provenance:
        from framework_update_recovery import verify_recovery_tools
        verify_recovery_tools(root, facts.core_provenance)
    facts.head_transition = {}
    bounded = getattr(facts, 'bounded_operation', {})
    if bounded and bounded.get('proposal', {}).get('proposal_id') == proposal_id:
        facts.bounded_operation = {}
    verdict = guard.delivery_authorization(facts, 'CONTROLLED_MUTATION', record['run_id'], require_implementing=False)
    if verdict['verdict'] != 'pass':
        raise TransitionError('|'.join(f['code'] for f in verdict['must_findings']) or 'METADATA_REPAIR_NOT_AUTHORIZED')
    return source


def _validate_metadata_repair(root, record, proposal):
    source = _metadata_repair_bound(root, record, proposal['proposal_id'])
    expected = {'operation_type': 'MAIN_COMMIT_METADATA_REPAIR', 'command_class': 'EXPLICIT_SHA_MX_METADATA_REPAIR',
                'transition_id': record['transition_id'], 'run_id': record['run_id'],
                'source_proposal_hash': source['proposal_hash'], 'source_lease_id': record['lease_id'],
                'HEAD': record['post_identity']['head'], 'mpr': record['mpr'],
                'known_commits': record['known_commits'], 'note_ref': 'refs/notes/mx_metadata', 'commit_message': None,
                'allowed_paths': [], 'expected_path_hashes': {}, 'desired_staged_set': []}
    if any(proposal.get(key) != value for key, value in expected.items()):
        raise TransitionError('METADATA_REPAIR_SCOPE_INVALID')


def _repair_commit_metadata(root, record, actor, evidence):
    import bounded_authorization as authorization
    from execution_identity import summary
    recovery = record.get('metadata_recovery', {})
    plan = authorization.load(root, recovery['proposal_id']) if recovery else None
    if plan and plan['state'] == 'CONSUMED':
        if all(item['state'] == 'NOTE_VALID' for item in note_inventory(root, record['known_commits'])):
            _validate_metadata_repair(root, record, plan['proposal'])
            record['state'] = 'COMPLETED'
            record['metadata'] = note_inventory(root, record['known_commits'])
            recovery['state'] = 'COMPLETED'
            recovery['resolution'] = 'BOUNDED_METADATA_REPAIR'
            _save(root, record)
            return {'state': 'COMPLETED', 'transition_id': record['transition_id'], 'metadata': record['metadata'],
                    'epoch_advanced': False, 'resolution': recovery['resolution'], 'next_action': 'delivery_preflight'}
        record.setdefault('metadata_recovery_history', []).append(copy.deepcopy(recovery))
        plan = None
    source = _metadata_repair_bound(root, record, plan['proposal']['proposal_id'] if plan else None)
    if plan is None:
        binding = authorization.snapshot(root, [])
        proposal = {'proposal_id': 'BOP-' + uuid.uuid4().hex, 'operation_type': 'MAIN_COMMIT_METADATA_REPAIR',
                    **{key: binding[key] for key in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')},
                    'run_id': record['run_id'], 'transition_id': record['transition_id'],
                    'allowed_paths': [], 'expected_path_hashes': {}, 'desired_staged_set': [],
                    'forbidden_paths': ['PRODUCT_WRITES', 'INDEX_WRITES', 'HEAD_WRITES', 'PUSH', 'OTHER_NOTES_REFS'],
                    'command_class': 'EXPLICIT_SHA_MX_METADATA_REPAIR', 'mpr': record['mpr'], 'commit_message': None,
                    'known_commits': list(record['known_commits']), 'note_ref': 'refs/notes/mx_metadata',
                    'source_proposal_hash': source['proposal_hash'], 'source_lease_id': record['lease_id'],
                    'authority': 'TRUSTED_HOST_MAIN_SCOPE_DELEGATION', 'guard_blocker': 'MENDIX_METADATA_DEGRADED',
                    'validation_results': {'mission_id': record['mission_id'], 'wave_id': record['wave_id']},
                    'postconditions': ['HEAD_UNCHANGED', 'EPOCH_UNCHANGED', 'WORKTREE_INDEX_PRESERVED', 'KNOWN_SHA_NOTES_VALID'],
                    'expiry': authorization.expiry(), 'one_shot': True}
        plan = authorization.propose(root, proposal)
        recovery = {'proposal_id': proposal['proposal_id'], 'state': 'PROPOSED', 'execution_identity': summary(actor)}
        record['metadata_recovery'] = recovery
        _save(root, record)
    validator = lambda proposal: _validate_metadata_repair(root, record, proposal)
    if plan['state'] == 'PROPOSED' and evidence and evidence.authorize_main_commit:
        approval = evidence.authorize_main_commit(copy.deepcopy(plan['proposal']), actor)
        plan = authorization.grant_main_commit(root, plan['proposal']['proposal_id'], approval, validator)
    if plan['state'] == 'AUTHORIZED':
        plan = authorization.consume(root, plan['proposal']['proposal_id'], plan['proposal_hash'], validator)
    if plan['state'] not in {'EXECUTING', 'INCOMPLETE'}:
        raise TransitionError('METADATA_REPAIR_AUTHORITY_NOT_ATTESTED')
    validator(plan['proposal'])
    recovery.update(state='EXECUTING', lease_id=plan['lease_id'])
    record['state'] = 'METADATA_PENDING'
    _save(root, record)
    before = (_preserved_files(root, []), _git_bytes(root, 'ls-files', '--stage', '-z'),
              authorization.file_hash(root, '.concord/context-epoch.yaml'))
    try:
        if not recovery.get('audit_started'):
            append_event(root, 'run_started', run_id='RUN-' + plan['proposal']['proposal_id'],
                         parent_run_id=record['run_id'], mission_id=record['mission_id'], wave_id=record['wave_id'],
                         actor='main_commit_metadata_repair', host='mxagile',
                         payload={'transition_id': record['transition_id'], 'known_commits': plan['proposal']['known_commits']})
            recovery['audit_started'] = 'RECORDED'
            _save(root, record)
        for item in note_inventory(root, plan['proposal']['known_commits']):
            if item['state'] != 'NOTE_VALID':
                _write_mendix_note(root, safe_path(root, plan['proposal']['mpr']), item['sha'])
            after = (_preserved_files(root, []), _git_bytes(root, 'ls-files', '--stage', '-z'),
                     authorization.file_hash(root, '.concord/context-epoch.yaml'))
            if after != before:
                raise TransitionError('METADATA_REPAIR_UNRELATED_STATE_CHANGED')
            validator(plan['proposal'])
        metadata = note_inventory(root, plan['proposal']['known_commits'])
        if any(item['state'] != 'NOTE_VALID' for item in metadata):
            raise TransitionError('MENDIX_COMMIT_METADATA_INCOMPLETE')
        append_event(root, 'run_completed', run_id='RUN-' + plan['proposal']['proposal_id'],
                     parent_run_id=record['run_id'], mission_id=record['mission_id'], wave_id=record['wave_id'],
                     actor='main_commit_metadata_repair', host='mxagile',
                     payload={'transition_id': record['transition_id'], 'resolution': 'BOUNDED_METADATA_REPAIR',
                              'known_commits': plan['proposal']['known_commits']})
        authorization.finish(root, plan['proposal']['proposal_id'], plan['lease_id'],
                             {'head': record['post_identity']['head'], 'metadata': metadata}, complete=True)
    except BaseException as exc:
        recovery.update(state='INCOMPLETE', failure=str(exc))
        record['state'] = 'MENDIX_COMMIT_METADATA_INCOMPLETE'
        _save(root, record)
        authorization.finish(root, plan['proposal']['proposal_id'], plan['lease_id'],
                             {'reason': str(exc)}, complete=False, incomplete=True)
        raise
    record['metadata'] = metadata
    record['state'] = 'COMPLETED'
    recovery.update(state='COMPLETED', resolution='BOUNDED_METADATA_REPAIR')
    _save(root, record)
    return {'state': 'COMPLETED', 'transition_id': record['transition_id'], 'metadata': metadata,
            'epoch_advanced': False, 'resolution': recovery['resolution'], 'next_action': 'delivery_preflight'}


def _execute_commit(root, args, run_id, *, evidence, payload, timeout):
    import bounded_authorization as authorization
    from execution_identity import summary
    if len(args) != 2:
        raise TransitionError('COMMIT_PROPOSAL_REQUIRED')
    actor = _commit_actor(root, run_id, evidence, payload)
    plan = authorization.load(root, args[1])
    if plan['proposal'].get('run_id') != run_id:
        raise TransitionError('COMMIT_RUN_MISMATCH')
    validator = lambda proposal: _validate_commit_proposal(root, proposal)
    if plan['state'] == 'PROPOSED' and evidence and evidence.authorize_main_commit:
        approval = evidence.authorize_main_commit(copy.deepcopy(plan['proposal']), actor)
        authorization.grant_main_commit(root, args[1], approval, validator)
    directory = safe_path(root, '.mxagile/state/runs')
    directory.mkdir(parents=True, exist_ok=True)
    with _FileLock(_transition_lock(root)):
        if status(root).get('state') not in TERMINAL | {None}:
            raise TransitionError('HEAD_TRANSITION_INCOMPLETE')
        lease = authorization.consume(root, args[1], plan['proposal_hash'], validator)
        proposal = lease['proposal']
        facts = _commit_gates(root, run_id, args[1])
        previous = status(root)
        record = {'schema_version': 1, 'transition_id': 'HEADTX-' + uuid.uuid4().hex, 'operation': 'commit',
                  'state': 'RUNNING', 'base': identity(root), 'epoch_sha256': proposal['context_epoch'],
                  'proposal': proposal, 'lease_id': lease['lease_id'], 'run_id': run_id,
                  'mission_id': facts.mission['mission_id'], 'wave_id': facts.mission['active_wave'],
                  'phase': facts.process_state['waves'][facts.mission['active_wave']]['phase'],
                  'execution_identity': summary(actor), 'preserved_files': _preserved_files(root, proposal['allowed_paths']),
                  'known_commits': previous.get('known_commits', []),
                  'previous_runtime_resolution': proposal.get('runtime_delta', {})}
        mprs = list(root.glob('*.mpr'))
        if len(mprs) > 1 or (not mprs and (root / 'mprcontents').exists()):
            raise TransitionError('COMMIT_MPR_NOT_OBSERVABLE')
        record['mpr'] = mprs[0].relative_to(root).as_posix() if mprs else None
        record['audit_started'] = _audit(root, record, 'run_started')
        _save(root, record)
        try:
            remaining = sorted(set(proposal['desired_staged_set']) - _staged_paths(root))
            if remaining:
                _git_bytes(root, '--literal-pathspecs', 'add', '--', *remaining)
            _validate_staged(root, proposal, exact=True)
            record['expected_tree'] = git(root, 'write-tree')
            message = proposal['commit_message'].rstrip('\n') + '\n'
            env = {**os.environ, 'GIT_REFLOG_ACTION': record['transition_id'], 'GIT_TERMINAL_PROMPT': '0'}
            committed = subprocess.run(['git', '-C', str(root), 'commit', '--cleanup=verbatim', '--file=-'],
                                       input=message, capture_output=True, text=True, env=env, timeout=timeout)
            record['git_exit_code'] = committed.returncode
            record['post_identity'] = identity(root)
            record['post_reflog'] = _reflog(root)
            record['post_index'] = _git_bytes(root, 'ls-files', '--stage', '-z').hex()
            if (committed.returncode or record['post_identity']['branch'] != record['base']['branch']
                    or git(root, 'show', '-s', '--format=%P', 'HEAD').split() != [record['base']['head']]
                    or git(root, 'rev-parse', 'HEAD^{tree}') != record['expected_tree']
                    or record['transition_id'] not in record['post_reflog']
                    or git(root, 'show', '-s', '--format=%B', 'HEAD') != message.rstrip('\n')
                    or _staged_paths(root)):
                raise TransitionError('UNEXPECTED_COMMIT_HEAD_TRANSITION')
            _commit_preserved(root, record)
            record['post_verified'] = True
            record['known_commits'] = list(dict.fromkeys(record['known_commits'] + [record['post_identity']['head']]))
            record['state'] = 'RESYNC_REQUIRED'
            _save(root, record)
            return _finish(root, record)
        except BaseException as exc:
            if record.get('state') != 'MENDIX_COMMIT_METADATA_INCOMPLETE':
                record['state'] = 'RESYNC_REQUIRED' if record.get('post_verified') else 'TRANSITION_INCOMPLETE'
                record['failure'] = str(exc)
                _save(root, record)
                authorization.finish(root, args[1], lease['lease_id'], {'reason': str(exc)}, complete=False, incomplete=True)
            raise


def execute(root, args, run_id, *, timeout=300, evidence=None, payload=None):
    if args[:1] == ['commit']:
        return _execute_commit(Path(root).resolve(), args, run_id, evidence=evidence, payload=payload, timeout=timeout)
    root = Path(root).resolve()
    directory = safe_path(root, '.mxagile/state/runs')
    directory.mkdir(parents=True, exist_ok=True)
    with _FileLock(_transition_lock(root)):
        facts = preflight(root, args, run_id)
        from local_runtime_exclusions import configure
        configure(root)
        op, refs = arguments(args)
        base = identity(root)
        epoch_path = safe_path(root, '.concord/context-epoch.yaml')
        epoch_sha = hashlib.sha256(epoch_path.read_bytes()).hexdigest()
        if op == 'pull':
            branch = base['branch']
            remote = refs[0] if refs else git(root, 'config', f'branch.{branch}.remote')
            ref = refs[1] if refs else git(root, 'config', f'branch.{branch}.merge')
            git(root, 'fetch', '--', remote, ref)
            target = git(root, 'rev-parse', 'FETCH_HEAD')
        else:
            target = git(root, 'rev-parse', '--verify', refs[0] + '^{commit}')
        if identity(root) != base or hashlib.sha256(epoch_path.read_bytes()).hexdigest() != epoch_sha:
            raise TransitionError('HEAD_TRANSITION_PREFLIGHT_CHANGED')
        record = {'schema_version': 1, 'transition_id': 'HEADTX-' + uuid.uuid4().hex, 'state': 'RUNNING',
                  'operation': op, 'arguments': args, 'base': base, 'target': target, 'epoch_sha256': epoch_sha,
                  'run_id': run_id, 'mission_id': facts.mission['mission_id'], 'wave_id': facts.mission['active_wave']}
        if op == 'rebase':
            candidates = {line.split()[1] for line in git(root, 'cherry', target, base['head']).splitlines() if line.startswith('+ ')}
            replay = git(root, 'rev-list', '--reverse', target + '..' + base['head']).splitlines()
            record['expected_patches'] = [_patch_id(root, commit) for commit in replay if commit in candidates]
        before_reflog = _reflog(root)
        record['audit_started'] = _audit(root, record, 'run_started')
        from runtime_transition_recovery import capture, detect
        capture(root, record)
        _save(root, record)
        env = {**os.environ, 'GIT_REFLOG_ACTION': record['transition_id'], 'GIT_TERMINAL_PROMPT': '0', 'GIT_EDITOR': 'true'}
        command = list(args)
        if op != 'pull':
            command[-1] = target
        if op == 'pull' and '--no-rebase' not in command:
            command.insert(1, '--no-rebase')
        try:
            result = subprocess.run([shutil.which('git') or 'git', '-C', str(root), *command],
                                    capture_output=True, text=True, timeout=timeout, env=env)
            record['git_exit_code'] = result.returncode
            record['post_identity'] = identity(root)
            record['post_reflog'] = _reflog(root)
            if result.returncode or unsettled(root):
                if git(root, 'ls-files', '-u'):
                    raise TransitionError('MERGE_RESOLUTION_REQUIRED' if op in {'pull', 'merge'} else 'GIT_RESOLUTION_REQUIRED')
                if result.returncode:
                    raise TransitionError('GIT_OPERATION_INCOMPLETE')
                from local_runtime_exclusions import tracked_runtime
                from runtime_transition_recovery import _product_clean
                collisions = tracked_runtime(root, 'HEAD')
                if not collisions:
                    raise TransitionError('GIT_OPERATION_INCOMPLETE')
                try:
                    _product_clean(root, set(collisions))
                except ValueError as error:
                    raise TransitionError('GIT_OPERATION_INCOMPLETE') from error
            if record['post_identity']['branch'] != base['branch']:
                raise TransitionError('HEAD_TRANSITION_BRANCH_CHANGED')
            if record['post_reflog'] != before_reflog and record['transition_id'] not in record['post_reflog'].split('\0', 1)[-1]:
                raise TransitionError('UNEXPECTED_HEAD_CHANGE')
            if op in {'pull', 'merge'} and record['post_identity']['head'] != base['head']:
                parents = git(root, 'show', '-s', '--format=%P', 'HEAD').split()
                if record['post_identity']['head'] != target:
                    expected_tree = git(root, 'merge-tree', '--write-tree', base['head'], target).splitlines()[0]
                    if parents != [base['head'], target] or git(root, 'rev-parse', 'HEAD^{tree}') != expected_tree:
                        raise TransitionError('UNEXPECTED_HEAD_CHANGE')
            if op == 'cherry-pick' and record['post_identity']['head'] != base['head']:
                if (git(root, 'show', '-s', '--format=%P', 'HEAD').split() != [base['head']]
                        or _patch_id(root, 'HEAD') != _patch_id(root, target)):
                    raise TransitionError('UNEXPECTED_HEAD_CHANGE')
            if op == 'rebase' and record['post_identity']['head'] != base['head']:
                git(root, 'merge-base', '--is-ancestor', target, 'HEAD')
                replay = git(root, 'rev-list', '--reverse', target + '..HEAD').splitlines()
                if [_patch_id(root, commit) for commit in replay] != record['expected_patches']:
                    raise TransitionError('UNEXPECTED_HEAD_CHANGE')
            record['post_verified'] = True
            record['state'] = 'RESYNC_REQUIRED'
            if detect(root, record):
                raise TransitionError('TRACKED_RUNTIME_COLLISION')
            _save(root, record)
            return _finish(root, record)
        except BaseException as exc:
            record['state'] = 'RESYNC_REQUIRED' if record.get('post_verified') else 'TRANSITION_INCOMPLETE'
            record['failure'] = str(exc) if isinstance(exc, TransitionError) else type(exc).__name__
            _save(root, record)
            raise


def resume(root, transition_id, *, evidence=None, payload=None):
    root = Path(root).resolve()
    with _FileLock(_transition_lock(root)):
        record = status(root)
        if record.get('runtime_collisions'):
            if record.get('transition_id') != transition_id:
                raise TransitionError('HEAD_TRANSITION_NOT_RESUMABLE')
            if record.get('runtime_recovery', {}).get('lease_id'):
                from runtime_transition_recovery import repair
                return repair(root, transition_id, evidence=evidence, payload=payload)
            raise TransitionError('TRACKED_RUNTIME_COLLISION: explicit bounded runtime repair required')
        if record.get('operation') == 'commit':
            actor = _commit_actor(root, record['run_id'], evidence, payload, 'COMMIT_METADATA')
            if record.get('transition_id') != transition_id:
                raise TransitionError('HEAD_TRANSITION_NOT_RESUMABLE')
            if record.get('metadata_recovery') or (record['state'] == 'COMPLETED' and record.get('mpr')
                    and any(item['state'] != 'NOTE_VALID' for item in note_inventory(root, record['known_commits']))):
                return _repair_commit_metadata(root, record, actor, evidence)
            if record['state'] in COMMIT_STATES:
                return _finish_commit_metadata(root, record)
            if record['state'] == 'RESYNC_REQUIRED':
                return _finish(root, record)
        if record.get('transition_id') != transition_id or record.get('state') not in {'RESYNC_REQUIRED', 'COMPLETED'}:
            raise TransitionError('HEAD_TRANSITION_NOT_RESUMABLE')
        if record['state'] == 'COMPLETED':
            _bound_postflight(root, record)
            return {'state': 'ALREADY_COMPLETED', 'transition_id': transition_id, 'epoch_advanced': False,
                    'next_action': 'delivery_preflight', 'audit_started': record['audit_started'],
                    'audit_completed': record['audit_completed'], 'epoch_audit': record['epoch_audit']}
        return _finish(root, record)


def repair_runtime(root, transition_id, *, evidence=None, payload=None):
    from runtime_transition_recovery import repair
    root = Path(root).resolve()
    with _FileLock(_transition_lock(root)):
        return repair(root, transition_id, evidence=evidence, payload=payload)


def abort(root, transition_id):
    root = Path(root).resolve()
    with _FileLock(_transition_lock(root)):
        record = status(root)
        if record.get('transition_id') != transition_id or record.get('state') not in {'RUNNING', 'TRANSITION_INCOMPLETE'}:
            raise TransitionError('HEAD_TRANSITION_NOT_ABORTABLE')
        current = identity(root)
        if any(current[k] != record['base'][k] for k in ('project_root', 'git_dir')):
            raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
        if current['branch'] != record['base']['branch']:
            owned_rebase = False
            if record['operation'] == 'rebase' and current['branch'] == 'HEAD':
                for marker in ('rebase-merge', 'rebase-apply'):
                    directory = root / git(root, 'rev-parse', '--git-path', marker)
                    if (directory / 'head-name').is_file() and (directory / 'orig-head').is_file():
                        owned_rebase = ((directory / 'head-name').read_text().strip() == 'refs/heads/' + record['base']['branch']
                                        and (directory / 'orig-head').read_text().strip() == record['base']['head'])
            if not owned_rebase:
                raise TransitionError('HEAD_TRANSITION_SCOPE_CHANGED')
        if unsettled(root):
            op = 'merge' if record['operation'] == 'pull' else record['operation']
            git(root, op, '--abort')
        if identity(root) != record['base'] or unsettled(root):
            raise TransitionError('HEAD_TRANSITION_ABORT_NOT_ATTESTED')
        epoch = safe_path(root, '.concord/context-epoch.yaml')
        if hashlib.sha256(epoch.read_bytes()).hexdigest() != record['epoch_sha256']:
            raise TransitionError('HEAD_TRANSITION_EPOCH_CHANGED')
        record['state'] = 'ABORTED'
        _save(root, record)
        return {'state': 'ABORTED', 'epoch_advanced': False, 'next_action': 'delivery_preflight'}


def parse(args):
    parser = argparse.ArgumentParser()
    parser.add_argument('--project-root', type=Path, required=True)
    commands = parser.add_subparsers(dest='action', required=True)
    run = commands.add_parser('execute')
    run.add_argument('--run-id', required=True)
    run.add_argument('git_args', nargs=argparse.REMAINDER)
    for action in ('resume', 'abort', 'repair-runtime'):
        commands.add_parser(action).add_argument('--transition-id', required=True)
    parsed = parser.parse_args(args)
    if parsed.action == 'execute' and parsed.git_args[:1] == ['--']:
        parsed.git_args = parsed.git_args[1:]
    return parsed


def controlled_call(root, args, *, evidence=None, payload=None):
    try:
        request = parse(args)
    except SystemExit:
        return None
    if request.project_root.resolve() != root:
        return None
    if request.action == 'execute':
        if request.git_args[:1] == ['commit']:
            import bounded_authorization as authorization
            if len(request.git_args) != 2 or not getattr(evidence, 'authorize_main_commit', None):
                return None
            record = authorization.load(root, request.git_args[1])
            if record['proposal']['run_id'] != request.run_id:
                return None
            _commit_actor(root, request.run_id, evidence, payload)
            authorization.validate(root, record, lambda proposal: _validate_commit_proposal(root, proposal))
        else:
            preflight(root, request.git_args, request.run_id)
    else:
        record = status(root)
        if record.get('transition_id') != request.transition_id or record.get('state') in {None, 'INVALID', 'ABORTED'}:
            return None
        if request.action == 'repair-runtime' or record.get('runtime_collisions') and request.action == 'resume':
            from runtime_transition_recovery import validate, administrative_delta
            _commit_actor(root, record['run_id'], evidence, payload)
            if record['state'] == 'COMPLETED':
                administrative_delta(root, record)
            else:
                validate(root, record, repairing=bool(record.get('runtime_recovery', {}).get('lease_id')))
            if not record.get('runtime_recovery', {}).get('lease_id') and not getattr(evidence, 'authorize_runtime_repair', None):
                return None
            if request.action == 'resume' and not record.get('runtime_recovery', {}).get('lease_id'):
                return None
            return 'bounded_runtime_repair'
        if record['state'] == 'COMPLETED':
            if request.action != 'resume':
                return None
            _bound_postflight(root, record)
    return 'head_transition_' + request.action


if __name__ == '__main__':
    try:
        request = parse(sys.argv[1:])
        if request.action == 'execute':
            output = execute(request.project_root, request.git_args, request.run_id)
        else:
            operation = repair_runtime if request.action == 'repair-runtime' else globals()[request.action]
            output = operation(request.project_root, request.transition_id)
        print(json.dumps(output))
    except Exception as exc:
        record, checkpoint_written = {}, False
        try:
            root = request.project_root.resolve()
            record = status(root)
            if record.get('post_identity'):
                checkpoint_written = _checkpoint_written(root, record)
        except Exception:
            pass
        state = record.get('state')
        print(json.dumps({'state': state if state in {'RESYNC_REQUIRED', 'TRANSITION_INCOMPLETE'} else 'TRANSITION_INCOMPLETE',
                          'reason': str(exc), 'transition_id': record.get('transition_id'),
                          'recovery': ('bounded_runtime_repair' if record.get('runtime_collisions')
                                       else 'resume' if state == 'RESYNC_REQUIRED' else 'inspect_or_bound_abort'),
                          'epoch_advanced': checkpoint_written,
                          'checkpoint_state': 'WRITTEN' if checkpoint_written else 'NOT_ATTESTED',
                          'audit_started': record.get('audit_started', 'NOT_OBSERVABLE'),
                          'audit_completed': record.get('audit_completed', 'NOT_OBSERVABLE')}))
        sys.exit(2)
