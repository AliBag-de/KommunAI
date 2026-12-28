"""Read-only blind-round metrics. Late scores never replace an on-time score."""

import argparse
from contextlib import closing
import json
from pathlib import Path, PureWindowsPath
import re
import sqlite3

from kommunai import db, reports


RULE = (
    "Same Windows path, finding overlaps [line_start-3, line_end+3] inclusive. "
    "Choose nearest bug range, then smallest ID on ambiguous ties. "
    "Other tied bugs are uncertain unless found elsewhere in the report. "
    "Each bug counts once. Only unmatched located findings are false alarms. "
    "Location only: description accuracy is not evaluated."
)
_LOCATION = re.compile(r"`?([^`:\n]+?):([0-9]+)(?:-([0-9]+))?`?:?(?=\s|$)")


def _findings(markdown):
    text = reports._normalize_newlines(markdown)
    if text.startswith("---\n"):
        _, text = reports._parse_frontmatter(text)
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    # The validator returns heading offsets and a count, not the matching text.
    headings, count = reports._scan_body_structure(lines)
    if not count:
        return
    start = next(i for level, title, i in headings if (level, title) == (2, "Findings"))
    end = next((i for level, _, i in headings if i > start and level <= 2), len(lines))
    fence = None
    for line in lines[start + 1:end]:
        if fence:
            if reports._is_fence_close(line, *fence):
                fence = None
        else:
            fence = reports._match_fence_open(line)
            if reports._TAGGED_FINDING_RE.match(line):
                yield line


def _match(text, bugs):
    location = _LOCATION.match(text.partition("] ")[2].lstrip())
    if not location:
        return None, []
    path, first, last = location.groups()
    start, end = int(first), int(last or first)
    if not 1 <= start <= end:
        return None, []
    path = PureWindowsPath(path)
    candidates = []
    for bug in bugs:
        if PureWindowsPath(bug["file"]) != path:
            continue
        distance = max(0, bug["line_start"] - end, start - bug["line_end"])
        if distance <= 3:
            candidates.append((distance, bug["id"]))
    if not candidates:
        return [], []
    candidates.sort()
    nearest, winner = candidates[0]
    return [winner], [bug_id for distance, bug_id in candidates[1:] if distance == nearest]


def _score(row, bugs):
    found = set()
    uncertain = set()
    findings = []
    for text in _findings(row["report_markdown"]):
        matches, alternatives = _match(text, bugs)
        uncertain.update(alternatives)
        findings.append({"text": text, "matches": matches or [],
                         "unlocated": matches is None, "ambiguous": bool(alternatives)})
        found.update(matches or [])
    return {
        "attempt": row["attempt_num"],
        "duration_ms": row["duration_ms"],
        "found": sorted(found),
        "uncertain": sorted(uncertain - found),
        "missed": sorted({bug["id"] for bug in bugs} - found - uncertain),
        "false_alarms": sum(not f["matches"] and not f["unlocated"] for f in findings),
        "unlocated": sum(f["unlocated"] for f in findings),
        "findings": findings,
    }


def _agent(conn, task, assignment, bugs):
    agent, mandatory, state, last_error = assignment
    rows = conn.execute("""
        SELECT attempt_num, disposition, rejection_reason, verdict, duration_ms, report_markdown
        FROM review_submissions
        WHERE task_id = ? AND round_num = 1 AND agent_id = ?
        ORDER BY attempt_num, submission_id
    """, (task, agent))
    accepted = None
    late = []
    rejected = []
    for row in rows:
        reason = row["rejection_reason"]
        if row["disposition"] == "ACCEPTED":
            accepted = _score(row, bugs)
        elif (row["disposition"] == "LATE_IGNORED" and reason == "ROUND_ALREADY_CLOSED"
              and row["verdict"] in ("FINDINGS", "NO_FINDINGS")):
            late.append(_score(row, bugs))
        else:
            rejected.append({
                "attempt": row["attempt_num"], "reason": reason,
                "duration_ms": row["duration_ms"], "disposition": row["disposition"],
            })
    missing = accepted is None and not late
    return {
        "agent": agent, "mandatory": bool(mandatory), "state": state,
        "missing": missing, "late_only": accepted is None and bool(late),
        "unassessed": sorted(b["id"] for b in bugs) if missing else [],
        "accepted": accepted, "late": late, "rejected": rejected,
        "last_error": last_error if accepted is None else None,
    }


def _task(conn, task, number, bugs):
    assignments = conn.execute("""
        SELECT agent_id, is_mandatory, state, last_error FROM review_assignments
        WHERE task_id = ? AND round_num = 1 ORDER BY is_mandatory DESC, agent_id
    """, (task,))
    agents = [_agent(conn, task, row, bugs) for row in assignments]
    if not agents:
        raise ValueError(f"{task} has no round 1 assignments.")
    found = {b for a in agents if a["accepted"] for b in a["accepted"]["found"]}
    late = {b for a in agents for report in a["late"] for b in report["found"]}
    return {
        "task": task, "key_task": number, "agents": agents,
        "found": sorted(found), "found_including_late": sorted(found | late),
    }


def _read_key(path):
    try:
        bugs = json.loads(path.read_text(encoding="utf-8-sig"))["bugs"]
        if not isinstance(bugs, list):
            raise ValueError
        seen = set()
        for bug in bugs:
            if not all(isinstance(bug[k], str) and bug[k] for k in ("id", "file")):
                raise ValueError
            if not all(type(bug[k]) is int for k in ("task", "line_start", "line_end")):
                raise ValueError
            identity = (bug["task"], bug["id"])
            if identity in seen or not 1 <= bug["line_start"] <= bug["line_end"]:
                raise ValueError
            seen.add(identity)
        return bugs
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError("Unreadable or invalid answer key.") from None


def measure(database: Path, key: Path, tasks: dict[str, int]) -> dict:
    if not tasks:
        raise ValueError("Task mapping required.")
    with closing(db.connect_ro(database)) as conn:
        conn.execute("BEGIN")
        pending = conn.execute(
            "SELECT task_id FROM tasks WHERE status != 'CLOSED' ORDER BY task_id LIMIT 1"
        ).fetchone()
        if pending:
            raise ValueError(f"{pending[0]} is not CLOSED. Answer key was not opened.")
        for task in sorted(tasks):
            row = conn.execute("""
                SELECT r.state FROM tasks t LEFT JOIN rounds r
                ON r.task_id = t.task_id AND r.round_num = 1 WHERE t.task_id = ?
            """, (task,)).fetchone()
            if not row:
                raise ValueError(f"{task} is missing or not CLOSED. Answer key was not opened.")
            if row["state"] not in ("REVIEWED", "INCOMPLETE"):
                raise ValueError(f"{task} round 1 must be REVIEWED or INCOMPLETE. Answer key was not opened.")
        bugs = _read_key(key)
        unmapped = {b["task"] for b in bugs} - set(tasks.values())
        if unmapped:
            raise ValueError(f"Unmapped answer key tasks: {sorted(unmapped)}")
        results = [
            _task(conn, task, number, [b for b in bugs if b["task"] == number])
            for task, number in sorted(tasks.items())
        ]
    return {"round": 1, "rule": RULE, "tasks": results}


def _ids(items):
    return f"{len(items)} [{', '.join(items)}]"


def _render(result):
    yield "Round 1 | " + result["rule"]
    for task in result["tasks"]:
        yield (f"{task['task']} (key {task['key_task']}) | found={_ids(task['found'])}"
               f" | including late={_ids(task['found_including_late'])}")
        for agent in task["agents"]:
            role = "mandatory" if agent["mandatory"] else "optional"
            yield f"  {agent['agent']} | {role} | {agent['state']}"
            if agent["late_only"]:
                yield "    late only"
            if agent["missing"]:
                yield f"    missing | duration_ms=unknown | unassessed={_ids(agent['unassessed'])}"
                if agent["last_error"]:
                    yield f"    last_error={agent['last_error']}"
            for item in agent["rejected"]:
                yield (f"    {item['disposition']} #{item['attempt']} | {item['reason']}"
                       f" | duration_ms={item['duration_ms']}")
            for report in [agent["accepted"], *agent["late"]]:
                if report is None:
                    continue
                label = "accepted" if report is agent["accepted"] else "late"
                yield (f"    {label} #{report['attempt']} | duration_ms={report['duration_ms']}"
                       f" | found={_ids(report['found'])} | missed={_ids(report['missed'])}"
                       f" | uncertain={_ids(report['uncertain'])}"
                       f" | false_alarms={report['false_alarms']} | unlocated={report['unlocated']}")
                for item in report["findings"]:
                    label = "unlocated" if item["unlocated"] else ", ".join(item["matches"]) or "false alarm"
                    if item["ambiguous"]:
                        label += " (ambiguous)"
                    yield f"      {item['text']} -> {label}"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m kommunai.metrics", description=RULE)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--task", action="append", required=True, metavar="ID=NUMBER")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    tasks = {}
    for mapping in args.task:
        task, _, number = mapping.partition("=")
        if not task.strip() or task in tasks or not re.fullmatch("[0-9]+", number):
            parser.error("Expected a unique task ID and number (--task T1=1).")
        tasks[task] = int(number)
    try:
        result = measure(args.db, args.key, tasks)
    except (sqlite3.Error, OSError):
        parser.error("Cannot read state database.")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True) if args.json else "\n".join(_render(result)))


if __name__ == "__main__":
    main()
