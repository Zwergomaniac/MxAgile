"""Resolve Git staging/commit targets without mutating the real index or running filters."""
from pathlib import Path
import os
import subprocess


class TargetResolutionError(ValueError):
    pass


def _git(cwd, *args):
    result = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True,
                            env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}, timeout=30)
    if result.returncode or len(result.stdout) > 16_000_000:
        raise TargetResolutionError('GIT_TARGET_RESOLUTION_UNAVAILABLE')
    return result.stdout


def protected(path):
    path = path.replace('\\', '/').casefold()
    return (path.startswith(('.mxagile/tools/', '.mxagile/state/', '.concord/'))
            or path in {'.mxagile/tools', '.mxagile/state', '.concord'})


def affected(root, tokens):
    """Tokens belong to one direct Git command; paths are returned repository-relative."""
    root = Path(root).resolve()
    if not tokens or Path(tokens[0].replace('\\', '/')).name.lower() not in {'git', 'git.exe'}:
        return None
    args = list(tokens[1:])
    cwd = root
    while args and args[0].startswith('-'):
        option = args.pop(0)
        if option in {'--no-pager', '--literal-pathspecs', '--no-optional-locks'}:
            continue
        if option != '-C' or not args:
            raise TargetResolutionError('GIT_CONTEXT_NOT_BOUND')
        cwd = (cwd / args.pop(0)).resolve()
    if not args:
        return None
    operation = args.pop(0)
    if operation not in {'add', 'commit', 'rm', 'restore', 'reset', 'clean'}:
        return set()
    if Path(os.fsdecode(_git(cwd, 'rev-parse', '--show-toplevel')).strip()).resolve() != root:
        raise TargetResolutionError('GIT_WORKTREE_NOT_BOUND')
    paths, tracked_only, force, all_tracked = [], False, False, False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--':
            paths.extend(args[index + 1:])
            break
        if arg in {'-m', '--message', '-F', '--file', '--pathspec-from-file'}:
            index += 1
            if index >= len(args):
                raise TargetResolutionError('GIT_TARGET_ARGUMENT_MISSING')
            if arg == '--pathspec-from-file':
                raise TargetResolutionError('GIT_PATHSPEC_FILE_NOT_BOUND')
        elif arg in {'-u', '--update'}:
            tracked_only = True
        elif arg in {'-a', '--all'} and operation == 'commit':
            all_tracked = True
        elif arg in {'-f', '--force'}:
            force = True
        elif arg in {'-n', '--dry-run'}:
            return set()
        elif arg.startswith('-'):
            # Unknown options may widen the operation; conservatively inspect every target.
            known = {'-A', '--all', '-v', '--verbose', '--refresh', '--ignore-errors',
                     '--ignore-missing', '--intent-to-add', '-N', '--amend', '--no-edit',
                     '--allow-empty', '--allow-empty-message', '--signoff', '-s', '--quiet', '-q'}
            if arg not in known and not arg.startswith(('--message=', '-m')):
                paths = []
                all_tracked = True
                break
        else:
            paths.append(arg)
        index += 1
    result = set()
    def collect(*command):
        result.update(os.fsdecode(path) for path in _git(cwd, *command).split(b'\0') if path)
    if operation == 'commit':
        collect('diff', '--cached', '--name-only', '--no-renames', '-z')
        if not paths and not all_tracked:
            return result
    collect('diff-files', '--name-only', '--no-renames', '-z', '--', *paths)
    if operation not in {'add', 'commit'}:
        collect('ls-files', '--full-name', '--cached', '-z', '--', *paths)
    if (operation != 'commit' and not tracked_only) or (paths and not all_tracked):
        options = [] if force else ['--exclude-standard']
        collect('ls-files', '--full-name', '--others', '-z', *options, '--', *paths)
    return result
