from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator

SCHEMA_VERSION = "5"

STANDARD_AGENTS: tuple[tuple[str, str], ...] = (
    ("claude", "anthropic"),
    ("codex", "openai"),
    ("gemini", "google"),
    ("agy", "google"),
    ("dsh", "ollama"),
)

STANDARD_AGENT_PROVIDERS: dict[str, str] = dict(STANDARD_AGENTS)

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS project_config (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agents (
        agent_id TEXT PRIMARY KEY,
        configured_model TEXT NOT NULL,
        effective_family TEXT NOT NULL CHECK (
            effective_family IN ('anthropic', 'openai', 'google', 'deepseek', 'moonshot', 'zhipu', 'other')
        ),
        provider TEXT NOT NULL,
        locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
        allowed INTEGER NOT NULL DEFAULT 0 CHECK (allowed IN (0, 1)),
        session_id TEXT,
        config_generation INTEGER NOT NULL DEFAULT 1 CHECK (config_generation >= 1),
        write_block_status TEXT NOT NULL DEFAULT 'UNVERIFIED' CHECK (
            write_block_status IN ('UNVERIFIED', 'VERIFIED', 'BREACHED')
        ),
        write_block_override INTEGER NOT NULL DEFAULT 0 CHECK (write_block_override IN (0, 1)),
        last_check_status TEXT,
        last_check_at TEXT,
        CHECK (NOT (write_block_status = 'BREACHED' AND write_block_override = 1))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        spec_path TEXT NOT NULL DEFAULT '',
        is_core INTEGER NOT NULL DEFAULT 0 CHECK (is_core IN (0, 1)),
        writer_id TEXT NOT NULL REFERENCES agents(agent_id),
        status TEXT NOT NULL CHECK (status IN ('OPEN', 'AWAITING_USER', 'CLOSED')),
        current_round INTEGER NOT NULL DEFAULT 1,
        turn_role TEXT NOT NULL CHECK (turn_role IN ('WRITER', 'REVIEWERS', 'USER', 'NONE')),
        turn_owner TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS task_reviewers (
        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
        agent_id TEXT NOT NULL REFERENCES agents(agent_id),
        is_mandatory INTEGER NOT NULL CHECK (is_mandatory IN (0, 1)),
        PRIMARY KEY (task_id, agent_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS writer_lock (
        singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
        task_id TEXT NOT NULL REFERENCES tasks(task_id),
        agent_id TEXT NOT NULL REFERENCES agents(agent_id),
        acquired_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rounds (
        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
        round_num INTEGER NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('WRITING', 'REVIEWING', 'REVIEWED', 'INCOMPLETE')),
        commit_sha TEXT,
        tree_sha TEXT,
        writer_summary TEXT,
        opened_at TEXT NOT NULL,
        closed_at TEXT,
        PRIMARY KEY (task_id, round_num)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS review_assignments (
        task_id TEXT NOT NULL,
        round_num INTEGER NOT NULL,
        agent_id TEXT NOT NULL REFERENCES agents(agent_id),
        is_mandatory INTEGER NOT NULL CHECK (is_mandatory IN (0, 1)),
        commit_sha TEXT NOT NULL,
        state TEXT NOT NULL CHECK (
            state IN ('PENDING', 'RUNNING', 'ACCEPTED', 'FAILED', 'SKIPPED', 'CLOSED_LATE')
        ),
        attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 2),
        claim_token TEXT,
        runner_pid INTEGER,
        runner_started_at TEXT,
        active_pid INTEGER,
        active_pid_started_at TEXT,
        started_at TEXT,
        finished_at TEXT,
        accepted_submission_id INTEGER,
        last_error TEXT,
        PRIMARY KEY (task_id, round_num, agent_id),
        FOREIGN KEY (task_id, round_num) REFERENCES rounds(task_id, round_num) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS review_submissions (
        submission_id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        round_num INTEGER NOT NULL,
        agent_id TEXT NOT NULL REFERENCES agents(agent_id),
        attempt_num INTEGER NOT NULL,
        claim_token TEXT,
        commit_sha TEXT NOT NULL,
        tree_sha TEXT NOT NULL,
        observed_head_after TEXT,
        observed_tree_after TEXT,
        real_model TEXT,
        model_source TEXT CHECK (model_source IN ('reported', 'requested') OR model_source IS NULL),
        provider TEXT NOT NULL,
        locality TEXT NOT NULL CHECK (locality IN ('cloud', 'local')),
        duration_ms INTEGER NOT NULL CHECK (duration_ms >= 0),
        exit_code INTEGER NOT NULL,
        termination_reason TEXT NOT NULL,
        worktree_clean INTEGER NOT NULL CHECK (worktree_clean IN (0, 1)),
        verdict TEXT CHECK (verdict IN ('FINDINGS', 'NO_FINDINGS') OR verdict IS NULL),
        disposition TEXT NOT NULL CHECK (disposition IN ('ACCEPTED', 'REJECTED', 'LATE_IGNORED')),
        rejection_reason TEXT,
        report_markdown TEXT NOT NULL,
        raw_stderr TEXT,
        received_at TEXT NOT NULL,
        CHECK (
            disposition != 'ACCEPTED'
            OR (real_model IS NOT NULL AND real_model != '' AND model_source IS NOT NULL AND verdict IS NOT NULL AND worktree_clean = 1)
        ),
        FOREIGN KEY (task_id, round_num) REFERENCES rounds(task_id, round_num) ON DELETE CASCADE
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_accepted_submission
        ON review_submissions(task_id, round_num, agent_id)
        WHERE disposition = 'ACCEPTED'
    """,
    """
    CREATE TABLE IF NOT EXISTS notifications (
        notification_id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
        round_num INTEGER NOT NULL,
        target_role TEXT NOT NULL CHECK (target_role IN ('WRITER', 'REVIEWER', 'USER')),
        target_agent TEXT,
        event_type TEXT NOT NULL CHECK (
            event_type IN ('REVIEW_REQUESTED', 'ROUND_REVIEWED', 'ROUND_INCOMPLETE', 'USER_APPROVAL_NEEDED')
        ),
        payload_json TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('PENDING', 'SENDING', 'SENT', 'SKIPPED', 'UNCERTAIN')),
        claim_token TEXT,
        claiming_pid INTEGER,
        claimed_at TEXT,
        attempt_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        dispatched_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_log (
        audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor TEXT NOT NULL,
        command TEXT NOT NULL,
        task_id TEXT,
        reason TEXT NOT NULL,
        details_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)


def connect_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_ro(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA query_only = ON")
    return conn


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        raise
    else:
        if conn.in_transaction:
            conn.execute("COMMIT")


def ensure_schema(conn: sqlite3.Connection) -> None:
    for stmt in SCHEMA_STATEMENTS:
        conn.execute(stmt)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if "spec_path" not in columns:
        try:
            conn.execute("ALTER TABLE tasks ADD COLUMN spec_path TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()}
            if "spec_path" not in columns:
                raise
