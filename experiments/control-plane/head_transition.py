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
OPERATIONS = {'pull', 'merge', 'rebase', 'cherry-pick'}


class TransitionError(ValueError):
    pass


def git(root, *args, env=None):
    return subprocess.run([shutil.which('git') or 'git', '-C', str(root), *args],
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def identity(root):
    return {'project_root': str(root), 'git_dir': git(root, 'rev-parse', '--absolute-git-dir'),
            'branch': git(root, 'rev-parse', '--abbrev-ref', 'HEAD'), 'head': git(root, 'rev-parse', 'HEAD')}


def unsettled(root):
    markers = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')
    return bool(git(root, 'status', '--porcelain', '--untracked-files=all')) or any((root / git(root, 'rev-parse', '--git-path', p)).exists() for p in markers)


def status(root):
    path = safe_path(root, STATE_PATH)
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if (value['schema_version'] != 1 or value['operation'] not in OPERATIONS
                or not re.fullmatch(r'HEADTX-[a-f0-9]{32}', value['transition_id'])
                or value['base']['project_root'] != str(root)
                or value['base']['git_dir'] != identity(root)['git_dir']
                or value['state'] not in TERMINAL | {'RUNNING', 'RESYNC_REQUIRED', 'TRANSITION_INCOMPLETE'}):
            raise ValueError('Invalid HEAD transition binding')
        return value
    except (ValueError, KeyError, TypeError):
        return {'state': 'INVALID'}


def arguments(args):
    if not args or args[0] not in OPERATIONS:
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
    atomic_replace(safe_path(root, STATE_PATH), (json.dumps(record, indent=2) + '\n').encode())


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


def _bound_postflight(root, record):
    if record.get('git_exit_code') != 0 or identity(root) != record.get('post_identity') or unsettled(root):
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
    verdict = guard.delivery_authorization(facts, 'INTEGRATION_MUTATION', record['run_id'], require_implementing=True)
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
                                  '-CurrentPhase', 'implementing', '-PreserveEvidence',
                                  '-EpochId', record['transition_id'], '-ExpectedHead', record['post_identity']['head'],
                                  '-ExpectedCheckpointSha256', record['epoch_sha256']],
                                 capture_output=True, text=True, timeout=300)
        if written.returncode:
            raise TransitionError('HEAD_TRANSITION_RESYNC_FAILED')
    if identity(root) != record['post_identity'] or unsettled(root):
        raise TransitionError('HEAD_TRANSITION_POST_STATE_CHANGED')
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
    record['state'] = 'COMPLETED'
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


def execute(root, args, run_id, *, timeout=300):
    root = Path(root).resolve()
    directory = safe_path(root, '.mxagile/state/runs')
    directory.mkdir(parents=True, exist_ok=True)
    with _FileLock(directory / 'head-transition.lock'):
        facts = preflight(root, args, run_id)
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
                raise TransitionError('GIT_OPERATION_INCOMPLETE')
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
            _save(root, record)
            return _finish(root, record)
        except BaseException as exc:
            record['state'] = 'RESYNC_REQUIRED' if record.get('post_verified') else 'TRANSITION_INCOMPLETE'
            record['failure'] = str(exc) if isinstance(exc, TransitionError) else type(exc).__name__
            _save(root, record)
            raise


def resume(root, transition_id):
    root = Path(root).resolve()
    with _FileLock(safe_path(root, '.mxagile/state/runs/head-transition.lock')):
        record = status(root)
        if record.get('transition_id') != transition_id or record.get('state') not in {'RESYNC_REQUIRED', 'COMPLETED'}:
            raise TransitionError('HEAD_TRANSITION_NOT_RESUMABLE')
        if record['state'] == 'COMPLETED':
            _bound_postflight(root, record)
            return {'state': 'ALREADY_COMPLETED', 'transition_id': transition_id, 'epoch_advanced': False,
                    'next_action': 'delivery_preflight', 'audit_started': record['audit_started'],
                    'audit_completed': record['audit_completed'], 'epoch_audit': record['epoch_audit']}
        return _finish(root, record)


def abort(root, transition_id):
    root = Path(root).resolve()
    with _FileLock(safe_path(root, '.mxagile/state/runs/head-transition.lock')):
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
    for action in ('resume', 'abort'):
        commands.add_parser(action).add_argument('--transition-id', required=True)
    parsed = parser.parse_args(args)
    if parsed.action == 'execute' and parsed.git_args[:1] == ['--']:
        parsed.git_args = parsed.git_args[1:]
    return parsed


def controlled_call(root, args):
    try:
        request = parse(args)
    except SystemExit:
        return None
    if request.project_root.resolve() != root:
        return None
    if request.action == 'execute':
        preflight(root, request.git_args, request.run_id)
    else:
        record = status(root)
        if record.get('transition_id') != request.transition_id or record.get('state') in {None, 'INVALID', 'ABORTED'}:
            return None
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
            output = globals()[request.action](request.project_root, request.transition_id)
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
                          'recovery': 'resume' if state == 'RESYNC_REQUIRED' else 'inspect_or_bound_abort',
                          'epoch_advanced': checkpoint_written,
                          'checkpoint_state': 'WRITTEN' if checkpoint_written else 'NOT_ATTESTED',
                          'audit_started': record.get('audit_started', 'NOT_OBSERVABLE'),
                          'audit_completed': record.get('audit_completed', 'NOT_OBSERVABLE')}))
        sys.exit(2)
