# Concord — the bridge to Studio Pro, used only where the toolkit has no path

**Applies to:** any coding agent on a project that has Concord installed (a Studio Pro
Marketplace extension that serves the MCP server `concord-v2-mcp`).
**Companions:** the toolkit's `skills/parallel-builds.md` (merging branches) and its
`live-edit-with-studio-pro` skill; `bin/start-concord-mcp.py`; `templates/concord/`.

## 1. When to use it — and when not

| Situation | Route |
|---|---|
| Normal model work, Studio Pro closed | the project's mxcli, as the toolkit says. Not Concord. |
| Merging branches | toolkit `parallel-builds.md`: `mxcli git merge`, then `mx merge`. Concord only when those stop on model conflicts that need Studio Pro (below). |
| `mx merge` stops on model conflicts, Studio Pro's "Merge Changes Here" is the remaining route | Concord, if the connected server lists a conflict-analysis or model-diff tool: use it to read the conflicts and propose a resolution per element. The user resolves in Studio Pro. |
| Studio Pro is open on this project and a model change cannot wait for it to close | Concord as the write route, only after §2 holds, and only for the change the user asked for. |
| Project knowledge Concord keeps (its project memory) | read it as context; the project's own decision log stays the authority. |

Concord is a tool integration, not a second agent: it never decides scope, never runs
lifecycle steps, and its output is evidence for the agent, not a verdict.

## 2. Configured is not healthy is not bound

Three separate facts; claim only the ones you proved:

1. **Configured** — `python <ext>/bin/start-concord-mcp.py --check` exits 0: the local
   `.mcp.json` exists, names this project in `CONCORD_PROJECT_ROOT`, and is not committed with
   a token. It prints no secret.
2. **Healthy** — the MCP client lists `concord-v2-mcp` as connected *and* a read-only call
   (the server's discovery call, e.g. `concord_discover`, or another tool it lists as
   read-only) answers without error. Use only tool names the live server lists; never guess.
3. **Bound to this project** — that answer names this project's root or `.mpr`. A healthy
   server bound to another Studio Pro project is unusable here.

If any of the three fails, report which, fall back to mxcli (Studio Pro closed) or ask the user
to close Studio Pro, and continue. Never write through an unproven Concord connection.

## 3. Writing through Concord

- Only with Studio Pro open on this project (the user said so) and §2 proven.
- State exactly what will change before the call; destructive changes need the user's yes in
  the same turn.
- After the write: read the element back through Concord, then, once Studio Pro is closed, run
  the project's normal gates (`mxcli check`, `docker check`) — Concord's success message is not
  a build.

## 4. Where results go

- A conflict analysis → the merge notes of `parallel-builds.md` and, for each conflict the user
  must decide, an open question or decision row in `PROJECT.md`.
- A model change → the same change log entry any other model change gets (a CR row when it
  came from a change request).
- Concord unavailable → say so in the report as unavailable, never as passed.

## Setup

1. Copy `<ext>/templates/concord/mcp.json.example` to `<project>/.mcp.json`, fill in the values
   Concord shows in Studio Pro, and add `.mcp.json` to `.gitignore`.
2. For VS Code: copy `<ext>/templates/concord/vscode-mcp.json.example` to `.vscode/mcp.json` (no
   secret in it; the launcher reads the local file).
3. Claude Code reads `.mcp.json` directly; prefer pointing it at the launcher too, so the
   project binding is checked on every start.

## Never

- Never commit, print, paste or log `CONCORD_BRIDGE_TOKEN`. A token found in Git is exposed:
  tell the user to rotate it in Concord and remove the file from Git; do not "fix" it yourself
  by rewriting history.
- Never copy another project's `.mcp.json` or start Concord with a root that is not this project.
- Never treat Concord as the default write path when mxcli can do the work.
