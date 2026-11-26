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
PATTERNS = ('/.concord/context-epoch.yaml', '/.concord/delegation-handoffs/')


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
        tracked = subprocess.run(['git', '-C', str(root), 'ls-files', '--', '.concord/context-epoch.yaml',
                                  '.concord/delegation-handoffs/'], capture_output=True, text=True, check=True).stdout.splitlines()
        for probe in ('.concord/context-epoch.yaml', '.concord/delegation-handoffs/HANDOFF-probe.json'):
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
