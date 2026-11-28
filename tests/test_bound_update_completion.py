"""Attested Core update completion and resolved protected Git targets."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import mock

from test_control_plane_guard import GuardFixture, ROOT, _git

sys.path.insert(0, str(ROOT / 'experiments/control-plane'))
sys.path.insert(0, str(ROOT / 'scripts'))
import enforcement
import framework_update_recovery as recovery
from project_compatibility import contract_snapshot, reconcile_contract

A = '.mxagile/tools/control-plane/head_transition.py'
B = '.mxagile/tools/local_runtime_exclusions.py'
RUN = 'RUN-update-completion-fixture'


class ProtectedGitTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.write(A, '# protected A\n')
        self.write(B, '# protected B\n')
        _git(self.root, 'add', A, B)
        _git(self.root, 'commit', '-qm', 'protected baseline')
        self.resync()
        self.write(A, '# protected A changed\n')
        self.write(B, '# protected B changed\n')

    def call(self, command):
        with mock.patch.object(enforcement.guard, 'delivery_authorization', return_value={'verdict': 'pass'}):
            return enforcement.decide(self.root, {'tool_name': 'Bash', 'tool_input': {'command': command}})

    def test_read_only_git_mentions_are_not_mutation(self):
        for command in (f'git status -- {A}', f'git diff -- {A}', f'git ls-files -- {A}'):
            with self.subTest(command=command):
                self.assertEqual(self.call(command)['decision'], 'allow')

    def test_add_pathspecs_resolve_to_protected_paths(self):
        for args in (A, B, '.mxagile/tools/control-plane/', '.', '-u', '".mxagile/tools/control-plane/*.py"'):
            with self.subTest(args=args):
                self.assertEqual(self.call('git add ' + args)['decision'], 'deny')

    def test_staged_protected_file_prevents_bare_commit(self):
        _git(self.root, 'add', B)
        self.assertEqual(self.call('git commit -m update')['decision'], 'deny')


class UpdateCompletionBoundaryTests(GuardFixture):
    def test_missing_canonical_update_validator_never_authorizes_core_commit(self):
        import head_transition
        before = (_git(self.root, 'rev-parse', 'HEAD'), _git(self.root, 'write-tree'))
        with self.assertRaisesRegex(ValueError, 'UPDATE_COMPLETION_VALIDATOR_UNAVAILABLE'):
            head_transition._validate_commit_proposal(self.root, {'operation_type': 'FRAMEWORK_UPDATE_COMPLETION'})
        self.assertEqual((_git(self.root, 'rev-parse', 'HEAD'), _git(self.root, 'write-tree')), before)
