"""Deadlock regressions: every control-plane block keeps an explicit, executable exit.

Each test names the finding it pins (F1..F13 of the consumer-project deadlock analysis).
The suite covers host-independent behavior only; live Claude Code dialogs remain unverified.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_control_plane_guard import MISSION, _git
import test_control_plane_phase1b as phase1b
from test_control_plane_phase1b import Phase1BFixture, enforcement

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import project_compatibility  # noqa: E402
import projection_io  # noqa: E402

guard = enforcement.guard
HUMAN_OVERRIDE = "MXAGILE_CONTROL_PLANE"


def run_hook(command: str, raw: bytes, cwd: Path, **env_overrides: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("MXAGILE_CONTROL_PLANE", None)
    env.update(env_overrides)
    return subprocess.run(["bash", "--noprofile", "--norc", "-c", command], input=raw, cwd=cwd, env=env,
                          capture_output=True, timeout=60)


@unittest.skipUnless(shutil.which("python") and shutil.which("bash"), "launcher needs 'python' and bash on PATH")
class LauncherNeverLocksOutTests(unittest.TestCase):
    """F1: a moved, cloned or uninstalled project must never turn every tool call into exit 2."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mxagile-deadlock-launcher-")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_registration_is_project_independent(self):
        first = project_compatibility.control_plane_hook_commands(self.root / "a")
        second = project_compatibility.control_plane_hook_commands(self.root / "b")
        self.assertEqual(first, second)
        self.assertNotIn(str(self.root), json.dumps(first))

    def test_missing_installation_reports_inactive_and_allows(self):
        commands = project_compatibility.control_plane_hook_commands(self.root)
        result = run_hook(commands["PreToolUse"], b'{"tool_name":"Write"}', self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("inactive", json.loads(result.stdout)["systemMessage"])
        for event in ("PostToolUse", "SessionStart"):
            with self.subTest(event=event):
                result = run_hook(commands[event], b"{}", self.root)
                self.assertEqual((result.returncode, result.stdout), (0, b""), result.stderr)

    def test_moved_project_resolves_new_root_from_nested_cwd(self):
        guard_file = self.root / "moved/.mxagile/tools/control-plane/enforcement.py"
        guard_file.parent.mkdir(parents=True)
        guard_file.write_text("import os,sys\nprint(os.environ['CLAUDE_PROJECT_DIR'])\nsys.exit(0)\n", encoding="utf-8")
        nested = self.root / "moved/src/deep"
        nested.mkdir(parents=True)
        commands = project_compatibility.control_plane_hook_commands(Path("/elsewhere/original"))
        result = run_hook(commands["PreToolUse"], b"{}", nested)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().strip(), str(self.root / "moved"))

    def test_kill_switch_off_skips_even_a_blocking_guard(self):
        guard_file = self.root / ".mxagile/tools/control-plane/enforcement.py"
        guard_file.parent.mkdir(parents=True)
        guard_file.write_text("import sys\nsys.exit(2)\n", encoding="utf-8")
        commands = project_compatibility.control_plane_hook_commands(self.root)
        self.assertEqual(run_hook(commands["PreToolUse"], b"{}", self.root).returncode, 2)
        result = run_hook(commands["PreToolUse"], b"{}", self.root, MXAGILE_CONTROL_PLANE="off")
        self.assertEqual((result.returncode, result.stdout), (0, b""))


class ModeTests(Phase1BFixture):
    """Kill switch and advisory mode act in enforcement.main, outside any agent-writable state."""

    def run_main(self, payload: dict, **env: str) -> subprocess.CompletedProcess:
        environment = os.environ.copy()
        environment.update({"CLAUDE_PROJECT_DIR": str(self.root), **env})
        return subprocess.run([sys.executable, "-B", str(ROOT / "experiments/control-plane/enforcement.py")],
                              input=json.dumps(payload).encode(), env=environment, capture_output=True, timeout=120)

    def denied_payload(self) -> dict:
        return {"tool_name": "Write", "cwd": str(self.root),
                "tool_input": {"file_path": str(self.root / "javascriptsource/orders/overview.js"), "content": "x"}}

    def test_enforce_denies_with_next_step_and_human_override(self):
        decision = enforcement.decide(self.root, self.denied_payload())
        self.assertEqual(decision["decision"], "deny")
        self.assertTrue(decision.get("next_step"))
        reason = enforcement.hook_output(decision)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("next:", reason)
        self.assertIn(HUMAN_OVERRIDE, reason)
        result = self.run_main(self.denied_payload(), MXAGILE_CONTROL_PLANE="enforce")
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", result.stderr)

    def test_advisory_reports_without_a_permission_decision(self):
        result = self.run_main(self.denied_payload(), MXAGILE_CONTROL_PLANE="advisory")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertNotIn("hookSpecificOutput", output)
        self.assertIn("advisory, not blocking", output["systemMessage"])

    def test_guard_failure_does_not_block_in_advisory(self):
        environment = os.environ.copy()
        environment.update({"CLAUDE_PROJECT_DIR": str(self.root), "MXAGILE_CONTROL_PLANE": "advisory"})
        result = subprocess.run([sys.executable, "-B", str(ROOT / "experiments/control-plane/enforcement.py")],
                                input=b"not json", env=environment, capture_output=True, timeout=60)
        output = json.loads(result.stdout)
        self.assertNotIn("hookSpecificOutput", output)
        self.assertIn("GUARD_UNAVAILABLE", output["systemMessage"])
        environment["MXAGILE_CONTROL_PLANE"] = "enforce"
        result = subprocess.run([sys.executable, "-B", str(ROOT / "experiments/control-plane/enforcement.py")],
                                input=b"not json", env=environment, capture_output=True, timeout=60)
        reason = json.loads(result.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("next:", reason)
        self.assertIn(HUMAN_OVERRIDE, reason)

    def test_off_is_silent(self):
        result = self.run_main(self.denied_payload(), MXAGILE_CONTROL_PLANE="off")
        self.assertEqual((result.returncode, result.stdout), (0, b""), result.stderr)

    def test_mode_precedence_env_then_provenance_then_legacy_enforce(self):
        provenance = self.root / ".mxagile/state/core-provenance.json"
        provenance.parent.mkdir(parents=True, exist_ok=True)
        saved = os.environ.pop("MXAGILE_CONTROL_PLANE", None)
        try:
            self.assertEqual(project_compatibility.control_plane_mode(self.root), "enforce")
            provenance.write_text(json.dumps({"control_plane_mode": "advisory"}), encoding="utf-8")
            self.assertEqual(project_compatibility.control_plane_mode(self.root), "advisory")
            os.environ["MXAGILE_CONTROL_PLANE"] = "enforce"
            self.assertEqual(project_compatibility.control_plane_mode(self.root), "enforce")
        finally:
            os.environ.pop("MXAGILE_CONTROL_PLANE", None)
            if saved is not None:
                os.environ["MXAGILE_CONTROL_PLANE"] = saved


class MissionStartTests(Phase1BFixture):
    """F2/F3: a closed or missing mission has a human-confirmed start route instead of a dead end."""

    def recovery_tools(self):
        tools, compatibility = phase1b.RecoveryScopeTests.recovery_tools(self)
        compatibility.reconcile_contract(self.root, apply_safe=True)
        return tools, compatibility

    def mission_start(self, tools: Path, *extra: str) -> str:
        return (f'python -B "{tools / "project_compatibility.py"}" mission-start --project-root "{self.root}" '
                f'--mission-slug next-step --objective "Next increment" --wave-id W02 --wave-title "Next wave"'
                + "".join(" " + item for item in extra))

    def close_mission(self) -> None:
        mission = guard.yaml.safe_load((self.root / "planning/mission/mission-state.yaml").read_text())
        mission["progress"]["mission"] = "complete"
        self.write_yaml("planning/mission/mission-state.yaml", mission)

    def test_closed_mission_blocks_writes_but_offers_mission_start(self):
        tools, _ = self.recovery_tools()
        self.close_mission()
        denied = self.hook("Write", {"file_path": str(self.root / "javascriptsource/orders/overview.js"), "content": "x"})
        self.assertEqual(denied["decision"], "deny")
        self.assertIn("mission-start", denied["next_step"])
        asked = self.hook("Bash", {"command": self.mission_start(tools, "--archive-previous")})
        self.assertEqual(asked["decision"], "ask", asked)
        self.assertEqual(asked["reason"], "MISSION_START_REQUIRES_HUMAN_CONFIRMATION")

    def test_mission_start_route_is_exact(self):
        tools, _ = self.recovery_tools()
        self.close_mission()
        base = self.mission_start(tools, "--archive-previous")
        for altered in (base + " && git push", base + " --archive-previous", base + " > out.json",
                        base.replace("--wave-id W02", "--wave-id W02 --wave-id W03")):
            with self.subTest(command=altered):
                self.assertEqual(self.hook("Bash", {"command": altered})["decision"], "deny")
        with (tools / "project_compatibility.py").open("a", encoding="utf-8") as stream:
            stream.write("\n# tampered\n")
        self.assertEqual(self.hook("Bash", {"command": base})["decision"], "deny")

    def test_open_mission_cannot_be_replaced(self):
        tools, _ = self.recovery_tools()
        refused = self.hook("Bash", {"command": self.mission_start(tools, "--archive-previous")})
        self.assertEqual(refused["decision"], "deny")
        self.assertIn("MISSION_STILL_OPEN", refused["reason"])

    def test_start_mission_archives_and_registers_the_next_wave(self):
        self.close_mission()
        result = project_compatibility.start_mission(
            self.root, mission_slug="next-step", objective="Next increment", wave_id="W02",
            wave_title="Next wave", completion_boundary="ACCEPTANCE_COMPLETE", archive_previous=True)
        mission = guard.yaml.safe_load((self.root / "planning/mission/mission-state.yaml").read_text())
        self.assertEqual((mission["active_wave"], mission["progress"]["mission"]), ("W02", "active"))
        self.assertTrue(mission["mission_id"].endswith("-next-step"))
        state = guard.yaml.safe_load((self.root / "planning/lifecycle/process-state.yaml").read_text())
        self.assertEqual(state["waves"]["W02"]["phase"], "discovery")
        self.assertIn("W01", state["waves"])
        self.assertIn("## Wave W02 - Next wave", (self.root / "planning/execution-waves.md").read_text())
        archived = list((self.root / "planning/mission/archive").glob("*-mission-state*.yaml"))
        self.assertEqual(len(archived), 1)
        self.assertIn("Write-MxAgileEpochCheckpoint.ps1", result["next_command"])
        with self.assertRaises(project_compatibility.ResolutionFailure):
            project_compatibility.start_mission(
                self.root, mission_slug="again", objective="x", wave_id="W03", wave_title="y",
                completion_boundary="ACCEPTANCE_COMPLETE", archive_previous=True)


class CommitAndHeadTests(Phase1BFixture):
    """F4/F5: a plain commit asks the human; a local commit does not strand the Context Epoch."""

    def test_unattested_plain_commit_asks_and_hook_output_is_ask(self):
        self.set_wave("implementing")
        result = self.hook("Bash", {"command": "git commit -m change"})
        self.assertEqual(result["decision"], "ask", result)
        self.assertEqual(enforcement.hook_output(result)["hookSpecificOutput"]["permissionDecision"], "ask")
        for command in ("git commit --no-verify -m change", "git commit -n -m change", "git push"):
            with self.subTest(command=command):
                self.assertEqual(self.hook("Bash", {"command": command})["decision"], "deny")

    def test_local_commit_is_head_advanced_not_head_stale(self):
        self.set_wave("implementing")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "phase fixture")
        self.resync()
        self.write("javascriptsource/orders/overview.js", "export const overview = 2;\n")
        _git(self.root, "add", "javascriptsource/orders/overview.js")
        _git(self.root, "commit", "-qm", "local implementation commit")
        verdict = guard.delivery_authorization(guard.load_project_facts(self.root), "IMPLEMENTATION_WRITE")
        codes = {item["code"] for item in verdict["must_findings"]}
        self.assertNotIn("HEAD_STALE", codes)
        self.assertIn("HEAD_ADVANCED", {item["code"] for item in verdict["should_findings"]})

    def test_local_commit_touching_lifecycle_state_stays_stale(self):
        self.write("planning/notes.md", "changed planning\n")
        _git(self.root, "add", "planning/notes.md")
        _git(self.root, "commit", "-qm", "planning commit")
        verdict = guard.delivery_authorization(guard.load_project_facts(self.root), "IMPLEMENTATION_WRITE")
        self.assertIn("HEAD_STALE", {item["code"] for item in verdict["must_findings"]})

    def test_rewritten_history_stays_stale(self):
        self.set_wave("implementing")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "phase fixture")
        self.resync()
        # Rewrite the epoch commit itself: HEAD is no longer a descendant of the Context Epoch.
        _git(self.root, "commit", "-q", "--amend", "-m", "rewritten phase fixture")
        verdict = guard.delivery_authorization(guard.load_project_facts(self.root), "IMPLEMENTATION_WRITE")
        self.assertIn("HEAD_STALE", {item["code"] for item in verdict["must_findings"]})

    def test_fast_forward_merge_stays_stale(self):
        self.set_wave("implementing")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "phase fixture")
        self.resync()
        base = _git(self.root, "rev-parse", "--abbrev-ref", "HEAD")
        _git(self.root, "checkout", "-qb", "incoming")
        self.write("javascriptsource/orders/overview.js", "export const overview = 4;\n")
        _git(self.root, "commit", "-qam", "incoming")
        _git(self.root, "checkout", "-q", base)
        _git(self.root, "merge", "-q", "--ff-only", "incoming")
        verdict = guard.delivery_authorization(guard.load_project_facts(self.root), "IMPLEMENTATION_WRITE")
        self.assertIn("HEAD_STALE", {item["code"] for item in verdict["must_findings"]})


class StateRepairTests(Phase1BFixture):
    """F6/F7: lifecycle state stays repairable; a write that orphans the active wave is refused up front."""

    def test_write_dropping_the_active_wave_is_rejected_with_next_step(self):
        gates = {"gate_to_refinement": {"result": "passed"}, "gate_to_ready": {"result": "passed"}}
        candidate = guard.yaml.safe_dump({"waves": {"W09": {"phase": "ready", "gates": gates}}}, sort_keys=False)
        result = self.hook("Write", {"file_path": str(self.root / "planning/lifecycle/process-state.yaml"), "content": candidate})
        self.assertEqual(result["decision"], "deny")
        self.assertIn("CANONICAL_WRITE_WOULD_ORPHAN_ACTIVE_WAVE", result["reason"])
        self.assertTrue(result.get("next_step"))

    def test_state_repair_lane_ignores_foreign_doctor_blockers_and_head_drift(self):
        facts = guard.load_project_facts(self.root)
        facts.doctor_compatibility = "BLOCKED"
        facts.doctor_blocking = ["SCHEMA_INVALID:requirements/REQ-001.yml"]
        facts.head = "f" * 40
        verdict = guard.state_repair_authorization(facts, guard.LIFECYCLE_STATE_TARGETS, "REQ-repair")
        self.assertEqual(verdict["verdict"], "pass", verdict["must_findings"])
        strict = guard.state_repair_authorization(facts, guard.LIFECYCLE_STATE_TARGETS, "REQ-repair",
                                                  foreign_doctor_blockers_allowed=False)
        self.assertIn("DOCTOR_BLOCKED", {item["code"] for item in strict["must_findings"]})


class DecisionRequiredRepairTests(Phase1BFixture):
    """F6b (found on a real consumer snapshot): a schema tightened by a Core update leaves canonical
    artifacts invalid, contract migration NEEDS_HUMAN and Doctor BLOCKED. The decided fix of exactly
    those artifacts must reach the human as a dialog instead of being denied by the barrier it resolves."""

    DECISION = "requirements/REQ-007.yml"

    def facts_with_open_decision(self):
        facts = guard.load_project_facts(self.root)
        facts.migration_state = {"status": "complete", "contract_migration": {
            "status": "NEEDS_HUMAN", "decision_references": [{"source_path": self.DECISION, "category": "SCHEMA_ERROR"}]}}
        return facts

    def integrity_with_open_decision(self, facts):
        return ([guard._finding("CONTRACT_MIGRATION_NEEDS_HUMAN", "Current contract reconciliation is NEEDS_HUMAN.",
                                "needs_human", ".mxagile/migration/state.yaml", "human_resolution")], [])

    def test_decision_artifact_passes_with_confirmation_marker(self):
        from unittest import mock
        facts = self.facts_with_open_decision()
        with mock.patch.object(guard, "_lifecycle_integrity", self.integrity_with_open_decision):
            verdict = guard.state_repair_authorization(facts, (self.DECISION,), "REQ-decision")
            other = guard.state_repair_authorization(facts, ("requirements/REQ-001.yml",), "REQ-other")
        self.assertEqual(verdict["verdict"], "pass", verdict["must_findings"])
        self.assertIn("DECISION_REQUIRED_REPAIR", {item["code"] for item in verdict["should_findings"]})
        self.assertIn("CONTRACT_MIGRATION_NEEDS_HUMAN", {item["code"] for item in other["must_findings"]})

    def test_next_step_names_decisions_and_migration_before_mission_start(self):
        from unittest import mock
        facts = self.facts_with_open_decision()
        with mock.patch.object(guard, "load_project_facts", return_value=facts):
            step = enforcement._next_step(self.root, {"reason": "CONTRACT_MIGRATION_NEEDS_HUMAN, DOCTOR_BLOCKED, CANONICAL_SOURCE_MISSING"}, {})
        self.assertIn(self.DECISION, step)
        self.assertIn("migrate --apply-safe", step)
        self.assertLess(step.index("open contract-migration decisions"), step.index("mission-start"))


class RecoveryToolIntegrityTests(unittest.TestCase):
    """F8: line-ending conversion of installed tools must not invalidate every recovery route."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mxagile-deadlock-tools-")
        self.root = Path(self._tmp.name)
        self.tools = self.root / ".mxagile/tools"
        self.tools.mkdir(parents=True)
        for name in ("project_compatibility.py", "projection_io.py", "Write-MxAgileEpochCheckpoint.ps1", "MxAgileAtomicReplace.ps1"):
            shutil.copyfile(ROOT / "scripts" / name, self.tools / name)
        self.expected = {path.name: projection_io.text_digest(path.read_bytes()) for path in self.tools.iterdir()}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_crlf_checkout_still_matches(self):
        path = self.tools / "projection_io.py"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(projection_io.recovery_tools_mismatch(self.root, self.expected), [])

    def test_raw_digests_of_older_installs_still_match(self):
        import hashlib
        raw = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in self.tools.iterdir()}
        self.assertEqual(projection_io.recovery_tools_mismatch(self.root, raw), [])

    def test_content_change_missing_and_extra_python_are_reported(self):
        (self.tools / "projection_io.py").write_bytes(b"# tampered\n")
        (self.tools / "MxAgileAtomicReplace.ps1").unlink()
        (self.tools / "json.py").write_text("raise SystemExit\n", encoding="utf-8")
        self.assertEqual(projection_io.recovery_tools_mismatch(self.root, self.expected),
                         ["MxAgileAtomicReplace.ps1: missing", "json.py: unexpected", "projection_io.py: changed"])


class RestartLoopTests(unittest.TestCase):
    """F9: RESTART_RECOVERY_LOOP has a human-confirmed reset back to RESTART_REQUIRED."""

    def test_reset_requires_human_confirmation_and_an_actual_loop(self):
        import framework_update_recovery as recovery
        with tempfile.TemporaryDirectory(prefix="mxagile-deadlock-loop-") as name:
            root = Path(name)
            with self.assertRaises(project_compatibility.ResolutionFailure) as refused:
                recovery.reset_restart_loop(root, "USER-fixture", False, "RUN-fixture")
            self.assertEqual(refused.exception.code, "HUMAN_AUTHORIZATION_REQUIRED")
            with self.assertRaises(project_compatibility.ResolutionFailure) as absent:
                recovery.reset_restart_loop(root, "USER-fixture", True, "RUN-fixture")
            self.assertEqual(absent.exception.code, "RESTART_RECOVERY_LOOP_NOT_PRESENT")


if __name__ == "__main__":
    unittest.main()
