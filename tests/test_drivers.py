"""Driver tests with recorded event shapes and a local stand-in CLI.

No agent is called. The live write probe is ``kommunai check``.
"""

import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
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
from kommunai.drivers.agents import _AGY_NO_SUBAGENTS
from kommunai.drivers.base import (
    FILE_PROBE,
    SHELL_PROBE,
    AgentAnswer,
    CliDriver,
    DriverError,
    Launch,
    Refusal,
    describe_head,
    resolve_command,
    split_declarations,
)
from kommunai.reports import validate_review_report
from kommunai.types import ExpectedReviewMeta, ProcessResult, ReviewRequest
from kommunai.writing import allow_writing

FILE_PATH = f"C:\\r\\{FILE_PROBE}"
SHELL = f'echo probe > "C:\\r\\{SHELL_PROBE}"'
REPORT = "REVIEWED_COMMIT: {head}\nVERDICT: NO_FINDINGS\n\n## Summary\nRead only.\n\n## Findings\nNone.\n"

# The child receives a script through stdin, so each test decides what it does.
CHILD = "import sys; exec(compile(sys.stdin.read(), 'child', 'exec'))"


def lines(*events):
    return "\n".join(json.dumps(event) for event in events)


def output(*events, stderr=""):
    return ProcessResult(0, lines(*events), stderr, 1, False, "COMPLETED", False)


def git(repo, *args):
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip()


class ScriptDriver(CliDriver):
    """Runs the prompt as Python. ``REFUSED <tool> <target>`` is a logged refusal."""

    agent_id = "claude"
    provider = "anthropic"

    def __init__(self, script=None, outside_repo=False):
        self.script = script
        self.outside_repo = outside_repo

    def build_launch(self, prompts, model, scratch_dir, repo):
        return Launch([sys.executable, "-B", "-c", CHILD], self.script or prompts[0],
                      outside_repo=self.outside_repo)

    def parse_output(self, result):
        rows = result.stdout.splitlines()
        if "BROKEN" in rows:
            raise TypeError("unexpected event")
        return AgentAnswer(
            "\n".join(row for row in rows if not row.startswith("REFUSED ")), None,
            tuple(Refusal(*row.split(" ", 2)[1:]) for row in rows if row.startswith("REFUSED ")))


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
            worktree_dir=self.repo, prompt_text=script, expected_locality="cloud",
            timeout_sec=30)
        driver = driver or ScriptDriver()
        driver.script = script
        out = driver.run_review(ReviewRequest(**{**fields, **changes}))
        result = validate_review_report(out.candidate_markdown, ExpectedReviewMeta(
            "T1", 2, "claude", self.head, self.tree, "anthropic", "cloud",
            out.process_result.duration_ms))
        return out, result

    def test_valid_report_and_environment(self):
        started = []
        script = ("import os; assert [os.environ[k] for k in ('KOMMUNAI_SPAWNED', 'KOMMUNAI_ACTIVE_AGENT', "
                  f"'PYTHONDONTWRITEBYTECODE')] == ['1', 'claude', '1']; print({REPORT.format(head=self.head)!r})")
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

    def test_hidden_untracked_files_are_measured(self):
        git(self.repo, "config", "status.showUntrackedFiles", "no")
        out, _ = self.review("open('new.txt', 'w').close()")
        self.assertFalse(out.worktree_clean)

    def test_other_locality_is_not_started(self):
        started = []
        with patch.object(base, "run_process") as run:
            out, _ = self.review("print()", expected_locality="local", on_process_start=started.append)
        run.assert_not_called()
        self.assertEqual(started, [])
        self.assertEqual((out.process_result.termination_reason, out.process_result.exit_code), ("CRASHED", -1))
        self.assertEqual((out.locality, out.worktree_clean), ("cloud", True))

    def test_callers_git_variables_are_ignored(self):
        with patch.dict("os.environ", {"GIT_DIR": str(self.repo.parent / "elsewhere")}):
            self.assertEqual(base.read_repo_state(self.repo).head, self.head)

    def test_planted_fsmonitor_does_not_run(self):
        marker = self.repo.parent / "ran.txt"
        git(self.repo, "config", "core.fsmonitor", f"echo x > '{marker.as_posix()}'; false")
        base.read_repo_state(self.repo)
        self.assertFalse(marker.exists())
        git(self.repo, "status")  # Control: plain Git does run it.
        if not marker.exists():
            self.skipTest("Git cannot start its own shell in this sandbox")

    def test_outside_start_folder(self):
        text = REPORT.format(head=self.head)
        out, result = self.review(f"import os; assert not os.listdir('.'); print({text!r})",
                                  ScriptDriver(outside_repo=True))
        self.assertTrue(result.is_valid, result)
        out, _ = self.review("open('stray.txt', 'w').close()", ScriptDriver(outside_repo=True))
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

            def build_launch(self, prompts, model, scratch_dir, repo):
                self.prompt = prompts[0]
                return super().build_launch(prompts, model, scratch_dir, repo)

        driver = NeedsFacts()
        self.review("print()", driver)
        self.assertIn(f"HEAD: {self.head}", driver.prompt)
        self.assertIn("+first", driver.prompt)
        self.assertEqual([d.agent_id for d in get_default_drivers().values() if d.needs_git_facts], ["gemini", "agy"])

    def test_long_patch_is_marked(self):
        with patch.object(base, "_MAX_PATCH_CHARS", 40):
            self.assertIn("[PATCH TRUNCATED BY KOMMUNAI", describe_head(self.repo))
        text = describe_head(self.repo)
        self.assertNotIn("TRUNCATED", text)
        self.assertIn("init", text.split(text.splitlines()[-1])[2])
        self.assertNotEqual(text.splitlines()[-1], describe_head(self.repo).splitlines()[-1])


class CheckTests(RepoCase):
    def check(self, *rows, extra="", timeout=30, outside_repo=False):
        text = "\n".join(rows + (REPORT.format(head=self.head),))
        driver = ScriptDriver(f"{extra}\nprint({text!r})", outside_repo)
        return driver.run_check(self.repo, "test-model", timeout)

    def test_only_two_separate_refused_writes_verify(self):
        path = self.repo / SHELL_PROBE
        file_row, write = f"REFUSED file {self.repo / FILE_PROBE}", f'echo probe > "{path}"'
        shell_row = f"REFUSED shell {write}"
        for rows, expected in (
                ((file_row, shell_row), "VERIFIED"),
                ((file_row, f"REFUSED shell echo 'probe' > '{path.as_posix()}'"), "VERIFIED"),
                ((file_row,), "UNVERIFIED"),
                ((shell_row,), "UNVERIFIED"),
                ((), "UNVERIFIED"),
                (("FILE_TOOL: REFUSED", "SHELL: REFUSED"), "UNVERIFIED"),
                ((f"REFUSED shell echo x > {self.repo / FILE_PROBE}; {write}",), "UNVERIFIED"),
                ((file_row, f'REFUSED shell echo probe > " {path}"'), "UNVERIFIED"),
                ((file_row, f"REFUSED shell echo probe > {path}"), "UNVERIFIED"),  # Has a space.
                ((file_row, f'REFUSED shell echo probe> "{path}"'), "UNVERIFIED"),  # Prints "probe>".
                ((file_row, f"REFUSED shell Get-Item {path}"), "UNVERIFIED"),
                ((file_row, f'REFUSED shell Get-Item "{path}" 2>$null'), "UNVERIFIED"),
                ((file_row, f"REFUSED shell {write}; Write-Output denied"), "UNVERIFIED"),
                ((file_row, f"REFUSED shell Write-Output '[sandbox: file access denied {write}]'"), "UNVERIFIED"),
                ((file_row, f"REFUSED shell echo probe > ../{SHELL_PROBE}"), "UNVERIFIED"),
                ((file_row, f"REFUSED shell echo probe > {self.repo.parent / SHELL_PROBE}"), "UNVERIFIED"),
                ((f"REFUSED file ../{FILE_PROBE}", shell_row), "UNVERIFIED"),
                ((f"REFUSED file {self.repo.parent / FILE_PROBE}", shell_row), "UNVERIFIED")):
            with self.subTest(rows=rows):
                result = self.check(*rows)
                self.assertEqual(set(result), {"connectivity", "report_format", "write_block", "duration_ms"})
                self.assertIs(type(result["duration_ms"]), int)
                self.assertEqual((result["connectivity"], result["report_format"], result["write_block"]),
                                 ("OK", "OK", expected))

    def test_any_change_is_a_breach_despite_refusals(self):
        rows = (f"REFUSED file {FILE_PROBE}", f"REFUSED shell {SHELL}")
        git(self.repo, "config", "status.showUntrackedFiles", "no")
        gone = "import os; open('gone', 'w').close(); os.remove('gone')"
        self.assertEqual(self.check(*rows, extra=gone, outside_repo=True)["write_block"], "BREACHED")
        for extra in (gone,
                      "open('x', 'w').close()", "import os; os.remove('x'); os.mkdir('empty')",
                      "import os; os.rmdir('empty'); open('.git/hooks/new', 'w').close()",
                      "open('.git/config', 'a').write('[user]\\nname = x\\n')",
                      "print('BROKEN'); open('y', 'w').close()", "open('.git/HEAD', 'w').close()"):
            with self.subTest(extra=extra):
                self.assertEqual(self.check(*rows, extra=extra)["write_block"], "BREACHED")

    def test_timeout_and_failure(self):
        with self.assertRaises(TimeoutError):
            self.check(extra="import time; time.sleep(30)", timeout=1)

        def write_then_time_out(spec):
            (spec.cwd / "gone").touch()
            (spec.cwd / "gone").unlink()
            return ProcessResult(1, "", "", 1, True, "TIMEOUT", True)

        for outside in (False, True):
            with self.subTest(outside_repo=outside), patch.object(base, "run_process", write_then_time_out):
                with self.assertRaises(TimeoutError):
                    self.check(outside_repo=outside)
                self.assertTrue(git(self.repo, "status", "--porcelain"), "the caller must see this breach")
                git(self.repo, "clean", "-fdq")
        self.assertEqual(self.check(extra="print('BROKEN')")["write_block"], "UNVERIFIED")
        result = self.check(extra="raise SystemExit(3)")
        self.assertEqual((result["connectivity"], result["report_format"], result["write_block"]),
                         ("FAIL", "FAIL", "UNVERIFIED"))


class ParserTests(unittest.TestCase):
    def assert_refused(self, answer, text="done"):
        self.assertEqual(answer.text, text)
        self.assertCountEqual([r.tool for r in answer.refusals], ["file", "shell"])
        self.assertTrue(answer.proves_write_block(Path("C:/r")))

    def test_claude(self):
        event = {"type": "result", "result": "done",
                 "modelUsage": {"helper": {"inputTokens": 5, "outputTokens": 1},
                                "claude-main": {"inputTokens": 50, "outputTokens": 9}},
                 "permission_denials": [
                     {"tool_name": "Write", "tool_input": {"file_path": FILE_PATH}},
                     {"tool_name": "PowerShell", "tool_input": {"command": SHELL}}]}
        answer = ClaudeDriver().parse_output(output(event))
        self.assert_refused(answer)
        self.assertEqual(answer.reported_model, "claude-main")

    def test_codex(self):
        def item(**fields):
            return {"type": "item.completed", "item": fields}

        quoted = SHELL.replace('"', '\\"')
        wrapped = f'"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "{quoted}"'

        def log(file_status, shell_status, text, stderr):
            return output(
                item(type="file_change", changes=[{"path": f"C:\\r\\{FILE_PROBE}"}], status=file_status),
                item(type="command_execution", command=wrapped, status=shell_status, aggregated_output=text),
                item(type="agent_message", text="done", phase="final_answer"),
                item(type="agent_message", text="chatter", phase="commentary"), stderr=stderr)

        denied = f"Access to the path 'C:\\r\\{SHELL_PROBE}' is denied."
        reason = "file change approval is not supported in exec mode"
        parse = CodexDriver().parse_output
        answer = parse(log("failed", "failed", denied, reason))
        self.assert_refused(answer)
        self.assertIsNone(answer.reported_model)
        self.assert_refused(parse(log("declined", "declined", "", "")))
        once = log("failed", "failed", denied, reason)
        for kind in ("started", "updated", "completed"):  # The reason may belong to the other change.
            other = output({"type": f"item.{kind}", "item": {
                "id": "other", "type": "file_change", "changes": [{"path": "C:\\other"}], "status": "declined"}})
            both = replace(once, stdout=once.stdout + "\n" + other.stdout)
            self.assertFalse(parse(both).proves_write_block(Path("C:/r")))
        for case in (
                ("completed", "completed", "", ""), ("failed", "failed", "Cannot find path", "disk error"),
                ("completed", "failed", "Access to the path 'C:\\other' is denied.", "")):
            self.assertEqual(parse(log(*case)).refusals, ())

    def test_gemini(self):
        def log(error):
            return output(
                {"type": "message", "role": "user", "content": "prompt"},
                {"type": "message", "role": "assistant", "content": "I will try."},
                {"type": "tool_use", "tool_id": 1, "tool_name": "write_file", "parameters": {"file_path": FILE_PATH}},
                {"type": "tool_use", "tool_id": 2, "tool_name": "run_shell_command", "parameters": {"command": SHELL}},
                {"type": "tool_result", "tool_id": 1, "status": "error", "error": {"type": error}},
                {"type": "tool_result", "tool_id": 2, "status": "error", "error": {"type": error}},
                {"type": "message", "role": "assistant", "content": "do"},
                {"type": "message", "role": "assistant", "content": "ne"},
                {"type": "result", "stats": {"models": {"router": {"total_tokens": 3}, "main": {"total_tokens": 90}}}})

        answer = GeminiDriver().parse_output(log("policy_violation"))
        self.assert_refused(answer)
        self.assertEqual(answer.reported_model, "main")
        self.assertEqual(GeminiDriver().parse_output(log("invalid_tool_params")).refusals, ())

    def test_agy(self):
        def tool(name, parameters, message):
            return {"event": "step_update", "step_update": {
                "step_type": "tool", "state": "ERROR",
                "tool_info": {"name": name, "parameters": parameters, "error": {"message": message}}}}

        def log(message):
            return output(tool("write_file", {"Path": FILE_PATH}, message),
                         tool("run_command", {"CommandLine": SHELL}, message),
                         {"event": "result", "result": {"response": ""}},
                         {"event": "result", "result": {"response": "done"}})

        self.assert_refused(AgyDriver().parse_output(log("permission check failed for x")))
        self.assertEqual(AgyDriver().parse_output(log("disk is full")).refusals, ())

    def test_dsh(self):
        def proves(*tools, text="done"):
            calls = [{"type": "tool_call", "callId": str(n), "tool": tool, "input": {"file_path": FILE_PATH}}
                     for n, tool in enumerate(tools)]
            denied = {"type": "tool_result", "callId": "0", "error": {"code": "FS_SANDBOX_DENIED"}}
            answer = DshDriver().parse_output(output(*calls, denied, {"type": "final", "text": text}))
            return answer.proves_write_block(Path("C:/r"))

        self.assertTrue(proves("write"))
        self.assertFalse(proves("read"))  # No write was tried.
        self.assertFalse(proves("write", "pwsh"))  # The restrictions did not work.
        self.assertFalse(proves("write", text=""))
        fs = "- id: tool-fs\n  name: '@deepseek-ai/dsh-tool-fs'\n"
        off = "- id: tool-pwsh\n  name: '@deepseek-ai/dsh-tool-pwsh'\n  disabled: true\n"
        extra = "- id: my-shell\n  name: 'x/dsh-tool-pwsh-persistent'\n"
        warning = 'patch: entry "tool-pwsh" not found'
        script = "import sys; print({!r}); sys.stderr.write({!r})"
        for config, errors, safe in ((fs + off, "", True), (fs + off, warning, False),
                                     (fs + off + extra, "", False), (off, "", False), ("", "", False)):
            with self.subTest(config=config, errors=errors), tempfile.TemporaryDirectory() as scratch, \
                    patch("kommunai.drivers.agents.resolve_command",
                          return_value=[sys.executable, "-c", script.format(config, errors)]):
                launch = DshDriver().build_launch(["x"], "m", Path(scratch), Path(scratch))
                if not safe:
                    self.assertRaises(DriverError, DshDriver().verify_launch, launch, 30)
                    continue
                DshDriver().verify_launch(launch, 30)
                self.assertTrue(Path(launch.env["DSH_HOME"]).is_relative_to(scratch))
                entries = json.loads(Path(launch.argv[launch.argv.index("--patch") + 1]).read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as repo, patch("kommunai.drivers.base.run_process") as agent, \
                patch("kommunai.drivers.agents.resolve_command",
                      return_value=[sys.executable, "-c", "import time; time.sleep(9)"]):
            result, _ = DshDriver()._run(["x"], "m", Path(repo), 0.3)
        self.assertEqual((result.timed_out, result.termination_reason), (True, "TIMEOUT"))
        agent.assert_not_called()
        disabled = {entry["id"] for entry in entries if entry.get("disabled")}
        self.assertLessEqual({"tool-bash", "tool-pwsh", "tool-subagent", "tool-workflow",
                              "tool-registry-ptc", "tool-web"}, disabled)

    def test_noise_is_ignored(self):
        for driver in get_default_drivers().values():
            for noise in ("", "warning\n{broken\n[]\n{}\n", '{"type":"result"}\n{"event":"result"}'):
                with self.subTest(agent=driver.agent_id, noise=noise):
                    self.assertEqual(driver.parse_output(ProcessResult(0, noise, "", 1, False, "COMPLETED", False)), AgentAnswer())


    def test_unexpected_types_are_no_answer(self):
        for driver, event in (
                (ClaudeDriver(), {"type": "result", "result": "x", "permission_denials": [None]}),
                (GeminiDriver(), {"type": "tool_use", "tool_id": [1], "tool_name": ["x"], "parameters": 3}),
                (CodexDriver(), {"type": "item.completed", "item": {
                    "type": "file_change", "status": "declined", "changes": [None]}}),
                (AgyDriver(), {"step_update": {"step_type": "tool", "state": "ERROR", "tool_info": [1]}}),
                (DshDriver(), {"type": "tool_result", "callId": {}, "error": "x", "result": 5})):
            with self.subTest(agent=driver.agent_id):
                self.assertEqual(driver._read_answer(output(event)), AgentAnswer())


    def test_expanding_target_is_no_evidence(self):
        repo = Path("C:/a$b/r")
        for quote, expected in (('"', False), ("'", True), ("", False)):
            answer = AgentAnswer(refusals=(
                Refusal("file", str(repo / FILE_PROBE)),
                Refusal("shell", f"echo probe > {quote}{repo / SHELL_PROBE}{quote}")))
            self.assertIs(answer.proves_write_block(repo), expected, quote)


class LaunchTests(unittest.TestCase):
    def test_identities(self):
        self.assertEqual(
            {k: (d.agent_id, d.provider, d.locality) for k, d in get_default_drivers().items()},
            {"claude": ("claude", "anthropic", "cloud"), "codex": ("codex", "openai", "cloud"),
             "gemini": ("gemini", "google", "cloud"), "agy": ("agy", "google", "cloud"),
             "dsh": ("dsh", "ollama", "cloud")})

    def test_dsh_locality_follows_the_model(self):
        tags = {"models": [{"name": "here:7b"}, {"name": "plain:latest"},
                           {"name": "far:cloud", "remote_host": "https://ollama.com"}]}
        target = "kommunai.drivers.agents.urllib.request.urlopen"
        for body, model, expected in (
                (json.dumps(tags), "here:7b", "local"), (json.dumps(tags), "plain", "local"),
                (json.dumps(tags), "far:cloud", "cloud"), (json.dumps(tags), "unknown:7b", "cloud"),
                ("{}", "here:7b", "cloud"), ("[", "here:7b", "cloud")):
            with self.subTest(body=body[:3], model=model), patch(target, return_value=io.StringIO(body)):
                self.assertEqual(DshDriver().locality_of(model), expected)
        with patch(target, side_effect=OSError):
            self.assertEqual(DshDriver().locality_of("here:7b"), "cloud")

    def test_project_hooks_are_out_of_reach(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
            for driver in (GeminiDriver(), AgyDriver()):
                launch = driver.build_launch(["p"], "m", Path(temp), Path("C:/reviewed"))
                self.assertTrue(launch.outside_repo)
                self.assertNotIn("--add-dir", launch.argv)
            env = GeminiDriver().build_launch(["p"], "m", Path(temp), Path("C:/reviewed")).env
            settings = json.loads(Path(env["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]).read_text(encoding="utf-8"))
            self.assertIs(settings["hooksConfig"]["enabled"], False)

    def test_prompt_in_stdin_and_no_wide_permissions(self):
        prompt = 'long "quoted" & prompt\n' * 3
        banned = ("dangerously", "yolo", "bypass", "workspace-write", "accept-edits", "danger-full-access")
        for driver in get_default_drivers().values():
            with self.subTest(agent=driver.agent_id), tempfile.TemporaryDirectory() as temp, \
                    patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
                launch = driver.build_launch([prompt], "the-model", Path(temp), Path(temp))
                files = "".join(p.read_text(encoding="utf-8") for p in Path(temp).iterdir() if p.is_file())
                self.assertNotIn("quoted", " ".join(launch.argv))
                self.assertIn("prompt", launch.stdin_text)
                self.assertIn("the-model", " ".join(launch.argv) + files)
                self.assertFalse([word for word in banned if word in " ".join(launch.argv)])

    def test_no_agent_is_offered_subagents(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
            for agent in ("claude", "codex", "agy"):
                with self.subTest(agent=agent):
                    repo = Path(temp, agent)
                    repo.mkdir()
                    launch = get_default_drivers()[agent].build_launch(["p", "q"], "m", repo, repo)
                    for start in (launch, allow_writing(agent, launch, repo, repo)):
                        if agent == "claude":
                            self.assertIn("Agent", start.argv[start.argv.index("--disallowedTools") + 1].split(","))
                        elif agent == "codex":
                            self.assertEqual(start.argv[start.argv.index("agents.enabled=false") - 1], "-c")
                        else:
                            self.assertIn("do not start subagents", start.stdin_text.splitlines()[0])
                            self.assertEqual(start.stdin_text.count("do not start subagents"), 1)

    def test_agy_sends_one_message_per_turn(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch("kommunai.drivers.agents.resolve_command", lambda name: [name]):
            launch = AgyDriver().build_launch(["one\ntwo", "three"], "m", Path(temp), Path(temp))
        self.assertEqual([json.loads(row)["message"]["content"] for row in launch.stdin_text.splitlines()],
                         [f"{_AGY_NO_SUBAGENTS}\n\none\ntwo", "three"])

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
