from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional


DEFAULT_OPENCODE_CLI = r'C:\Users\Badistricia\AppData\Local\Programs\ai.opencode.desktop\opencode-cli.exe'
DEFAULT_OPENCODE_MODEL = 'opencode-go/deepseek-v4.1-flash#high'


@dataclass
class RescuePolicy:
    enable: bool = True
    opencode_cli: str = DEFAULT_OPENCODE_CLI
    model: str = DEFAULT_OPENCODE_MODEL
    timeout_seconds: int = 300
    max_per_task_24h: int = 2
    max_global_24h: int = 5
    trigger_failure_count: int = 2
    worktree_root: Path = field(default_factory=lambda: Path('.ai_rescue_worktrees'))
    report_root: Path = field(default_factory=lambda: Path('log/ai_rescue'))


@dataclass
class RescueContext:
    config_name: str
    task: str
    error_type: str
    error_message: str
    error_dir: Optional[Path] = None
    screenshots: List[Path] = field(default_factory=list)
    log_tail: str = ''
    failure_count: int = 0


@dataclass
class RescueResult:
    status: str  # 'completed' | 'blocked_by_guard' | 'disabled' | 'cli_missing' | 'timeout' | 'failed'
    category: str = 'unknown'  # 'new_popup' | 'asset_mismatch' | 'logic_bug' | 'network_or_maintenance' | 'unknown'
    branch_name: Optional[str] = None
    worktree_path: Optional[Path] = None
    report_path: Optional[Path] = None
    has_patch: bool = False
    summary: str = ''
    exit_code: Optional[int] = None
