import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from kommunai import _win32, process
from kommunai.process import run_process
from kommunai.types import ProcessSpec
from tests.windows import exited


class Suspended(unittest.TestCase):
    def test_failed_on_start(self):
        with tempfile.TemporaryDirectory(prefix="I04 child ") as folder:
            seen = []

            def reject(info):
                seen.append(info.pid)
                raise RuntimeError("claim mismatch")

            spec = ProcessSpec([sys.executable, "-B", "-c", "open('ran','w').close()"],
                               Path(folder), dict(os.environ), 3, on_start=reject)
            result = run_process(spec)
            self.assertEqual((result.termination_reason, result.exit_code), ("CRASHED", -1))
            self.assertTrue(result.stderr.strip())
            self.assertEqual(len(seen), 1)
            self.assertTrue(exited(seen[0]))
            self.assertFalse((Path(folder) / "ran").exists())

    def test_outer_job_before_assignment(self):
        with tempfile.TemporaryDirectory(prefix="I04 outer ") as folder:
            root = Path(folder)
            pid_file = root / "child.pid"
            with subprocess.Popen([sys.executable, "-B", "-m", "tests.outer_runner", folder],
                                  cwd=Path(__file__).resolve().parents[1]) as runner:
                try:
                    deadline = time.monotonic() + 10
                    while not pid_file.exists():
                        self.assertIsNone(runner.poll(), "runner exited before assignment")
                        self.assertLess(time.monotonic(), deadline, "no child PID")
                        time.sleep(.02)
                    pid = int(pid_file.read_text("ascii"))
                    self.assertFalse(exited(pid))
                    self.assertFalse((root / "ran").exists())
                finally:
                    runner.kill()
                    runner.wait(timeout=5)
            self.assertTrue(exited(pid, 3000), "suspended child survived runner")
            self.assertFalse((root / "ran").exists())

    def test_stderr_only(self):
        spec = ProcessSpec([sys.executable, "-B", "-c", "import sys; print('warning', file=sys.stderr)"],
                           Path.cwd(), dict(os.environ), 5)
        result = run_process(spec)
        self.assertEqual((result.exit_code, result.stdout, result.stderr.strip()), (0, "", "warning"))
        self.assertTrue(result.empty_output)

    def test_short_returns_while_long_running(self):
        with tempfile.TemporaryDirectory(prefix="I04 parallel ") as folder:
            root = Path(folder)
            start = threading.Barrier(2, timeout=5)

            def run(code):
                spec = ProcessSpec([sys.executable, "-B", "-c", code], root, dict(os.environ), 10)
                start.wait()
                return run_process(spec)

            with ThreadPoolExecutor(2) as pool:
                short = pool.submit(run, "from pathlib import Path; import time\n"
                                    "while not Path('ready').exists(): time.sleep(.02)\n"
                                    "print('short')")
                long = pool.submit(run, "from pathlib import Path; import time; "
                                   "Path('ready').touch()\n"
                                   "while not Path('release').exists(): time.sleep(.02)\n"
                                   "print('long')")
                try:
                    result = short.result(timeout=6)
                    self.assertFalse(long.done())
                finally:
                    (root / "release").touch()
                self.assertEqual(result.stdout.strip(), "short")
                self.assertTrue((root / "ready").exists(), "children did not overlap")
                self.assertEqual(long.result(timeout=12).stdout.strip(), "long")

    def test_non_zero(self):
        result = run_process(ProcessSpec([sys.executable, "-B", "-c", "print(' '); raise SystemExit(23)"],
                                         Path.cwd(), dict(os.environ), 5))
        self.assertEqual((result.exit_code, result.termination_reason, result.empty_output),
                         (23, "NON_ZERO_EXIT", True))

    def test_process_tree(self):
        code = """import subprocess, sys
from pathlib import Path
child = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(15)'])
Path('pending').write_text(str(child.pid))
Path('pending').rename('pid')
child.wait()
"""
        for reason in ("TIMEOUT", "CANCELLED"):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                cancel = threading.Event()
                timeout = 3 if reason == "TIMEOUT" else 10
                spec = ProcessSpec([sys.executable, "-B", "-c", code], root, dict(os.environ),
                                   timeout, cancel_event=cancel)
                with ThreadPoolExecutor(1) as pool:
                    future = pool.submit(run_process, spec)
                    deadline = time.monotonic() + timeout
                    while not (root / "pid").exists():
                        self.assertFalse(future.done())
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.02)
                    pid = int((root / "pid").read_text())
                    self.assertFalse(exited(pid))
                    if reason == "CANCELLED":
                        cancel.set()
                    result = future.result(timeout=12)
                self.assertEqual((result.termination_reason, result.timed_out), (reason, reason == "TIMEOUT"))
                self.assertTrue(exited(pid, 3000))
                self.assertTrue(exited(result.pid, 3000))


class SecurityFixes(unittest.TestCase):
    def test_no_current_directory_exe_lookup(self):
        with tempfile.TemporaryDirectory(prefix="I15 path ") as folder:
            root = Path(folder)
            (root / "git.exe").write_bytes(b"")
            empty = root / "empty"
            empty.mkdir()
            env = {
                key: value
                for key, value in os.environ.items()
                if key.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"
            }
            env["PATH"] = str(empty)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            completed = subprocess.run(
                [sys.executable, "-B", "-c",
                 "import shutil, kommunai; print(shutil.which('git'))"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(completed.stdout.strip(), "None")

    def test_output_limit_stops_tree_and_invalidates_report(self):
        code = """import subprocess, sys
from pathlib import Path
child = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(15)'])
Path('pid').write_text(str(child.pid))
print('x' * 200000)
child.wait()
"""
        with tempfile.TemporaryDirectory(prefix="I15 limit ") as folder:
            root = Path(folder)
            with mock.patch.object(process, "_MAX_OUTPUT_BYTES", 1024):
                result = run_process(
                    ProcessSpec(
                        [sys.executable, "-B", "-c", code],
                        root,
                        dict(os.environ),
                        10,
                    )
                )
            self.assertEqual(result.termination_reason, "CRASHED")
            self.assertIn("output limit exceeded", result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.empty_output)
            self.assertTrue(exited(result.pid, 3000))
            self.assertTrue(exited(int((root / "pid").read_text()), 3000))

    def test_create_process_hides_console(self):
        seen = {}
        real = process._kernel32.CreateProcessW

        def record(*args):
            seen["flags"] = args[5]
            return real(*args)

        with mock.patch.object(process._kernel32, "CreateProcessW", side_effect=record):
            result = run_process(
                ProcessSpec(
                    [sys.executable, "-B", "-c", "print('ok')"],
                    Path.cwd(),
                    dict(os.environ),
                    10,
                )
            )
        self.assertEqual(result.stdout.strip(), "ok")
        self.assertTrue(seen["flags"] & process.CREATE_NO_WINDOW)

    def test_unqueryable_process_keeps_ownership(self):
        class NoHandle:
            def OpenProcess(self, *args):
                return 0

        with mock.patch.object(_win32, "_KERNEL32", NoHandle()), \
                mock.patch.object(_win32.ctypes, "get_last_error", return_value=5):
            self.assertTrue(
                _win32.is_process_alive_and_matching(4242, "2020-01-01T00:00:00Z")
            )
        with mock.patch.object(_win32, "_KERNEL32", NoHandle()), \
                mock.patch.object(_win32.ctypes, "get_last_error", return_value=87):
            self.assertFalse(
                _win32.is_process_alive_and_matching(4242, "2020-01-01T00:00:00Z")
            )

    def test_different_start_time_is_dead(self):
        actual = _win32.get_process_start_time_iso(os.getpid())
        self.assertIsNotNone(actual)
        self.assertTrue(_win32.is_process_alive_and_matching(os.getpid(), actual))
        self.assertFalse(
            _win32.is_process_alive_and_matching(os.getpid(), "2000-01-01T00:00:00Z")
        )

    def test_taskkill_failure_is_not_success(self):
        with mock.patch.object(_win32.subprocess, "run",
                               return_value=mock.Mock(returncode=1)), \
                mock.patch.object(_win32, "is_process_alive_and_matching",
                                  side_effect=[True, False]), \
                mock.patch.object(_win32.time, "sleep"):
            self.assertFalse(
                _win32.terminate_orphan_process_tree(4242, "2020-01-01T00:00:00Z")
            )
        with mock.patch.object(_win32.subprocess, "run",
                               return_value=mock.Mock(returncode=0)), \
                mock.patch.object(_win32, "is_process_alive_and_matching",
                                  side_effect=[True, False]), \
                mock.patch.object(_win32.time, "sleep"):
            self.assertTrue(
                _win32.terminate_orphan_process_tree(4242, "2020-01-01T00:00:00Z")
            )
