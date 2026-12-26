import re
import subprocess
from pathlib import Path
from typing import Tuple


def _git(repo_root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ['git', *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        check=check,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def sanitize_branch_token(value: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '-', value or 'unknown').strip('-')
    return cleaned.lower() or 'unknown'


def create_rescue_worktree(repo_root: Path, worktree_root: Path, task: str, tag: str) -> Tuple[str, Path]:
    """Create an isolated git worktree + branch from current HEAD without touching main workspace."""
    token = sanitize_branch_token(task)
    branch_name = f'ai-fix/{token}-{tag}'
    worktree_dir = (repo_root / worktree_root / f'{token}-{tag}').resolve()
    worktree_dir.parent.mkdir(parents=True, exist_ok=True)

    _git(repo_root, 'worktree', 'add', '-b', branch_name, str(worktree_dir), 'HEAD')
    return branch_name, worktree_dir


def finalize_rescue_worktree(repo_root: Path, branch_name: str, worktree_dir: Path, task: str) -> Tuple[bool, str]:
    """
    Commit candidate patch inside the isolated worktree if changes exist;
    otherwise clean up the empty worktree and delete the unused branch.
    Returns (has_patch, diff_stat).
    """
    status = _git(worktree_dir, 'status', '--porcelain', check=False).stdout.strip()
    if not status:
        _git(repo_root, 'worktree', 'remove', '--force', str(worktree_dir), check=False)
        _git(repo_root, 'branch', '-D', branch_name, check=False)
        return False, ''

    _git(worktree_dir, 'add', '-A', check=True)
    diff_stat = _git(worktree_dir, 'diff', '--cached', '--stat', check=False).stdout.strip()
    _git(
        worktree_dir,
        'commit',
        '-m',
        f'fix(ai-rescue): candidate patch for {task}',
        check=True,
    )
    # Remove worktree checkout directory after committing, keeping the branch intact for review.
    _git(repo_root, 'worktree', 'remove', '--force', str(worktree_dir), check=False)
    return True, diff_stat
