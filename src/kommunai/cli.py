from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import NoReturn

from .core import (
    CODE_NAMES,
    EXIT_INTERNAL,
    EXIT_OK,
    EXIT_USAGE,
    KommunEngine,
)
from .mcp import SETUP_CLIENTS, setup_client
from .setup import remember_models, run_setup
from .types import CommandResult

LF = chr(10)
CR = chr(13)

_VALUE_TAKING_FLAGS: frozenset[str] = frozenset(
    {
        "--allow-agents",
        "--agents",
        "--reason",
        "--session",
        "--model",
        "--locality",
        "--timeout",
        "--title",
        "--spec",
        "--writer",
        "--reviewers",
        "--optional-reviewers",
        "--from",
        "--expected-round",
        "--commit",
        "--summary",
        "--round",
        "--agent",
        "--for",
        "--interval",
    }
)


class _CliUsageError(Exception):
    def __init__(self, message: str, command: str = "cli") -> None:
        super().__init__(message)
        self.message = message
        self.command = command


class _ContractArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args: object, command_label: str = "cli", **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._command_label = command_label

    def error(self, message: str) -> NoReturn:
        raise _CliUsageError(message, command=self._command_label)


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _extract_global_flags(argv: list[str]) -> tuple[Path, bool, list[str]]:
    root_dir: Path | None = None
    json_mode = False
    remaining: list[str] = []

    i = 0
    n = len(argv)
    while i < n:
        tok = argv[i]
        if tok == "--":
            remaining.extend(argv[i:])
            break
        if tok == "--json":
            json_mode = True
            i += 1
            continue
        if tok == "--root":
            if i + 1 >= n:
                raise _CliUsageError("Option '--root' requires a directory argument.")
            root_dir = Path(argv[i + 1])
            i += 2
            continue
        if tok.startswith("--root="):
            val = tok.split("=", 1)[1]
            if not val:
                raise _CliUsageError("Option '--root' requires a non-empty directory argument.")
            root_dir = Path(val)
            i += 1
            continue
        if tok in _VALUE_TAKING_FLAGS:
            remaining.append(tok)
            if i + 1 < n:
                remaining.append(argv[i + 1])
                i += 2
            else:
                i += 1
            continue
        remaining.append(tok)
        i += 1

    return (root_dir if root_dir is not None else Path.cwd()), json_mode, remaining


def _split_csv_strict(raw: str, flag_name: str, command: str, allow_empty: bool = False) -> list[str]:
    stripped = raw.strip()
    if allow_empty and stripped in ("", "-"):
        return []
    parts = [p.strip() for p in raw.split(",")]
    if not parts or any(p == "" for p in parts):
        raise _CliUsageError(f"Invalid comma-separated list for {flag_name}: '{raw}'.", command=command)
    return parts


def _build_parser() -> _ContractArgumentParser:
    parser = _ContractArgumentParser(
        prog="kommunai",
        description="KommunAI local multi-agent coordination CLI",
        command_label="cli",
    )
    sub = parser.add_subparsers(dest="command", parser_class=_ContractArgumentParser)

    # 3.1 init
    p_init = sub.add_parser("init", command_label="init")
    p_init.add_argument("--allow-agents", dest="allow_agents", default=None)
    p_init.add_argument("--require-local", dest="require_local", action="store_true")
    p_init.add_argument("--migrate-v1", dest="migrate_v1", action="store_true")

    p_setup = sub.add_parser("setup", command_label="setup")
    p_setup.add_argument("--agents", default=None)
    p_setup.add_argument("--model", action="append", default=[], metavar="AGENT=MODEL")
    p_setup.add_argument("--timeout", dest="timeout_sec", type=float, default=180.0)

    # 3.2 agents
    p_agents = sub.add_parser("agents", command_label="agents")
    agents_sub = p_agents.add_subparsers(dest="agents_cmd", parser_class=_ContractArgumentParser)

    agents_sub.add_parser("list", command_label="agents")

    p_ag_allow = agents_sub.add_parser("allow", command_label="agents")
    p_ag_allow.add_argument("agent_csv")
    loc_grp = p_ag_allow.add_mutually_exclusive_group()
    loc_grp.add_argument("--require-local", dest="req_local", action="store_true")
    loc_grp.add_argument("--allow-cloud", dest="allow_cloud", action="store_true")
    p_ag_allow.add_argument(
        "--allow-unverified-write-block",
        dest="allow_unverified",
        action="store_true",
    )
    p_ag_allow.add_argument("--reason", default="")

    p_ag_bind = agents_sub.add_parser("bind", command_label="agents")
    p_ag_bind.add_argument("agent_id")
    p_ag_bind.add_argument("--session", required=True, dest="session_id")

    p_ag_cfg = agents_sub.add_parser("configure", command_label="agents")
    p_ag_cfg.add_argument("agent_id")
    p_ag_cfg.add_argument("--model", required=True)
    p_ag_cfg.add_argument("--locality", default=None)
    p_ag_cfg.add_argument("--reason", required=True)

    # 3.3 check
    p_check = sub.add_parser("check", command_label="check")
    p_check.add_argument("agent_id", nargs="?", default=None)
    p_check.add_argument("--all", dest="check_all", action="store_true")
    p_check.add_argument("--timeout", dest="timeout_sec", type=float, default=180.0)
    # Set by the panel: check only the settings the user has approved.
    p_check.add_argument("--generation", dest="expected_generation", type=int, help=argparse.SUPPRESS)

    # 3.4 new
    p_new = sub.add_parser("new", command_label="new")
    p_new.add_argument("task_id")
    p_new.add_argument("--title", required=True)
    p_new.add_argument("--spec", required=True, dest="spec_path")
    p_new.add_argument("--writer", required=True, dest="writer_id")
    p_new.add_argument("--reviewers", required=True, dest="reviewers_csv")
    p_new.add_argument("--optional-reviewers", default=None, dest="opt_reviewers_csv")
    p_new.add_argument("--core", dest="is_core", action="store_true")

    p_mcp = sub.add_parser("mcp-setup", command_label="mcp-setup")
    p_mcp.add_argument("client", choices=SETUP_CLIENTS)

    # 3.5 lock
    p_work = sub.add_parser("work", command_label="work")  # Started by ask_agent.
    p_work.add_argument("job_id")

    p_lock = sub.add_parser("lock", command_label="lock")
    p_lock.add_argument("agent_id")
    p_lock.add_argument("task_id")

    # 3.6 unlock
    p_unlock = sub.add_parser("unlock", command_label="unlock")
    p_unlock.add_argument("agent_id")
    p_unlock.add_argument("task_id")
    p_unlock.add_argument("--force-by-user", dest="force_by_user", action="store_true")
    p_unlock.add_argument("--reason", default="")

    # 3.7 pass
    p_pass = sub.add_parser("pass", command_label="pass")
    p_pass.add_argument("task_id")
    p_pass.add_argument("--from", required=True, dest="from_agent")
    target_grp = p_pass.add_mutually_exclusive_group(required=True)
    target_grp.add_argument("--to-review", dest="to_review", action="store_true")
    target_grp.add_argument("--to-user", dest="to_user", action="store_true")
    p_pass.add_argument("--expected-round", required=True, type=int, dest="expected_round")
    p_pass.add_argument("--commit", required=True, dest="commit_sha")
    p_pass.add_argument("--summary", required=True)
    for name, text in (
        ("--done", "for the user, in plain words: what they get"),
        ("--look-at", "for the user: what to look at or decide, and where"),
        ("--not-tested", "for the user: what nobody has tried yet"),
    ):
        p_pass.add_argument(name, default=None, help=f"needed with --to-user; {text}")

    # 3.8 review
    p_review = sub.add_parser("review", command_label="review")
    p_review.add_argument("task_id")
    p_review.add_argument("--round", type=int, default=None, dest="round_num")
    p_review.add_argument("--agent", default=None, dest="agent_id")
    p_review.add_argument("--timeout", type=float, default=900.0, dest="timeout_sec")

    # 3.9 wait
    p_wait = sub.add_parser("wait", command_label="wait")
    p_wait.add_argument("task_id")
    p_wait.add_argument("--for", required=True, dest="wait_for")
    p_wait.add_argument("--agent", default=None, dest="agent_id")
    p_wait.add_argument("--interval", type=float, default=5.0, dest="interval_sec")
    p_wait.add_argument("--timeout", type=float, default=1800.0, dest="timeout_sec")

    # 3.10 status
    p_status = sub.add_parser("status", command_label="status")
    p_status.add_argument("task_id", nargs="?", default=None)

    # 3.11 reconcile
    p_reconcile = sub.add_parser("reconcile", command_label="reconcile")
    p_reconcile.add_argument("task_id", nargs="?", default=None)

    # 3.12 close, reopen, reassign
    p_close = sub.add_parser("close", command_label="close")
    p_close.add_argument("task_id")
    p_close.add_argument("--reason", required=True)

    p_reopen = sub.add_parser("reopen", command_label="reopen")
    p_reopen.add_argument("task_id")
    p_reopen.add_argument("--reason", required=True)

    p_reassign = sub.add_parser("reassign", command_label="reassign")
    p_reassign.add_argument("task_id")
    p_reassign.add_argument("--writer", default=None, dest="writer_id")
    p_reassign.add_argument("--reviewers", default=None, dest="reviewers_csv")
    p_reassign.add_argument("--optional-reviewers", default=None, dest="opt_reviewers_csv")
    p_reassign.add_argument("--reason", required=True)

    return parser


def _emit_result(result: CommandResult, json_mode: bool) -> int:
    if json_mode:
        if result.ok:
            envelope = {
                "ok": True,
                "exit_code": result.exit_code,
                "code": result.code,
                "command": result.command,
                "data": result.data if result.data is not None else {},
            }
        else:
            envelope = {
                "ok": False,
                "exit_code": result.exit_code,
                "code": result.code,
                "command": result.command,
                "error": result.error or "",
                "data": result.data if result.data is not None else {},
            }
        sys.stdout.write(json.dumps(envelope, ensure_ascii=False) + LF)
        sys.stdout.flush()
        return result.exit_code

    if result.stdout_line:
        sys.stdout.write(result.stdout_line.rstrip(CR + LF) + LF)
        sys.stdout.flush()
    if not result.ok:
        msg = (result.error or "Command failed.").replace(CR + LF, " ").replace(LF, " ").replace(CR, " ")
        sys.stderr.write(f"ERROR [{result.code}]: {msg}" + LF)
        sys.stderr.flush()
    return result.exit_code


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    raw_argv = list(sys.argv[1:]) if argv is None else list(argv)

    json_hint = "--json" in raw_argv
    cmd_hint = "cli"
    for tok in raw_argv:
        if not tok.startswith("-"):
            cmd_hint = tok
            break

    # Contract header: check Windows platform before ANY file or DB operation.
    if sys.platform != "win32":
        plat_res = CommandResult(
            ok=False,
            exit_code=EXIT_INTERNAL,
            code=CODE_NAMES[EXIT_INTERNAL],
            command=cmd_hint,
            stdout_line="",
            error=f"Unsupported platform '{sys.platform}'; KommunAI v1 supports Windows (win32) only.",
            data={},
        )
        return _emit_result(plat_res, json_mode=json_hint)

    try:
        root_dir, json_mode, filtered_argv = _extract_global_flags(raw_argv)
        parser = _build_parser()
        if not filtered_argv:
            raise _CliUsageError("Missing subcommand.", command="cli")
        ns = parser.parse_args(filtered_argv)
        if not ns.command:
            raise _CliUsageError("Missing subcommand.", command="cli")
    except SystemExit as exc:
        code = int(exc.code) if isinstance(exc.code, int) else EXIT_OK
        return code
    except _CliUsageError as exc:
        err_res = CommandResult(
            ok=False,
            exit_code=EXIT_USAGE,
            code=CODE_NAMES[EXIT_USAGE],
            command=exc.command,
            stdout_line="",
            error=exc.message,
            data={},
        )
        return _emit_result(err_res, json_mode=json_hint)

    engine = KommunEngine(project_root=root_dir)
    cmd = str(ns.command)

    try:
        if cmd == "init":
            allow_list: list[str] | None = None
            if ns.allow_agents is not None:
                allow_list = _split_csv_strict(ns.allow_agents, "--allow-agents", "init")
            res = engine.init_project(
                allow_agents=allow_list,
                require_local=bool(ns.require_local),
                migrate_v1=bool(ns.migrate_v1),
            )
        elif cmd == "setup":
            pairs = [item.partition("=") for item in ns.model]
            if any(not agent.strip() or not model.strip() for agent, _, model in pairs) or ns.timeout_sec <= 0:
                raise _CliUsageError("Use --model <agent>=<model> and a positive --timeout.", command="setup")
            res = run_setup(
                engine,
                agents=None if ns.agents is None else _split_csv_strict(ns.agents, "--agents", "setup"),
                models={agent.strip(): model.strip() for agent, _, model in pairs},
                timeout_sec=float(ns.timeout_sec),
            )
        elif cmd == "agents":
            sub_cmd = getattr(ns, "agents_cmd", None)
            if not sub_cmd:
                raise _CliUsageError("Missing 'agents' subcommand (list|allow|bind|configure).", command="agents")
            if sub_cmd == "list":
                res = engine.agents_list()
            elif sub_cmd == "allow":
                aids = _split_csv_strict(ns.agent_csv, "agents allow", "agents")
                req_loc: bool | None = None
                if ns.req_local:
                    req_loc = True
                elif ns.allow_cloud:
                    req_loc = False
                res = engine.agents_allow(
                    agent_ids=aids,
                    require_local=req_loc,
                    allow_unverified_write_block=bool(ns.allow_unverified),
                    reason=str(ns.reason),
                )
            elif sub_cmd == "bind":
                res = engine.agents_bind(agent_id=str(ns.agent_id), session_id=str(ns.session_id))
            elif sub_cmd == "configure":
                res = engine.agents_configure(
                    agent_id=str(ns.agent_id),
                    model=str(ns.model),
                    locality=ns.locality,
                    reason=str(ns.reason),
                )
                if res.ok:
                    remember_models({res.data["agent_id"]: res.data["model"]})
            else:
                raise _CliUsageError(f"Unknown 'agents' subcommand '{sub_cmd}'.", command="agents")
        elif cmd == "check":
            res = engine.check_agents(
                agent_id=ns.agent_id,
                check_all=bool(ns.check_all),
                timeout_sec=float(ns.timeout_sec),
                expected_generation=ns.expected_generation,
            )
        elif cmd == "new":
            revs = _split_csv_strict(ns.reviewers_csv, "--reviewers", "new")
            opt_revs: list[str] | None = None
            if ns.opt_reviewers_csv is not None:
                opt_revs = _split_csv_strict(
                    ns.opt_reviewers_csv,
                    "--optional-reviewers",
                    "new",
                    allow_empty=True,
                )
            res = engine.new_task(
                task_id=str(ns.task_id),
                title=str(ns.title),
                spec_path=str(ns.spec_path),
                writer_id=str(ns.writer_id),
                reviewers=revs,
                optional_reviewers=opt_revs,
                is_core=bool(ns.is_core),
            )
        elif cmd == "mcp-setup":
            res = setup_client(str(ns.client))
        elif cmd == "work":
            from .abilities import run_work

            job = run_work(engine.project_root, str(ns.job_id))
            done = job["state"] == "DONE"
            code = 0 if done else EXIT_INTERNAL
            res = CommandResult(done, code, CODE_NAMES[code], "work", f"WORK {job['id']} {job['state']}", job.get("error"), {})
        elif cmd == "lock":
            res = engine.lock_task(agent_id=str(ns.agent_id), task_id=str(ns.task_id))
        elif cmd == "unlock":
            res = engine.unlock_task(
                agent_id=str(ns.agent_id),
                task_id=str(ns.task_id),
                force_by_user=bool(ns.force_by_user),
                reason=str(ns.reason),
            )
        elif cmd == "pass":
            target = "review" if ns.to_review else "user"
            res = engine.pass_turn(
                task_id=str(ns.task_id),
                from_agent=str(ns.from_agent),
                target=target,
                expected_round=int(ns.expected_round),
                commit_sha=str(ns.commit_sha),
                summary=str(ns.summary),
                brief={
                    name: value for name, value in
                    (("done", ns.done), ("look_at", ns.look_at), ("not_tested", ns.not_tested)) if value is not None
                },
            )
        elif cmd == "review":
            res = engine.run_review(
                task_id=str(ns.task_id),
                round_num=ns.round_num,
                agent_id=ns.agent_id,
                timeout_sec=float(ns.timeout_sec),
            )
        elif cmd == "wait":
            res = engine.wait_turn(
                task_id=str(ns.task_id),
                wait_for=str(ns.wait_for),
                agent_id=ns.agent_id,
                interval_sec=float(ns.interval_sec),
                timeout_sec=float(ns.timeout_sec),
            )
        elif cmd == "status":
            res = engine.get_status(task_id=ns.task_id)
        elif cmd == "reconcile":
            res = engine.reconcile(task_id=ns.task_id)
        elif cmd == "close":
            res = engine.close_task(task_id=str(ns.task_id), reason=str(ns.reason))
        elif cmd == "reopen":
            res = engine.reopen_task(task_id=str(ns.task_id), reason=str(ns.reason))
        elif cmd == "reassign":
            revs_r: list[str] | None = None
            if ns.reviewers_csv is not None:
                revs_r = _split_csv_strict(ns.reviewers_csv, "--reviewers", "reassign")
            opt_revs_r: list[str] | None = None
            if ns.opt_reviewers_csv is not None:
                opt_revs_r = _split_csv_strict(
                    ns.opt_reviewers_csv,
                    "--optional-reviewers",
                    "reassign",
                    allow_empty=True,
                )
            res = engine.reassign_task(
                task_id=str(ns.task_id),
                reason=str(ns.reason),
                writer_id=ns.writer_id,
                reviewers=revs_r,
                optional_reviewers=opt_revs_r,
            )
        else:
            raise _CliUsageError(f"Unknown subcommand '{cmd}'.", command=cmd)
    except _CliUsageError as exc:
        res = CommandResult(
            ok=False,
            exit_code=EXIT_USAGE,
            code=CODE_NAMES[EXIT_USAGE],
            command=exc.command,
            stdout_line="",
            error=exc.message,
            data={},
        )
    except Exception as exc:
        res = CommandResult(
            ok=False,
            exit_code=EXIT_INTERNAL,
            code=CODE_NAMES[EXIT_INTERNAL],
            command=cmd,
            stdout_line="",
            error=f"Unexpected internal error: {exc}",
            data={},
        )

    return _emit_result(res, json_mode=json_mode)
