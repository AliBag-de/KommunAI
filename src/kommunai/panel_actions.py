"""What the panel buttons do. A request alone changes nothing: every action asks in a Windows dialog."""
from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any, Callable

from . import background
from ._win32 import is_process_alive_and_matching, message_box_confirm
from .core import CODE_NAMES, EXIT_CONFLICT, EXIT_INTERNAL, EXIT_NOT_FOUND, EXIT_USAGE, KommunEngine
from .db import connect_ro
from .setup import make_plan, remember_models, store_plan
from .types import CommandResult
from .writing import latest_writing

FIELDS: dict[str, dict[str, type]] = {
    "close": {"task_id": str, "round": int, "reason": str},
    "reopen": {"task_id": str, "round": int, "reason": str},
    "configure": {"agent_id": str, "model": str, "locality": str, "reason": str},
    "allow": {"agents": list, "require_local": bool},
    "check": {"agent_id": str},
    "resume_review": {"task_id": str, "round": int},
    "reassign": {"task_id": str, "round": int, "writer_id": str, "reason": str},
    "setup": {},
}

TEXT = {
    "tr": {
        "title": "KommunAI onayı",
        "close": "Görev kapatılsın mı?",
        "reopen": "Görev düzeltmeye geri gönderilsin mi?",
        "configure": "Ajan ayarı değiştirilsin mi?",
        "allow": "Ajan izinleri değiştirilsin mi?",
        "check": "Ajan denetlensin mi? (Ajan bir kez çalıştırılır.)",
        "resume_review": "İnceleme sürdürülsün mü? (İnceleyen ajanlar çalıştırılır.)",
        "reassign": "İş başka ajana verilsin mi?",
        "effect": "Sonuç", "close_effect": "Yalnız kayıt kapanır; kod değişmez, birleştirilmez, yayımlanmaz.",
        "writer": "Yazacak", "reviewers": "İnceleyecekler",
        "released": "Yazma kilidi kaldırılacak; eski yazar hâlâ çalışıyorsa önce onu durdur",
        "setup": "Bu ajanlara projede çalışma izni verilsin mi? (Modelleri yazılır, her biri bir kez çalıştırılıp denetlenir.)",
        "project": "Proje", "task": "Görev", "round": "Tur", "commit": "Sürüm", "state": "Tur durumu",
        "reason": "Gerekçe", "agent": "Ajan", "model": "Model", "locality": "Çalıştığı yer",
        "allowed": "İzinli olacaklar", "added": "Eklenen", "removed": "Çıkarılan",
        "local_only": "Yalnız yerel model", "yes": "evet", "no": "hayır", "none": "yok",
        "cloud": "bulut", "local": "yerel",
        "override": "Yazma engeli istisnası kaldırılacak",
        "WRITING": "yazılıyor", "REVIEWING": "inceleniyor", "REVIEWED": "incelendi", "INCOMPLETE": "inceleme eksik",
        "footer": "Bunu siz istemediyseniz Hayır'a basın. 120 saniye içinde yanıt yoksa işlem yapılmaz.",
    },
    "en": {
        "title": "KommunAI approval",
        "close": "Close this task?",
        "reopen": "Send this task back for changes?",
        "configure": "Change this agent's settings?",
        "allow": "Change which agents may work?",
        "check": "Check this agent? (The agent is run once.)",
        "resume_review": "Resume this review? (The reviewing agents are run.)",
        "reassign": "Give this task to another agent?",
        "effect": "Effect", "close_effect": "Only the record is closed; no code is changed, merged or published.",
        "writer": "Writer", "reviewers": "Reviewers",
        "released": "The writer lock will be removed; stop the old writer first if it still works",
        "setup": "Allow these agents to work in this project? (Their models are set; each is run and checked once.)",
        "project": "Project", "task": "Task", "round": "Round", "commit": "Commit", "state": "Round state",
        "reason": "Reason", "agent": "Agent", "model": "Model", "locality": "Runs",
        "allowed": "Allowed from now on", "added": "Added", "removed": "Removed",
        "local_only": "Local models only", "yes": "yes", "no": "no", "none": "none",
        "cloud": "in the cloud", "local": "locally",
        "override": "Write-block exception will be removed",
        "WRITING": "writing", "REVIEWING": "in review", "REVIEWED": "reviewed", "INCOMPLETE": "review incomplete",
        "footer": "If you did not ask for this, choose No. Without an answer in 120 seconds nothing is done.",
    },
}


MAX_VALUE = 300


def _plain(value: Any) -> str:
    """One short printable line, so that a title or a reason cannot imitate other lines of the dialog."""
    text = " ".join("".join(char if char.isprintable() else " " for char in str(value)).split())
    return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "…"


def argument_error(request: Any) -> str | None:
    if not isinstance(request, dict) or not isinstance(request.get("action"), str):
        return "The request must be an object with an action."
    fields = FIELDS.get(request["action"])
    if fields is None:
        return "Unknown action."
    if set(request) - {"action"} != {*fields, "lang"}:
        return f"Expected fields: {', '.join([*fields, 'lang'])}."
    if not isinstance(request["lang"], str) or request["lang"] not in TEXT:
        return "lang must be tr or en."
    for name, kind in fields.items():
        if type(request[name]) is not kind:
            return f"Wrong type: {name}."
    if not all(isinstance(item, str) for item in request.get("agents", [])):
        return "Wrong type: agents."
    if request.get("locality", "cloud") not in ("cloud", "local"):
        return "locality must be cloud or local."
    for name in {"model", "reason", "agent_id", "task_id", "writer_id"} & set(request):
        # The dialog must be able to show exactly what will be stored.
        if request[name].strip() != _plain(request[name]) or len(request[name].strip()) > MAX_VALUE:
            return f"{name} must be one plain line of at most {MAX_VALUE} characters."
    return None


def review_log(root: Path, task_id: str, round_num: int) -> Path:
    return background.job_log(root, task_id, str(round_num))


def check_log(root: Path, agent_id: str) -> Path:
    return background.job_log(root, "check", agent_id)


def review_alive(root: Path, task_id: str, round_num: int, assignments: list[sqlite3.Row]) -> bool:
    return background.job_alive(review_log(root, task_id, round_num)) or any(
        row["state"] == "RUNNING" and is_process_alive_and_matching(row["runner_pid"], row["runner_started_at"])
        for row in assignments
    )


class PanelActions:
    def __init__(
        self,
        root: Path,
        ask: Callable[[str, str], bool] = message_box_confirm,
        engine_factory: Callable[..., KommunEngine] = KommunEngine,
        start_job: Callable[..., None] = background.start_job,
    ) -> None:
        self._root = Path(root).resolve()
        self._ask = ask
        self._engine_factory = engine_factory
        self._start_job = start_job

    def run(self, request: Any) -> dict[str, Any]:
        problem = argument_error(request)
        if problem is not None:
            return self._reply("BAD_REQUEST", problem)
        dialog = background.exclusive(background.job_log(self._root, "dialog"), wait=False)
        try:
            dialog.__enter__()
        except OSError:
            return self._reply("BUSY", "Another approval window is open.")
        try:
            return self._run(request)
        except Exception as exc:  # A failed action must not end the panel.
            return self._reply(CODE_NAMES[EXIT_INTERNAL], f"{type(exc).__name__}: {exc}")
        finally:
            dialog.__exit__(None, None, None)

    @staticmethod
    def _reply(code: str, error: str | None = None) -> dict[str, Any]:
        return {"ok": error is None, "code": code, "error": error}

    def _snapshot(self, queries: list[tuple[str, tuple[Any, ...]]]) -> list[list[tuple[Any, ...]]]:
        conn = connect_ro(self._root / "coordination" / "state.db")
        try:
            return self._read(conn, queries)
        finally:
            conn.close()

    @staticmethod
    def _read(conn: sqlite3.Connection, queries: list[tuple[str, tuple[Any, ...]]]) -> list[list[tuple[Any, ...]]]:
        return [[tuple(row) for row in conn.execute(query, args)] for query, args in queries]

    def _run(self, request: dict[str, Any]) -> dict[str, Any]:
        action = request["action"]
        words = TEXT[request["lang"]]
        if action == "setup":
            return self._run_setup(words)
        if "task_id" in request:
            query = (
                "SELECT t.title, t.status, t.current_round, r.state, r.commit_sha, t.writer_id FROM tasks t "
                "JOIN rounds r ON r.task_id = t.task_id AND r.round_num = t.current_round WHERE t.task_id = ?"
            )
            key: tuple[Any, ...] = (request["task_id"],)
        elif action == "allow":
            query = (
                "SELECT agent_id, allowed, write_block_override, configured_model, locality, "
                "(SELECT value FROM project_config WHERE key = 'require_local') FROM agents ORDER BY agent_id"
            )
            key = ()
        else:
            query = "SELECT configured_model, locality, config_generation, allowed FROM agents WHERE agent_id = ?"
            key = (request["agent_id"],)

        queries = [(query, key)]
        if action == "resume_review":
            queries.append((
                "SELECT agent_id, state, attempt_count FROM review_assignments "
                "WHERE task_id = ? AND round_num = ? ORDER BY agent_id", (request["task_id"], request["round"]),
            ))
        if action == "reassign":
            queries += [
                ("SELECT agent_id, is_mandatory FROM task_reviewers WHERE task_id = ? ORDER BY rowid", key),
                ("SELECT agent_id, acquired_at FROM writer_lock WHERE task_id = ?", key),
                ("SELECT agent_id, allowed, configured_model, locality, write_block_status FROM agents ORDER BY agent_id", ()),
            ]
        approved = self._snapshot(queries)
        before = approved[0]
        if action == "allow":
            request["agents"] = sorted({agent.strip() for agent in request["agents"]})
        if not before or not set(request.get("agents", [])) <= {row[0] for row in before}:
            return self._reply(CODE_NAMES[EXIT_NOT_FOUND], "Not found.")
        if "task_id" in request and before[0][2] != request["round"]:
            return self._reply("CHANGED", "The task is in another round now.")
        if action == "reassign":
            new = request["writer_id"]
            if new not in {row[0] for row in approved[3]}:
                return self._reply(CODE_NAMES[EXIT_NOT_FOUND], "Not found.")
            for name, mandatory in (("reviewers", 1), ("optional", 0)):
                request[name] = [row[0] for row in approved[1] if row[1] == mandatory and row[0] != new]
            request["lock_of"] = approved[2][0][0] if approved[2] else None
            if self._writer_runs(request["task_id"]):
                return self._reply(CODE_NAMES[EXIT_CONFLICT], "The writer still works on this task.")
        if action == "check":
            request["generation"] = before[0][2]
        if action == "check" and _plain(before[0][0]) != before[0][0]:
            return self._reply(CODE_NAMES[EXIT_USAGE], "The model name cannot be shown completely; set it again.")
        lines = getattr(self, f"_describe_{action}", self._describe_task)(request, before, words)
        text = "\n".join([
            words[action], "",
            f"{words['project']}: {_plain(self._root.name)}",
            *(f"{label}: {value if label == words['model'] else _plain(value)}" for label, value in lines),
            "", words["footer"],
        ])
        outcome = {"code": ""}

        def confirm(_: str = "") -> bool:
            if not self._ask(words["title"], text):
                outcome["code"] = "DECLINED"
            elif self._snapshot(queries) != approved:
                outcome["code"] = "CHANGED"
            return not outcome["code"]

        def still_approved(conn: sqlite3.Connection) -> bool:
            if self._read(conn, queries) != approved:
                outcome["code"] = "CHANGED"
            return not outcome["code"]

        engine = self._engine_factory(self._root, confirm_fn=confirm, still_approved=still_approved)
        result = getattr(self, f"_do_{action}")(request, engine, confirm)
        if outcome["code"]:
            declined = outcome["code"] == "DECLINED"
            return self._reply(
                outcome["code"], "Not approved." if declined else "The state changed while the window was open."
            )
        return self._reply(result.code, None if result.ok else result.error or result.code)

    def _run_setup(self, words: dict[str, str]) -> dict[str, Any]:
        engine = self._engine_factory(self._root)
        plan = make_plan(engine)
        if plan.error is not None:
            return self._reply(plan.error.code, plan.error.error)
        if plan.done:
            return self._reply(CODE_NAMES[0])
        if any(_plain(step.model) != step.model for step in plan.steps):
            return self._reply(CODE_NAMES[EXIT_USAGE], "A model name cannot be shown completely; set it again.")
        text = "\n".join([
            words["setup"], "", f"{words['project']}: {self._root}",
            *(f"{step.agent_id}: {step.model} ({words[step.locality]})" for step in plan.steps),
            *(f"{words['override']}: {step.agent_id}" for step in plan.steps if step.ends_exception),
            "", words["footer"],
        ])
        if not self._ask(words["title"], text):
            return self._reply("DECLINED", "Not approved.")
        stored = store_plan(engine, plan)
        if isinstance(stored, CommandResult):
            changed = stored.exit_code == EXIT_CONFLICT
            return self._reply("CHANGED" if changed else stored.code, stored.error)
        for step in plan.steps:
            log = check_log(self._root, step.agent_id)
            with background.exclusive(log):
                if step.needs_check and not background.job_alive(log):
                    self._start_job(
                        self._root, log, "check", "--generation", str(stored[step.agent_id]), "--", step.agent_id
                    )
        return self._reply(CODE_NAMES[0])

    # What the dialog says ---------------------------------------------

    @staticmethod
    def _describe_task(request: dict[str, Any], rows: list[tuple[Any, ...]], words: dict[str, str]) -> list[tuple[str, Any]]:
        title, _, round_num, state, commit, _ = rows[0]
        lines = [
            (words["task"], f"{request['task_id']} ({title})"),
            (words["round"], round_num),
            (words["state"], words[state]),
            (words["commit"], (commit or "-")[:10]),
        ]
        if request.get("action") == "close":
            lines.append((words["effect"], words["close_effect"]))
        return lines + ([(words["reason"], request["reason"])] if "reason" in request else [])

    @classmethod
    def _describe_reassign(cls, request: dict[str, Any], rows: list[tuple[Any, ...]], words: dict[str, str]) -> list[tuple[str, Any]]:
        lines = cls._describe_task({"task_id": request["task_id"]}, rows, words)
        lines += [
            (words["writer"], f"{rows[0][5]} → {request['writer_id']}"),
            (words["reviewers"], ", ".join(request["reviewers"] + request["optional"]) or words["none"]),
            (words["reason"], request["reason"]),
        ]
        return lines + ([(words["released"], request["lock_of"])] if request["lock_of"] else [])

    @staticmethod
    def _describe_check(request: dict[str, Any], rows: list[tuple[Any, ...]], words: dict[str, str]) -> list[tuple[str, Any]]:
        return [(words["agent"], request["agent_id"]), (words["model"], _plain(rows[0][0]))]

    @staticmethod
    def _describe_configure(request: dict[str, Any], rows: list[tuple[Any, ...]], words: dict[str, str]) -> list[tuple[str, Any]]:
        model, locality = rows[0][:2]
        new_locality = words.get(request["locality"], request["locality"])
        return [
            (words["agent"], request["agent_id"]),
            (words["model"], f"{_plain(model)[:60]} → {request['model'].strip()}"),
            (words["locality"], f"{words[locality]} → {new_locality}"),
            (words["reason"], request["reason"]),
        ]

    @staticmethod
    def _describe_allow(request: dict[str, Any], rows: list[tuple[Any, ...]], words: dict[str, str]) -> list[tuple[str, Any]]:
        old, new = {row[0] for row in rows if row[1]}, set(request["agents"])
        overrides = [row[0] for row in rows if row[2]]

        def names(items: Any) -> str:
            return ", ".join(sorted(items)) or words["none"]

        lines = [
            (words["allowed"], names(new)),
            (words["added"], names(new - old)),
            (words["removed"], names(old - new)),
            (words["local_only"], words["yes" if request["require_local"] else "no"]),
        ]
        return lines + ([(words["override"], names(overrides))] if overrides else [])

    # What the actions do ----------------------------------------------

    def _do_close(self, request: dict[str, Any], engine: KommunEngine, _: Any) -> CommandResult:
        return engine.close_task(request["task_id"], request["reason"])

    def _do_reopen(self, request: dict[str, Any], engine: KommunEngine, _: Any) -> CommandResult:
        return engine.reopen_task(request["task_id"], request["reason"])

    def _writer_runs(self, task_id: str) -> bool:
        last = latest_writing(self._root, task_id)
        return last is not None and last["state"] == "RUNNING"

    def _do_reassign(self, request: dict[str, Any], engine: KommunEngine, _: Any) -> CommandResult:
        # let_agent_write takes the same lock, so no writer starts while the task changes hands.
        with background.exclusive(background.job_log(self._root, "write")):
            if self._writer_runs(request["task_id"]):
                error = "The writer still works on this task."
                return CommandResult(False, EXIT_CONFLICT, CODE_NAMES[EXIT_CONFLICT], "reassign", "", error, {})
            return engine.reassign_task(
                request["task_id"], request["reason"], request["writer_id"],
                request["reviewers"], request["optional"], release_lock=True,
            )

    def _do_configure(self, request: dict[str, Any], engine: KommunEngine, _: Any) -> CommandResult:
        result = engine.agents_configure(
            request["agent_id"], request["model"], request["locality"], request["reason"]
        )
        if result.ok:
            remember_models({result.data["agent_id"]: result.data["model"]})
        return result

    def _do_allow(self, request: dict[str, Any], engine: KommunEngine, _: Any) -> CommandResult:
        return engine.agents_allow(request["agents"], require_local=request["require_local"])

    def _start_after(
        self, confirm: Callable[..., bool], blocked: Callable[[], bool], log: Path, *command: str
    ) -> CommandResult:
        exit_code, error = 0, None
        # Asked again after the dialog: an agent may have started the same job meanwhile.
        if blocked():
            exit_code = EXIT_CONFLICT
        elif confirm():
            with background.exclusive(log):
                if blocked():
                    exit_code = EXIT_CONFLICT
                else:
                    self._start_job(self._root, log, *command)
        if exit_code:
            error = "This is already running or can no longer be started."
        return CommandResult(exit_code == 0, exit_code, CODE_NAMES[exit_code], command[0], "", error, {})

    def _do_check(self, request: dict[str, Any], _: Any, confirm: Callable[..., bool]) -> CommandResult:
        log = check_log(self._root, request["agent_id"])
        return self._start_after(
            confirm, lambda: background.job_alive(log), log,
            "check", "--generation", str(request["generation"]), "--", request["agent_id"],
        )

    def _do_resume_review(self, request: dict[str, Any], _: Any, confirm: Callable[..., bool]) -> CommandResult:
        task_id, round_num = request["task_id"], request["round"]
        log = review_log(self._root, task_id, round_num)

        def blocked() -> bool:
            conn = connect_ro(self._root / "coordination" / "state.db")
            try:
                state = conn.execute(
                    "SELECT state FROM rounds WHERE task_id = ? AND round_num = ?", (task_id, round_num)
                ).fetchone()
                rows = conn.execute(
                    "SELECT state, runner_pid, runner_started_at FROM review_assignments "
                    "WHERE task_id = ? AND round_num = ?", (task_id, round_num),
                ).fetchall()
            finally:
                conn.close()
            return state["state"] != "REVIEWING" or review_alive(self._root, task_id, round_num, rows)

        return self._start_after(confirm, blocked, log, "review", "--round", str(round_num), "--", task_id)
