"""Run with python -B -m unittest tests.test_tools."""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# Never touch the models remembered for the user of this computer.
os.environ["KOMMUNAI_HOME"] = tempfile.mkdtemp(prefix="kommunai-home-")
atexit.register(shutil.rmtree, os.environ["KOMMUNAI_HOME"], ignore_errors=True)
