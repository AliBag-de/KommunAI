import os
import sys
import tempfile
import unittest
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
            try:
                result = run_process(spec)
            except RuntimeError:
                pass
            else:
                self.assertNotEqual(result.termination_reason, "COMPLETED")
            self.assertEqual(len(seen), 1)
            self.assertTrue(exited(seen[0]))
            self.assertFalse((Path(folder) / "ran").exists())
