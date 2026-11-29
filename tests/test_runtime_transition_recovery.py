"""Real Git collisions and canonical resync; host consent/identity is synthetic."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
from unittest import mock

from test_control_plane_guard import GuardFixture, GUARD_DIR, ROOT, _git

sys.path.insert(0, str(GUARD_DIR))
sys.path.insert(0, str(ROOT / 'scripts'))
import head_transition as transition
import bounded_authorization as authorization
import enforcement
from execution_identity import ExecutionIdentity

RUN = 'RUN-runtime-collision'
EPOCH = '.concord/context-epoch.yaml'
HANDOFF = '.concord/delegation-handoffs/local.json'


class RuntimeTransitionRecoveryTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.set_wave('implementing')
        self.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        self.write('payload.txt', 'baseline\n')
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-qm', 'runtime fixture')
        self.resync()
        self.epoch = (self.root / EPOCH).read_bytes()

    def incoming(self, paths=(EPOCH,)):
        local = {path: (self.root / path).read_bytes() if (self.root / path).is_file() else None for path in paths}
        branch = _git(self.root, 'branch', '--show-current')
        _git(self.root, 'checkout', '-qb', 'incoming')
        for path in paths:
            self.write(path, 'foreign runtime, not lifecycle evidence\n')
        self.write('incoming.txt', 'incoming product\n')
        _git(self.root, 'add', '-f', '--', *paths)
        _git(self.root, 'add', 'incoming.txt')
        _git(self.root, 'commit', '-qm', 'incoming tracked runtime')
        target = _git(self.root, 'rev-parse', 'HEAD')
        _git(self.root, 'checkout', '-q', branch)
        for path, content in local.items():
            if content is not None:
                (self.root / path).parent.mkdir(parents=True, exist_ok=True)
                (self.root / path).write_bytes(content)
        (self.root / EPOCH).write_bytes(self.epoch)
        return target

    def cached_incoming(self, paths, *, removed=()):
        index = self.root / '.git' / 'fixture-incoming-index'
        env = {**os.environ, 'GIT_INDEX_FILE': str(index)}
        def isolated(*args):
            return subprocess.check_output(['git', '-C', str(self.root), '-c', 'core.protectNTFS=false', *args],
                                           env=env, stderr=subprocess.PIPE, text=True).strip()
        try:
            isolated('read-tree', 'HEAD')
            if removed:
                isolated('update-index', '--force-remove', '--', *removed)
            blob = transition._git_bytes(self.root, 'hash-object', '-w', '--stdin', input=b'foreign runtime\n').decode().strip()
            for path in paths:
                isolated('update-index', '--add', '--cacheinfo', '100644', blob, path)
            tree = isolated('write-tree')
            return isolated('commit-tree', tree, '-p', _git(self.root, 'rev-parse', 'HEAD'), '-m', 'synthetic incoming tree')
        finally:
            if index.exists():
                index.unlink()

    def collide(self, paths=(EPOCH,)):
        target = self.incoming(paths)
        with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
            transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        receipt = transition.status(self.root)
        self.assertEqual(receipt['git_exit_code'], 0)
        self.assertTrue(receipt['post_verified'])
        self.assertEqual(receipt['state'], 'RESYNC_REQUIRED')
        self.assertEqual(set(receipt['runtime_collisions']), set(paths))
        return receipt

    def host(self, role='MAIN', consent=True):
        def identity(request):
            return ExecutionIdentity(request, role, 'SYNTHETIC-HOST', 'EXEC-' + role,
                'SESSION-parent' if role == 'SUBAGENT' else None,
                'DELEGATION-runtime' if role == 'SUBAGENT' else None)
        def approve(proposal, actor):
            return authorization.HostApproval(proposal['proposal_id'], authorization.digest(proposal),
                                              'SYNTHETIC-EXPLICIT-HUMAN', 'EVENT-repair')
        return enforcement.HostBoundaryEvidence(attest_execution_identity=identity,
            authorize_runtime_repair=approve if consent else None)

    def repair(self, receipt, **options):
        return transition.repair_runtime(self.root, receipt['transition_id'], evidence=self.host(**options),
            payload={'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-repair',
                     'tool_name': 'Bash', 'tool_input': {'action': 'repair-runtime'}})

    def test_real_merge_bounded_repair_resync_and_evidence_A_H(self):
        receipt = self.collide()
        merged = _git(self.root, 'rev-parse', 'HEAD')
        self.assertNotEqual(hashlib.sha256((self.root / EPOCH).read_bytes()).hexdigest(), receipt['epoch_sha256'])
        with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
            transition.resume(self.root, receipt['transition_id'])
        result = self.repair(receipt)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(result['resolution'], 'BOUNDED_RUNTIME_REPAIR')
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), merged)
        self.assertEqual(_git(self.root, 'ls-files', '--', EPOCH), '')
        self.assertTrue((self.root / EPOCH).is_file())
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-status'), 'D\t' + EPOCH)
        facts = transition.guard.load_project_facts(self.root)
        self.assertTrue(merged.startswith(facts.context_epoch['repository']['commit']))
        self.assertEqual(transition.guard.delivery_authorization(facts, 'IMPLEMENTATION_WRITE')['verdict'], 'pass')
        saved = transition.status(self.root)
        self.assertEqual(saved['failure'], 'TRACKED_RUNTIME_COLLISION')
        self.assertTrue((self.root / saved['recovery_evidence']).is_file())
        original = json.loads((self.root / saved['recovery_evidence']).read_bytes())
        self.assertEqual(original['state'], 'RESYNC_REQUIRED')
        self.assertEqual(original['transition_id'], receipt['transition_id'])
        self.assertEqual(original['failure'], 'TRACKED_RUNTIME_COLLISION')

    def test_child_unknown_and_absent_human_consent_cannot_repair(self):
        receipt = self.collide()
        index = _git(self.root, 'write-tree')
        content = (self.root / EPOCH).read_bytes()
        for options in ({'role': 'SUBAGENT'}, {'role': 'UNKNOWN'}, {'consent': False}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.repair(receipt, **options)
            self.assertEqual(_git(self.root, 'write-tree'), index)
            self.assertEqual((self.root / EPOCH).read_bytes(), content)
        self.repair(receipt)

    def test_product_dirtiness_and_foreign_staging_fail_closed(self):
        receipt = self.collide()
        self.write('payload.txt', 'user edit\n')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_PRODUCT_DIRTY'):
            self.repair(receipt)
        self.assertNotEqual(_git(self.root, 'ls-files', '--', EPOCH), '')
        _git(self.root, 'restore', 'payload.txt')
        self.write('arbitrary.txt', 'user staging\n')
        _git(self.root, 'add', 'arbitrary.txt')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_PRODUCT_DIRTY'):
            self.repair(receipt)

    def test_multiple_owners_and_absent_preimage_do_not_import_foreign_authority(self):
        self.write(HANDOFF, '{"local":"handoff"}\n')
        original = (self.root / HANDOFF).read_bytes()
        paths = (EPOCH, HANDOFF, '.mxagile/state/runs/foreign-event.json')
        receipt = self.collide(paths)
        self.repair(receipt)
        self.assertEqual((self.root / HANDOFF).read_bytes(), original)
        self.assertFalse((self.root / paths[-1]).exists())
        self.assertEqual(_git(self.root, 'ls-files', '--', *paths), '')

    def test_interrupt_after_index_repair_then_resume_and_idempotency(self):
        receipt = self.collide()
        with mock.patch.object(transition, '_finish', side_effect=OSError('interrupted before resync')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                self.repair(receipt)
        self.assertEqual(_git(self.root, 'ls-files', '--', EPOCH), '')
        self.assertEqual((self.root / EPOCH).read_bytes(), self.epoch)
        result = transition.resume(self.root, receipt['transition_id'], evidence=self.host(),
            payload={'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-resume',
                     'tool_name': 'Bash', 'tool_input': {'action': 'resume'}})
        self.assertEqual(result['state'], 'COMPLETED')
        index = _git(self.root, 'write-tree')
        epoch = (self.root / EPOCH).read_bytes()
        repeated = self.repair(receipt)
        self.assertEqual(repeated['state'], 'ALREADY_COMPLETED')
        self.assertEqual(_git(self.root, 'write-tree'), index)
        self.assertEqual((self.root / EPOCH).read_bytes(), epoch)

    def test_stale_transition_and_content_drift_fail_closed(self):
        receipt = self.collide()
        wrong = dict(receipt, transition_id='HEADTX-' + '0' * 32)
        with self.assertRaises(ValueError):
            self.repair(wrong)
        self.write(EPOCH, 'unattested intervening runtime edit\n')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_STATE_CHANGED'):
            self.repair(receipt)

    def test_existing_tracking_is_explicitly_rejected_before_git_mutation(self):
        _git(self.root, 'add', '-f', EPOCH)
        _git(self.root, 'commit', '-qm', 'preexisting tracked runtime')
        self.resync()
        before = _git(self.root, 'rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_PREEXISTING'):
            transition.execute(self.root, ['merge', '--ff-only', before], RUN)
        self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), before)

    def test_controller_receipt_and_authorization_store_collisions_remain_recoverable(self):
        paths = (EPOCH, transition.STATE_PATH, authorization.ACTIVE)
        receipt = self.collide(paths)
        result = self.repair(receipt)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(transition.status(self.root)['transition_id'], receipt['transition_id'])
        self.assertEqual(_git(self.root, 'ls-files', '--', *paths), '')
        self.assertFalse((self.root / authorization.ACTIVE).exists())

    def test_pending_runtime_deletion_is_carried_into_exact_main_product_commit(self):
        receipt = self.collide((EPOCH, authorization.ACTIVE))
        self.repair(receipt)
        merged = _git(self.root, 'rev-parse', 'HEAD')
        self.write('payload.txt', 'next product change\n')
        self.write('user-input.txt', 'unrelated untracked user input\n')
        _git(self.root, 'add', 'payload.txt')
        proposal = transition.prepare_commit(self.root, ['payload.txt'], 'feat: product after runtime repair', RUN)
        self.assertEqual(proposal['proposal']['allowed_paths'], ['payload.txt'])
        self.assertEqual(set(proposal['proposal']['desired_staged_set']), {'payload.txt', EPOCH, authorization.ACTIVE})
        def approve(plan, actor):
            return authorization.MainCommitApproval(plan['proposal_id'], authorization.digest(plan),
                                                    'SYNTHETIC-MISSION-COMMIT', actor)
        from dataclasses import replace
        host = replace(self.host(), authorize_main_commit=approve)
        result = transition.execute(self.root, ['commit', proposal['proposal']['proposal_id']], RUN,
            evidence=host, payload={'tool_name': 'Bash', 'tool_input': {'action': 'commit'},
                                    'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-commit'})
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'show', '-s', '--format=%P', 'HEAD'), merged)
        self.assertEqual(set(_git(self.root, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines()),
                         {'payload.txt', EPOCH, authorization.ACTIVE})
        self.assertEqual(_git(self.root, 'ls-files', '--', EPOCH, authorization.ACTIVE), '')
        self.assertTrue((self.root / EPOCH).is_file())
        self.assertEqual((self.root / 'user-input.txt').read_text(), 'unrelated untracked user input\n')
        self.assertEqual(_git(self.root, 'diff', '--cached', '--name-only'), '')
        self.assertTrue((self.root / transition.status(self.root)['previous_runtime_resolution']['evidence']).exists())

    def test_prerequisite_recovery_plan_does_not_offer_impossible_resume(self):
        receipt = self.collide()
        verdict = transition.guard.delivery_authorization(transition.guard.load_project_facts(self.root),
                                                         'IMPLEMENTATION_WRITE')
        plan = verdict['recovery_plan']
        self.assertEqual(plan['primary_next_action'], 'propose_bounded_repair')
        self.assertIn('resume', plan['blocked_recovery_actions'])
        self.assertIn('resync', plan['blocked_recovery_actions'])
        denied = enforcement.decide(self.root, {'tool_name': 'Bash',
            'tool_input': {'command': 'git rm --cached -- ' + EPOCH},
            'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-untrack'})
        self.assertEqual(denied['decision'], 'deny')
        self.assertNotEqual(_git(self.root, 'ls-files', '--', EPOCH), '')

    def test_protected_receipt_survives_loss_of_runtime_projection(self):
        receipt = self.collide()
        (self.root / transition.STATE_PATH).unlink()
        facts = transition.guard.load_project_facts(self.root)
        self.assertEqual(facts.head_transition['transition_id'], receipt['transition_id'])
        self.assertNotEqual(transition.guard.delivery_authorization(facts, 'IMPLEMENTATION_WRITE')['verdict'], 'pass')
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')
        self.assertTrue((self.root / transition.STATE_PATH).is_file())

    def test_runtime_case_and_windows_aliases_are_rejected_before_head_change(self):
        before = _git(self.root, 'rev-parse', 'HEAD')
        index = _git(self.root, 'write-tree')
        for path in ('.CONCORD/context-epoch.yaml', EPOCH + '.', EPOCH + ':shadow'):
            with self.subTest(path=path):
                target = self.cached_incoming((path,))
                with self.assertRaisesRegex(ValueError, 'RUNTIME_OWNERSHIP_UNSAFE'):
                    transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
                self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), before)
                self.assertEqual(_git(self.root, 'write-tree'), index)
                self.assertEqual((self.root / EPOCH).read_bytes(), self.epoch)

    def test_runtime_container_and_duplicate_case_paths_are_rejected_before_integration(self):
        before = _git(self.root, 'rev-parse', 'HEAD')
        for paths in (('.concord',), ('.concord/delegation-handoffs/Proof.json', '.concord/delegation-handoffs/proof.json')):
            with self.subTest(paths=paths):
                target = self.cached_incoming(paths)
                with self.assertRaisesRegex(ValueError, 'RUNTIME_OWNERSHIP_UNSAFE'):
                    transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
                self.assertEqual(_git(self.root, 'rev-parse', 'HEAD'), before)

    def test_original_failure_evidence_tampering_is_rejected_before_index_repair(self):
        import runtime_transition_recovery as recovery
        receipt = self.collide()
        original = recovery.directory(self.root) / receipt['transition_id'] / 'original-failed-receipt.json'
        value = json.loads(original.read_bytes())
        value['runtime_post_index'] = 'unattested replacement evidence'
        original.write_text(json.dumps(value), encoding='utf-8')
        index = _git(self.root, 'write-tree')
        with mock.patch.object(transition, '_finish', side_effect=AssertionError('tampered evidence reached repair')) as writer:
            with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_EVIDENCE_INVALID'):
                self.repair(receipt)
            writer.assert_not_called()
        self.assertEqual(_git(self.root, 'write-tree'), index)
        self.assertNotEqual(_git(self.root, 'ls-files', '--', EPOCH), '')

    def test_runtime_only_postmerge_dirtiness_does_not_hide_head_collision(self):
        target = self.incoming()
        real_run = subprocess.run
        def modified(command, *args, **kwargs):
            result = real_run(command, *args, **kwargs)
            if isinstance(command, list) and 'merge' in command and command[-1] == target and result.returncode == 0:
                (self.root / EPOCH).write_bytes(b'runtime content changed after successful integration\n')
            return result
        with mock.patch.object(transition.subprocess, 'run', side_effect=modified):
            with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
                transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        receipt = transition.status(self.root)
        self.assertTrue(receipt['post_verified'])
        self.assertEqual(receipt['git_exit_code'], 0)
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')

    def test_writer_failure_evidence_is_persisted_and_redacted_then_recovery_can_resume(self):
        receipt = self.collide()
        real_run = subprocess.run
        def unavailable(command, *args, **kwargs):
            if isinstance(command, list) and any(str(arg).endswith('Write-MxAgileEpochCheckpoint.ps1') for arg in command):
                return subprocess.CompletedProcess(command, 5, '{"token":"synthetic-private-value"}', 'Bearer synthetic-private-value')
            return real_run(command, *args, **kwargs)
        with mock.patch.object(transition.subprocess, 'run', side_effect=unavailable):
            with self.assertRaisesRegex(ValueError, 'HEAD_TRANSITION_RESYNC_FAILED'):
                self.repair(receipt)
        saved = transition.status(self.root)
        self.assertEqual(saved['epoch_writer']['exit_code'], 5)
        self.assertNotIn('synthetic-private-value', json.dumps(saved['epoch_writer']))
        self.assertEqual(saved['failure'], 'TRACKED_RUNTIME_COLLISION')
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')

    def test_interruption_after_consuming_human_lease_recovers_controller_collision(self):
        receipt = self.collide((EPOCH, transition.STATE_PATH))
        real_consume = authorization.consume
        def interrupted(*args, **kwargs):
            real_consume(*args, **kwargs)
            raise InterruptedError('interrupted after lease consumption')
        with mock.patch.object(authorization, 'consume', side_effect=interrupted):
            with self.assertRaisesRegex(InterruptedError, 'after lease consumption'):
                self.repair(receipt)
        pending = transition.status(self.root)
        self.assertIn('proposal_id', pending['runtime_recovery'])
        self.assertNotIn('lease_id', pending['runtime_recovery'])
        self.assertEqual(self.repair(receipt, consent=False)['state'], 'COMPLETED')

    def test_postflight_completion_is_blocked_until_consumed_lease_is_reconciled(self):
        receipt = self.collide()
        real_finish = authorization.finish
        def interrupted(*args, **kwargs):
            result = real_finish(*args, **kwargs)
            if kwargs.get('complete'):
                raise InterruptedError('interrupted after completed lease')
            return result
        with mock.patch.object(authorization, 'finish', side_effect=interrupted):
            with self.assertRaisesRegex(InterruptedError, 'after completed lease'):
                self.repair(receipt)
        pending = transition.status(self.root)
        self.assertEqual(pending['state'], 'RESYNC_REQUIRED')
        self.assertTrue(pending['runtime_recovery']['postflight_complete'])
        verdict = transition.guard.delivery_authorization(transition.guard.load_project_facts(self.root), 'IMPLEMENTATION_WRITE')
        self.assertNotEqual(verdict['verdict'], 'pass')
        with mock.patch.object(transition, '_finish', side_effect=AssertionError('must not repeat canonical resync')):
            result = self.repair(receipt, consent=False)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(transition.status(self.root)['state'], 'COMPLETED')

    def test_new_head_with_runtime_deletions_already_committed_retires_only_old_delta(self):
        import runtime_transition_recovery as recovery
        receipt = self.collide()
        self.repair(receipt)
        original = transition.status(self.root)
        evidence = (self.root / original['recovery_evidence']).read_bytes()
        _git(self.root, 'commit', '-qm', 'synthetic externally approved runtime ownership repair')
        new_head = _git(self.root, 'rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_STATE_CHANGED'):
            recovery.pending_delta(self.root)
        self.resync()
        delta = recovery.pending_delta(self.root)
        self.assertTrue(delta['retired'])
        self.assertEqual(delta['paths'], [])
        self.assertEqual(delta['HEAD'], new_head)
        self.assertEqual(transition.status(self.root), original)
        self.assertEqual((self.root / original['recovery_evidence']).read_bytes(), evidence)
        self.write('payload.txt', 'new product after external canonical resync\n')
        proposal = transition.prepare_commit(self.root, ['payload.txt'], 'feat: next product', RUN)
        self.assertEqual(proposal['proposal']['desired_staged_set'], ['payload.txt'])
        self.assertTrue(proposal['proposal']['runtime_delta']['retired'])

    def test_incoming_ignore_change_does_not_turn_local_ledger_into_product_dirtiness(self):
        target = self.cached_incoming((EPOCH,))
        branch = _git(self.root, 'branch', '--show-current')
        _git(self.root, 'checkout', '-q', '--detach', target)
        self.write('.gitignore', '.concord/\n')
        _git(self.root, 'add', '.gitignore')
        _git(self.root, 'commit', '-qm', 'incoming drops runtime ledger ignore')
        target = _git(self.root, 'rev-parse', 'HEAD')
        _git(self.root, 'checkout', '-q', branch)
        (self.root / EPOCH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / EPOCH).write_bytes(self.epoch)
        with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
            transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        receipt = transition.status(self.root)
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'check-ignore', '--no-index', transition.STATE_PATH), transition.STATE_PATH)
        self.write('.mxagile/state/product-config.txt', 'product-owned state remains visible\n')
        self.assertIn('.mxagile/state/product-config.txt',
                      _git(self.root, 'status', '--porcelain', '--untracked-files=all'))

    def test_merge_generated_runtime_path_uses_complete_absence_witness(self):
        import runtime_transition_recovery as recovery
        original = 'sourcehandoffs/a.json'
        added = 'sourcehandoffs/b.json'
        destination = '.concord/delegation-handoffs/a.json'
        generated = '.concord/delegation-handoffs/b.json'
        self.write(original, 'foreign runtime\n')
        _git(self.root, 'add', original)
        _git(self.root, 'commit', '-qm', 'synthetic source directory')
        target = self.cached_incoming((destination,), removed=(original,))
        self.write(added, 'additional source-side product\n')
        _git(self.root, 'add', added)
        _git(self.root, 'commit', '-qm', 'synthetic source-side addition')
        _git(self.root, 'config', 'merge.directoryRenames', 'true')
        self.resync()
        real_bytes = transition._git_bytes
        def unavailable_prediction(root, *args, **kwargs):
            if args[:1] == ('merge-tree',):
                raise subprocess.CalledProcessError(1, args)
            return real_bytes(root, *args, **kwargs)
        with mock.patch.object(transition, '_git_bytes', side_effect=unavailable_prediction):
            with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
                transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        receipt = transition.status(self.root)
        self.assertEqual(receipt['git_exit_code'], 0)
        self.assertEqual(set(receipt['runtime_collisions']), {destination, generated})
        self.assertTrue(recovery._preimages(self.root, receipt)[generated]['absent_from_complete_inventory'])
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')
        self.assertFalse((self.root / generated).exists())
        self.assertEqual(_git(self.root, 'ls-files', '--', destination, generated), '')

    def test_handoff_preimage_mode_is_restored_not_incoming_mode(self):
        self.write(HANDOFF, 'protected local handoff\n')
        path = self.root / HANDOFF
        path.chmod(0o444)
        expected = stat.S_IMODE(path.stat().st_mode)
        target = self.cached_incoming((EPOCH, HANDOFF))
        with self.assertRaisesRegex(ValueError, 'TRACKED_RUNTIME_COLLISION'):
            transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        receipt = transition.status(self.root)
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')
        self.assertEqual(path.read_text(), 'protected local handoff\n')
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), expected)

    def test_local_runtime_content_change_without_tracking_change_is_not_collision_repair(self):
        self.write(HANDOFF, 'local before integration\n')
        target = self.incoming(())
        real_run = subprocess.run
        def changed(command, *args, **kwargs):
            result = real_run(command, *args, **kwargs)
            if isinstance(command, list) and 'merge' in command and command[-1] == target and result.returncode == 0:
                (self.root / HANDOFF).write_text('local after integration\n', encoding='utf-8')
            return result
        with mock.patch.object(transition.subprocess, 'run', side_effect=changed):
            result = transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertFalse(transition.status(self.root).get('runtime_collisions'))
        self.assertEqual((self.root / HANDOFF).read_text(), 'local after integration\n')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_RECEIPT_INVALID'):
            self.repair(transition.status(self.root))

    def test_unrelated_local_looking_file_is_not_runtime_owned(self):
        import local_runtime_exclusions as ownership
        relative = '.concord/screenshots/product-evidence.txt'
        self.assertIsNone(ownership.classification(relative))
        target = self.incoming((relative,))
        result = transition.execute(self.root, ['merge', '--no-ff', '--no-edit', target], RUN)
        self.assertEqual(result['state'], 'COMPLETED')
        self.assertEqual(_git(self.root, 'ls-files', '--', relative), relative)
        with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_RECEIPT_INVALID'):
            self.repair(transition.status(self.root))

    def test_recovery_store_and_success_receipts_cannot_be_written_through_tools(self):
        receipt = self.collide()
        self.repair(receipt)
        import runtime_transition_recovery as recovery
        protected = recovery.directory(self.root) / 'head-transition.json'
        for path in (protected, self.root / transition.STATE_PATH,
                     self.root / '.mxagile/state/runs/head-transition-checkpoint.json'):
            for tool, arguments in (('Write', {'file_path': str(path), 'content': '{"state":"COMPLETED"}'}),
                                    ('Edit', {'file_path': str(path), 'old_string': 'RESYNC_REQUIRED',
                                              'new_string': 'COMPLETED'})):
                with self.subTest(path=path, tool=tool):
                    verdict = enforcement.decide(self.root, {'tool_name': tool, 'tool_input': arguments,
                        'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-forge'})
                    self.assertEqual(verdict['decision'], 'deny')
        self.assertTrue(protected.is_file())

    def test_corrupt_protected_preimage_or_receipt_fails_closed(self):
        receipt = self.collide()
        preimage = self.root / receipt['runtime_preimages']['path']
        original = preimage.read_bytes()
        preimage.write_text('{"transition_id":"fake"}', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.repair(receipt)
        self.assertNotEqual(_git(self.root, 'ls-files', '--', EPOCH), '')
        preimage.write_bytes(original)
        import runtime_transition_recovery as recovery
        protected = recovery.directory(self.root) / 'head-transition.json'
        value = json.loads(protected.read_bytes())
        value['record']['post_identity']['head'] = '0' * 40
        protected.write_text(json.dumps(value), encoding='utf-8')
        self.assertEqual(transition.status(self.root)['state'], 'INVALID')
        with self.assertRaises(ValueError):
            self.repair(receipt)

    def test_interruption_immediately_after_untracking_resumes_from_write_ahead_lease(self):
        receipt = self.collide()
        original = transition._git_bytes
        interrupted = False
        def interrupt(root, *args, **kwargs):
            nonlocal interrupted
            result = original(root, *args, **kwargs)
            if 'update-index' in args and '--force-remove' in args and not interrupted:
                interrupted = True
                raise OSError('interrupt after atomic index repair')
            return result
        with mock.patch.object(transition, '_git_bytes', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'atomic index repair'):
                self.repair(receipt)
        self.assertEqual(transition.status(self.root)['runtime_recovery']['stage'], 'PREPARED')
        self.assertEqual(_git(self.root, 'ls-files', '--', EPOCH), '')
        self.assertEqual(self.repair(receipt)['state'], 'COMPLETED')

    def test_agent_arguments_cannot_widen_fixed_repair_scope(self):
        receipt = self.collide()
        index = _git(self.root, 'write-tree')
        args = ['--project-root', str(self.root), 'repair-runtime', '--transition-id', receipt['transition_id'],
                '--paths', 'payload.txt']
        self.assertIsNone(transition.controlled_call(self.root, args, evidence=self.host(),
            payload={'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-scope',
                     'tool_name': 'Bash', 'tool_input': {'action': 'repair-runtime'}}))
        self.assertEqual(_git(self.root, 'write-tree'), index)

    def test_serialized_consent_and_host_scope_tampering_do_not_authorize_index_mutation(self):
        receipt = self.collide()
        index = _git(self.root, 'write-tree')
        from dataclasses import replace
        def serialized(plan, actor):
            return {'proposal_id': plan['proposal_id'], 'proposal_hash': authorization.digest(plan),
                    'source': 'agent-claimed-human', 'event_id': 'fake'}
        def widen(plan, actor):
            plan['allowed_paths'].append('payload.txt')
            return authorization.HostApproval(plan['proposal_id'], authorization.digest(plan), 'fake', 'fake')
        for callback in (serialized, widen):
            with self.subTest(callback=callback.__name__), self.assertRaises(ValueError):
                transition.repair_runtime(self.root, receipt['transition_id'],
                    evidence=replace(self.host(), authorize_runtime_repair=callback),
                    payload={'session_id': 'SESSION-runtime', 'tool_use_id': 'TOOL-consent',
                             'tool_name': 'Bash', 'tool_input': {'action': 'repair-runtime'}})
            self.assertEqual(_git(self.root, 'write-tree'), index)
            self.assertEqual((self.root / 'payload.txt').read_text(), 'baseline\n')

    def test_git_operation_markers_are_batched_but_remain_fresh(self):
        real_run = transition.subprocess.run
        with mock.patch.object(transition.subprocess, 'run', wraps=real_run) as calls:
            self.assertFalse(transition.unsettled(self.root))
        queries = [call for call in calls.call_args_list if '--git-path' in call.args[0]]
        self.assertEqual(len(queries), 1)
        for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer'):
            path = self.root / _git(self.root, 'rev-parse', '--git-path', name)
            with self.subTest(marker=name):
                path.write_text(_git(self.root, 'rev-parse', 'HEAD') + '\n')
                try:
                    self.assertTrue(transition.unsettled(self.root))
                finally:
                    path.unlink()
                self.assertFalse(transition.unsettled(self.root))

    def test_runtime_directory_identity_is_one_fresh_bound_query(self):
        import runtime_transition_recovery as recovery
        with mock.patch.object(transition, '_git_bytes', wraps=transition._git_bytes) as queries:
            path = recovery.directory(self.root)
        self.assertEqual(queries.call_count, 1)
        self.assertEqual(path, self.root / '.git/mxagile-runtime-recovery')
        with mock.patch.object(transition, '_git_bytes', return_value=b'other-root\nother-git-dir\n'):
            with self.assertRaisesRegex(ValueError, 'RUNTIME_REPAIR_REPOSITORY_NOT_BOUND'):
                recovery.directory(self.root)

    def test_batched_identity_observes_new_head_branch_and_detached_state(self):
        before = transition.identity(self.root)
        _git(self.root, 'commit', '--allow-empty', '-m', 'fresh identity')
        _git(self.root, 'branch', '-m', 'fresh-batched-branch')
        current = transition.identity(self.root)
        self.assertNotEqual(current['head'], before['head'])
        self.assertEqual(current['branch'], 'fresh-batched-branch')
        _git(self.root, 'checkout', '--detach')
        detached = transition.identity(self.root)
        self.assertEqual(detached['branch'], 'HEAD')
        self.assertEqual(detached['head'], current['head'])
        with mock.patch.object(transition, 'git', return_value='only-one-field'):
            with self.assertRaisesRegex(transition.TransitionError, 'GIT_IDENTITY_NOT_OBSERVABLE'):
                transition.identity(self.root)

    def test_batched_marker_query_rejects_malformed_results_and_git_overrides(self):
        import os
        with mock.patch.object(transition, '_git_bytes', return_value=b'only-one-path\n'):
            with self.assertRaisesRegex(transition.TransitionError, 'GIT_OPERATION_PATHS_NOT_OBSERVABLE'):
                transition._git_operation_paths(self.root)
        with mock.patch.dict(os.environ, {'GIT_DIR': str(self.root / '.git')}):
            with self.assertRaisesRegex(transition.TransitionError, 'GIT_CONTEXT_NOT_BOUND'):
                transition._git_operation_paths(self.root)
