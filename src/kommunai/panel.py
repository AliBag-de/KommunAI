"""Local web panel for KommunAI (I13, I19). Changes need the user's answer in a Windows dialog."""

from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import textwrap
from typing import Any
import webbrowser

from kommunai import background, db, reports
from kommunai._win32 import is_process_alive_and_matching
from kommunai.core import CODE_NAMES
from kommunai.decision import brief_error, main_sha, on_main
from kommunai.abilities import abilities_of
from kommunai.providers import Providers
from kommunai.setup import not_ready
from kommunai.writing import latest_writing, successors
from kommunai.panel_actions import PanelActions, argument_error, check_log, review_alive, review_log

HOST = "127.0.0.1"
NONCE_PLACEHOLDER = "__CSP_NONCE__"
HTML_TEMPLATE_PATH = Path(__file__).with_name("panel.html")

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_INITIALIZED = 3
EXIT_PERMISSION_DENIED = 6
EXIT_INTERNAL = 10

_API_CSP = (
    "default-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'none'"
)

_SEVERITY_ORDER: dict[str, int] = {
    "HIGH": 0,
    "MEDIUM": 1,
    "LOW": 2,
}

_SAFE_CODE_RE = re.compile(r"^[A-Z0-9_]+(?::[A-Z0-9_]+)?$")
_LOCATION_WITH_LINE_RE = re.compile(
    r"^((?:[A-Za-z]:)?[^:`,;]+):(\d+(?:[-:]\d+)?)$"
)
_BACKTICK_LOC_PREFIX_RE = re.compile(
    r"^`((?:[A-Za-z]:)?[^:`,;]+:\d+(?:[-:]\d+)?)`(?::\s+|\s+[-\u2013\u2014]\s+|\s+)(.*)$"
)
_BARE_LOC_PREFIX_RE = re.compile(
    r"^((?:[A-Za-z]:)?[^\s:`,;]+:\d+(?:[-:]\d+)?)(?::\s+|\s+[-\u2013\u2014]\s+)(.*)$"
)
_SECOND_LOC_CONNECTOR_RE = re.compile(
    r"^(?:and|ve|or|veya|&|\+|/)\s+`?(?:[A-Za-z]:)?[^:\s`,;]+:\d+",
    re.IGNORECASE,
)
_SEP_SPLIT_RE = re.compile(r"\s+[-\u2013\u2014]\s+")
_MAX_DISCARD_BODY_BYTES = 65536
_MAX_ACTION_BODY_BYTES = 16384

_REVIEWING_DONE_STATES = frozenset({"ACCEPTED", "FAILED", "SKIPPED"})

_WIN_PROFILE_PREFIX = r"[A-Za-z]:[\\/]+Users[\\/]+"
_WIN_QUOTED_USER_RE = re.compile(
    rf"(?<!\w)(?P<q>[\"'`]){_WIN_PROFILE_PREFIX}"
    r"[^\s\\/:*?\"<>|\r\n\t'`]+(?: +[^\s\\/:*?\"<>|\r\n\t'`]+)*"
    r"(?=[\\/][^\r\n]*?(?P=q)|(?P=q))",
    re.IGNORECASE,
)
_WIN_BARE_USER_RE = re.compile(
    rf"(?<![A-Za-z0-9_]){_WIN_PROFILE_PREFIX}"
    r"[^\s\\/:*?\"<>|'`,;()\[\]{}]*[^\s\\/:*?\"<>|'`,;()\[\]{}.]",
    re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mask_current_home(text: str) -> str:
    try:
        home_str = str(Path.home()).rstrip("\\/")
    except RuntimeError:
        return text
    parts = re.split(r"[\\/]+", home_str)
    if len(home_str) <= 3 or len(parts) < 2 or not parts[-1]:
        return text
    home_pattern = r"[\\/]+".join(re.escape(part) for part in parts)
    return re.sub(
        rf"(?<!\w){home_pattern}(?![\w-]|\.\w)",
        "<home>",
        text,
        flags=re.IGNORECASE,
    )


def _mask_user_paths(value: str | None) -> str | None:
    if value is None:
        return None
    masked = _mask_current_home(value)
    masked = _WIN_QUOTED_USER_RE.sub(r"\g<q><home>", masked)
    return _WIN_BARE_USER_RE.sub("<home>", masked)


def _sanitize_code(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if _SAFE_CODE_RE.fullmatch(stripped):
        return stripped
    return "INTERNAL_ERROR"


def _split_finding_location(rest: str) -> tuple[str | None, str]:
    """Extract optional file:line prefix and description from a finding line."""
    text = rest.strip()
    if not text:
        return None, ""

    sep_match = _SEP_SPLIT_RE.search(text)
    if sep_match is not None:
        left = text[: sep_match.start()].strip()
        right = text[sep_match.end() :].strip()
        if len(left) >= 2 and left[0] == "`" and left[-1] == "`":
            candidate = left[1:-1].strip()
        else:
            candidate = left
        if candidate and _LOCATION_WITH_LINE_RE.match(candidate) and right:
            return candidate, right

    bt_match = _BACKTICK_LOC_PREFIX_RE.match(text)
    if bt_match is not None:
        loc = bt_match.group(1).strip()
        desc = bt_match.group(2).strip()
        if desc and not _SECOND_LOC_CONNECTOR_RE.match(desc):
            return loc, desc

    bare_match = _BARE_LOC_PREFIX_RE.match(text)
    if bare_match is not None:
        loc = bare_match.group(1).strip()
        desc = bare_match.group(2).strip()
        if desc:
            return loc, desc

    return None, text


def parse_report_content(report_markdown: str) -> dict[str, Any]:
    """Parse summary and sorted findings using reports.py parsing helpers."""
    text = reports._normalize_newlines(report_markdown or "")
    header, body_or_error = reports._parse_frontmatter(text)
    body = body_or_error if header is not None else text
    body_lines = [line.rstrip(" \t") for line in body.split("\n")]

    summary_lines: list[str] = []
    findings_notes: list[str] = []
    findings: list[dict[str, Any]] = []
    current_finding_extra: list[str] | None = None

    fence_char: str | None = None
    fence_len = 0
    current_h2: str | None = None

    for line in body_lines:
        if fence_char is not None:
            if current_h2 == "Summary":
                summary_lines.append(line)
            elif current_h2 == "Findings":
                if current_finding_extra is not None:
                    current_finding_extra.append(line)
                else:
                    findings_notes.append(line)
            if reports._is_fence_close(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        fence_open = reports._match_fence_open(line)
        if fence_open is not None:
            fence_char, fence_len = fence_open
            if current_h2 == "Summary":
                summary_lines.append(line)
            elif current_h2 == "Findings":
                if current_finding_extra is not None:
                    current_finding_extra.append(line)
                else:
                    findings_notes.append(line)
            continue

        heading = reports._parse_heading(line)
        if heading is not None:
            level, title = heading
            if level <= 2:
                current_h2 = title if level == 2 else None
                if current_h2 != "Findings":
                    current_finding_extra = None
            elif current_h2 == "Summary":
                summary_lines.append(line)
            elif current_h2 == "Findings":
                if current_finding_extra is not None:
                    current_finding_extra.append(line)
                else:
                    findings_notes.append(line)
            continue

        if current_h2 == "Summary":
            if reports._MODEL_DISPLAY_LINE_RE.match(line):
                continue
            summary_lines.append(line)
        elif current_h2 == "Findings":
            if reports._TAGGED_FINDING_RE.match(line):
                close_idx = line.index("]")
                severity = line[3:close_idx]
                rest = _mask_user_paths(line[close_idx + 1 :].strip()) or ""
                location, description = _split_finding_location(rest)
                extra_lines: list[str] = []
                findings.append(
                    {
                        "severity": severity,
                        "location": location,
                        "description": description,
                        "raw": rest,
                        "_extra_lines": extra_lines,
                    }
                )
                current_finding_extra = extra_lines
            elif current_finding_extra is not None:
                current_finding_extra.append(line)
            else:
                findings_notes.append(line)

    final_findings: list[dict[str, Any]] = []
    for item in findings:
        extra = item.pop("_extra_lines")
        while extra and not extra[0]:
            extra.pop(0)
        while extra and not extra[-1]:
            extra.pop()
        if extra:
            extra_text = _mask_user_paths(textwrap.dedent("\n".join(extra))) or ""
            item["description"] = (
                f"{item['description']}\n{extra_text}"
                if item["description"]
                else extra_text
            )
            item["raw"] = (
                f"{item['raw']}\n{extra_text}" if item["raw"] else extra_text
            )
        final_findings.append(item)

    final_findings.sort(key=lambda item: _SEVERITY_ORDER.get(item["severity"], 99))

    while summary_lines and not summary_lines[0]:
        summary_lines.pop(0)
    while summary_lines and not summary_lines[-1]:
        summary_lines.pop()
    while findings_notes and not findings_notes[0]:
        findings_notes.pop(0)
    while findings_notes and not findings_notes[-1]:
        findings_notes.pop()

    return {
        "summary": _mask_user_paths("\n".join(summary_lines)) or "",
        "findings": final_findings,
        "findings_notes": _mask_user_paths("\n".join(findings_notes)) or "",
    }


def _build_submission_item(
    row: sqlite3.Row,
    *,
    is_mandatory: bool,
) -> dict[str, Any]:
    parsed = parse_report_content(str(row["report_markdown"] or ""))
    model_source = row["model_source"]
    return {
        "submission_id": int(row["submission_id"]),
        "agent_id": str(row["agent_id"]),
        "attempt_num": int(row["attempt_num"]),
        "is_mandatory": is_mandatory,
        "commit_sha": str(row["commit_sha"]),
        "tree_sha": str(row["tree_sha"]),
        "real_model": row["real_model"],
        "model_source": model_source,
        "model_unverified": bool(model_source == "requested"),
        "provider": str(row["provider"]),
        "locality": str(row["locality"]),
        "duration_ms": int(row["duration_ms"]),
        "exit_code": int(row["exit_code"]),
        "termination_reason": str(row["termination_reason"]),
        "worktree_clean": bool(int(row["worktree_clean"]) == 1),
        "verdict": row["verdict"],
        "disposition": str(row["disposition"]),
        "rejection_reason": _sanitize_code(row["rejection_reason"]),
        "received_at": str(row["received_at"]),
        "summary": parsed["summary"],
        "findings": parsed["findings"],
        "findings_notes": parsed["findings_notes"],
    }


def _check_error(root: Path, agent_id: str, last_check_at: str | None) -> str | None:
    """Why the last check started here failed, unless a later check has replaced it."""
    log = check_log(root, agent_id)
    try:
        ended = datetime.fromtimestamp(log.stat().st_mtime, timezone.utc)
        checked = datetime.fromisoformat(last_check_at) if last_check_at else None
    except (OSError, ValueError):
        return None
    if checked is not None and (checked - ended).total_seconds() > 5:
        return None
    return _mask_user_paths(background.job_error(log, fallback=False)[1])


def read_panel_state(db_path: Path) -> dict[str, Any]:
    """Read a consistent, redacted panel snapshot in a single read-only transaction."""
    conn = db.connect_ro(db_path)
    try:
        conn.execute("BEGIN")
        try:
            config_rows = conn.execute(
                "SELECT key, value FROM project_config"
            ).fetchall()
            config_map = {str(r["key"]): str(r["value"]) for r in config_rows}

            lock_row = conn.execute(
                "SELECT task_id, agent_id, acquired_at "
                "FROM writer_lock WHERE singleton_id = 1"
            ).fetchone()

            notif_rows = conn.execute(
                "SELECT state, COUNT(*) AS cnt "
                "FROM notifications "
                "WHERE state IN ('PENDING', 'UNCERTAIN') "
                "GROUP BY state"
            ).fetchall()

            agent_rows = conn.execute(
                "SELECT agent_id, configured_model, effective_family, provider, "
                "locality, allowed, write_block_status, write_block_override, "
                "last_check_status, last_check_at "
                "FROM agents "
                "ORDER BY agent_id ASC"
            ).fetchall()

            task_rows = conn.execute(
                "SELECT task_id, title, is_core, writer_id, status, current_round, "
                "turn_role, turn_owner, created_at, updated_at "
                "FROM tasks "
                "ORDER BY task_id ASC"
            ).fetchall()

            reviewer_rows = conn.execute(
                "SELECT task_id, agent_id, is_mandatory "
                "FROM task_reviewers "
                "ORDER BY task_id ASC, is_mandatory DESC, agent_id ASC"
            ).fetchall()

            round_rows = conn.execute(
                "SELECT task_id, round_num, state, commit_sha, tree_sha, "
                "writer_summary, opened_at, closed_at "
                "FROM rounds "
                "ORDER BY task_id ASC, round_num ASC"
            ).fetchall()

            assignment_rows = conn.execute(
                "SELECT task_id, round_num, agent_id, is_mandatory, state, "
                "attempt_count, started_at, finished_at, last_error, runner_pid, runner_started_at "
                "FROM review_assignments "
                "ORDER BY task_id ASC, round_num ASC, is_mandatory DESC, agent_id ASC"
            ).fetchall()

            review_start_rows = conn.execute(
                "SELECT task_id, round_num, MIN(created_at) AS started_at "
                "FROM notifications "
                "WHERE event_type = 'REVIEW_REQUESTED' "
                "GROUP BY task_id, round_num"
            ).fetchall()

            handed_rows = conn.execute(
                "SELECT n.task_id, n.payload_json FROM notifications n "
                "JOIN tasks t ON t.task_id = n.task_id AND t.current_round = n.round_num "
                "WHERE n.event_type = 'USER_APPROVAL_NEEDED' AND t.status = 'AWAITING_USER'"
            ).fetchall()

            # Blind review enforcement (Rule 12): never query submissions for REVIEWING rounds.
            submission_rows = conn.execute(
                "SELECT s.submission_id, s.task_id, s.round_num, s.agent_id, "
                "s.attempt_num, s.commit_sha, s.tree_sha, s.real_model, "
                "s.model_source, s.provider, s.locality, s.duration_ms, "
                "s.exit_code, s.termination_reason, s.worktree_clean, "
                "s.verdict, s.disposition, s.rejection_reason, "
                "s.report_markdown, s.received_at "
                "FROM review_submissions s "
                "JOIN rounds r "
                "  ON r.task_id = s.task_id AND r.round_num = s.round_num "
                "WHERE r.state IN ('REVIEWED', 'INCOMPLETE') "
                "ORDER BY s.task_id ASC, s.round_num ASC, s.agent_id ASC, s.submission_id ASC"
            ).fetchall()
        finally:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
    finally:
        conn.close()

    handed: dict[str, dict[str, Any]] = {}
    for row in handed_rows:
        try:
            handed[str(row["task_id"])] = dict(json.loads(row["payload_json"]))
        except (ValueError, TypeError):
            continue

    notif_counts = {str(r["state"]): int(r["cnt"]) for r in notif_rows}

    if lock_row is not None:
        lock_data: dict[str, Any] = {
            "held": True,
            "task_id": str(lock_row["task_id"]),
            "agent_id": str(lock_row["agent_id"]),
            "acquired_at": str(lock_row["acquired_at"]),
        }
    else:
        lock_data = {
            "held": False,
            "task_id": None,
            "agent_id": None,
            "acquired_at": None,
        }

    root = Path(db_path).resolve().parent.parent
    main_commit = main_sha(root) if any(str(row["status"]) == "AWAITING_USER" for row in task_rows) else None
    agents_list: list[dict[str, Any]] = []
    for row in agent_rows:
        check_running = background.job_alive(check_log(root, str(row["agent_id"])))
        agents_list.append(
            {
                "agent_id": str(row["agent_id"]),
                "configured_model": str(row["configured_model"]),
                "effective_family": str(row["effective_family"]),
                "abilities": abilities_of(str(row["agent_id"]), str(row["configured_model"])),
                "provider": str(row["provider"]),
                "locality": str(row["locality"]),
                "allowed": bool(int(row["allowed"]) == 1),
                "write_block_status": str(row["write_block_status"]),
                "write_block_override": bool(int(row["write_block_override"]) == 1),
                "last_check_status": _sanitize_code(row["last_check_status"]),
                "last_check_at": row["last_check_at"],
                "check_running": check_running,
                "check_error": (
                    None if check_running
                    else _check_error(root, str(row["agent_id"]), row["last_check_at"])
                ),
            }
        )

    reviewers_by_task: dict[str, list[dict[str, Any]]] = {}
    reviewer_mandatory_map: dict[tuple[str, str], bool] = {}
    for row in reviewer_rows:
        tid = str(row["task_id"])
        aid = str(row["agent_id"])
        is_mand = bool(int(row["is_mandatory"]) == 1)
        reviewers_by_task.setdefault(tid, []).append(
            {"agent_id": aid, "is_mandatory": is_mand}
        )
        reviewer_mandatory_map[(tid, aid)] = is_mand

    assignments_by_round: dict[tuple[str, int], list[sqlite3.Row]] = {}
    assignment_mandatory_map: dict[tuple[str, int, str], bool] = {}
    for row in assignment_rows:
        tid = str(row["task_id"])
        rnum = int(row["round_num"])
        aid = str(row["agent_id"])
        assignments_by_round.setdefault((tid, rnum), []).append(row)
        assignment_mandatory_map[(tid, rnum, aid)] = bool(int(row["is_mandatory"]) == 1)

    submissions_by_round: dict[tuple[str, int], list[sqlite3.Row]] = {}
    for row in submission_rows:
        key = (str(row["task_id"]), int(row["round_num"]))
        submissions_by_round.setdefault(key, []).append(row)

    rounds_by_task: dict[str, list[sqlite3.Row]] = {}
    for row in round_rows:
        rounds_by_task.setdefault(str(row["task_id"]), []).append(row)

    review_started_by_round: dict[tuple[str, int], str] = {
        (str(row["task_id"]), int(row["round_num"])): str(row["started_at"])
        for row in review_start_rows
        if row["started_at"]
    }

    tasks_list: list[dict[str, Any]] = []
    pending_decisions: list[dict[str, Any]] = []

    for trow in task_rows:
        tid = str(trow["task_id"])
        title = str(trow["title"])
        status = str(trow["status"])
        current_round = int(trow["current_round"])
        task_revs = reviewers_by_task.get(tid, [])
        mand_reviewers = [r["agent_id"] for r in task_revs if r["is_mandatory"]]
        opt_reviewers = [r["agent_id"] for r in task_revs if not r["is_mandatory"]]

        built_rounds: list[dict[str, Any]] = []
        current_round_obj: dict[str, Any] | None = None

        for rrow in rounds_by_task.get(tid, []):
            rnum = int(rrow["round_num"])
            rstate = str(rrow["state"])
            is_closed_round = rstate in reports._CLOSED_ROUND_STATES
            reports_hidden = rstate == "REVIEWING"
            round_review_started_at = (
                review_started_by_round.get((tid, rnum)) or str(rrow["opened_at"])
                if reports_hidden
                else None
            )

            asg_rows = assignments_by_round.get((tid, rnum), [])
            asg_items: list[dict[str, Any]] = []
            for arow in asg_rows:
                raw_asg_state = str(arow["state"])
                visible_asg_state = (
                    "DONE"
                    if reports_hidden and raw_asg_state in _REVIEWING_DONE_STATES
                    else raw_asg_state
                )
                asg_items.append(
                    {
                        "agent_id": str(arow["agent_id"]),
                        "is_mandatory": bool(int(arow["is_mandatory"]) == 1),
                        "state": visible_asg_state,
                        "is_stopped": reports_hidden and raw_asg_state == "RUNNING" and not (
                            is_process_alive_and_matching(arow["runner_pid"], arow["runner_started_at"])
                        ),
                        "attempt_count": (
                            None if reports_hidden else int(arow["attempt_count"])
                        ),
                        "started_at": (
                            round_review_started_at
                            if reports_hidden
                            else arow["started_at"]
                        ),
                        "finished_at": (
                            None if reports_hidden else arow["finished_at"]
                        ),
                        "last_error": (
                            _sanitize_code(arow["last_error"])
                            if is_closed_round
                            else None
                        ),
                    }
                )

            if asg_rows:
                mand_total = sum(1 for a in asg_rows if int(a["is_mandatory"]) == 1)
                opt_total = sum(1 for a in asg_rows if int(a["is_mandatory"]) == 0)
                if reports_hidden:
                    mand_accepted: int | None = None
                    opt_accepted: int | None = None
                else:
                    mand_accepted = sum(
                        1
                        for a in asg_rows
                        if int(a["is_mandatory"]) == 1
                        and str(a["state"]) == "ACCEPTED"
                    )
                    opt_accepted = sum(
                        1
                        for a in asg_rows
                        if int(a["is_mandatory"]) == 0
                        and str(a["state"]) == "ACCEPTED"
                    )
            else:
                mand_total = len(mand_reviewers)
                opt_total = len(opt_reviewers)
                mand_accepted = None if reports_hidden else 0
                opt_accepted = None if reports_hidden else 0

            accepted_reports: list[dict[str, Any]] = []
            late_reports: list[dict[str, Any]] = []
            rejected_reports: list[dict[str, Any]] = []
            late_optional = 0

            if is_closed_round:
                for srow in submissions_by_round.get((tid, rnum), []):
                    aid = str(srow["agent_id"])
                    is_mand = assignment_mandatory_map.get(
                        (tid, rnum, aid),
                        reviewer_mandatory_map.get((tid, aid), True),
                    )
                    item = _build_submission_item(srow, is_mandatory=is_mand)
                    disp = item["disposition"]
                    if disp == "ACCEPTED":
                        accepted_reports.append(item)
                    elif disp == "LATE_IGNORED":
                        late_reports.append(item)
                        if item["rejection_reason"] == "ROUND_ALREADY_CLOSED":
                            late_optional += 1
                    elif disp == "REJECTED":
                        rejected_reports.append(item)

            round_obj: dict[str, Any] = {
                "round_num": rnum,
                "state": rstate,
                "commit_sha": rrow["commit_sha"],
                "tree_sha": rrow["tree_sha"],
                "writer_summary": _mask_user_paths(rrow["writer_summary"]),
                "opened_at": str(rrow["opened_at"]),
                "closed_at": rrow["closed_at"],
                "reports_hidden": reports_hidden,
                "mandatory_accepted": mand_accepted,
                "mandatory_total": mand_total,
                "optional_accepted": opt_accepted,
                "optional_total": opt_total,
                "late_optional": late_optional,
                "assignments": asg_items,
                "reports": accepted_reports,
                "late_reports": late_reports,
                "rejected_reports": rejected_reports,
            }
            built_rounds.append(round_obj)
            if rnum == current_round:
                current_round_obj = round_obj

        current_round_state = (
            current_round_obj["state"] if current_round_obj is not None else "WRITING"
        )
        if current_round_obj is not None and current_round_obj["assignments"]:
            current_reviewers = [
                {
                    "agent_id": a["agent_id"],
                    "is_mandatory": a["is_mandatory"],
                    "state": a["state"],
                    "is_stopped": a["is_stopped"],
                    "started_at": a["started_at"],
                }
                for a in current_round_obj["assignments"]
            ]
        else:
            current_reviewers = [
                {
                    "agent_id": r["agent_id"],
                    "is_mandatory": r["is_mandatory"],
                    "state": None,
                    "started_at": None,
                }
                for r in task_revs
            ]

        runner_alive = review_alive(
            root, tid, current_round, assignments_by_round.get((tid, current_round), [])
        )
        review_process = (
            None if current_round_state != "REVIEWING" else "running" if runner_alive else "stopped"
        )

        tasks_list.append(
            {
                "task_id": tid,
                "title": title,
                "is_core": bool(int(trow["is_core"]) == 1),
                "writer_id": str(trow["writer_id"]),
                "status": status,
                "current_round": current_round,
                "current_round_state": current_round_state,
                "turn_role": str(trow["turn_role"]),
                "turn_owner": trow["turn_owner"],
                "created_at": str(trow["created_at"]),
                "updated_at": str(trow["updated_at"]),
                "mandatory_reviewers": mand_reviewers,
                "optional_reviewers": opt_reviewers,
                "current_reviewers": current_reviewers,
                "mandatory_accepted": (
                    current_round_obj["mandatory_accepted"]
                    if current_round_obj is not None
                    else 0
                ),
                "mandatory_total": (
                    current_round_obj["mandatory_total"]
                    if current_round_obj is not None
                    else len(mand_reviewers)
                ),
                "optional_accepted": (
                    current_round_obj["optional_accepted"]
                    if current_round_obj is not None
                    else 0
                ),
                "optional_total": (
                    current_round_obj["optional_total"]
                    if current_round_obj is not None
                    else len(opt_reviewers)
                ),
                "late_optional": (
                    current_round_obj["late_optional"]
                    if current_round_obj is not None
                    else 0
                ),
                "review_process": review_process,
                "review_error": (
                    # Only a code: the text could tell something about a round that is still blind.
                    CODE_NAMES.get(background.job_error(review_log(root, tid, current_round))[0])
                    if review_process == "stopped"
                    else None
                ),
                "rounds": built_rounds,
            }
        )

        last_writing = latest_writing(root, tid) if status == "OPEN" and trow["turn_role"] == "WRITER" else None
        tasks_list[-1]["writer_runs"] = last_writing is not None and last_writing["state"] == "RUNNING"
        tasks_list[-1]["successors"] = (
            successors(dict(trow), mand_reviewers, agents_list, config_map.get("require_local") == "1")
            if status == "OPEN" and trow["turn_role"] == "WRITER" else []
        )
        if (
            last_writing is not None and last_writing["state"] == "FAILED"
            and (last_writing["agent"], last_writing["round"]) == (trow["turn_owner"], current_round)
            # The failed start gave the lock back; a lock now means that somebody works again.
            and not (lock_data["task_id"] == tid and "finished_at" in last_writing)
        ):
            pending_decisions.insert(
                0,
                {
                    "kind": "writer_failed", "task_id": tid, "title": title, "round_num": current_round,
                    "agent_id": last_writing["agent"], "job": last_writing["id"],
                    "error": _mask_user_paths(str(last_writing.get("error") or "")),
                    "commands": [f'python -m kommunai reassign {tid} --writer <agent> --reason "..."'],
                },
            )
        can_close = lock_data["task_id"] != tid and not runner_alive
        can_reopen = status == "AWAITING_USER" and current_round_state in ("REVIEWED", "INCOMPLETE")
        if status != "CLOSED":
            if current_round_state == "INCOMPLETE":
                pending_decisions.append(
                    {
                        "kind": "incomplete_round",
                        "task_id": tid,
                        "title": title,
                        "round_num": current_round,
                        "can_close": can_close,
                        "can_reopen": can_reopen,
                        "status": status,
                        "commands": [
                            f'python -m kommunai reopen {tid} --reason "address incomplete round"',
                            f'python -m kommunai close {tid} --reason "accept current state"',
                        ],
                    }
                )
            elif status == "AWAITING_USER":
                given = handed.get(tid, {})
                commit = current_round_obj["commit_sha"] if current_round_obj is not None else None
                merged = on_main(root, main_commit, commit)
                brief = given.get("brief")
                pending_decisions.append(
                    {
                        "brief": {
                            name: _mask_user_paths(text) for name, text in brief.items()
                        } if brief_error(brief) is None else None,
                        "on_main": merged,
                        # On main only since the user got it: what is left is the record.
                        "merged_since": merged is True and given.get("on_main") is False,
                        "kind": "awaiting_user",
                        "task_id": tid,
                        "title": title,
                        "round_num": current_round,
                        "can_close": can_close,
                        "can_reopen": can_reopen,
                        "round_state": current_round_state,
                        "commands": [
                            f'python -m kommunai close {tid} --reason "approved"',
                            f'python -m kommunai reopen {tid} --reason "changes requested"',
                        ],
                    }
                )

    unready = not_ready(agents_list)
    checking = any(agent["check_running"] for agent in agents_list)
    if (unready or not any(agent["allowed"] for agent in agents_list)) and not checking:
        pending_decisions.insert(0, {"kind": "setup", "agents": unready, "commands": ["python -m kommunai setup"]})

    for agent in agents_list:
        if agent["write_block_status"] == "BREACHED":
            aid = agent["agent_id"]
            pending_decisions.append(
                {
                    "kind": "breached_agent",
                    "agent_id": aid,
                    "configured_model": agent["configured_model"],
                    "last_check_at": agent["last_check_at"],
                    "commands": [f"python -m kommunai check {aid}"],
                }
            )

    # What only needs its record closed comes last.
    pending_decisions.sort(key=lambda item: bool(item.get("merged_since")))
    project_name = root.name

    return {
        "generated_at": _utc_now_iso(),
        "project": {
            "name": project_name,
            "require_local": config_map.get("require_local") == "1",
            "schema_version": config_map.get("schema_version", ""),
        },
        "lock": lock_data,
        "notifications": {
            "pending": notif_counts.get("PENDING", 0),
            "uncertain": notif_counts.get("UNCERTAIN", 0),
        },
        "pending_decisions": pending_decisions,
        "tasks": tasks_list,
        "agents": agents_list,
    }


class PanelHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        server_address: tuple[str, int],
        db_path: Path,
        html_template: str,
        actions: PanelActions | None = None,
        providers: Providers | None = None,
    ) -> None:
        self.db_path = db_path
        self.providers = providers
        self.actions = actions or PanelActions(Path(db_path).resolve().parent.parent)
        self.html_template = html_template
        super().__init__(server_address, PanelRequestHandler)


class PanelRequestHandler(BaseHTTPRequestHandler):
    server: PanelHTTPServer
    timeout = 15  # seconds without data from the client; an open dialog does not count

    def version_string(self) -> str:
        return "KommunAI-Panel"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _is_allowed_host(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            return False
        port = self.server.server_port
        return hosts[0] in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _discard_small_request_body(self) -> None:
        raw_length = self.headers.get("Content-Length")
        if not raw_length:
            return
        try:
            length = int(raw_length)
        except ValueError:
            return
        if 0 < length <= _MAX_DISCARD_BODY_BYTES:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _send_bytes(
        self,
        status: int,
        content_type: str,
        body: bytes,
        *,
        csp: str,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if not head_only and body:
            self.wfile.write(body)

    def _send_json_error(
        self,
        status: int,
        message: str,
        *,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        self._send_bytes(
            status,
            "application/json; charset=utf-8",
            body,
            csp=_API_CSP,
            extra_headers=extra_headers,
            head_only=head_only,
        )

    def _handle_read(self, *, head_only: bool) -> None:
        if not self._is_allowed_host():
            self._send_json_error(
                HTTPStatus.FORBIDDEN,
                "Forbidden host header",
                head_only=head_only,
            )
            return

        raw_path = self.path.split("?", 1)[0]
        if raw_path == "/":
            nonce = secrets.token_urlsafe(24)
            html = self.server.html_template.replace(NONCE_PLACEHOLDER, nonce)
            page_csp = (
                "default-src 'none'; "
                f"script-src 'nonce-{nonce}'; "
                f"style-src 'nonce-{nonce}'; "
                "connect-src 'self'; "
                "img-src 'none'; "
                "font-src 'none'; "
                "object-src 'none'; "
                "frame-ancestors 'none'; "
                "base-uri 'none'; "
                "form-action 'none'"
            )
            self._send_bytes(
                HTTPStatus.OK,
                "text/html; charset=utf-8",
                html.encode("utf-8"),
                csp=page_csp,
                head_only=head_only,
            )
            return

        if raw_path == "/api/state":
            try:
                payload = read_panel_state(self.server.db_path)
                if self.server.providers is not None:
                    self.server.providers.add_to(payload)
            except (sqlite3.Error, OSError):
                self._send_json_error(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "Unable to read coordination state database",
                    head_only=head_only,
                )
                return
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(
                HTTPStatus.OK,
                "application/json; charset=utf-8",
                body,
                csp=_API_CSP,
                head_only=head_only,
            )
            return

        self._send_json_error(
            HTTPStatus.NOT_FOUND,
            "Not found",
            head_only=head_only,
        )

    def _handle_method_not_allowed(self, *, head_only: bool = False) -> None:
        self._discard_small_request_body()
        if not self._is_allowed_host():
            self._send_json_error(
                HTTPStatus.FORBIDDEN,
                "Forbidden host header",
                head_only=head_only,
            )
            return
        self._send_json_error(
            HTTPStatus.METHOD_NOT_ALLOWED,
            "Method not allowed",
            extra_headers={"Allow": "GET"},
            head_only=head_only,
        )

    def do_GET(self) -> None:
        self._handle_read(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_method_not_allowed(head_only=True)

    def do_POST(self) -> None:
        if self.path != "/api/action":
            self._handle_method_not_allowed()
            return
        length = self.headers.get("Content-Length", "")
        size = int(length) if length.isascii() and length.isdecimal() and len(length) < 9 else 0
        host = self.headers.get("Host")
        # Keeps other web pages out. A local program can pass this; the dialog is what stops it.
        if (
            not self._is_allowed_host()
            or self.headers.get_all("Origin") != [f"http://{host}"]
            or self.headers.get("X-KommunAI") != "1"
            or self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json"
        ):
            self._discard_small_request_body()
            self._send_action_reply(HTTPStatus.FORBIDDEN, "BAD_REQUEST", "Forbidden request")
            return
        try:
            if size > _MAX_ACTION_BODY_BYTES:
                self._discard_small_request_body()
                raise ValueError
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError
            request = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            request = None
        problem = argument_error(request)
        if problem is not None:
            self._send_action_reply(HTTPStatus.BAD_REQUEST, "BAD_REQUEST", problem)
            return
        reply = self.server.actions.run(request)
        self._send_action_reply(HTTPStatus.OK, reply["code"], reply["error"])

    def _send_action_reply(self, status: int, code: str, error: str | None) -> None:
        reply = {"ok": error is None, "code": code, "error": _mask_user_paths(error)}
        body = json.dumps(reply, ensure_ascii=False).encode("utf-8", "replace")
        self._send_bytes(status, "application/json; charset=utf-8", body, csp=_API_CSP)

    do_PUT = _handle_method_not_allowed
    do_DELETE = _handle_method_not_allowed
    do_PATCH = _handle_method_not_allowed
    do_OPTIONS = _handle_method_not_allowed
    do_TRACE = _handle_method_not_allowed
    do_CONNECT = _handle_method_not_allowed

    def __getattr__(self, name: str) -> Any:
        if name.startswith("do_"):
            return self._handle_method_not_allowed
        raise AttributeError(name)


def resolve_db_path(project_root: Path) -> Path:
    return Path(project_root) / "coordination" / "state.db"


def load_html_template(template_path: Path = HTML_TEMPLATE_PATH) -> str:
    html = template_path.read_text(encoding="utf-8")
    if NONCE_PLACEHOLDER not in html:
        raise ValueError("Panel HTML template is missing CSP nonce placeholder.")
    return html


def create_server(project_root: Path, port: int = 0) -> PanelHTTPServer:
    db_path = resolve_db_path(project_root)
    if not db_path.is_file():
        raise FileNotFoundError("coordination/state.db not found")
    html_template = load_html_template()
    return PanelHTTPServer((HOST, port), db_path, html_template, providers=Providers())


def _windows_language() -> str:
    # Primary language 0x1F is Turkish.
    return "tr" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x1F else "en"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m kommunai.panel",
        description="Local web panel for KommunAI.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Project root containing coordination/state.db (default: current directory).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Localhost TCP port to listen on (default: 0 for automatic free port).",
    )
    parser.add_argument(
        "--lang",
        choices=("tr", "en"),
        default=_windows_language(),
        help="Language of the approval window when the project is set up (default: Windows language).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a web browser automatically.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE
        return code

    if os.environ.get("KOMMUNAI_SPAWNED") == "1":
        print("ERROR [EXIT_PERMISSION_DENIED]: A spawned agent may not open the panel.", file=sys.stderr)
        return EXIT_PERMISSION_DENIED
    if args.port < 0 or args.port > 65535:
        print(
            "ERROR [EXIT_USAGE]: --port must be between 0 and 65535.",
            file=sys.stderr,
        )
        return EXIT_USAGE

    project_root = Path(args.root) if args.root is not None else Path.cwd()
    db_path = resolve_db_path(project_root)
    if not db_path.is_file():
        # First start in this project: offer the whole setup in the approval window.
        reply = PanelActions(project_root).run({"action": "setup", "lang": args.lang})
        if not reply["ok"] or not db_path.is_file():
            print(
                f"ERROR [EXIT_NOT_INITIALIZED]: The project was not set up: {reply['error']} "
                "Try again, or run 'python -m kommunai setup'.",
                file=sys.stderr,
            )
            return EXIT_NOT_INITIALIZED

    try:
        server = create_server(project_root, port=args.port)
    except OSError as exc:
        print(
            f"ERROR [EXIT_INTERNAL]: Could not start local panel server: {exc}",
            file=sys.stderr,
        )
        return EXIT_INTERNAL

    url = f"http://{HOST}:{server.server_port}/"
    print(f"KommunAI panel: {url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
