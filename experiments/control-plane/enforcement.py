"""Mandatory enforcement adapter for host PreToolUse hooks (Claude Code payload shape).

The guard stays the authority; this adapter only classifies a tool call and turns the guard
verdict into allow/deny. Critical classes fail closed when no valid decision is available.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import subprocess
import uuid
from pathlib import Path
from dataclasses import dataclass, replace
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard  # noqa: E402
import doctor_repair  # noqa: E402

try:
    import run_events
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import run_events  # type: ignore[no-redef]

READ = "READ"
IMPLEMENTATION_WRITE = "IMPLEMENTATION_WRITE"
DELIVERY_WRITE = "DELIVERY_WRITE"
AUXILIARY_WRITE = "AUXILIARY_WRITE"
FRAMEWORK_RUNTIME_WRITE = "FRAMEWORK_RUNTIME_WRITE"
EVIDENCE_WRITE = "EVIDENCE_WRITE"
LIFECYCLE_WRITE = "LIFECYCLE_WRITE"
FRAMEWORK_WRITE = "FRAMEWORK_WRITE"
DERIVED_PROJECTION_WRITE = "DERIVED_PROJECTION_WRITE"
CHILD_SPAWN = "CHILD_SPAWN"
EXTERNAL_SIDE_EFFECT = "EXTERNAL_SIDE_EFFECT"
CONTROLLED_MUTATION = "CONTROLLED_MUTATION"
HUMAN_RESOLUTION_WRITE = "HUMAN_RESOLUTION_WRITE"
UPDATE_RECOVERY = "UPDATE_RECOVERY"
UPDATE_DISCOVERY = "UPDATE_DISCOVERY"
CONTEXT_INVALIDATING = "CONTEXT_INVALIDATING"
HIGH_RISK_MUTATION = "HIGH_RISK_MUTATION"
INTEGRATION_MUTATION = "INTEGRATION_MUTATION"
PUBLICATION = "PUBLICATION"
VERIFICATION = "VERIFICATION"
TOOLING_SERVICE = "TOOLING_SERVICE"
CANONICAL_REPAIR = "CANONICAL_REPAIR"
BOUND_HEAD_TRANSITION = "BOUND_HEAD_TRANSITION"

DELIVERY_CRITICAL = {IMPLEMENTATION_WRITE, HIGH_RISK_MUTATION, INTEGRATION_MUTATION}
# Only structurally read-only calls bypass current-state authorization.
ENFORCED = {IMPLEMENTATION_WRITE, DELIVERY_WRITE, CHILD_SPAWN, HIGH_RISK_MUTATION, INTEGRATION_MUTATION,
            AUXILIARY_WRITE, EVIDENCE_WRITE, LIFECYCLE_WRITE, FRAMEWORK_WRITE, FRAMEWORK_RUNTIME_WRITE, DERIVED_PROJECTION_WRITE,
            EXTERNAL_SIDE_EFFECT, CONTROLLED_MUTATION, HUMAN_RESOLUTION_WRITE, UPDATE_RECOVERY,             UPDATE_DISCOVERY, CONTEXT_INVALIDATING, VERIFICATION, TOOLING_SERVICE, CANONICAL_REPAIR, BOUND_HEAD_TRANSITION}
_SEVERITY = [READ, TOOLING_SERVICE, VERIFICATION, AUXILIARY_WRITE, EVIDENCE_WRITE, FRAMEWORK_RUNTIME_WRITE, DERIVED_PROJECTION_WRITE, DELIVERY_WRITE, LIFECYCLE_WRITE,
             CONTROLLED_MUTATION, HUMAN_RESOLUTION_WRITE, UPDATE_DISCOVERY, UPDATE_RECOVERY, CONTEXT_INVALIDATING, EXTERNAL_SIDE_EFFECT, FRAMEWORK_WRITE,
             INTEGRATION_MUTATION, HIGH_RISK_MUTATION, PUBLICATION, IMPLEMENTATION_WRITE, CANONICAL_REPAIR, BOUND_HEAD_TRANSITION]
MENDIX_MCP_SERVERS = ("mendix-studio-pro", "concord")
READ_VERB = re.compile(
    r"(?:^|_)(get|list|read|search|find|glob|describe|inspect|query|show|status|probe|check|validate|diff|discover|"
    r"explain|analyze|analyse|lookup|fetch|resolve|summarize|help|docs|knowledge|info|context|refs|callers|callees)(?:_|$)",
    re.I)
MUTATION_VERB = re.compile(r'(?:^|_)(exec|execute|create|alter|drop|apply|write|update|delete|remove|patch|compile|fix|rename)(?:_|$)', re.I)
PATH_CLASSES: tuple[tuple[tuple[str, ...], str], ...] = (
    ((".mxagile/state/runs/auxiliary-interruption.json", ".mxagile/state/runs/"), FRAMEWORK_RUNTIME_WRITE),
    (("planning/lifecycle/", "planning/mission/", "planning/execution-waves.md", ".concord/context-epoch.yaml"), LIFECYCLE_WRITE),
    (("planning/evidence/", "planning/parity/", "planning/acceptance-campaigns/", "planning/wave-reports/", ".concord/screenshots/", ".concord/evidence/"), EVIDENCE_WRITE),
    ((".mxagile/migration/", ".mxagile/state/core-provenance.json", ".mxagile/state/update-transaction.json"), FRAMEWORK_WRITE),
    ((".mxagile/state/", "graphify-out/", ".concord/routing-decisions/", ".concord/delegated-results/", ".concord/delegation-handoffs/", ".concord/scratch/"), DERIVED_PROJECTION_WRITE),
    ((".mxagile/", ".claude/", ".github/", ".agents/", "AGENTS.md", "CLAUDE.md", "AGENT.md"), FRAMEWORK_WRITE),
    (("requirements/", "specs/", "planning/", "sprints/"), DELIVERY_WRITE),
)
MUTATING_SHELL = re.compile(r"\bmxcli(?:\.exe)?\b[^|;&]*\b(exec|create|alter|drop|apply|write|fix|rename|layout)\b", re.I)
FRAMEWORK_SHELL = re.compile(r"(mxagile-setup|install-core|update-layer|update-mxcli|canonicalize_artifacts)", re.I)
GIT_CLASSES = {
    "status": READ, "log": READ, "diff": READ, "show": READ, "blame": READ, "branch": READ, "rev-parse": READ,
    "ls-files": READ, "rev-list": READ, "ls-tree": READ, "cat-file": READ, "for-each-ref": READ,
    "check-ignore": READ, "fetch": READ, "add": CONTROLLED_MUTATION, "commit": CONTROLLED_MUTATION,
    "checkout": CONTEXT_INVALIDATING, "switch": CONTEXT_INVALIDATING, "stash": CONTEXT_INVALIDATING,
    "reset": HIGH_RISK_MUTATION, "clean": HIGH_RISK_MUTATION, "restore": HIGH_RISK_MUTATION,
    "rm": HIGH_RISK_MUTATION, "push": PUBLICATION, "tag": CONTROLLED_MUTATION,
    "merge": INTEGRATION_MUTATION, "rebase": INTEGRATION_MUTATION, "cherry-pick": INTEGRATION_MUTATION,
    "pull": INTEGRATION_MUTATION, "apply": INTEGRATION_MUTATION, "am": INTEGRATION_MUTATION,
}
VERIFICATION_SHELL = re.compile(r"(\bpytest\b|\bunittest\b|\bnpm\s+(run\s+)?test\b|\bplaywright\b|tests[/\\][\w./\\-]*test|\brun-impact-tests\b|\bproject_compatibility\b)", re.I)
TOOLING_SHELL = re.compile(r"(serve_project_board|build_project_status|graphify|check-studio-pro-status|Get-MxAgileCapabilities)", re.I)
WRITE_VERBS = re.compile(r"^(set-content|add-content|out-file|new-item|remove-item|move-item|copy-item|rename-item|rm|mv|cp|del|rmdir|mkdir|touch|tee|sed|truncate)$", re.I)
NULL_REDIRECT = re.compile(r"\d?\s*>\s*&\s*\d\b|\d?\s*>\s*(\$null|/dev/null|nul)\b", re.I)
REDIRECT_TARGET = re.compile(r"(?<![<\d])>>?\s*(\"[^\"]+\"|'[^']+'|[^\s;|&]+)")
HANDOFF_MARKER = re.compile(r"MXAGILE_HANDOFF:\s*(\S+)")
HANDOFF_DIR = ".concord/delegation-handoffs/"


def new_run_id() -> str:
    return f"RUN-{uuid.uuid4().hex[:12]}"


def _persist_event(root: Path, result: dict[str, Any], payload: dict[str, Any], run_id: str) -> None:
    event_type = result.get("event", {}).get("type")
    if not event_type:
        return
    tool_name = str(payload.get("tool_name") or "")
    host = "concord" if "concord" in tool_name.lower() else (
        "studio_pro" if "mendix-studio-pro" in tool_name.lower() else "claude_code")
    verdict = result.get("verdict") or {}
    codes = [item.get("code") for item in verdict.get("must_findings", []) if item.get("code")]
    if not codes and result.get("decision") == "deny" and isinstance(result.get("reason"), str):
        lead = result["reason"].split(":", 1)[0].split("|", 1)[0].strip()
        if re.fullmatch(r"[A-Z0-9_]+", lead):
            codes = [lead]
    if event_type == "child_started":
        handoff = result.get("handoff") or {}
        run_id = handoff.get("run_id") or run_id
        parent_run_id = handoff.get("parent_run_id")
        mission_id = handoff.get("mission_id")
        wave_id = (handoff.get("delivery_context") or {}).get("wave_id")
        capability = handoff.get("capability")
        correlation = {key: value for key, value in {
            "delegation_id": handoff.get("delegation_id"),
            "handoff_reference": result.get("handoff_reference"),
        }.items() if value is not None}
    else:
        parent_run_id = None
        mission_id = verdict.get("mission_id")
        wave_id = verdict.get("wave_id")
        capability = None
        correlation = {}
    try:
        run_events.append_event(
            root, event_type, run_id=run_id, parent_run_id=parent_run_id,
            mission_id=mission_id, wave_id=wave_id, capability=capability,
            actor=tool_name or "claude_code", host=host, correlation=correlation,
            payload={key: value for key, value in {
                "reason_codes": codes, "recovery": result.get("recovery"),
                "operation_class": result.get("operation_class"), "tool_name": tool_name,
                "controlled_recovery": result.get('controlled_recovery'),
                "execution_identity": result.get('execution_identity'),
            }.items() if value is not None},
        )
    except Exception as exc:
        print(f"MxAgile event audit unavailable: {type(exc).__name__}", file=sys.stderr)


def classify_path(root: Path, raw: str) -> str:
    path = Path(raw)
    candidate = (path if path.is_absolute() else root / path).resolve()
    if any(part.casefold() == 'mxagile-runtime-recovery' for part in candidate.parts):
        from runtime_transition_recovery import directory
        store = directory(root)
        if candidate == store or store in candidate.parents:
            return CANONICAL_REPAIR
    try:
        relative = candidate.relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return EXTERNAL_SIDE_EFFECT
    repair_path = relative.casefold() if os.name == 'nt' else relative
    protected_stores = (doctor_repair.STORE, '.mxagile/state/runs/bounded-authorizations', '.git',
                        '.mxagile/state/runs/head-transition.json', '.mxagile/state/runs/head-transition-checkpoint.json')
    if any(repair_path == store or repair_path.startswith(store + '/') for store in protected_stores):
        return CANONICAL_REPAIR
    for prefixes, op_class in PATH_CLASSES:
        if any(relative == prefix or relative.startswith(prefix) for prefix in prefixes):
            return op_class
    return IMPLEMENTATION_WRITE


@dataclass(frozen=True)
class HostBoundaryEvidence:
    """Trusted in-process host evidence, never reconstructed from agent tool_input.

    A dispatch classifier must verify the discovered inner operation's complete argument
    contract. Child attestation must confirm actual host tool restrictions and run binding.
    The stdin hook has neither source today and therefore supplies no evidence.
    """
    classify_dispatch: Callable[[str, dict[str, Any]], str | None] | None = None
    attest_diagnostic_child: Callable[[dict[str, Any], dict[str, Any]], bool] | None = None
    classify_resource_ownership: Callable[[dict[str, Any]], str | None] | None = None
    # The provider must verify runtime role and exact call binding independently of stdin.
    attest_execution_identity: Callable[[Any], Any] | None = None
    authorize_main_commit: Callable[[dict[str, Any], Any], Any] | None = None
    # Explicit user publication witness for one exact prepared MAIN_PUSH scope.
    authorize_push: Callable[[dict[str, Any], Any], Any] | None = None
    attest_push_execution_context: Callable[[Any], Any] | None = None
    authorize_runtime_repair: Callable[[dict[str, Any], Any], Any] | None = None


OWNED_RESOURCES_PATH = ".mxagile/state/runs/owned-resources.json"
RESOURCE_OWNERSHIP_CLASSES = {
    "SESSION_OWNED_PROCESS",
    "FRAMEWORK_OWNED_EPHEMERAL",
    "CONSUMER_OWNED",
    "USER_OWNED",
    "UNKNOWN",
}


def record_owned_resource(
    root: Path,
    resource_id: str,
    ownership_class: str,
    *,
    command_kind: str = "unknown",
    run_id: str = "",
) -> None:
    """Record a session- or framework-owned ephemeral resource for bounded TaskStop verification (L2)."""
    if (ownership_class not in RESOURCE_OWNERSHIP_CLASSES or not resource_id
            or not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', run_id)):
        return
    try:
        sys.path.insert(0, str(guard.SCRIPTS_DIR))
        from projection_io import atomic_replace, safe_path
        path = safe_path(root.resolve(), OWNED_RESOURCES_PATH)
        safe_path(root.resolve(), ".mxagile/state/runs")
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {"schema_version": 1, "resources": {}}
        if not isinstance(existing, dict) or not isinstance(existing.get("resources"), dict):
            existing = {"schema_version": 1, "resources": {}}
        existing["resources"][str(resource_id)] = {
            "resource_id": str(resource_id),
            "ownership_class": ownership_class,
            "command_kind": command_kind,
            "run_id": run_id,
            "project_root": str(root.resolve()),
        }
        atomic_replace(path, (json.dumps(existing, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    except Exception:
        pass


def classify_resource_ownership(root: Path, tool_input: dict[str, Any], evidence: HostBoundaryEvidence | None = None) -> str:
    """Classify TaskStop target ownership; never apply a blanket TaskStop allowlist (L1, L2)."""
    if evidence and evidence.classify_resource_ownership:
        observed = evidence.classify_resource_ownership(tool_input)
        if observed in RESOURCE_OWNERSHIP_CLASSES:
            return observed
    task_id = str(tool_input.get("task_id") or tool_input.get("shell_id") or tool_input.get("resource_id") or "").strip()
    if not task_id:
        return "UNKNOWN"
    try:
        sys.path.insert(0, str(guard.SCRIPTS_DIR))
        from projection_io import safe_path
        path = safe_path(root.resolve(), OWNED_RESOURCES_PATH)
        if not path.is_file():
            return "UNKNOWN"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        entry = (data.get("resources") or {}).get(task_id) if isinstance(data, dict) and data.get('schema_version') == 1 else None
        active_run = os.environ.get('MXAGILE_RUN_ID', '')
        if (isinstance(entry, dict) and entry.get("project_root") == str(root.resolve())
                and entry.get('resource_id') == task_id and entry.get('run_id') == active_run
                and re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', active_run)):
            cls = entry.get("ownership_class")
            if cls in {'CONSUMER_OWNED', 'USER_OWNED', 'UNKNOWN'}:
                return cls
            # A journal cannot prove that a live PID/task still denotes the captured resource.
            return 'UNKNOWN'
    except Exception:
        pass
    return "UNKNOWN"


SHELL_TOOLS = frozenset({'Bash', 'powershell', 'functions.powershell', 'run_in_terminal'})


def _edit_input(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict) or not set(values) <= {
            'file_path', 'path', 'old_string', 'old_str', 'new_string', 'new_str', 'replace_all'}:
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    normalized = values.copy()
    for alias, canonical in (('path', 'file_path'), ('old_str', 'old_string'), ('new_str', 'new_string')):
        if alias in normalized:
            if canonical in normalized and normalized[canonical] != normalized[alias]:
                raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
            normalized[canonical] = normalized.pop(alias)
    target = normalized.get('file_path')
    if not isinstance(target, str) or not target.strip():
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    if 'replace_all' in normalized and not isinstance(normalized['replace_all'], bool):
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    # Preserve legacy path-only probes; native Edit always carries replacement fields.
    if set(normalized) != {'file_path'} or 'path' in values:
        if (not isinstance(normalized.get('old_string'), str) or not normalized['old_string']
                or not isinstance(normalized.get('new_string'), str)):
            raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    return normalized


def _write_input(root: Path, values: Any) -> dict[str, Any]:
    if not isinstance(values, dict) or not set(values) <= {'file_path', 'path', 'content', 'file_text'}:
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    normalized = values.copy()
    for alias, canonical in (('path', 'file_path'), ('file_text', 'content')):
        if alias in normalized:
            if canonical in normalized and normalized[canonical] != normalized[alias]:
                raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
            normalized[canonical] = normalized.pop(alias)
    target = normalized.get('file_path')
    if not isinstance(target, str) or not target.strip() or '\x00' in target:
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    # Preserve legacy path-only probes; native Write must expose its complete candidate.
    if set(values) != {'file_path'} and not isinstance(normalized.get('content'), str):
        raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE')
    # Native aliases expose project-scoped candidates, not external-write authority.
    if 'path' in values or 'file_text' in values:
        try:
            path = Path(target)
            candidate = (path if path.is_absolute() else root / path).resolve()
        except (OSError, ValueError):
            raise ValueError('CANDIDATE_MUTATION_UNAPPLICABLE') from None
        if not candidate.is_relative_to(root.resolve()):
            raise ValueError('CANDIDATE_TARGET_OUTSIDE_PROJECT')
    return normalized


def _mutation_input(root: Path, tool: str, values: Any) -> dict[str, Any]:
    if tool == 'Write':
        return _write_input(root, values)
    if tool == 'Edit':
        return _edit_input(values)
    return values or {}


def classify_tool_call(root: Path, payload: dict[str, Any], evidence: HostBoundaryEvidence | None = None) -> tuple[str, str]:
    tool = str(payload.get("tool_name") or "")
    tool_input = _mutation_input(root, tool, payload.get('tool_input'))
    if tool in {"Read", "Glob", "Grep", "LS", "WebFetch", "WebSearch", "TodoWrite", "TaskOutput"}:
        return READ, tool
    if tool == "TaskStop":
        ownership = classify_resource_ownership(root, tool_input, evidence)
        if ownership in {"FRAMEWORK_OWNED_EPHEMERAL", "SESSION_OWNED_PROCESS"}:
            return TOOLING_SERVICE, f"TASKSTOP_OWNED:{ownership}"
        return HIGH_RISK_MUTATION, f"TASKSTOP_UNOWNED:{ownership}"
    if tool in {"Write", "Edit", "MultiEdit", "NotebookEdit"}:
        target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        return (classify_path(root, target) if target else IMPLEMENTATION_WRITE), target
    if tool in {"Task", "Agent"}:
        return CHILD_SPAWN, str(tool_input.get("subagent_type") or "")
    if tool.startswith("mcp__"):
        server, _, operation = tool[len("mcp__"):].partition("__")
        # Dispatchers require inner-operation evidence; a claimed read_only flag is not evidence.
        if operation in {'concord_invoke', 'execute_handler'}:
            if evidence and evidence.classify_dispatch:
                classification = evidence.classify_dispatch(tool, tool_input)
                if classification == READ:
                    return READ, 'DISPATCH_READ_CONTRACT_CONFIRMED'
                if classification in ENFORCED:
                    return classification, 'DISPATCH_OPERATION_CONFIRMED'
            return IMPLEMENTATION_WRITE, 'DISPATCH_OPERATION_NOT_OBSERVABLE'
        return (READ if READ_VERB.search(operation) and not MUTATION_VERB.search(operation) else IMPLEMENTATION_WRITE), tool
    if tool in SHELL_TOOLS:
        command = str(tool_input.get("command") or "")
        return classify_shell(root, command), command
    # Unknown host tools are not assumed harmless.
    return IMPLEMENTATION_WRITE, tool


def _strip(token: str) -> str:
    return token.strip().strip("\"'")


def _shell_tokens(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=False, punctuation_chars=';&|<>\n')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    lexer.commenters = ''
    return list(lexer)


def _sed_read_only(args: list[str]) -> bool:
    scripts = []
    index = 0
    while index < len(args):
        value = args[index]
        if value in {'-n', '-E', '-r', '--quiet', '--silent', '--regexp-extended'}:
            index += 1
            continue
        if value in {'-e', '--expression'}:
            index += 1
            if index >= len(args):
                return False
            scripts.append(args[index])
        elif value.startswith('-'):
            return False
        elif not scripts:
            scripts.append(value)
        index += 1
    # Script files, e/w commands and substitution execution/write flags are not stdout-only.
    return bool(scripts) and all(
        re.fullmatch(r'(?:\d+(?:,\d+)?|\$)?p', script)
        or re.fullmatch(r's(?P<d>[^\\\w\s])(?:\\.|(?!(?P=d)).)*(?P=d)(?:\\.|(?!(?P=d)).)*(?P=d)[gp0-9]*', script)
        for script in scripts
    )


def _compatibility_reader(root: Path, args: list[str], script_index: int) -> bool:
    if (args[:script_index] not in ([], ['-B']) or not Path(args[script_index]).is_absolute()
            or Path(args[script_index]).resolve() != root / '.mxagile/tools/project_compatibility.py'):
        return False
    tail = args[script_index + 1:]
    if not tail:
        return False
    command, selectors = tail[0], tail[1:]
    options = {
        'doctor': {'--diagnostic-id', '--category'}, 'contract-snapshot': set(),
        'resync-preflight': {'--mission-id', '--wave', '--phase'},
        'validate-write': {'--target-path', '--candidate-file'},
        'delivery-preflight': {'--require-capability'}, 'migrate': set(),
        'resolve': set(), 'auxiliary': {'--auxiliary-request'},
    }
    if command not in options:
        return False
    switches = {'--blocking-only'} if command == 'doctor' else {'--dry-run'} if command in {'migrate', 'resolve', 'auxiliary'} else set()
    present = [value for value in selectors if value in switches]
    if len(present) != len(set(present)) or (command in {'resolve', 'auxiliary'} and '--dry-run' not in present):
        return False
    values = [value for value in selectors if value not in switches]
    pairs = dict(zip(values[::2], values[1::2]))
    if (len(values) % 2 or len(pairs) * 2 != len(values)
            or not set(pairs) <= options[command] | {'--project-root', '--format'}
            or '--project-root' not in pairs or not Path(pairs['--project-root']).is_absolute()
            or Path(pairs['--project-root']).resolve() != root
            or pairs.get('--format', 'human') not in {'human', 'json'}):
        return False
    if command == 'validate-write':
        if not {'--target-path', '--candidate-file'} <= set(pairs):
            return False
        candidate = Path(pairs['--candidate-file'])
        if not candidate.is_absolute() or not candidate.resolve().is_relative_to(root):
            return False
    return command != 'auxiliary' or '--auxiliary-request' in pairs


def _classify_segment(root: Path, segment: str) -> str:
    text = NULL_REDIRECT.sub(' ', segment).strip()
    if not text:
        return READ
    raw_tokens = _shell_tokens(text)
    tokens = [_strip(token) for token in raw_tokens]
    head = tokens[0].lower().replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe') if tokens else ''
    args = tokens[1:]
    if any('save-mxagileroutingdecision.ps1' in value.lower() for value in [head, *args]):
        return IMPLEMENTATION_WRITE  # Only the exact whole-command, pinned writer is non-model.
    if (head == 'resolve-mxagilemxcli.ps1' or (head in {'pwsh', 'powershell'}
            and any('resolve-mxagilemxcli.ps1' in value.lower() for value in args))):
        return IMPLEMENTATION_WRITE  # Only the exact whole-command reader is read-safe.
    targets = [tokens[index + 1] for index, token in enumerate(raw_tokens[:-1]) if '>' in token and all(char in ';&|<>' for char in token)]
    if targets:
        return max((classify_path(root, target) for target in targets), key=_SEVERITY.index)
    if any('>' in token and all(char in ';&|<>' for char in token) for token in raw_tokens):
        return IMPLEMENTATION_WRITE
    if head == 'sed':
        return READ if _sed_read_only(args) else IMPLEMENTATION_WRITE
    if head == 'mxcli':
        rest = args[:]
        while len(rest) >= 2 and rest[0] in {'-p', '--project'}:
            rest = rest[2:]
        command = rest[0].lower() if rest else ''
        if (rest[:2] in (['git', 'note'], ['git', 'doctor'])
                and not any(a.split('=', 1)[0] in {'--write', '--force', '--fix', '--push', '--output', '-o'} for a in rest)):
            return READ
        if command in {'help', 'syntax', 'version', '--version', '--help', '-h', 'lint'} and not any(a.split('=', 1)[0] in {'--output', '-o', '--apply', '--fix', '--write', '--execute'} for a in rest):
            return READ
        return IMPLEMENTATION_WRITE
    if head == 'git':
        rest = args[:]
        while rest and rest[0] in {'-C', '-c'}:
            rest = rest[2:]
        subcommand = next((token for token in rest if not token.startswith('-')), '').lower()
        if subcommand == 'ls-remote':
            return UPDATE_DISCOVERY
        if subcommand == 'notes':
            notes = rest[rest.index('notes') + 1:]
            while notes and notes[0].startswith('--ref'):
                option = notes.pop(0)
                if option == '--ref' and notes:
                    notes.pop(0)
            if not notes or notes[0] in {'show', 'list', 'get-ref', '--help', '-h'}:
                return READ
        if subcommand == 'branch' and any(a not in {'branch', '--list', '-l', '--show-current', '-a', '-r', '-v', '-vv'} for a in rest):
            return HIGH_RISK_MUTATION
        return GIT_CLASSES.get(subcommand, HIGH_RISK_MUTATION)
    scripts = [a.replace('\\', '/').rsplit('/', 1)[-1] for a in args if a.endswith('.py')]
    if (head == 'git_index_integrity.py' or (head in {'python', 'python3', 'py'}
            and any('git_index_integrity.py' in value.lower() for value in args))):
        return IMPLEMENTATION_WRITE  # Only the exact whole-command reader is read-safe.
    if head in {'python', 'python3', 'py'} and 'doctor_repair.py' in scripts:
        index = next(i for i, a in enumerate(args) if a.replace('\\', '/').rsplit('/', 1)[-1] == 'doctor_repair.py')
        if (all(a == '-B' for a in args[:index]) and len(args[index + 1:]) == 3
                and args[index + 1:index + 3] == ['status', '--project-root']
                and Path(args[index]).is_absolute()
                and Path(args[index]).resolve() == root / '.mxagile/tools/control-plane/doctor_repair.py'
                and Path(args[index + 3]).is_absolute() and Path(args[index + 3]).resolve() == root):
            return READ
        return CANONICAL_REPAIR
    if head in {'python', 'python3', 'py'} and 'commit_finalization.py' in scripts:
        tail = _finalization_arguments(root, [head, *args])
        if tail is not None:
            import commit_finalization
            try:
                request = commit_finalization.parse(tail)
                if request.project_root.resolve() == root and request.action in {'status', 'checkpoint-preflight'}:
                    return READ
            except SystemExit:
                pass
        return BOUND_HEAD_TRANSITION
    if head in {'python', 'python3', 'py'} and 'head_transition.py' in scripts:
        return BOUND_HEAD_TRANSITION
    if head in {'python', 'python3', 'py'} and 'dependency_health.py' in scripts:
        return UPDATE_DISCOVERY
    if head in {'pwsh', 'powershell'} and len(args) >= 3 and [a.lower() for a in args[:2]] == ['-noprofile', '-file']:
        script = Path(args[2])
        tail = args[3:]
        if (script.is_absolute() and script.resolve() == root / '.mxagile/tools/Get-MxAgileCapabilities.ps1'
                and tail.count('-ResolveOperatingMode') == 1):
            selectors = [a for a in tail if a != '-ResolveOperatingMode']
            pairs = dict(zip(selectors[::2], selectors[1::2]))
            if (len(selectors) % 2 == 0 and len(pairs) * 2 == len(selectors)
                    and set(pairs) <= {'-ProjectRoot', '-Format', '-StudioProProjectPath'}
                    and pairs.get('-Format') == 'json'
                    and Path(pairs.get('-ProjectRoot', str(root))).resolve() == root
                    and ('-StudioProProjectPath' not in pairs or (
                        Path(pairs['-StudioProProjectPath']).is_absolute()
                        and Path(pairs['-StudioProProjectPath']).resolve().is_relative_to(root)))):
                return READ
    if head in {'python', 'python3', 'py'} and 'framework_update_recovery.py' in scripts:
        index = next(i for i, a in enumerate(args) if a.replace('\\', '/').rsplit('/', 1)[-1] == 'framework_update_recovery.py')
        return UPDATE_DISCOVERY if args[index + 1:index + 2] in (['check'], ['preflight']) else UPDATE_RECOVERY
    if head in {'python', 'python3', 'py'} and 'project_compatibility.py' in scripts:
        script_index = next(i for i, a in enumerate(args) if a.replace('\\', '/').rsplit('/', 1)[-1] == 'project_compatibility.py')
        subcommand = args[script_index + 1:script_index + 2]
        if subcommand == ['repair-last-write']:
            return CANONICAL_REPAIR
        if subcommand == ['mission-start']:
            return LIFECYCLE_WRITE
        if _compatibility_reader(root, args, script_index):
            return READ
        if subcommand == ['auxiliary']:
            return AUXILIARY_WRITE
        if subcommand == ['resolve']:
            return HUMAN_RESOLUTION_WRITE
        return IMPLEMENTATION_WRITE
    if head in {'get-mxagilecapabilities.ps1', 'check-studio-pro-status.ps1'}:
        return READ
    if FRAMEWORK_SHELL.search(text):
        return FRAMEWORK_WRITE
    if MUTATING_SHELL.search(text):
        return IMPLEMENTATION_WRITE
    if VERIFICATION_SHELL.search(text):
        return VERIFICATION
    if TOOLING_SHELL.search(text):
        return TOOLING_SERVICE
    if WRITE_VERBS.match(head):
        operands = [token for token in args if not token.startswith('-')]
        return max((classify_path(root, target) for target in operands), key=_SEVERITY.index, default=IMPLEMENTATION_WRITE)
    if head in {'cat', 'head', 'tail', 'grep', 'rg', 'ls', 'pwd', 'echo', 'printf', 'get-content', 'get-childitem', 'select-object', 'select-string', 'get-location', 'test-path'}:
        return READ
    return IMPLEMENTATION_WRITE


# Exact existing non-ResolveRecipe script contract, normalized only for Git EOL filtering.
_MXCLI_RESOLVER_SHA256 = '85a969502f9a293189966f57f5e3d48dc8ac3814438f946f0018277d0e28bb98'


def _mxcli_resolver_reader(root: Path, command: str) -> bool:
    if any(char in command for char in ('$','`','\r','\n')):
        return False
    try:
        tokens = [_strip(token) for token in _shell_tokens(command)]
        if (len(tokens) != 8 or tokens[:3] != ['pwsh', '-NoProfile', '-File']
                or tokens[4] != '-ProjectRoot' or tokens[6:] != ['-ConfiguredPath', 'mxcli.exe']):
            return False
        script, project = Path(tokens[3]), Path(tokens[5])
        if (not script.is_absolute() or not project.is_absolute() or project.resolve() != root
                or script.resolve() != root / '.mxagile/tools/Resolve-MxAgileMxcli.ps1'):
            return False
        from projection_io import safe_path
        installed = safe_path(root, '.mxagile/tools/Resolve-MxAgileMxcli.ps1')
        return (installed.is_file() and hashlib.sha256(installed.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                == _MXCLI_RESOLVER_SHA256)
    except (OSError, ValueError):
        return False


def _git_index_reader(root: Path, command: str) -> bool:
    if any(char in command for char in ('$', '`', '\r', '\n')):
        return False
    try:
        tokens = [_strip(token) for token in _shell_tokens(command)]
        if not tokens or tokens.pop(0) != 'python':
            return False
        if tokens[:1] == ['-B']:
            tokens.pop(0)
        if len(tokens) != 3 or tokens[1] != '--project-root':
            return False
        script, project = Path(tokens[0]), Path(tokens[2])
        if (not script.is_absolute() or not project.is_absolute() or project.resolve() != root
                or script.resolve() != root / '.mxagile/tools/git_index_integrity.py'):
            return False
        from projection_io import safe_path
        installed = safe_path(root, '.mxagile/tools/git_index_integrity.py')
        core = json.loads(safe_path(root, '.mxagile/state/core-provenance.json').read_bytes())
        if (not isinstance(core, dict) or core.get('schema_version') != '1'
                or not re.fullmatch(r'[0-9a-f]{40}', str(core.get('commit') or ''))):
            return False
        expected = core.get('recovery_tools')
        digest = expected.get('git_index_integrity.py') if isinstance(expected, dict) else None
        return (isinstance(digest, str) and bool(re.fullmatch(r'[0-9a-f]{64}', digest))
                and installed.is_file() and hashlib.sha256(installed.read_bytes()).hexdigest() == digest)
    except (OSError, ValueError):
        return False


# These exact producer/dependency bytes define the routing-only side effects, not an authorization grant.
_ROUTING_WRITER_PRODUCERS = {
    'Save-MxAgileRoutingDecision.ps1': 'a6dfbec0f35097a78804a2bd5c76b66bff93a16cf3c910aaa56188f98c7e34d8',
    'Read-MxAgileEpochCheckpoint.ps1': '8a1b6c143ea34b93f016e65a3e28762262a84bcc31560fd5d07f6b11c7c8fd8a',
}


def _routing_decision_writer(root: Path, command: str) -> bool:
    if any(char in command for char in ('$', '`', '\r', '\n')):
        return False
    try:
        tokens = [_strip(token) for token in _shell_tokens(command)]
        if (len(tokens) != 8 or tokens[:3] != ['pwsh', '-NoProfile', '-File']
                or tokens[4] != '-ProjectRoot' or tokens[6] != '-InputFile'):
            return False
        script, project, input_file = (Path(tokens[index]) for index in (3, 5, 7))
        if (any(not path.is_absolute() or '..' in path.parts for path in (script, project, input_file))
                or project.resolve() != root
                or script.resolve() != root / '.mxagile/tools/Save-MxAgileRoutingDecision.ps1'):
            return False
        relative_input = input_file.relative_to(root).as_posix()
        if not relative_input.startswith('.concord/scratch/') or input_file.suffix != '.json':
            return False
        from projection_io import safe_path
        for name, digest in _ROUTING_WRITER_PRODUCERS.items():
            installed = safe_path(root, '.mxagile/tools/' + name)
            if (not installed.is_file()
                    or hashlib.sha256(installed.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != digest):
                return False
        metadata = json.loads(safe_path(root, relative_input).read_text(encoding='utf-8-sig'))
        if not isinstance(metadata, dict) or not re.fullmatch(r'ROUTE-[A-Za-z0-9._-]+', str(metadata.get('decision_id') or '')):
            return False
        # The pinned writer validates content/mission; protect every path it follows or replaces from reparse escape.
        safe_path(root, '.concord/routing-decisions/' + metadata['decision_id'] + '.json')
        for checkpoint in ('.concord/context-epoch.yaml', 'planning/lifecycle/context-epoch.yaml'):
            safe_path(root, checkpoint)
        references = metadata.get('references')
        if not isinstance(references, list):
            return False
        for reference in references:
            if not isinstance(reference, dict) or not isinstance(reference.get('path'), str):
                return False
            safe_path(root, reference['path'].replace('\\', '/'))
        return True
    except (OSError, ValueError):
        return False


# Observed project-declared mxcli 0.35.0 producer; not a caller-supplied integrity claim.
_MXCLI_MODEL_READER_SHA256 = '63328321714e100789c6701e8317eb2671b5fbaf16eb6c342861d009dc3a1feb'


def _mxcli_model_reader(root: Path, command: str) -> bool:
    """Only literal stdout model reads from this exact executable and root MPR."""
    text = command.strip(' \t')
    if not (text.startswith('& ') or text.startswith('&\t')):
        return False
    text = text[1:].lstrip(' \t')
    if any(char in text for char in ('$','`','\r','\n',';','&','|','<','>','(',')','{','}','[',']','*','?','#')):
        return False
    try:
        raw = _shell_tokens(text)
        if any(not re.fullmatch(r'''"[^"]+"|'[^']+'|[^\s"']+''', token) for token in raw):
            return False
        tokens = [token[1:-1] if token[0] in {'"', "'"} else token for token in raw]
        if len(tokens) not in {5, 6} or tokens[1] not in {'show', 'describe'} or tokens[2] != '-p':
            return False
        selector, names = tokens[4], tokens[5:]
        simple = r'[A-Za-z_][A-Za-z0-9_]*'
        qualified = simple + r'\.' + simple
        if tokens[1] == 'show':
            if selector == 'modules':
                if names:
                    return False
            elif selector not in {'entities', 'pages', 'microflows', 'nanoflows'} or (
                    names and not re.fullmatch(simple, names[0])):
                return False
        elif selector == 'appsecurity':
            if names not in ([], ['AppSecurity']):
                return False
        else:
            shape = (simple if selector in {'module', 'userrole', 'navigation'} else
                     qualified if selector in {'entity', 'page', 'microflow', 'nanoflow', 'modulerole'} else None)
            if shape is None or len(names) != 1 or not re.fullmatch(shape, names[0]):
                return False
        executable, model = Path(tokens[0]), Path(tokens[3])
        if (not root.is_absolute() or any(not path.is_absolute() or '..' in path.parts
                                        for path in (root, executable, model))
                or executable != root / 'mxcli.exe' or model.parent != root or model.suffix != '.mpr'):
            return False
        from projection_io import safe_path
        safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
        executable = safe_path(root, 'mxcli.exe')
        model = safe_path(root, model.name)
        if not executable.is_file() or not model.is_file():
            return False
        # This producer reads external model units and materializes only derived .mxcli caches.
        # Protect their existing descendants too, not just the explicit executable/MPR paths.
        pending = ['mprcontents', '.mxcli']
        while pending:
            relative = pending.pop()
            path = safe_path(root, relative)
            if path.exists():
                if path.is_dir():
                    pending.extend(child.relative_to(root).as_posix() for child in path.iterdir())
                elif relative in {'mprcontents', '.mxcli'} or not path.is_file():
                    return False
        digest = hashlib.sha256()
        with executable.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        return digest.hexdigest() == _MXCLI_MODEL_READER_SHA256
    except (OSError, ValueError):
        return False


def classify_shell(root: Path, command: str) -> str:
    """Quote-aware chains; unparsed shell execution and redirects fail closed."""
    if '$(' in command or '`' in command or '<(' in command or '>(' in command:
        return IMPLEMENTATION_WRITE
    if (_mxcli_resolver_reader(root, command) or _git_index_reader(root, command)
            or _mxcli_model_reader(root, command)):
        return READ
    if _routing_decision_writer(root, command):
        # Strongest existing class: derived routing record plus active Epoch artifact-reference append.
        return LIFECYCLE_WRITE
    try:
        segments = []
        current = []
        for token in _shell_tokens(command):
            if token and all(char in ';&|\n' for char in token):
                segments.append(' '.join(current))
                current = []
            else:
                current.append(token)
        segments.append(' '.join(current))
        classes = [_classify_segment(root, segment) for segment in segments]
        if len(segments) > 1 and any(item in {UPDATE_DISCOVERY, UPDATE_RECOVERY} for item in classes):
            return UPDATE_RECOVERY
        return max(classes, key=_SEVERITY.index, default=READ)
    except ValueError:
        return IMPLEMENTATION_WRITE


def _commit_critical_operation(payload: dict[str, Any]) -> str | None:
    arguments = payload.get('tool_input')
    if not isinstance(arguments, dict) or not isinstance(arguments.get('command'), str):
        return None
    command = arguments['command']
    try:
        segments, current = [], []
        for token in _shell_tokens(command):
            if token and all(char in ';&|<>\n' for char in token):
                segments.append(current)
                current = []
            else:
                current.append(_strip(token))
        segments.append(current)
        operations = set()
        for tokens in segments:
            if not tokens:
                continue
            program = tokens[0].lower().replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe')
            args = tokens[1:]
            if program in {'git', 'mxcli'}:
                while args and args[0].startswith('-'):
                    option = args.pop(0)
                    if option in {'-C', '-c', '-p', '--project', '--git-dir', '--work-tree'} and args:
                        args.pop(0)
                if program == 'mxcli':
                    if args[:1] != ['git']:
                        continue
                    args = args[1:]
                verb = args[0].lower() if args else ''
                flags = {arg.split('=', 1)[0] for arg in args if arg.startswith('-')}
                if verb == 'push' or (program == 'mxcli' and verb == 'commit' and '--push' in flags):
                    operations.add('PUSH')
                elif verb == 'commit':
                    operations.add('COMMIT')
                elif program == 'mxcli' and ((verb == 'note' and flags & {'--write', '--force'})
                                            or (verb == 'doctor' and '--fix' in flags)):
                    operations.add('COMMIT_METADATA')
                elif program == 'git' and verb == 'notes':
                    notes = args[1:]
                    while notes and notes[0].startswith('--ref'):
                        option = notes.pop(0)
                        if option == '--ref' and notes:
                            notes.pop(0)
                    if notes and notes[0] not in {'show', 'list', 'get-ref', '--help', '-h'}:
                        operations.add('COMMIT_METADATA')
                elif program == 'git' and verb not in {*GIT_CLASSES, 'ls-remote', 'notes', '--help'}:
                    # An unknown Git verb can be a commit-producing alias or plumbing command.
                    operations.add('COMMIT')
            elif program in {'pwsh', 'powershell'}:
                if (any(arg.replace('\\', '/').rsplit('/', 1)[-1] == 'Write-MxAgileEpochCheckpoint.ps1' for arg in args)
                        and any(arg.lower() == '-finalizationid' for arg in args)):
                    operations.add('COMMIT_METADATA')
            elif program in {'python', 'python3', 'py'}:
                for index, arg in enumerate(args):
                    script = arg.replace('\\', '/').rsplit('/', 1)[-1]
                    tail = args[index + 1:]
                    if (script == 'head_transition.py' and any(action in tail for action in ('commit', 'repair-runtime'))
                            or script == 'commit_finalization.py' and any(action in tail for action in ('prepare', 'execute', 'resume', 'resume-product', 'abort-product', 'cancel'))):
                        operations.add('COMMIT')
                    elif script == 'commit_finalization.py' and 'repair-metadata' in tail:
                        operations.add('COMMIT_METADATA')
                    elif script == 'mendix_commit_metadata.py' and any(a in {'complete', 'recover', 'push'} for a in tail):
                        operations.add('PUSH' if 'push' in tail else 'COMMIT_METADATA')
        return next((op for op in ('PUSH', 'COMMIT', 'COMMIT_METADATA') if op in operations), None)
    except (ValueError, TypeError):
        return None


def _blocking(verdict: dict[str, Any]) -> tuple[str, str | None]:
    codes = [f["code"] for f in verdict["must_findings"]]
    recovery = (verdict.get('recovery_plan') or {}).get('primary_next_action')
    return ", ".join(codes) or verdict["verdict"], recovery


def _native_diagnostic_constraints(root, handoff, payload):
    """Claude's selected named-agent definition restricts tools without a nonexistent host callback."""
    if not (os.environ.get('CLAUDECODE') or os.environ.get('MXAGILE_HARNESS') == 'claude_code'):
        return False
    if handoff.get('agent_type') != 'mxagile-diagnostic-agent' or handoff.get('delegation_class') != 'READ_ONLY_DIAGNOSTIC':
        return False
    if (handoff.get('mutation_allowed') is not False or handoff.get('mission_id') is not None
            or (handoff.get('delivery_context') or {}).get('wave_id') is not None
            or handoff.get('authority_references') or handoff.get('authorization_reference') is not None
            or any(handoff.get(key) != 'none' for key in ('delivery_authority', 'lifecycle_authority', 'publication_authority'))):
        return False
    path = guard._safe_project_file(root, '.claude/agents/mxagile-diagnostic-agent.md')
    if path is None or not path.is_file():
        return False
    match = re.match(r'\A---\r?\n([\s\S]*?)\r?\n---\r?\n', path.read_text(encoding='utf-8'))
    if not match:
        return False
    definition = guard.yaml.safe_load(match.group(1))
    model = handoff.get('model_resolution', {}).get('resolved_model')
    if any(payload.get('tool_input', {}).get(key) is not None for key in ('tools', 'allowed_tools', 'permission_mode', 'isolation')):
        return False
    if (not isinstance(definition, dict) or set(definition) != {'name', 'model', 'tools', 'description'}
            or definition.get('name') != handoff['agent_type']
            or set(definition.get('tools', [])) != {'Read', 'Glob', 'Grep'}
            or payload.get('tool_input', {}).get('model') != model):
        return False
    adapter = guard._safe_project_file(root, '.mxagile/adapters/claude/agent-delegation.yaml')
    if adapter is None or not adapter.is_file():
        return False
    mapping = guard.yaml.safe_load(adapter.read_text(encoding='utf-8')).get('delegation', {}).get('profiles', {})
    e = handoff.get('model_resolution', {}).get('escalation') or {}
    if definition.get('model') != mapping.get('MID') or model != mapping.get(e.get('resolved_child_profile')):
        return False
    ranks = {'LIGHT': 0, 'MID': 1, 'HIGH': 2}
    if (e.get('main_profile') not in ranks or e.get('resolved_child_profile') not in ranks
            or handoff.get('model_profile') != e.get('resolved_child_profile') or e.get('decision') not in {'allowed', 'limited'}):
        return False
    if ranks[e['resolved_child_profile']] > ranks[e['main_profile']]:
        return False  # This autonomous diagnostic path never grants escalation authority.
    paths = set(handoff['scope']['paths'])
    return (paths == {item['path'] for item in handoff['source_fingerprints']}
            == {item['path'] for item in handoff['input_sources']} == set(handoff['artifact_paths']))


def _spawn_decision(facts: guard.ProjectFacts, payload: dict[str, Any], run_id: str, evidence: HostBoundaryEvidence | None = None) -> dict[str, Any]:
    tool_input = payload.get("tool_input") or {}
    agent_type = str(tool_input.get("subagent_type") or "")
    marker = HANDOFF_MARKER.search(str(tool_input.get("prompt") or ""))
    if not marker:
        return {"decision": "deny", "reason": "CHILD_HANDOFF_MISSING: write/verification children need MXAGILE_HANDOFF:<path>", "recovery": "inspect"}
    handoff_path = guard._safe_project_file(facts.root, marker.group(1))
    if handoff_path is None or not handoff_path.is_file():
        return {"decision": "deny", "reason": "CHILD_HANDOFF_UNAVAILABLE", "recovery": "inspect"}
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    canonical = f"{HANDOFF_DIR}{handoff.get('delegation_id')}.json"
    if marker.group(1).replace("\\", "/") != canonical:
        # Save-MxAgileDelegationResult reads this exact path, which makes acceptance mandatory.
        return {"decision": "deny", "reason": f"CHILD_HANDOFF_NOT_CANONICAL: expected {canonical}", "recovery": "inspect"}
    if handoff.get("agent_type") != agent_type:
        return {"decision": "deny", "reason": "CHILD_AGENT_TYPE_MISMATCH", "recovery": "inspect"}
    if handoff.get('capability') == 'read_only_diagnostic':
        from framework_update_recovery import require_restarted
        require_restarted(facts.root)
        schema = json.loads((facts.root / '.mxagile' / 'schemas' / 'delegation-handoff.schema.json').read_text(encoding='utf-8'))
        context = handoff.get('delivery_context') or {}
        tools = handoff.get('allowed_tools') or []
        valid = (
            not list(guard.Draft7Validator(schema).iter_errors(handoff))
            and handoff.get('schema_version') == '1.4'
            and (handoff.get('parent_run_id') == run_id or
                 (not os.environ.get('MXAGILE_RUN_ID') and re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', handoff.get('parent_run_id') or '')
                  and _native_diagnostic_constraints(facts.root, handoff, payload)))
            and bool(handoff.get('scope', {}).get('paths'))
            and all(guard._safe_project_file(facts.root, path) is not None for path in handoff['scope']['paths'])
            and Path(context.get('project_root') or '').resolve() == facts.root.resolve()
            and bool(tools) and set(handoff.get('required_tools', [])) <= set(tools)
            and all(tool not in {'Bash', 'Task', 'Agent', 'TodoWrite'} and classify_tool_call(facts.root, {'tool_name': tool, 'tool_input': {}}, evidence)[0] == READ for tool in tools)
            and context.get('authorization') == 'read_only'
            and context.get('commit_expectation') == 'no_commit'
            and not any(context.get(key) for key in ('write_scope', 'output_artifacts', 'evidence_destinations'))
            and not handoff.get('write_classes') and handoff.get('evidence_destination') is None
            and {'ALL_WRITES', 'ACCEPTANCE', 'DELIVERY_AUTHORIZATION'} <= set(handoff.get('forbidden_mutations', []))
            and handoff.get('output_contract') == 'diagnostic-findings/1'
            and not guard._verify_source_fingerprints(facts, handoff.get('source_fingerprints'))
        )
        if not valid:
            return {'decision': 'deny', 'reason': 'DIAGNOSTIC_HANDOFF_INVALID', 'recovery': 'inspect'}
        host_attested = bool(evidence and evidence.attest_diagnostic_child and evidence.attest_diagnostic_child(handoff, payload))
        if not host_attested and not _native_diagnostic_constraints(facts.root, handoff, payload):
            return {'decision': 'deny', 'reason': 'DIAGNOSTIC_TOOL_CONSTRAINT_NOT_OBSERVABLE', 'recovery': 'inspect'}
        return {'decision': 'allow', 'reason': 'READ_ONLY_DIAGNOSTIC_HOST_CONFIRMED' if host_attested else 'READ_ONLY_DIAGNOSTIC_NATIVE_CONSTRAINTS',
                'handoff': handoff, 'handoff_reference': canonical}
    request = {
        "request_id": handoff.get("run_id") or run_id,
        "run_id": handoff.get("run_id") or run_id,
        "gate_type": "delegation",
        "mission_id": handoff.get("mission_id"),
        "wave_id": (handoff.get("delivery_context") or {}).get("wave_id"),
        "route_decision_reference": handoff.get("route_decision_reference"),
        "handoff": handoff,
        "authorization": {"status": "confirmed", "reference": handoff["authorization_reference"]} if handoff.get("authorization_reference") else {},
        "observations": {**(handoff.get("parent_observations") or {}), "spawn_tool_visible": True},
    }
    verdict = guard.can_delegate(facts, request)
    if verdict["verdict"] == "pass":
        return {"decision": "allow", "reason": "can_delegate pass", "verdict": verdict,
            "handoff": handoff, "handoff_reference": canonical}
    reason, recovery = _blocking(verdict)
    return {"decision": "deny", "reason": reason, "recovery": recovery, "verdict": verdict,
            "handoff": handoff, "handoff_reference": canonical}


def _controlled_update(facts, payload):
    if payload.get('tool_name') != 'Bash':
        return None
    command = str((payload.get('tool_input') or {}).get('command') or '')
    if any(marker in command for marker in ('$(', '`', '<(', '>(')):
        return None
    tokens = _shell_tokens(command)
    if any(token and all(char in ';&|<>\n' for char in token) for token in tokens):
        return None
    args = [_strip(token) for token in tokens]
    if not args:
        return None
    program = args.pop(0).lower().replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe')
    from framework_update_recovery import controlled_call, validate_source
    if program == 'git':
        if args[:1] != ['ls-remote']:
            return None
        values = args[1:]
        if values[:1] in (['--refs'], ['--heads']):
            values = values[1:]
        if len(values) != 2:
            return None
        validate_source(facts.root, *values)
        return 'update_discovery'
    if program not in {'python', 'python3', 'py'}:
        return None
    if args[:1] == ['-B']:
        args = args[1:]
    tools = facts.root / '.mxagile/tools'
    if not args or not Path(args[0]).is_absolute() or Path(args[0]).resolve() not in {
            tools / 'framework_update_recovery.py', tools / 'dependency_health.py'}:
        return None
    from projection_io import recovery_tools_mismatch
    expected = facts.core_provenance.get('recovery_tools')
    if not isinstance(expected, dict) or recovery_tools_mismatch(facts.root, expected):
        return None
    if Path(args[0]).name == 'dependency_health.py':
        from dependency_health import controlled_call as dependency_call
        return dependency_call(facts.root, args[1:])
    return controlled_call(facts.root, args[1:])


def _finalization_arguments(root, tokens):
    if not tokens or any(token in {';', '&&', '||', '|', '&'} for token in tokens):
        return None
    program = _strip(tokens[0]).lower().replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe')
    args = [_strip(token) for token in tokens[1:]]
    if args[:1] == ['-B']:
        args = args[1:]
    if (program not in {'python', 'python3', 'py'} or not args or not Path(args[0]).is_absolute()
            or Path(args[0]).resolve() != root / '.mxagile/tools/control-plane/commit_finalization.py'):
        return None
    return args[1:]


def _controlled_recovery(facts: guard.ProjectFacts, payload: dict[str, Any], evidence: HostBoundaryEvidence | None = None) -> str | None:
    repair_active = bool(facts.canonical_repair and (
        facts.canonical_repair.get('state') not in doctor_repair.TERMINAL
        or facts.canonical_repair.get('authorization_open')
        or facts.canonical_repair.get('audit_status') == 'UNAVAILABLE'))
    if not repair_active:
        update = _controlled_update(facts, payload)
        if update:
            return update
    shell = payload.get('tool_name')
    if shell not in SHELL_TOOLS or facts.update_transaction_present:
        return None
    command = str((payload.get('tool_input') or {}).get('command') or '')
    if any(marker in command for marker in ('$(', '`', '<(', '>(')):
        return None
    try:
        raw = _shell_tokens(command)
    except ValueError:
        if shell == 'Bash':
            raise  # Preserve the existing Bash parsing boundary.
        return None  # An unparsed native payload cannot be an exact recovery call.
    if shell != 'Bash' and raw[:1] == ['&']:
        raw = raw[1:]
    if any(token and all(char in ';&|<>\n' for char in token) for token in raw):
        return None
    args = [_strip(token) for token in raw]
    if not args:
        return None
    program = args.pop(0).lower().replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe')
    tools = facts.root / '.mxagile' / 'tools'
    # New shell adapters inherit only the exact Doctor repair route, not other recovery authorities.
    if shell != 'Bash':
        runner_args = args[1:] if args[:1] == ['-B'] else args
        if (program not in {'python', 'python3', 'py'} or not runner_args
                or not Path(runner_args[0]).is_absolute()
                or not (Path(runner_args[0]).resolve() == tools / 'control-plane/doctor_repair.py'
                    or (Path(runner_args[0]).resolve() == tools / 'project_compatibility.py'
                        and runner_args[1:2] == ['repair-last-write']))):
            return None
    if repair_active:
        runner_args = args[1:] if args[:1] == ['-B'] else args
        if (program not in {'python', 'python3', 'py'} or not runner_args
                or not Path(runner_args[0]).is_absolute()
                or not (Path(runner_args[0]).resolve() == tools / 'control-plane/doctor_repair.py'
                    or (Path(runner_args[0]).resolve() == tools / 'project_compatibility.py'
                        and runner_args[1:2] == ['repair-last-write']))):
            return None
    action = None
    resolution_request = None
    auxiliary_request = None
    if program in {'python', 'python3', 'py'}:
        if args[:1] == ['-B']:
            args = args[1:]
        if args and Path(args[0]).is_absolute() and Path(args[0]).resolve() == tools / 'control-plane/doctor_repair.py':
            from framework_update_recovery import verify_recovery_tools
            verify_recovery_tools(facts.root, facts.core_provenance)
            return doctor_repair.controlled_call(facts.root, args[1:])
        if args and Path(args[0]).is_absolute() and Path(args[0]).resolve() == tools / 'control-plane/commit_finalization.py':
            from framework_update_recovery import verify_recovery_tools
            verify_recovery_tools(facts.root, facts.core_provenance)
            import commit_finalization
            return commit_finalization.controlled_call(facts.root, args[1:], evidence=evidence, payload=payload)
        if args and Path(args[0]).is_absolute() and Path(args[0]).resolve() == tools / 'control-plane/head_transition.py':
            try:
                from framework_update_recovery import verify_recovery_tools
                verify_recovery_tools(facts.root, facts.core_provenance)
                import head_transition
                return head_transition.controlled_call(facts.root, args[1:], evidence=evidence, payload=payload)
            except (ValueError, OSError, subprocess.SubprocessError):
                return None
        diagnostic = len(args) >= 2 and Path(args[0]).is_absolute() and Path(args[0]).resolve() == tools / 'control-plane/child_contract.py' and args[1] == 'diagnostic-handoff'
        if diagnostic:
            selectors = args[2:]
            if selectors.count('--read-only') != 1:
                return None
            selectors = [item for item in selectors if item != '--read-only']
            pairs = {}
            while selectors:
                key = selectors.pop(0)
                if key in pairs or key not in {'--project-root', '--task', '--source-paths', '--main-profile', '--profile'} or not selectors:
                    return None
                if key == '--source-paths':
                    values = []
                    while selectors and not selectors[0].startswith('--'):
                        values.append(selectors.pop(0))
                    pairs[key] = values
                else:
                    pairs[key] = selectors.pop(0)
            if (not {'--project-root', '--task', '--source-paths', '--main-profile'} <= set(pairs)
                    or not pairs['--task'].strip() or pairs['--main-profile'] not in {'LIGHT', 'MID', 'HIGH'}
                    or pairs.get('--profile', 'MID') not in {'LIGHT', 'MID', 'HIGH'}
                    or not pairs['--source-paths'] or len(pairs['--source-paths']) > 128
                    or any((path := guard._safe_project_file(facts.root, relative)) is None or not path.is_file() for relative in pairs['--source-paths'])):
                return None
            from framework_update_recovery import require_restarted
            require_restarted(facts.root)
            root_arg = pairs['--project-root']
            action = 'diagnostic_handoff'
        elif len(args) < 2 or not Path(args[0]).is_absolute() or Path(args[0]).resolve() != tools / 'project_compatibility.py':
            return None
        elif args[1] == 'repair-last-write':
            from framework_update_recovery import verify_recovery_tools
            try:
                verify_recovery_tools(facts.root, facts.core_provenance)
                return doctor_repair.compatibility_call(facts.root, args[1:])
            except (doctor_repair.RepairError, OSError, ValueError):
                return None
        elif args[1] == 'mission-start':
            selectors = args[2:]
            archive_previous = selectors.count('--archive-previous') == 1
            if selectors.count('--archive-previous') > 1:
                return None
            selectors = [a for a in selectors if a != '--archive-previous']
            pairs = dict(zip(selectors[::2], selectors[1::2]))
            required = {'--project-root', '--mission-slug', '--objective', '--wave-id', '--wave-title'}
            if (len(selectors) % 2 or len(pairs) * 2 != len(selectors) or not required <= set(pairs)
                    or not set(pairs) <= required | {'--completion-boundary', '--format'}
                    or pairs.get('--format', 'json') not in {'json', 'human'}):
                return None
            from project_compatibility import EXECUTION_PLAN, MISSION_STATE, PROCESS_STATE, mission_start_plan
            # Validates slug, objective, Wave and the closed/archived predecessor; failures carry a code.
            mission_start_plan(facts.root, mission_slug=pairs['--mission-slug'], objective=pairs['--objective'],
                               wave_id=pairs['--wave-id'], wave_title=pairs['--wave-title'],
                               completion_boundary=pairs.get('--completion-boundary', 'ACCEPTANCE_COMPLETE'),
                               archive_previous=archive_previous)
            verdict = guard.state_repair_authorization(facts, (MISSION_STATE, PROCESS_STATE, EXECUTION_PLAN),
                                                       foreign_doctor_blockers_allowed=False)
            if verdict['verdict'] != 'pass':
                raise _CodedDenial(', '.join(f['code'] for f in verdict['must_findings']) or 'MISSION_START_BLOCKED')
            root_arg = pairs['--project-root']
            action = 'mission_start'
        elif args[1] == 'auxiliary':
            selectors = args[2:]
            if selectors.count('--human-confirmed') != 1 or selectors.count('--apply') != 1:
                return None
            selectors = [a for a in selectors if a not in {'--human-confirmed', '--apply'}]
            if len(selectors) != 12:
                return None
            pairs = dict(zip(selectors[::2], selectors[1::2]))
            if set(pairs) != {'--project-root', '--format', '--auxiliary-request', '--plan-hash', '--human-reference', '--run-id'} or pairs['--format'] != 'json':
                return None
            auxiliary_request = pairs
            root_arg = pairs['--project-root']
            action = 'auxiliary_write'
        elif args[1] == 'resolve':
            selectors = args[2:]
            if selectors.count('--human-confirmed') != 1:
                return None
            selectors = [a for a in selectors if a != '--human-confirmed']
            if len(selectors) != 20:
                return None
            pairs = dict(zip(selectors[::2], selectors[1::2]))
            names = ('diagnostic-id', 'migration-id', 'source-path', 'field', 'source-fingerprint', 'value', 'human-reference', 'run-id')
            if set(pairs) != {'--' + name for name in (*names, 'project-root', 'format')} or pairs['--format'] != 'json':
                return None
            resolution_request = {name.replace('-', '_'): pairs['--' + name] for name in names}
            resolution_request['human_confirmed'] = True
            root_arg = pairs['--project-root']
            action = 'human_resolution'
        else:
            migration_args = args[:3] + args[4:] if len(args) == 8 and args[3] in {'--record-only', '--contract-only'} else args
            if len(migration_args) != 7 or migration_args[1:4] != ['migrate', '--apply-safe', '--project-root'] or migration_args[5:] != ['--format', 'json']:
                return None
            root_arg = migration_args[4]
            action = 'contract_reconciliation'
    elif program in {'pwsh', 'powershell'}:
        if len(args) != 6 or [a.lower() for a in (args[0], args[1], args[3], args[5])] != ['-noprofile', '-file', '-projectroot', '-preserveevidence']:
            return None
        if not Path(args[2]).is_absolute() or Path(args[2]).resolve() != tools / 'Write-MxAgileEpochCheckpoint.ps1':
            return None
        root_arg = args[4]
        if facts.head_transition and facts.head_transition.get('state') not in {'COMPLETED', 'ABORTED'}:
            return None
        action = 'context_resync'
    else:
        return None
    if not Path(root_arg).is_absolute() or Path(root_arg).resolve() != facts.root:
        return None
    expected = facts.core_provenance.get('recovery_tools')
    if not isinstance(expected, dict) or not expected or not tools.is_dir() or tools.is_symlink():
        return None
    from projection_io import recovery_tools_mismatch
    if recovery_tools_mismatch(facts.root, expected):
        return None  # decide() reports RECOVERY_TOOLS_INTEGRITY_MISMATCH with the affected files
    from project_compatibility import contract_snapshot, resync_preflight
    if not facts.core_provenance.get('artifact_contract') or contract_snapshot(facts.root) != facts.core_provenance['artifact_contract']:
        return None
    if action == 'context_resync' and resync_preflight(facts.root)['state'] != 'READY_FOR_RESYNC':
        return None
    if resolution_request:
        from project_compatibility import prepare_human_resolution
        prepare_human_resolution(facts.root, **resolution_request)
    if auxiliary_request:
        from project_compatibility import decode_auxiliary_request, prepare_auxiliary_write
        plan = prepare_auxiliary_write(facts.root, decode_auxiliary_request(auxiliary_request['--auxiliary-request']),
                                       plan_hash=auxiliary_request['--plan-hash'], human_reference=auxiliary_request['--human-reference'],
                                       human_confirmed=True, run_id=auxiliary_request['--run-id'])
        action = 'auxiliary_evidence_write' if plan['operation_class'] == EVIDENCE_WRITE else 'auxiliary_write'
    return action


def _unprojected_canonical_shell_target(root: Path, payload: dict[str, Any]) -> str | None:
    if payload.get('tool_name') != 'Bash':
        return None
    from project_compatibility import is_canonical_write_target
    command = str((payload.get('tool_input') or {}).get('command') or '')
    tokens = _shell_tokens(command)
    if tokens and _strip(tokens[0]).replace('\\', '/').rsplit('/', 1)[-1].removesuffix('.exe') == 'git':
        return None
    segments, current = [], []
    for token in tokens:
        if token and all(char in ';&|\n' for char in token):
            segments.append(current)
            current = []
        else:
            current.append(token)
    segments.append(current)
    for segment in segments:
        if classify_shell(root, ' '.join(segment)) == READ:
            continue
        for token in segment:
            value = _strip(token).split('=', 1)[-1]
            try:
                target = Path(value) if Path(value).is_absolute() else root / value
                relative = target.resolve().relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            if is_canonical_write_target(relative):
                return relative
    return None


def _prevalidate_candidate(root: Path, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Validate exposed canonical candidates; blocked repair uses the dedicated bound writer."""
    tool_name = str(payload.get("tool_name") or "")
    if tool_name not in {"Write", "Edit", "MultiEdit"}:
        return None
    if str(guard.SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(guard.SCRIPTS_DIR))
    from project_compatibility import prevalidate_canonical_write, project_candidate_bytes
    values = _mutation_input(root, tool_name, payload.get('tool_input'))
    projected = project_candidate_bytes(root, tool_name, values)
    if projected is None:
        raw_target = (values.get('file_path') or values.get('path')) if isinstance(values, dict) else None
        if isinstance(raw_target, str) and any(key in values for key in ('content', 'old_string', 'new_string', 'edits')):
            target = (Path(raw_target) if Path(raw_target).is_absolute() else root / raw_target).resolve()
            if (target.parts[-3:] == ('planning', 'mission', 'mission-state.yaml')
                    and target != root / 'planning/mission/mission-state.yaml'):
                return {'decision': 'deny', 'reason': 'CANONICAL_WRITE_PREVALIDATION_FAILED: CANDIDATE_TARGET_OUTSIDE_PROJECT',
                        'recovery': 'fix_candidate_payload'}
        return None
    relative, candidate_bytes, err_code = projected
    if err_code is not None or candidate_bytes is None:
        return {
            "decision": "deny",
            "reason": f"CANONICAL_WRITE_PREVALIDATION_FAILED: {err_code or 'CANDIDATE_INVALID'} ({relative})",
            "recovery": "fix_candidate_payload",
            "prevalidation": {"valid": False, "code": err_code, "target_path": relative},
        }
    preval = prevalidate_canonical_write(root, relative, candidate_bytes)
    if not preval["valid"]:
        first = (preval.get("diagnostics") or [{}])[0]
        cat = first.get("category") or "SCHEMA_ERROR"
        return {
            "decision": "deny",
            "reason": f"CANONICAL_WRITE_PREVALIDATION_FAILED: {cat} ({relative})",
            "recovery": "fix_candidate_payload",
            "prevalidation": preval,
        }
    import commit_finalization
    from project_compatibility import load_yaml
    existing = root / relative
    before = load_yaml(existing.read_text(encoding='utf-8-sig')) if existing.exists() else {}
    after = load_yaml(candidate_bytes.decode('utf-8-sig'))
    if relative == 'planning/lifecycle/process-state.yaml':
        mission_path = root / 'planning/mission/mission-state.yaml'
        mission = load_yaml(mission_path.read_text(encoding='utf-8-sig')) if mission_path.is_file() else {}
        active = mission.get('active_wave') if isinstance(mission, dict) and (mission.get('progress') or {}).get('mission', 'active') == 'active' else None
        if (active and active in ((before or {}).get('waves') or {})
                and active not in ((after or {}).get('waves') or {})):
            return {'decision': 'deny', 'reason': f'CANONICAL_WRITE_WOULD_ORPHAN_ACTIVE_WAVE ({active})',
                    'recovery': 'fix_candidate_payload', 'prevalidation': preval,
                    'next_step': 'keep the active Wave block; change the Mission binding first (active_wave in planning/mission/mission-state.yaml) or start a new Mission'}
    if (commit_finalization.task_completion_requires_finalization(relative, before, after)
            and not commit_finalization.publication_authorized(root)):
        return {'decision': 'deny', 'reason': 'CANONICAL_FINALIZATION_REQUIRED', 'recovery': 'finalize-wave',
                'prevalidation': preval}
    result = {"decision": "prevalidated", "target_path": relative, "prevalidation": preval,
              "candidate_fingerprint": "sha256:" + hashlib.sha256(candidate_bytes).hexdigest()}
    if (relative == 'planning/mission/mission-state.yaml'
            and (before.get('progress') or {}).get('mission') == 'active'
            and (after.get('progress') or {}).get('mission') == 'active'
            and before.get('active_wave') != after.get('active_wave')):
        binding_fields = {'active_wave', 'waves_in_scope'}
        before_waves = set(before.get('waves_in_scope') or [])
        after_waves = set(after.get('waves_in_scope') or [])
        binding_only = ({key: value for key, value in before.items() if key not in binding_fields}
                        == {key: value for key, value in after.items() if key not in binding_fields}
                        and after_waves - before_waves <= {after.get('active_wave')}
                        and before_waves - after_waves <= {before.get('active_wave')})
        result['mission_rebind'] = {'mission_id': after.get('mission_id'),
                                    'previous_wave': before.get('active_wave'), 'active_wave': after.get('active_wave'),
                                    'binding_only': binding_only}
    return result


class _CodedDenial(ValueError):
    """A deterministic denial whose code is safe to surface (never an internal exception name)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


MISSION_START_CODES = {'MISSION_SLUG_INVALID', 'MISSION_OBJECTIVE_REQUIRED', 'WAVE_ID_INVALID', 'WAVE_TITLE_REQUIRED',
                       'MISSION_STILL_OPEN', 'MISSION_ARCHIVE_REQUIRED', 'MISSION_ID_ALREADY_USED',
                       'PROCESS_STATE_UNREADABLE', 'WAVE_ALREADY_REGISTERED', 'MISSION_START_CANDIDATE_INVALID'}
HUMAN_OVERRIDE = 'Human override: restart Claude Code with MXAGILE_CONTROL_PLANE=advisory (or off)'


def _plain_git_commit(payload: dict[str, Any]) -> bool:
    """One direct `git commit ...` without global options, shell chaining or hook bypass."""
    try:
        tokens = [_strip(token) for token in _shell_tokens(str((payload.get('tool_input') or {}).get('command') or ''))]
    except ValueError:
        return False
    if len(tokens) < 2 or tokens[:2] != ['git', 'commit'] or any(token and all(char in ';&|<>\n' for char in token) for token in tokens):
        return False
    return not any(token in {'--no-verify', '-n'} or token.startswith('--no-verify') for token in tokens[2:])


def _unchanged_framework_payload(root: Path, relative: str) -> bool:
    """A distributed tool whose bytes still equal installed provenance (EOL-insensitive) may be staged."""
    normalized = relative.replace('\\', '/')
    if not normalized.casefold().startswith('.mxagile/tools/'):
        return False
    try:
        from projection_io import digest_matches, safe_path
        provenance = json.loads((root / '.mxagile/state/core-provenance.json').read_text(encoding='utf-8-sig'))
        expected = (provenance.get('recovery_tools') or {}).get(normalized[len('.mxagile/tools/'):])
        path = safe_path(root, normalized)
        return bool(expected) and path.is_file() and digest_matches(path.read_bytes(), expected)
    except (OSError, ValueError, AttributeError):
        return False


def _state_repair_verdict(facts: guard.ProjectFacts, target: str, run_id: str) -> dict[str, Any] | None:
    """Integrity-only lane for artifacts named by an open contract-migration decision (host-confirmed).

    Mission/process state keeps the normal binding and its validated rebind contract; a new mission uses
    mission-start. Other Doctor-blocked artifacts keep the bound repair route (doctor_repair.py).
    """
    record = (facts.migration_state or {}).get('contract_migration') or {}
    decisions = {str(item.get('source_path')) for item in record.get('decision_references') or [] if isinstance(item, dict)}
    if not (record.get('status') == 'NEEDS_HUMAN' and target in decisions):
        return None
    return guard.state_repair_authorization(facts, (target,), run_id)


def _next_step(root: Path, result: dict[str, Any], payload: dict[str, Any]) -> str:
    """One executable next step (exact command with paths) or the human decision it needs."""
    from project_compatibility import mission_start_command, resync_command
    reason = str(result.get('reason') or '')
    codes = set(re.findall(r'[A-Z][A-Z0-9_]{3,}', reason))
    tools = root / '.mxagile/tools'
    control = tools / 'control-plane'
    doctor = f'python -B {tools / "project_compatibility.py"} doctor --project-root {root} --blocking-only --format json'
    steps = []
    if codes & {'CANONICAL_SOURCE_MISSING', 'MISSION_WAVE_REQUIRED', 'MISSION_NOT_ACTIVE', 'WAVE_NOT_REGISTERED', 'WAVE_PLAN_MISSING'}:
        try:
            mission = guard._load_yaml(root, 'planning/mission/mission-state.yaml', None, [], []) if (root / 'planning/mission/mission-state.yaml').is_file() else {}
        except Exception:
            mission = {}
        state = (mission.get('progress') or {}).get('mission') if isinstance(mission, dict) else None
        if state == 'blocked':
            steps.append('resolve the blocker, then set progress.mission back to active in planning/mission/mission-state.yaml (schema-valid Edit is allowed)')
        elif codes & {'WAVE_NOT_REGISTERED', 'WAVE_PLAN_MISSING'} and mission:
            steps.append('restore the active Wave block in planning/lifecycle/process-state.yaml (schema-valid Write is allowed) or start a new Mission')
        else:
            steps.append('ask the user for the Mission objective, then run: '
                         + mission_start_command(root, archive_previous=state in ('complete', 'archived')))
    if 'CONTRACT_MIGRATION_NEEDS_HUMAN' in codes:
        try:
            record = (guard.load_project_facts(root).migration_state or {}).get('contract_migration') or {}
            paths = sorted({str(item.get('source_path')) for item in record.get('decision_references') or [] if isinstance(item, dict)})
        except Exception:
            paths = []
        steps.append('open contract-migration decisions' + (f" ({', '.join(paths[:6])})" if paths else '')
                     + ': show each to the user, write the decided schema-valid content (host dialog), then run: '
                     + f'python -B {tools / "project_compatibility.py"} migrate --apply-safe --project-root {root} --format json')
    if 'DOCTOR_BLOCKED' in codes:
        steps.append('repair the blocking canonical file(s) through the bound repair route: '
                     f'python -B {control / "doctor_repair.py"} propose --project-root {root} --run-id <RUN-id> '
                     '(then authorize/execute as it reports); list them: ' + doctor)
    if codes & {'HEAD_STALE', 'BRANCH_STALE', 'EPOCH_MISSION_MISMATCH', 'CONTEXT_STALE_AFTER_UPDATE', 'CONTEXT_STALE_AFTER_HUMAN_RESOLUTION',
                'AUXILIARY_INTERRUPTION_REQUIRES_RESYNC', 'EPOCH_CHECKPOINT_TIMEZONE_MIGRATION_REQUIRED'} or result.get('recovery') == 'resync':
        steps.append('re-sync the Context Epoch: ' + resync_command(root))
    if 'MUTATION_PHASE_BLOCKED' in codes:
        steps.append('human decision: approve the Wave transition to implementing (planning/lifecycle/process-state.yaml) before implementation writes')
    if 'EXECUTION_IDENTITY_NOT_ATTESTED' in codes:
        steps.append('human: run this Git command yourself outside the agent, then re-sync: ' + resync_command(root))
    if codes & {'SUBAGENT_COMMIT_DENIED', 'SUBAGENT_PUSH_DENIED', 'SUBAGENT_COMMIT_METADATA_DENIED', 'DIAGNOSTIC_CHILD_MUTATION_FORBIDDEN'}:
        steps.append('hand the change back to the main agent; children never commit, push or mutate as diagnostics')
    if 'BOUND_HEAD_TRANSITION_REQUIRED' in codes:
        steps.append(f'use the bound route: python -B {control / "head_transition.py"} --project-root {root} execute --run-id <RUN-id> -- <git arguments>')
    if 'HEAD_TRANSITION_INCOMPLETE' in codes:
        steps.append(f'inspect .mxagile/state/runs/head-transition.json, then: python -B {control / "head_transition.py"} --project-root {root} resume --transition-id <id> (or abort)')
    if 'BOUND_HEAD_TRANSITION_AUTHORIZATION_REQUIRED' in codes:
        steps.append('stage explicit project paths; changed framework runtime/state under .mxagile/state, .mxagile/tools or .concord is committed by the human or the bounded update route')
    if codes & {'COMMIT_FINALIZATION_PENDING', 'COMMIT_FINALIZATION_METADATA_DEGRADED'}:
        steps.append(f'inspect: python -B {control / "commit_finalization.py"} --project-root {root} status --id <finalization-id>')
    if 'FRAMEWORK_SESSION_RESTART_REQUIRED' in codes:
        steps.append('human: restart Claude Code, then confirm the restart (framework_update_recovery.py acknowledge-restart --human-confirmed)')
    if 'RESTART_RECOVERY_LOOP' in codes:
        steps.append(f'human (outside the agent): python -B {tools / "framework_update_recovery.py"} reset-restart-loop --project-root {root} --human-confirmed --human-reference USER-<name>, then restart Claude Code')
    if codes & {'CHILD_HANDOFF_MISSING', 'CHILD_HANDOFF_UNAVAILABLE', 'CHILD_HANDOFF_NOT_CANONICAL'}:
        steps.append('write children need a delegation handoff (.mxagile/policies/agent-delegation.md) and MXAGILE_HANDOFF:<path> in the prompt; '
                     f'read-only diagnostics: python -B {control / "child_contract.py"} diagnostic-handoff --project-root {root} --task "<task>" --source-paths <paths> --main-profile MID --read-only')
    if 'CANONICAL_WRITE_PREVALIDATION_FAILED' in codes or 'CANONICAL_WRITE_NOT_PROJECTABLE' in codes:
        steps.append('correct the candidate so it satisfies its schema; check it read-only with: '
                     f'python -B {tools / "project_compatibility.py"} validate-write --project-root {root} --target-path <relative path> --candidate-file <candidate file>')
    if codes & MISSION_START_CODES:
        steps.append('fix the mission-start arguments: ' + mission_start_command(root, archive_previous='MISSION_ARCHIVE_REQUIRED' in codes))
    if 'TASKSTOP_RESOURCE_NOT_OWNED' in reason:
        steps.append('only tasks started in this session can be stopped by the agent; ask the user to stop other processes')
    command = str((payload.get('tool_input') or {}).get('command') or '')
    if '.mxagile/tools' in command.replace('\\', '/') or '.mxagile\\tools' in command:
        try:
            from projection_io import recovery_tools_mismatch
            mismatch = recovery_tools_mismatch(root, guard.load_project_facts(root).core_provenance.get('recovery_tools'))
        except Exception:
            mismatch = []
        if mismatch:
            steps.append('RECOVERY_TOOLS_INTEGRITY_MISMATCH (' + '; '.join(mismatch[:5])
                         + f') - human: re-run install-core.ps1 -ProjectRoot {root} (Core sync)')
    if not steps:
        steps.append('report this denial and its reason to the user; do not retry variants of the same call')
    # Order by dependency: migration decisions and Doctor blockers gate mission-start and re-sync.
    first = ('open contract-migration decisions', 'repair the blocking canonical file')
    steps.sort(key=lambda step: 0 if step.startswith(first) else 1)
    return ' ; '.join(dict.fromkeys(steps))


def decide(project_root: str | Path, payload: dict[str, Any], *, evidence: HostBoundaryEvidence | None = None) -> dict[str, Any]:
    root = Path(project_root).resolve()
    requested_run_id = os.environ.get("MXAGILE_RUN_ID", "")
    run_id = requested_run_id if re.fullmatch(r"RUN-[A-Za-z0-9-]{4,80}", requested_run_id) else (doctor_repair.technical_run(root, payload['session_id']) if payload.get('session_id') else new_run_id())
    if payload.get('tool_name') in {'Write', 'Edit'}:
        try:
            payload = {**payload, 'tool_input': _mutation_input(root, payload['tool_name'], payload.get('tool_input'))}
        except ValueError as exc:
            code = 'CANDIDATE_TARGET_OUTSIDE_PROJECT' if str(exc) == 'CANDIDATE_TARGET_OUTSIDE_PROJECT' else 'CANDIDATE_MUTATION_UNAPPLICABLE'
            result = {'operation_class': IMPLEMENTATION_WRITE, 'detail': 'invalid ' + payload['tool_name'], 'decision': 'deny',
                      'reason': 'CANONICAL_WRITE_PREVALIDATION_FAILED: ' + code,
                      'recovery': 'fix_candidate_payload',
                      'next_step': 'send a complete Write/Edit payload (file_path inside the project, full content or old/new strings)',
                      'event': {'type': 'delivery_blocked', 'run_id': run_id, 'operation_class': IMPLEMENTATION_WRITE}}
            _persist_event(root, result, payload, run_id)
            return result
    try:
        op_class, detail = classify_tool_call(root, payload, evidence)
    except Exception:  # an unclassifiable call is treated as critical
        op_class, detail = IMPLEMENTATION_WRITE, "unclassifiable"
    result: dict[str, Any] = {"operation_class": op_class, "detail": detail}
    identity_denial = None
    from execution_identity import identity_request, resolve_identity, summary, critical_denial
    identity = resolve_identity(identity_request(root, run_id, payload),
                                evidence.attest_execution_identity if evidence else None)
    host_confirmation = None
    if critical_operation := _commit_critical_operation(payload):
        result['execution_identity'] = summary(identity)
        identity_denial = critical_denial(critical_operation, identity)
        attestor_supplied = bool(evidence and evidence.attest_execution_identity)
        self_declared = any(key in payload for key in ('execution_role', 'execution_id', 'agent_id', 'agent_type', 'delegation_id', 'parent_session_id'))
        if (identity_denial == 'EXECUTION_IDENTITY_NOT_ATTESTED' and critical_operation == 'COMMIT'
                and not attestor_supplied and not self_declared and payload.get('tool_name') == 'Bash'
                and _plain_git_commit(payload)):
            # The host permission dialog is answered by the human, never by the model: it is the witness
            # for a local commit when no host identity provider exists. Push and metadata stay denied.
            identity_denial = None
            host_confirmation = 'COMMIT_REQUIRES_HOST_CONFIRMATION'
    if identity_denial:
        result.update(decision='deny', reason=identity_denial, recovery='supported_host_required')
    elif payload.get('agent_type') == 'mxagile-diagnostic-agent' and op_class != READ:
        result.update({'decision': 'deny', 'reason': 'DIAGNOSTIC_CHILD_MUTATION_FORBIDDEN', 'recovery': 'inspect'})
    elif op_class == PUBLICATION and (repair_state := doctor_repair.status(root)) and (repair_state.get('state') not in doctor_repair.TERMINAL or repair_state.get('authorization_open') or repair_state.get('audit_status') == 'UNAVAILABLE'):
        result.update({'decision': 'deny', 'reason': 'CANONICAL_REPAIR_PUBLICATION_BLOCKED', 'recovery': 'inspect'})
    elif op_class == PUBLICATION and __import__('commit_finalization').pending(root):
        result.update(decision='deny', reason='COMMIT_FINALIZATION_PENDING', recovery='resume')
    elif op_class == PUBLICATION and __import__('commit_finalization').completed_metadata_degraded(root):
        result.update(decision='deny', reason='COMMIT_FINALIZATION_METADATA_DEGRADED', recovery='repair-metadata')
    elif op_class == PUBLICATION:
        # A human publication prompt is not a bypass for a blocked Doctor.
        try:
            facts = guard.load_project_facts(root)
            blocked = facts.doctor_compatibility == 'BLOCKED' or any(issue.startswith('DOCTOR_UNAVAILABLE') for issue in facts.load_issues)
        except Exception:
            blocked = True
        if blocked:
            result.update({'decision': 'deny', 'reason': 'DOCTOR_BLOCKED_PUBLICATION', 'recovery': 'doctor'})
        elif critical_operation == 'PUSH':
            try:
                import push_authority
                result.update(push_authority.authorize_call(root, payload, identity, evidence))
            except Exception as exc:
                result.update(decision='deny', reason=str(exc) or type(exc).__name__, recovery='explicit_push_approval')
        else:
            result.update({"decision": "ask", "reason": "PUBLICATION_REQUIRES_DEVELOPER_APPROVAL", "recovery": "human_resolution"})
    elif str(payload.get("tool_name") or "") == "TaskStop":
        if detail.startswith("TASKSTOP_OWNED:"):
            result.update({"decision": "allow", "reason": f"OWNED_RESOURCE_STOP_ALLOWED ({detail})", "controlled_recovery": "stop_owned_resource"})
        else:
            result.update({"decision": "deny", "reason": f"TASKSTOP_RESOURCE_NOT_OWNED ({detail})", "recovery": "inspect"})
    elif op_class not in ENFORCED:
        result.update({"decision": "allow", "reason": "not an enforced operation class"})
    else:
        try:
            import commit_finalization
            command = str((payload.get('tool_input') or {}).get('command') or '')
            # Only an already-classified bound runner can use the finalization exception.
            # Unrelated opaque shell transports must retain ordinary authorization/barriers.
            finalization_call = (op_class == BOUND_HEAD_TRANSITION
                                 and payload.get('tool_name') in SHELL_TOOLS
                                 and _finalization_arguments(root, _shell_tokens(command)) is not None)
            if not finalization_call:
                if commit_finalization.pending(root):
                    raise ValueError('COMMIT_FINALIZATION_PENDING')
                if commit_finalization.completed_metadata_degraded(root):
                    raise ValueError('COMMIT_FINALIZATION_METADATA_DEGRADED')
            facts = guard.load_project_facts(root)
            preval_outcome = _prevalidate_candidate(root, payload)
            if preval_outcome and preval_outcome["decision"] in {"deny", "allow"}:
                result.update(preval_outcome)
            else:
                with doctor_repair.execution_scope(root, run_id, identity):
                    recovery = _controlled_recovery(facts, payload, evidence)
                if recovery == 'mission_start':
                    op_class = LIFECYCLE_WRITE
                    result.update({'operation_class': op_class, 'decision': 'ask', 'controlled_recovery': recovery,
                                   'reason': 'MISSION_START_REQUIRES_HUMAN_CONFIRMATION', 'recovery': 'human_resolution'})
                elif recovery:
                    op_class = {'human_resolution': HUMAN_RESOLUTION_WRITE, 'auxiliary_write': AUXILIARY_WRITE,
                                'auxiliary_evidence_write': EVIDENCE_WRITE, 'update_discovery': UPDATE_DISCOVERY, 'dependency_health': UPDATE_DISCOVERY,
                                'update_preflight': UPDATE_DISCOVERY, 'update_recovery': UPDATE_RECOVERY,
                                'update_restart_acknowledgement': UPDATE_RECOVERY,
                                'bounded_write_repair': CONTROLLED_MUTATION,
                                'doctor_bounded_repair': CANONICAL_REPAIR}.get(recovery, CONTROLLED_MUTATION)
                    result.update({'operation_class': op_class, 'decision': 'allow', 'reason': 'INTEGRITY_BOUND_CORE_RECOVERY', 'controlled_recovery': recovery})
                elif op_class == BOUND_HEAD_TRANSITION:
                    result.update({'decision': 'deny', 'reason': 'BOUND_HEAD_TRANSITION_REQUIRED', 'recovery': 'inspect'})
                elif op_class == CANONICAL_REPAIR:
                    result.update({'decision': 'deny', 'reason': 'BOUND_CANONICAL_REPAIR_REQUIRED', 'recovery': 'inspect'})
                elif op_class in {UPDATE_RECOVERY, UPDATE_DISCOVERY}:
                    result.update({'decision': 'deny', 'reason': 'BOUND_UPDATE_RECOVERY_REQUIRED', 'recovery': 'inspect'})
                elif op_class == AUXILIARY_WRITE:
                    result.update({'decision': 'deny', 'reason': 'BOUND_AUXILIARY_AUTHORIZATION_REQUIRED', 'recovery': 'inspect'})
                elif op_class == HUMAN_RESOLUTION_WRITE:
                    result.update({'decision': 'deny', 'reason': 'BOUND_HUMAN_RESOLUTION_REQUIRED', 'recovery': 'human_resolution'})
                elif op_class == CHILD_SPAWN:
                    result.update(_spawn_decision(facts, payload, run_id, evidence))
                elif (target := _unprojected_canonical_shell_target(root, payload)) is not None:
                    result.update({'decision': 'deny', 'reason': f'CANONICAL_WRITE_NOT_PROJECTABLE ({target})',
                                   'recovery': 'use_validated_write'})
                else:
                    authorization_facts = facts
                    validated_mission_rebind = False
                    if (op_class == LIFECYCLE_WRITE and preval_outcome
                            and (binding := preval_outcome.get('mission_rebind'))):
                        if (binding['mission_id'] != facts.mission.get('mission_id')
                                or binding['previous_wave'] != facts.mission.get('active_wave')):
                            raise ValueError('MISSION_MISMATCH')
                        # Only the proposed wave binding changes; Plan/Process and all authority facts stay current.
                        authorization_facts = replace(facts, mission={**facts.mission, 'active_wave': binding['active_wave']})
                        validated_mission_rebind = binding['binding_only']
                    verdict = guard.delivery_authorization(authorization_facts, op_class, run_id,
                                                          require_implementing=op_class in DELIVERY_CRITICAL,
                                                          validated_mission_rebind=validated_mission_rebind)
                    if (verdict["verdict"] != "pass" and preval_outcome
                            and preval_outcome.get("decision") == "prevalidated"):
                        lane = _state_repair_verdict(facts, preval_outcome["target_path"], run_id)
                        if lane is not None and lane["verdict"] == "pass":
                            verdict = lane
                            result['state_repair'] = preval_outcome["target_path"]
                            if any(item.get('code') == 'DECISION_REQUIRED_REPAIR' for item in lane.get('should_findings', [])):
                                host_confirmation = 'DECISION_REQUIRED_REPAIR_REQUIRES_HUMAN_CONFIRMATION'
                    if verdict["verdict"] == "pass":
                        if preval_outcome and preval_outcome.get("decision") == "prevalidated":
                            from project_compatibility import record_last_canonical_write
                            record_last_canonical_write(root, preval_outcome["target_path"], op_class, run_id,
                                                        preval_outcome["candidate_fingerprint"])
                            target = root / preval_outcome['target_path']
                            if requested_run_id or payload.get('session_id'):
                                with doctor_repair.execution_scope(root, run_id, identity):
                                    doctor_repair.record_write(root, preval_outcome['target_path'], run_id,
                                        preval_outcome['candidate_fingerprint'], payload.get('tool_use_id'),
                                        host_session_id=payload.get('session_id'))
                        result.update({"decision": "allow", "reason": "delivery authorized", "verdict": verdict})
                    else:
                        reason, recovery = _blocking(verdict)
                        result.update({"decision": "deny", "reason": reason, "recovery": recovery, "verdict": verdict})
        except Exception as exc:  # fail closed: no valid guard decision is never an allow
            resolution_codes = {'STALE_RESOLUTION', 'CONFLICTING_RESOLUTION', 'RESOLUTION_SCOPE_MISMATCH',
                                'HUMAN_AUTHORIZATION_REQUIRED', 'RESOLUTION_RUN_REQUIRED', 'INVALID_RESOLUTION_VALUE',
                                'INVALID_REQUIREMENT_REFERENCE', 'RESOLUTION_RECOVERY_REQUIRED',
                                'UNSUPPORTED_RESOLUTION_SOURCE', 'HUMAN_RESOLUTION_CONTRACT_UNAVAILABLE',
                                'INVALID_AUXILIARY_REQUEST', 'AUXILIARY_SCOPE_PROTECTED', 'STALE_AUXILIARY_REQUEST',
                                'AUXILIARY_AUTHORITY_UNAVAILABLE', 'INVALID_AUXILIARY_INTERRUPT',
                                'UPDATE_SOURCE_NOT_AUTHORIZED', 'UPDATE_REF_REQUIRED', 'STALE_UPDATE_TARGET',
                                'STALE_UPDATE_PLAN', 'UPDATE_RESUME_REQUIRED', 'UPDATE_RESUME_NOT_AVAILABLE',
                                'FRAMEWORK_SESSION_RESTART_REQUIRED', 'FRAMEWORK_OLD_SESSION_STALE', 'UPDATE_RECOVERY_STATE_INVALID', 'RESTART_RECOVERY_LOOP',
                                'CONTRACT_RELOAD_REQUIRED', 'DOCTOR_UNAVAILABLE', 'RESYNC_NOT_COMPLETED',
                                'UPDATE_PROJECTION_PREFLIGHT_BLOCKED', 'UPDATE_CANONICAL_PAYLOAD_REQUIRED',
                                'BOUNDED_REPAIR_UNAVAILABLE', 'BOUNDED_REPAIR_NO_JOURNAL', 'BOUNDED_REPAIR_SCOPE_MISMATCH',
                                'BOUNDED_REPAIR_NOT_BLOCKED', 'BOUNDED_REPAIR_MULTIPLE_TARGETS', 'BOUNDED_REPAIR_CANDIDATE_INVALID',
                                'STALE_BOUNDED_REPAIR_PLAN', 'BOUNDED_REPAIR_POSTCHECK_FAILED'}
            resolution_codes |= MISSION_START_CODES
            code = getattr(exc, 'code', None)
            if isinstance(exc, _CodedDenial):
                resolution_codes.add(code)
            if str(exc) in {'COMMIT_FINALIZATION_PENDING', 'COMMIT_FINALIZATION_METADATA_DEGRADED'}:
                code = str(exc)
                resolution_codes.add(code)
            recovery_action = ('resume' if code == 'COMMIT_FINALIZATION_PENDING' else
                               'repair-metadata' if code == 'COMMIT_FINALIZATION_METADATA_DEGRADED' else
                               'human_resolution' if code in resolution_codes else 'inspect')
            if code == 'FRAMEWORK_SESSION_RESTART_REQUIRED':
                recovery_action = 'restart'
            elif code == 'RESTART_RECOVERY_LOOP':
                recovery_action = 'inspect'
            elif code and (code.startswith('UPDATE_') or code.startswith('STALE_UPDATE_')):
                recovery_action = 'inspect'
            elif isinstance(exc, _CodedDenial):
                recovery_action = 'inspect'
            result.update({'decision': 'deny', 'reason': code if code in resolution_codes or isinstance(exc, doctor_repair.RepairError) else f'GUARD_UNAVAILABLE: {type(exc).__name__}',
                           'recovery': recovery_action})
    if (result['decision'] == 'allow' and not result.get('controlled_recovery')
            and payload.get('tool_name') == 'Bash' and op_class != READ):
        from protected_git import affected, protected, TargetResolutionError
        try:
            raw_tokens = _shell_tokens(detail)
            segments, current = [], []
            for token in raw_tokens:
                if token and all(char in ';&|<>\n' for char in token):
                    if current:
                        segments.append(current)
                    current = []
                else:
                    current.append(_strip(token))
            if current:
                segments.append(current)
            targets = set()
            for tokens in segments:
                resolved = affected(root, tokens)
                if resolved is not None:
                    if any(segment and segment[0].lower() in {'cd', 'pushd', 'env'} for segment in segments):
                        raise TargetResolutionError('GIT_CONTEXT_NOT_BOUND')
                    targets.update(resolved)
                elif any(Path(token.replace('\\\\', '/')).name.lower() in {'git', 'git.exe'} for token in tokens):
                    raise TargetResolutionError('GIT_CONTEXT_NOT_BOUND')
            if any(protected(path) and not _unchanged_framework_payload(root, path) for path in targets):
                result.update(decision='deny', reason='BOUND_HEAD_TRANSITION_AUTHORIZATION_REQUIRED', recovery='bounded_update_completion')
        except (TargetResolutionError, OSError, ValueError) as exc:
            result.update(decision='deny', reason=str(exc), recovery='inspect')
    if (result['decision'] == 'allow' and not result.get('controlled_recovery')
            and payload.get('tool_name') == 'Bash' and op_class == INTEGRATION_MUTATION
            and re.search(r'\bgit(?:\.exe)?\b.*\b(?:pull|merge|rebase|cherry-pick)\b', detail)):
        result.update(decision='deny', reason='BOUND_HEAD_TRANSITION_REQUIRED: use the installed head_transition.py execute route; another epoch resync does not authorize a bare Git command', recovery='inspect')
    if host_confirmation and result['decision'] == 'allow':
        result.update(decision='ask', reason=host_confirmation, recovery='human_resolution')
    if result['decision'] == 'deny' and not result.get('next_step'):
        try:
            result['next_step'] = _next_step(root, result, payload)
        except Exception:  # advice must never turn a denial into a crash
            result['next_step'] = 'report this denial and its reason to the user; do not retry variants of the same call'
    result["event"] = {
        "type": ('recovery_required' if result.get('controlled_recovery') else ("child_started" if op_class == CHILD_SPAWN else "delivery_authorized")) if result["decision"] == "allow" and op_class in ENFORCED
        else ("delivery_blocked" if result["decision"] == "deny" else ("publication_requested" if op_class == PUBLICATION else None)),
        "run_id": (result.get("verdict") or {}).get("run_id") or run_id,
        "operation_class": op_class,
    }
    _persist_event(root, result, payload, run_id)
    return result


def hook_output(result: dict[str, Any]) -> dict[str, Any] | None:
    if result["decision"] == "allow" and result["operation_class"] not in ENFORCED:
        return None
    reason = result["reason"] + (f" | recovery: {result['recovery']}" if result.get("recovery") else "")
    if result["decision"] == "deny":
        reason += (f" | next: {result['next_step']}" if result.get("next_step") else "") + f" | {HUMAN_OVERRIDE}"
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": result["decision"],
        "permissionDecisionReason": f"MxAgile control plane: {reason}",
    }}


def observe_canonical_write(root: Path, payload: dict[str, Any]) -> None:
    if payload.get('hook_event_name') != 'PostToolUse' or payload.get('tool_name') not in {'Write', 'Edit', 'MultiEdit'}:
        raise doctor_repair.RepairError('REPAIR_HOST_WRITE_NOT_ATTESTED')
    response = payload.get('tool_response') or {}
    if payload.get('is_error') or (isinstance(response, dict) and response.get('is_error')):
        raise doctor_repair.RepairError('REPAIR_HOST_WRITE_NOT_ATTESTED')
    values = _mutation_input(root, payload['tool_name'], payload.get('tool_input'))
    raw = str(values.get('file_path') or '')
    if not raw:
        return
    path = Path(raw)
    relative = (path if path.is_absolute() else root / path).resolve().relative_to(root).as_posix()
    from project_compatibility import is_canonical_write_target
    if not is_canonical_write_target(relative):
        return
    journal = doctor_repair._json(root, doctor_repair.JOURNAL_PATH)
    if not isinstance(journal, dict) or relative not in journal.get('writes', {}):
        return  # New/unsupported snapshots do not grant recovery authority.
    entry = journal['writes'][relative]
    run_id = os.environ.get('MXAGILE_RUN_ID') or journal.get('run_id')
    if entry.get('host_session_id') and entry['host_session_id'] != payload.get('session_id'):
        raise doctor_repair.RepairError('REPAIR_HOST_WRITE_NOT_ATTESTED')
    doctor_repair.attest_write(root, relative, run_id, payload.get('tool_use_id'))


def main() -> int:
    requested = os.environ.get('MXAGILE_CONTROL_PLANE', '').strip().lower()
    mode = 'off' if requested in ('off', '0', 'false', 'disabled') else requested if requested in ('advisory', 'enforce') else 'enforce'
    try:
        sys.stdin.reconfigure(encoding='utf-8', errors='strict')
        raw = sys.stdin.read(1_000_000)
        payload = json.loads(raw or "{}")
        # Claude sets CLAUDE_PROJECT_DIR for hooks; the tool-call cwd may be a subdirectory.
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ".").resolve()
        if sys.argv[1:] == ['--post-tool-use']:
            observe_canonical_write(root, payload)
            return 0
        if sys.argv[1:]:
            raise ValueError('Unknown enforcement operation')
        if str(guard.SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(guard.SCRIPTS_DIR))
        from project_compatibility import control_plane_mode
        mode = control_plane_mode(root)
        if mode == 'off':
            return 0
        output = hook_output(decide(root, payload))
        if mode == 'advisory' and output and output['hookSpecificOutput']['permissionDecision'] == 'deny':
            # Advisory never blocks and never pre-approves: the host's normal permission flow continues.
            output = {'systemMessage': 'MxAgile control plane (advisory, not blocking): '
                      + output['hookSpecificOutput']['permissionDecisionReason'].removeprefix('MxAgile control plane: ')}
    except Exception as exc:
        if sys.argv[1:] == ['--post-tool-use']:
            print(f'MxAgile canonical write attestation unavailable: {getattr(exc, "code", type(exc).__name__)}', file=sys.stderr)
            return 2
        if mode == 'off':
            return 0
        text = f"GUARD_UNAVAILABLE: {type(exc).__name__} | next: report this to the user; do not retry variants of the same call"
        if mode == 'advisory':
            output = {'systemMessage': 'MxAgile control plane (advisory, not blocking): ' + text}
        else:
            output = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": f"MxAgile control plane: {text} | {HUMAN_OVERRIDE}"}}
    if output:
        print(json.dumps(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
