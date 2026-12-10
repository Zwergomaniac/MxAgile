"""Phase 1B: mandatory enforcement, visual gate, child transition contract and reality regressions."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import tempfile
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import unittest

from test_control_plane_guard import AUTHORIZED, MISSION, GuardFixture, _git

GUARD_DIR = Path(__file__).resolve().parents[1] / "experiments" / "control-plane"
sys.path.insert(0, str(GUARD_DIR))
import child_contract  # noqa: E402
import enforcement  # noqa: E402

LIVE = {"operating_mode": "LIVE-SP-CURRENT", "project_identity_confirmed": True, "observed_at": "2026-11-11T10:00:00Z"}
CLOSED = {**LIVE, "operating_mode": "CLOSED-AUTONOM"}


class Phase1BFixture(GuardFixture):
    def setUp(self) -> None:
        super().setUp()
        self.write(".gitignore", ".concord/\n.mxagile/state/runs/\n")
        self.write("input-resources/ui-ux/orders/index.html", "<html>orders REV-037</html>\n")
        self.write("docs/fixture/REQ-001.md", "Orders overview shows a filter.\n")
        self.write("docs/fixture/DEC-001.md", "Modal confirms deletion.\n")
        self.write("javascriptsource/orders/overview.js", "export const overview = 1;\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "visual inputs")
        self.resync()
        self.contract = {
            "mockup": {"identity": "REV-037", "path": "input-resources/ui-ux/orders/index.html"},
            "requirements": [{"id": "REQ-001", "path": "docs/fixture/REQ-001.md"}],
            "decisions": [{"id": "DEC-001", "path": "docs/fixture/DEC-001.md"}],
            "page": {"identity": "Orders.OrderOverview", "path": "javascriptsource/orders/overview.js"},
            "implementation_paths": ["javascriptsource/orders/overview.js"],
            "roles": ["User"], "states": ["default", "modal_open"],
            "evidence_destination": ".concord/evidence/visual", "max_rounds": 2,
        }

    def hook(self, tool_name: str, tool_input: dict) -> dict:
        return enforcement.decide(self.root, {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(self.root)})

    def visual_handoff(self, observations: dict = CLOSED, parent_run_id: str | None = None,
                       delegation_id: str = "DELEGATION-V1") -> dict:
        facts = enforcement.guard.load_project_facts(self.root)
        handoff = child_contract.build_visual_handoff(
            facts, self.contract, agent_type="mxagile-ui-agent", delegation_id=delegation_id,
            route_decision_reference=".concord/routing-decisions/ROUTE-V1.json", parent_observations=observations,
            parent_run_id=parent_run_id)
        route = {
            "schema_version": "1.0", "mission_id": MISSION, "decision_id": "ROUTE-V1", "recorded_at": "2026-11-11T10:00:00Z",
            "session_identity": None, "work_package": handoff["delivery_context"]["work_package_id"],
            "requested_agent_type": "mxagile-ui-agent", "work_class": "bounded_semantic", "scope": handoff["scope"],
            "artifact_count": len(handoff["scope"]["paths"]), "semantic": True, "deterministic": False,
            "capability_state": "supported", "requested_profile": "MID", "route": "DELEGATE", "reason": "runtime visual verification",
            "fallback_reason": None, "delegation_attempted": False, "spawn_outcome": "pending", "delegation_id": delegation_id,
            "result_reference": None, "main_consumed": False, "compaction_occurred": False, "result_reused": False,
            "stale_result_rejected": False, "batch_restarted": False,
            "source_fingerprints": [{**item, "identity": next((source["identity"] for source in handoff["input_sources"]
                                    if source["path"] == item["path"]), "")} for item in handoff["source_fingerprints"]],
        }
        self.write(".concord/routing-decisions/ROUTE-V1.json", json.dumps(route))
        self.write(f".concord/delegation-handoffs/{delegation_id}.json", json.dumps(handoff))
        return handoff

    def evidence(self, state: str, layer: str = "runtime", role: str = "User") -> dict:
        relative = f".concord/evidence/visual/{role}-{state}-{layer}.png"
        path = self.write(relative, f"png {role} {state} {layer}")
        return {"role": role, "state": state, "kind": "screenshot", "layer": layer, "path": relative,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def verdict(self, handoff: dict, evidence: list[dict], *, claim: str = "pass", must=(), should=(), round_number: int = 1,
                mode: str = "runtime") -> dict:
        finding = lambda code: {"code": code, "summary": code.replace("_", " "), "disposition": "fail"}
        return {
            "schema_version": "1.0", "gate_id": "GATE-visual-orders", "gate_type": "visual_verification", "verdict": claim,
            "run_id": handoff["run_id"], "mission_id": MISSION, "wave_id": "W01", "producer": "mxagile-ui-agent",
            "input_references": [], "evidence_references": [], "must_findings": [finding(code) for code in must],
            "should_findings": [{**finding(code), "disposition": "advisory"} for code in should],
            "scope": {"summary": "visual", "paths": []}, "checked_roles": ["User"], "checked_states": ["default", "modal_open"],
            "created_at": "2026-11-11T10:00:00Z", "round": round_number,
            "visual": {"mockup_revision": "REV-037", "page": "Orders.OrderOverview", "html_first_source": "javascriptsource/orders/overview.js",
                       "route": "/p/orders", "roles": ["User"], "states": ["default", "modal_open"], "requirements": ["REQ-001"],
                       "decisions": ["DEC-001"], "verification_mode": mode, "evidence": evidence,
                       "input_fingerprint": child_contract.input_fingerprint(self.root, self.contract)},
        }


class BlockedRealityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='mxagile-blocked-reality-'))
        self.facts = enforcement.guard.ProjectFacts(root=self.root)
        self.facts.mission = {'mission_id': 'MISSION-fixture', 'active_wave': 'W01', 'progress': {'mission': 'active'}}
        self.facts.process_state = {'waves': {'W01': {'phase': 'implementing'}}}
        self.facts.planned_waves = {'W01'}
        self.facts.branch = 'dev/current'
        self.facts.head = 'b' * 40
        self.facts.context_epoch = {'mission': {'id': 'MISSION-old'}, 'repository': {'branch': 'dev/old', 'commit': 'a' * 40, 'checkpoint_time': '2026-01-01T00:00:00Z'}}
        self.facts.doctor_compatibility = 'BLOCKED'
        self.facts.doctor_blocking = ['REFERENCE_MISSING']
        self.facts.core_provenance = {'installed_at': '2026-01-02T00:00:00Z', 'commit': 'b' * 40}

    def tearDown(self):
        shutil.rmtree(self.root)

    def decide(self, tool, values):
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=self.facts), mock.patch.object(enforcement, '_persist_event'):
            return enforcement.decide(self.root, {'tool_name': tool, 'tool_input': values})

    def test_recorded_epoch_precheck_does_not_treat_read_arguments_as_write_targets(self):
        command = r"""$r='D:\MTC\Mendix\Projekte\CapTrack\CapTrack-rebaseline-20261203'; Get-Content -LiteralPath "$r\.concord\context-epoch.yaml" -TotalCount 32; Get-Content -LiteralPath "$r\.git\info\exclude"; $c=Get-Content -LiteralPath "$r\.mxagile\state\core-provenance.json" -Raw | ConvertFrom-Json; 'RECOVERY_WRITER_INTEGRITY'; foreach($n in @('Write-MxAgileEpochCheckpoint.ps1','MxAgileAtomicReplace.ps1','local_runtime_exclusions.py','project_compatibility.py')){ [PSCustomObject]@{tool=$n;matches=((Get-FileHash -LiteralPath "$r\.mxagile\tools\$n" -Algorithm SHA256).Hash.ToLowerInvariant() -eq $c.recovery_tools.$n)}}; git -C $r rev-parse --show-toplevel HEAD; Get-FileHash -LiteralPath "$r\.git\index","$r\CapTrack-Personalsteuerung.mpr" -Algorithm SHA256 | Select-Object Path,Hash"""
        result = self.decide('Bash', {
            'command': command,
            'description': 'Fresh epoch ownership/exclusions/writer integrity/root HEAD index MPR before bounded resync',
            'initial_wait': 120,
        })
        self.assertNotIn('CANONICAL_WRITE_NOT_PROJECTABLE', result['reason'])
        self.assertEqual(result['operation_class'], enforcement.IMPLEMENTATION_WRITE)
        self.assertEqual(result['decision'], 'deny')

    def test_epoch_mutations_and_opaque_segments_still_have_canonical_write_targets(self):
        commands = (
            'Get-Content .concord/context-epoch.yaml; Set-Content -LiteralPath .concord/context-epoch.yaml -Value invalid',
            'Get-Content .concord/context-epoch.yaml | Out-File .concord/context-epoch.yaml',
            'Get-Content .concord/context-epoch.yaml > .concord/context-epoch.yaml',
            'Get-Content .concord/context-epoch.yaml; unknown-interpreter .concord/context-epoch.yaml',
            'echo "$(unknown-interpreter)" .concord/context-epoch.yaml',
        )
        for command in commands:
            with self.subTest(command=command):
                result = self.decide('Bash', {'command': command})
                self.assertEqual(result['decision'], 'deny')
                self.assertIn('CANONICAL_WRITE_NOT_PROJECTABLE', result['reason'])

    def test_all_normal_consumer_writes_are_blocked(self):
        for path in ('requirements/REQ-001.yml', 'planning/decisions/DEC-001.yml', 'planning/mission/mission-state.yaml', 'planning/lifecycle/process-state.yaml', 'planning/tasks/TASK-001.yml', '.mxagile/migration/state.yaml', '.mxagile/state/core-provenance.json', 'planning/evidence/proof.json', 'javascriptsource/example.js'):
            with self.subTest(path=path):
                self.assertEqual(self.decide('Write', {'file_path': path})['decision'], 'deny')
        self.assertEqual(self.decide('Bash', {'command': 'python project_compatibility.py repair --apply --plan-hash x'})['decision'], 'deny')

    def test_stdout_sed_reads_and_mutating_sed_are_distinguished(self):
        for command in ("sed -n '1,20p' file", "sed 's/a/b/' file", "sed -n '1,20p' file | head -5"):
            with self.subTest(command=command):
                self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.READ)
                self.assertEqual(self.decide('Bash', {'command': command})['decision'], 'allow')
        for command in ("sed -i 's/a/b/' file", "sed 's/a/b/' file > requirements/REQ-001.yml", "sed 's/a/b/w output' file", "sed -n '1,20p' file && rm requirements/REQ-001.yml"):
            with self.subTest(command=command):
                self.assertEqual(self.decide('Bash', {'command': command})['decision'], 'deny')

    def test_mxcli_help_syntax_and_doctor_are_reads_not_word_matches(self):
        doctor = f'python "{self.root / ".mxagile/tools/project_compatibility.py"}" doctor --project-root "{self.root}" --format json'
        for command in ('mxcli help exec', 'mxcli syntax create-page', 'mxcli --version', 'mxcli lint', doctor, 'git status', 'git log -1'):
            with self.subTest(command=command):
                self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.READ)
        self.assertEqual(self.decide('Bash', {'command': 'mxcli exec changes.mdl'})['decision'], 'deny')

    def test_unobserved_dispatcher_and_taskstop_remain_closed(self):
        for tool in ('mcp__concord-v2-mcp__concord_invoke', 'mcp__mendix-studio-pro__execute_handler', 'TaskStop'):
            self.assertEqual(self.decide(tool, {'read_only': True})['decision'], 'deny')
        for tool in ('mcp__concord-v2-mcp__concord_discover', 'mcp__mendix-studio-pro__list_modules', 'mcp__mendix-studio-pro__query_handlers'):
            self.assertEqual(self.decide(tool, {})['decision'], 'allow')

    def test_inner_operation_requires_out_of_band_evidence(self):
        payload = {'tool_name': 'mcp__concord-v2-mcp__concord_invoke', 'tool_input': {'inner': {'operation': 'fixture.inspect', 'args': {}}}}
        def classify(tool, values):
            inner = values.get('inner', {})
            return enforcement.READ if inner == {'operation': 'fixture.inspect', 'args': {}} else enforcement.IMPLEMENTATION_WRITE
        evidence = enforcement.HostBoundaryEvidence(classify_dispatch=classify)
        self.assertEqual(enforcement.classify_tool_call(self.root, payload, evidence)[0], enforcement.READ)
        self.assertEqual(enforcement.classify_tool_call(self.root, payload)[0], enforcement.IMPLEMENTATION_WRITE)
        payload['tool_input']['inner']['args']['apply'] = True
        self.assertEqual(enforcement.classify_tool_call(self.root, payload, evidence)[0], enforcement.IMPLEMENTATION_WRITE)

    def test_doctor_precedes_resync_in_recovery(self):
        result = self.decide('Write', {'file_path': 'requirements/REQ-001.yml'})
        self.assertEqual(result['recovery'], 'doctor')
        self.assertIn('resync', result['verdict']['recovery_plan']['blocked_recovery_actions'])

    def test_migration_and_missing_decision_precede_resync(self):
        self.facts.doctor_diagnostics = [{'diagnostic_id': 'DX-0000000000000001', 'source_path': 'requirements/REQ-001.yml', 'authority': 'superseded_by', 'category': 'REFERENCE_MISSING', 'repairability': 'DECISION_REQUIRED'}]
        result = self.decide('Write', {'file_path': 'requirements/REQ-001.yml'})
        self.assertEqual(result['recovery'], 'human_resolution')
        self.assertEqual(result['verdict']['recovery_plan']['decision_references'][0]['authority'], 'superseded_by')
        self.facts.migration_state = {'status': 'in_progress', 'artifact_canonicalization': 'in_progress'}
        self.assertEqual(self.decide('Write', {'file_path': 'requirements/REQ-001.yml'})['recovery'], 'resume')

    def test_epoch_resync_precedes_delivery_phase_re_evaluation(self):
        findings = [enforcement.guard._finding('CONTEXT_STALE_AFTER_UPDATE', 'stale', 'unavailable', recovery='resync'),
                    enforcement.guard._finding('MUTATION_PHASE_BLOCKED', 'ready', 'fail', recovery='human_resolution')]
        self.assertEqual(enforcement.guard._recovery_plan(self.facts, findings)['primary_next_action'], 'resync')

    def test_missing_current_provenance_is_unobservable_not_current(self):
        self.facts.core_provenance = {}
        self.facts.last_update = {'installed_at': '2026-01-02T00:00:00Z'}
        findings, _ = enforcement.guard._lifecycle_integrity(self.facts)
        self.assertIn('UPDATE_IDENTITY_NOT_OBSERVABLE', {f['code'] for f in findings})
        self.assertNotIn('CONTEXT_STALE_AFTER_UPDATE', {f['code'] for f in findings})

    def test_ui_transport_reaches_existing_authorization_not_finalization_parser(self):
        command = "\n".join([
            "Set-Location -LiteralPath .concord\\r8;$code=@'",
            "async page => { const label = \"don't\"; return String.raw`fixture`; }",
            "'@;playwright-cli -s=fixture run-code $code",
        ])
        self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
        with self.assertRaisesRegex(ValueError, 'No closing quotation'):
            enforcement._shell_tokens(command)
        with mock.patch('commit_finalization.pending', return_value=False), \
                mock.patch('commit_finalization.completed_metadata_degraded', return_value=False), \
                mock.patch.object(enforcement, '_finalization_arguments', side_effect=AssertionError('unrelated finalization probe')), \
                mock.patch.object(enforcement.guard, 'delivery_authorization', wraps=enforcement.guard.delivery_authorization) as authorize:
            result = self.decide('powershell', {'command': command})
        authorize.assert_called_once()
        self.assertEqual(result['decision'], 'deny')  # Existing stale/blocked facts still own the decision.
        self.assertNotIn('GUARD_UNAVAILABLE', result['reason'])
        self.assertEqual(result['operation_class'], enforcement.IMPLEMENTATION_WRITE)

    def test_unrelated_unparsed_shell_keeps_pending_and_metadata_barriers(self):
        command = "\n".join(["$code=@'", "async page => { return String.raw`fixture`; }",
                             "'@;playwright-cli run-code $code"])
        for pending, degraded, expected in (
                (True, False, 'COMMIT_FINALIZATION_PENDING'),
                (False, True, 'COMMIT_FINALIZATION_METADATA_DEGRADED')):
            with self.subTest(expected=expected), \
                    mock.patch('commit_finalization.pending', return_value=pending), \
                    mock.patch('commit_finalization.completed_metadata_degraded', return_value=degraded), \
                    mock.patch.object(enforcement.guard, 'load_project_facts', side_effect=AssertionError('barrier bypass')):
                with mock.patch.object(enforcement, '_persist_event'):
                    result = enforcement.decide(self.root, {'tool_name': 'powershell', 'tool_input': {'command': command}})
                self.assertEqual((result['decision'], result['reason']), ('deny', expected))

    def test_native_node_transport_reaches_guard_without_recovery_authority(self):
        command = "\n".join(["Set-Location '.concord\\r8'; @'",
                             "const label = 'fixture';", "'@ | node -"])
        self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
        with self.assertRaisesRegex(ValueError, 'No closing quotation'):
            enforcement._shell_tokens(command)
        with mock.patch('commit_finalization.pending', return_value=False), \
                mock.patch('commit_finalization.completed_metadata_degraded', return_value=False), \
                mock.patch.object(enforcement.guard, 'delivery_authorization', wraps=enforcement.guard.delivery_authorization) as authorize:
            result = self.decide('powershell', {'command': command})
        authorize.assert_called_once()
        self.assertEqual((result['decision'], result['operation_class']), ('deny', enforcement.IMPLEMENTATION_WRITE))
        self.assertNotIn('GUARD_UNAVAILABLE', result['reason'])
        self.assertNotIn('controlled_recovery', result)

    def test_native_unparsed_payload_never_gains_recovery_even_for_foreign_runner(self):
        commands = ["unknown-interpreter 'unclosed",
                    f'python "{self.root / ".mxagile/tools/control-plane/doctor_repair.py"}" inspect "unclosed',
                    f'python "{self.root / "foreign/doctor_repair.py"}" inspect "unclosed']
        for shell in sorted(enforcement.SHELL_TOOLS - {'Bash'}):
            for active_repair in ({}, {'state': 'PROPOSED', 'authorization_open': True}):
                self.facts.canonical_repair = active_repair
                for command in commands:
                    with self.subTest(shell=shell, repair=active_repair, command=command):
                        self.assertIsNone(enforcement._controlled_recovery(self.facts, {
                            'tool_name': shell, 'tool_input': {'command': command}}))
                        self.assertNotEqual(enforcement.classify_shell(self.root, command), enforcement.READ)

    def test_bash_parse_failure_and_native_pending_barrier_remain_closed(self):
        payload = {'tool_name': 'Bash', 'tool_input': {'command': "unknown 'unclosed"}}
        with self.assertRaisesRegex(ValueError, 'No closing quotation'):
            enforcement._controlled_recovery(self.facts, payload)
        payload['tool_name'] = 'powershell'
        with mock.patch('commit_finalization.pending', return_value=True), \
                mock.patch.object(enforcement.guard, 'load_project_facts', side_effect=AssertionError('pending bypass')), \
                mock.patch.object(enforcement, '_persist_event'):
            result = enforcement.decide(self.root, payload)
        self.assertEqual((result['decision'], result['reason']), ('deny', 'COMMIT_FINALIZATION_PENDING'))

    def test_bound_finalization_still_requires_exact_root_and_unchained_runner(self):
        script = self.root / '.mxagile/tools/control-plane/commit_finalization.py'
        command = f'python -B "{script}" status --project-root "{self.root}"'
        self.assertIsNotNone(enforcement._finalization_arguments(self.root, enforcement._shell_tokens(command)))
        for invalid in (command + '; echo done', command.replace(str(script), str(self.root / 'foreign.py'))):
            with self.subTest(command=invalid):
                self.assertIsNone(enforcement._finalization_arguments(self.root, enforcement._shell_tokens(invalid)))
        self.assertIsNone(enforcement._finalization_arguments(self.root / 'wrong-root', enforcement._shell_tokens(command)))

    def test_shell_quotes_cannot_hide_mutations_or_relabel_command_payloads(self):
        for command in ('cat file\nrm requirements/REQ-001.yml', 'echo text >& requirements/REQ-001.yml', 'cat <(rm file)', 'mxcli lint --fix', 'git branch -D other', 'python -c "print(1)" project_compatibility.py doctor'):
            with self.subTest(command=command):
                self.assertEqual(self.decide('Bash', {'command': command})['decision'], 'deny')
        self.assertEqual(enforcement.classify_shell(self.root, "sed -n '1,20p' 'path with spaces; name'"), enforcement.READ)

    def test_historical_update_result_cannot_override_current_provenance(self):
        self.facts.doctor_compatibility = 'COMPATIBLE'
        self.facts.context_epoch['repository']['checkpoint_time'] = '2026-01-03T00:00:00Z'
        self.facts.last_update = {'installed_at': '2026-01-10T00:00:00Z', 'framework': {'commit': 'a' * 40}}
        self.facts.core_provenance = {'installed_at': '2026-01-02T00:00:00Z', 'commit': 'b' * 40}
        findings, _ = enforcement.guard._lifecycle_integrity(self.facts)
        self.assertNotIn('CONTEXT_STALE_AFTER_UPDATE', {f['code'] for f in findings})
        self.facts.core_provenance['installed_at'] = '2026-01-04T00:00:00Z'
        findings, _ = enforcement.guard._lifecycle_integrity(self.facts)
        self.assertIn('CONTEXT_STALE_AFTER_UPDATE', {f['code'] for f in findings})


class ModelReaderTests(unittest.TestCase):
    tearDown = BlockedRealityTests.tearDown
    decide = BlockedRealityTests.decide

    def setUp(self):
        BlockedRealityTests.setUp(self)
        self.facts.process_state = {'waves': {'W01': {'phase': 'discovery'}}}
        self.executable = self.root / 'mxcli.exe'
        self.executable.write_bytes(b'unit fixture producer, not the current mxcli executable')
        self.model = self.root / 'CapTrack-Personalsteuerung.mpr'
        self.model.write_bytes(b'unit fixture model, not CAP')
        self.producer = mock.patch.object(enforcement, '_MXCLI_MODEL_READER_SHA256',
                                         hashlib.sha256(self.executable.read_bytes()).hexdigest(), create=True)
        self.producer.start()
        self.addCleanup(self.producer.stop)

    def command(self, form):
        return f'& "{self.executable}" {form.split()[0]} -p "{self.model}" ' + ' '.join(form.split()[1:])

    def test_exact_rootbound_model_readers_allow_in_discovery(self):
        forms = ('describe appsecurity', 'describe appsecurity AppSecurity',
                 'describe page CAP_Core.Konfiguration_Overview_HTML',
                 'show microflows CAP_Core', 'describe userrole Administrator',
                 'describe modulerole CAP_Core.Administrator', 'describe microflow CAP_Core.ACT_Test',
                 'describe nanoflow CAP_Core.NF_Test', 'describe navigation Responsive',
                 'describe module CAP_Core', 'describe entity CAP_Core.Settings',
                 'show modules', 'show entities', 'show entities CAP_Core',
                 'show pages CAP_Core', 'show nanoflows CAP_Core')
        for form in forms:
            with self.subTest(form=form):
                command = self.command(form)
                self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.READ)
                result = self.decide('functions.powershell', {'command': command})
                self.assertEqual(result['decision'], 'allow')
                self.assertEqual(result['operation_class'], enforcement.READ)

    def test_reader_arguments_and_shell_effects_fail_closed(self):
        valid = self.command('describe appsecurity')
        unsafe = [valid + suffix for suffix in (
            ' --mcp-run', ' --mcp-run=false', ' --mcp-check', ' --mcp-check=true',
            ' --mcp http://localhost:7782/mcp', ' --mcp=http://localhost:7782/mcp',
            ' --mcp-dial localhost:7782', ' --mcp-trace', ' --mcp-verbose',
            ' --output output.mdl', ' -o output.mdl', ' --write', ' --all',
            ' --apply', ' --execute', ' --fix', ' --engine auto', ' --mdl 0',
            ' --format svg', ' --json', ' --quiet', ' --read-only', ' --unknown',
            ' ; echo done', ' && git status', ' | head', ' > output.mdl',
            ' > $null', ' 2>&1', '\nGet-Location', ' extra')]
        unsafe += [self.command(form) for form in (
            'exec changes.mdl', 'apply changes.mdl', 'create page CAP_Core.New',
            'describe demouser Admin', 'describe settings Settings', 'show settings',
            'show unknown', 'show modules CAP_Core', 'describe page',
            'describe page CAP_Core.*', 'describe page CAP_Core.Name;drop',
            'describe page CAP_Core.Name extra', 'describe appsecurity Admin')]
        unsafe += [valid.replace('-p', '--project'), valid.replace('-p', '-p -p'),
                   valid.replace('& ', '& & ', 1), valid.replace('& ', '', 1),
                   'pwsh -Command ' + valid,
                   valid.replace('appsecurity', '$(Get-Location)'),
                   valid.replace('appsecurity', '`appsecurity'),
                   valid.replace('appsecurity', '"appsecurity"tail')]
        for command in unsafe:
            with self.subTest(command=command):
                self.assertNotEqual(enforcement.classify_shell(self.root, command), enforcement.READ)
                self.assertEqual(self.decide('functions.powershell', {'command': command})['decision'], 'deny')
        self.assertEqual(self.decide('Task', {'read_only': True})['decision'], 'deny')
        self.assertEqual(self.decide('Bash', {'command': 'git commit -m test'})['decision'], 'deny')

    def test_reader_requires_same_root_existing_model_and_pinned_executable(self):
        valid = self.command('show microflows CAP_Core')
        foreign = self.root / 'foreign'
        foreign.mkdir()
        shutil.copyfile(self.executable, foreign / 'mxcli.exe')
        shutil.copyfile(self.model, foreign / self.model.name)
        other_root = Path(tempfile.mkdtemp(prefix='mxagile-reader-other-root-', dir=self.root.parent))
        self.addCleanup(shutil.rmtree, other_root)
        shutil.copyfile(self.executable, other_root / 'mxcli.exe')
        shutil.copyfile(self.model, other_root / self.model.name)
        for command in (valid.replace(str(self.executable), 'mxcli.exe'),
                        valid.replace(str(self.model), self.model.name),
                        valid.replace(str(self.executable), str(foreign / 'mxcli.exe')),
                        valid.replace(str(self.model), str(foreign / self.model.name)),
                        valid.replace(str(self.executable), str(other_root / 'mxcli.exe')),
                        valid.replace(str(self.model), str(other_root / self.model.name)),
                        valid.replace(str(self.model), str(self.root / 'missing.mpr')),
                        valid.replace(str(self.model), str(self.root / 'foreign' / '..' / self.model.name))):
            with self.subTest(command=command):
                self.assertNotEqual(enforcement.classify_shell(self.root, command), enforcement.READ)
        self.executable.write_bytes(b'tampered producer')
        self.assertNotEqual(enforcement.classify_shell(self.root, valid), enforcement.READ)
        self.executable.unlink()
        self.assertNotEqual(enforcement.classify_shell(self.root, valid), enforcement.READ)

    def test_reader_rejects_reparse_model_executable_and_root_ancestor(self):
        from types import SimpleNamespace
        original = Path.lstat
        command = self.command('describe appsecurity')
        cache = self.root / '.mxcli' / 'cache' / 'unit-contents.db'
        unit = self.root / 'mprcontents' / 'ab' / 'unit.mxunit'
        for path in (cache, unit):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'owned unit-test input/cache')
        for target in (self.model, self.executable, self.root, cache, unit, cache.parent, unit.parent):
            def lstat(path, *args, **kwargs):
                info = original(path, *args, **kwargs)
                if path == target:
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=1024)
                return info
            with self.subTest(target=target), mock.patch.object(Path, 'lstat', lstat):
                self.assertNotEqual(enforcement.classify_shell(self.root, command), enforcement.READ)


class RecoveryScopeTests(Phase1BFixture):
    def recovery_tools(self):
        enforcement.guard._run_doctor(enforcement.guard.ProjectFacts(root=self.root))
        import project_compatibility
        tools = self.root / '.mxagile' / 'tools'
        tools.mkdir(parents=True, exist_ok=True)
        sources = GUARD_DIR.parents[1] / 'scripts'
        for name in ('project_compatibility.py', 'projection_io.py', 'dependency_health.py', 'wave_ids.py', 'run_events.py', 'build_project_status.py', 'reconciliation_git.py', 'build_project_timeline.py', 'Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
            shutil.copyfile(sources / name, tools / name)
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in tools.iterdir() if p.is_file()}
        self.write('.mxagile/state/core-provenance.json', json.dumps({'installed_at': '2020-01-01T00:00:00Z', 'commit': _git(self.root, 'rev-parse', 'HEAD'), 'artifact_contract': project_compatibility.contract_snapshot(self.root), 'recovery_tools': hashes}))
        self.write_yaml('.mxagile/migration/state.yaml', {'status': 'complete', 'artifact_canonicalization': 'complete'})
        return tools, project_compatibility

    def test_only_integrity_bound_safe_contract_helper_can_run_while_blocked(self):
        tools, _ = self.recovery_tools()
        command = f'python -B "{tools / "project_compatibility.py"}" migrate --apply-safe --project-root "{self.root}" --format json'
        allowed = self.hook('Bash', {'command': command})
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['controlled_recovery'], 'contract_reconciliation')
        record_only = command.replace('--apply-safe', '--apply-safe --record-only')
        self.assertEqual(self.hook('Bash', {'command': record_only})['decision'], 'allow')
        contract_only = command.replace('--apply-safe', '--apply-safe --contract-only')
        self.assertEqual(self.hook('Bash', {'command': contract_only})['decision'], 'allow')
        self.assertEqual(self.hook('Bash', {'command': contract_only + ' --record-only'})['decision'], 'deny')
        self.assertEqual(self.hook('Bash', {'command': record_only + ' --candidate-dir elsewhere'})['decision'], 'deny')
        self.assertEqual(self.hook('Write', {'file_path': 'requirements/REQ-002.yml'})['decision'], 'deny')
        for altered in (command + ' && mxcli exec changes.mdl', command + ' --candidate-dir elsewhere', command + ' > output.json'):
            self.assertEqual(self.hook('Bash', {'command': altered})['decision'], 'deny')
        helper = tools / 'MxAgileAtomicReplace.ps1'
        helper_bytes = helper.read_bytes()
        helper.write_bytes(helper_bytes + b'\n# tampered\n')
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')
        helper.unlink()
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')
        helper.write_bytes(helper_bytes)
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'allow')
        with (tools / 'project_compatibility.py').open('a', encoding='utf-8') as stream:
            stream.write('\n# tampered\n')
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')

    def human_resolution_request(self):
        tools, compatibility = self.recovery_tools()
        self.write_yaml('requirements/REQ-001.yml', {'ID': 'REQ-001', 'title': 'Old', 'description': 'Old behavior', 'status': 'superseded'})
        self.write_yaml('requirements/REQ-068.yml', {'ID': 'REQ-068', 'title': 'Current', 'description': 'Current behavior', 'status': 'accepted'})
        compatibility.reconcile_contract(self.root, apply_safe=True)
        contract = compatibility.human_resolution_contracts(self.root)[0]
        request = {'diagnostic_id': contract['diagnostic_id'], 'migration_id': contract['migration_id'],
                   'source_path': contract['source_path'], 'field': contract['field'],
                   'source_fingerprint': contract['current_source_fingerprint'], 'value': 'REQ-068',
                   'human_reference': 'USER-FIXTURE-SUCCESSOR', 'human_confirmed': True, 'run_id': 'RUN-HUMAN-FIXTURE'}
        def command(values):
            args = ' '.join(f'--{key.replace("_", "-")} "{value}"' for key, value in values.items() if key != 'human_confirmed')
            confirmed = ' --human-confirmed' if values.get('human_confirmed') else ''
            return f'python -B "{tools / "project_compatibility.py"}" resolve --project-root "{self.root}" --format json {args}{confirmed}'
        return compatibility, request, command

    def test_only_bound_human_resolution_receives_recovery_authority(self):
        compatibility, request, command = self.human_resolution_request()
        allowed = self.hook('Bash', {'command': command(request)})
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['operation_class'], enforcement.HUMAN_RESOLUTION_WRITE)
        cases = ({'human_confirmed': False}, {'human_reference': ''}, {'diagnostic_id': 'DX-wrong'},
                 {'source_path': 'requirements/REQ-068.yml'}, {'field': 'status'},
                 {'source_fingerprint': 'sha256:' + '0' * 64}, {'value': 'REQ-999'}, {'value': 'not-a-requirement'})
        for changes in cases:
            with self.subTest(changes=changes):
                self.assertEqual(self.hook('Bash', {'command': command({**request, **changes})})['decision'], 'deny')
        for changed in (command(request) + ' && python -c "print(1)"', command(request) + ' > result.json', command(request) + ' --candidate-dir elsewhere'):
            self.assertEqual(self.hook('Bash', {'command': changed})['decision'], 'deny')
        for path in ('requirements/REQ-001.yml', 'requirements/REQ-068.yml', 'planning/mission/mission-state.yaml', 'planning/lifecycle/process-state.yaml', '.concord/context-epoch.yaml', '.mxagile/migration/state.yaml'):
            for tool in ('Write', 'Edit'):
                self.assertEqual(self.hook(tool, {'file_path': path})['decision'], 'deny')
        for shell in ('python -c "print(1)"', 'pwsh -Command "Set-Content requirements/REQ-001.yml altered"', 'sed -i s/old/new/ requirements/REQ-001.yml', 'mxcli exec change.mdl'):
            self.assertEqual(self.hook('Bash', {'command': shell})['decision'], 'deny')
        self.assertNotEqual(self.hook('Bash', {'command': 'git push'})['decision'], 'allow')
        self.assertEqual(self.hook('Agent', {'subagent_type': 'general-purpose', 'prompt': 'write requirement'})['decision'], 'deny')
        result = compatibility.resolve_human_resolution(self.root, **request)
        self.assertEqual(result['result'], 'APPLIED')
        self.assertEqual(self.hook('Bash', {'command': command(request)})['decision'], 'allow')
        self.assertEqual(self.hook('Bash', {'command': command({**request, 'value': 'REQ-999'})})['decision'], 'deny')
        self.assertEqual(self.hook('Edit', {'file_path': 'requirements/REQ-001.yml'})['decision'], 'deny')

    def test_human_resolution_source_staleness_blocks_hook(self):
        _, request, command = self.human_resolution_request()
        path = self.root / request['source_path']
        path.write_bytes(path.read_bytes() + b'\n# later source\n')
        self.assertEqual(self.hook('Bash', {'command': command(request)})['decision'], 'deny')

    def test_native_launcher_inventory_allows_context_resync_and_rejects_drift(self):
        tools, compatibility = self.recovery_tools()
        launcher = tools / 'copilot-native-extension.mjs'
        shutil.copyfile(GUARD_DIR.parents[1] / 'scripts' / launcher.name, launcher)
        core_path = self.root / '.mxagile/state/core-provenance.json'
        core = json.loads(core_path.read_bytes())
        core['recovery_tools'][launcher.name] = hashlib.sha256(launcher.read_bytes()).hexdigest()
        core_path.write_text(json.dumps(core))
        compatibility.reconcile_contract(self.root, apply_safe=True)
        epoch = enforcement.guard.load_project_facts(self.root).context_epoch
        epoch['repository']['commit'] = '1' * 40
        self.write_yaml('.concord/context-epoch.yaml', epoch)
        command = f'pwsh -NoProfile -File "{tools / "Write-MxAgileEpochCheckpoint.ps1"}" -ProjectRoot "{self.root}" -PreserveEvidence'
        allowed = self.hook('Bash', {'command': command})
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['controlled_recovery'], 'context_resync')
        original = launcher.read_bytes()
        launcher.write_bytes(original + b'\n// changed launcher\n')
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')
        launcher.write_bytes(original)
        is_symlink = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda path: path == launcher or is_symlink(path)):
            self.assertIsNone(enforcement._controlled_recovery(
                enforcement.guard.load_project_facts(self.root),
                {'tool_name': 'Bash', 'tool_input': {'command': command}}))
        launcher.unlink()
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')

    def test_native_launcher_inventory_allows_controlled_update_and_rejects_drift(self):
        tools, _ = self.recovery_tools()
        launcher = tools / 'copilot-native-extension.mjs'
        shutil.copyfile(GUARD_DIR.parents[1] / 'scripts' / launcher.name, launcher)
        core_path = self.root / '.mxagile/state/core-provenance.json'
        core = json.loads(core_path.read_bytes())
        core['recovery_tools'][launcher.name] = hashlib.sha256(launcher.read_bytes()).hexdigest()
        core_path.write_text(json.dumps(core))
        command = f'python -B "{tools / "dependency_health.py"}" --project-root "{self.root}" --check-updates'
        allowed = self.hook('Bash', {'command': command})
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['controlled_recovery'], 'dependency_health')
        launcher.write_bytes(launcher.read_bytes() + b'\n// changed launcher\n')
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')
        launcher.unlink()
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')

    def test_epoch_recovery_requires_completed_migration_and_preserves_scope(self):
        tools, compatibility = self.recovery_tools()
        command = f'pwsh -NoProfile -File "{tools / "Write-MxAgileEpochCheckpoint.ps1"}" -ProjectRoot "{self.root}" -PreserveEvidence'
        self.assertEqual(self.hook('Bash', {'command': command})['decision'], 'deny')
        compatibility.reconcile_contract(self.root, apply_safe=True)
        epoch = enforcement.guard.load_project_facts(self.root).context_epoch
        epoch['repository']['commit'] = '1' * 40
        self.write_yaml('.concord/context-epoch.yaml', epoch)
        allowed = self.hook('Bash', {'command': command})
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['controlled_recovery'], 'context_resync')
        self.assertEqual(self.hook('Bash', {'command': command + ' -WriteHandoffCopy'})['decision'], 'deny')
        self.assertEqual(self.hook('Write', {'file_path': 'planning/lifecycle/process-state.yaml'})['decision'], 'deny')


class AuxiliaryScopeTests(Phase1BFixture):
    recovery_tools = RecoveryScopeTests.recovery_tools

    def request(self, target='README.md', role='documentation', mutation='create'):
        tools, compatibility = self.recovery_tools()
        request = {'request_reference': 'USER-REALITY-FINDING', 'request_summary': 'Document the current finding only',
                   'target_path': target, 'artifact_role': role, 'scope_relation': 'independent_noncanonical',
                   'mutation': mutation, 'before_fingerprint': 'ABSENT', 'content': '# Reality finding\nBlocked delivery remains blocked.\n'}
        return tools, compatibility, request

    def command(self, tools, compatibility, request, confirmed=True):
        import base64
        encoded = base64.urlsafe_b64encode(json.dumps(request).encode()).decode()
        plan = compatibility.auxiliary_write_plan(self.root, request)
        command = f'python -B "{tools / "project_compatibility.py"}" auxiliary --apply --project-root "{self.root}" --format json --auxiliary-request {encoded} --plan-hash {plan["plan_hash"]} --human-reference {request["request_reference"]} --run-id RUN-AUXILIARY-FIXTURE'
        return command + (' --human-confirmed' if confirmed else '')

    def test_blocked_delivery_allows_only_bound_documentation_and_diagnostic_writes(self):
        for target, role in (('README.md', 'documentation'), ('docs/reality-findings.md', 'documentation'), ('.concord/scratch/CAP/REALITY-FINDING.md', 'diagnostic_findings')):
            tools, compatibility, request = self.request(target, role)
            command = self.command(tools, compatibility, request)
            allowed = self.hook('Bash', {'command': command})
            self.assertEqual(allowed['decision'], 'allow', allowed)
            self.assertEqual(allowed['operation_class'], enforcement.EVIDENCE_WRITE if role == 'diagnostic_findings' else enforcement.AUXILIARY_WRITE)
            before = (self.root / 'planning/mission/mission-state.yaml').read_bytes()
            plan = compatibility.auxiliary_write_plan(self.root, request)
            result = compatibility.apply_auxiliary_write(self.root, request, plan_hash=plan['plan_hash'], human_reference=request['request_reference'], human_confirmed=True, run_id='RUN-AUXILIARY-FIXTURE')
            self.assertEqual(result['result'], 'APPLIED')
            self.assertEqual((self.root / target).read_text(), request['content'])
            self.assertEqual((self.root / 'planning/mission/mission-state.yaml').read_bytes(), before)
            self.assertEqual(self.hook('Edit', {'file_path': 'requirements/REQ-001.yml'})['decision'], 'deny')

    def test_auxiliary_cannot_claim_canonical_or_product_authority(self):
        _, compatibility, request = self.request()
        for target, role in (('requirements/REQ-001.yml', 'documentation'), ('planning/lifecycle/process-state.yaml', 'documentation'), ('planning/mission/mission-state.yaml', 'documentation'), ('.mxagile/migration/state.yaml', 'documentation'), ('App.mpr', 'documentation'), ('javascriptsource/example.js', 'documentation'), ('docs/schemas.md', 'documentation'), ('docs/fixture/REQ-001.md', 'documentation'), ('planning/evidence/diagnostics/report.md', 'diagnostic_findings'), ('.mxagile./policies/support.md', 'documentation'), ('.mxagile /policies/support.md', 'documentation'), ('.mxagi~1/policies/support.md', 'documentation'), ('docs/CON.md', 'documentation'), ('README.md', 'canonical_contract')):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    compatibility.auxiliary_write_plan(self.root, {**request, 'target_path': target, 'artifact_role': role})
        self.write_yaml('requirements/REQ-004.yml', {'ID': 'REQ-004', 'source_path': 'docs/design.md'})
        with self.assertRaisesRegex(ValueError, 'AUXILIARY_SCOPE_PROTECTED'):
            compatibility.auxiliary_write_plan(self.root, {**request, 'target_path': 'docs/design.md'})

    def test_auxiliary_authorization_is_not_a_general_user_or_shell_bypass(self):
        tools, compatibility, request = self.request()
        command = self.command(tools, compatibility, request)
        for altered in (self.command(tools, compatibility, request, False), command.replace('USER-REALITY-FINDING --run-id', 'USER-OTHER-REQUEST --run-id'), command + ' && mxcli exec changes.mdl', command + ' > requirements/REQ-001.yml', command + ' --field status'):
            self.assertEqual(self.hook('Bash', {'command': altered})['decision'], 'deny')
        self.assertEqual(self.hook('Edit', {'file_path': 'README.md', 'user_authorized': True})['decision'], 'deny')
        self.assertEqual(self.hook('Bash', {'command': 'mxcli exec changes.mdl'})['decision'], 'deny')
        self.assertEqual(self.hook('mcp__mendix-studio-pro__create_entity', {'name': 'Admin_CenterYear'})['decision'], 'deny')
        self.assertNotEqual(self.hook('Bash', {'command': 'git push'})['decision'], 'allow')
        plan = compatibility.auxiliary_write_plan(self.root, request)
        for changed in ({'content': 'Other content'}, {'target_path': 'docs/other.md'}, {'artifact_role': 'diagnostic_findings'}, {'mutation': 'replace'}):
            with self.assertRaises(ValueError):
                compatibility.prepare_auxiliary_write(self.root, {**request, **changed}, plan_hash=plan['plan_hash'], human_reference=request['request_reference'], human_confirmed=True, run_id='RUN-AUXILIARY-FIXTURE')

    def test_auxiliary_replace_staleness_and_atomic_failure_remain_scoped(self):
        _, compatibility, request = self.request(mutation='replace')
        target = self.write('README.md', 'Original documentation\n')
        request['before_fingerprint'] = compatibility.digest(target.read_bytes())
        plan = compatibility.auxiliary_write_plan(self.root, request)
        authorization = {'plan_hash': plan['plan_hash'], 'human_reference': request['request_reference'], 'human_confirmed': True, 'run_id': 'RUN-AUXILIARY-FIXTURE'}
        target.write_text('Concurrent documentation\n')
        with self.assertRaisesRegex(ValueError, 'STALE_AUXILIARY_REQUEST'):
            compatibility.apply_auxiliary_write(self.root, request, **authorization)
        self.assertFalse((self.root / compatibility.AUXILIARY_INTERRUPT).exists())
        target.write_text('Original documentation\n')
        replace = compatibility.atomic_replace
        def fail_target(path, raw):
            if path == target:
                raise OSError('interrupted atomic target write')
            return replace(path, raw)
        with mock.patch.object(compatibility, 'atomic_replace', side_effect=fail_target):
            with self.assertRaises(OSError):
                compatibility.apply_auxiliary_write(self.root, request, **authorization)
        self.assertEqual(target.read_text(), 'Original documentation\n')
        self.assertTrue((self.root / compatibility.AUXILIARY_INTERRUPT).is_file())
        self.assertEqual(compatibility.apply_auxiliary_write(self.root, request, **authorization)['result'], 'APPLIED')

    def test_auxiliary_delete_is_one_fingerprinted_file_not_a_wildcard(self):
        tools, compatibility, request = self.request('docs/obsolete-note.md', mutation='delete')
        target = self.write(request['target_path'], 'An explicitly retired support note.\n')
        untouched = self.write('docs/keep-note.md', 'Preserve this support note.\n')
        request.update(content='', before_fingerprint=compatibility.digest(target.read_bytes()))
        plan = compatibility.auxiliary_write_plan(self.root, request)
        authorization = {'plan_hash': plan['plan_hash'], 'human_reference': request['request_reference'],
                         'human_confirmed': True, 'run_id': 'RUN-AUXILIARY-FIXTURE'}
        for scope in ('docs/*.md', 'docs/', 'requirements/REQ-001.yml'):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                compatibility.auxiliary_write_plan(self.root, {**request, 'target_path': scope})
        self.assertEqual(self.hook('Bash', {'command': self.command(tools, compatibility, request)})['decision'], 'allow')
        result = compatibility.apply_auxiliary_write(self.root, request, **authorization)
        self.assertEqual(result['result'], 'APPLIED')
        self.assertFalse(target.exists())
        self.assertTrue(untouched.is_file())
        self.assertEqual(self.hook('Write', {'file_path': 'planning/tasks/TASK-001.yml'})['decision'], 'deny')

    def test_real_epoch_writer_clears_auxiliary_interruption_with_aware_time(self):
        from datetime import datetime
        tools, compatibility, request = self.request()
        helper = 'local_runtime_exclusions.py'
        shutil.copy2(GUARD_DIR.parents[1] / 'scripts' / helper, tools / helper)
        provenance_path = self.root / '.mxagile/state/core-provenance.json'
        provenance = json.loads(provenance_path.read_bytes())
        provenance['recovery_tools'][helper] = hashlib.sha256((tools / helper).read_bytes()).hexdigest()
        provenance_path.write_text(json.dumps(provenance))
        compatibility.reconcile_contract(self.root, apply_safe=True)
        self.resync()
        plan = compatibility.auxiliary_write_plan(self.root, request)
        compatibility.apply_auxiliary_write(self.root, request, plan_hash=plan['plan_hash'],
            human_reference=request['request_reference'], human_confirmed=True, run_id='RUN-AUXILIARY-FIXTURE')
        before = compatibility.resync_preflight(self.root)
        self.assertIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', before['reason_codes'])
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(tools / 'Write-MxAgileEpochCheckpoint.ps1'),
            '-ProjectRoot', str(self.root), '-MissionId', before['mission_id'], '-Wave', before['wave_id'],
            '-CurrentPhase', before['phase'], '-PreserveEvidence'], capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        epoch = compatibility.load_yaml((self.root / '.concord/context-epoch.yaml').read_text())
        checkpoint = datetime.fromisoformat(epoch['repository']['checkpoint_time'].replace('Z', '+00:00'))
        self.assertIsNotNone(checkpoint.tzinfo)
        self.assertNotIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', compatibility.resync_preflight(self.root)['reason_codes'])
        facts = enforcement.guard.load_project_facts(self.root)
        self.assertNotIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC',
                         {f['code'] for f in enforcement.guard.delivery_authorization(facts, enforcement.DELIVERY_WRITE)['must_findings']})

    def test_checkpoint_offsets_and_legacy_naive_require_fresh_migration(self):
        _, compatibility, request = self.request()
        compatibility.reconcile_contract(self.root, apply_safe=True)
        self.resync()
        plan = compatibility.auxiliary_write_plan(self.root, request)
        compatibility.apply_auxiliary_write(self.root, request, plan_hash=plan['plan_hash'],
            human_reference=request['request_reference'], human_confirmed=True, run_id='RUN-AUXILIARY-FIXTURE')
        interruption_path = self.root / compatibility.AUXILIARY_INTERRUPT
        interruption = json.loads(interruption_path.read_bytes())
        interruption['interrupted_at'] = '2030-01-01T10:00:00+00:00'
        interruption_path.write_text(json.dumps(interruption))
        epoch_path = self.root / '.concord/context-epoch.yaml'
        epoch = compatibility.load_yaml(epoch_path.read_text())
        for timestamp, blocked, migration in (
                ('2030-01-01T10:00:01Z', False, False),
                ('2030-01-01T12:00:01+02:00', False, False),
                ('2030-01-01T05:00:01-05:00', False, False),
                ('2030-01-01T12:00:00+02:00', True, False),
                ('2030-01-01T10:00:01', True, True)):
            with self.subTest(timestamp=timestamp):
                epoch['repository']['checkpoint_time'] = timestamp
                self.write_yaml('.concord/context-epoch.yaml', epoch)
                codes = compatibility.resync_preflight(self.root)['reason_codes']
                self.assertEqual('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC' in codes, blocked)
                self.assertEqual('EPOCH_CHECKPOINT_TIMEZONE_MIGRATION_REQUIRED' in codes, migration)
                findings = {f['code'] for f in enforcement.guard.delivery_authorization(
                    enforcement.guard.load_project_facts(self.root), enforcement.DELIVERY_WRITE)['must_findings']}
                self.assertEqual('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC' in findings, blocked)
        epoch['repository']['checkpoint_time'] = '2030-01-01T10:00:02+00:00'
        self.write_yaml('.concord/context-epoch.yaml', epoch)
        self.assertNotIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', compatibility.resync_preflight(self.root)['reason_codes'])

    def test_auxiliary_interrupt_requires_resync_without_completing_delivery(self):
        _, compatibility, request = self.request()
        compatibility.reconcile_contract(self.root, apply_safe=True)
        self.resync()
        plan = compatibility.auxiliary_write_plan(self.root, request)
        compatibility.apply_auxiliary_write(self.root, request, plan_hash=plan['plan_hash'], human_reference=request['request_reference'], human_confirmed=True, run_id='RUN-AUXILIARY-FIXTURE')
        facts = enforcement.guard.load_project_facts(self.root)
        result = enforcement.guard.delivery_authorization(facts, enforcement.DELIVERY_WRITE)
        self.assertIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', {f['code'] for f in result['must_findings']})
        preflight = compatibility.resync_preflight(self.root)
        self.assertEqual(preflight['state'], 'READY_FOR_RESYNC')
        self.assertFalse(preflight['delivery_resume_allowed'])
        self.assertIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', preflight['reason_codes'])
        self.assertEqual(preflight['primary_recovery'], 'resync')
        self.resync()
        self.assertNotIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', compatibility.resync_preflight(self.root)['reason_codes'])
        facts = enforcement.guard.load_project_facts(self.root)
        result = enforcement.guard.delivery_authorization(facts, enforcement.DELIVERY_WRITE)
        self.assertNotIn('AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', {f['code'] for f in result['must_findings']})


class ClaudeRuntimeDiscoveryTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('MXAGILE_TEST_CLAUDE_EXECUTABLE'),
                         'Requires an explicitly selected extension-bundled Claude runtime')
    def test_generated_agent_is_in_native_initialization_inventory_without_a_model_prompt(self):
        executable = Path(os.environ['MXAGILE_TEST_CLAUDE_EXECUTABLE'])
        self.assertTrue(executable.is_file(), 'Configured Claude runtime is missing')
        with tempfile.TemporaryDirectory(prefix='mxagile-native-discovery-') as directory:
            root = Path(directory)
            repo = GUARD_DIR.parents[1]
            generated = subprocess.run(['pwsh', '-NoProfile', '-File',
                str(repo / 'scripts/generate-mxagile-platform-skills.ps1'),
                '-ProjectRoot', str(root), '-SourceRoot', str(repo / '.mxagile')],
                capture_output=True, text=True, timeout=180)
            self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
            agents = self.initialization_agents(executable, root)
            diagnostic = next((agent for agent in agents if agent.get('name') == 'mxagile-diagnostic-agent'), None)
            self.assertIsNotNone(diagnostic, 'Generated diagnostic agent is absent from native initialization')
            self.assertEqual(diagnostic.get('model'), 'sonnet')
            (root / '.claude/agents/mxagile-diagnostic-agent.md').unlink()
            self.assertNotIn('mxagile-diagnostic-agent',
                             [agent.get('name') for agent in self.initialization_agents(executable, root)])

    def initialization_agents(self, executable: Path, root: Path) -> list[dict]:
        environment = {**os.environ, 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
                       'DISABLE_TELEMETRY': '1', 'DISABLE_ERROR_REPORTING': '1'}
        with subprocess.Popen([str(executable), '--print', '--input-format', 'stream-json',
                '--output-format', 'stream-json', '--verbose', '--no-session-persistence',
                '--setting-sources', 'project'], cwd=root, env=environment, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding='utf-8', errors='replace') as process:
            responses = queue.Queue()
            def collect():
                for line in process.stdout:
                    try:
                        message = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if message.get('type') == 'control_response':
                        responses.put(message)
            reader = threading.Thread(target=collect, daemon=True)
            reader.start()
            try:
                process.stdin.write(json.dumps({'type': 'control_request',
                    'request_id': 'mxagile-discovery-probe', 'request': {'subtype': 'initialize'}}) + '\n')
                process.stdin.flush()
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    try:
                        response = responses.get(timeout=1).get('response', {})
                    except queue.Empty:
                        if process.poll() is not None:
                            self.fail('Claude exited before providing its initialization inventory')
                        continue
                    self.assertEqual(response.get('subtype'), 'success', 'Claude initialization failed')
                    agents = response.get('response', {}).get('agents')
                    self.assertIsInstance(agents, list, 'Native initialization did not expose agent inventory')
                    return agents
                self.fail('Claude initialization inventory timed out')
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=10)
                reader.join(timeout=5)


class DiagnosticChildTests(Phase1BFixture):
    def test_canonical_read_only_producer_reaches_real_hook_without_human_or_host_callback(self):
        self.write('requirements/REQ-001.yml', 'ID: REQ-001\ntitle: bounded diagnostic input\n')
        self.write('.mxagile/adapters/claude/agent-delegation.yaml', 'delegation:\n  profiles:\n    MID: sonnet\n    HIGH: opus\n    LIGHT: haiku\n')
        self.write('.claude/agents/mxagile-diagnostic-agent.md', '---\nname: mxagile-diagnostic-agent\nmodel: sonnet\ndescription: diagnostic\ntools:\n  - Read\n  - Glob\n  - Grep\n---\nRead only.\n')
        reference = child_contract.prepare_diagnostic_handoff(self.root, task='Analyze REV-037 versus REV-038. No files changed.',
            source_paths=['requirements/REQ-001.yml'], read_only=True, parent_run_id='RUN-aabbccddee11',
            requested_profile='MID', resolution={'model_selection': 'supported', 'profile_resolution': 'static_mapping',
                'resolution': 'static_mapping', 'resolved_model': 'sonnet', 'requested_reasoning_effort': None,
                'fallback_used': False, 'fallback_reason': None, 'escalation': {
                    'main_profile': 'MID', 'main_model': None, 'requested_child_profile': 'MID', 'resolved_child_profile': 'MID',
                    'requested_child_model': None, 'spawn_request_model': None, 'actual_model': None,
                    'actual_model_status': 'NOT_OBSERVABLE', 'actual_model_source': None,
                    'escalation_policy': 'never', 'escalation_authority': 'main_profile_ceiling',
                    'authority_reference': None, 'decision': 'allowed', 'reason': 'bounded analysis'}})
        handoff = json.loads((self.root / reference).read_bytes())
        self.assertEqual(handoff['delegation_class'], 'READ_ONLY_DIAGNOSTIC')
        self.assertIsNone(handoff['mission_id'])
        self.assertIsNone(handoff['delivery_context']['wave_id'])
        self.assertFalse(handoff['mutation_allowed'])
        for authority in ('delivery_authority', 'lifecycle_authority', 'publication_authority'):
            self.assertEqual(handoff[authority], 'none')
        payload = {'tool_name': 'Agent', 'tool_input': {'subagent_type': 'mxagile-diagnostic-agent',
                   'prompt': f'MXAGILE_HANDOFF:{reference}', 'model': 'sonnet'}}
        with mock.patch.dict(enforcement.os.environ, {'MXAGILE_RUN_ID': 'RUN-aabbccddee11', 'CLAUDECODE': '1'}):
            allowed = enforcement.decide(self.root, payload)
        self.assertEqual(allowed['decision'], 'allow', allowed)
        self.assertEqual(allowed['handoff']['model_profile'], 'MID')
        with mock.patch.dict(enforcement.os.environ, {'MXAGILE_RUN_ID': 'RUN-aabbccddee11', 'CLAUDECODE': '1'}):
            for override in ({'model': 'opus'}, {'tools': ['Write']}, {'isolation': 'worktree'}):
                attempt = {**payload, 'tool_input': {**payload['tool_input'], **override}}
                self.assertEqual(enforcement.decide(self.root, attempt)['decision'], 'deny')
            agent_file = self.root / '.claude/agents/mxagile-diagnostic-agent.md'
            original = agent_file.read_bytes()
            agent_file.write_bytes(original.replace(b'  - Grep', b'  - Write'))
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            for replacement in (b'', b'name: Explore'):
                agent_file.write_bytes(original.replace(b'name: mxagile-diagnostic-agent', replacement))
                self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            agent_file.write_bytes(original)
            self.write('requirements/REQ-001.yml', 'ID: REQ-001\ntitle: changed after handoff\n')
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
        for tool, arguments in (('Write', {'file_path': 'requirements/REQ-002.yml', 'content': 'bad'}),
                                ('Bash', {'command': 'mxcli exec mutation.mdl'}), ('Bash', {'command': 'git push'})):
            denied = enforcement.decide(self.root, {'agent_type': 'mxagile-diagnostic-agent', 'tool_name': tool, 'tool_input': arguments})
            self.assertEqual(denied['decision'], 'deny', denied)
        with self.assertRaisesRegex(ValueError, 'DIAGNOSTIC_SCOPE_NEEDS_HUMAN'):
            child_contract.prepare_diagnostic_handoff(self.root, task='Analyze and adjust if needed.', source_paths=['requirements/REQ-001.yml'],
                read_only=None, parent_run_id='RUN-aabbccddee11', requested_profile='MID', resolution=handoff['model_resolution'])

    def test_claude_projection_has_required_host_registration_name(self):
        target = self.root / 'projection-fixture'
        target.mkdir()
        repo = GUARD_DIR.parents[1]
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(repo / 'scripts/generate-mxagile-platform-skills.ps1'),
                                 '-ProjectRoot', str(target), '-SourceRoot', str(repo / '.mxagile')],
                                capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in (target / '.claude/agents').glob('*.md'):
            definition = enforcement.guard.yaml.safe_load(path.read_text().split('---', 2)[1])
            self.assertEqual(definition.get('name'), path.stem, path.name)
        diagnostic = target / '.claude/agents/mxagile-diagnostic-agent.md'
        self.assertTrue(diagnostic.is_file())
        definition = enforcement.guard.yaml.safe_load(diagnostic.read_text().split('---', 2)[1])
        self.assertEqual(set(definition['tools']), {'Read', 'Grep', 'Glob'})
        self.assertEqual(definition['model'], 'sonnet')

    def test_installed_diagnostic_cli_is_allowed_and_emits_native_sonnet_request(self):
        tools, compatibility = RecoveryScopeTests.recovery_tools(self)
        shutil.copytree(GUARD_DIR, tools / 'control-plane', ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('run_events.py', 'run-event.schema.json'):
            source = GUARD_DIR.parents[1] / 'scripts' / name
            shutil.copyfile(source, tools / 'control-plane' / name)
        canonical = GUARD_DIR.parents[1] / '.mxagile'
        for name in ('capabilities.yaml', 'version.yaml', 'config.yaml'):
            shutil.copyfile(canonical / name, self.root / '.mxagile' / name)
        shutil.copytree(canonical / 'adapters', self.root / '.mxagile/adapters')
        shutil.copyfile(GUARD_DIR.parents[1] / 'scripts/Get-MxAgileCapabilities.ps1', tools / 'Get-MxAgileCapabilities.ps1')
        self.write('requirements/REQ-001.yml', 'ID: REQ-001\ntitle: bounded diagnostic input\n')
        self.write('.claude/agents/mxagile-diagnostic-agent.md', '---\nname: mxagile-diagnostic-agent\nmodel: sonnet\ndescription: diagnostic\ntools:\n  - Read\n  - Glob\n  - Grep\n---\nRead only.\n')
        core_path = self.root / '.mxagile/state/core-provenance.json'
        core = json.loads(core_path.read_bytes())
        core['artifact_contract'] = compatibility.contract_snapshot(self.root)
        core['recovery_tools'] = {p.relative_to(tools).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in tools.rglob('*.py')}
        for name in ('Write-MxAgileEpochCheckpoint.ps1', 'MxAgileAtomicReplace.ps1'):
            core['recovery_tools'][name] = hashlib.sha256((tools / name).read_bytes()).hexdigest()
        core_path.write_text(json.dumps(core))
        script = tools / 'control-plane/child_contract.py'
        arguments = [sys.executable, '-B', str(script), 'diagnostic-handoff', '--project-root', str(self.root),
                     '--task', 'Compare REV-037 and REV-038; no file changes.', '--source-paths', 'requirements/REQ-001.yml',
                     '--read-only', '--main-profile', 'MID']
        command = subprocess.list2cmdline(arguments)
        with mock.patch.dict(enforcement.os.environ, {'CLAUDECODE': '1', 'MXAGILE_RUN_ID': 'RUN-aabbccddee11'}):
            allowed = self.hook('Bash', {'command': command})
            self.assertEqual(allowed['decision'], 'allow', allowed)
            completed = subprocess.run(arguments, capture_output=True, text=True, timeout=120)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            request = json.loads(completed.stdout)
            self.assertEqual(request['model'], 'sonnet')
            self.assertEqual(request['actual_model_status'], 'NOT_OBSERVABLE')
            self.assertEqual(request['agent_availability']['status'], 'HOST_REGISTRATION_NOT_OBSERVABLE')
            self.assertFalse(request['spawn_ready'])
            resolver_args = ['pwsh', '-NoProfile', '-File', str(tools / 'Get-MxAgileCapabilities.ps1'),
                             '-ProjectRoot', str(self.root), '-Capability', 'subagent_spawn', '-Format', 'json',
                             '-Harness', 'claude_code', '-MainProfile', 'MID', '-ModelProfile', 'MID',
                             '-AgentType', 'mxagile-diagnostic-agent', '-AgentTypesObserved']
            for names, status, ready in ((['Explore'], 'AGENT_NOT_REGISTERED', False),
                                         (['mxagile-diagnostic-agent'], 'HOST_AGENT_DISCOVERED', True)):
                observed = subprocess.run(resolver_args + ['-AgentTypes', *names], capture_output=True, text=True, timeout=120)
                self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
                capability = json.loads(observed.stdout)['capabilities'][0]
                availability = capability['integration']['agent_availability']
                self.assertEqual(capability['state']['available'], ready)
                self.assertEqual(availability['status'], status)
                self.assertEqual(availability['spawn_ready'], ready)
                self.assertEqual(availability['execution_status'], 'NOT_OBSERVABLE')
                self.assertEqual(availability['reload_required'], 'NOT_OBSERVABLE')
            payload = {'tool_name': 'Agent', 'tool_input': {'subagent_type': request['subagent_type'],
                       'model': request['model'], 'prompt': request['prompt_marker']}}
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'allow')
            self.assertEqual(self.hook('Bash', {'command': command + ' && git push'})['decision'], 'deny')
            self.assertEqual(self.hook('Bash', {'command': command.replace('--read-only', '')})['decision'], 'deny')

    def test_diagnostic_handoff_cannot_be_relabelled_as_visual_acceptance(self):
        handoff = self.visual_handoff()
        handoff['capability'] = 'read_only_diagnostic'
        evidence = [self.evidence('default'), self.evidence('modal_open')]
        verdict = self.verdict(handoff, evidence)
        result = child_contract.accept_child_result(self.root, handoff, verdict, self.contract, changed_paths=[])
        self.assertEqual(result['status'], 'REJECTED', result)
        self.assertIn('DIAGNOSTIC_RESULT_NOT_DELIVERY', {finding['code'] for finding in result['findings']})
        self.assertIsNone(result['gate'])

    def test_generic_read_only_child_requires_actual_host_constraints(self):
        handoff = self.visual_handoff(parent_run_id='RUN-aabbccddee11')
        handoff.update(capability='read_only_diagnostic', agent_type='fixture-specialist', write_classes=[], evidence_destination=None,
                       allowed_tools=['Read', 'Glob', 'Grep'], required_tools=['Read'],
                       forbidden_mutations=['ALL_WRITES', 'ACCEPTANCE', 'DELIVERY_AUTHORIZATION'], output_contract='diagnostic-findings/1')
        handoff['delivery_context'].update(authorization='read_only', write_scope=[], output_artifacts=[], evidence_destinations=[], commit_expectation='no_commit')
        reference = '.concord/delegation-handoffs/DELEGATION-V1.json'
        self.write(reference, json.dumps(handoff))
        facts = enforcement.guard.load_project_facts(self.root)
        facts.doctor_compatibility = 'BLOCKED'
        payload = {'tool_name': 'Agent', 'tool_input': {'subagent_type': 'fixture-specialist', 'prompt': f'MXAGILE_HANDOFF:{reference}', 'read_only': True}}
        evidence = enforcement.HostBoundaryEvidence(attest_diagnostic_child=lambda h, p: h['parent_run_id'] == 'RUN-aabbccddee11' and h['allowed_tools'] == ['Read', 'Glob', 'Grep'])
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts), mock.patch.object(enforcement, '_persist_event'), mock.patch.dict(enforcement.os.environ, {'MXAGILE_RUN_ID': 'RUN-aabbccddee11'}):
            self.assertEqual(enforcement.decide(self.root, payload)['decision'], 'deny')
            allowed = enforcement.decide(self.root, payload, evidence=evidence)
            self.assertEqual(allowed['decision'], 'allow', allowed)
            handoff['delivery_context']['write_scope'] = ['requirements/']
            self.write(reference, json.dumps(handoff))
            self.assertEqual(enforcement.decide(self.root, payload, evidence=evidence)['decision'], 'deny')


class EnforcementTests(Phase1BFixture):
    def test_healthy_planning_and_evidence_do_not_require_implementing(self):
        for path in ('requirements/REQ-002.yml', 'planning/tasks/TASK-002.yml', '.concord/evidence/proof.json'):
            with self.subTest(path=path):
                self.assertEqual(self.hook('Write', {'file_path': path})['decision'], 'allow')
        self.assertEqual(enforcement.classify_path(self.root, 'planning/tasks/TASK-002.yml'), enforcement.DELIVERY_WRITE)
    def test_reads_stay_lightweight_and_never_call_the_guard(self):
        with mock.patch.object(enforcement.guard, "load_project_facts", side_effect=AssertionError("guard called")):
            result = self.hook("Read", {"file_path": str(self.root / "README.md")})
            self.assertEqual(result["decision"], "allow")
            self.assertIsNone(enforcement.hook_output(result))
            self.assertEqual(self.hook("mcp__mendix-studio-pro__get_page", {})["operation_class"], "READ")

    def test_implementation_write_needs_an_implementing_wave(self):
        denied = self.hook("Write", {"file_path": "javascriptsource/orders/overview.js"})
        self.assertEqual((denied["decision"], denied["operation_class"]), ("deny", "IMPLEMENTATION_WRITE"))
        self.assertIn("MUTATION_PHASE_BLOCKED", denied["reason"])
        self.assertEqual(enforcement.hook_output(denied)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.set_wave("implementing")
        allowed = self.hook("Write", {"file_path": "javascriptsource/orders/overview.js"})
        self.assertEqual(allowed["decision"], "allow")
        self.assertIn("MODEL_SCOPE_NOT_OBSERVABLE", {f["code"] for f in allowed["verdict"]["should_findings"]})
        self.assertEqual(allowed["event"]["type"], "delivery_authorized")

    def test_tool_classification_covers_host_paths(self):
        cases = {
            ("mcp__mendix-studio-pro__create_page", "{}"): "IMPLEMENTATION_WRITE",
            ("Bash", "./mxcli.exe exec mdlsource/w1.mdl -p Fixture.mpr"): "IMPLEMENTATION_WRITE",
            ("Bash", "pwsh ./mxagile-setup.ps1"): "FRAMEWORK_WRITE",
            ("Bash", "git commit -m x"): "CONTROLLED_MUTATION",
            ("Write", "planning/evidence/x.png"): "EVIDENCE_WRITE",
            ("Write", "planning/lifecycle/process-state.yaml"): "LIFECYCLE_WRITE",
            ("UnknownTool", ""): "IMPLEMENTATION_WRITE",
        }
        for (tool, value), expected in cases.items():
            tool_input = {"command": value} if tool == "Bash" else {"file_path": value}
            with self.subTest(tool=tool, value=value):
                self.assertEqual(enforcement.classify_tool_call(self.root, {"tool_name": tool, "tool_input": tool_input})[0], expected)

    def test_normal_framework_command_is_not_recovery_authority(self):
        self.write(".mxagile/state/update-transaction.json", json.dumps({"state": "PARTIAL_UPDATE"}))
        self.assertEqual(self.hook("Bash", {"command": "pwsh ./mxagile-setup-company-layer.ps1 -ResumeUpdate"})["decision"], "deny")
        doctor = f'python "{self.root / ".mxagile/tools/project_compatibility.py"}" doctor --project-root "{self.root}" --format json'
        self.assertEqual(self.hook('Bash', {'command': doctor})['decision'], 'allow')
        self.set_wave("implementing")
        self.assertEqual(self.hook("Write", {"file_path": "javascriptsource/a.js"})["decision"], "deny")

    def test_unavailable_guard_fails_closed(self):
        with mock.patch.object(enforcement.guard, "load_project_facts", side_effect=RuntimeError("boom")):
            result = self.hook("Write", {"file_path": "javascriptsource/a.js"})
        self.assertEqual(result["decision"], "deny")
        self.assertIn("GUARD_UNAVAILABLE", result["reason"])

    def test_child_spawn_requires_a_validated_handoff(self):
        for name in ("Explore", "Plan", "claude-code-guide", "statusline-setup"):
            with self.subTest(name=name):
                denied = self.hook("Agent", {"subagent_type": name, "prompt": "look"})
                self.assertEqual(denied["decision"], "deny")
                self.assertIn("CHILD_HANDOFF_MISSING", denied["reason"])
        self.assertFalse(any(event["event_type"] == "child_started"
                             for event in enforcement.run_events.read_events(self.root)["events"]))
        denied = self.hook("Agent", {"subagent_type": "mxagile-implementation-agent", "prompt": "build pages"})
        self.assertEqual(denied["decision"], "deny")
        self.assertIn("CHILD_HANDOFF_MISSING", denied["reason"])


class NativeWriteAdapterTests(Phase1BFixture):
    def setUp(self):
        super().setUp()
        self.set_wave('discovery')
        self.relative = 'planning/ui-inventory/PAGE-KONFIGURATION-OVERVIEW.yaml'
        self.candidate = json.dumps({
            'page_id': 'PAGE-KONFIGURATION-OVERVIEW',
            'source_mockup': 'input-resources/ui-ux/orders/index.html',
            'purpose': 'DRAFT_CODE_MODEL_OBSERVATION_NOT_BROWSER_OR_MOCKUP_APPROVAL: Grüße',
        }, ensure_ascii=False) + '\n'
        self.native = {'path': str(self.root / self.relative), 'file_text': self.candidate}
        self.legacy = {'file_path': self.native['path'], 'content': self.candidate}

    def test_native_legacy_and_matching_aliases_prevalidate_identical_inventory_bytes(self):
        import project_compatibility
        expected = 'sha256:' + hashlib.sha256(self.candidate.encode('utf-8')).hexdigest()
        for values in (self.native, self.legacy, {**self.native, **self.legacy}):
            with self.subTest(values=values):
                payload = {'tool_name': 'Write', 'tool_input': values}
                result = self.hook('Write', values)
                self.assertEqual((result['operation_class'], result['decision']), ('DELIVERY_WRITE', 'allow'), result)
                projected = enforcement._prevalidate_candidate(self.root, payload)
                self.assertEqual(projected['decision'], 'prevalidated')
                self.assertTrue(projected['prevalidation']['valid'])
                self.assertEqual(projected['candidate_fingerprint'], expected)
                journal = project_compatibility.last_canonical_write_journal(self.root)
                self.assertEqual(journal['target_path'], self.relative)
                self.assertEqual(journal['authorized_result_fingerprint'], expected)
                self.assertFalse((self.root / self.relative).exists())
        self.assertEqual(self.hook('Write', {'file_path': self.relative})['decision'], 'allow')

    def test_invalid_write_contract_is_rejected_at_every_entrypoint(self):
        cases = [None, [], {}, {'path': self.native['path']}, {'file_text': self.candidate},
                 {'path': '', 'file_text': self.candidate}, {'path': ' ', 'file_text': self.candidate},
                 {'path': 123, 'file_text': self.candidate}, {'path': 'bad\x00path', 'file_text': self.candidate},
                 {**self.native, 'file_text': None}, {**self.native, 'file_text': 123},
                 {**self.native, 'file_path': 'different.yaml'}, {**self.native, 'content': 'different'},
                 {**self.native, 'content': None}, {**self.native, 'old_str': 'extra'},
                 {**self.legacy, 'unexpected': True}, {**self.legacy, 'content': []}]
        for values in cases:
            with self.subTest(values=values):
                payload = {'tool_name': 'Write', 'tool_input': values}
                result = enforcement.decide(self.root, payload)
                self.assertEqual(result['decision'], 'deny', result)
                self.assertIn('CANDIDATE_MUTATION_UNAPPLICABLE', result['reason'])
                with self.assertRaises(ValueError):
                    enforcement.classify_tool_call(self.root, payload)
                with self.assertRaises(ValueError):
                    enforcement._prevalidate_candidate(self.root, payload)
                with self.assertRaises(ValueError):
                    enforcement.observe_canonical_write(self.root, {**payload, 'hook_event_name': 'PostToolUse'})
        self.assertFalse((self.root / self.relative).exists())

    def test_invalid_inventory_bytes_are_denied_before_journaling(self):
        import project_compatibility
        for content in ('', 'invalid: [yaml', '{}', json.dumps({'page_id': 'NOT-A-PAGE',
                        'source_mockup': 'input-resources/ui-ux/orders/index.html', 'purpose': 'Observed'})):
            for values in ({**self.native, 'file_text': content}, {**self.legacy, 'content': content}):
                with self.subTest(values=values):
                    result = self.hook('Write', values)
                    self.assertEqual(result['decision'], 'deny', result)
                    self.assertIn('CANONICAL_WRITE_PREVALIDATION_FAILED', result['reason'])
                    self.assertFalse(result['prevalidation']['valid'])
                    self.assertIsNone(project_compatibility.last_canonical_write_journal(self.root))
        self.assertFalse((self.root / self.relative).exists())

    def test_write_aliases_preserve_discovery_protected_target_and_unknown_tool_denials(self):
        for path, operation, reason in (
                ('App.mpr', 'IMPLEMENTATION_WRITE', 'MUTATION_PHASE_BLOCKED'),
                ('.git/config', 'CANONICAL_REPAIR', 'BOUND_CANONICAL_REPAIR_REQUIRED')):
            for values in ({'path': path, 'file_text': self.candidate}, {'file_path': path, 'content': self.candidate}):
                with self.subTest(values=values):
                    result = self.hook('Write', values)
                    self.assertEqual((result['operation_class'], result['decision']), (operation, 'deny'), result)
                    self.assertIn(reason, result['reason'])
        self.set_wave('implementing')
        self.assertEqual(self.hook('Write', {'path': 'App.mpr', 'file_text': 'fixture only'})['decision'], 'allow')
        self.set_wave('discovery')
        for tool in ('create', 'functions.create', 'UnknownTool'):
            result = self.hook(tool, self.native)
            self.assertEqual((result['operation_class'], result['decision']), ('IMPLEMENTATION_WRITE', 'deny'), result)
        result = self.hook('Bash', {'command': f"Set-Content '{self.relative}' -Value '{self.candidate.strip()}'"})
        self.assertEqual(result['decision'], 'deny', result)
        self.assertIn('CANONICAL_WRITE_NOT_PROJECTABLE', result['reason'])

    def test_native_outside_root_aliases_fail_closed_at_every_entrypoint(self):
        for path in (str(self.root.parent / 'foreign' / self.relative), '../foreign/' + self.relative):
            for values in ({'path': path, 'file_text': self.candidate},
                           {'file_path': path, 'file_text': self.candidate},
                           {'path': path, 'content': self.candidate}):
                with self.subTest(values=values):
                    payload = {'tool_name': 'Write', 'tool_input': values}
                    result = self.hook('Write', values)
                    self.assertEqual(result['decision'], 'deny', result)
                    self.assertIn('CANDIDATE_TARGET_OUTSIDE_PROJECT', result['reason'])
                    with self.assertRaises(ValueError):
                        enforcement.classify_tool_call(self.root, payload)
                    with self.assertRaises(ValueError):
                        enforcement._prevalidate_candidate(self.root, payload)
                    with self.assertRaises(ValueError):
                        enforcement.observe_canonical_write(self.root, {**payload, 'hook_event_name': 'PostToolUse'})
        result = self.hook('Write', {'file_path': str(self.root.parent / 'foreign/planning/mission/mission-state.yaml'),
                                     'content': self.candidate})
        self.assertEqual(result['decision'], 'deny', result)
        self.assertIn('CANDIDATE_TARGET_OUTSIDE_PROJECT', result['reason'])

    def test_native_write_postobservation_binds_actual_candidate_and_rejects_conflicts(self):
        payload = {'tool_name': 'Write', 'tool_input': self.native, 'session_id': 'fixture-write-session',
                   'tool_use_id': 'fixture-write-call'}
        result = enforcement.decide(self.root, payload)
        self.assertEqual((result['operation_class'], result['decision']), ('DELIVERY_WRITE', 'allow'), result)
        journal = enforcement.doctor_repair._json(self.root, enforcement.doctor_repair.JOURNAL_PATH)
        entry = journal['writes'][self.relative]
        self.assertEqual(entry['authorized_sha256'], hashlib.sha256(self.candidate.encode('utf-8')).hexdigest())
        self.assertFalse(entry['before_existed'])
        target = self.root / self.relative
        target.parent.mkdir(parents=True, exist_ok=True)
        post = {**payload, 'hook_event_name': 'PostToolUse'}
        target.write_bytes(self.candidate.replace('\n', '\r\n').encode('utf-8'))
        with self.assertRaises(enforcement.doctor_repair.RepairError):
            enforcement.observe_canonical_write(self.root, post)
        target.write_bytes(self.candidate.encode('utf-8'))
        for changed in ({'session_id': 'foreign'}, {'is_error': True},
                        {'tool_input': {**self.native, 'file_path': 'different.yaml'}},
                        {'tool_input': {**self.native, 'content': 'different'}}):
            with self.subTest(changed=changed), self.assertRaises((ValueError, enforcement.doctor_repair.RepairError)):
                enforcement.observe_canonical_write(self.root, {**post, **changed})
        enforcement.observe_canonical_write(self.root, post)
        journal = enforcement.doctor_repair._json(self.root, enforcement.doctor_repair.JOURNAL_PATH)
        self.assertEqual(journal['writes'][self.relative]['ownership_state'], 'ATTESTED_HOST_WRITE')
        self.assertEqual((self.root / self.relative).read_bytes(), self.candidate.encode('utf-8'))


class NativeAdapterTests(Phase1BFixture):
    def test_done_wave_native_edit_registers_discovery_without_reopening_done(self):
        self.set_wave('done')
        planning = self.root / 'planning/execution-waves.md'
        planned = '# Waves\n\n## Wave W01 - Done\n\n## Wave W02 - Authorized planning\n'
        result = self.hook('Edit', {'path': str(planning), 'old_str': planning.read_bytes().decode(), 'new_str': planned})
        self.assertEqual((result['operation_class'], result['decision']), ('LIFECYCLE_WRITE', 'allow'), result)
        self.write('planning/execution-waves.md', planned)
        path = self.root / 'planning/lifecycle/process-state.yaml'
        before = path.read_bytes()
        document = json.loads(json.dumps(enforcement.guard.yaml.safe_load(before.decode())))
        prior = document['waves']['W01'].copy()
        document['waves']['W02'] = {'phase': 'discovery', 'gates': {
            'gate_to_refinement': {'result': 'not_recorded'}, 'gate_to_ready': {'result': 'not_recorded'}}}
        candidate = json.dumps(document)
        result = self.hook('Edit', {'path': str(path), 'old_str': before.decode(), 'new_str': candidate})
        self.assertEqual((result['operation_class'], result['decision']), ('LIFECYCLE_WRITE', 'allow'), result)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(document['waves']['W01'], prior)
        self.assertIn('sha256:', enforcement._prevalidate_candidate(self.root, {
            'tool_name': 'Edit', 'tool_input': {'path': str(path), 'old_str': before.decode(), 'new_str': candidate}})['candidate_fingerprint'])
        product = {'path': str(self.root / 'javascriptsource/orders/overview.js'),
                   'old_str': 'overview = 1', 'new_str': 'overview = 2'}
        self.assertEqual(self.hook('Edit', product)['decision'], 'deny')
        self.set_wave('implementing')
        self.assertEqual(self.hook('Edit', product)['decision'], 'allow')

    def decision_input(self):
        relative = 'planning/decisions/DEC-058.yml'
        self.write(relative, json.dumps({'ID': 'DEC-058', 'title': 'Year navigation decision',
            'status': 'PROPOSED', 'decision_type': 'ux_interaction', 'topic': 'Year context',
            'decision_text': 'Switch the viewing year only.', 'owner': 'developer'}))
        return {'path': str(self.root / relative), 'old_str': 'Year navigation decision',
                'new_str': 'Updated year navigation decision'}

    def test_native_and_matching_claude_aliases_keep_candidate_and_postwrite_binding(self):
        native = self.decision_input()
        claude = {'file_path': native['path'], 'old_string': native['old_str'], 'new_string': native['new_str']}
        fingerprints = []
        for values in (native, claude, {**native, **claude}):
            result = self.hook('Edit', values)
            self.assertEqual(result['decision'], 'allow', result)
            projected = enforcement._prevalidate_candidate(self.root, {'tool_name': 'Edit', 'tool_input': values})
            self.assertIsNotNone(projected)
            fingerprints.append(projected['candidate_fingerprint'])
        self.assertEqual(len(set(fingerprints)), 1)
        relative = 'planning/decisions/DEC-058.yml'
        journal = {'run_id': 'RUN-fixture', 'writes': {relative: {'host_session_id': 'fixture'}}}
        payload = {'hook_event_name': 'PostToolUse', 'tool_name': 'Edit', 'tool_input': native,
                   'session_id': 'fixture', 'tool_use_id': 'fixture-call'}
        with mock.patch.object(enforcement.doctor_repair, '_json', return_value=journal), \
                mock.patch.object(enforcement.doctor_repair, 'attest_write') as attest:
            enforcement.observe_canonical_write(self.root, payload)
            attest.assert_called_once_with(self.root, relative, 'RUN-fixture', 'fixture-call')
            for changed in ({'session_id': 'wrong'}, {'is_error': True},
                            {'tool_input': {**native, 'file_path': 'other.yml'}}):
                with self.subTest(postwrite=changed), self.assertRaises((ValueError, enforcement.doctor_repair.RepairError)):
                    enforcement.observe_canonical_write(self.root, {**payload, **changed})
            self.assertEqual(attest.call_count, 1)

    def test_native_invalid_conflicting_and_ambiguous_edits_fail_closed(self):
        self.set_wave('implementing')
        native = self.decision_input()
        path = Path(native['path'])
        before = path.read_bytes()
        cases = [None, [], {}, {'path': native['path']},
                 {**native, 'file_path': 'other.yml'}, {**native, 'old_string': 'different'},
                 {**native, 'new_string': 'different'}, {**native, 'old_str': ''},
                 {**native, 'new_str': None}, {**native, 'replace_all': 'false'},
                 {**native, 'edits': []}, {**native, 'old_str': 'not present'},
                 {**native, 'old_str': 'PROPOSED', 'new_str': 'NOT_A_STATUS'}]
        for values in cases:
            with self.subTest(values=values):
                self.assertEqual(self.hook('Edit', values)['decision'], 'deny')
                self.assertEqual(path.read_bytes(), before)
        path.write_bytes(before.replace(b'Year context', b'developer'))
        ambiguous = {**native, 'old_str': 'developer', 'new_str': 'human'}
        self.assertEqual(self.hook('Edit', ambiguous)['decision'], 'deny')

    def test_only_bound_nonexecuting_resolver_is_read_safe(self):
        root = self.root / 'resolver with spaces'
        script = root / '.mxagile/tools/Resolve-MxAgileMxcli.ps1'
        script.parent.mkdir(parents=True)
        shutil.copyfile(GUARD_DIR.parents[1] / 'scripts/Resolve-MxAgileMxcli.ps1', script)
        command = f'pwsh -NoProfile -File "{script}" -ProjectRoot "{root}" -ConfiguredPath mxcli.exe'
        with mock.patch.object(enforcement.guard, 'load_project_facts', side_effect=AssertionError('guard called')), \
                mock.patch.object(enforcement.subprocess, 'run', side_effect=AssertionError('subprocess called')):
            for tool in ('Bash', 'powershell'):
                result = enforcement.decide(root, {'tool_name': tool, 'tool_input': {'command': command}})
                self.assertEqual((result['decision'], result['operation_class']), ('allow', 'READ'), result)
        invalid = [command + ' -ResolveRecipe', command + ' -AllowPathFallback', command + '; echo done',
                   command + ' -ResolveRecipe -DbNameOverride unittest',
                   command + ' -ResolveRecipe -DbNameOverride update-mxcli',
                   command + ' > $null', command.replace('-NoProfile ', ''),
                   command.replace('mxcli.exe', 'other.exe'), command.replace(f'-ProjectRoot "{root}"', f'-ProjectRoot "{self.root}"'),
                   f'& "{script}" -ProjectRoot "{root}" -ConfiguredPath mxcli.exe']
        for text in invalid:
            with self.subTest(command=text):
                self.assertEqual(enforcement.classify_shell(root, text), enforcement.IMPLEMENTATION_WRITE)
                self.assertEqual(enforcement.decide(root, {'tool_name': 'Bash', 'tool_input': {'command': text}})['decision'], 'deny')
        script.write_bytes(script.read_bytes() + b'\n# changed tool\n')
        self.assertNotEqual(enforcement.classify_shell(root, command), enforcement.READ)
        self.assertEqual(enforcement.decide(root, {'tool_name': 'Bash', 'tool_input': {'command': command}})['decision'], 'deny')


class RoutingWriterTests(GuardFixture):
    def setUp(self):
        super().setUp()
        tools = self.root / '.mxagile/tools'
        tools.mkdir(parents=True, exist_ok=True)
        for name in ('Save-MxAgileRoutingDecision.ps1', 'Read-MxAgileEpochCheckpoint.ps1'):
            shutil.copyfile(GUARD_DIR.parents[1] / 'scripts' / name, tools / name)
        self.input = self.write('.concord/scratch/user038/routing-input.json', json.dumps({
            'schema_version': '1.0', 'mission_id': MISSION, 'decision_id': 'ROUTE-user038-fixture',
            'session_identity': None, 'work_package': 'Owned classifier fixture', 'requested_agent_type': None,
            'work_class': 'bounded_semantic', 'scope': {'summary': 'One fixture source', 'paths': ['docs/source.md']},
            'artifact_count': 1, 'semantic': True, 'deterministic': False, 'capability_state': 'unsupported',
            'requested_profile': None, 'route': 'MAIN_AGENT', 'reason': 'No observed fixture spawn tool',
            'fallback_reason': None, 'delegation_attempted': False, 'spawn_outcome': 'not_attempted',
            'delegation_id': None, 'result_reference': None, 'main_consumed': False, 'compaction_occurred': False,
            'result_reused': False, 'stale_result_rejected': False, 'batch_restarted': False,
            'references': [{'path': 'docs/source.md', 'identity': 'fixture-source'}]}))
        self.write('docs/source.md', 'Owned routing source; not CAP or model acceptance.\n')
        self.argv = ['pwsh', '-NoProfile', '-File', str(tools / 'Save-MxAgileRoutingDecision.ps1'),
                     '-ProjectRoot', str(self.root), '-InputFile', str(self.input)]
        self.command = ' '.join(f'"{value}"' if i in (3, 5, 7) else value for i, value in enumerate(self.argv))
        self.discovery()

    def discovery(self, phase='discovery'):
        self.set_wave(phase)
        self.resync()
        path = self.root / '.concord/context-epoch.yaml'
        epoch = enforcement.guard.yaml.safe_load(path.read_text())
        epoch['lifecycle']['current_phase'] = phase
        epoch['artifacts'] = []
        self.write_yaml('.concord/context-epoch.yaml', epoch)

    def hook(self, command=None, **payload):
        return enforcement.decide(self.root, {'tool_name': 'powershell',
            'tool_input': {'command': command or self.command}, **payload})

    def test_exact_writer_is_lifecycle_not_model_and_still_guarded(self):
        for phase in ('discovery', 'refinement'):
            self.discovery(phase)
            with mock.patch.object(enforcement.subprocess, 'run', side_effect=AssertionError('classifier executed writer')):
                self.assertEqual(enforcement.classify_shell(self.root, self.command), enforcement.LIFECYCLE_WRITE)
            result = self.hook()
            self.assertEqual((result['operation_class'], result['decision']), ('LIFECYCLE_WRITE', 'allow'), result)
            unknown = self.command.replace('Save-MxAgileRoutingDecision.ps1', 'Unknown.ps1')
            self.assertEqual(enforcement.classify_shell(self.root, unknown), enforcement.IMPLEMENTATION_WRITE)
            self.assertIn('MUTATION_PHASE_BLOCKED', self.hook(unknown)['reason'])
        self.write('.mxagile/state/update-transaction.json', json.dumps({'state': 'PARTIAL_UPDATE'}))
        self.assertEqual(self.hook()['decision'], 'deny')
        (self.root / '.mxagile/state/update-transaction.json').unlink()
        epoch = self.root / '.concord/context-epoch.yaml'
        before = epoch.read_text()
        epoch.write_text(before.replace(MISSION, 'MISSION-stale'))
        self.assertEqual(self.hook()['decision'], 'deny')
        epoch.write_text(before)
        with mock.patch.object(enforcement.guard, 'load_project_facts', side_effect=RuntimeError('unavailable')):
            self.assertEqual(self.hook()['decision'], 'deny')
        self.assertEqual(self.hook(agent_type='mxagile-diagnostic-agent')['decision'], 'deny')

    def test_unsafe_argv_and_untrusted_producers_fail_closed(self):
        invalid = [self.command + suffix for suffix in (' -Force', ' -InputFile other.json', '; echo done',
                   ' && git status', ' | Out-Null', ' > output.json', ' > .concord/scratch/output.json',
                   ' > $null', ' --extra unittest', ' --extra update-mxcli')]
        invalid += [self.command.replace('-NoProfile ', ''), self.command.replace('pwsh ', 'powershell ', 1),
                    self.command.replace('-File ', '-Command ', 1),
                    self.command.replace(f'-ProjectRoot "{self.root}"', f'-ProjectRoot "{self.root.parent}"'),
                    self.command.replace(str(self.input), str(self.root / 'docs/source.md')),
                    self.command.replace(str(self.input), str(self.root / '.concord/scratch/../context-epoch.yaml')),
                    self.command.replace(str(self.input), str(self.root.parent / 'outside.json')),
                    self.command.replace(str(self.input), '$env:INPUT'),
                    self.command.replace(str(self.argv[3]), str(self.root / 'foreign/Save-MxAgileRoutingDecision.ps1')),
                    self.command.replace(str(self.input), '.concord/scratch/user038/routing-input.json'),
                    f'& "{self.argv[3]}" -ProjectRoot "{self.root}" -InputFile "{self.input}"']
        for command in invalid:
            with self.subTest(command=command):
                self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
                self.assertEqual(self.hook(command)['decision'], 'deny')
        for name in ('Save-MxAgileRoutingDecision.ps1', 'Read-MxAgileEpochCheckpoint.ps1'):
            path = self.root / '.mxagile/tools' / name
            original = path.read_bytes()
            for data in (None, original + b'\n# changed producer\n'):
                if data is None:
                    path.unlink()
                else:
                    path.write_bytes(data)
                self.assertEqual(enforcement.classify_shell(self.root, self.command), enforcement.IMPLEMENTATION_WRITE)
                self.assertEqual(self.hook()['decision'], 'deny')
            path.write_bytes(original)

    def test_writer_paths_reject_reparse_points(self):
        target = self.root / '.concord/scratch/linked.json'
        try:
            target.symlink_to(self.input)
        except OSError as exc:
            self.skipTest(f'Fixture symlink privilege unavailable: {exc}')
        command = self.command.replace(str(self.input), str(target))
        self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
        target.unlink()
        routing_dir = self.root / '.concord/routing-decisions'
        routing_dir.mkdir()
        record = routing_dir / 'ROUTE-user038-fixture.json'
        checkpoint = self.root / '.concord/context-epoch.yaml'
        source = self.root / 'docs/source.md'
        for path in (record, checkpoint, source):
            original = path.read_bytes() if path.exists() else None
            if path.exists():
                path.unlink()
            path.symlink_to(self.input)
            with self.subTest(path=path):
                self.assertEqual(enforcement.classify_shell(self.root, self.command), enforcement.IMPLEMENTATION_WRITE)
            path.unlink()
            if original is not None:
                path.write_bytes(original)
        producer = Path(self.argv[3])
        original = producer.read_bytes()
        other = self.write('producer.ps1', original.decode('utf-8'))
        producer.unlink()
        producer.symlink_to(other)
        self.assertEqual(enforcement.classify_shell(self.root, self.command), enforcement.IMPLEMENTATION_WRITE)

    def test_real_canonical_writer_only_persists_record_and_epoch_reference(self):
        if not shutil.which('pwsh'):
            self.skipTest('PowerShell unavailable; actual writer fixture NOT RUN')
        self.assertEqual(self.hook()['decision'], 'allow')
        before_epoch = enforcement.guard.yaml.safe_load((self.root / '.concord/context-epoch.yaml').read_text())
        before_files = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*')
                        if p.is_file() and '.git' not in p.relative_to(self.root).parts}
        observed = subprocess.run(self.argv, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
        self.assertEqual(json.loads(observed.stdout)['state'], 'RECORDED')
        relative = '.concord/routing-decisions/ROUTE-user038-fixture.json'
        record = json.loads((self.root / relative).read_text())
        self.assertEqual(record['route'], 'MAIN_AGENT')
        self.assertEqual(record['source_fingerprints'], [{'path': 'docs/source.md', 'identity': 'fixture-source',
            'sha256': hashlib.sha256((self.root / 'docs/source.md').read_bytes()).hexdigest()}])
        self.assertTrue(record['recorded_at'])
        after_epoch = enforcement.guard.yaml.safe_load((self.root / '.concord/context-epoch.yaml').read_text())
        self.assertEqual(after_epoch.pop('artifacts'), [{'id': 'ROUTE-user038-fixture', 'type': 'routing_decision',
                                                      'path_or_reference': relative}])
        before_epoch.pop('artifacts')
        self.assertEqual(after_epoch, before_epoch)
        after_files = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob('*')
                       if p.is_file() and '.git' not in p.relative_to(self.root).parts}
        changed = {p for p in before_files.keys() | after_files.keys() if before_files.get(p) != after_files.get(p)}
        self.assertEqual(changed, {relative, '.concord/context-epoch.yaml'})
        invalid = json.loads(self.input.read_text())
        for update in ({'mission_id': 'MISSION-wrong'}, {'reason': 'ghp_' + 'x' * 24},
                       {'semantic': 'true'}, {'references': [{'path': '../outside', 'identity': ''}]}):
            self.input.write_text(json.dumps({**invalid, **update}))
            rejected = subprocess.run(self.argv, cwd=self.root, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual((self.root / relative).read_bytes(), after_files[relative])
            self.assertEqual((self.root / '.concord/context-epoch.yaml').read_bytes(), after_files['.concord/context-epoch.yaml'])


class GitIndexReaderTests(Phase1BFixture):
    def reader_binding(self) -> str:
        script = self.root / '.mxagile/tools/git_index_integrity.py'
        script.parent.mkdir(parents=True, exist_ok=True)
        payload = (GUARD_DIR.parents[1] / 'scripts/git_index_integrity.py').read_bytes().replace(b'\r\n', b'\n')
        script.write_bytes(payload)
        self.write('.mxagile/state/core-provenance.json', json.dumps({'schema_version': '1',
            'commit': '7e9166b2ea01f1954a2fe6b107a689ef05b57cbf',
            'recovery_tools': {'git_index_integrity.py': hashlib.sha256(payload).hexdigest()}}))
        return f'python -B "{script}" --project-root "{self.root}"'

    def test_only_bound_default_index_inspection_is_read_safe_without_execution(self):
        command = self.reader_binding()
        for phase in ('done', 'discovery'):
            self.set_wave(phase)
            with mock.patch.object(enforcement.guard, 'load_project_facts', side_effect=AssertionError('guard called')), \
                    mock.patch.object(enforcement.subprocess, 'run', side_effect=AssertionError('subprocess called')):
                for text in (command, command.replace('python -B ', 'python ', 1)):
                    for tool in ('Bash', 'powershell'):
                        result = self.hook(tool, {'command': text})
                        self.assertEqual((result['decision'], result['operation_class']), ('allow', 'READ'), result)

    def test_invalid_index_reader_forms_and_untrusted_tool_remain_critical(self):
        command = self.reader_binding()
        self.set_wave('done')
        invalid = [command + ' --recovery index-rebuild', command + ' --verify-before baseline.json',
                   command + ' --user-authorized', command + ' --scope-reviewed', command + ' --command-exit 0',
                   command + ' --help', command + ' --extra unittest', command + ' --extra update-mxcli',
                   command.replace('git_index_integrity.py"', 'git_index_integrity.py --bad"') + ' --extra unittest',
                   command.replace('git_index_integrity.py"', 'git_index_integrity.py --bad"') + ' --extra update-mxcli',
                   command.removeprefix('python -B ') + ' --extra unittest',
                   command + '; echo done', command + ' > output.json', command.replace('python -B ', 'python -B -B '),
                   command.replace('python -B ', 'python -c '), command.replace('python -B ', 'py -B '),
                   command.replace('--project-root "' + str(self.root), '--project-root "' + str(self.root.parent)),
                   command.replace(str(self.root / '.mxagile/tools/git_index_integrity.py'),
                                   str(self.root.parent / 'foreign/git_index_integrity.py')),
                   'python .mxagile/tools/git_index_integrity.py --project-root .']
        for text in invalid:
            with self.subTest(command=text):
                self.assertEqual(enforcement.classify_shell(self.root, text), enforcement.IMPLEMENTATION_WRITE)
                self.assertEqual(self.hook('powershell', {'command': text})['decision'], 'deny')
        core = self.root / '.mxagile/state/core-provenance.json'
        saved = core.read_bytes()
        for content in (b'{}', b'{bad', saved.replace(b'7e9166b2', b'not-sha!'),
                        saved.replace(b'git_index_integrity.py', b'foreign.py')):
            core.write_bytes(content)
            self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
        core.write_bytes(saved)
        script = self.root / '.mxagile/tools/git_index_integrity.py'
        script.write_bytes(script.read_bytes() + b'\n# altered tool\n')
        self.assertEqual(enforcement.classify_shell(self.root, command), enforcement.IMPLEMENTATION_WRITE)
        self.assertEqual(self.hook('powershell', {'command': command})['decision'], 'deny')
        self.assertEqual(self.hook('Edit', {'path': str(self.root / 'javascriptsource/orders/overview.js'),
            'old_str': 'overview = 1', 'new_str': 'overview = 2'})['decision'], 'deny')


class MissionRebindTests(Phase1BFixture):
    def mission_edit(self, before: dict, after: dict) -> dict:
        return {'path': str(self.root / 'planning/mission/mission-state.yaml'),
                'old_str': enforcement.guard.yaml.safe_dump(before, sort_keys=False).replace('\n', os.linesep),
                'new_str': enforcement.guard.yaml.safe_dump(after, sort_keys=False)}

    def registration(self, phase: str = 'discovery', *, planned: bool = True) -> dict:
        self.set_wave('done')
        process = enforcement.guard.yaml.safe_load((self.root / 'planning/lifecycle/process-state.yaml').read_text())
        process['waves']['W02'] = {'phase': phase, 'gates': {
            'gate_to_refinement': {'result': 'not_recorded'}, 'gate_to_ready': {'result': 'not_recorded'}}}
        self.write_yaml('planning/lifecycle/process-state.yaml', process)
        if planned:
            self.write('planning/execution-waves.md', '# Waves\n\n## Wave W01 - Done\n\n## Wave W02 - Planning\n')
        mission = enforcement.guard.yaml.safe_load((self.root / 'planning/mission/mission-state.yaml').read_text())
        mission.update(scope='REQ-139 planning only; MODEL/PRODUCTDATA HOLD', waves_in_scope=['W01'])
        self.write_yaml('planning/mission/mission-state.yaml', mission)
        return mission

    def test_premature_rebind_denied_and_binding_inverse_preserves_done(self):
        before = self.registration('not_started', planned=False)
        after = {**before, 'active_wave': 'W02', 'waves_in_scope': ['W01', 'W02']}
        process = (self.root / 'planning/lifecycle/process-state.yaml').read_bytes()
        with self.subTest(operation='premature'):
            result = self.hook('Edit', self.mission_edit(before, after))
            self.assertEqual(result['decision'], 'deny', result)
        self.write_yaml('planning/mission/mission-state.yaml', after)
        facts = enforcement.guard.load_project_facts(self.root)
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts):
            result = self.hook('Edit', self.mission_edit(after, before))
        self.assertEqual((result['operation_class'], result['decision']), ('LIFECYCLE_WRITE', 'allow'), result)
        self.assertEqual(facts.mission['active_wave'], 'W02')
        self.assertEqual(before['scope'], after['scope'])
        self.assertEqual((self.root / 'planning/lifecycle/process-state.yaml').read_bytes(), process)
        self.assertEqual(enforcement.guard.yaml.safe_load(process)['waves']['W01']['phase'], 'done')
        self.assertEqual((self.root / 'planning/mission/mission-state.yaml').read_bytes().decode(), self.mission_edit(after, before)['old_str'])

    def test_registered_rebind_preserves_current_blockers_and_product_authority(self):
        before = self.registration()
        after = {**before, 'active_wave': 'W02', 'waves_in_scope': ['W01', 'W02']}
        self.assertEqual(self.hook('Edit', self.mission_edit(before, after))['decision'], 'allow')
        self.assertEqual(self.hook('Edit', self.mission_edit(before, {**after, 'mission_id': MISSION + '-other'}))['decision'], 'deny')
        blocked = {**before, 'blockers': [{'type': 'DECISION_REQUIRED', 'description': 'Actual current blocker', 'blast_radius': 'MISSION'}]}
        self.write_yaml('planning/mission/mission-state.yaml', blocked)
        self.assertEqual(self.hook('Edit', self.mission_edit(blocked, {**after, 'blockers': []}))['decision'], 'deny')
        self.write_yaml('planning/mission/mission-state.yaml', after)
        product = {'path': str(self.root / 'javascriptsource/orders/overview.js'),
                   'old_str': 'overview = 1', 'new_str': 'overview = 2'}
        self.assertEqual(self.hook('Edit', product)['decision'], 'deny')
        self.assertEqual(self.hook('Edit', {**product, 'mission_rebind': {'active_wave': 'W01'}})['decision'], 'deny')
        process = enforcement.guard.yaml.safe_load((self.root / 'planning/lifecycle/process-state.yaml').read_text())
        process['waves']['W02']['phase'] = 'implementing'
        self.write_yaml('planning/lifecycle/process-state.yaml', process)
        self.assertEqual(self.hook('Edit', product)['decision'], 'allow')
        self.assertEqual(process['waves']['W01']['phase'], 'done')

    def test_stale_epoch_binding_inverse_preserves_epoch_and_product_barrier(self):
        before = self.registration('not_started', planned=False)
        after = {**before, 'active_wave': 'W02', 'waves_in_scope': ['W01', 'W02']}
        self.write_yaml('planning/mission/mission-state.yaml', after)
        facts = enforcement.guard.load_project_facts(self.root)
        facts.core_provenance['installed_at'] = '2099-01-01T00:00:00Z'
        epoch = json.dumps(facts.context_epoch, sort_keys=True)
        process = (self.root / 'planning/lifecycle/process-state.yaml').read_bytes()
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts):
            inverse = self.hook('Edit', self.mission_edit(after, before))
            self.assertEqual(inverse['decision'], 'allow', inverse)
            self.assertIn('CONTEXT_STALE_AFTER_UPDATE',
                          {f['code'] for f in inverse['verdict']['should_findings']})
            self.assertEqual(facts.mission['active_wave'], 'W02')
            product = {'path': str(self.root / 'javascriptsource/orders/overview.js'),
                       'old_str': 'overview = 1', 'new_str': 'overview = 2'}
            self.assertEqual(self.hook('Edit', product)['decision'], 'deny')
            self.write_yaml('planning/mission/mission-state.yaml', before)
            facts.mission = before
            self.assertEqual(self.hook('Edit', product)['decision'], 'deny')
            self.assertEqual(self.hook('Edit', self.mission_edit(before, after))['decision'], 'deny')
            facts.process_state['waves']['W01']['phase'] = 'implementing'
            denied = self.hook('Edit', product)
            self.assertEqual(denied['decision'], 'deny', denied)
            self.assertIn('CONTEXT_STALE_AFTER_UPDATE', denied['reason'])
            direct = enforcement.guard.delivery_authorization(facts, 'IMPLEMENTATION_WRITE',
                                                               validated_mission_rebind=True)
            self.assertIn('CONTEXT_STALE_AFTER_UPDATE', {f['code'] for f in direct['must_findings']})
        self.assertEqual(json.dumps(facts.context_epoch, sort_keys=True), epoch)
        self.assertEqual((self.root / 'planning/lifecycle/process-state.yaml').read_bytes(), process)

    def test_stale_rebind_does_not_relax_other_candidates_or_integrity(self):
        before = self.registration()
        after = {**before, 'active_wave': 'W02', 'waves_in_scope': ['W01', 'W02']}
        facts = enforcement.guard.load_project_facts(self.root)
        facts.core_provenance['installed_at'] = '2099-01-01T00:00:00Z'
        native = self.mission_edit(before, after)
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts):
            for changed in ({**after, 'scope': 'Expanded product scope'},
                            {**after, 'progress': {'mission': 'complete'}},
                            {**after, 'waves_in_scope': ['W01', 'W02', 'W03']}):
                with self.subTest(candidate=changed):
                    self.assertEqual(self.hook('Edit', self.mission_edit(before, changed))['decision'], 'deny')
            for values in ({**native, 'old_str': 'wrong preimage'},
                           {**native, 'new_str': 'invalid: [yaml'},
                           {**native, 'path': str(self.root.parent / 'foreign/planning/mission/mission-state.yaml')}):
                self.assertEqual(self.hook('Edit', values)['decision'], 'deny')
            for field, value in (('branch', 'foreign'), ('head', '0' * 40),
                                 ('doctor_compatibility', 'BLOCKED'), ('load_issues', ['SOURCE_INVALID:fixture'])):
                saved = getattr(facts, field)
                setattr(facts, field, value)
                with self.subTest(integrity=field):
                    self.assertEqual(self.hook('Edit', native)['decision'], 'deny')
                setattr(facts, field, saved)
            saved_epoch = facts.context_epoch
            facts.context_epoch = {**saved_epoch, 'repository': {**saved_epoch['repository'],
                                   'checkpoint_time': '2026-01-01T00:00:00'}}
            self.assertEqual(self.hook('Edit', native)['decision'], 'deny')
            facts.context_epoch = saved_epoch
            saved_core = facts.core_provenance
            facts.core_provenance = {**saved_core, 'artifact_contract': {'fingerprint': 'foreign'}}
            self.assertEqual(self.hook('Edit', native)['decision'], 'deny')
            facts.core_provenance = saved_core
            self.write('.mxagile/state/runs/framework-update-recovery.json', '{}')
            with mock.patch('framework_update_recovery.require_restarted',
                            side_effect=ValueError('FRAMEWORK_SESSION_RESTART_REQUIRED')):
                denied = self.hook('Edit', native)
                self.assertEqual(denied['decision'], 'deny')
                self.assertIn('FRAMEWORK_SESSION_RESTART_REQUIRED', denied['reason'])

    def test_rebind_keeps_candidate_validation_session_binding_and_normal_closing(self):
        before = self.registration()
        after = {**before, 'active_wave': 'W02', 'waves_in_scope': ['W01', 'W02']}
        native = self.mission_edit(before, after)
        path = Path(native['path'])
        preimage = path.read_bytes()
        invalid = [{**native, 'new_str': 'not: [valid'}, {**native, 'new_str': 'active_wave: W02'},
                   {**native, 'old_str': 'missing preimage'}, {**native, 'file_path': 'foreign.yml'},
                   {**native, 'path': str(self.root.parent / 'foreign/planning/mission/mission-state.yaml')},
                   self.mission_edit(before, {**after, 'active_wave': 'W99'})]
        for values in invalid:
            with self.subTest(candidate=values):
                self.assertEqual(self.hook('Edit', values)['decision'], 'deny')
                self.assertEqual(path.read_bytes(), preimage)
        path.write_bytes(preimage + preimage)
        self.assertEqual(self.hook('Edit', native)['decision'], 'deny')
        path.write_bytes(preimage)
        relative = 'planning/mission/mission-state.yaml'
        journal = {'run_id': 'RUN-fixture', 'writes': {relative: {'host_session_id': 'owner'}}}
        with mock.patch.object(enforcement.doctor_repair, '_json', return_value=journal), \
                mock.patch.object(enforcement.doctor_repair, 'attest_write') as attest:
            with self.assertRaises(enforcement.doctor_repair.RepairError):
                enforcement.observe_canonical_write(self.root, {'hook_event_name': 'PostToolUse',
                    'tool_name': 'Edit', 'tool_input': native, 'session_id': 'foreign', 'tool_use_id': 'call-fixture'})
            attest.assert_not_called()
        closing = {**before, 'progress': {**before['progress'], 'mission': 'complete'}}
        closing.pop('active_wave')
        self.assertEqual(self.hook('Edit', self.mission_edit(before, closing))['decision'], 'allow')


class VisualGateTests(Phase1BFixture):
    def test_full_runtime_coverage_passes_with_non_blocking_should_findings(self):
        handoff = self.visual_handoff()
        verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")], should=["MINOR_SPACING"])
        gate = child_contract.evaluate_visual_gate(self.root, self.contract, verdict)
        self.assertEqual(gate["gate_result"], "PASS", gate)
        self.assertNotIn("wave", gate["allowed_consequence"].lower().split(" ")[0])

    def test_without_runtime_evidence_never_pass(self):
        handoff = self.visual_handoff()
        static = self.verdict(handoff, [self.evidence("default", "static"), self.evidence("modal_open", "static")], mode="static")
        self.assertEqual(child_contract.evaluate_visual_gate(self.root, self.contract, static)["gate_result"], "PARTIAL")
        none = self.verdict(handoff, [])
        self.assertEqual(child_contract.evaluate_visual_gate(self.root, self.contract, none)["gate_result"], "UNAVAILABLE")
        missing_state = self.verdict(handoff, [self.evidence("default")])
        self.assertEqual(child_contract.evaluate_visual_gate(self.root, self.contract, missing_state)["gate_result"], "PARTIAL")

    def test_must_findings_block_and_round_limit_escalates(self):
        handoff = self.visual_handoff()
        evidence = [self.evidence("default"), self.evidence("modal_open")]
        first = child_contract.evaluate_visual_gate(self.root, self.contract, self.verdict(handoff, evidence, must=["GAP_001"]))
        self.assertEqual((first["gate_result"], first["event"]["type"]), ("FAIL", "repair_round_started"))
        second = child_contract.evaluate_visual_gate(self.root, self.contract, self.verdict(handoff, evidence, must=["GAP_001"], round_number=2))
        self.assertEqual(second["gate_result"], "NEEDS_HUMAN")
        self.assertIn("ROUND_LIMIT", second["reasons"])

    def test_child_claim_cannot_raise_and_evidence_must_match(self):
        handoff = self.visual_handoff()
        evidence = [self.evidence("default"), self.evidence("modal_open")]
        lowered = self.verdict(handoff, evidence, claim="partial")
        self.assertEqual(child_contract.evaluate_visual_gate(self.root, self.contract, lowered)["gate_result"], "PARTIAL")
        self.write(evidence[0]["path"], "tampered")
        tampered = child_contract.evaluate_visual_gate(self.root, self.contract, self.verdict(handoff, evidence))
        self.assertEqual(tampered["gate_result"], "FAIL")

    def test_mockup_revision_change_makes_pass_stale_with_reason(self):
        handoff = self.visual_handoff()
        verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")])
        self.write("input-resources/ui-ux/orders/index.html", "<html>orders REV-038</html>\n")
        self.contract["mockup"]["identity"] = "REV-038"
        gate = child_contract.evaluate_visual_gate(self.root, self.contract, verdict)
        self.assertEqual(gate["gate_result"], "STALE")
        self.assertIn({"code": "MOCKUP_REVISION_CHANGED", "input": "mockup_revision:input-resources/ui-ux/orders/index.html",
                       "from": "REV-037", "to": "REV-038"}, gate["stale_reasons"])


class RealityRegressionTests(Phase1BFixture):
    def test_a_concord_html_first_build_without_valid_delivery_context(self):
        self.set_wave("implementing")
        self.write("src/unrelated.py", "x = 1\n")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "context drift without re-sync")
        process_state = (self.root / "planning/lifecycle/process-state.yaml").read_bytes()
        intent = "Baue alle verlinkten Pages HTML-first."
        self.assertEqual(child_contract.route_intent(intent)["capability"], "static_analysis")
        decisions = [
            self.hook("Write", {"file_path": "javascriptsource/orders/overview.js"}),
            self.hook("mcp__mendix-studio-pro__create_page", {"name": "Orders"}),
            self.hook("Agent", {"subagent_type": "mxagile-implementation-agent", "prompt": intent}),
        ]
        self.assertEqual({d["decision"] for d in decisions}, {"deny"})
        self.assertIn("HEAD_STALE", decisions[0]["reason"])
        self.assertEqual(decisions[0]["recovery"], "resync")
        self.assertEqual((self.root / "planning/lifecycle/process-state.yaml").read_bytes(), process_state)
        self.write_yaml("planning/mission/mission-state.yaml", {
            "schema_version": 1, "mission_id": MISSION, "created_at": "2026-11-11", "objective": "x",
            "completion_boundary": "WAVE_IMPLEMENTATION_COMPLETE",
            "criteria": {"lifecycle_derived": {"implementation": {"required": True, "status": "pending"}}},
            "progress": {"mission": "active"}})
        self.resync()
        no_wave = self.hook("Write", {"file_path": "javascriptsource/orders/overview.js"})
        self.assertEqual((no_wave["decision"], no_wave["recovery"]), ("deny", "human_resolution"))
        self.assertIn("MISSION_WAVE_REQUIRED", no_wave["reason"])
        self.assertNotIn("W0", (self.root / "planning/lifecycle/process-state.yaml").read_text(encoding="utf-8").replace("W01", ""))

    def test_b_visual_gap_analysis_routes_to_runtime_verification(self):
        route = child_contract.route_intent("Vollständige Lücken-/Blocker-/Dynamik-Analyse Mockup vs. App.")
        self.assertEqual(route["capability"], "runtime_visual_verification")
        self.assertTrue(route["requires_runtime_evidence"])
        handoff = self.visual_handoff()
        spawn = self.hook("Agent", {"subagent_type": "mxagile-ui-agent", "prompt": "MXAGILE_HANDOFF: .concord/delegation-handoffs/DELEGATION-V1.json"})
        self.assertEqual(spawn["decision"], "allow", spawn.get("reason"))
        self.assertEqual(spawn["event"], {"type": "child_started", "run_id": handoff["run_id"], "operation_class": "CHILD_SPAWN"})
        without_runtime = child_contract.accept_child_result(self.root, handoff, self.verdict(handoff, []), self.contract)
        self.assertEqual((without_runtime["status"], without_runtime["gate"]["gate_result"]), ("PARTIAL", "UNAVAILABLE"))
        full = child_contract.accept_child_result(self.root, handoff, self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")]), self.contract)
        self.assertEqual((full["status"], full["gate"]["gate_result"]), ("ACCEPTED", "PASS"))

    def test_b_spawn_with_tampered_scope_or_lifecycle_write_class_is_denied(self):
        handoff = self.visual_handoff()
        handoff["write_classes"] = ["EVIDENCE_WRITE", "LIFECYCLE_WRITE"]
        self.write(".concord/delegation-handoffs/DELEGATION-V1.json", json.dumps(handoff))
        spawn = self.hook("Agent", {"subagent_type": "mxagile-ui-agent", "prompt": "MXAGILE_HANDOFF: .concord/delegation-handoffs/DELEGATION-V1.json"})
        self.assertEqual(spawn["decision"], "deny")
        self.assertIn("LIFECYCLE_AUTHORITY_DELEGATED", spawn["reason"])

    def test_c_forbidden_child_write_is_rejected_after_termination(self):
        handoff = self.visual_handoff()
        verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")])
        self.write("theme/web/main.scss", "body { color: red; }\n")
        self.write("javascriptsource/orders/overview.js", "export const overview = 2;\n")
        result = child_contract.accept_child_result(self.root, handoff, verdict, self.contract)
        self.assertEqual(result["status"], "REJECTED")
        self.assertIsNone(result["gate"])
        self.assertEqual({item["path"] for item in result["forbidden_changes"]}, {"theme/web/main.scss", "javascriptsource/orders/overview.js"})
        self.assertEqual(result["event"]["type"], "child_rejected")

    def test_c_live_studio_pro_model_scope_is_not_observable_and_never_pass(self):
        handoff = self.visual_handoff(LIVE)
        verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")])
        result = child_contract.accept_child_result(self.root, handoff, verdict, self.contract)
        self.assertEqual((result["status"], result["gate"]["gate_result"]), ("PARTIAL", "PARTIAL"))
        self.assertIn("MODEL_SCOPE_NOT_OBSERVABLE", {finding["code"] for finding in result["findings"]})

    def test_d_context_invalidation_after_authorized_start(self):
        changes = {
            "REQUIREMENT_CHANGED": lambda: self.write("docs/fixture/REQ-001.md", "Filter is optional.\n"),
            "WAVE_STATE_CHANGED": lambda: self.set_wave("verifying"),
            "UPDATE_NOT_READY": lambda: self.write(".mxagile/state/update-transaction.json", json.dumps({"state": "UPDATE_IN_PROGRESS"})),
        }
        for code, change in changes.items():
            with self.subTest(code=code):
                handoff = self.visual_handoff()
                verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")])
                change()
                result = child_contract.accept_child_result(self.root, handoff, verdict, self.contract)
                self.assertEqual(result["status"], "STALE")
                self.assertIn(code, {finding["code"] for finding in result["findings"]})
                self.assertIsNone(result["gate"])
                (self.root / ".mxagile/state/update-transaction.json").unlink(missing_ok=True)
                self.write("docs/fixture/REQ-001.md", "Orders overview shows a filter.\n")
                self.set_wave("ready")


class ResourceOwnershipRealityTests(unittest.TestCase):
    def test_another_run_cannot_stop_a_journalled_resource(self):
        with tempfile.TemporaryDirectory(prefix="mxagile-owned-resource-") as directory:
            root = Path(directory)
            enforcement.record_owned_resource(root, "shell-fixture", "SESSION_OWNED_PROCESS", run_id="RUN-parent")
            with mock.patch.dict(enforcement.os.environ, {"MXAGILE_RUN_ID": "RUN-other"}):
                self.assertEqual(enforcement.classify_resource_ownership(root, {"task_id": "shell-fixture"}), "UNKNOWN")
            with mock.patch.dict(enforcement.os.environ, {"MXAGILE_RUN_ID": "RUN-parent"}):
                self.assertEqual(enforcement.classify_resource_ownership(root, {"task_id": "shell-fixture"}), "UNKNOWN")


class PhasePreflightRealityTests(GuardFixture):
    def test_scoped_proposed_decision_blocks_implementation_but_unrelated_does_not(self):
        self.set_wave("ready", requirements={"assigned": ["REQ-010"]})
        self.write_yaml("requirements/REQ-010.yml", {"ID": "REQ-010", "title": "Year context", "description": "Switch the viewing year.",
                                                     "status": "accepted"})
        self.write_yaml("specs/SPEC-006.yml", {"ID": "SPEC-006", "requirements": ["REQ-010"], "title": "Year context", "description": "Year navigation."})
        self.write_yaml("planning/tasks/TASK-259.yml", {"ID": "TASK-259", "spec": "SPEC-006", "req": ["REQ-010"],
                                                       "wave_id": "W01", "action": "Implement year navigation", "status": "pending"})
        self.write_yaml("planning/decisions/DEC-058.yml", {
            "ID": "DEC-058", "title": "Year context decision", "status": "PROPOSED", "decision_type": "ux_interaction",
            "topic": "Context owner", "decision_text": "Select the owner before implementing.", "owner": "developer",
            "affected_requirements": ["REQ-010"]})
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED})
        self.assertIn("OPEN_WAVE_DECISION_PROPOSED", self.codes(result))
        self.set_wave("implementing")
        result = self.evaluate({"gate_type": "delegation"})
        self.assertIn("OPEN_WAVE_DECISION_PROPOSED", self.codes(result))
        (self.root / "planning/tasks/TASK-259.yml").unlink()
        self.set_wave("ready", requirements={"no_requirements_assigned": True})
        result = self.evaluate({"gate_type": "transition", "target_phase": "implementing", "authorization": AUTHORIZED})
        self.assertNotIn("OPEN_WAVE_DECISION_PROPOSED", self.codes(result))

    def test_checkpoint_git_observability_is_not_reported_as_a_clean_tree(self):
        self.set_wave("implementing")
        import project_compatibility
        read_git = enforcement.guard._git_value
        def unavailable_status(root, *args):
            return None if args == ("status", "--porcelain") else read_git(root, *args)
        before = (self.root / "planning/lifecycle/process-state.yaml").read_bytes()
        with mock.patch.object(enforcement.guard, "_git_value", side_effect=unavailable_status):
            result = project_compatibility.delivery_preflight(self.root)
        self.assertIsNone(result["pre_implementation_checkpoint"]["working_tree_clean"])
        self.assertIn("PRE_IMPLEMENTATION_CHECKPOINT_NOT_OBSERVABLE", result["warning_codes"])
        self.assertTrue(result["pre_implementation_checkpoint"]["recommended_before_major_wave"])
        self.assertEqual((self.root / "planning/lifecycle/process-state.yaml").read_bytes(), before)

    def test_declared_capability_is_not_executable_preflight_evidence(self):
        self.set_wave("implementing")
        self.write(".mxagile/capabilities.yaml", "capabilities:\n- id: playwright\n  available: true\n")
        import project_compatibility
        result = project_compatibility.delivery_preflight(self.root, require_capability="playwright")
        self.assertEqual(result["required_capability"]["state"], "NOT_OBSERVABLE")
        self.assertIn("REQUIRED_CAPABILITY_NOT_OBSERVABLE:playwright", result["blocker_codes"])

    def test_security_gate_pass_needs_its_own_fingerprinted_evidence(self):
        self.set_wave("verifying")
        gates = {name: {"result": "passed"} for name in ("quality_gate", "ui_verification", "acceptance_gate", "security_gate")}
        result = self.evaluate({"gate_type": "transition", "target_phase": "done", "gate_results": gates})
        self.assertIn("SECURITY_GATE_EVIDENCE_MISSING", self.codes(result))
        path = self.write("planning/evidence/security-review.txt", "Security scope independently reviewed.\n")
        gates["security_gate"]["evidence_references"] = [{"path": "planning/evidence/security-review.txt",
                                                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}]
        result = self.evaluate({"gate_type": "transition", "target_phase": "done", "gate_results": gates})
        self.assertNotIn("SECURITY_GATE_EVIDENCE_MISSING", self.codes(result))

    def test_pending_wave_security_gate_cannot_be_omitted_from_done_request(self):
        self.set_wave("verifying")
        path = self.root / "planning/lifecycle/process-state.yaml"
        import yaml
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        doc["waves"]["W01"]["gates"]["security_gate"] = {"result": "not_recorded"}
        self.write_yaml("planning/lifecycle/process-state.yaml", doc)
        result = self.evaluate({"gate_type": "transition", "target_phase": "done", "gate_results": {
            name: {"result": "passed"} for name in ("quality_gate", "ui_verification", "acceptance_gate")}})
        self.assertIn("SECURITY_GATE_NOT_PASSED", self.codes(result))


class CanonicalWriteRealityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mxagile-candidate-")
        self.root = Path(self.temporary.name)
        sys.path.insert(0, str(GUARD_DIR.parents[1] / "scripts"))
        import project_compatibility
        self.compat = project_compatibility
        self.relative = "planning/decisions/DEC-058.yml"
        self.valid = json.dumps({"ID": "DEC-058", "title": "Year navigation decision",
                                 "status": "PROPOSED", "decision_type": "ux_interaction",
                                 "topic": "Year context", "decision_text": "Switch the viewing year only.",
                                 "owner": "developer"}).encode()
        self.target = self.root / self.relative
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(self.valid)

    def tearDown(self):
        self.temporary.cleanup()

    def test_invalid_screen_and_duplicate_keys_are_rejected_without_mutation(self):
        invalid = json.loads(self.valid)
        invalid["affected_screens"] = ["SCR-CENTER-YEAR"]
        for raw in (json.dumps(invalid).encode(), b"ID: DEC-058\nID: DEC-059\n"):
            with self.subTest(raw=raw):
                result = self.compat.prevalidate_canonical_write(self.root, self.relative, raw)
                self.assertFalse(result["valid"])
                self.assertEqual(self.target.read_bytes(), self.valid)
        self.assertTrue(self.compat.prevalidate_canonical_write(self.root, self.relative, self.valid)["valid"])

    def test_edit_is_projected_and_ambiguous_replacements_fail_closed(self):
        path, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
            "file_path": self.relative, "old_string": "PROPOSED", "new_string": "NOT_A_STATUS"})
        self.assertIsNone(error)
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, path, candidate)["valid"])
        self.target.write_text("owner: developer\ntopic: developer\n", encoding="utf-8")
        _, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
            "file_path": self.relative, "old_string": "developer", "new_string": "human"})
        self.assertIsNone(candidate)
        self.assertEqual(error, "CANDIDATE_MUTATION_UNAPPLICABLE")

    def test_multiline_edit_matches_host_line_endings_without_mutating_target(self):
        cases = (
            (b"before\r\nalpha\r\nbeta\r\nafter\r\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"before\r\nalpha-new\r\nbeta-new\r\ngamma-new\r\nafter\r\n"),
            (b"before\nalpha\nbeta\nafter\n", "alpha\r\nbeta", "alpha-new\r\nbeta-new\r\ngamma-new",
             b"before\nalpha-new\nbeta-new\ngamma-new\nafter\n"),
            (b"before\nalpha\nbeta\nafter\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"before\nalpha-new\nbeta-new\ngamma-new\nafter\n"),
            (b"before\r\nalpha\nbeta\r\nafter\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"before\r\nalpha-new\nbeta-new\ngamma-new\r\nafter\n"),
            (b"before\nalpha\r\nbeta\r\nafter\r\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"before\nalpha-new\r\nbeta-new\r\ngamma-new\r\nafter\r\n"),
            (b"one\r\ntwo\r\nthree\r\nalpha\nbeta\r\nafter\r\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"one\r\ntwo\r\nthree\r\nalpha-new\r\nbeta-new\r\ngamma-new\r\nafter\r\n"),
            (b"one\ntwo\nthree\nalpha\r\nbeta\nafter\n", "alpha\nbeta", "alpha-new\nbeta-new\ngamma-new",
             b"one\ntwo\nthree\nalpha-new\nbeta-new\ngamma-new\nafter\n"),
            (b"before\r\nalpha\r\nbeta\ngamma\r\nafter\n", "alpha\nbeta\ngamma", "alpha-new\nbeta-new\ngamma-new",
             b"before\r\nalpha-new\r\nbeta-new\r\ngamma-new\r\nafter\n"),
        )
        for before, old, new, expected in cases:
            with self.subTest(before=before, old=old):
                self.target.write_bytes(before)
                path, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
                    "file_path": self.relative, "old_string": old, "new_string": new})
                self.assertEqual(path, self.relative)
                self.assertIsNone(error)
                self.assertEqual(candidate, expected)
                self.assertEqual(self.target.read_bytes(), before)

    def test_multiline_edit_preserves_bom_and_literal_replacement_characters(self):
        before = b"\xef\xbb\xbfbefore\r\nalpha\r\nbeta\r\nafter\r\n"
        self.target.write_bytes(before)
        _, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
            "file_path": self.relative, "old_string": "alpha\r\nbeta", "new_string": "path: C:\\new\\1\nvalue: $literal"})
        self.assertIsNone(error)
        self.assertEqual(candidate, b"\xef\xbb\xbfbefore\r\npath: C:\\new\\1\r\nvalue: $literal\r\nafter\r\n")
        self.assertEqual(self.target.read_bytes(), before)

    def test_multiline_ambiguity_including_eol_aliases_still_fails_closed(self):
        for before in (b"alpha\r\nbeta\r\nalpha\r\nbeta\r\n", b"alpha\r\nbeta\r\nalpha\nbeta\n"):
            with self.subTest(before=before):
                self.target.write_bytes(before)
                _, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
                    "file_path": self.relative, "old_string": "alpha\nbeta", "new_string": "replacement"})
                self.assertIsNone(candidate)
                self.assertEqual(error, "CANDIDATE_MUTATION_UNAPPLICABLE")
                self.assertEqual(self.target.read_bytes(), before)

    def test_explicit_replace_all_and_sequential_multiedit_preserve_crlf(self):
        self.target.write_bytes(b"alpha\r\nbeta\r\nalpha\r\nbeta\r\n")
        _, candidate, error = self.compat.project_candidate_bytes(self.root, "MultiEdit", {
            "file_path": self.relative, "edits": [
                {"old_string": "alpha\nbeta", "new_string": "first\nsecond", "replace_all": True},
                {"old_string": "second\nfirst", "new_string": "middle\nnext"}]})
        self.assertIsNone(error)
        self.assertEqual(candidate, b"first\r\nmiddle\r\nnext\r\nsecond\r\n")

    def test_lone_cr_is_not_treated_as_lf_by_multiline_matching(self):
        self.target.write_bytes(b"before\ralpha\rbeta\rafter\r")
        _, candidate, error = self.compat.project_candidate_bytes(self.root, "Edit", {
            "file_path": self.relative, "old_string": "alpha\nbeta", "new_string": "replacement"})
        self.assertIsNone(candidate)
        self.assertEqual(error, "CANDIDATE_MUTATION_UNAPPLICABLE")

    def test_configuration_and_checklist_fields_are_validated(self):
        candidates = {
            ".mxagile/config.yaml": b"agent_delegation:\n  enabled: 'false'\n",
            "planning/checklists/W18a-implementation-checklist.yaml":
                b"wave: W18a\ntasks:\n- id: TASK-259\n  status: finished\n",
        }
        for path, raw in candidates.items():
            with self.subTest(path=path):
                self.assertFalse(self.compat.prevalidate_canonical_write(self.root, path, raw)["valid"])

    def test_malformed_task_does_not_crash_read_only_prerequisite_inspection(self):
        task = self.root / 'planning/tasks/TASK-259.yml'
        task.parent.mkdir(parents=True)
        task.write_text('ID: TASK-259\nspec: SPEC-006\naction: Inspect\nwave_id: W18a\nreq: null\n', encoding='utf-8')
        result = self.compat.wave_delivery_prerequisites(self.root, 'W18a')
        self.assertEqual(result['requirement_ids'], [])

    @unittest.skipUnless(sys.platform == "win32", "Case aliases apply to the Windows filesystem")
    def test_case_aliased_canonical_target_cannot_bypass_prevalidation(self):
        relative = "PLANNING/DECISIONS/DEC-058.yml"
        projected = self.compat.project_candidate_bytes(self.root, "Write", {
            "file_path": str(self.root / relative), "content": "invalid"})
        self.assertIsNotNone(projected)
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, relative, b"invalid")["valid"])
        self.assertEqual(self.target.read_bytes(), self.valid)

    def test_opaque_shell_mutation_of_a_canonical_target_is_not_authorized(self):
        facts = enforcement.guard.ProjectFacts(root=self.root)
        with mock.patch.object(enforcement.guard, 'load_project_facts', return_value=facts), \
                mock.patch.object(enforcement.guard, 'delivery_authorization', return_value={'verdict': 'pass'}), \
                mock.patch.object(enforcement, '_persist_event'):
            for command in ('echo invalid > planning/decisions/DEC-058.yml',
                            'python -c "open(\'planning/decisions/DEC-058.yml\',\'w\').write(\'invalid\')" pytest planning/decisions/DEC-058.yml'):
                with self.subTest(command=command):
                    result = enforcement.decide(self.root, {'tool_name': 'Bash', 'tool_input': {'command': command}})
                    self.assertEqual(result['decision'], 'deny')
                    self.assertIn('CANONICAL_WRITE_NOT_PROJECTABLE', result['reason'])
        self.assertEqual(self.target.read_bytes(), self.valid)

    def test_task_parent_spec_must_exist_and_validate_before_write(self):
        req = self.root / "requirements/REQ-001.yml"
        req.parent.mkdir(parents=True)
        req.write_text(json.dumps({"ID": "REQ-001", "title": "Context", "description": "Viewing context.", "status": "accepted"}))
        relative = "planning/tasks/TASK-999.yml"
        candidate = json.dumps({"ID": "TASK-999", "spec": "SPEC-999", "req": ["REQ-001"], "wave_id": "W01",
                                "action": "Implement context", "status": "pending"}).encode()
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, relative, candidate)["valid"])
        spec = self.root / "specs/SPEC-999.yml"
        spec.parent.mkdir(parents=True)
        spec.write_text(json.dumps({"ID": "SPEC-999", "title": "Context", "description": "Viewing context.", "requirements": ["REQ-001"]}))
        self.assertTrue(self.compat.prevalidate_canonical_write(self.root, relative, candidate)["valid"])
        spec.write_text(spec.read_text().replace('"SPEC-999"', '"SPEC-998"'))
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, relative, candidate)["valid"])
        self.assertEqual(self.target.read_bytes(), self.valid)
        self.assertIsNone(self.compat.last_canonical_write_journal(self.root))

    def test_verification_plan_parent_and_proof_point_must_resolve(self):
        relative = "planning/verification-plans/VPL-001.yaml"
        candidate = {"schema_version": 1, "ID": "VPL-001", "test_contract_id": "TC-001", "wave_id": "W01", "status": "draft",
                     "layer_assignments": [{"proof_point_id": "PP-001", "layer_decisions": [{"layer": "MODEL", "included": True, "rationale": "Inspect context."}]}]}
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, relative, json.dumps(candidate).encode())["valid"])
        req = self.root / "requirements/REQ-001.yml"
        req.parent.mkdir(parents=True)
        req.write_text(json.dumps({"ID": "REQ-001", "title": "Context", "description": "Viewing context.", "status": "accepted"}))
        parent = self.root / "planning/test-contracts/TC-001.yaml"
        parent.parent.mkdir(parents=True)
        parent.write_text(json.dumps({"schema_version": 1, "ID": "TC-001", "title": "Context", "status": "active", "requirement_ids": ["REQ-001"],
                                      "proof_points": [{"id": "PP-001", "claim": "Context matches.", "role": "User", "data_state": "any", "required_layers": ["MODEL"]}]}))
        self.assertTrue(self.compat.prevalidate_canonical_write(self.root, relative, json.dumps(candidate).encode())["valid"])
        candidate["layer_assignments"][0]["proof_point_id"] = "PP-002"
        self.assertFalse(self.compat.prevalidate_canonical_write(self.root, relative, json.dumps(candidate).encode())["valid"])

    def test_missing_reference_is_rejected_even_when_inventory_is_empty(self):
        candidate = json.loads(self.valid)
        candidate["affected_screens"] = ["PAGE-NOT-PRESENT"]
        result = self.compat.prevalidate_canonical_write(self.root, self.relative, json.dumps(candidate).encode())
        self.assertFalse(result["valid"])

    def test_legacy_authorized_fingerprint_is_inspection_only_and_detects_later_changes(self):
        invalid = b"ID: DEC-058\nstatus: INVALID\n"
        self.compat.record_last_canonical_write(self.root, self.relative, "LIFECYCLE_WRITE", "RUN-fixture",
                                              self.compat.digest(invalid))
        self.target.write_bytes(invalid)
        report = {"compatibility": "BLOCKED", "source_fingerprint": "fixture",
                  "diagnostics": [{"blocking": True, "source_path": self.relative, "diagnostic_id": "DX-fixture"}]}
        import build_project_status
        with mock.patch.object(build_project_status, "build_status", return_value={"compatibility": report}):
            plan = self.compat.last_canonical_write_repair_plan(self.root)
            self.target.write_bytes(invalid + b"later: edit\n")
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.last_canonical_write_repair_plan(self.root)
        self.target.write_bytes(invalid)
        with mock.patch.dict(self.compat.os.environ, {"MXAGILE_RUN_ID": "RUN-fixture"}):
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.apply_last_canonical_write_repair(self.root, plan_hash=plan["plan_hash"], run_id="RUN-fixture")
        self.assertEqual(self.target.read_bytes(), invalid, 'Legacy fingerprint-only snapshots remain inspection-only')

    def test_bounded_candidate_repair_preserves_protected_before_values(self):
        invalid = b"ID: DEC-058\nstatus: INVALID\n"
        self.compat.record_last_canonical_write(self.root, self.relative, "LIFECYCLE_WRITE", "RUN-parent", self.compat.digest(invalid))
        self.target.write_bytes(invalid)
        report = {"compatibility": "BLOCKED", "source_fingerprint": "fixture",
                  "diagnostics": [{"blocking": True, "source_path": self.relative, "diagnostic_id": "DX-fixture"}]}
        candidate = json.loads(self.valid)
        candidate["status"] = "CONFIRMED"
        self.assertTrue(self.compat.prevalidate_canonical_write(self.root, self.relative, json.dumps(candidate).encode())["valid"])
        import build_project_status
        with mock.patch.object(build_project_status, "build_status", return_value={"compatibility": report}):
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.last_canonical_write_repair_plan(self.root, candidate_bytes=json.dumps(candidate).encode())
            candidate["status"] = "PROPOSED"
            candidate["title"] = "Corrected structural description"
            self.assertEqual(self.compat.last_canonical_write_repair_plan(self.root, candidate_bytes=json.dumps(candidate).encode())["action"], "replace")
            journal = self.compat.last_canonical_write_journal(self.root)
            journal["before_content_b64"] = None
            (self.root / self.compat.LAST_CANONICAL_WRITE).write_text(json.dumps(journal))
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.last_canonical_write_repair_plan(self.root, candidate_bytes=json.dumps(candidate).encode())
            self.assertEqual(self.compat.last_canonical_write_repair_plan(self.root, candidate_bytes=self.valid)["action"], "replace")
        self.assertEqual(self.target.read_bytes(), invalid)

    def test_bounded_repair_writer_and_hook_reject_another_run(self):
        invalid = b"ID: DEC-058\nstatus: INVALID\n"
        self.compat.record_last_canonical_write(self.root, self.relative, "LIFECYCLE_WRITE", "RUN-parent", self.compat.digest(invalid))
        self.target.write_bytes(invalid)
        plan = {"plan_hash": "approved", "journal_run_id": "RUN-parent", "target_path": self.relative,
                "current_invalid_fingerprint": self.compat.digest(invalid), "action": "rollback"}
        import build_project_status
        with self.subTest(boundary="writer"), mock.patch.object(self.compat, "last_canonical_write_repair_plan", return_value=plan), \
                mock.patch.object(self.compat, "atomic_replace") as replace, \
                mock.patch.object(build_project_status, "build_status", return_value={"compatibility": {"compatibility": "COMPATIBLE", "diagnostics": []}}), \
                mock.patch.object(self.compat, "_auxiliary_runtime", return_value=(None, mock.Mock())), \
                mock.patch.dict(self.compat.os.environ, {"MXAGILE_RUN_ID": "RUN-other"}):
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.apply_last_canonical_write_repair(self.root, plan_hash="approved", run_id="RUN-other")
            replace.assert_not_called()
        tools = self.root / ".mxagile/tools"
        tools.mkdir(parents=True, exist_ok=True)
        script = tools / "project_compatibility.py"
        writer = tools / "Write-MxAgileEpochCheckpoint.ps1"
        script.write_bytes(b"fixture")
        writer.write_bytes(b"fixture")
        facts = enforcement.guard.ProjectFacts(root=self.root, core_provenance={
            "artifact_contract": "fixture", "recovery_tools": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (script, writer)}})
        command = f'python "{script}" repair-last-write --apply --project-root "{self.root}" --format json --plan-hash approved --run-id RUN-other'
        with mock.patch.object(self.compat, "last_canonical_write_repair_plan", return_value=plan), \
                mock.patch.object(self.compat, "contract_snapshot", return_value="fixture"), \
                mock.patch.dict(enforcement.os.environ, {"MXAGILE_RUN_ID": "RUN-other"}):
            self.assertIsNone(enforcement._controlled_recovery(facts, {"tool_name": "Bash", "tool_input": {"command": command}}))
        self.assertEqual(self.target.read_bytes(), invalid)

    def test_bounded_repair_requires_the_actual_authorized_result(self):
        invalid = b"ID: DEC-058\nstatus: INVALID\n"
        self.compat.record_last_canonical_write(self.root, self.relative, "LIFECYCLE_WRITE", "RUN-fixture")
        self.target.write_bytes(invalid)
        report = {"compatibility": "BLOCKED", "source_fingerprint": "fixture",
                  "diagnostics": [{"blocking": True, "source_path": self.relative, "diagnostic_id": "DX-fixture"}]}
        import build_project_status
        with mock.patch.object(build_project_status, "build_status", return_value={"compatibility": report}):
            with self.assertRaises(self.compat.ResolutionFailure):
                self.compat.last_canonical_write_repair_plan(self.root)


if __name__ == "__main__":
    unittest.main()
