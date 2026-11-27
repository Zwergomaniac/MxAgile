"""Anonymized PAGE/evidence ordering deadlock; no consumer paths or native identity claims."""
from __future__ import annotations
import copy
import json
import os
import sys
from pathlib import Path
from unittest import mock, TestCase

from test_control_plane_guard import GuardFixture, ROOT, _git
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'experiments' / 'control-plane'))
import project_compatibility as compatibility
import doctor_repair as repair
import enforcement
from execution_identity import ExecutionIdentity, IdentityRequest

PAGE = 'planning/ui-inventory/PAGE-FIXTURE.yaml'
EVIDENCE = 'planning/evidence/runtime/fixture-runtime.md'
RUN = 'RUN-reference-fixture'


class DiagnosticReaderTests(TestCase):
    def test_doctor_reader_requires_canonical_path_and_exact_read_only_selectors(self):
        tool = ROOT / '.mxagile/tools/project_compatibility.py'
        valid = f'python -B "{tool}" doctor --project-root "{ROOT}" --format json'
        self.assertEqual(enforcement.classify_shell(ROOT, valid), enforcement.READ)
        for command in (
            'python project_compatibility.py doctor --format json',
            f'python -c "print(1)" "{tool}" doctor',
            valid + ' --board-smoke',
            valid + ' --apply-safe',
            valid + ' --project-root "foreign"',
            valid + ' --candidate-file secrets.yml',
        ):
            with self.subTest(command=command):
                self.assertNotEqual(enforcement.classify_shell(ROOT, command), enforcement.READ)

    def test_doctor_finding_selector_is_read_only_and_preserves_global_block(self):
        import io
        from contextlib import redirect_stdout
        report = {'compatibility': 'BLOCKED', 'diagnostics': [
            {'diagnostic_id': 'DX-FIRST', 'category': 'SCHEMA_ERROR', 'blocking': True},
            {'diagnostic_id': 'DX-SECOND', 'category': 'REFERENCE_MISSING', 'blocking': True}]}
        output = io.StringIO()
        args = ['project_compatibility.py', 'doctor', '--project-root', str(ROOT), '--format', 'json',
                '--diagnostic-id', 'DX-SECOND', '--category', 'REFERENCE_MISSING', '--blocking-only']
        with mock.patch.object(sys, 'argv', args), mock.patch('build_project_status.build_status', return_value={'compatibility': report}), \
                mock.patch.object(compatibility, 'control_plane_health', return_value={}), redirect_stdout(output):
            code = compatibility.main()
        public = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual(public['compatibility'], 'BLOCKED')
        self.assertEqual([d['diagnostic_id'] for d in public['diagnostics']], ['DX-SECOND'])
        self.assertEqual(public['diagnostic_selection']['unfiltered_count'], 2)
        self.assertEqual(len(report['diagnostics']), 2)

    def test_nonbash_recovery_routes_only_exact_pinned_doctor_alias(self):
        from types import SimpleNamespace
        facts = SimpleNamespace(root=ROOT, update_transaction_present=False, core_provenance={},
                                canonical_repair={'state': 'REPAIR_AUTHORIZED'})
        tool = ROOT / '.mxagile/tools/project_compatibility.py'
        command = f'python -B "{tool}" repair-last-write --apply --project-root "{ROOT}" --run-id {RUN} --plan-hash hash'
        with mock.patch('framework_update_recovery.verify_recovery_tools') as verify, \
                mock.patch.object(repair, 'compatibility_call', return_value='doctor_bounded_repair') as call:
            for name in ('powershell', 'functions.powershell', 'run_in_terminal'):
                with self.subTest(tool=name):
                    payload = {'tool_name': name, 'tool_input': {'command': command}}
                    self.assertEqual(enforcement._controlled_recovery(facts, payload), 'doctor_bounded_repair')
                    payload['tool_input']['command'] = command + ' ; git push'
                    self.assertIsNone(enforcement._controlled_recovery(facts, payload))
            self.assertEqual(call.call_count, 3)
            self.assertEqual(verify.call_count, 3)

    def test_public_inspection_keeps_hashes_but_never_snapshot_bytes_or_credentials(self):
        value = {'proposal_hash': 'a' * 64, 'authorization_open': True,
                 'repair_operations': [{'path': PAGE, 'before_sha256': 'b' * 64,
                     'after_content_b64': 'ZmFrZS1zZWNyZXQ=', 'invalid_content_b64': 'ZmFrZS1zZWNyZXQ='}],
                 'password': 'fake-secret', 'clientSecret': 'fake-secret',
                 'message': 'Connection failed: Password=fake-secret; Authorization: Bearer fake-secret',
                 'source': 'https://user:fake-secret@example.invalid/release?token=fake-secret',
                 'diagnostics': [{'field_path': 'credentials/password', 'observed_value': 'fake-secret',
                                  'message': "'fake-secret' fails schema validation", 'blocking_reason': 'fake-secret'}]}
        public = compatibility.public_recovery_view(value)
        rendered = json.dumps(public)
        self.assertNotIn('fake-secret', rendered)
        self.assertNotIn('ZmFrZS1zZWNyZXQ=', rendered)
        self.assertEqual(public['proposal_hash'], 'a' * 64)
        self.assertTrue(public['authorization_open'])
        self.assertEqual(public['repair_operations'][0]['before_sha256'], 'b' * 64)
        self.assertEqual(public['diagnostics'][0]['observed_value'], '[REDACTED]')
        self.assertEqual(value['password'], 'fake-secret', 'Public rendering must not mutate authoritative state')

    def test_canonical_reader_is_recognized_by_relevant_shell_adapters(self):
        tool = ROOT / '.mxagile/tools/project_compatibility.py'
        command = f'python -B "{tool}" doctor --project-root "{ROOT}" --format json'
        for name in ('Bash', 'powershell', 'functions.powershell', 'run_in_terminal'):
            with self.subTest(tool=name):
                self.assertEqual(enforcement.classify_tool_call(ROOT, {'tool_name': name,
                    'tool_input': {'command': command}})[0], enforcement.READ)


class RevisionIdentityMatrixTests(TestCase):
    def setUp(self):
        import tempfile
        self.fixture = tempfile.TemporaryDirectory(prefix='revision-binding-', dir=ROOT / 'tests')
        self.root = Path(self.fixture.name)
        self.addCleanup(self.fixture.cleanup)

    def manifest(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def test_legacy_name_only_has_deterministic_known_id_migration_without_mutation(self):
        path = self.manifest('planning/revisions/REV-039.yaml',
            {'revision_id': 'REV-039', 'mockup_id': 'upstream-id', 'mockup_name': 'bundle'})
        before = path.read_bytes()
        result = compatibility.page_revision_reference(self.root, {'target_revision': 'REV-039', 'mockup_name': 'bundle'})
        self.assertTrue(result['valid'], result)
        self.assertEqual(result['representation'], 'LEGACY_ACCEPTED')
        self.assertEqual(result['migration'], {'set': {'mockup_id': 'upstream-id'}, 'preserve': ['mockup_name']})
        self.assertEqual(path.read_bytes(), before)

    def test_archive_directory_is_explicit_namespace_when_manifest_has_id_only(self):
        self.manifest('planning/target-mockups/bundle/_history/REV-039/revision.yaml',
            {'revision_id': 'REV-039', 'mockup_id': 'upstream-id'})
        result = compatibility.page_revision_reference(self.root,
            {'target_revision': 'REV-039', 'mockup_id': 'upstream-id', 'mockup_name': 'bundle'})
        self.assertTrue(result['valid'], result)
        self.assertEqual(result['representation'], 'CURRENT')

    def test_legacy_archive_can_observe_source_id_without_inventing_it_from_namespace(self):
        base = 'planning/target-mockups/bundle/_history/REV-039/'
        self.manifest(base + 'revision.yaml', {'revision_id': 'REV-039', 'mockup_name': 'bundle', 'entry_point': 'index.html'})
        spec = {'schema_version': 1, 'mockup': {'id': 'upstream-id', 'revision': 39}, 'roles': [], 'requirements': []}
        (self.root / (base + 'index.html')).write_text('<script id="mocketeer-spec" type="application/json">' + json.dumps(spec) + '</script>')
        result = compatibility.page_revision_reference(self.root, {'target_revision': 'REV-039', 'mockup_name': 'bundle'})
        self.assertTrue(result['valid'], result)
        self.assertEqual(result['migration']['set']['mockup_id'], 'upstream-id')

    def test_two_compatible_revision_authorities_are_ambiguous_not_silently_chosen(self):
        manifest = {'revision_id': 'REV-039', 'mockup_id': 'upstream-id'}
        self.manifest('planning/revisions/REV-039.yaml', manifest)
        self.manifest('planning/target-mockups/bundle/_history/REV-039/revision.yaml', manifest)
        result = compatibility.page_revision_reference(self.root, {'target_revision': 'REV-039', 'mockup_id': 'upstream-id'})
        self.assertFalse(result['valid'])
        self.assertEqual(result['category'], 'REFERENCE_AMBIGUOUS')
        self.assertEqual(result['field_path'], 'target_revision')


class ReferenceRepairTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.write('.gitignore', '.concord/\n.mxagile/state/runs/\n')
        self.write('input-resources/ui-ux/fixture.html', '<html>fixture</html>\n')
        self.write_yaml('planning/target-mockups/fixture/_history/REV-039/revision.yaml', {
            'revision_id': 'REV-039', 'mockup_name': 'fixture', 'created_at': '2026-11-27',
            'entry_point': 'input-resources/ui-ux/fixture.html', 'bundle_hash': 'sha256:' + 'a' * 64,
            'lifecycle_trigger': 'initial_acceptance', 'change_classification': 'unknown',
            'impact_scope': 'unknown', 'lifecycle_status': 'SOURCE', 'refinement_status': 'PROPOSED'})
        self.write('planning/evidence/identity/fixture.json', '{}\n')
        self.page = {'page_id': 'PAGE-FIXTURE', 'page_name': 'Fixture.Page',
            'source_mockup': 'input-resources/ui-ux/fixture.html', 'mockup_name': 'fixture', 'target_revision': 'REV-039',
            'revision_binding': {'mocketeer_screen_id': 'screen-fixture', 'page_id': 'PAGE-FIXTURE',
                'page_name': 'Fixture.Page', 'mockup_id': 'fixture', 'backup_pages': [], 'previous_revision': None,
                'current_revision': 'REV-039', 'delta_impact': 'UNKNOWN', 'existing_evidence': [],
                'identity_evidence': {'path': 'planning/evidence/identity/fixture.json',
                    'sha256': compatibility.digest((self.root / 'planning/evidence/identity/fixture.json').read_bytes())}}}
        self.write(PAGE, json.dumps(self.page))
        self.valid = (self.root / PAGE).read_bytes()
        _git(self.root, 'add', '-A')
        _git(self.root, 'commit', '-qm', 'valid reference fixture')
        self.resync()
        self.env = mock.patch.dict(os.environ, {'MXAGILE_RUN_ID': RUN})
        self.env.start()
        self.addCleanup(self.env.stop)
        request = IdentityRequest(str(self.root), RUN, 'synthetic-main', 'tool-page-fixture', 'Write', '0' * 64)
        self.proof = ExecutionIdentity(request, 'MAIN', 'synthetic-runtime', 'synthetic-main-execution')
        self.actor_scope = repair.execution_scope(self.root, RUN, self.proof)
        self.actor_scope.__enter__()
        self.addCleanup(self.actor_scope.__exit__, None, None, None)

    def invalid(self):
        page = copy.deepcopy(self.page)
        page['revision_binding']['existing_evidence'] = [EVIDENCE]
        return json.dumps(page).encode()

    def test_r13_missing_runtime_evidence_is_rejected_before_write(self):
        result = compatibility.prevalidate_canonical_write(self.root, PAGE, self.invalid())
        self.assertFalse(result['valid'])
        self.assertIn('REFERENCE_MISSING', {d['category'] for d in result['diagnostics']})
        finding = next(d for d in result['diagnostics'] if d['category'] == 'REFERENCE_MISSING')
        self.assertEqual(finding['field_path'], 'revision_binding/existing_evidence/0')
        self.assertEqual(finding['observed_value'], EVIDENCE)
        self.assertEqual(finding['resolution_target'], EVIDENCE)
        decision = enforcement.decide(self.root, {'tool_name': 'Write', 'tool_input': {
            'file_path': str(self.root / PAGE), 'content': self.invalid().decode()}})
        self.assertEqual(decision['decision'], 'deny')
        self.assertEqual((self.root / PAGE).read_bytes(), self.valid)

    def test_r14_r15_evidence_first_then_reference_is_valid(self):
        self.write(EVIDENCE, 'observed fixture evidence\n')
        result = compatibility.prevalidate_canonical_write(self.root, PAGE, self.invalid())
        self.assertTrue(result['valid'], result)
        (self.root / PAGE).write_bytes(self.invalid())
        report = repair.doctor(self.root)
        self.assertFalse([d for d in report['diagnostics'] if d.get('blocking') and d['source_path'] == PAGE])

    def test_r1_doctor_reports_reference_missing_and_exact_inverse_repair_clears_it(self):
        repair.record_write(self.root, PAGE, RUN, repair.sha(self.invalid()), 'tool-page-fixture')
        (self.root / PAGE).write_bytes(self.invalid())
        repair.attest_write(self.root, PAGE, RUN, 'tool-page-fixture')
        report = repair.doctor(self.root)
        self.assertIn('REFERENCE_MISSING', {d['category'] for d in report['diagnostics'] if d.get('blocking')})
        plan = repair.propose(self.root, RUN)
        self.assertEqual(repair.compatibility_call(self.root, ['repair-last-write', '--dry-run',
            '--project-root', str(self.root), '--run-id', RUN, '--format', 'json']), 'doctor_bounded_repair')
        repair.authorize(self.root, RUN, plan['repair_id'], plan['proposal_hash'])
        result = repair.execute(self.root, RUN, plan['repair_id'], plan['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertEqual((self.root / PAGE).read_bytes(), self.valid)
        self.assertFalse([d for d in result['doctor_after']['diagnostics'] if d.get('blocking') and d['source_path'] == PAGE])

    def test_new_own_page_creation_has_exact_bounded_inverse_not_a_file_restore(self):
        relative = 'planning/ui-inventory/PAGE-NEW.yaml'
        page = copy.deepcopy(self.page)
        page.update(page_id='PAGE-NEW', page_name='Fixture.NewPage')
        page['revision_binding'].update(page_id='PAGE-NEW', page_name='Fixture.NewPage', existing_evidence=[EVIDENCE])
        invalid = json.dumps(page).encode()
        repair.record_write(self.root, relative, RUN, repair.sha(invalid), 'tool-page-fixture')
        self.write(relative, invalid.decode())
        repair.attest_write(self.root, relative, RUN, 'tool-page-fixture')
        proposal = repair.propose(self.root, RUN, affected_paths=[relative])
        self.assertEqual(proposal['repair_operations'][0]['operation'], 'REVERT_OWN_CREATED_FILE')
        self.assertEqual(proposal['before_fingerprint'][relative], 'ABSENT')
        repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse((self.root / relative).exists())
        self.assertEqual((self.root / PAGE).read_bytes(), self.valid)
        repeated = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(repeated['execution_status'], 'PRECONDITION_ALREADY_SATISFIED')

    def test_new_own_malformed_page_can_be_reverted_without_parsing_a_valid_entity(self):
        relative = 'planning/ui-inventory/PAGE-MALFORMED.yaml'
        invalid = b'page_id: [unterminated\n'
        repair.record_write(self.root, relative, RUN, repair.sha(invalid), 'tool-page-fixture')
        (self.root / relative).write_bytes(invalid)
        repair.attest_write(self.root, relative, RUN, 'tool-page-fixture')
        proposal = repair.propose(self.root, RUN, affected_paths=[relative])
        repair.authorize(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        result = repair.execute(self.root, RUN, proposal['repair_id'], proposal['proposal_hash'])
        self.assertEqual(result['repair_result'], 'PASS', result)
        self.assertFalse((self.root / relative).exists())

    def legacy_namespace(self):
        (self.root / 'planning/target-mockups/fixture/_history/REV-039/revision.yaml').unlink()
        self.write_yaml('planning/revisions/REV-039.yaml', {'revision_id': 'REV-039', 'mockup_id': 'fixture'})
        page = copy.deepcopy(self.page)
        page.pop('revision_binding')
        page.pop('mockup_name')
        page['mockup_id'] = 'fixture'
        return page

    def test_current_identity_binds_and_conflicting_legacy_alias_is_rejected(self):
        page = self.legacy_namespace()
        (self.root / PAGE).write_text(json.dumps(page))
        self.assertTrue(compatibility.prevalidate_canonical_write(self.root, PAGE, json.dumps(page).encode())['valid'])
        page['mockup_name'] = 'fixture'
        self.assertTrue(compatibility.prevalidate_canonical_write(self.root, PAGE, json.dumps(page).encode())['valid'])
        page['mockup_name'] = 'conflicting-namespace'
        result = compatibility.prevalidate_canonical_write(self.root, PAGE, json.dumps(page).encode())
        self.assertFalse(result['valid'])
        finding = next(d for d in result['diagnostics'] if d['category'] == 'REFERENCE_MISSING')
        self.assertEqual(finding['field_path'], 'mockup_name')
        self.assertEqual(finding['observed_value'], 'conflicting-namespace')
        self.assertEqual(finding['authority_source'], 'planning/revisions/REV-039.yaml')
        self.assertEqual(finding['expected_contract']['manifest_key'], 'mockup_id')
        self.assertEqual(finding['resolution_target'], 'planning/revisions/REV-039.yaml#mockup_id')
        (self.root / PAGE).write_text(json.dumps(page))
        report = repair.doctor(self.root)
        finding = next(d for d in report['diagnostics'] if d.get('blocking') and d['source_path'] == PAGE)
        self.assertEqual(finding['diagnostic_code'], 'PAGE_REVISION_IDENTITY_CONFLICT')
        self.assertEqual(finding['field_path'], 'mockup_name')
        text = compatibility.format_doctor_diagnostic(finding)
        for field in ('diagnostic_code', 'severity', 'artifact_path', 'field_path', 'observed_value',
                      'expected_contract', 'authority_source', 'blocking_reason', 'recovery_class', 'repairable'):
            self.assertIn(field + ':', text)
        self.assertIn('conflicting-namespace', text)
        self.assertIn('REV-039.yaml#mockup_id', text)

    def test_schema_invalid_page_has_one_primary_and_linked_scenario_cascades(self):
        page = self.legacy_namespace()
        page.pop('mockup_id')
        self.write(PAGE, json.dumps(page))
        for identity in ('SCN-FIRST', 'SCN-SECOND'):
            self.write_yaml(f'planning/scenarios/{identity}.yaml', {'scenario_id': identity,
                'screen_id': 'PAGE-FIXTURE', 'role': 'FixtureRole', 'data_state': 'populated',
                'verification_dimensions': ['structure', 'interaction']})
        report = repair.doctor(self.root)
        primary = [d for d in report['diagnostics'] if d.get('blocking') and d['source_path'] == PAGE]
        self.assertEqual(len(primary), 1, primary)
        self.assertEqual(primary[0]['category'], 'SCHEMA_ERROR')
        cascades = [d for d in report['diagnostics'] if d.get('blocking')
                    and str(d['source_path']).startswith('planning/scenarios/')]
        self.assertEqual(len(cascades), 2, report['diagnostics'])
        for finding in cascades:
            self.assertEqual(finding['category'], 'REFERENCE_MISSING')
            self.assertEqual(finding['diagnostic_class'], 'CASCADING')
            self.assertEqual(finding['caused_by'], [primary[0]['diagnostic_id']])
            self.assertEqual(finding['field_path'], 'screen_id')
            self.assertEqual(finding['observed_value'], 'PAGE-FIXTURE')
        page['mockup_id'] = 'fixture'
        self.write(PAGE, json.dumps(page))
        report = repair.doctor(self.root)
        self.assertFalse([d for d in report['diagnostics'] if d.get('blocking')
                          and (d['source_path'] == PAGE or str(d['source_path']).startswith('planning/scenarios/'))])

    def test_r16_existing_broken_reference_is_diagnosed_never_adopted_as_own_write(self):
        (self.root / PAGE).write_bytes(self.invalid())
        report = repair.doctor(self.root)
        self.assertIn('REFERENCE_MISSING', {d['category'] for d in report['diagnostics']})
        repair.record_write(self.root, PAGE, RUN, repair.sha(self.valid), 'tool-legacy-fixture')
        self.assertFalse(repair._json(self.root, repair.JOURNAL_PATH))
        self.assertEqual((self.root / PAGE).read_bytes(), self.invalid())
