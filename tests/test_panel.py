from __future__ import annotations

from contextlib import closing, redirect_stderr, redirect_stdout
import http.client
import io
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from kommunai import panel
from kommunai.core import KommunEngine
from kommunai.types import DriverOutput, ProcessResult
from tests.support import MODELS, FakeDriver, Repo, revision


class _CustomReportDriver(FakeDriver):
    def __init__(
        self,
        agent_id: str,
        *,
        model_source: str = "requested",
        reports_by_task: dict[str, tuple[str, str]] | None = None,
        responses: tuple[str, ...] = (),
    ) -> None:
        super().__init__(agent_id, *responses)
        self.model_source = model_source
        self.reports_by_task = reports_by_task or {}

    def run_review(self, req):
        if req.task_id not in self.reports_by_task:
            return super().run_review(req)

        self.calls.append(req)
        head, tree = revision(req.worktree_dir)
        verdict, body = self.reports_by_task[req.task_id]
        raw = f"REVIEWED_COMMIT: {head}\nVERDICT: {verdict}\n{body}"
        proc = ProcessResult(
            exit_code=0,
            stdout=raw,
            stderr="",
            duration_ms=1250,
            timed_out=False,
            termination_reason="COMPLETED",
            empty_output=False,
        )
        report = (
            "---\n"
            f"task_id: {req.task_id}\n"
            f"round: {req.round_num}\n"
            f"agent: {self.agent_id}\n"
            f"model: {req.configured_model}\n"
            f"model_source: {self.model_source}\n"
            f"provider: {self.provider}\n"
            f"locality: {self.locality}\n"
            f"commit: {head}\n"
            f"tree: {tree}\n"
            "duration_ms: 1250\n"
            "exit_code: 0\n"
            "termination_reason: COMPLETED\n"
            f"verdict: {verdict}\n"
            "---\n\n"
            f"{body}"
        )
        return DriverOutput(
            agent_id=self.agent_id,
            real_model=req.configured_model,
            model_source=self.model_source,
            provider=self.provider,
            locality=self.locality,
            head_before=head,
            tree_before=tree,
            head_after=head,
            tree_after=tree,
            worktree_clean=True,
            process_result=proc,
            candidate_markdown=report,
        )


class PanelTest(Repo):
    @classmethod
    def _fixture_sql(cls, query: str, *args) -> None:
        with closing(sqlite3.connect(cls.fixture_db)) as conn, conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(query, args)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fixture_tmp = tempfile.TemporaryDirectory(prefix="I13 fixture ")
        cls.addClassCleanup(fixture_tmp.cleanup)
        cls.fixture_root = Path(fixture_tmp.name).resolve()
        cls.fixture_db = cls.fixture_root / "coordination" / "state.db"
        shutil.copytree(cls.seed, cls.fixture_root, dirs_exist_ok=True)

        codex_closed_body = (
            "## Summary\n"
            "Model Display: gpt-test (unverified / dogrulanmadi)\n"
            "Reviewed commit carefully; unit tests not executed.\n\n"
            "## Findings\n"
            "- [LOW] docs/readme.md:4 - Minor wording issue.\n"
            "- [HIGH] `src/kommunai/core.py:42` - Missing `rowcount` **guard**.\n"
            "- [MEDIUM] sample file.txt:1 - Needs newline normalization.\n"
            "```markdown\n"
            "- [HIGH] fake/fenced.py:99 - Fenced example must not be parsed.\n"
            "```\n"
        )
        claude_closed_body = (
            "## Summary\n"
            "All checks look solid.\n\n"
            "## Findings\n"
            "None.\n"
        )
        claude_blind_body = (
            "## Summary\n"
            "BLIND_SECRET_SUMMARY_999\n\n"
            "## Findings\n"
            "- [HIGH] secret.py:7 - BLIND_SECRET_FINDING_SHOULD_NOT_LEAK\n"
        )

        drivers = {
            "claude": _CustomReportDriver(
                "claude",
                model_source="reported",
                reports_by_task={
                    "T-CLOSED-ROUND": ("NO_FINDINGS", claude_closed_body),
                    "T-REVIEWING": ("FINDINGS", claude_blind_body),
                    "T-AWAIT": ("NO_FINDINGS", claude_closed_body),
                },
            ),
            "codex": _CustomReportDriver(
                "codex",
                model_source="requested",
                reports_by_task={
                    "T-CLOSED-ROUND": ("FINDINGS", codex_closed_body),
                    "T-AWAIT": ("NO_FINDINGS", claude_closed_body),
                },
            ),
            "gemini": FakeDriver("gemini"),
            "agy": FakeDriver("agy"),
            "dsh": FakeDriver("dsh"),
        }
        drivers["dsh"].write_block = "BREACHED"

        engine = KommunEngine(
            cls.fixture_root,
            drivers=drivers,
            confirm_fn=lambda _: True,
        )

        def must_ok(result, label: str) -> None:
            if not result.ok:
                raise AssertionError(f"Fixture setup step failed ({label}): {result}")

        must_ok(
            engine.init_project(allow_agents=["claude", "codex", "gemini", "dsh"]),
            "init_project",
        )
        for aid in ("claude", "codex", "gemini", "dsh"):
            _, model_name = MODELS[aid]
            must_ok(
                engine.agents_configure(aid, model_name, "cloud", "test setup"),
                f"agents_configure:{aid}",
            )

        must_ok(
            engine.agents_bind("codex", "SECRET_SESSION_XYZ_999"),
            "agents_bind:codex",
        )
        must_ok(engine.check_agents(agent_id="claude"), "check:claude")
        must_ok(engine.check_agents(agent_id="codex"), "check:codex")
        must_ok(engine.check_agents(agent_id="gemini"), "check:gemini")
        dsh_check = engine.check_agents(agent_id="dsh")
        if dsh_check.exit_code != 6:
            raise AssertionError(f"Expected dsh check exit code 6, got {dsh_check}")

        # 1. Task with closed REVIEWED round, late report, and rejected submission.
        must_ok(
            engine.new_task(
                "T-CLOSED-ROUND",
                "Closed round with findings",
                "sample file.txt",
                "gemini",
                ["claude", "codex"],
            ),
            "new_task:T-CLOSED-ROUND",
        )
        must_ok(
            engine.pass_turn(
                "T-CLOSED-ROUND", "gemini", "review", 1, cls.sha, "Ready for review"
            ),
            "pass_turn:T-CLOSED-ROUND",
        )
        must_ok(engine.run_review("T-CLOSED-ROUND"), "run_review:T-CLOSED-ROUND")

        late_md = (
            "---\n"
            "task_id: T-CLOSED-ROUND\n"
            "round: 1\n"
            "agent: dsh\n"
            "model: deepseek-test\n"
            "model_source: requested\n"
            "provider: ollama\n"
            "locality: cloud\n"
            f"commit: {cls.sha}\n"
            f"tree: {cls.tree}\n"
            "duration_ms: 900\n"
            "exit_code: 0\n"
            "termination_reason: COMPLETED\n"
            "verdict: FINDINGS\n"
            "---\n\n"
            "## Summary\nLate optional note.\n\n"
            "## Findings\n- [LOW] late.py:3 - Late suggestion.\n"
        )
        cls._fixture_sql(
            "INSERT INTO review_submissions ("
            "task_id, round_num, agent_id, attempt_num, claim_token, "
            "commit_sha, tree_sha, real_model, model_source, provider, locality, "
            "duration_ms, exit_code, termination_reason, worktree_clean, "
            "verdict, disposition, rejection_reason, report_markdown, raw_stderr, received_at"
            ") VALUES (?, 1, 'dsh', 1, 'SECRET_SUB_CLAIM_888', ?, ?, 'deepseek-test', "
            "'requested', 'ollama', 'cloud', 900, 0, 'COMPLETED', 1, 'FINDINGS', "
            "'LATE_IGNORED', 'ROUND_ALREADY_CLOSED', ?, ?, '2026-12-28T10:00:00Z')",
            "T-CLOSED-ROUND",
            cls.sha,
            cls.tree,
            late_md,
            "stderr with C:\\Users\\secret_user\\late_trace.py",
        )
        cls._fixture_sql(
            "INSERT INTO review_submissions ("
            "task_id, round_num, agent_id, attempt_num, claim_token, "
            "commit_sha, tree_sha, real_model, model_source, provider, locality, "
            "duration_ms, exit_code, termination_reason, worktree_clean, "
            "verdict, disposition, rejection_reason, report_markdown, raw_stderr, received_at"
            ") VALUES (?, 1, 'codex', 1, 'SECRET_REJ_CLAIM_666', ?, ?, 'gpt-test', "
            "'requested', 'openai', 'cloud', 300, 1, 'NON_ZERO_EXIT', 1, NULL, "
            "'REJECTED', 'NON_ZERO_EXIT', '', ?, '2026-12-28T09:55:00Z')",
            "T-CLOSED-ROUND",
            cls.sha,
            cls.tree,
            "Traceback in C:\\Users\\secret_user\\boom.py",
        )

        # 2. Task with active REVIEWING round: one reviewer submitted, one still running.
        must_ok(
            engine.new_task(
                "T-REVIEWING",
                "Active blind review",
                "sample file.txt",
                "gemini",
                ["claude", "codex"],
            ),
            "new_task:T-REVIEWING",
        )
        must_ok(
            engine.pass_turn(
                "T-REVIEWING", "gemini", "review", 1, cls.sha, "Blind check"
            ),
            "pass_turn:T-REVIEWING",
        )
        must_ok(
            engine.run_review("T-REVIEWING", agent_id="claude"),
            "run_review:T-REVIEWING",
        )
        cls._fixture_sql(
            "UPDATE review_assignments "
            "SET state = 'RUNNING', attempt_count = 1, "
            "started_at = '2026-12-28T10:00:00Z', "
            "claim_token = 'SECRET_CLAIM_TOKEN_777', "
            "runner_pid = 987654321, active_pid = 876543219 "
            "WHERE task_id = 'T-REVIEWING' AND round_num = 1 AND agent_id = 'codex'"
        )

        # 3. Task awaiting user decision.
        must_ok(
            engine.new_task(
                "T-AWAIT",
                "Awaiting user approval",
                "sample file.txt",
                "gemini",
                ["claude", "codex"],
            ),
            "new_task:T-AWAIT",
        )
        must_ok(
            engine.pass_turn("T-AWAIT", "gemini", "review", 1, cls.sha, "Check"),
            "pass_turn:T-AWAIT",
        )
        must_ok(engine.run_review("T-AWAIT"), "run_review:T-AWAIT")
        must_ok(
            engine.pass_turn("T-AWAIT", "gemini", "user", 1, cls.sha, "Ready", brief={"done": "Bitti", "look_at": "Ekrana bak", "not_tested": "Telefon"}),
            "pass_turn_user:T-AWAIT",
        )

        # 4. Task with INCOMPLETE round.
        crash_driver = FakeDriver("codex", "crash", "crash")
        inc_engine = KommunEngine(
            cls.fixture_root,
            drivers={**drivers, "codex": crash_driver},
            confirm_fn=lambda _: True,
        )
        must_ok(
            inc_engine.new_task(
                "T-INCOMPLETE",
                "Incomplete round task",
                "sample file.txt",
                "gemini",
                ["codex"],
            ),
            "new_task:T-INCOMPLETE",
        )
        must_ok(
            inc_engine.pass_turn(
                "T-INCOMPLETE", "gemini", "review", 1, cls.sha, "Needs review"
            ),
            "pass_turn:T-INCOMPLETE",
        )
        inc_res = inc_engine.run_review("T-INCOMPLETE")
        if inc_res.exit_code != 8:
            raise AssertionError(f"Expected incomplete review exit code 8, got {inc_res}")

        # 5. Closed task.
        must_ok(
            engine.new_task("T-DONE", "Already closed task", "sample file.txt", "gemini", ["claude"]),
            "new_task:T-DONE",
        )
        must_ok(engine.close_task("T-DONE", "Finished"), "close_task:T-DONE")

        # Flush WAL so copied databases are clean standalone snapshots.
        with closing(sqlite3.connect(cls.fixture_db)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="I13 panel ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.coord = self.root / "coordination"
        self.db = self.coord / "state.db"
        shutil.copytree(self.fixture_root, self.root, dirs_exist_ok=True)

        # Start real HTTP server on 127.0.0.1 ephemeral port.
        self.server = panel.create_server(self.root, port=0)
        self.port = self.server.server_port
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.server_thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(timeout=5)

    def _request(
        self,
        method: str,
        path: str,
        *,
        host: str | None = "__DEFAULT__",
        body: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host=True)
            if host == "__DEFAULT__":
                conn.putheader("Host", f"127.0.0.1:{self.port}")
            elif host is not None:
                conn.putheader("Host", host)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            resp = conn.getresponse()
            raw = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, raw
        finally:
            conn.close()

    def test_allowed_hosts_and_security_headers(self):
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            status, headers, raw = self._request("GET", "/", host=host)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("content-type"), "text/html; charset=utf-8")
            self.assertEqual(headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(headers.get("referrer-policy"), "no-referrer")
            self.assertEqual(headers.get("cache-control"), "no-store")

            csp = headers.get("content-security-policy", "")
            self.assertIn("default-src 'none'", csp)
            self.assertIn("connect-src 'self'", csp)
            match = re.search(r"script-src 'nonce-([^']+)'", csp)
            self.assertIsNotNone(match)
            nonce = match.group(1)
            self.assertIn(f"style-src 'nonce-{nonce}'", csp)

            html_text = raw.decode("utf-8")
            self.assertIn(f'<style nonce="{nonce}">', html_text)
            self.assertIn(f'<script nonce="{nonce}">', html_text)
            self.assertNotIn(panel.NONCE_PLACEHOLDER, html_text)

            api_status, api_headers, api_raw = self._request(
                "GET", "/api/state", host=host
            )
            self.assertEqual(api_status, 200)
            self.assertEqual(
                api_headers.get("content-type"), "application/json; charset=utf-8"
            )
            self.assertEqual(api_headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(api_headers.get("referrer-policy"), "no-referrer")
            self.assertEqual(api_headers.get("cache-control"), "no-store")
            self.assertIn(
                "default-src 'none'", api_headers.get("content-security-policy", "")
            )
            self.assertIsInstance(json.loads(api_raw.decode("utf-8")), dict)

        # Verify nonce rotates on every request.
        _, h1, _ = self._request("GET", "/")
        _, h2, _ = self._request("GET", "/")
        self.assertNotEqual(
            h1.get("content-security-policy"), h2.get("content-security-policy")
        )

    def test_foreign_host_returns_403(self):
        bad_hosts = [
            f"evil.example:{self.port}",
            f"evil.localhost:{self.port}",
            "127.0.0.1:9999",
            "127.0.0.1",
            "localhost",
            None,
        ]
        for bad_host in bad_hosts:
            for path in ("/", "/api/state"):
                status, _, _ = self._request("GET", path, host=bad_host)
                self.assertEqual(
                    status, 403, f"Expected 403 for Host={bad_host!r} on {path}"
                )
        head_status, _, head_body = self._request(
            "HEAD", "/api/state", host=f"evil.example:{self.port}"
        )
        self.assertEqual(head_status, 403)
        self.assertEqual(head_body, b"")

    def test_non_get_methods_return_405(self):
        for method in ("HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "PROPFIND"):
            body = b'{"action":"mutate"}' if method in ("POST", "PUT", "PATCH") else None
            for path in ("/", "/api/state"):
                status, headers, raw = self._request(method, path, body=body)
                self.assertEqual(
                    status, 405, f"Expected 405 for {method} {path}"
                )
                self.assertEqual(headers.get("allow"), "GET")
                if method == "HEAD":
                    self.assertEqual(raw, b"")

    def test_unknown_paths_return_404(self):
        unknown_paths = (
            "/panel.html",
            "/index.html",
            "/api/state/",
            "/coordination/state.db",
            "/../state.db",
            "/favicon.ico",
            "//evil.example/api/state",
        )
        for path in unknown_paths:
            status, _, _ = self._request("GET", path)
            self.assertEqual(status, 404, f"Expected 404 for {path}")

    def test_blind_review_hides_reviewing_round_and_shows_closed_round(self):
        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")
        data = json.loads(text)

        # Blind review: REVIEWING round text and findings must NEVER appear.
        self.assertNotIn("BLIND_SECRET_FINDING_SHOULD_NOT_LEAK", text)
        self.assertNotIn("BLIND_SECRET_SUMMARY_999", text)

        tasks_by_id = {task["task_id"]: task for task in data["tasks"]}

        reviewing_task = tasks_by_id["T-REVIEWING"]
        reviewing_round = reviewing_task["rounds"][0]
        self.assertEqual(reviewing_round["state"], "REVIEWING")
        self.assertTrue(reviewing_round["reports_hidden"])
        self.assertEqual(reviewing_round["reports"], [])
        self.assertEqual(reviewing_round["late_reports"], [])
        self.assertEqual(reviewing_round["rejected_reports"], [])
        asg_states = {
            a["agent_id"]: a["state"] for a in reviewing_round["assignments"]
        }
        self.assertEqual(asg_states["claude"], "DONE")
        self.assertEqual(asg_states["codex"], "RUNNING")
        self.assertIsNone(reviewing_round["mandatory_accepted"])
        self.assertIsNone(reviewing_round["optional_accepted"])
        self.assertIsNone(reviewing_task["mandatory_accepted"])
        self.assertIsNone(reviewing_task["optional_accepted"])
        for asg in reviewing_round["assignments"]:
            self.assertIsNone(asg["attempt_count"])
            self.assertIsNone(asg["last_error"])

        # Closed round: accepted reports visible, findings sorted HIGH -> MEDIUM -> LOW,
        # fenced fake finding ignored, unverified model flagged, late & rejected separate.
        closed_task = tasks_by_id["T-CLOSED-ROUND"]
        closed_round = closed_task["rounds"][0]
        self.assertEqual(closed_round["state"], "REVIEWED")
        self.assertFalse(closed_round["reports_hidden"])

        reports_by_agent = {r["agent_id"]: r for r in closed_round["reports"]}
        self.assertEqual(set(reports_by_agent.keys()), {"claude", "codex"})

        claude_rep = reports_by_agent["claude"]
        self.assertFalse(claude_rep["model_unverified"])
        self.assertEqual(claude_rep["verdict"], "NO_FINDINGS")
        self.assertEqual(claude_rep["findings"], [])

        codex_rep = reports_by_agent["codex"]
        self.assertTrue(codex_rep["model_unverified"])
        self.assertEqual(codex_rep["verdict"], "FINDINGS")
        self.assertEqual(
            [f["severity"] for f in codex_rep["findings"]],
            ["HIGH", "MEDIUM", "LOW"],
        )
        self.assertEqual(
            [f["location"] for f in codex_rep["findings"]],
            ["src/kommunai/core.py:42", "sample file.txt:1", "docs/readme.md:4"],
        )
        self.assertNotIn(
            "fake/fenced.py:99",
            [f["location"] for f in codex_rep["findings"]],
        )

        self.assertEqual(len(closed_round["late_reports"]), 1)
        self.assertEqual(closed_round["late_reports"][0]["agent_id"], "dsh")
        self.assertEqual(
            closed_round["late_reports"][0]["rejection_reason"],
            "ROUND_ALREADY_CLOSED",
        )

        self.assertEqual(len(closed_round["rejected_reports"]), 1)
        self.assertEqual(closed_round["rejected_reports"][0]["agent_id"], "codex")
        self.assertEqual(
            closed_round["rejected_reports"][0]["rejection_reason"],
            "NON_ZERO_EXIT",
        )

        # Pending decisions include AWAITING_USER, INCOMPLETE round, and BREACHED agent.
        kinds = {item["kind"] for item in data["pending_decisions"]}
        self.assertIn("awaiting_user", kinds)
        self.assertIn("incomplete_round", kinds)
        self.assertIn("breached_agent", kinds)

    def test_secret_and_internal_fields_not_returned(self):
        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")

        forbidden_values = (
            "SECRET_SESSION_XYZ_999",
            "SECRET_CLAIM_TOKEN_777",
            "SECRET_SUB_CLAIM_888",
            "SECRET_REJ_CLAIM_666",
            "987654321",
            "876543219",
            str(self.root),
            str(self.root.parent),
            str(self.fixture_root),
            str(self.db),
            "secret_user",
            '"session_id"',
            '"claim_token"',
            '"runner_pid"',
            '"active_pid"',
            '"claiming_pid"',
            '"raw_stderr"',
        )
        for forbidden in forbidden_values:
            self.assertNotIn(
                forbidden,
                text,
                f"Forbidden internal/secret value leaked in /api/state: {forbidden!r}",
            )

    def test_database_files_unchanged_after_requests(self):
        wal_sidecars = {"state.db-wal", "state.db-shm"}
        db_bytes_before = self.db.read_bytes()
        db_stat_before = self.db.stat()
        coord_entries_before = sorted(
            p.name for p in self.coord.iterdir() if p.name not in wal_sidecars
        )

        for method, path, body in (
            ("GET", "/", None),
            ("GET", "/api/state", None),
            ("HEAD", "/api/state", None),
            ("POST", "/api/state", b'{"write":"attempt"}'),
            ("GET", "/unknown", None),
        ):
            self._request(method, path, body=body)

        self.assertEqual(self.db.read_bytes(), db_bytes_before)
        db_stat_after = self.db.stat()
        self.assertEqual(db_stat_after.st_size, db_stat_before.st_size)
        self.assertEqual(db_stat_after.st_mtime_ns, db_stat_before.st_mtime_ns)
        self.assertEqual(
            sorted(p.name for p in self.coord.iterdir() if p.name not in wal_sidecars),
            coord_entries_before,
        )
        wal_path = self.coord / "state.db-wal"
        if wal_path.exists():
            self.assertEqual(wal_path.stat().st_size, 0)

    def test_project_name_returned_without_path(self):
        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")
        data = json.loads(text)

        project_name = data["project"]["name"]
        self.assertEqual(project_name, self.root.name)
        self.assertTrue(project_name)
        self.assertNotIn("/", project_name)
        self.assertNotIn("\\", project_name)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn(str(self.root.parent), text)
        self.assertNotIn(str(self.db), text)

    def test_running_reviewer_exposes_started_at(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "UPDATE rounds SET opened_at = '2026-12-28T09:00:00Z' "
                "WHERE task_id = 'T-REVIEWING' AND round_num = 1"
            )
            conn.execute(
                "UPDATE notifications SET created_at = '2026-12-28T09:50:00Z' "
                "WHERE task_id = 'T-REVIEWING' AND round_num = 1 "
                "AND event_type = 'REVIEW_REQUESTED'"
            )
            conn.execute(
                "UPDATE review_assignments "
                "SET started_at = '2026-12-28T09:55:00Z', "
                "finished_at = '2026-12-28T09:58:00Z' "
                "WHERE task_id = 'T-REVIEWING' AND round_num = 1 AND agent_id = 'claude'"
            )

        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))

        tasks_by_id = {task["task_id"]: task for task in data["tasks"]}
        reviewing = tasks_by_id["T-REVIEWING"]
        current_by_agent = {r["agent_id"]: r for r in reviewing["current_reviewers"]}
        self.assertEqual(current_by_agent["codex"]["state"], "RUNNING")
        self.assertEqual(
            current_by_agent["codex"]["started_at"], "2026-12-28T09:50:00Z"
        )
        self.assertEqual(
            current_by_agent["claude"]["started_at"], "2026-12-28T09:50:00Z"
        )
        asg_by_agent = {
            a["agent_id"]: a for a in reviewing["rounds"][0]["assignments"]
        }
        self.assertEqual(asg_by_agent["codex"]["started_at"], "2026-12-28T09:50:00Z")
        self.assertEqual(asg_by_agent["claude"]["started_at"], "2026-12-28T09:50:00Z")
        self.assertIsNone(asg_by_agent["codex"]["finished_at"])
        self.assertIsNone(asg_by_agent["claude"]["finished_at"])

        # Retry updates review_assignments.started_at, but API must keep round start time.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "UPDATE review_assignments "
                "SET attempt_count = 2, started_at = '2026-12-28T10:12:00Z' "
                "WHERE task_id = 'T-REVIEWING' AND round_num = 1 AND agent_id = 'codex'"
            )

        status2, _, raw2 = self._request("GET", "/api/state")
        self.assertEqual(status2, 200)
        data2 = json.loads(raw2.decode("utf-8"))
        reviewing2 = next(t for t in data2["tasks"] if t["task_id"] == "T-REVIEWING")
        current2 = {r["agent_id"]: r for r in reviewing2["current_reviewers"]}
        asg2 = {a["agent_id"]: a for a in reviewing2["rounds"][0]["assignments"]}
        self.assertEqual(current2["codex"]["started_at"], "2026-12-28T09:50:00Z")
        self.assertEqual(current2["claude"]["started_at"], "2026-12-28T09:50:00Z")
        self.assertEqual(asg2["codex"]["started_at"], "2026-12-28T09:50:00Z")
        self.assertEqual(asg2["claude"]["started_at"], "2026-12-28T09:50:00Z")

        # Without a REVIEW_REQUESTED notification row, fall back to rounds.opened_at.
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "DELETE FROM notifications "
                "WHERE task_id = 'T-REVIEWING' AND round_num = 1 "
                "AND event_type = 'REVIEW_REQUESTED'"
            )

        status3, _, raw3 = self._request("GET", "/api/state")
        self.assertEqual(status3, 200)
        data3 = json.loads(raw3.decode("utf-8"))
        reviewing3 = next(t for t in data3["tasks"] if t["task_id"] == "T-REVIEWING")
        asg3 = {a["agent_id"]: a for a in reviewing3["rounds"][0]["assignments"]}
        self.assertEqual(asg3["codex"]["started_at"], "2026-12-28T09:00:00Z")
        self.assertEqual(asg3["claude"]["started_at"], "2026-12-28T09:00:00Z")

    def test_html_has_no_innerhtml(self):
        template_text = panel.HTML_TEMPLATE_PATH.read_text(encoding="utf-8")
        _, _, fetched_raw = self._request("GET", "/")
        fetched_text = fetched_raw.decode("utf-8")

        for html_text in (template_text, fetched_text):
            lowered = html_text.lower()
            self.assertNotIn("innerhtml", lowered)
            self.assertNotIn("outerhtml", lowered)
            self.assertNotIn("insertadjacenthtml", lowered)
            self.assertNotIn("document.write", lowered)
            self.assertIn("textContent", html_text)
            self.assertIn("appendFormattedText", html_text)
            self.assertIn("detailsOpenMap", html_text)
            self.assertIn(
                "summaryLines.length > 6 || summaryText.length > 400", html_text
            )
            self.assertIn("\u00d6zet (uzun)", html_text)
            self.assertIn("Summary (long)", html_text)
            self.assertIn("formatElapsed", html_text)
            self.assertIn("header-project", html_text)
            self.assertIn("sectionKeys", html_text)
            self.assertIn("hasActiveTextSelection", html_text)
            self.assertIn("updateRunningElapsed", html_text)
            self.assertIn("db_unavailable", html_text)
            self.assertIn("render_error", html_text)
            self.assertIn("asg_reviewing_DONE", html_text)
            self.assertIn("findings-lead-note", html_text)
            # Findings appear before summary inside renderReportColumn.
            col_start = html_text.index("function renderReportColumn")
            col_end = html_text.index("function renderRejectedReport", col_start)
            col_src = html_text[col_start:col_end]
            self.assertLess(
                col_src.index("findings_heading"),
                col_src.index("summary_heading"),
            )

    def test_multiline_findings_and_leading_notes(self):
        md = (
            "---\n"
            "task_id: T1\n"
            "round: 1\n"
            "agent: claude\n"
            "---\n\n"
            "## Summary\nShort summary.\n\n"
            "## Findings\n"
            "Leading note before any finding.\n\n"
            "- [LOW] docs/a.md:2 - First low finding.\n"
            "  Continuation line one.\n"
            "  Continuation line two.\n\n"
            "- [HIGH] src/app.py:10 - First high finding.\n"
            "  Detail paragraph.\n"
            "  ```markdown\n"
            "  - [HIGH] fake/inside_fence.py:1 - Must not become a finding.\n"
            "  ```\n"
        )
        parsed = panel.parse_report_content(md)
        self.assertEqual(parsed["findings_notes"], "Leading note before any finding.")
        self.assertEqual([f["severity"] for f in parsed["findings"]], ["HIGH", "LOW"])
        self.assertEqual(
            [f["location"] for f in parsed["findings"]],
            ["src/app.py:10", "docs/a.md:2"],
        )
        high_desc = parsed["findings"][0]["description"]
        self.assertIn("First high finding.", high_desc)
        self.assertIn("Detail paragraph.", high_desc)
        self.assertIn("fake/inside_fence.py:1", high_desc)
        low_desc = parsed["findings"][1]["description"]
        self.assertIn("First low finding.", low_desc)
        self.assertIn("Continuation line one.", low_desc)
        self.assertIn("Continuation line two.", low_desc)

    def test_two_location_finding_stays_unsplit(self):
        cases = (
            "`a.py:3`, `b.py:4` - Both files need the same guard.",
            "a.py:3, b.py:4 - Both files need the same guard.",
            "`a.py:3` and `b.py:4` - Both files need the same guard.",
        )
        for line in cases:
            loc, desc = panel._split_finding_location(line)
            self.assertIsNone(loc, f"Expected unsplit location for {line!r}")
            self.assertEqual(desc, line)

        single_loc, single_desc = panel._split_finding_location(
            "`src/a.py:12` - Single location still splits."
        )
        self.assertEqual(single_loc, "src/a.py:12")
        self.assertEqual(single_desc, "Single location still splits.")

    def test_windows_user_profile_paths_masked_in_api(self):
        fake_home = Path("C:\\Users\\Some User")
        md_with_paths = (
            "---\n"
            "task_id: T-CLOSED-ROUND\n"
            "round: 1\n"
            "agent: claude\n"
            "---\n\n"
            "## Summary\n"
            "Checked C:\\Users\\Some User\\repo\\a.py and c:/users/some user/repo/b.py.\n"
            "Root C:\\Users\\Some User failed in src/main.py.\n\n"
            "## Findings\n"
            "Note in \"D:\\USERS\\John Smith\", `C:\\Users\\Jane Doe\\repo\\b.py`, "
            "C:\\Users\\singleuser., and C:\\Users\\Some User\n\n"
            "- [HIGH] C:\\Users\\Some User\\repo\\a.py:10 - Failed reading 'C:/Users/Jane Doe/cfg.ini' "
            "after C:\\Users\\otheruser failed in src/main.py.\n"
            "  Extra trace in C:\\Users\\Some User/mixed/trace.log.\n"
        )
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "UPDATE rounds SET writer_summary = ? "
                "WHERE task_id = 'T-CLOSED-ROUND' AND round_num = 1",
                (
                    "Built in C:\\Users\\Some User\\worktree; "
                    "profile root C:\\Users\\Some User",
                ),
            )
            conn.execute(
                "UPDATE review_submissions SET report_markdown = ? "
                "WHERE task_id = 'T-CLOSED-ROUND' AND round_num = 1 "
                "AND agent_id = 'claude' AND disposition = 'ACCEPTED'",
                (md_with_paths,),
            )

        with mock.patch.object(panel.Path, "home", return_value=fake_home):
            status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8")
        for leaked in (
            "Some User",
            "some user",
            "Jane Doe",
            "John Smith",
            "singleuser",
            "otheruser",
        ):
            self.assertNotIn(leaked, text)

        data = json.loads(text)
        closed_round = next(
            t["rounds"][0] for t in data["tasks"] if t["task_id"] == "T-CLOSED-ROUND"
        )
        self.assertEqual(
            closed_round["writer_summary"],
            "Built in <home>\\worktree; profile root <home>",
        )
        claude_rep = next(
            r for r in closed_round["reports"] if r["agent_id"] == "claude"
        )
        self.assertEqual(
            claude_rep["summary"],
            "Checked <home>\\repo\\a.py and <home>/repo/b.py.\n"
            "Root <home> failed in src/main.py.",
        )
        self.assertEqual(
            claude_rep["findings_notes"],
            'Note in "<home>", `<home>\\repo\\b.py`, <home>., and <home>',
        )
        self.assertEqual(claude_rep["findings"][0]["location"], "<home>\\repo\\a.py:10")
        self.assertEqual(
            claude_rep["findings"][0]["description"],
            "Failed reading '<home>/cfg.ini' after <home> failed in src/main.py.\n"
            "Extra trace in <home>/mixed/trace.log.",
        )

    def test_reviewing_round_hides_attempt_count_and_terminal_outcomes(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "INSERT INTO review_assignments ("
                "task_id, round_num, agent_id, is_mandatory, commit_sha, "
                "state, attempt_count, last_error"
                ") VALUES "
                "('T-REVIEWING', 1, 'dsh', 0, ?, 'FAILED', 2, 'TIMEOUT'),"
                "('T-REVIEWING', 1, 'agy', 0, ?, 'SKIPPED', 0, 'PERMISSION_OR_CONFIG_DENIED')",
                (self.sha, self.sha),
            )

        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        tasks_by_id = {t["task_id"]: t for t in data["tasks"]}

        rev_task = tasks_by_id["T-REVIEWING"]
        rev_round = rev_task["rounds"][0]
        asg_by_agent = {a["agent_id"]: a for a in rev_round["assignments"]}
        self.assertEqual(asg_by_agent["claude"]["state"], "DONE")
        self.assertEqual(asg_by_agent["dsh"]["state"], "DONE")
        self.assertEqual(asg_by_agent["agy"]["state"], "DONE")
        self.assertEqual(asg_by_agent["codex"]["state"], "RUNNING")
        for asg in rev_round["assignments"]:
            self.assertIsNone(asg["attempt_count"])
            self.assertIsNone(asg["last_error"])

        cur_by_agent = {r["agent_id"]: r for r in rev_task["current_reviewers"]}
        self.assertEqual(cur_by_agent["claude"]["state"], "DONE")
        self.assertEqual(cur_by_agent["dsh"]["state"], "DONE")
        self.assertEqual(cur_by_agent["agy"]["state"], "DONE")
        self.assertIsNone(rev_round["mandatory_accepted"])
        self.assertIsNone(rev_round["optional_accepted"])
        self.assertIsNone(rev_task["mandatory_accepted"])
        self.assertIsNone(rev_task["optional_accepted"])

        # Closed rounds still show real states, attempt counts, and accepted totals.
        inc_round = tasks_by_id["T-INCOMPLETE"]["rounds"][0]
        self.assertEqual(inc_round["assignments"][0]["state"], "FAILED")
        self.assertEqual(inc_round["assignments"][0]["attempt_count"], 2)
        self.assertEqual(inc_round["mandatory_accepted"], 0)

    def test_api_state_returns_503_when_db_unreadable(self):
        self.db.unlink()
        status, _, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 503)
        payload = json.loads(raw.decode("utf-8"))
        self.assertIn("error", payload)

    def test_missing_state_db_errors_and_creates_nothing(self):
        with tempfile.TemporaryDirectory(prefix="I13 empty ") as tmp_dir:
            empty_root = Path(tmp_dir)
            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                rc = panel.main(["--root", str(empty_root), "--no-browser"])
            self.assertEqual(rc, panel.EXIT_NOT_INITIALIZED)
            self.assertIn("git init", stderr_buf.getvalue())
            self.assertEqual(list(empty_root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
