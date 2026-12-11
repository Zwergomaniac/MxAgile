"""Phase 1D: Doctor control-plane health, observed host tool names, publication gate, child acceptance states."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_control_plane_phase1b import CLOSED, Phase1BFixture, child_contract, enforcement
from test_control_plane_phase1c import AcceptanceFixture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import project_compatibility  # noqa: E402

REGISTER = ROOT / "scripts" / "Register-MxAgileControlPlaneHook.ps1"
# Tool list returned by a live Studio Pro 11.16 MCP endpoint (tools/list, read-only probe).
STUDIO_PRO_READ_TOOLS = ("glob", "list_modules", "ped_check_errors", "ped_find_document", "ped_get_schema",
                         "ped_list_folder", "ped_read_document", "pg_read_page", "query_handlers", "read_file")
STUDIO_PRO_WRITE_TOOLS = ("compile_java", "execute_handler", "ped_create_document", "ped_create_module",
                          "ped_delete_document", "ped_update_document", "pg_patch_page", "write_file")


class DoctorControlPlaneHealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mxagile-cp-doctor-")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def install(self) -> None:
        target = self.root / ".mxagile/tools/control-plane"
        target.mkdir(parents=True)
        for name in ("guard.py", "enforcement.py", "doctor_repair.py", "child_contract.py", "control-plane-verdict.schema.json"):
            shutil.copy2(ROOT / "experiments/control-plane" / name, target / name)
        for name in ("run_events.py", "run-event.schema.json"):
            shutil.copy2(ROOT / "scripts" / name, target / name)
        (self.root / ".mxagile/schemas").mkdir(parents=True)
        shutil.copy2(ROOT / ".mxagile/schemas/delegation-handoff.schema.json", self.root / ".mxagile/schemas")
        subprocess.run(["pwsh", "-NoProfile", "-File", str(REGISTER), "-SettingsPath", str(self.root / ".claude/settings.json")],
                       capture_output=True, check=True)

    def test_project_without_control_plane_is_not_installed_and_never_live_verified(self):
        health = project_compatibility.control_plane_health(self.root)
        self.assertEqual(health["installation_health"], "NOT_INSTALLED")
        self.assertEqual(health["claude_registration"]["state"], "HOST_REGISTRATION_MISSING")
        self.assertEqual(health["live_host_verification"]["claude_code"], "NOT_VERIFIED")

    def test_installed_and_registered_is_healthy_but_still_not_live_verified(self):
        self.install()
        (self.root / ".mcp.json").write_text('{"mcpServers":{"concord-v2-mcp":{}}}', encoding="utf-8")
        health = project_compatibility.control_plane_health(self.root)
        self.assertEqual((health["installation_health"], health["potentially_active"]), ("HEALTHY", True))
        registration = health["claude_registration"]
        self.assertTrue(registration["fail_closed"] and registration["matcher_complete"] and registration["command_target_present"])
        self.assertEqual(health["live_host_verification"],
                         {"claude_code": "NOT_VERIFIED", "concord": "NOT_VERIFIED", "vscode_copilot": "HOST_UNSUPPORTED",
                          "reason": "LIVE_VERIFICATION_NOT_PERFORMED"})

    def test_missing_adapter_and_unknown_ownership_are_classified_not_generic(self):
        self.install()
        (self.root / ".mxagile/tools/control-plane/enforcement.py").unlink()
        health = project_compatibility.control_plane_health(self.root)
        self.assertEqual(health["installation_health"], "DEGRADED")
        self.assertIn("ADAPTER_FILE_MISSING", {item["code"] for item in health["findings"]})
        self.assertFalse(health["claude_registration"]["command_target_present"])
        (self.root / ".claude/settings.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(project_compatibility.control_plane_health(self.root)["claude_registration"]["state"], "CONFIG_UNKNOWN_OWNERSHIP")

    def test_foreign_hooks_are_counted(self):
        self.install()
        settings_path = self.root / ".claude/settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        settings["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "audit"}]})
        settings_path.write_text(json.dumps(settings), encoding="utf-8")
        self.assertEqual(project_compatibility.control_plane_health(self.root)["claude_registration"]["foreign_pre_tool_groups"], 1)


def registered_commands(root):
    subprocess.run(["pwsh", "-NoProfile", "-File", str(REGISTER), "-SettingsPath",
                    str(root / ".claude/settings.json")], capture_output=True, check=True)
    settings = json.loads((root / ".claude/settings.json").read_bytes())
    return {event: groups[0]["hooks"][0]["command"] for event, groups in settings["hooks"].items()}


def windows_hook(command, raw, cwd):
    env = os.environ.copy()
    env.pop("CLAUDE_PROJECT_DIR", None)
    return subprocess.run(["pwsh", "-NoProfile", "-Command", command + "; exit $LASTEXITCODE"],
                          input=raw, cwd=cwd, env=env, capture_output=True, timeout=60)


class WindowsLauncherTests(unittest.TestCase):
    setUp = DoctorControlPlaneHealthTests.setUp
    tearDown = DoctorControlPlaneHealthTests.tearDown
    install = DoctorControlPlaneHealthTests.install

    def test_windows_launcher_binds_root_and_preserves_transport(self):
        self.root = self.root / "project with spaces ' $ literal"
        self.root.mkdir()
        commands = registered_commands(self.root)
        guard = self.root / ".mxagile/tools/control-plane/enforcement.py"
        helper = self.root / ".mxagile/tools/framework_update_recovery.py"
        script = ("import base64,json,os,sys\n"
                  "raw=sys.stdin.buffer.read()\n"
                  "print(json.dumps({'raw':base64.b64encode(raw).decode(),"
                  "'root':os.environ.get('CLAUDE_PROJECT_DIR'),'args':sys.argv[1:],'isolated':sys.flags.isolated}))\n"
                  "print('fixture-stderr',file=sys.stderr)\n")
        for path in (guard, helper):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(script, encoding="utf-8")
        nested = self.root / "nested cwd"
        nested.mkdir()
        for module in ("base64", "subprocess"):
            (nested / f"{module}.py").write_text(
                f"raise RuntimeError('fixture CWD {module} shadow imported')\n", encoding="utf-8")
        registration = subprocess.run(["pwsh", "-NoProfile", "-File", str(REGISTER), "-SettingsPath",
                                       str(self.root / ".claude/settings.json")], cwd=nested, capture_output=True)
        with self.subTest(stage="registrar generator excludes CWD shadows"):
            self.assertEqual(registration.returncode, 0, registration.stderr.decode())
        for payload in ({"session_id": "fixture", "cwd": str(nested), "tool_name": "Bash",
                         "tool_input": {"command": "git status"}},
                        {"sessionId": "fixture", "cwd": str(self.root), "toolCalls":
                         [{"id": "fixture-call", "name": "powershell", "args": {"command": "Get-Location"}}]}):
            raw = (json.dumps(payload, ensure_ascii=False) + "\r\n").encode()
            for event, args in (("PreToolUse", []), ("PostToolUse", ["--post-tool-use"]),
                                ("SessionStart", ["session-start", "--project-root", str(self.root)])):
                with self.subTest(event=event, envelope=list(payload)[0]):
                    result = windows_hook(commands[event], raw, nested)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    observed = json.loads(result.stdout)
                    self.assertEqual(observed, {"raw": base64.b64encode(raw).decode(),
                                               "root": str(self.root), "args": args, "isolated": 0})
                    self.assertEqual(result.stderr, b"fixture-stderr\r\n" if os.name == "nt" else b"fixture-stderr\n")

    def test_bash_launcher_preserves_native_transport_and_exit(self):
        git = shutil.which("git")
        candidates = [parent / "bin/bash.exe" for parent in Path(git).parents] if git else []
        bash = next((str(path) for path in candidates if path.is_file()), shutil.which("bash"))
        if not bash:
            self.skipTest("Existing Bash unavailable; compatibility not verified")
        commands = registered_commands(self.root)
        guard = self.root / ".mxagile/tools/control-plane/enforcement.py"
        guard.parent.mkdir(parents=True)
        guard.write_text("import os,sys\nsys.stdout.buffer.write(sys.stdin.buffer.read())\n"
                         "sys.stderr.buffer.write(os.environ['CLAUDE_PROJECT_DIR'].encode())\nsys.exit(7)\n", encoding="utf-8")
        raw = b'{"literal":"$ and spaces"}\r\n'
        env = os.environ.copy()
        env.pop("CLAUDE_PROJECT_DIR", None)
        result = subprocess.run([bash, "--noprofile", "--norc", "-c", commands["PreToolUse"]],
                                input=raw, cwd=self.root, env=env, capture_output=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (7, raw, str(self.root).encode()))

    def test_windows_launcher_failure_and_corrupt_health_are_not_allowed(self):
        self.install()
        commands = registered_commands(self.root)
        guard = self.root / ".mxagile/tools/control-plane/enforcement.py"
        guard.write_text("import sys\nsys.stdout.buffer.write(b'raw-out')\nsys.stderr.buffer.write(b'raw-error')\nsys.exit(7)\n", encoding="utf-8")
        result = windows_hook(commands["PreToolUse"], b"raw-input", self.root)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (7, b"raw-out", b"raw-error"))
        guard.unlink()
        # A missing guard must never lock the host out: the launcher reports the
        # inactive control plane and lets the call through (deadlock regression F1).
        result = windows_hook(commands["PreToolUse"], b"{}", self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("MxAgile control plane inactive", json.loads(result.stdout)["systemMessage"])
        self.assertNotIn(b"not recognized", result.stderr)
        settings_path = self.root / ".claude/settings.json"
        original = json.loads(settings_path.read_bytes())
        for command in (commands["PreToolUse"] + " || exit 2", commands["PreToolUse"].replace("-I ", "", 1),
                        commands["PreToolUse"].replace("control-plane/enforcement.py", "control-plane/foreign.py")):
            with self.subTest(command=command):
                settings = json.loads(json.dumps(original))
                settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = command
                settings_path.write_text(json.dumps(settings), encoding="utf-8")
                health = project_compatibility.control_plane_health(self.root)
                self.assertFalse(health["claude_registration"]["fail_closed"])
        settings_path.write_text(json.dumps(original), encoding="utf-8")
        foreign_root = self.root / "different project"
        foreign_root.mkdir()
        (foreign_root / ".claude").mkdir()
        shutil.copy2(settings_path, foreign_root / ".claude/settings.json")
        # The registration is project-independent: a moved or cloned project keeps a valid registration.
        self.assertTrue(project_compatibility.control_plane_health(foreign_root)["claude_registration"]["fail_closed"])
        regenerated = registered_commands(foreign_root)
        self.assertEqual(regenerated["PreToolUse"], commands["PreToolUse"])


class NativeRegisteredGuardTests(Phase1BFixture):
    def test_windows_utf8_pipe_preserves_nonascii_native_edit_preimage(self):
        path = self.root / '.mxagile/tools/control-plane/enforcement.py'
        path.parent.mkdir(parents=True)
        path.write_text('import sys\nsys.path.insert(0,' + repr(str(ROOT / 'experiments/control-plane')) + ')\n'
                        'import enforcement\nprint("fixture-stdin-encoding:"+sys.stdin.encoding,file=sys.stderr)\n'
                        'sys.exit(enforcement.main())\n', encoding='utf-8')
        commands = registered_commands(self.root)
        mission = self.root / 'planning/mission/mission-state.yaml'
        document = enforcement.guard.yaml.safe_load(mission.read_bytes())
        document['scope'] = 'Änderungen — gelöscht; Grüße für die Planung. MODEL/PRODUCTDATA HOLD.'
        before = enforcement.guard.yaml.safe_dump(document, allow_unicode=True, sort_keys=False).encode('utf-8')
        mission.write_bytes(before)
        values = {'path': str(mission), 'old_str': before.decode('utf-8'),
                  'new_str': before.decode('utf-8').replace('Grüße', 'Weitere Grüße')}
        payload = {'cwd': str(self.root), 'tool_name': 'Edit', 'tool_input': values}
        expected = enforcement.hook_output(enforcement.decide(self.root, payload))
        self.assertEqual(expected['hookSpecificOutput']['permissionDecision'], 'allow', expected)
        raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        env = os.environ.copy()
        env.pop('CLAUDE_PROJECT_DIR', None)
        env['PYTHONUTF8'] = '0'
        env['PYTHONIOENCODING'] = 'cp1252'
        pipe = ('$OutputEncoding=[System.Text.UTF8Encoding]::new($false);'
                '[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false);'
                '$raw=[Console]::In.ReadToEnd();$raw | ' + commands['PreToolUse'] + ';exit $LASTEXITCODE')
        result = subprocess.run(['pwsh', '-NoProfile', '-Command', pipe], input=raw,
                                cwd=self.root, env=env, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertIn(b'fixture-stdin-encoding:cp1252', result.stderr)
        self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(mission.read_bytes(), before)
        malformed = windows_hook(commands['PreToolUse'], b'{"tool_name":"Edit","bad":"\xff"}', self.root)
        self.assertEqual(malformed.returncode, 0)
        self.assertEqual(json.loads(malformed.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_windows_launcher_keeps_actual_guard_denial_and_native_input_unchanged(self):
        path = self.root / ".mxagile/tools/control-plane/enforcement.py"
        path.parent.mkdir(parents=True)
        path.write_text("import sys\nsys.path.insert(0," + repr(str(ROOT / "experiments/control-plane")) + ")\n"
                        "import enforcement\nsys.exit(enforcement.main())\n", encoding="utf-8")
        commands = registered_commands(self.root)
        for payload in ({"cwd": str(self.root), "tool_name": "Write", "tool_input":
                         {"file_path": str(self.root / "javascriptsource/orders/overview.js")}},
                        {"sessionId": "fixture", "cwd": str(self.root), "toolCalls":
                         [{"id": "fixture-call", "name": "powershell", "args": {"command": "Get-Location"}}]}):
            with self.subTest(envelope=list(payload)[1]):
                expected = enforcement.hook_output(enforcement.decide(self.root, payload))
                result = windows_hook(commands["PreToolUse"], json.dumps(payload).encode(), self.root)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertEqual(json.loads(result.stdout), expected)
                self.assertEqual(expected["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertNotIn("GUARD_UNAVAILABLE", expected["hookSpecificOutput"]["permissionDecisionReason"])

    def test_registered_session_start_uses_actual_helper_read_only_without_translating_payload(self):
        from framework_update_recovery import session_start
        path = self.root / ".mxagile/tools/framework_update_recovery.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("import sys\nsys.path.insert(0," + repr(str(ROOT / "scripts")) + ")\n"
                        "import framework_update_recovery\nsys.exit(framework_update_recovery.main())\n", encoding="utf-8")
        commands = registered_commands(self.root)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for payload in ({"hook_event_name": "SessionStart", "cwd": str(self.root)},
                        {"sessionId": "fixture", "cwd": str(self.root), "toolCalls": []}):
            with self.subTest(envelope=list(payload)[0]):
                expected = session_start(self.root, payload)
                result = windows_hook(commands["SessionStart"], json.dumps(payload).encode(), self.root)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                self.assertEqual(json.loads(result.stdout), expected)
                self.assertIn('"delivery_authorized": false', expected["hookSpecificOutput"]["additionalContext"])
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(after, before)


class ObservedHostToolTests(Phase1BFixture):
    def test_observed_studio_pro_tools_are_classified_without_false_reads(self):
        for server in ("mendix-studio-pro", "concord-v2-mcp"):
            for tool in STUDIO_PRO_READ_TOOLS:
                with self.subTest(tool=tool, server=server):
                    self.assertEqual(self.hook(f"mcp__{server}__{tool}", {})["operation_class"], "READ")
            for tool in STUDIO_PRO_WRITE_TOOLS:
                with self.subTest(tool=tool, server=server):
                    self.assertEqual(self.hook(f"mcp__{server}__{tool}", {})["decision"], "deny")


class PublicationGateTests(Phase1BFixture):
    def test_push_is_never_authorized_by_an_implementing_wave(self):
        self.set_wave("implementing")
        self.assertEqual(self.hook("Write", {"file_path": "javascriptsource/orders/overview.js"})["decision"], "allow")
        from execution_identity import ExecutionIdentity
        evidence = enforcement.HostBoundaryEvidence(attest_execution_identity=lambda request:
            ExecutionIdentity(request, 'MAIN', 'HOST-publication-fixture', 'EXEC-main'))
        for command in ("git push", "git push --force origin main", "git status && git push"):
            with self.subTest(command=command):
                unknown = self.hook("Bash", {"command": command})
                self.assertEqual(unknown['decision'], 'deny')
                self.assertEqual(unknown['reason'], 'EXECUTION_IDENTITY_NOT_ATTESTED')
                result = enforcement.decide(self.root, {'tool_name': 'Bash', 'tool_input': {'command': command},
                    'session_id': 'SESSION-publication', 'tool_use_id': 'TOOL-publication'}, evidence=evidence)
                self.assertEqual((result["operation_class"], result["decision"]), ("PUBLICATION", "ask"))
                self.assertEqual(enforcement.hook_output(result)["hookSpecificOutput"]["permissionDecision"], "ask")
        merge = self.hook("Bash", {"command": "git merge feature"})
        self.assertEqual(merge["decision"], "deny")
        self.assertIn('BOUND_HEAD_TRANSITION_REQUIRED', merge['reason'])
        events = enforcement.run_events.read_events(self.root)["events"]
        event_types = [event["event_type"] for event in events]
        self.assertIn("delivery_authorized", event_types)
        self.assertEqual(event_types.count("publication_requested"), 3)
        publications = [event for event in events if event['event_type'] == 'publication_requested']
        self.assertTrue(all(event['payload']['execution_identity']['execution_role'] == 'MAIN' for event in publications))
        unknowns = [event for event in events if 'EXECUTION_IDENTITY_NOT_ATTESTED' in event['payload'].get('reason_codes', [])]
        self.assertEqual(len(unknowns), 3)
        self.assertTrue(all(event['payload']['execution_identity']['execution_role'] == 'UNKNOWN' for event in unknowns))


    def test_unverified_head_runner_cannot_fall_back_to_generic_delivery_permission(self):
        self.set_wave('implementing')
        runner = self.write('.mxagile/tools/control-plane/head_transition.py', 'raise SystemExit(2)\n')
        result = self.hook('Bash', {'command': f'python -B "{runner}" --project-root "{self.root}" execute --run-id RUN-unverified -- merge incoming'})
        self.assertEqual(result['decision'], 'deny')
        self.assertNotIn('controlled_recovery', result)


class ChildAcceptanceStateTests(AcceptanceFixture):
    def test_input_change_during_child_run_is_stale(self):
        handoff = self.visual_handoff(CLOSED)
        verdict = self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")])
        accepted, _ = self.save(handoff, verdict)
        self.assertEqual(accepted["acceptance"], "ACCEPTED")
        pass_event = next(event for event in enforcement.run_events.read_events(self.root)["events"]
                          if event["event_type"] == "gate_evaluated" and event["payload"].get("gate_result") == "PASS")
        self.write("input-resources/ui-ux/orders/index.html", "<html>orders REV-038</html>\n")
        saved, read = self.save(handoff, verdict)
        self.assertEqual((saved["acceptance"], saved["reusable"]), ("STALE", False))
        self.assertEqual((read["state"], read["reusable"]), ("STALE", False))
        events = enforcement.run_events.read_events(self.root)["events"]
        invalidation = next(event for event in events if event["event_type"] == "gate_invalidated")
        self.assertEqual(invalidation["correlation"]["gate_event_id"], pass_event["event_id"])
        self.assertIn(pass_event, events)

    def test_child_acceptance_events_keep_parent_correlation_and_execution_order(self):
        parent = "RUN-aabbccddeeff"
        handoff = self.visual_handoff(CLOSED, parent_run_id=parent)
        saved, _ = self.save(handoff, self.verdict(handoff, [self.evidence("default"), self.evidence("modal_open")]))
        self.assertEqual(saved["acceptance"], "ACCEPTED")
        events = [event for event in enforcement.run_events.read_events(self.root)["events"] if event["run_id"] == handoff["run_id"]]
        self.assertEqual([event["event_type"] for event in events],
                         ["verdict_received", "gate_evaluated", "child_completed", "child_accepted"])
        self.assertTrue(all(event["parent_run_id"] == parent for event in events))
        self.assertEqual([event["sequence"] for event in events], [1, 2, 3, 4])

    def test_successful_child_exit_is_not_delivery_success(self):
        cases = {
            "REJECTED": lambda h: None,
            "PARTIAL": lambda h: self.verdict(h, [self.evidence("default", "static"), self.evidence("modal_open", "static")], mode="static"),
            "NEEDS_HUMAN": lambda h: self.verdict(h, [self.evidence("default"), self.evidence("modal_open")], claim="needs_human"),
        }
        for expected, make_verdict in cases.items():
            with self.subTest(expected=expected):
                handoff = self.visual_handoff(CLOSED)
                saved, read = self.save(handoff, make_verdict(handoff))
                self.assertEqual((saved["state"], saved["acceptance"], saved["reusable"]), ("COMPLETED", expected, False))
                self.assertEqual((read["state"], read["reusable"]), (expected, False))


class VisualRoutingRealityTests(Phase1BFixture):
    PROMPT = ("Analysiere vollständig alle Lücken, Blocker, visuellen Unterschiede und dynamischen Zustände "
              "zwischen Mockup und App.")

    def test_reality_prompt_routes_to_runtime_verification_with_full_input_contract(self):
        route = child_contract.route_intent(self.PROMPT)
        self.assertEqual(route["capability"], "runtime_visual_verification")
        self.assertTrue(route["requires_runtime_evidence"])
        self.assertTrue({"mockup_revision", "page", "roles", "states", "evidence_destination"} <= set(route["required_inputs"]))
        self.assertTrue({"browser", "playwright"} <= set(route["required_tools"]))

    def test_without_runtime_evidence_the_gate_never_passes(self):
        handoff = self.visual_handoff(CLOSED)
        none = child_contract.evaluate_visual_gate(self.root, self.contract, self.verdict(handoff, []))
        static = child_contract.evaluate_visual_gate(self.root, self.contract, self.verdict(
            handoff, [self.evidence("default", "static"), self.evidence("modal_open", "static")], mode="static"))
        self.assertEqual((none["gate_result"], static["gate_result"]), ("UNAVAILABLE", "PARTIAL"))


if __name__ == "__main__":
    unittest.main()
