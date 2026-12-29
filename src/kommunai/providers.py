"""Models and remaining usage, as each agent's own program reports them.

No model is run and no login file is read: every program is asked with its own query. What a
program does not offer stays empty; the panel then says so instead of guessing.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable
import urllib.request

from .process import run_process
from .types import ProcessSpec

MAX_AGE_SEC = 300.0
_TIMEOUT_SEC = 45.0
_MAX_MODELS = 200
_OLLAMA_LOCAL = "http://127.0.0.1:11434/api/tags"
_OLLAMA_CLOUD = "https://ollama.com/api/tags"

Info = dict[str, Any]
# Whether the project allows local models only; a function, because it can change during a query.
Rule = Callable[[], bool]


def _anywhere() -> bool:
    return False


def _info(models: list[Info], usage: list[Info] | None) -> Info:
    """`usage` None means that the program does not offer it."""
    unique = {item["name"]: item for item in models if _plain(item["name"])}
    return {"models": list(unique.values())[:_MAX_MODELS], "usage": usage, "error": None}


def _plain(name: Any) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 300 and name.isprintable() and name == name.strip()


def _model(name: Any, label: Any = None, locality: str = "cloud") -> Info:
    return {"name": name, "label": label if _plain(label) else name, "locality": locality}


def _limit(minutes: int, used: float, resets_at: str | None, covers: str | None = None) -> Info:
    """`covers` names the models that share this limit; None means all of them."""
    return {"window_minutes": minutes, "used_percent": max(0, min(100, round(used))), "resets_at": resets_at, "covers": covers}


def _utc(value: Any) -> str | None:
    if isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value, timezone.utc)
    elif isinstance(value, str) and value:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    else:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# Asking the programs --------------------------------------------------


def _command(name: str) -> list[str]:
    from .drivers.base import resolve_command

    return resolve_command(name)


def _run(argv: list[str]) -> str:
    done = run_process(ProcessSpec(argv, Path(tempfile.gettempdir()), {"NO_COLOR": "1"}, _TIMEOUT_SEC, ""))
    if done.termination_reason != "COMPLETED":
        raise ValueError(f"{done.termination_reason}, exit code {done.exit_code}")
    return done.stdout


def _converse(argv: list[str], requests: list[Info], answered: Callable[[Info], Any], wanted: set[Any]) -> dict[Any, Info]:
    """Send JSON lines and read until every wanted answer arrived. The program ends when its input closes."""
    process = subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=tempfile.gettempdir(), env={**os.environ, "NO_COLOR": "1"}, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    lines: queue.Queue[bytes] = queue.Queue()

    def read() -> None:
        # In its own thread: a read cannot be given a time limit, waiting for the queue can.
        with process.stdout as stream:  # type: ignore[union-attr]
            for line in stream:
                lines.put(line)
        lines.put(b"")

    threading.Thread(target=read, daemon=True).start()
    deadline = time.monotonic() + _TIMEOUT_SEC
    answers: dict[Any, Info] = {}
    try:
        assert process.stdin is not None
        process.stdin.write("".join(json.dumps(item) + "\n" for item in requests).encode())
        process.stdin.flush()
        while wanted - set(answers):
            try:
                left = deadline - time.monotonic()
                if left <= 0:  # Also when a talkative program keeps the queue full.
                    raise queue.Empty
                line = lines.get(timeout=left)
            except queue.Empty:
                raise TimeoutError("no answer in time") from None
            if not line:
                raise ValueError("the program ended without an answer")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            key = answered(message) if isinstance(message, dict) else None
            if key in wanted:
                answers[key] = message
        return answers
    finally:
        _end(process)


def _end(process: subprocess.Popen[bytes]) -> None:
    try:
        process.stdin.close()  # type: ignore[union-attr]
    except OSError:
        pass
    try:
        process.wait(5)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        # The program may be a node script with a child of its own.
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    if process.poll() is None:
        process.kill()


def ask_claude(_local_only: Rule = _anywhere) -> Info:
    requests = [
        {"type": "control_request", "request_id": name, "request": {"subtype": name}} for name in ("initialize", "get_usage")
    ]
    answers = _converse(
        [*_command("claude"), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
         "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"],
        requests, lambda message: (message.get("response") or {}).get("request_id"), {"initialize", "get_usage"},
    )
    return parse_claude(answers["initialize"]["response"], answers["get_usage"]["response"])


def parse_claude(start: Info, usage: Info) -> Info:
    models = [
        _model(item.get("resolvedModel") or item.get("value"), item.get("displayName"))
        for item in start["response"]["models"] if item.get("value") != "default"
    ]
    limits = (usage.get("response") or {}).get("rate_limits") or {}
    found = [
        _limit(minutes, limits[key]["utilization"], _utc(limits[key].get("resets_at")), covers)
        for key, minutes, covers in (
            ("five_hour", 300, None), ("seven_day", 10080, None),
            ("seven_day_opus", 10080, "opus"), ("seven_day_sonnet", 10080, "sonnet"),
        )
        if isinstance(limits.get(key), dict) and limits[key].get("utilization") is not None
    ]
    return _info(models, found or None)


def ask_codex(_local_only: Rule = _anywhere) -> Info:
    answers = _converse(
        [*_command("codex"), "app-server"],
        [
            {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "kommunai", "version": "1"}}},
            {"method": "initialized"},
            {"id": 2, "method": "account/rateLimits/read"},
            {"id": 3, "method": "model/list", "params": {}},
        ],
        lambda message: message.get("id"), {2, 3},
    )
    return parse_codex(answers[3], answers[2])


def parse_codex(models: Info, limits: Info) -> Info:
    rates = (limits.get("result") or {}).get("rateLimits") or {}
    found = [
        _limit(int(rates[key]["windowDurationMins"]), rates[key]["usedPercent"], _utc(rates[key].get("resetsAt")))
        for key in ("primary", "secondary")
        if isinstance(rates.get(key), dict) and rates[key].get("windowDurationMins")
    ]
    listed = (models.get("result") or {}).get("data") or []
    return _info([_model(item.get("id"), item.get("displayName")) for item in listed if not item.get("hidden")], found or None)


def ask_agy(_local_only: Rule = _anywhere) -> Info:
    command = _command("agy")
    return parse_agy(_run([*command, "models"]), _run([*command, "usage", "--json"]))


def parse_agy(models: str, usage: str) -> Info:
    # "<id> TAB <name>"; the reviews use the name.
    listed = [_model(line.split("\t")[1].strip()) for line in models.splitlines() if line.count("\t") == 1]
    groups = json.loads(usage)["command"]["data"]["groups"]
    windows = {"5h": 300, "weekly": 10080}
    found = [
        _limit(windows[bucket["window"]], 100 * (1 - bucket["remaining_fraction"]), _utc(bucket.get("reset_time")),
               f"{group.get('name', '')} {group.get('description', '')}")
        for group in groups for bucket in group["buckets"] if bucket.get("window") in windows
    ]
    return _info(listed, sorted(found, key=lambda item: item["window_minutes"]) or None)


def ask_dsh(local_only: Rule = _anywhere) -> Info:
    def read(url: str) -> list[Info]:
        request = urllib.request.Request(url, headers={"User-Agent": "KommunAI"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read(2_000_000))["models"]

    installed = read(_OLLAMA_LOCAL)
    try:
        offered = [] if local_only() else read(_OLLAMA_CLOUD)
    except (OSError, ValueError, KeyError):
        offered = []  # Without the internet the installed models are still useful.
    return parse_dsh(installed, offered)


def parse_dsh(installed: list[Info], offered: list[Info]) -> Info:
    models = [_model(item["name"], None, "cloud" if item.get("remote_host") else "local") for item in installed]
    for name in sorted(str(item["name"]) for item in offered):
        models.append(_model(name + ("-cloud" if ":" in name else ":cloud")))
    return _info(models, None)


SOURCES: dict[str, Callable[[Rule], Info]] = {"claude": ask_claude, "codex": ask_codex, "agy": ask_agy, "dsh": ask_dsh}
# Asked in a project that allows local models only.
LOCAL_SOURCES = {"dsh"}


# What the panel shows -------------------------------------------------


def limits_for(model: str, usage: list[Info] | None) -> list[Info] | None:
    """Only the limits that count for this model; empty if the program lists none for it."""
    if usage is None:
        return None
    base = re.sub(r"\s*\([^()]*\)$", "", model).casefold()

    def counts(item: Info) -> bool:
        covers = item["covers"]
        return covers is None or covers.casefold() in base or (base not in ("", "unknown") and base in covers.casefold())

    return [{key: value for key, value in item.items() if key != "covers"} for item in usage if counts(item)]


class Providers:
    """Asks in the background, at most every five minutes and only while somebody looks at the panel."""

    def __init__(self, sources: dict[str, Callable[[Rule], Info]] | None = None, max_age_sec: float = MAX_AGE_SEC) -> None:
        self._sources = SOURCES if sources is None else sources
        self._max_age = max_age_sec
        self._lock = threading.Lock()
        self._known: dict[str, Info] = {}
        self._asked_at: float | None = None
        self._asked_local_only = False
        self._local_only = False
        self._running = False

    def add_to(self, state: Info) -> None:
        """Put the last known answers into the panel state and start a new round if they are old."""
        local_only = bool(state["project"]["require_local"])
        self._refresh(local_only)
        with self._lock:
            known = dict(self._known)
        for agent in state["agents"]:
            name = agent["agent_id"]
            info = known.get(name)
            agent["models"] = [
                item for item in (info or {}).get("models", []) if not local_only or item["locality"] == "local"
            ]
            agent["usage"], agent["usage_state"] = None, self._usage_state(name, info, local_only)
            if agent["usage_state"] == "ok":
                limits = limits_for(agent["configured_model"], info["usage"]) or []
                agent["usage"] = [item for item in limits if not _passed(item["resets_at"])]
                if not agent["usage"]:
                    agent["usage_state"] = "loading" if limits else "unmatched"

    def _usage_state(self, name: str, info: Info | None, local_only: bool) -> str:
        if name not in self._sources:
            return "not_offered"
        if local_only and name not in LOCAL_SOURCES:
            return "local_only"
        # After a long pause of the panel the last figures would mislead.
        if info is None or time.monotonic() - info["at"] > 2 * self._max_age:
            return "loading"
        if info["error"]:
            return "failed"
        return "ok" if info["usage"] else "not_offered"

    def _refresh(self, local_only: bool) -> None:
        now = time.monotonic()
        with self._lock:
            self._local_only = local_only
            fresh = self._asked_at is not None and now - self._asked_at < self._max_age
            # A project that was local only has not asked the cloud programs yet.
            if self._running or (fresh and (local_only or not self._asked_local_only)):
                return
            self._running, self._asked_at, self._asked_local_only = True, now, local_only
        threading.Thread(target=self._ask_all, daemon=True).start()

    def _ask_all(self) -> None:
        def ask(name: str) -> None:
            # Read here and not at the start: the rule can change while other programs are asked.
            if self._local_only and name not in LOCAL_SOURCES:
                self._asked_local_only = True
                return
            try:
                info = self._sources[name](lambda: self._local_only)
            except Exception as exc:  # A program that changed its answer must not hurt the panel.
                old = self._known.get(name)
                # The list stays useful, an old usage figure would mislead.
                info = {"models": old["models"] if old else [], "usage": None, "error": type(exc).__name__}
            with self._lock:
                self._known[name] = {**info, "at": time.monotonic()}

        try:
            # Two at a time: each program needs memory for a moment.
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(ask, self._sources))
        finally:
            with self._lock:
                # The rule came during this round: something may not have been asked.
                self._asked_local_only = self._asked_local_only or self._local_only
                self._running = False


def _passed(moment: str | None) -> bool:
    return moment is not None and datetime.fromisoformat(moment.replace("Z", "+00:00")) <= datetime.now(timezone.utc)
