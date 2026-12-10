"""Real local Git snapshots and synthetic host consent; no Git push is executed."""
import dataclasses
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'experiments' / 'control-plane'))
import bounded_authorization as authorization
import enforcement
from execution_identity import ExecutionIdentity
import push_authority

RUN = 'RUN-push-fixture'


def git(root, *args):
    location = ['--git-dir', str(root)] if Path(root).name.endswith('.git') else ['-C', str(root)]
    result = subprocess.run(['git', *location, *args], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()


class PushAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='mxagile-push-scope-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / 'project'
        self.remote = Path(self.directory.name) / 'remote.git'
        self.root.mkdir()
        git(self.root, 'init', '-q', '-b', 'main')
        git(self.root, 'config', 'user.name', 'fixture')
        git(self.root, 'config', 'user.email', 'fixture@example.invalid')
        (self.root / '.gitignore').write_text('.mxagile/state/\n')
        (self.root / 'payload.txt').write_text('base\n')
        git(self.root, 'add', '.gitignore', 'payload.txt')
        git(self.root, 'commit', '-qm', 'base fixture')
        self.base = git(self.root, 'rev-parse', 'HEAD')
        git(self.root, 'clone', '--bare', '--quiet', str(self.root), str(self.remote))
        git(self.root, 'remote', 'add', 'origin', str(self.remote))
        (self.root / 'payload.txt').write_text('approved checkpoint\n')
        git(self.root, 'commit', '-qam', 'local checkpoint')
        self.head = git(self.root, 'rev-parse', 'HEAD')
        facts = enforcement.guard.ProjectFacts(root=self.root, branch='main', head=self.head)
        for patch in (mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts),
                      mock.patch.object(enforcement, '_persist_event'),
                      mock.patch('head_transition._commit_gates', return_value=facts),
                      mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': RUN})):
            patch.start()
            self.addCleanup(patch.stop)
        self.plan = self.prepare()
        self.approval = authorization.HostApproval(self.plan['proposal']['proposal_id'],
            self.plan['proposal_hash'], 'EXPLICIT_USER_PUSH_APPROVAL-fixture', 'USER-EVENT-fixture')

    def payload(self, command=None, *, root=None):
        return {'tool_name': 'Bash', 'tool_input': {'command': command or self.command()},
                'session_id': 'SESSION-push', 'tool_use_id': 'CALL-push', 'cwd': str(root or self.root)}

    def command(self, *, remote='origin', branch='main', force=False):
        lease = f'--force-with-lease=refs/heads/{branch}:{self.base} ' if force else ''
        return f'git -C "{self.root}" push {lease}{remote} {self.head}:refs/heads/{branch}'

    def host(self, role='MAIN', approval=None):
        def attest(request):
            if role == 'UNKNOWN':
                return None
            return ExecutionIdentity(request, role, 'SYNTHETIC-HOST', 'EXEC-' + role,
                'SESSION-parent' if role == 'SUBAGENT' else None,
                'DELEGATION-child' if role == 'SUBAGENT' else None)
        def context(request):
            return push_authority.PushExecutionContext(request, request.project_root,
                git(request.project_root, 'rev-parse', '--absolute-git-dir'), push_authority._git_overrides())
        return enforcement.HostBoundaryEvidence(attest_execution_identity=attest,
            authorize_push=(lambda scope, actor: approval) if approval is not None else None,
            attest_push_execution_context=context)

    def prepare(self, *, force=False):
        return push_authority.prepare(self.root, 'origin', 'main', RUN, evidence=self.host(),
            payload=self.payload('git status'), force=force,
            review={'tests_status': 'PASS synthetic fixture', 'risks': 'Local disposable fixture only',
                    'secret_privacy': 'Reviewed synthetic payload; no customer or secret data'})

    def decide(self, command=None, *, role='MAIN', approval=None, root=None):
        return enforcement.decide(root or self.root, self.payload(command, root=root),
                                  evidence=self.host(role, approval))

    def assert_denied(self, result):
        self.assertEqual(result['decision'], 'deny', result)
        self.assertEqual(git(self.remote, 'rev-parse', 'refs/heads/main'), self.base)

    def test_11_main_without_explicit_push_permission_denied(self):
        result = self.decide()
        self.assert_denied(result)
        self.assertEqual(result['reason'], 'PUBLICATION_REQUIRES_DEVELOPER_APPROVAL')

    def test_12_main_with_exact_user_approval_allowed_once(self):
        result = self.decide(approval=self.approval)
        self.assertEqual(result['decision'], 'allow', result)
        record = authorization.load(self.root, self.approval.proposal_id)
        self.assertEqual(record['state'], 'CONSUMED')
        self.assertEqual(record['audit'][-1]['result']['permission'], 'ISSUED_TO_EXACT_TOOL_CALL')
        self.assertEqual(git(self.remote, 'rev-parse', 'refs/heads/main'), self.base)

    def test_13_subagent_cannot_use_user_push_approval(self):
        self.assert_denied(self.decide(role='SUBAGENT', approval=self.approval))

    def test_14_unknown_cannot_use_user_push_approval(self):
        self.assert_denied(self.decide(role='UNKNOWN', approval=self.approval))

    def test_15_changed_local_head_requires_new_permission(self):
        (self.root / 'payload.txt').write_text('later unapproved checkpoint\n')
        git(self.root, 'commit', '-qam', 'later checkpoint')
        self.assert_denied(self.decide(approval=self.approval))

    def test_16_changed_remote_is_rechecked_before_permission(self):
        git(self.remote, 'fetch', '--quiet', str(self.root), 'main')
        git(self.remote, 'update-ref', 'refs/heads/main', self.head, self.base)
        result = self.decide(approval=self.approval)
        self.assertEqual(result['decision'], 'deny', result)
        self.assertEqual(git(self.remote, 'rev-parse', 'refs/heads/main'), self.head)
        self.assertNotEqual(result['reason'], 'PUBLICATION_REQUIRES_DEVELOPER_APPROVAL')

    def test_17_other_repository_branch_remote_or_target_cannot_reuse_approval(self):
        git(self.root, 'remote', 'add', 'second', str(self.remote))
        self.assert_denied(self.decide(self.command(remote='second'), approval=self.approval))
        git(self.root, 'remote', 'remove', 'second')
        self.assert_denied(self.decide(self.command(branch='other-target'), approval=self.approval))
        git(self.root, 'switch', '-qc', 'other-branch')
        self.assert_denied(self.decide(approval=self.approval))
        git(self.root, 'switch', '-q', 'main')
        other = Path(self.directory.name) / 'other-project'
        git(self.root, 'clone', '--quiet', str(self.root), str(other))
        git(other, 'remote', 'set-url', 'origin', str(self.remote))
        self.assert_denied(self.decide(approval=self.approval, root=other))

    def test_18_consumed_permission_cannot_be_used_again(self):
        self.assertEqual(self.decide(approval=self.approval)['decision'], 'allow')
        result = self.decide(approval=self.approval)
        self.assert_denied(result)
        self.assertEqual(result['reason'], 'AUTHORIZATION_ALREADY_USED')

    def test_19_force_requires_separate_permission_and_exact_remote_lease(self):
        self.assert_denied(self.decide(self.command(force=True), approval=self.approval))
        self.assert_denied(self.decide(self.command().replace(' push ', ' push --force '), approval=self.approval))
        forced = self.prepare(force=True)
        permission = authorization.HostApproval(forced['proposal']['proposal_id'], forced['proposal_hash'],
                                               'EXPLICIT_FORCE_PERMISSION-fixture', 'USER-FORCE-EVENT-fixture')
        result = self.decide(self.command(force=True), approval=permission)
        self.assertEqual(result['decision'], 'allow', result)
        self.assertEqual(git(self.remote, 'rev-parse', 'refs/heads/main'), self.base)

    def test_20_commit_authority_and_serialized_claims_are_not_push_permission(self):
        actor = self.host().attest_execution_identity(None)
        wrong = authorization.MainCommitApproval(self.approval.proposal_id,
            self.approval.proposal_hash, 'COMMIT-MISSION', actor)
        self.assert_denied(self.decide(approval=wrong))
        self.assert_denied(self.decide(approval=dataclasses.asdict(self.approval)))
        payload = self.payload()
        payload['tool_input'].update(push_approved=True, user_confirmed=True)
        self.assert_denied(enforcement.decide(self.root, payload, evidence=self.host()))

    def test_valid_already_granted_permission_does_not_need_another_human_confirmation(self):
        authorization.grant_human(self.root, self.approval.proposal_id, self.approval,
                                  lambda proposal: push_authority._validate(self.root, proposal))
        self.assertEqual(self.decide(approval=self.approval)['decision'], 'allow')

    def test_shell_repository_environment_and_serialized_context_cannot_replace_host_proof(self):
        self.assert_denied(self.decide(self.command().replace(f'-C "{self.root}" ', ''), approval=self.approval))
        host = self.host(approval=self.approval)
        provider = host.attest_push_execution_context
        from execution_identity import identity_request
        bound = provider(identity_request(self.root, RUN, self.payload()))
        contexts = (None, dataclasses.asdict(bound), dataclasses.replace(bound, project_root=str(self.remote)),
                    dataclasses.replace(bound, git_dir=str(self.remote)),
                    dataclasses.replace(bound, git_overrides=(('GIT_DIR', str(self.remote)),)))
        for index, context in enumerate(contexts):
            with self.subTest(case=index):
                evidence = dataclasses.replace(host, attest_push_execution_context=lambda request: context)
                result = enforcement.decide(self.root, self.payload(), evidence=evidence)
                self.assert_denied(result)
                self.assertEqual(result['reason'], 'PUSH_EXECUTION_CONTEXT_NOT_ATTESTED')
        payload = self.payload()
        payload['tool_input']['env'] = {'GIT_DIR': str(self.remote)}
        self.assert_denied(enforcement.decide(self.root, payload, evidence=host))

    def test_remote_password_and_post_approval_configuration_drift_are_denied(self):
        original_git = push_authority._git
        def read_git(root, *args):
            if args == ('remote', 'get-url', '--push', '--all', 'origin'):
                return 'ssh://git:synthetic-secret@example.invalid/project.git'
            if args[0] == 'ls-remote':
                self.fail('A credential URL must be rejected before any remote access')
            return original_git(root, *args)
        with mock.patch.object(push_authority, '_git', side_effect=read_git):
            with self.assertRaisesRegex(ValueError, 'PUSH_REMOTE_SENSITIVE'):
                self.prepare()
        host = self.host(approval=self.approval)
        from execution_identity import identity_request
        context = host.attest_push_execution_context(identity_request(self.root, RUN, self.payload()))
        def approve(scope, actor):
            os.environ['GIT_CONFIG_COUNT'] = '0' + os.environ.get('GIT_CONFIG_COUNT', '0')
            return self.approval
        host = dataclasses.replace(host, authorize_push=approve,
                                   attest_push_execution_context=lambda request: context)
        with mock.patch.dict(os.environ, {}):
            result = enforcement.decide(self.root, self.payload(), evidence=host)
        self.assert_denied(result)
        self.assertEqual(result['reason'], 'PUSH_EXECUTION_CONTEXT_NOT_ATTESTED')

    def test_implicit_tag_submodule_mirror_or_push_option_expansion_is_denied(self):
        for key, value in (('push.followTags', 'true'), ('push.recurseSubmodules', 'on-demand'),
                           ('submodule.recurse', 'true'), ('remote.origin.mirror', 'true'),
                           ('push.pushOption', 'unreviewed-deployment')):
            with self.subTest(key=key):
                git(self.root, 'config', key, value)
                result = self.decide(approval=self.approval)
                self.assert_denied(result)
                self.assertEqual(result['reason'], 'PUSH_IMPLICIT_SCOPE_EXPANSION')
                git(self.root, 'config', '--unset-all', key)

    def test_gate_failure_command_widening_and_working_bytes_drift_fail_closed(self):
        for command in (self.command() + '; git push second HEAD',
                        self.command().replace(' push ', ' -c core.hooksPath=disabled push '),
                        self.command().replace(self.head, 'HEAD')):
            self.assert_denied(self.decide(command, approval=self.approval))
        with mock.patch('head_transition._commit_gates', side_effect=ValueError('PROJECT_SCOPE_DENIED')):
            result = self.decide(approval=self.approval)
            self.assert_denied(result)
            self.assertEqual(result['reason'], 'PROJECT_SCOPE_DENIED')
        (self.root / 'payload.txt').write_text('foreign working bytes after approval\n')
        self.assert_denied(self.decide(approval=self.approval))
