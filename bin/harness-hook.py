#!/usr/bin/env python3
"""Run a Claude Code hook unchanged under the GitHub Copilot hook runtime.

Copilot (CLI, the VS Code Copilot harness, cloud agent) runs command hooks with a different
payload and a different output contract than Claude Code. This adapter sits between them:

  Copilot  --stdin-->  harness-hook.py  --Claude-shaped stdin-->  the hook (untouched)
  Copilot  <--Copilot output JSON--  harness-hook.py  <--exit code, stdout, stderr--  the hook

  harness-hook.py --event Stop [--matcher Bash|Edit] [--timeout 25] -- COMMAND [ARGS...]

Input: both Copilot payload forms (camelCase events, and the snake_case form of PascalCase
events) are normalised to Claude's field names; runtime tool names (bash, view, edit, ...)
become Claude tool names (Bash, Read, Edit, ...). `--matcher` is applied here, with Claude's
semantics, so the Copilot registration needs none.

Output, per the Copilot hooks reference:
  Stop / SubagentStop   {"decision": "block", "reason": ...}  (Claude: JSON block or exit 2)
  PreToolUse            {"permissionDecision": ..., "permissionDecisionReason": ...,
                         "modifiedArgs": ...}                  (Claude: hookSpecificOutput or exit 2)
  PostToolUse, SessionStart, UserPromptSubmit
                        {"additionalContext": ...}             (Claude: hookSpecificOutput or exit 2)
  PreCompact            nothing: Copilot cannot block compaction; the hook's message goes to stderr
A hook that crashes or times out yields {} (fail-open, as the toolkit's hooks intend); Copilot
would otherwise deny every tool call after a crashing preToolUse hook. Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# Copilot runtime tool name -> Claude tool name (Copilot hooks reference, "Claude-format matchers").
CLAUDE_TOOL = {"bash": "Bash", "powershell": "Bash", "view": "Read", "create": "Write", "edit": "Edit",
               "str_replace_editor": "Edit", "apply_patch": "Edit", "grep": "Grep", "rg": "Grep",
               "glob": "Glob", "web_fetch": "WebFetch", "web_search": "WebSearch",
               "ask_user": "AskUserQuestion", "update_todo": "TodoWrite", "task": "Agent"}
# Argument names Claude hooks read, and the names a Copilot tool may use instead.
ARG_ALIASES = {"file_path": ("path", "filePath")}
CONTEXT_EVENTS = {"PostToolUse", "SessionStart", "UserPromptSubmit", "PostToolUseFailure"}
STOP_EVENTS = {"Stop", "SubagentStop"}


def camel_to_snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def normalise(payload: dict, event: str) -> tuple[dict, dict]:
    """Return a Claude-shaped payload and the argument renames to undo on output."""
    data = {camel_to_snake(k): v for k, v in payload.items()}
    if "tool_args" in data and "tool_input" not in data:
        data["tool_input"] = data.pop("tool_args")
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except json.JSONDecodeError:
            tool_input = {"raw": tool_input}
    renames = {}
    if isinstance(tool_input, dict):
        tool_input = dict(tool_input)
        for claude_key, aliases in ARG_ALIASES.items():
            if claude_key not in tool_input:
                for alias in aliases:
                    if alias in tool_input:
                        tool_input[claude_key] = tool_input[alias]
                        renames[claude_key] = alias
                        break
        data["tool_input"] = tool_input
    if "tool_name" in data:
        data["tool_name"] = CLAUDE_TOOL.get(str(data["tool_name"]), data["tool_name"])
    result = data.pop("tool_result", None)
    if isinstance(result, dict):
        text = result.get("text_result_for_llm", result.get("textResultForLlm", ""))
        data["tool_response"] = {"output": text}
    data["hook_event_name"] = event
    return data, renames


def matches(matcher: str | None, tool_name) -> bool:
    if not matcher or matcher in ("*", "**"):
        return True
    if tool_name is None:
        return True
    if re.fullmatch(r"[A-Za-z0-9_]+(\|[A-Za-z0-9_]+)*", matcher):
        return str(tool_name) in matcher.split("|")
    try:
        return re.fullmatch(matcher, str(tool_name)) is not None
    except re.error:
        return False


def last_json(text: str):
    text = text.strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            continue
    return None


def translate(event: str, code: int, stdout: str, stderr: str, renames: dict) -> tuple[dict, str]:
    """Copilot output object, and text for stderr (diagnostics the user may see)."""
    out = last_json(stdout) or {}
    specific = out.get("hookSpecificOutput") or {}
    notes = [n for n in (out.get("systemMessage"), stderr.strip() if code not in (0, 2) else "") if n]
    if event in STOP_EVENTS:
        if out.get("decision") == "block" and out.get("reason"):
            return {"decision": "block", "reason": out["reason"]}, "\n".join(notes)
        if code == 2 and stderr.strip():
            return {"decision": "block", "reason": stderr.strip()}, "\n".join(notes)
        return {}, "\n".join(notes)
    if event == "PreToolUse":
        decision = specific.get("permissionDecision") or {"block": "deny", "approve": "allow"}.get(out.get("decision"))
        reason = specific.get("permissionDecisionReason") or out.get("reason") or ""
        if code == 2:
            decision, reason = "deny", stderr.strip() or reason or "Denied by hook"
        result = {}
        if decision in ("allow", "deny", "ask"):
            result["permissionDecision"] = decision
            if reason or decision == "deny":
                result["permissionDecisionReason"] = reason or "Denied by hook"
        updated = specific.get("updatedInput")
        if isinstance(updated, dict) and decision != "deny":
            args = dict(updated)
            for claude_key, alias in renames.items():
                if claude_key in args:
                    args[alias] = args.pop(claude_key)
            result["modifiedArgs"] = args
        if specific.get("additionalContext"):
            notes.append("hook context not forwarded (Copilot preToolUse has no additionalContext): "
                         + specific["additionalContext"])
        return result, "\n".join(notes)
    if event in CONTEXT_EVENTS:
        context = specific.get("additionalContext") or ""
        if out.get("decision") == "block" and out.get("reason"):
            context = "\n\n".join(c for c in (context, out["reason"]) if c)
        if code == 2 and stderr.strip():
            context = "\n\n".join(c for c in (context, stderr.strip()) if c)
        return ({"additionalContext": context} if context else {}), "\n".join(notes)
    if event == "PreCompact" and code == 2 and stderr.strip():
        notes.append("PreCompact hook asked to stop compaction; Copilot cannot block it:\n" + stderr.strip())
    return {}, "\n".join(notes)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print("usage: harness-hook.py --event EVENT [--matcher M] [--timeout S] -- COMMAND [ARGS...]", file=sys.stderr)
        return 0
    split = argv.index("--")
    options, command = argv[:split], argv[split + 1:]
    event, matcher, timeout = None, None, 25.0
    for i, option in enumerate(options):
        if option == "--event":
            event = options[i + 1]
        elif option == "--matcher":
            matcher = options[i + 1]
        elif option == "--timeout":
            timeout = float(options[i + 1])
    if not event or not command:
        print("harness-hook.py: --event and a command are required", file=sys.stderr)
        sys.stdout.write("{}")
        return 0
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    data, renames = normalise(payload if isinstance(payload, dict) else {}, event)
    if not matches(matcher, data.get("tool_name")):
        sys.stdout.write("{}")
        return 0
    env = dict(os.environ, MXAGILE_HOOK_HARNESS="copilot")
    if data.get("cwd") and "CLAUDE_PROJECT_DIR" not in env:
        env["CLAUDE_PROJECT_DIR"] = str(data["cwd"])
    try:
        done = subprocess.run(command, input=json.dumps(data), capture_output=True, text=True,
                              timeout=timeout, env=env, cwd=data.get("cwd") or None)
        code, stdout, stderr = done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        print(f"harness-hook.py: {command[0]} timed out after {timeout:g}s; continuing (fail-open)", file=sys.stderr)
        sys.stdout.write("{}")
        return 0
    except OSError as error:
        print(f"harness-hook.py: cannot run {command[0]}: {error}; continuing (fail-open)", file=sys.stderr)
        sys.stdout.write("{}")
        return 0
    result, notes = translate(event, code, stdout, stderr, renames)
    if notes:
        print(notes, file=sys.stderr)
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
