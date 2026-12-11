#!/usr/bin/env python3
"""bin/harness-hook.py and bin/wire-copilot.py against synthetic hooks and agents.

The hooks here are written for this test; they imitate the output shapes Claude Code hooks use
(JSON block, exit 2, hookSpecificOutput). Expected outputs follow the GitHub Copilot hooks
reference. A live Copilot session is not part of this test.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "bin/harness-hook.py"
WIRE = ROOT / "bin/wire-copilot.py"


class HarnessHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, name: str, body: str) -> Path:
        path = self.dir / name
        path.write_text("#!/usr/bin/env python3\nimport json, sys, os\n" + textwrap.dedent(body), encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def run_adapter(self, event: str, payload: dict, hook: Path, *extra: str) -> tuple[dict, str, int]:
        done = subprocess.run([sys.executable, "-I", str(ADAPTER), "--event", event, *extra, "--", sys.executable, str(hook)],
                              input=json.dumps(payload), capture_output=True, text=True)
        return json.loads(done.stdout or "null"), done.stderr, done.returncode

    def test_stop_block_json_and_exit_2_both_become_copilot_block(self):
        as_json = self.hook("stop_json.py", """
            data = json.load(sys.stdin)
            assert data["hook_event_name"] == "Stop" and data["transcript_path"] == "/t.jsonl"
            assert os.environ["CLAUDE_PROJECT_DIR"] == data["cwd"]
            print(json.dumps({"decision": "block", "reason": "raise the questions first"}))
        """)
        payload = {"sessionId": "s", "timestamp": 1, "cwd": str(self.dir), "transcriptPath": "/t.jsonl",
                   "stopReason": "end_turn", "stop_hook_active": False}
        out, _, code = self.run_adapter("Stop", payload, as_json)
        self.assertEqual((out, code), ({"decision": "block", "reason": "raise the questions first"}, 0))
        as_exit = self.hook("stop_exit.py", "sys.stderr.write('not yet'); sys.exit(2)\n")
        out, _, _ = self.run_adapter("Stop", {"hook_event_name": "Stop", "cwd": str(self.dir)}, as_exit)
        self.assertEqual(out, {"decision": "block", "reason": "not yet"})
        quiet = self.hook("stop_quiet.py", "sys.exit(0)\n")
        self.assertEqual(self.run_adapter("Stop", {"cwd": str(self.dir)}, quiet)[0], {})

    def test_pre_tool_use_names_args_and_decisions(self):
        hook = self.hook("pre.py", """
            data = json.load(sys.stdin)
            assert data["tool_name"] == "Read", data
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                  "updatedInput": dict(data["tool_input"], file_path="/small.png"),
                  "additionalContext": "downscaled"}}))
        """)
        out, err, _ = self.run_adapter("PreToolUse", {"toolName": "view", "toolArgs": json.dumps({"path": "/big.png"}),
                                                       "cwd": str(self.dir)}, hook, "--matcher", "Read")
        self.assertEqual(out, {"modifiedArgs": {"path": "/small.png"}})
        self.assertIn("not forwarded", err)
        deny = self.hook("deny.py", "sys.stderr.write('write-only until checkpoint'); sys.exit(2)\n")
        out, _, code = self.run_adapter("PreToolUse", {"tool_name": "bash", "tool_input": {"command": "ls"},
                                                       "cwd": str(self.dir)}, deny)
        self.assertEqual((out, code), ({"permissionDecision": "deny",
                                        "permissionDecisionReason": "write-only until checkpoint"}, 0))

    def test_matcher_skips_other_tools_without_running_the_hook(self):
        marker = self.dir / "ran"
        hook = self.hook("m.py", f"open({str(marker)!r}, 'w').write('x')\n")
        out, _, _ = self.run_adapter("PreToolUse", {"toolName": "bash", "toolArgs": {}, "cwd": str(self.dir)}, hook,
                                     "--matcher", "Read")
        self.assertEqual(out, {})
        self.assertFalse(marker.exists())

    def test_post_tool_use_context_and_system_message(self):
        hook = self.hook("post.py", """
            data = json.load(sys.stdin)
            assert data["tool_input"]["command"] == "git commit -m x" and data["tool_response"]["output"] == "ok"
            print(json.dumps({"systemMessage": "1 write owed",
                  "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "close the loop"}}))
        """)
        payload = {"hook_event_name": "PostToolUse", "cwd": str(self.dir), "tool_name": "bash",
                   "tool_input": {"command": "git commit -m x"},
                   "tool_result": {"result_type": "success", "text_result_for_llm": "ok"}}
        out, err, _ = self.run_adapter("PostToolUse", payload, hook, "--matcher", "Bash")
        self.assertEqual(out, {"additionalContext": "close the loop"})
        self.assertIn("1 write owed", err)

    def test_pre_compact_cannot_block_and_failures_fail_open(self):
        guard = self.hook("pc.py", "sys.stderr.write('write a checkpoint first'); sys.exit(2)\n")
        out, err, _ = self.run_adapter("PreCompact", {"cwd": str(self.dir), "trigger": "auto"}, guard)
        self.assertEqual(out, {})
        self.assertIn("cannot block", err)
        crash = self.hook("crash.py", "raise SystemExit(7)\n")
        self.assertEqual(self.run_adapter("PreToolUse", {"toolName": "bash", "cwd": str(self.dir)}, crash)[0], {})
        slow = self.hook("slow.py", "import time; time.sleep(5)\n")
        out, err, _ = self.run_adapter("PreToolUse", {"toolName": "bash", "cwd": str(self.dir)}, slow, "--timeout", "0.5")
        self.assertEqual(out, {})
        self.assertIn("timed out", err)


class WireCopilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def wire(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(WIRE), *args], capture_output=True, text=True)

    def test_hooks_wraps_only_toolkit_hooks_and_uninstalls(self):
        hooks = self.dir / "claude/hooks"
        settings = self.dir / "claude/settings.json"
        hooks.mkdir(parents=True)
        settings.write_text(json.dumps({"hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": str(hooks / "interview-gate.sh")}]}],
            "PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": str(hooks / "shrink-image-read.sh")}]}],
            "PostToolUse": [{"hooks": [{"type": "command", "command": "/usr/local/bin/someone-elses-hook.sh"}]}],
        }}), encoding="utf-8")
        dest = self.dir / "copilot"
        done = self.wire("hooks", "--claude-settings", str(settings), "--dest", str(dest))
        self.assertEqual(done.returncode, 0, done.stderr)
        config = json.loads((dest / "mxagile-ext-toolkit.json").read_text(encoding="utf-8"))
        self.assertEqual(config["version"], 1)
        self.assertEqual(set(config["hooks"]), {"Stop", "PreToolUse"})
        pre = config["hooks"]["PreToolUse"][0]["command"]
        self.assertIn("harness-hook.py", pre)
        self.assertIn("--matcher Read", pre)
        self.assertEqual(self.wire("hooks", "--dest", str(dest), "--uninstall").returncode, 0)
        self.assertFalse((dest / "mxagile-ext-toolkit.json").exists())

    def test_agents_skips_stubs_and_never_overwrites_hand_written_files(self):
        agents = self.dir / "proj/.claude/agents"
        agents.mkdir(parents=True)
        (agents / "gate-agent.md").write_text(
            '---\nname: gate-agent\ndescription: "Runs the gates after an exec."\nmodel: sonnet\n'
            'tools: Read, Grep, Glob, Bash\n---\n\nRun the gates.\n', encoding="utf-8")
        (agents / "ba-agent.md").write_text(
            "---\nname: ba-agent\ndescription: Business analysis for {{PROJECT}}\n---\nbody\n", encoding="utf-8")
        (agents / "review-agent.md").write_text(
            "---\nname: review-agent\ndescription: Reviews\n---\nbody\n", encoding="utf-8")
        mine = self.dir / "proj/.github/agents/review-agent.agent.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("hand-written\n", encoding="utf-8")
        done = self.wire("agents", str(self.dir / "proj"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("SKIPPED  ba-agent.md", done.stdout)
        self.assertIn("REFUSED", done.stdout)
        self.assertEqual(mine.read_text(encoding="utf-8"), "hand-written\n")
        generated = (self.dir / "proj/.github/agents/gate-agent.agent.md").read_text(encoding="utf-8")
        self.assertIn("target: github-copilot", generated)
        self.assertIn('tools: ["Read", "Grep", "Glob", "Bash"]', generated)
        self.assertIn("model tier there: sonnet", generated)
        self.assertTrue(generated.rstrip().endswith("Run the gates."))
        self.assertEqual(self.wire("agents", str(self.dir / "proj"), "--uninstall").returncode, 0)
        self.assertFalse((self.dir / "proj/.github/agents/gate-agent.agent.md").exists())
        self.assertTrue(mine.exists())


if __name__ == "__main__":
    sys.exit(unittest.main())
