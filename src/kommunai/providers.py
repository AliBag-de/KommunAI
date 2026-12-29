"""Models and remaining usage, as each agent's own program reports them.

No model is run and no login file is read: every program is asked with its own query. What a
program does not offer stays empty; the panel then says so instead of guessing.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable
import urllib.request

MAX_AGE_SEC = 300.0
_TIMEOUT_SEC = 45.0
_MAX_MODELS = 200
_OLLAMA_LOCAL = "http://127.0.0.1:11434/api/tags"
_OLLAMA_CLOUD = "https://ollama.com/api/tags"

Info = dict[str, Any]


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


def _environment() -> dict[str, str]:
    return {**os.environ, "NO_COLOR": "1"}


def _command(name: str) -> list[str]:
    from .drivers.base import resolve_command

    return resolve_command(name)


def _run(argv: list[str]) -> str:
    done = subprocess.run(
        argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=_TIMEOUT_SEC, cwd=tempfile.gettempdir(), env=_environment(), creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if done.returncode != 0:
        raise ValueError(f"exit code {done.returncode}")
    return done.stdout


def _converse(argv: list[str], requests: list[Info], answered: Callable[[Info], Any], wanted: set[Any]) -> dict[Any, Info]:
    """Send JSON lines and read until every wanted answer arrived. The program ends when its input closes."""
    process = subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=tempfile.gettempdir(), env=_environment(), creationflags=subprocess.CREATE_NO_WINDOW,
    )

    def stop() -> None:
        # The program may be a node script with a child of its own.
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )

    timer = threading.Timer(_TIMEOUT_SEC, stop)
    timer.start()
    answers: dict[Any, Info] = {}
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write("".join(json.dumps(item) + "\n" for item in requests).encode())
        process.stdin.flush()
        while wanted - set(answers):
            line = process.stdout.readline()
            if not line:
                raise ValueError("the program ended without an answer")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            key = answered(message) if isinstance(message, dict) else None
            if key in wanted:
                answers[key] = message
        process.stdin.close()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            stop()
        return answers
    finally:
        timer.cancel()
        if process.poll() is None:
            stop()
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()  # type: ignore[union-attr]
            except OSError:
                pass
        process.wait(10)


def ask_claude(_local_only: bool = False) -> Info:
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


def ask_codex(_local_only: bool = False) -> Info:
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


def ask_agy(_local_only: bool = False) -> Info:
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


def ask_dsh(local_only: bool = False) -> Info:
    def read(url: str) -> list[Info]:
        request = urllib.request.Request(url, headers={"User-Agent": "KommunAI"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read(2_000_000))["models"]

    installed = read(_OLLAMA_LOCAL)
    try:
        offered = [] if local_only else read(_OLLAMA_CLOUD)
    except (OSError, ValueError, KeyError):
        offered = []  # Without the internet the installed models are still useful.
    return parse_dsh(installed, offered)


def parse_dsh(installed: list[Info], offered: list[Info]) -> Info:
    models = [_model(item["name"], None, "cloud" if item.get("remote_host") else "local") for item in installed]
    for name in sorted(str(item["name"]) for item in offered):
        models.append(_model(name + ("-cloud" if ":" in name else ":cloud")))
    return _info(models, None)


SOURCES: dict[str, Callable[[bool], Info]] = {"claude": ask_claude, "codex": ask_codex, "agy": ask_agy, "dsh": ask_dsh}


# What the panel shows -------------------------------------------------


def limits_for(model: str, usage: list[Info] | None) -> list[Info] | None:
    """Only the limits that count for this model; all of them if none matches."""
    if usage is None:
        return None
    base = re.sub(r"\s*\([^()]*\)$", "", model).casefold()

    def counts(item: Info) -> bool:
        covers = item["covers"]
        return covers is None or covers.casefold() in base or (base not in ("", "unknown") and base in covers.casefold())

    chosen = [item for item in usage if counts(item)] or usage
    return [{key: value for key, value in item.items() if key != "covers"} for item in chosen]


class Providers:
    """Asks in the background, at most every five minutes and only while somebody looks at the panel."""

    def __init__(self, sources: dict[str, Callable[[bool], Info]] | None = None, max_age_sec: float = MAX_AGE_SEC) -> None:
        self._sources = SOURCES if sources is None else sources
        self._max_age = max_age_sec
        self._lock = threading.Lock()
        self._known: dict[str, Info] = {}
        self._asked_at: float | None = None
        self._asked_local_only: bool | None = None
        self._running = False

    def add_to(self, state: Info) -> None:
        """Put the last known answers into the panel state and start a new round if they are old."""
        local_only = bool(state["project"]["require_local"])
        self._refresh(local_only)
        with self._lock:
            known = dict(self._known)
        for agent in state["agents"]:
            info = known.get(agent["agent_id"])
            agent["models"] = [
                item for item in (info or {}).get("models", []) if not local_only or item["locality"] == "local"
            ]
            agent["usage"] = limits_for(agent["configured_model"], info["usage"]) if info else None
            if agent["agent_id"] not in self._sources:
                agent["usage_state"] = "not_offered"
            elif info is None:
                agent["usage_state"] = "loading"
            elif info["error"]:
                agent["usage_state"] = "failed"
            else:
                agent["usage_state"] = "ok" if info["usage"] else "not_offered"

    def _refresh(self, local_only: bool) -> None:
        now = time.monotonic()
        with self._lock:
            fresh = self._asked_at is not None and now - self._asked_at < self._max_age and self._asked_local_only == local_only
            if self._running or fresh:
                return
            self._running, self._asked_at, self._asked_local_only = True, now, local_only
        threading.Thread(target=self._ask_all, args=(local_only,), daemon=True).start()

    def _ask_all(self, local_only: bool) -> None:
        def ask(agent: str) -> None:
            try:
                info = self._sources[agent](local_only)
            except Exception as exc:  # A program that changed its answer must not hurt the panel.
                with self._lock:
                    old = self._known.get(agent)
                # The list stays useful, an old usage figure would mislead.
                info = {"models": old["models"] if old else [], "usage": None, "error": type(exc).__name__}
            with self._lock:
                self._known[agent] = info

        try:
            # Two at a time: each program needs memory for a moment.
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(ask, self._sources))
        finally:
            with self._lock:
                self._running = False
