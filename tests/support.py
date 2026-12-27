import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path

from kommunai.types import DriverOutput, ProcessResult

MODELS = {"codex": ("openai", "gpt-test"), "claude": ("anthropic", "claude-test"),
          "gemini": ("google", "gemini-test"), "agy": ("google", "gemini-alt"),
          "dsh": ("ollama", "deepseek-test")}


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgSign=false", *args], cwd=root, timeout=8,
        encoding="utf-8").strip()


def race(*calls):
    barrier = threading.Barrier(len(calls), timeout=8)

    def invoke(call):
        barrier.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(invoke, calls))


@contextmanager
def paused(driver, call, stage="hook"):
    entered, release = threading.Event(), threading.Event()

    def pause(req):
        entered.set()
        if not release.wait(12):
            raise TimeoutError("driver not released")

    setattr(driver, stage, pause)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(call)
        try:
            if not entered.wait(8):
                raise AssertionError(result.result(timeout=1))
            yield result
        finally:
            release.set()
            setattr(driver, stage, None)
            result.result(timeout=8)


def revision(root):
    return git(root, "log", "-1", "--format=%H %T").split()


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="I04 seed ")
        cls.addClassCleanup(temp.cleanup)
        cls.seed = root = Path(temp.name)
        git(root, "init", "-q", "--object-format=sha1")
        (root / "sample file.txt").write_bytes(b"one\r\ntwo\r\n")
        git(root, "add", "sample file.txt")
        git(root, "commit", "-qm", "fixture")
        cls.sha, cls.tree = revision(root)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="I04 test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.coord = self.root / "coordination"
        self.db = self.coord / "state.db"
        shutil.copytree(self.seed, self.root, dirs_exist_ok=True)

    def sql(self, query, *args):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            return db.execute(query, args).fetchall()

    def one(self, query, *args):
        row, = self.sql(query, *args)
        return row


class FakeDriver:
    locality = "cloud"

    def __init__(self, agent_id, *responses):
        self.agent_id = agent_id
        self.provider = MODELS[agent_id][0]
        self.responses = responses
        self.calls = []
        self.hook = None
        self.before_pid = self.after_pid = self.after_exit = None
        self.started = []
        self.finished = []
        self.marker = None
        self.write_block = "VERIFIED"

    def run_check(self, temp_repo, configured_model, timeout_sec=180.0):
        # Provisional keys from section 3.3. Section 7.1 specifies only dict.
        if self.write_block == "BREACHED":
            (temp_repo / "fake-write").touch()
        return {"connectivity": "OK", "report_format": "OK",
                "write_block": self.write_block, "duration_ms": 1250}

    def probe(self, req):
        import os
        import sys
        from kommunai.process import run_process
        from kommunai.types import ProcessSpec

        def record(info):
            self.started.append(info)
            if self.before_pid:
                self.before_pid(req)
            req.on_process_start(info)
            if self.after_pid:
                self.after_pid(req)

        code = "print('resumed')"
        if self.marker:
            code = "from pathlib import Path; Path(" + repr(str(self.marker)) + ").touch(); " + code
        spec = ProcessSpec([sys.executable, "-B", "-c", code],
                           req.worktree_dir, dict(os.environ), 4, on_start=record)
        self.finished.append(run_process(spec))
        if self.after_exit:
            self.after_exit(req)

    def run_review(self, req):
        self.calls.append(req)
        root = req.worktree_dir
        head, tree = revision(root)
        if self.before_pid or self.after_pid or self.after_exit:
            self.probe(req)
        if self.hook:
            self.hook(req)
        fault = (self.responses[req.attempt_num - 1]
                 if req.attempt_num <= len(self.responses) else "ok")
        after, final_tree = revision(root)
        clean = not git(root, "status", "--porcelain", "--ignored")
        reason = {"timeout": "TIMEOUT", "cancel": "CANCELLED",
                  "crash": "CRASHED"}.get(fault, "COMPLETED")
        code = 0 if reason == "COMPLETED" else 1
        declared = "0" * 40 if fault == "wrong" else head
        body = "## Summary\nChecked fixture.\n\n## Findings\n- [HIGH] sample file.txt:1 - Missing field.\n"
        raw = f"REVIEWED_COMMIT: {declared}\nVERDICT: FINDINGS\n{body}" if not code and fault != "empty" else ""
        result = ProcessResult(code, raw, "", 1250, fault == "timeout", reason, not raw)
        report = f"""---
task_id: {req.task_id}
round: {req.round_num}
agent: {self.agent_id}
model: {req.configured_model}
model_source: requested
provider: {self.provider}
locality: {self.locality}
commit: {declared}
tree: {final_tree}
duration_ms: 1250
exit_code: {code}
termination_reason: {reason}
verdict: FINDINGS
---

{body}"""
        return DriverOutput(self.agent_id, req.configured_model, "requested",
                            self.provider, self.locality, head, tree, after,
                            final_tree, clean, result, report if raw else "")
