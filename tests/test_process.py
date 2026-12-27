import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
            self.assertTrue(exited(pid), "suspended child survived runner")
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
                                   "Path('ready').touch(); time.sleep(4); Path('done').touch(); print('long')")
                result = short.result(timeout=12)
                self.assertEqual(result.stdout.strip(), "short")
                self.assertTrue((root / "ready").exists(), "children did not overlap")
                self.assertFalse((root / "done").exists(), "short waited for long")
                self.assertEqual(long.result(timeout=12).stdout.strip(), "long")
