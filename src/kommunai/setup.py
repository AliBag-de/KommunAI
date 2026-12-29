"""Prepare a project in one step: files, permissions, models and the write-block check.

The models last approved on this computer are remembered, so a new project needs one answer
instead of one per agent. The confirmation always shows every value that will be stored.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from typing import Any, Callable, Iterable

from .core import (
    CODE_NAMES,
    EXIT_CONFLICT,
    EXIT_INTERNAL,
    EXIT_NOT_FOUND,
    EXIT_PERMISSION_DENIED,
    EXIT_USAGE,
    KommunEngine,
    derive_effective_family,
)
from .db import STANDARD_AGENTS, connect_ro, connect_rw, immediate_transaction
from .types import CommandResult

# Only for an agent that was never set up on this computer.
SUGGESTED_MODELS = {
    "claude": "claude-opus-5-6",
    "codex": "gpt-6.3-astra",
    "agy": "Gemini Neon (High)",
    "dsh": "deepseek-v4.1-flash:cloud",
}
MAX_MODEL_CHARS = 300
_ROWS = (
    "SELECT agent_id, configured_model, locality, allowed, write_block_status, write_block_override, "
    "config_generation, (SELECT value FROM project_config WHERE key = 'require_local') AS require_local "
    "FROM agents ORDER BY agent_id"
)


@dataclass(frozen=True)
class Step:
    agent_id: str
    model: str
    locality: str
    new_model: bool
    new_permission: bool
    needs_check: bool
    ends_exception: bool


@dataclass
class Plan:
    """What the user is asked to approve. `rows` is None while the project has no database."""

    rows: list[tuple[Any, ...]] | None = None
    steps: list[Step] = field(default_factory=list)
    # Allowed agents without a known model; the others are prepared without them.
    skipped: list[str] = field(default_factory=list)
    error: CommandResult | None = None

    @property
    def done(self) -> bool:
        return self.rows is not None and not any(
            step.new_model or step.new_permission or step.needs_check for step in self.steps
        )

    @property
    def model_missing(self) -> str | None:
        if not self.skipped:
            return None
        names = ", ".join(self.skipped)
        return f"No model is known for {names}; run 'kommunai setup --model {self.skipped[0]}=<model>' or set it in the panel."


def _result(exit_code: int, line: str = "", error: str | None = None, data: dict[str, Any] | None = None) -> CommandResult:
    return CommandResult(exit_code == 0, exit_code, CODE_NAMES[exit_code], "setup", line, error, data or {})


# Models of this computer ----------------------------------------------


def _memory_file() -> Path:
    return Path(os.environ.get("KOMMUNAI_HOME") or Path.home() / ".kommunai") / "models.json"


def _plain_model(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_MODEL_CHARS and value.isprintable() and value == value.strip()


def remembered_models() -> dict[str, str]:
    try:
        stored = json.loads(_memory_file().read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    known = dict(STANDARD_AGENTS)
    if not isinstance(stored, dict):
        return {}
    return {agent: model for agent, model in stored.items() if agent in known and _plain_model(model) and model != "unknown"}


def remember_models(models: dict[str, str]) -> None:
    """Best effort: a project that is ready must not fail because of this file."""
    path = _memory_file()
    merged = {**remembered_models(), **models}
    name = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=path.name, dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(merged, out, ensure_ascii=False, indent=1)
        os.replace(name, path)
    except OSError:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def _installed(agent_id: str) -> bool:
    from .drivers.base import DriverError, resolve_command

    try:
        return bool(resolve_command(agent_id))
    except (DriverError, OSError):
        return False


def _is_git_top(root: Path) -> bool:
    try:
        found = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
            text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return found.returncode == 0 and os.path.samefile(found.stdout.strip(), root)
    except (OSError, subprocess.SubprocessError):
        return False


# Plan -----------------------------------------------------------------


def not_ready(agents: Iterable[dict[str, Any]]) -> list[str]:
    """Allowed agents that cannot review yet. A breached agent is its own decision."""
    return [
        agent["agent_id"] for agent in agents
        if agent["allowed"] and agent["write_block_status"] != "BREACHED" and (
            agent["configured_model"] == "unknown"
            or (agent["write_block_status"] != "VERIFIED" and not agent["write_block_override"])
        )
    ]


def make_plan(engine: KommunEngine, agents: list[str] | None = None, models: dict[str, str] | None = None) -> Plan:
    pre = engine._precheck("setup", require_initialized=False)
    if pre is not None:
        return Plan(error=pre)
    models = dict(models or {})
    root = engine.project_root
    if not _is_git_top(root):
        return Plan(error=_result(EXIT_NOT_FOUND, error=f"'{root}' is not the top folder of a Git project; run 'git init' there first."))
    for agent, model in models.items():
        if not _plain_model(model) or model == "unknown":
            return Plan(error=_result(EXIT_USAGE, error=f"--model {agent}=... needs one plain line of at most {MAX_MODEL_CHARS} characters."))
    try:
        rows = _read_rows(engine)
    except sqlite3.Error as exc:
        return Plan(error=_result(EXIT_INTERNAL, error=f"Database error in setup: {exc}"))
    current = {row[0]: row for row in rows or [(agent, "unknown", "cloud", 0, "UNVERIFIED", 0, 1, "0") for agent, _ in STANDARD_AGENTS]}
    known = {**SUGGESTED_MODELS, **remembered_models()}
    named = {*(agents or []), *models}
    if agents is None:
        agents = [agent for agent, row in current.items() if row[3]]
        if not agents:
            found = [agent for agent in current if agent in known and _installed(agent)]
            agents = [agent for agent in found if agent in remembered_models()] or found
    wanted = sorted({*agents, *models})
    if not wanted:
        return Plan(error=_result(EXIT_NOT_FOUND, error="No agent program was found on this computer; name them with --agents."))

    plan = Plan(rows=rows)
    for agent in wanted:
        if agent not in current:
            return Plan(error=_result(EXIT_NOT_FOUND, error=f"Agent '{agent}' not found."))
        _, old_model, locality, allowed, write_block, override, _, require_local = current[agent]
        model = models.get(agent) or (old_model if old_model != "unknown" else known.get(agent))
        if model is None:
            plan.skipped.append(agent)
            if agent in named:
                return Plan(error=_result(EXIT_USAGE, error=plan.model_missing))
            continue
        new_model = model != old_model
        if new_model:
            driver = engine._drivers.get(agent)
            locality = driver.locality_of(model) if hasattr(driver, "locality_of") else getattr(driver, "locality", "cloud")
        if require_local == "1" and locality != "local":
            return Plan(error=_result(
                EXIT_PERMISSION_DENIED, error=f"This project allows local models only, but '{agent}' runs {model} in the cloud."
            ))
        verified = write_block == "VERIFIED" or (override and write_block != "BREACHED")
        plan.steps.append(Step(agent, model, locality, new_model, not allowed, new_model or not verified, bool(override and new_model)))
    if plan.done and plan.skipped:
        return Plan(error=_result(EXIT_USAGE, error=plan.model_missing))
    return plan


def _read_rows(engine: KommunEngine) -> list[tuple[Any, ...]] | None:
    if not engine._db_path.is_file():
        return None
    conn = connect_ro(engine._db_path)
    try:
        return [tuple(row) for row in conn.execute(_ROWS)]
    finally:
        conn.close()


def describe(root: Path, plan: Plan) -> str:
    lines = [
        f"  {step.agent_id}: {step.model} ({step.locality})"
        + (" - its write-block exception ends" if step.ends_exception else "")
        for step in plan.steps
    ]
    return "\n".join([f"setup {root}: allow these agents in this project, set their models and check each once", *lines, ""])


# Apply ----------------------------------------------------------------


def store_plan(engine: KommunEngine, plan: Plan) -> CommandResult | dict[str, int]:
    """Write an approved plan if nothing changed since. Returns the settings version of each agent."""
    if plan.rows is None:
        if engine._db_path.exists():
            return _result(EXIT_CONFLICT, error="The project was set up by another program meanwhile; nothing was written.")
        created = engine.init_project()
        if not created.ok:
            return created
    try:
        conn = connect_rw(engine._db_path)
        try:
            with immediate_transaction(conn):
                rows = [tuple(row) for row in conn.execute(_ROWS)]
                untouched = all(row[1] == "unknown" and not row[3] and row[7] == "0" for row in rows)
                if rows != plan.rows if plan.rows is not None else not untouched:
                    return _result(EXIT_CONFLICT, error="The settings changed after the confirmation; nothing was written.")
                for step in plan.steps:
                    if step.new_model:
                        # Same rule as `agents configure`: only a clean check removes BREACHED.
                        conn.execute(
                            """
                            UPDATE agents SET configured_model = ?, effective_family = ?, locality = ?,
                                   write_block_override = 0, config_generation = config_generation + 1,
                                   write_block_status = CASE write_block_status WHEN 'BREACHED' THEN 'BREACHED' ELSE 'UNVERIFIED' END
                             WHERE agent_id = ?
                            """,
                            (step.model, derive_effective_family(step.model), step.locality, step.agent_id),
                        )
                    if step.new_permission:
                        conn.execute("UPDATE agents SET allowed = 1, write_block_override = 0 WHERE agent_id = ?", (step.agent_id,))
                if any(step.new_model or step.new_permission for step in plan.steps):
                    engine._record_audit(
                        conn, command="setup", reason="setup",
                        details={"agents": [
                            {"agent_id": step.agent_id, "model": step.model, "locality": step.locality} for step in plan.steps
                        ]},
                    )
                generations = {row[0]: int(row[6]) for row in conn.execute(_ROWS)}
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return _result(EXIT_INTERNAL, error=f"Database error in setup: {exc}")
    remember_models({step.agent_id: step.model for step in plan.steps})
    return generations


def run_setup(
    engine: KommunEngine,
    agents: list[str] | None = None,
    models: dict[str, str] | None = None,
    timeout_sec: float = 180.0,
    say: Callable[[str], None] = lambda text: print(text, file=sys.stderr, flush=True),
) -> CommandResult:
    plan = make_plan(engine, agents, models)
    if plan.error is not None:
        return plan.error
    names = ",".join(step.agent_id for step in plan.steps)
    if plan.done:
        return _result(0, f"SETUP_READY agents={names}", data={"agents": names.split(",")})
    if not engine._confirm_user(describe(engine.project_root, plan)):
        return _result(EXIT_PERMISSION_DENIED, error="Interactive user confirmation failed or timed out for 'setup'.")
    stored = store_plan(engine, plan)
    if isinstance(stored, CommandResult):
        return stored

    pending = [step.agent_id for step in plan.steps if step.needs_check]
    checks: list[CommandResult] = []
    if pending:
        say(f"Checking {', '.join(pending)} at the same time. This can take a few minutes...")
        with ThreadPoolExecutor(max_workers=len(pending)) as pool:
            checks = list(pool.map(
                lambda agent: engine.check_agents(agent, timeout_sec=timeout_sec, expected_generation=stored[agent]), pending
            ))
    lines = [check.stdout_line for check in checks if check.stdout_line]
    failed = [(agent, check) for agent, check in zip(pending, checks) if not check.ok]
    # A finished check can still leave the write block unproven, and permissions can change meanwhile.
    ready = {
        row[0] for row in _read_rows(engine) or []
        if row[3] and (row[4] == "VERIFIED" or row[5]) and (row[7] != "1" or row[2] == "local")
    }
    unready = [step.agent_id for step in plan.steps if step.agent_id not in ready or step.agent_id in dict(failed)]
    unready += plan.skipped
    data = {"agents": [step.agent_id for step in plan.steps], "not_ready": unready}
    if unready:
        reasons = "; ".join([*(str(check.error) for _, check in failed), *([plan.model_missing] if plan.skipped else [])])
        reasons = reasons or "not allowed any more, or the write block could not be proven"
        exit_code = failed[0][1].exit_code if failed else EXIT_PERMISSION_DENIED
        return _result(
            exit_code, "\n".join(lines), f"Not ready: {', '.join(unready)} ({reasons}). The others can work; run 'kommunai setup' again.", data
        )
    return _result(0, "\n".join([*lines, f"SETUP_READY agents={names}"]), data=data)
