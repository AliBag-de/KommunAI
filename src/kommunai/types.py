from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
import threading

@dataclass(frozen=True)
class CommandResult:
    ok: bool
    exit_code: int               # 0, 2..10 (Bolum 2)
    code: str                    # "EXIT_OK", "EXIT_CONFLICT", vb.
    command: str
    stdout_line: str
    error: str | None = None
    data: dict[str, Any] | None = None

@dataclass(frozen=True)
class ProcessStartInfo:
    pid: int
    started_at_iso: str

@dataclass(frozen=True)
class ProcessSpec:
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    timeout_sec: float = 900.0
    stdin_text: str | None = None
    cancel_event: threading.Event | None = None
    on_start: Callable[[ProcessStartInfo], None] | None = None

@dataclass(frozen=True)
class ProcessResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool
    termination_reason: str      # "COMPLETED" | "TIMEOUT" | "NON_ZERO_EXIT" | "CRASHED" | "CANCELLED"
    empty_output: bool
    pid: int | None = None
    started_at_iso: str | None = None

@dataclass(frozen=True)
class ExpectedReviewMeta:
    task_id: str
    round_num: int
    agent_id: str
    commit_sha: str
    tree_sha: str
    expected_provider: str
    expected_locality: str       # "cloud" | "local"
    expected_duration_ms: int
    expected_exit_code: int = 0
    expected_termination_reason: str = "COMPLETED"

@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None
    error_code: str | None       # Bkz. Bolum 5.2 (satir 6..16 kodlari)
    error_detail: str | None
    normalized_markdown: str

@dataclass(frozen=True)
class ReviewRequest:
    task_id: str
    round_num: int
    attempt_num: int
    agent_id: str
    configured_model: str
    commit_sha: str
    tree_sha: str
    worktree_dir: Path
    prompt_text: str
    expected_locality: str       # "cloud" | "local", from the claimed agent settings
    timeout_sec: float = 900.0
    cancel_event: threading.Event | None = None
    on_process_start: Callable[[ProcessStartInfo], None] | None = None

@dataclass(frozen=True)
class DriverOutput:
    agent_id: str
    real_model: str | None
    model_source: str | None     # "reported" | "requested" | None
    provider: str
    locality: str                # "cloud" | "local"
    head_before: str
    tree_before: str
    head_after: str
    tree_after: str
    worktree_clean: bool         # git status --porcelain --ignored == ""
    process_result: ProcessResult
    candidate_markdown: str

@dataclass(frozen=True)
class RoundReportBadge:
    agent_id: str
    real_model: str
    model_source: str            # "reported" | "requested"
    disposition: str             # "ACCEPTED" | "LATE_IGNORED"
    verdict: str | None          # "FINDINGS" | "NO_FINDINGS" | None

@dataclass(frozen=True)
class RoundViewItem:
    round_num: int
    state: str
    commit_sha: str | None
    writer_summary: str | None
    mandatory_accepted: int
    mandatory_total: int
    optional_accepted: int
    optional_total: int
    late_optional: int = 0
    reports: tuple[RoundReportBadge, ...] = ()

@dataclass(frozen=True)
class TaskViewSnapshot:
    task_id: str
    title: str
    spec_path: str
    status: str
    is_core: bool
    writer_id: str
    mandatory_reviewers: tuple[str, ...]
    optional_reviewers: tuple[str, ...]
    current_round: int
    turn_role: str
    turn_owner: str | None
    rounds: tuple[RoundViewItem, ...]

@dataclass(frozen=True)
class ReviewViewSnapshot:
    submission_id: int
    task_id: str
    round_num: int
    agent_id: str
    real_model: str
    model_source: str            # "reported" | "requested"
    provider: str
    locality: str
    commit_sha: str
    tree_sha: str
    duration_ms: int
    exit_code: int
    termination_reason: str
    verdict: str
    normalized_body: str

class AgentDriver(Protocol):
    agent_id: str
    provider: str
    locality: str
    def run_review(self, req: ReviewRequest) -> DriverOutput: ...
    def run_check(self, temp_repo: Path, configured_model: str, timeout_sec: float = 180.0) -> dict[str, Any]: ...
