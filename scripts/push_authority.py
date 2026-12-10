"""Exact human push scope on the existing one-shot authorization store.

A trusted host supplies HostApproval after explicit user publication permission.
This module only authorizes the exact pending tool call; it never executes Git push
and never treats an agent's JSON, commit authority or CLI flags as user consent.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import os
import re
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import bounded_authorization as authorization
from execution_identity import IdentityRequest, critical_denial, identity_request, resolve_identity, summary

GIT_OVERRIDES = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_CONFIG', 'GIT_CONFIG_COUNT',
                 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM'}


@dataclass(frozen=True)
class PushExecutionContext:
    """Actual pending Git execution namespace attested by the host, not tool JSON."""
    request: IdentityRequest
    project_root: str
    git_dir: str
    git_overrides: tuple = ()


def _git_overrides():
    return tuple(sorted((name, value) for name, value in os.environ.items()
                        if name in GIT_OVERRIDES or name.startswith(('GIT_CONFIG_KEY_', 'GIT_CONFIG_VALUE_'))))


def _safe_configuration(root, remote):
    namespace = GIT_OVERRIDES - {name for name in GIT_OVERRIDES if name.startswith('GIT_CONFIG')}
    if any(name in os.environ for name in namespace):
        raise ValueError('PUSH_GIT_ENVIRONMENT_NOT_BOUND')
    for key in ('push.followTags', 'submodule.recurse', 'remote.' + remote + '.mirror'):
        result = subprocess.run(['git', '-C', str(root), 'config', '--type=bool', '--get', key],
                                capture_output=True, text=True, timeout=20)
        if result.returncode not in {0, 1} or (result.returncode == 0 and result.stdout.strip() != 'false'):
            raise ValueError('PUSH_IMPLICIT_SCOPE_EXPANSION')
    for key in ('push.recurseSubmodules', 'push.pushOption'):
        option = '--get' if key == 'push.recurseSubmodules' else '--get-all'
        result = subprocess.run(['git', '-C', str(root), 'config', option, key],
                                capture_output=True, text=True, timeout=20)
        values = result.stdout.strip().splitlines()
        blocked = (any(value.strip().lower() not in {'', 'no', 'false', 'off', '0'} for value in values)
                   if key == 'push.recurseSubmodules' else any(value.strip() for value in values))
        if result.returncode not in {0, 1} or blocked:
            raise ValueError('PUSH_IMPLICIT_SCOPE_EXPANSION')


def _git(root, *args):
    return authorization.git(root, *args).decode('utf-8').strip()


def _target(remote, branch):
    if not isinstance(remote, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', remote):
        raise ValueError('PUSH_REMOTE_INVALID')
    if (not isinstance(branch, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]*', branch)
            or subprocess.run(['git', 'check-ref-format', 'refs/heads/' + branch],
                              capture_output=True, timeout=20).returncode):
        raise ValueError('PUSH_TARGET_INVALID')
    return 'refs/heads/' + branch


def _publication(root, remote, branch, force):
    target = _target(remote, branch)
    _safe_configuration(root, remote)
    binding = authorization.snapshot(root, [])
    if binding['branch'] == 'HEAD':
        raise ValueError('PUSH_BRANCH_REQUIRED')
    urls = _git(root, 'remote', 'get-url', '--push', '--all', remote).splitlines()
    if len(urls) != 1 or not urls[0] or urls[0].startswith('-') or '::' in urls[0]:
        raise ValueError('PUSH_REMOTE_UNSAFE')
    url = urls[0]
    parsed = urlsplit(url)
    if parsed.password or (parsed.scheme in {'http', 'https'} and (parsed.username or parsed.query)):
        raise ValueError('PUSH_REMOTE_SENSITIVE')
    rows = _git(root, 'ls-remote', '--refs', url, target).splitlines()
    if len(rows) > 1 or (rows and rows[0].split()[-1] != target):
        raise ValueError('PUSH_REMOTE_STATE_UNAVAILABLE')
    remote_head = rows[0].split()[0] if rows else None
    if remote_head is not None and not re.fullmatch(r'[a-f0-9]{40,64}', remote_head):
        raise ValueError('PUSH_REMOTE_STATE_UNAVAILABLE')
    if remote_head and not force:
        result = subprocess.run(['git', '-C', str(root), 'merge-base', '--is-ancestor',
                                 remote_head, binding['HEAD']], capture_output=True, timeout=20)
        if result.returncode:
            raise ValueError('PUSH_NON_FAST_FORWARD_OR_REMOTE_OBJECT_UNAVAILABLE')
    excluded = ['^' + remote_head] if remote_head else []
    commits = _git(root, 'rev-list', '--reverse', binding['HEAD'], *excluded).splitlines()
    paths = sorted(set(_git(root, 'log', '--format=', '--name-only', '--no-renames',
                            binding['HEAD'], *excluded).splitlines()))
    if not commits:
        raise ValueError('PUSH_NOTHING_TO_PUBLISH')
    return {'repository': binding['repository'], 'worktree': binding['worktree'],
            'branch': binding['branch'], 'HEAD': binding['HEAD'], 'remote': remote,
            'remote_url': url, 'target_ref': target, 'remote_HEAD': remote_head,
            'commits': commits, 'paths': paths, 'force': force}


def prepare(root, remote, target_branch, run_id, *, evidence, payload, review, force=False):
    root = Path(root).resolve()
    actor = resolve_identity(identity_request(root, run_id, payload), evidence.attest_execution_identity)
    denial = critical_denial('PUSH', actor)
    if denial:
        raise ValueError(denial)
    if type(force) is not bool or not isinstance(review, dict) or any(
            not isinstance(review.get(key), str) or not review[key].strip()
            for key in ('tests_status', 'risks', 'secret_privacy')):
        raise ValueError('PUSH_REVIEW_REQUIRED')
    import head_transition
    head_transition._commit_gates(root, run_id)
    publication = _publication(root, remote, target_branch, force)
    binding = authorization.snapshot(root, publication['paths'])
    proposal = {key: binding[key] for key in ('repository', 'worktree', 'branch', 'HEAD', 'context_epoch')}
    proposal.update(proposal_id='BOP-' + uuid.uuid4().hex, operation_type='MAIN_PUSH', run_id=run_id,
        allowed_paths=publication['paths'], expected_path_hashes=binding['files'], desired_staged_set=[],
        forbidden_paths=[], command_class='EXACT_MAIN_PUSH', commit_message=None,
        authority='EXPLICIT_HOST_USER_PUSH_APPROVAL_REQUIRED', guard_blocker='PUBLICATION_REQUIRES_DEVELOPER_APPROVAL',
        validation_results=copy.deepcopy(review), postconditions=['EXACT_APPROVED_PUBLICATION_SCOPE'],
        expiry=authorization.expiry(), one_shot=True, publication=publication)
    return authorization.propose(root, proposal)


def _validate(root, proposal):
    if proposal.get('operation_type') != 'MAIN_PUSH':
        raise ValueError('PUSH_APPROVAL_SCOPE_MISMATCH')
    scope = proposal['publication']
    branch = scope['target_ref'].removeprefix('refs/heads/')
    if _publication(root, scope['remote'], branch, scope['force']) != scope:
        raise ValueError('PUSH_SCOPE_CHANGED_REQUIRES_NEW_APPROVAL')
    import head_transition
    head_transition._commit_gates(root, proposal['run_id'], proposal['proposal_id'])


def authorize_call(root, payload, actor, evidence):
    denial = critical_denial('PUSH', actor)
    if denial:
        raise ValueError(denial)
    provider = getattr(evidence, 'authorize_push', None)
    if provider is None:
        raise ValueError('PUBLICATION_REQUIRES_DEVELOPER_APPROVAL')
    request = identity_request(Path(root).resolve(), actor.request.run_id, payload)
    if resolve_identity(request, evidence.attest_execution_identity) != actor:
        raise ValueError('EXECUTION_IDENTITY_NOT_ATTESTED')
    import enforcement
    command = (payload.get('tool_input') or {}).get('command')
    if not isinstance(command, str) or any(char in command for char in '$`%\r\n;&|<>'):
        raise ValueError('PUSH_COMMAND_NOT_BOUND')
    tool_input = payload.get('tool_input') or {}
    if set(tool_input) - {'command', 'timeout', 'description'}:
        raise ValueError('PUSH_COMMAND_NOT_BOUND')
    tokens = [enforcement._strip(token) for token in enforcement._shell_tokens(command)]
    if (len(tokens) not in {6, 7} or tokens[:2] != ['git', '-C'] or tokens[3] != 'push'
            or not Path(tokens[2]).is_absolute() or Path(tokens[2]).resolve() != Path(root).resolve()):
        raise ValueError('PUSH_COMMAND_NOT_BOUND')
    context_provider = getattr(evidence, 'attest_push_execution_context', None)
    context = context_provider(actor.request) if context_provider else None
    git_dir = _git(root, 'rev-parse', '--absolute-git-dir')
    if (type(context) is not PushExecutionContext or context.request != actor.request
            or not isinstance(context.project_root, str) or not Path(context.project_root).is_absolute()
            or not isinstance(context.git_dir, str) or not Path(context.git_dir).is_absolute()
            or Path(context.project_root).resolve() != Path(root).resolve()
            or Path(context.git_dir).resolve() != Path(git_dir).resolve()
            or context.git_overrides != _git_overrides()):
        raise ValueError('PUSH_EXECUTION_CONTEXT_NOT_ATTESTED')
    lease = tokens[4] if len(tokens) == 7 else None
    remote, refspec = tokens[-2:]
    match = re.fullmatch(r'([a-f0-9]{40,64}):refs/heads/([A-Za-z0-9][A-Za-z0-9._/-]*)', refspec)
    if not match or (lease is not None and not lease.startswith('--force-with-lease=')):
        raise ValueError('PUSH_COMMAND_NOT_BOUND')
    scope = _publication(root, remote, match[2], lease is not None)
    if scope['HEAD'] != match[1]:
        raise ValueError('PUSH_LOCAL_HEAD_CHANGED')
    if lease is not None and lease != '--force-with-lease=' + scope['target_ref'] + ':' + (scope['remote_HEAD'] or ''):
        raise ValueError('PUSH_FORCE_LEASE_NOT_BOUND')
    approval = provider(copy.deepcopy(scope), actor)
    if type(approval) is not authorization.HostApproval:
        raise ValueError('PUBLICATION_REQUIRES_DEVELOPER_APPROVAL')
    record = authorization.load(root, approval.proposal_id)
    proposal = record['proposal']
    if (proposal.get('operation_type') != 'MAIN_PUSH' or proposal.get('run_id') != actor.request.run_id
            or proposal.get('publication') != scope or approval.proposal_hash != record['proposal_hash']):
        raise ValueError('PUSH_APPROVAL_SCOPE_MISMATCH')
    if resolve_identity(actor.request, evidence.attest_execution_identity) != actor:
        raise ValueError('EXECUTION_IDENTITY_NOT_ATTESTED')
    if context_provider(actor.request) != context or context.git_overrides != _git_overrides():
        raise ValueError('PUSH_EXECUTION_CONTEXT_NOT_ATTESTED')
    validator = lambda value: _validate(root, value)
    if record['state'] == 'AUTHORIZED':
        grants = [entry.get('actor') for entry in record.get('audit', []) if entry.get('state') == 'AUTHORIZED']
        expected = {'kind': 'HOST_HUMAN_APPROVAL', 'source': approval.source, 'event_id': approval.event_id}
        if grants != [expected] or not approval.source or not approval.event_id:
            raise ValueError('PUSH_APPROVAL_SCOPE_MISMATCH')
    else:
        authorization.grant_human(root, approval.proposal_id, approval, validator)
    receipt = authorization.consume(root, approval.proposal_id, approval.proposal_hash, validator)
    authorization.finish(root, approval.proposal_id, receipt['lease_id'],
        {'permission': 'ISSUED_TO_EXACT_TOOL_CALL', 'execution_identity': summary(actor),
         'tool_use_id': actor.request.tool_use_id, 'arguments_sha256': actor.request.arguments_sha256}, complete=True)
    return {'decision': 'allow', 'reason': 'EXPLICIT_BOUND_MAIN_PUSH_APPROVAL',
            'proposal_id': approval.proposal_id}
