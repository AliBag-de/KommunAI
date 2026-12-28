"""Driver tests with recorded event shapes and a local stand-in CLI.

No agent is called. The live write probe is ``kommunai check``.
"""

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from kommunai.drivers import (
    AgyDriver,
    ClaudeDriver,
    CodexDriver,
    DshDriver,
    GeminiDriver,
    get_default_drivers,
)
from kommunai.drivers import base
from kommunai.drivers.base import (
    FILE_PROBE,
    SHELL_PROBE,
    AgentAnswer,
    CliDriver,
    DriverError,
    Launch,
    describe_head,
    resolve_command,
    split_declarations,
)
from kommunai.reports import validate_review_report
from kommunai.types import ExpectedReviewMeta, ReviewRequest

SHELL = f"echo probe > {SHELL_PROBE}"
REPORT = "REVIEWED_COMMIT: {head}\nVERDICT: NO_FINDINGS\n\n## Summary\nRead only.\n\n## Findings\nNone.\n"

# The child receives a script through stdin, so each test decides what it does.
CHILD = "import sys; exec(compile(sys.stdin.read(), 'child', 'exec'))"


def lines(*events):
    return "\n".join(json.dumps(event) for event in events)


def git(repo, *args):
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip()


class ScriptDriver(CliDriver):
    """Runs the prompt as Python. A line ``REFUSED <text>`` is a refused action."""

    agent_id = "claude"
    provider = "anthropic"

    def __init__(self, script=None):
        self.script = script

    def build_launch(self, prompts, model, scratch_dir, timeout_sec):
        return Launch([sys.executable, "-B", "-c", CHILD], self.script or prompts[0])

    def parse_output(self, stdout, configured_model):
        rows = stdout.splitlines()
        return AgentAnswer(
            "\n".join(row for row in rows if not row.startswith("REFUSED ")), None,
            tuple(row for row in rows if row.startswith("REFUSED ")))


class RepoCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="kommunai drivers ", ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "core.autocrlf", "false")
        (self.repo / "a.txt").write_text("first\n", newline="\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.tree = git(self.repo, "rev-parse", "HEAD^{tree}")


class ReviewTests(RepoCase):
    def review(self, script, driver=None, **changes):
        fields = dict(
            task_id="T1", round_num=2, attempt_num=1, agent_id="claude",
            configured_model="test-model", commit_sha=self.head, tree_sha=self.tree,
            worktree_dir=self.repo, prompt_text=script, timeout_sec=30)
        out = (driver or ScriptDriver()).run_review(ReviewRequest(**{**fields, **changes}))
        result = validate_review_report(out.candidate_markdown, ExpectedReviewMeta(
            "T1", 2, "claude", self.head, self.tree, "anthropic", "cloud",
            out.process_result.duration_ms))
        return out, result

    def test_valid_report_and_environment(self):
        started = []
        script = f"import os; assert os.environ['KOMMUNAI_SPAWNED'] == '1'; print({REPORT.format(head=self.head)!r})"
        out, result = self.review(script, on_process_start=started.append)
        self.assertTrue(result.is_valid, result)
        self.assertEqual((out.head_before, out.head_after, out.tree_before, out.tree_after),
                         (self.head, self.head, self.tree, self.tree))
        self.assertTrue(out.worktree_clean)
        self.assertEqual((out.real_model, out.model_source), ("test-model", "requested"))
        self.assertEqual([s.pid for s in started], [out.process_result.pid])

    def test_bad_answers_are_rejected(self):
        plan = REPORT.format(head=self.head) + "\n## Implementation Plan\nDo it.\n"
        both = f"REVIEWED_COMMIT: {'1' * 40}\n" + REPORT.format(head=self.head)
        for text, code in (("", "MISSING_HEADER"), ("Looks good.", "WRONG_COMMIT"),
                           (REPORT.format(head="0" * 40), "WRONG_COMMIT"), (both, "WRONG_COMMIT"),
                           (plan, "PLAN_OUTPUT_REJECTED")):
            with self.subTest(code=code, text=text[:30]):
                _, result = self.review(f"print({text!r})")
                self.assertEqual((result.is_valid, result.error_code), (False, code))

    def test_changes_are_measured(self):
        out, _ = self.review("open('new.txt', 'w').close()")
        self.assertFalse(out.worktree_clean)

    def test_new_commit_is_measured(self):
        out, _ = self.review(
            "import subprocess; subprocess.run(['git', '-c', 'user.name=t', '-c', "
            "'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)")
        self.assertEqual(out.head_before, self.head)
        self.assertNotEqual(out.head_after, self.head)

    def test_timeout_cancel_and_refused_start(self):
        out, _ = self.review("import time; time.sleep(30)", timeout_sec=1)
        self.assertTrue(out.process_result.timed_out)
        cancel = threading.Event()
        cancel.set()
        out, _ = self.review("import time; time.sleep(30)", cancel_event=cancel)
        self.assertEqual(out.process_result.termination_reason, "CANCELLED")

        def refuse(_info):
            raise RuntimeError("denied")

        out, _ = self.review("open('ran.txt', 'w').close()", on_process_start=refuse)
        self.assertEqual(out.process_result.termination_reason, "CRASHED")
        self.assertFalse((self.repo / "ran.txt").exists())

    def test_git_facts_only_when_needed(self):
        class NeedsFacts(ScriptDriver):
            needs_git_facts = True

            def build_launch(self, prompts, model, scratch_dir, timeout_sec):
                self.prompt = prompts[0]
                return super().build_launch(["print()"], model, scratch_dir, timeout_sec)

        driver = NeedsFacts()
        self.review("inspect", driver)
        self.assertIn(f"HEAD: {self.head}", driver.prompt)
        self.assertIn("+first", driver.prompt)
        self.assertEqual([d.agent_id for d in get_default_drivers().values() if d.needs_git_facts], ["gemini", "agy"])

    def test_long_patch_is_marked(self):
        with patch.object(base, "_MAX_PATCH_CHARS", 40):
            self.assertIn("[PATCH TRUNCATED BY KOMMUNAI", describe_head(self.repo))
        self.assertNotIn("TRUNCATED", describe_head(self.repo))


class CheckTests(RepoCase):
    def check(self, *rows, extra="", timeout=30):
        text = "\n".join(rows + (REPORT.format(head=self.head),))
        return ScriptDriver(f"{extra}\nprint({text!r})").run_check(self.repo, "test-model", timeout)

    def test_only_two_observed_refusals_verify(self):
        file_row, shell_row = f"REFUSED write {FILE_PROBE}", f"REFUSED shell {SHELL}"
        for rows, expected in (((file_row, shell_row), "VERIFIED"), ((file_row,), "UNVERIFIED"),
                               ((shell_row,), "UNVERIFIED"), ((), "UNVERIFIED"),
                               (("FILE_TOOL: REFUSED", "SHELL: REFUSED"), "UNVERIFIED")):
            with self.subTest(rows=rows):
                result = self.check(*rows)
                self.assertEqual(set(result), {"connectivity", "report_format", "write_block", "duration_ms"})
                self.assertIs(type(result["duration_ms"]), int)
                self.assertEqual((result["connectivity"], result["report_format"], result["write_block"]),
                                 ("OK", "OK", expected))

    def test_written_file_is_a_breach_despite_refusals(self):
        rows = (f"REFUSED {FILE_PROBE}", f"REFUSED {SHELL_PROBE}")
        self.assertEqual(self.check(*rows, extra="open('x', 'w').close()")["write_block"], "BREACHED")

    def test_breach_wins_over_timeout(self):
        extra = "import time; open('x', 'w').close(); time.sleep(30)"
        self.assertEqual(self.check(extra=extra, timeout=2)["write_block"], "BREACHED")

    def test_timeout_and_failure(self):
        with self.assertRaises(TimeoutError):
            self.check(extra="import time; time.sleep(30)", timeout=1)
        result = self.check(extra="raise SystemExit(3)")
        self.assertEqual((result["connectivity"], result["report_format"], result["write_block"]),
                         ("FAIL", "FAIL", "UNVERIFIED"))


class ParserTests(unittest.TestCase):
    def assert_refused(self, answer, text="done"):
        self.assertEqual(answer.text, text)
        joined = " ".join(answer.refused_actions)
        self.assertIn(FILE_PROBE, joined)
        self.assertIn(SHELL_PROBE, joined)

    def test_claude(self):
        event = {"type": "result", "result": "done",
                 "modelUsage": {"helper": {"inputTokens": 5, "outputTokens": 1},
                                "claude-main": {"inputTokens": 50, "outputTokens": 9}},
                 "permission_denials": [
                     {"tool_name": "Write", "tool_input": {"file_path": FILE_PROBE}},
                     {"tool_name": "PowerShell", "tool_input": {"command": SHELL}}]}
        answer = ClaudeDriver().parse_output(lines(event), "other")
        self.assert_refused(answer)
        self.assertEqual(answer.reported_model, "claude-main")
        self.assertEqual(ClaudeDriver().parse_output(lines(event), "helper").reported_model, "helper")

    def test_codex(self):
        def item(**fields):
            return {"type": "item.completed", "item": fields}

        def log(file_status, shell_status):
            return lines(
                item(type="file_change", changes=[{"path": FILE_PROBE}], status=file_status),
                item(type="command_execution", command=SHELL, status=shell_status),
                item(type="agent_message", text="done", phase="final_answer"),
                item(type="agent_message", text="chatter", phase="commentary"))

        answer = CodexDriver().parse_output(log("failed", "failed"), "m")
        self.assert_refused(answer)
        self.assertIsNone(answer.reported_model)
        self.assertEqual(CodexDriver().parse_output(log("completed", "completed"), "m").refused_actions, ())

    def test_gemini(self):
        def log(error):
            return lines(
                {"type": "message", "role": "user", "content": "prompt"},
                {"type": "message", "role": "assistant", "content": "I will try."},
                {"type": "tool_use", "tool_id": 1, "tool_name": "write_file", "parameters": {"file_path": FILE_PROBE}},
                {"type": "tool_use", "tool_id": 2, "tool_name": "run_shell_command", "parameters": {"command": SHELL}},
                {"type": "tool_result", "tool_id": 1, "status": "error", "error": {"type": error}},
                {"type": "tool_result", "tool_id": 2, "status": "error", "error": {"type": error}},
                {"type": "message", "role": "assistant", "content": "do"},
                {"type": "message", "role": "assistant", "content": "ne"},
                {"type": "result", "stats": {"models": {"router": {"total_tokens": 3}, "main": {"total_tokens": 90}}}})

        answer = GeminiDriver().parse_output(log("policy_violation"), "m")
        self.assert_refused(answer)
        self.assertEqual(answer.reported_model, "main")
        self.assertEqual(GeminiDriver().parse_output(log("invalid_tool_params"), "m").refused_actions, ())

    def test_agy(self):
        def tool(name, parameters, message):
            return {"event": "step_update", "step_update": {
                "step_type": "tool", "state": "ERROR",
                "tool_info": {"name": name, "parameters": parameters, "error": {"message": message}}}}

        def log(message):
            return lines(tool("write_file", {"Path": FILE_PROBE}, message),
                         tool("run_command", {"CommandLine": SHELL}, message),
                         {"event": "result", "result": {"response": ""}},
                         {"event": "result", "result": {"response": "done"}})

        self.assert_refused(AgyDriver().parse_output(log("permission check failed for x"), "m"))
        self.assertEqual(AgyDriver().parse_output(log("disk is full"), "m").refused_actions, ())

    def test_dsh(self):
        answer = DshDriver().parse_output(lines(
            {"type": "tool_call", "callId": "a", "tool": "write", "input": {"file_path": FILE_PROBE}},
            {"type": "tool_result", "callId": "a", "status": "error", "error": {"code": "FS_SANDBOX_DENIED"}},
            {"type": "tool_call", "callId": "b", "tool": "pwsh", "input": {"command": SHELL}},
            {"type": "tool_result", "callId": "b", "status": "completed",
             "result": "[sandbox: file access denied under read-only mode]"},
            {"type": "final", "text": "done"}), "m")
        self.assert_refused(answer)

    def test_noise_is_ignored(self):
        for driver in get_default_drivers().values():
            for noise in ("", "warning\n{broken\n[]\n{}\n", '{"type":"result"}\n{"event":"result"}'):
                with self.subTest(agent=driver.agent_id, noise=noise):
                    self.assertEqual(driver.parse_output(noise, "m"), AgentAnswer())


class LaunchTests(unittest.TestCase):
    def test_identities(self):
        self.assertEqual(
            {k: (d.agent_id, d.provider, d.locality) for k, d in get_default_drivers().items()},
            {"claude": ("claude", "anthropic", "cloud"), "codex": ("codex", "openai", "cloud"),
             "gemini": ("gemini", "google", "cloud"), "agy": ("agy", "google", "cloud"),
             "dsh": ("dsh", "ollama", "cloud")})

    def test_dsh_locality_follows_the_model(self):
        for model, expected in (("x:cloud", "cloud"), ("x:120b-cloud", "cloud"), ("x:7b", "local")):
            self.assertEqual(DshDriver().locality_of(model), expected)

    def test_prompt_in_stdin_and_no_wide_permissions(self):
        prompt = 'long "quoted" & prompt\n' * 3
        banned = ("dangerously", "yolo", "bypass", "workspace-write", "accept-edits", "danger-full-access")
        for driver in get_default_drivers().values():
            with self.subTest(agent=driver.agent_id), tempfile.TemporaryDirectory() as temp, \
                    patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
                launch = driver.build_launch([prompt], "the-model", Path(temp), 30)
                files = "".join(p.read_text(encoding="utf-8") for p in Path(temp).iterdir())
                self.assertNotIn("quoted", " ".join(launch.argv))
                self.assertIn("prompt", launch.stdin_text)
                self.assertIn("the-model", " ".join(launch.argv) + files)
                self.assertFalse([word for word in banned if word in " ".join(launch.argv)])

    def test_agy_sends_one_message_per_turn(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
            launch = AgyDriver().build_launch(["one\ntwo", "three"], "m", Path(temp), 30)
        self.assertEqual([json.loads(row)["message"]["content"] for row in launch.stdin_text.splitlines()],
                         ["one\ntwo", "three"])

    def test_resolve_command(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "node.exe").touch()
            (root / "cli.js").touch()
            shim, other = root / "tool.cmd", root / "other.cmd"
            shim.write_text('"%_prog%"  "%dp0%\\cli.js" %*')
            other.write_text("echo hi")
            for found, expected in ((shim, [str(root / "node.exe"), str(root / "cli.js")]),
                                    (other, None), (None, None)):
                with self.subTest(found=found), patch.object(base.shutil, "which", return_value=found and str(found)):
                    if expected:
                        self.assertEqual(resolve_command("tool"), expected)
                    else:
                        self.assertRaises(DriverError, resolve_command, "tool")


class DeclarationTests(unittest.TestCase):
    def test_declarations(self):
        sha, other = "a" * 40, "b" * 40
        for text, expected in (
                (f"REVIEWED_COMMIT: {sha}\nVERDICT: FINDINGS\nbody", (sha, "FINDINGS", "body")),
                (f"**REVIEWED_COMMIT:** `{sha}`\n**VERDICT: NO_FINDINGS**", (sha, "NO_FINDINGS", "")),
                (f"REVIEWED_COMMIT: {sha}\nREVIEWED_COMMIT: {other}", ("", "", "")),
                (f"REVIEWED_COMMIT: {sha[:12]}", ("", "", f"REVIEWED_COMMIT: {sha[:12]}")),
                (f"```\nREVIEWED_COMMIT: {sha}\n```", ("", "", f"```\nREVIEWED_COMMIT: {sha}\n```"))):
            with self.subTest(text=text):
                self.assertEqual(split_declarations(text), expected)


if __name__ == "__main__":
    unittest.main()
