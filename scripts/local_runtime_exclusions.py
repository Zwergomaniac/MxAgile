"""Provision narrowly scoped checkout-local Concord runtime exclusions without a commit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import stat

from projection_io import atomic_replace, safe_path
if (Path(__file__).parent / 'control-plane/run_events.py').is_file():
    sys.path.insert(0, str(Path(__file__).parent / 'control-plane'))
from run_events import _FileLock

BEGIN = '# BEGIN MXAGILE LOCAL CONCORD RUNTIME'
END = '# END MXAGILE LOCAL CONCORD RUNTIME'
OWNERS = (('.concord/context-epoch.yaml', 'epoch'),
          ('.concord/epoch-publish.lock', 'epoch_publish_lock'),
          ('.concord/atomic-replace-attempts/', 'atomic_replace_diagnostic'),
          ('.concord/delegation-handoffs/', 'handoff'),
          ('.mxagile/state/runs/', 'runtime_ledger'))
PATTERNS = tuple('/' + path for path, owner in OWNERS)


def classification(relative: str) -> str | None:
    if not isinstance(relative, str) or '\\' in relative or relative.startswith('/') or any(
            part in {'', '.', '..'} for part in relative.split('/')):
        return None
    return next((owner for prefix, owner in OWNERS
                 if relative == prefix or prefix.endswith('/') and relative.startswith(prefix)), None)


def tracked_runtime(root: str | Path, ref: str | None = None) -> dict[str, dict]:
    command = ['ls-tree', '-r', '-z', ref] if ref else ['ls-files', '--stage', '-z']
    raw = subprocess.run(['git', '-C', str(root), *command], capture_output=True, check=True).stdout
    result = {}
    for entry in raw.split(b'\0'):
        if not entry:
            continue
        metadata, name = entry.split(b'\t', 1)
        path = name.decode('utf-8', errors='strict')
        owner = classification(path)
        normalized = '/'.join(part.split(':', 1)[0].rstrip(' .') for part in path.split('/'))
        folded = normalized.casefold()
        for prefix, _ in OWNERS:
            canonical = prefix.rstrip('/')
            owned = folded == canonical.casefold() or folded.startswith(canonical.casefold() + '/')
            ancestor = canonical.casefold().startswith(folded + '/')
            if ancestor or (owned and (normalized != path or owner is None or not prefix.endswith('/') and path != prefix)):
                raise ValueError('RUNTIME_OWNERSHIP_UNSAFE')
        if owner:
            if path.endswith('.lock') or any(existing.casefold() == folded for existing in result):
                raise ValueError('RUNTIME_OWNERSHIP_UNSAFE')
            values = metadata.decode().split()
            mode, blob = (values[0], values[2]) if ref else values[:2]
            if mode not in {'100644', '100755'} or (not ref and values[2] != '0'):
                raise ValueError('RUNTIME_OWNERSHIP_UNSAFE')
            result[path] = {'owner': owner, 'mode': mode, 'blob': blob}
    return result


def configure(root: str | Path) -> dict:
    root = Path(root).resolve()
    common = subprocess.run(['git', '-C', str(root), 'rev-parse', '--git-common-dir'], capture_output=True, text=True)
    if common.returncode:
        return {'state': 'NOT_GIT', 'configured': False, 'tracked_runtime': []}
    common_dir = root / common.stdout.strip()
    if common_dir.is_symlink() or getattr(common_dir.lstat(), 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400):
        raise ValueError('LOCAL_RUNTIME_EXCLUSION_UNSAFE_PATH')
    info = safe_path(common_dir, 'info')
    target = safe_path(common_dir, 'info/exclude')
    if target.exists() and not target.is_file():
        raise ValueError('LOCAL_RUNTIME_EXCLUSION_UNSAFE_PATH')
    info.mkdir(parents=True, exist_ok=True)
    with _FileLock(safe_path(common_dir, 'info/mxagile-runtime-exclude.lock')):
        text = target.read_bytes().decode('utf-8-sig') if target.exists() else ''
        newline = '\r\n' if '\r\n' in text else '\n'
        if text.count(BEGIN) != text.count(END) or text.count(BEGIN) > 1:
            raise ValueError('LOCAL_RUNTIME_EXCLUSION_BLOCK_INVALID')
        before, after = text, ''
        if BEGIN in text:
            start, stop = text.index(BEGIN), text.index(END) + len(END)
            if stop < start:
                raise ValueError('LOCAL_RUNTIME_EXCLUSION_BLOCK_INVALID')
            if text[stop:stop + len(newline)] == newline:
                stop += len(newline)
            before, after = text[:start], text[stop:]
        outside = {line.strip() for line in (before + after).splitlines()}
        patterns = [pattern for pattern in PATTERNS if pattern not in outside]
        block = newline.join((BEGIN, *patterns, END, '')) if patterns else ''
        separator = newline if before and not before.endswith(('\n', '\r')) else ''
        updated = before + separator + block + after
        if updated != text:
            atomic_replace(target, updated.encode('utf-8'))
        tracked = sorted(tracked_runtime(root))
        for probe in ('.concord/context-epoch.yaml', '.concord/epoch-publish.lock',
                      '.concord/atomic-replace-attempts/probe-epoch.jsonl',
                      '.concord/delegation-handoffs/HANDOFF-probe.json'):
            checked = subprocess.run(['git', '-C', str(root), 'check-ignore', '--no-index', '--quiet', '--', probe])
            if checked.returncode:
                raise ValueError('LOCAL_RUNTIME_EXCLUSION_NOT_EFFECTIVE')
    return {'state': 'TRACKED_RUNTIME' if tracked else 'CONFIGURED', 'configured': True,
            'tracked_runtime': tracked, 'exclude_path': str(target.resolve()), 'patterns': list(PATTERNS)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project-root', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = configure(args.project_root)
        print(json.dumps(result))
        raise SystemExit(2 if result['tracked_runtime'] else 0)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({'state': 'BLOCKED', 'reason': str(exc), 'configured': False}))
        raise SystemExit(2)
