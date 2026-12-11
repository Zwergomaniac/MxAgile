#!/usr/bin/env python3
"""Start the Concord MCP server for this project only, from a local untracked configuration.

  start-concord-mcp.py [--project DIR] [--config PATH] [--check]

Reads mcpServers.concord-v2-mcp from DIR/.mcp.json (or --config, or $CONCORD_MCP_CONFIG),
puts its env into the environment and runs its command over stdio. It refuses to start when:

  - the configuration or the server entry is missing                     (exit 1)
  - CONCORD_PROJECT_ROOT is unset or names another directory than DIR     (exit 1)
  - the configuration file is tracked by Git while it holds a bridge token (exit 1):
    the token is already exposed; rotate it in Concord and remove the file from Git first

--check runs the same checks, prints what it found and exits without starting anything.
Secret values (any env key containing TOKEN, SECRET, PASSWORD or KEY) are never printed.

Starting is "configured". Whether the server is healthy and bound to this project is only known
after a read-only call to the server itself; see skills/concord.md. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SERVER = "concord-v2-mcp"
SECRET_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "KEY")


def same_dir(a: str, b: Path) -> bool:
    def norm(p) -> str:
        return os.path.normcase(os.path.realpath(str(p))).rstrip("\\/")
    return norm(a) == norm(b)


def tracked_by_git(path: Path) -> bool | None:
    try:
        result = subprocess.run(["git", "ls-files", "--error-unmatch", path.name], cwd=path.parent,
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "not a git repository" in result.stderr:
        return None
    return result.returncode == 0


def inspect(project: Path, config_path: Path) -> tuple[list[str], list[str], dict | None]:
    """(problems, notes, server entry)."""
    problems, notes = [], []
    if not config_path.is_file():
        return [f"no configuration at {config_path}; copy templates/concord/mcp.json.example there"], notes, None
    try:
        server = (json.loads(config_path.read_text(encoding="utf-8-sig")).get("mcpServers") or {}).get(SERVER)
    except json.JSONDecodeError as error:
        return [f"{config_path} is not valid JSON: {error}"], notes, None
    if not isinstance(server, dict) or not server.get("command"):
        return [f"{config_path} has no mcpServers.{SERVER}.command"], notes, None
    env = {str(k): str(v) for k, v in (server.get("env") or {}).items()}
    root = env.get("CONCORD_PROJECT_ROOT", "")
    if not root:
        problems.append("CONCORD_PROJECT_ROOT is not set; the server could bind to any project")
    elif not same_dir(root, project):
        problems.append(f"CONCORD_PROJECT_ROOT names {root!r}, not this project ({project}); refusing to bind elsewhere")
    has_token = bool(env.get("CONCORD_BRIDGE_TOKEN", "").strip()) and "<" not in env.get("CONCORD_BRIDGE_TOKEN", "")
    tracked = tracked_by_git(config_path)
    if tracked and has_token:
        problems.append(f"{config_path.name} is tracked by Git and holds a bridge token: rotate the token in Concord, "
                        "remove the file from Git (git rm --cached) and add it to .gitignore")
    elif tracked:
        notes.append(f"{config_path.name} is tracked by Git; keep tokens out of it")
    elif tracked is None:
        notes.append("Git status of the configuration not checked (no Git repository or no git)")
    if not has_token:
        notes.append("CONCORD_BRIDGE_TOKEN is empty or a placeholder; Concord may refuse the bridge")
    for key, value in sorted(env.items()):
        shown = "<set>" if any(m in key.upper() for m in SECRET_MARKERS) and value else value
        notes.append(f"env {key} = {shown}")
    notes.append(f"command {server['command']} (exists: {Path(server['command']).exists()})")
    return problems, notes, server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    project = args.project.resolve()
    config_path = args.config or Path(os.environ.get("CONCORD_MCP_CONFIG") or project / ".mcp.json")
    problems, notes, server = inspect(project, config_path)
    for line in notes if args.check else []:
        print(f"  {line}", file=sys.stderr)
    for problem in problems:
        print(f"refused: {problem}", file=sys.stderr)
    if problems:
        return 1
    if args.check:
        print("configured (not yet proven healthy or bound: make a read-only call to the server)", file=sys.stderr)
        return 0
    env = dict(os.environ)
    env.update({str(k): str(v) for k, v in (server.get("env") or {}).items()})
    try:
        return subprocess.call([server["command"], *map(str, server.get("args") or [])], env=env)
    except OSError as error:
        print(f"refused: cannot start {server['command']}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
