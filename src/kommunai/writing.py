"""Start the writer of a task with its own model and settings, so that nobody has to guess a command line.

The writer works in the project and may only change files there; Codex may also run programs inside its
sandbox. Measured on 2026-12-29 with real write attempts (docs/abilities.md).
"""
from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any
import uuid

from . import background
from .abilities import Job, WorkError, _folder, _load, _log, _policy, _save, look_up
from .core import EXIT_CONFLICT, EXIT_INTERNAL, EXIT_NOT_FOUND, EXIT_PERMISSION_DENIED, EXIT_USAGE, KommunEngine, _default_clock
from .db import connect_ro
from .drivers.base import CliDriver, Launch, _git

WRITERS = ("agy", "claude", "codex", "dsh")
_TIMEOUT_SEC = 1800.0
# The start is saved a moment before the process is recorded.
_START_GRACE_SEC = 30.0


def writer_problem(row: dict[str, Any] | None, local_only: bool) -> str | None:
    if row is None or not row["allowed"]:
        return "not allowed in this project"
    if row["agent_id"] not in WRITERS:
        return "KommunAI cannot start this agent as a writer"
    if row["configured_model"] == "unknown" or (row["write_block_status"] != "VERIFIED" and not row["write_block_override"]):
        return "not checked yet"
    if local_only and row["locality"] != "local":
        return "runs in the cloud, but this project is local only"
    return None


def allow_writing(agent: str, launch: Launch, scratch: Path, repo: Path) -> Launch:
    """Turn the read-only start of a reviewer into one that may write in the project, and nowhere else."""
    argv = list(launch.argv)
    if agent in ("codex", "dsh"):
        argv[argv.index("read-only")] = "workspace-write"
    if agent == "codex":
        # Without this Codex may let itself leave the sandbox.
        argv[-1:] = ["-c", 'approval_policy="never"', argv[-1]]
    elif agent == "claude":
        argv[argv.index("default")] = "acceptEdits"
    elif agent == "agy":
        path = scratch / "settings.json"
        settings = json.loads(path.read_text("utf-8"))
        settings["permissions"] = {
            "allow": [f"{tool}({repo})" for tool in ("read_file", "write_file", "edit_file")],
            "deny": [f"{tool}({repo / '.git'})" for tool in ("write_file", "edit_file")] + ["command(*)", "mcp(*)"],
        }
        path.write_text(json.dumps(settings), encoding="utf-8")
    return Launch(argv, launch.stdin_text, launch.env, launch.outside_repo)


def _driver(agent: str) -> CliDriver:
    from .drivers import get_default_drivers

    driver = get_default_drivers()[agent]
    read_only = driver.build_launch
    driver.build_launch = lambda prompts, model, scratch, repo: allow_writing(  # type: ignore[method-assign]
        agent, read_only(prompts, model, scratch, repo), scratch, repo
    )
    return driver


def _task(root: Path, task_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    conn = connect_ro(root / "coordination" / "state.db")
    try:
        task = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        lock = conn.execute("SELECT * FROM writer_lock WHERE singleton_id = 1").fetchone()
    finally:
        conn.close()
    if task is None:
        raise WorkError(EXIT_NOT_FOUND, f"Task '{task_id}' not found.")
    return dict(task), dict(lock) if lock else None


def _allowed_writer(root: Path, agent: str) -> dict[str, Any]:
    agents, local_only = _policy(root)
    problem = writer_problem(agents.get(agent), local_only)
    if problem:
        raise WorkError(EXIT_PERMISSION_DENIED, f"{agent} cannot write now: {problem}. Tell the user.")
    return agents[agent]


def give_writing(root: Path, engine: KommunEngine, task_id: str, instructions: str, start: Any = background.start_job) -> Job:
    """Take the writer lock for the writer of the task and start it in the background."""
    if not instructions.strip():
        raise WorkError(EXIT_USAGE, "'instructions' is empty.")
    try:
        with background.exclusive(background.job_log(root, "write")):
            task, _ = _task(root, task_id)
            agent = str(task["writer_id"])
            row = _allowed_writer(root, agent)
            last = latest_writing(root, task_id)
            if last and last["state"] == "RUNNING":
                raise WorkError(EXIT_CONFLICT, f"{last['agent']} already writes this task (job {last['id']}).")
            locked = engine.lock_task(agent, task_id)
            if not locked.ok:
                raise WorkError(locked.exit_code, locked.error or "The writer lock is taken.")
            job: Job = {
                "id": uuid.uuid4().hex[:12], "ability": "write", "task_id": task_id, "round": task["current_round"],
                "agent": agent, "model": row["configured_model"], "instructions": instructions, "files": [],
                "created_at": _default_clock(), "started": time.time(), "state": "RUNNING",
            }
            try:
                folder = _folder(root, job["id"])
                folder.mkdir(parents=True)
                if not folder.resolve().is_relative_to(root):
                    raise WorkError(EXIT_CONFLICT, "coordination/work leads out of the project.")
                (folder / ".gitignore").write_text("*\n", encoding="utf-8")
                _save(folder, job)
                start(root, _log(root, job["id"]), "work", job["id"])
            except (OSError, WorkError) as exc:
                if (folder / "job.json").is_file():
                    _save(folder, {**job, "state": "FAILED", "error": f"The writer could not be started: {exc}"})
                engine.unlock_task(agent, task_id)
                raise
            return job
    except OSError as exc:
        raise WorkError(
            EXIT_CONFLICT, f"The writer could not be started now; perhaps the user is just deciding about a task: {exc}"
        ) from exc


def latest_writing(root: Path, task_id: str) -> Job | None:
    """The last start of a writer for this task; a process that died counts as failed."""
    found: list[Job] = []
    for path in (root / "coordination" / "work").glob("*/job.json"):
        try:
            job = json.loads(path.read_text("utf-8"))
            if job["ability"] == "write" and job["task_id"] == task_id and job["id"] == path.parent.name:
                found.append({**job, "started": float(job["started"])})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not found:
        return None
    last = max(found, key=lambda job: job["started"])
    if last["state"] == "RUNNING" and time.time() - last["started"] > _START_GRACE_SEC:
        return look_up(root, last["id"])
    return last


def _prompt(root: Path, task: dict[str, Any], job: Job) -> str:
    commands = (
        "You may run the tests of the project; there is no network."
        if job["agent"] == "codex"
        else "You cannot run commands in this session, so do not try; the coordinator runs the tests."
    )
    return "\n".join([
        f"You are the writer of the task {job['task_id']} in the Git project {root}.",
        f"First read {task['spec_path']} and the files it names, then do the work completely with your file tools.",
        commands,
        "Do not commit, do not use kommunai and do not touch .git/ or coordination/; the coordinator does that. "
        "Change only what the task needs. Save text files as UTF-8.",
        "Finish with a short report: changed files, decisions where the task said nothing, what you did not check.",
        "If you cannot do the work, answer only CANNOT and the reason.",
        "", "From the coordinator:", job["instructions"],
    ])


def _git_settings(root: Path) -> dict[str, bytes]:
    """The files in .git that can make a later Git command run a program."""
    common = (root / _git(root, "rev-parse", "--git-common-dir").strip()).resolve()
    own = (root / _git(root, "rev-parse", "--git-dir").strip()).resolve()
    places = [common / "config", common / "hooks", common / "info", own / "config.worktree"]
    files = [path for place in places for path in (place.rglob("*") if place.is_dir() else [place])]
    return {str(path): path.read_bytes() for path in files if path.is_file()}


def write(root: Path, job: Job, driver: CliDriver | None = None) -> None:
    """Runs in the process of the job. On a failure the writer lock is free again."""
    engine = KommunEngine(root, confirm_fn=lambda _: False)
    try:
        _write(root, job, driver or _driver(job["agent"]))
    except BaseException:
        engine.unlock_task(job["agent"], job["task_id"])
        raise


def _write(root: Path, job: Job, driver: CliDriver) -> None:
    # Permission, turn and lock can have changed since the start was asked for.
    row = _allowed_writer(root, job["agent"])
    task, lock = _task(root, job["task_id"])
    if row["configured_model"] != job["model"]:
        raise WorkError(EXIT_CONFLICT, "The model of the agent changed; start the writer again.")
    if (task["turn_owner"], task["current_round"]) != (job["agent"], job["round"]) or lock is None or (
        lock["task_id"], lock["agent_id"]
    ) != (job["task_id"], job["agent"]):
        raise WorkError(EXIT_CONFLICT, "It is no longer the turn of this writer.")
    if driver.locality_of(job["model"]) != row["locality"]:
        raise WorkError(EXIT_PERMISSION_DENIED, f"{job['model']} does not run where the settings say ({row['locality']}).")
    before = _git_settings(root)
    result, _ = driver._run([_prompt(root, task, job)], job["model"], root, _TIMEOUT_SEC)
    after = _git_settings(root)
    touched = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if touched:
        # No Git command here: the changed settings could run a program.
        raise WorkError(
            EXIT_CONFLICT, f"{job['agent']} or another program changed Git settings: {', '.join(touched)}. "
            "Show this to the user and use no Git command before the files were looked at."
        )
    job["changed"] = [
        line for line in _git(root, "status", "--porcelain", "--untracked-files=all").splitlines()
        if not line[3:].startswith("coordination/")
    ]
    text = driver._read_answer(result).text.strip()
    if result.termination_reason != "COMPLETED" or result.exit_code != 0 or not text:
        detail = " ".join(result.stderr.split())[-400:]
        raise WorkError(
            EXIT_INTERNAL, f"{job['agent']} did not finish ({result.termination_reason}, exit code {result.exit_code}). {detail}".strip()
        )
    if text.lstrip("*` ").startswith("CANNOT"):
        raise WorkError(EXIT_INTERNAL, f"{job['agent']} says: {text[:600]}")
    job["answer"] = text


# Another writer -------------------------------------------------------


def successors(task: dict[str, Any], mandatory: list[str], agents: list[dict[str, Any]], local_only: bool) -> list[str]:
    """Agents that can take over; a reviewer can too if another mandatory reviewer stays."""
    return [
        row["agent_id"] for row in agents
        if row["agent_id"] != task["writer_id"] and writer_problem(row, local_only) is None
        and set(mandatory) - {row["agent_id"]}
    ]
