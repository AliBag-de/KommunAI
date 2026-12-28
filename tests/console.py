"""Interactive only. Run in each shell, once with code and once without."""
from contextlib import closing
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def main(mode):
    if mode not in ("confirm", "timeout"):
        raise ValueError("choose confirm or timeout")
    with tempfile.TemporaryDirectory(prefix="I04 console ") as folder:
        root = Path(folder)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        env.pop("KOMMUNAI_SPAWNED", None)
        cmd = [sys.executable, "-B", "-m", "kommunai", "--root", folder]
        subprocess.run(cmd + ["init"], env=env, check=True, timeout=10)
        start = time.monotonic()
        with subprocess.Popen(cmd + ["agents", "allow", "claude"], env=env) as proc:
            try:
                if mode == "timeout":
                    db = sqlite3.connect(root / "coordination/state.db", timeout=.5)
                    try:
                        while proc.poll() is None and time.monotonic() - start < 130:
                            db.execute("BEGIN IMMEDIATE")
                            db.rollback()
                            try:
                                proc.wait(timeout=2)
                            except subprocess.TimeoutExpired:
                                pass
                    finally:
                        db.close()
                code = proc.wait(timeout=2 if mode == "timeout" else 130)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        elapsed = time.monotonic() - start
        print(f"exit={code} seconds={elapsed:.2f}")
        if mode == "timeout":
            return int(code != 6 or not 119 <= elapsed <= 130)
        with closing(sqlite3.connect(root / "coordination/state.db")) as db:
            allowed, = db.execute("SELECT allowed FROM agents WHERE agent_id='claude'").fetchone()
            audit = db.execute("SELECT 1 FROM audit_log").fetchone()
        return int(code != 0 or not allowed or not audit)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
