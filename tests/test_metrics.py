import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from kommunai import db, metrics


class MetricsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.database = root / "state #1.db"
        self.key = root / "answers.json"
        self.key.write_text(json.dumps({"bugs": [
            dict(id=name, task=task, file="lib/a.py", line_start=start, line_end=start + 2)
            for name, task, start in [("A", 2, 10), ("B", 2, 40), ("C", 1, 10)]
        ]}), encoding="utf-8")
        self.conn = sqlite3.connect(self.database, isolation_level=None)
        self.addCleanup(self.conn.close)
        db.ensure_schema(self.conn)
        for task in ("X", "Y"):
            self.conn.execute("""
                INSERT INTO tasks(task_id,title,writer_id,status,turn_role,created_at,updated_at)
                VALUES (?, 'demo','writer','CLOSED','NONE','t','t')
            """, (task,))
            self.conn.execute("""
                INSERT INTO rounds(task_id,round_num,state,opened_at) VALUES (?,1,?,'t')
            """, (task, "REVIEWED" if task == "X" else "INCOMPLETE"))
        self.assign("a", task="Y")

    def assign(self, agent, state="ACCEPTED", mandatory=1, turn=1, task="X"):
        self.conn.execute("""
            INSERT INTO review_assignments(task_id,round_num,agent_id,is_mandatory,commit_sha,state)
            VALUES (?,?,?,?,'abc',?)
        """, (task, turn, agent, mandatory, state))

    def submit(self, agent, body="", disposition="ACCEPTED", reason=None,
               attempt=1, turn=1, task="X", duration=25):
        verdict = "FINDINGS" if body else "NO_FINDINGS"
        if disposition == "REJECTED" or (reason and reason != "ROUND_ALREADY_CLOSED"):
            verdict = None
        markdown = ("---\nagent: demo\n---\n## Summary\n- [HIGH] lib/a.py:40\n"
                    "## Findings\n" + body)
        self.conn.execute("""
            INSERT INTO review_submissions(
                task_id,round_num,agent_id,attempt_num,commit_sha,tree_sha,real_model,
                model_source,provider,locality,duration_ms,exit_code,termination_reason,
                worktree_clean,verdict,disposition,rejection_reason,report_markdown,received_at)
            VALUES (?,?,?,?,'abc','def','m','reported','p','cloud',?,0,'COMPLETED',1,?,?,?,?,'t')
        """, (task, turn, agent, attempt, duration, verdict, disposition, reason, markdown))

    def result(self):
        return metrics.measure(self.database, self.key, {"X": 2, "Y": 1})["tasks"][0]

    def test_unmapped_open_task_before_key(self):
        self.conn.execute("UPDATE tasks SET status='OPEN' WHERE task_id='Y'")
        with patch.object(Path, "open") as opened:
            with self.assertRaisesRegex(ValueError, "Y.*CLOSED"):
                metrics.measure(self.database, self.key, {"X": 2})
            opened.assert_not_called()

    def test_round_before_key(self):
        for state in ("WRITING", "REVIEWING", None):
            if state:
                self.conn.execute("UPDATE rounds SET state=? WHERE task_id='X'", (state,))
            else:
                self.conn.execute("DELETE FROM rounds WHERE task_id='X'")
            with patch.object(Path, "open") as opened:
                with self.assertRaisesRegex(ValueError, "X.*round 1"):
                    self.result()
                opened.assert_not_called()

    def test_unmapped_key_task(self):
        self.assign("one")
        with self.assertRaisesRegex(ValueError, "Unmapped.*1"):
            metrics.measure(self.database, self.key, {"X": 2})

    def test_no_first_round_assignment(self):
        self.assign("one", turn=2)
        with self.assertRaisesRegex(ValueError, "X.*no round 1 assignments"):
            self.result()

    def test_locations(self):
        self.assign("one")
        self.submit("one", "- [LOW] ./lib/a.py:1-7\n- [HIGH] `lib/a.py:40`: text\n- [LOW] unknown")
        report = self.result()["agents"][0]["accepted"]
        self.assertEqual(report["found"], ["A", "B"])
        self.assertEqual(report["false_alarms"], 0)
        self.assertEqual(report["unlocated"], 1)

    def test_windows_paths(self):
        self.assign("one")
        self.submit("one", "- [LOW] lib\\a.py:10\n- [LOW] LIB/A.PY:40")
        self.assertEqual(self.result()["found"], ["A", "B"])

    def test_nearest_and_tie(self):
        bugs = [dict(id=i, file="a", line_start=n, line_end=n+2)
                for i, n in [("B", 14), ("A", 10)]]
        row = dict(attempt_num=1, duration_ms=1,
                   report_markdown="## Findings\n- [LOW] a:12\n- [LOW] a:13")
        report = metrics._score(row, bugs)
        self.assertTrue(report["findings"][1]["ambiguous"])
        self.assertEqual(report["found"], ["A"])
        self.assertEqual(report["uncertain"], ["B"])
        self.assertEqual(report["missed"], [])
        row["report_markdown"] += "\n- [LOW] a:14"
        report = metrics._score(row, bugs)
        self.assertEqual(report["found"], ["A", "B"])
        self.assertEqual(report["uncertain"], [])

    def test_closed_before_key(self):
        for status in ("OPEN", "AWAITING_USER", None):
            if status:
                self.conn.execute("UPDATE tasks SET status=? WHERE task_id='Y'", (status,))
            else:
                self.conn.execute("DELETE FROM tasks WHERE task_id='Y'")
            with patch.object(Path, "open") as opened:
                with self.assertRaisesRegex(ValueError, "Y.*CLOSED"):
                    metrics.measure(self.database, self.key, {"X": 2, "Y": 1})
                opened.assert_not_called()

    def test_boundaries_duplicates_and_sections(self):
        self.assign("one")
        self.submit("one", """- [HIGH] lib/a.py:7 - lower
- [LOW] `lib/a.py:15` - upper
- [LOW] lib/a.py:6 - outside
- [HIGH] lib/a.py:16 - outside
- [MEDIUM] other/a.py:10 - different
- [LOW] missing location
~~~
- [HIGH] lib/a.py:40
~~~
## Other
- [HIGH] lib/a.py:40""")
        self.assign("one", turn=2)
        self.submit("one", "- [HIGH] lib/a.py:40", turn=2)
        report = self.result()["agents"][0]["accepted"]
        self.assertEqual(report["found"], ["A"])
        self.assertEqual(report["missed"], ["B"])
        self.assertEqual(report["false_alarms"], 3)
        self.assertEqual(report["unlocated"], 1)
        self.assertEqual([f["matches"] for f in report["findings"]],
                         [["A"], ["A"], [], [], [], []])

    def test_missing_and_late(self):
        self.assign("a", "FAILED")
        self.submit("a", "- [LOW] lib/a.py:10", "REJECTED", "TIMEOUT")
        self.assign("b", "CLOSED_LATE", 0)
        self.submit("b", "- [LOW] lib/a.py:40", "LATE_IGNORED", "ROUND_ALREADY_CLOSED")
        self.assign("c", "CLOSED_LATE", 0)
        self.submit("c", "- [LOW] lib/a.py:10", "LATE_IGNORED", "ROUND_ALREADY_CLOSED:TIMEOUT")
        self.assign("d", "SKIPPED", 0)
        task = self.result()
        a, b, c, d = task["agents"]
        for item in (a, c, d):
            self.assertTrue(item["missing"])
            self.assertIsNone(item["accepted"])
            self.assertEqual(item["unassessed"], ["A", "B"])
        self.assertEqual(a["rejected"][0]["reason"], "TIMEOUT")
        self.assertFalse(b["mandatory"])
        self.assertFalse(b["missing"])
        self.assertTrue(b["late_only"])
        self.assertIsNone(b["accepted"])
        self.assertEqual(b["unassessed"], [])
        self.assertEqual(b["late"][0]["missed"], ["A"])
        self.assertIn("    late only", metrics._render({"rule": "", "tasks": [task]}))
        self.assertEqual(b["late"][0]["found"], ["B"])
        self.assertEqual(c["late"], [])
        self.assertEqual(d["rejected"], [])
        self.assertEqual(task["found"], [])
        self.assertEqual(task["found_including_late"], ["B"])

    def test_retry_no_findings_and_union(self):
        for agent in "abc":
            self.assign(agent)
        self.submit("a", disposition="REJECTED", reason="EMPTY_OUTPUT")
        self.submit("a", attempt=2, duration=0)
        self.submit("b", "- [LOW] lib/a.py:10")
        self.submit("c", "- [HIGH] lib/a.py:10\n- [LOW] lib/a.py:39")
        task = self.result()
        a = task["agents"][0]
        self.assertFalse(a["missing"])
        self.assertEqual(a["accepted"]["duration_ms"], 0)
        self.assertEqual(a["accepted"]["missed"], ["A", "B"])
        self.assertEqual(a["rejected"][0]["reason"], "EMPTY_OUTPUT")
        self.assertEqual(task["found"], ["A", "B"])

    def test_cli_stable_read_only(self):
        self.submit("a", "- [LOW] lib/a.py:10", task="Y")
        self.assign("b", "SKIPPED")
        before = self.database.read_bytes()
        args = ["--db", str(self.database), "--key", str(self.key), "--task", "Y=1",
                "--task", "X=2"]
        for extra in ([], ["--json"]):
            outputs = []
            for _ in range(2):
                with redirect_stdout(io.StringIO()) as stream:
                    metrics.main(args + extra)
                outputs.append(stream.getvalue())
            self.assertEqual(*outputs)
            self.assertNotIn(str(self.database.parent), outputs[0])
            if extra:
                x, y = json.loads(outputs[0])["tasks"]
                self.assertEqual(x["found"], [])
                self.assertEqual(y["found"], ["C"])
            else:
                self.assertIn("duration_ms=unknown", outputs[0])
                self.assertIn("lib/a.py:10 -> C", outputs[0])
        self.assertEqual(self.database.read_bytes(), before)
