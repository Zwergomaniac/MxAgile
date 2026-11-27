"""Execution identity supplied by a trusted host adapter, not by agent arguments.

The standalone stdin hook has no attestation provider. Missing host evidence stays
UNKNOWN; a serialized role or a shared worktree never confers Main authority.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable


@dataclass(frozen=True)
class IdentityRequest:
    project_root: str
    run_id: str
    session_id: str
    tool_use_id: str
    tool_name: str
    arguments_sha256: str


@dataclass(frozen=True)
class ExecutionIdentity:
    request: IdentityRequest
    execution_role: str
    runtime_id: str
    execution_id: str
    parent_session_id: str | None = None
    delegation_id: str | None = None
    agent_type: str | None = None


Attestor = Callable[[IdentityRequest], ExecutionIdentity | None]


def _identifier(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 256 and not any(c.isspace() or ord(c) < 32 for c in value)


def identity_request(root: Path, run_id: str, payload: dict[str, Any]) -> IdentityRequest | None:
    if not re.fullmatch(r'RUN-[A-Za-z0-9-]{4,80}', run_id):
        return None
    session, tool_id, tool = (payload.get(key) for key in ('session_id', 'tool_use_id', 'tool_name'))
    if not all(_identifier(value) for value in (session, tool_id, tool)):
        return None
    arguments = payload.get('tool_input')
    if not isinstance(arguments, dict):
        return None
    try:
        digest = hashlib.sha256(json.dumps(arguments, sort_keys=True, separators=(',', ':'),
                                          ensure_ascii=True, allow_nan=False).encode()).hexdigest()
    except (TypeError, ValueError):
        return None
    return IdentityRequest(str(root.resolve()), run_id, session, tool_id, tool, digest)


def resolve_identity(request: IdentityRequest | None, attest: Attestor | None) -> ExecutionIdentity | None:
    if request is None or attest is None:
        return None
    try:
        identity = attest(request)
        if (type(identity) is not ExecutionIdentity or identity.request != request
                or identity.execution_role not in {'MAIN', 'SUBAGENT'}
                or not all(_identifier(value) for value in (identity.runtime_id, identity.execution_id))
                or (identity.agent_type is not None and not _identifier(identity.agent_type))):
            return None
        if identity.execution_role == 'MAIN':
            if identity.parent_session_id is not None or identity.delegation_id is not None:
                return None
        elif not all(_identifier(value) for value in (identity.parent_session_id, identity.delegation_id)):
            return None
        return identity
    except Exception:
        return None


def summary(identity: ExecutionIdentity | None) -> dict[str, Any]:
    if identity is None:
        return {'execution_role': 'UNKNOWN', 'attestation': 'NOT_OBSERVABLE'}
    return {'execution_role': identity.execution_role, 'attestation': 'HOST_ATTESTED',
            'runtime_id': identity.runtime_id, 'execution_id': identity.execution_id,
            'session_id': identity.request.session_id, 'parent_session_id': identity.parent_session_id,
            'delegation_id': identity.delegation_id}


def critical_denial(operation: str, identity: ExecutionIdentity | None) -> str | None:
    if operation not in {'COMMIT', 'PUSH', 'COMMIT_METADATA'}:
        raise ValueError('Unknown commit-critical operation')
    if identity is None:
        return 'EXECUTION_IDENTITY_NOT_ATTESTED'
    if identity.execution_role != 'MAIN':
        return {'COMMIT': 'SUBAGENT_COMMIT_DENIED', 'PUSH': 'SUBAGENT_PUSH_DENIED',
                'COMMIT_METADATA': 'SUBAGENT_COMMIT_METADATA_DENIED'}[operation]
    return None  # A candidate only: scope/gates/lifecycle and push authority remain separate.
