# Toolkit on GitHub Copilot — run a toolkit project from Copilot as well as Claude Code

**Applies to:** a toolkit project worked on with GitHub Copilot (VS Code with the Copilot
harness, Copilot CLI, or Copilot cloud agent) instead of or next to Claude Code.
**Tools:** `bin/wire-copilot.py` (wiring) and `bin/harness-hook.py` (runtime adapter).
Nothing is copied from the toolkit; both read what the toolkit already installed.

## What already works without the extension

Checked against the VS Code and GitHub Copilot documentation (fetched 2026-12-11):

| Toolkit piece | Under Copilot |
|---|---|
| Instruction files (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, written by the toolkit's `wire-agents.sh`) | read; `CLAUDE.local.md` is **not** read, so the routing pointer in the other files matters |
| Skills, `PROJECT.md`, `bin/` scripts | plain files and bash: usable as they are |
| Terminal auto-approval | the toolkit's `install-harness-permissions.sh` already writes Copilot's setting |
| Agent files in `.claude/agents/` | read by VS Code (Claude agent format); Claude tool names are valid Copilot tool aliases |
| Hooks in the **repository's** `.claude/settings.json` | read by Copilot, in Claude-compatible payload form, but with Copilot's output rules |

## What does not, and what the extension adds

1. **Hooks.** The toolkit installs its hooks into `~/.claude/settings.json` (user level).
   Copilot does not read that file, so none of them run. Even where Copilot reads Claude hook
   files, its output contract differs: a Stop hook exiting 2 is only a warning, and
   `hookSpecificOutput` is not read.
   → `python3 <ext>/bin/wire-copilot.py hooks` registers each toolkit hook in
   `~/.copilot/hooks/mxagile-ext-toolkit.json`, wrapped in `harness-hook.py`, which feeds the
   hook a Claude-shaped payload and translates its answer into Copilot's.
2. **Agents for Copilot CLI and cloud agent.** They read `.github/agents/`.
   → `python3 <ext>/bin/wire-copilot.py agents <project>` writes `<name>.agent.md` there with
   `target: github-copilot` (so VS Code, which reads `.claude/agents` itself, does not list
   them twice). Unfinished stubs are skipped; a hand-written file is never overwritten.

Re-run both after the toolkit's `sync-project.sh` or `install-claude-hooks.sh` changed the
sources. `--dry-run` shows the result; `--uninstall` removes only what these commands wrote.

## Per hook: what to expect under Copilot

| Hook | Under Copilot through the adapter |
|---|---|
| `interview-gate.sh` (Stop) | blocks the end of a turn with the question batch, as under Claude. Copilot ends the turn anyway after 8 consecutive blocks |
| `work-boundary.sh` (PostToolUse, Bash) | its context reaches the model as `additionalContext` (checked with the real hook) |
| `shrink-image-read.sh` (PreToolUse, Read) | redirects the read to the small copy via `modifiedArgs`; the explanatory note is dropped, Copilot's preToolUse has no context field |
| `precompact-guard.sh` (PreCompact) | warns on stderr only: Copilot cannot stop compaction |
| `context-watch.sh`, `context-ceiling.sh` | read Claude's transcript format to count tokens; with Copilot's transcript they find nothing and stay silent (fail-open) |

## Verification status — say it as it is

- Adapter and wiring: unit tests against the documented Copilot contract
  (`tests/test_harness_adapters.py`), plus `work-boundary.sh` run through the adapter.
- **Not verified:** a live Copilot session. After wiring, start a new session and look at the
  Hooks view and the agents list; report what you saw, not what the table above predicts.
- Codex and other agents: no adapter. Codex reads `AGENTS.md`; its hook format was not
  reachable for review, so nothing here claims to support it.

## Never

- edit the toolkit's hook scripts or agent stubs to make them fit Copilot: wire them;
- put toolkit hooks into a repository's `.github/hooks/` — they live on the user's machine and
  their paths point there;
- report a hook as working under Copilot because the wiring succeeded.
