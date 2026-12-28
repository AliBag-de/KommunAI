"""I06: old projects keep working, move to the new layout and back."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOME = Path(__file__).resolve().parents[1]
OLD = HOME / "legacy/pair-work-v1/scripts/pair.sh"


def find_sh() -> str:
    exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    return next(str(p / "bin/sh.exe") for p in Path(exec_path).parents if (p / "bin/sh.exe").is_file())


class LegacyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="I06 test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.coord = self.root / "coordination"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KOMMUNAI_"))}
        self.env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + self.env["PATH"]
        self.env.update(PYTHONDONTWRITEBYTECODE="1", PAIR_CODEX="", PYTHONIOENCODING="utf-8")
        self.sh = find_sh()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, env=self.env)
        self.run_script(OLD, "init")
        self.run_script("coordination/pair.sh", "new", "OLD-1", "Old task")
        self.task = self.coord / "tasks/OLD-1.md"

    def run_script(self, script, *args, code=0):
        done = subprocess.run([self.sh, Path(script).as_posix(), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def new(self, *args, code=0):
        return self.run_script(HOME / "scripts/pair.sh", *args, code=code)

    def roll_back(self, code=0):
        done = subprocess.run([sys.executable, "-B", str(HOME / "legacy/rollback.py"), str(self.root)],
                              env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def close_and_migrate(self):
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        self.new("init", "--migrate-v1")

    def test_old_project_works_unchanged(self):
        before = self.task.read_bytes()
        self.assertIn("OLD-1 | turn: Claude | Open", self.new("status"))
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.new("init", "--migrate-v1", code=5)  # Locked.
        self.assertIn("UNLOCKED", self.new("unlock", "claude", "OLD-1"))
        self.new("init", "--migrate-v1", code=5)  # Open task.
        self.new("init", code=5)
        self.assertEqual(self.task.read_bytes(), before)
        self.assertFalse((self.coord / "state.db").exists())

    def test_there_and_back(self):
        self.close_and_migrate()
        closed = self.task.read_bytes()
        self.assertIn("lock=free", self.new("status"))
        self.env["PYTHONPATH"] = str(HOME / "src")  # The project's own script needs kommunai installed.
        self.assertIn("lock=free", self.run_script("coordination/pair.sh", "status"))
        self.assertIn("ROLLED_BACK", self.roll_back())
        self.assertEqual((self.coord / "pair.sh").read_bytes(), OLD.read_bytes())
        self.assertEqual(self.task.read_bytes(), closed)
        self.assertEqual(len(list(self.coord.glob("v2-backup-*/state.db"))), 1)
        self.assertFalse((self.coord / ".lock").exists())
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.new("unlock", "claude", "OLD-1")
        self.new("init", "--migrate-v1")  # A second move works too.
        self.assertIn("lock=free", self.new("status"))

    def test_old_script_gets_no_lock_after_migration(self):
        self.close_and_migrate()
        (self.coord / "pair.sh").write_bytes(OLD.read_bytes())  # As after a checkout of an old commit.
        self.assertIn("busy", self.run_script("coordination/pair.sh", "lock", "claude", "OLD-1", code=1))
        self.run_script("coordination/pair.sh", "unlock", "claude", "OLD-1", code=1)
        self.assertEqual((self.coord / ".lock/owner").read_bytes(), b"kommunai-v2\n")
        self.new("init")  # Repeating init is harmless and keeps the mark.
        self.assertTrue((self.coord / ".lock/owner").exists())

    def test_interrupted_migration_can_be_repeated(self):
        (self.coord / ".lock").mkdir()
        (self.coord / ".lock/owner").write_bytes(b"kommunai-v2\n")
        self.new("init", "--migrate-v1", code=5)  # The old task is open, the mark is not removed.
        self.assertTrue((self.coord / ".lock/owner").exists())
        self.close_and_migrate()
        self.assertIn("lock=free", self.new("status"))

    def test_incomplete_old_lock_blocks_migration(self):
        (self.coord / ".lock").mkdir()  # The old script was stopped before it wrote its name.
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        self.new("init", "--migrate-v1", code=5)
        self.assertTrue((self.coord / ".lock").is_dir())
        self.assertFalse((self.coord / "state.db").exists())

    def migrate_in_process(self, name, replacement):
        """Run the migration here, with one function replaced."""
        sys.path.insert(0, str(HOME / "src"))
        self.addCleanup(sys.path.remove, str(HOME / "src"))
        from kommunai import core
        engine = core.KommunEngine(self.root, drivers={}, confirm_fn=lambda _: False)
        target = engine if hasattr(engine, name) else core
        with mock.patch.object(target, name, replacement):
            return engine.init_project(migrate_v1=True)

    def test_stopped_migration_keeps_the_mark(self):
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        with self.assertRaises(KeyboardInterrupt):  # Stopped before the database exists.
            self.migrate_in_process("connect_rw", mock.Mock(side_effect=KeyboardInterrupt))
        # A second migration may already rely on the mark, so it must stay.
        self.assertEqual((self.coord / ".lock/owner").read_bytes(), b"kommunai-v2\n")
        self.assertIn("ROLLED_BACK", self.roll_back())  # The user can give up here ...
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.new("unlock", "claude", "OLD-1")
        with self.assertRaises(KeyboardInterrupt):
            self.migrate_in_process("connect_rw", mock.Mock(side_effect=KeyboardInterrupt))
        (self.coord / "v2-backup-99990101T000000Z").mkdir()  # That run was stopped too.
        self.assertIn("ROLLED_BACK", self.roll_back())  # ... more than once, or go on.
        self.new("init", "--migrate-v1")
        self.assertIn("lock=free", self.new("status"))

    def test_migration_without_mark_is_no_success(self):
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        lose_mark = mock.Mock(side_effect=lambda **_: shutil.rmtree(self.coord / ".lock"))
        self.assertNotEqual(self.migrate_in_process("_ensure_support_files", lose_mark).exit_code, 0)

    def test_repeated_migration_replaces_only_the_old_script(self):
        self.close_and_migrate()
        script = self.coord / "pair.sh"
        script.write_bytes(OLD.read_bytes())  # As if stopped between the database and this file.
        self.assertIn("migrated_v1=1", self.new("init", "--migrate-v1"))
        self.assertIn(b"kommunai", script.read_bytes())
        changed = b'#!/bin/sh\nexec "$TOOLS/pair.sh" "$@"\n'
        script.write_bytes(changed)
        self.assertIn("migrated_v1=0", self.new("init", "--migrate-v1"))
        self.assertEqual(script.read_bytes(), changed)
        script.write_bytes(OLD.read_bytes() + b"# move to kommunai later\n")
        self.assertIn("migrated_v1=1", self.new("init", "--migrate-v1"))
        self.assertNotIn(b"LOCK_OK", script.read_bytes())
        copies = [copy.read_bytes() for copy in self.coord.glob("pair.sh.before-v2-*")]
        self.assertIn(OLD.read_bytes() + b"# move to kommunai later\n", copies)  # Nothing is lost.

    def test_only_one_of_two_migrations_wins(self):
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        command = [self.sh, (HOME / "scripts/pair.sh").as_posix(), "init", "--migrate-v1"]
        runs = [subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                for _ in range(3)]
        output = b"".join(run.communicate(timeout=60)[0] for run in runs)
        # A late one may finish the winner's last step (pair.sh) and then says the same.
        self.assertGreaterEqual(output.count(b"migrated_v1=1"), 1, output)
        codes = sorted(run.returncode for run in runs)
        self.assertEqual(codes[0], 0, codes)
        self.assertTrue((self.coord / ".lock/owner").exists())
        self.assertIn("kommunai", (self.coord / "pair.sh").read_text("utf-8"))
        # 10: Windows refused a file that another one was writing. It says so and changes nothing more.
        self.assertLessEqual(set(codes), {0, 5, 10}, output)
        self.assertNotIn(b"LOCK_OK", (self.coord / "pair.sh").read_bytes())
        self.assertIn(OLD.read_bytes(), [copy.read_bytes() for copy in self.coord.glob("pair.sh.before-v2-*")])

    def test_rollback_refuses_unfinished_work(self):
        import sqlite3
        self.close_and_migrate()
        db = sqlite3.connect(self.coord / "state.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("PRAGMA ignore_check_constraints=ON")
        columns = [(r[1], r[2], r[3], r[4]) for r in db.execute("PRAGMA table_info(tasks)")]
        values = {n: ("0" if "INT" in t else "x") for n, t, notnull, default in columns if notnull and default is None}
        values.update(task_id="NEW-1", status="OPEN")
        db.execute(f"INSERT INTO tasks ({','.join(values)}) VALUES ({','.join('?' * len(values))})", list(values.values()))
        db.commit()
        self.assertIn("not closed", self.roll_back(code=1))
        db.execute("UPDATE tasks SET status='CLOSED'")
        for table, message in (("writer_lock", "lock is taken"), ("review_assignments", "review is running")):
            info = db.execute(f"PRAGMA table_info({table})").fetchall()
            db.execute(f"INSERT INTO {table} ({','.join(r[1] for r in info)}) VALUES ({','.join('1' for _ in info)})")
            db.commit()
            self.assertIn(message, self.roll_back(code=1))
            db.execute(f"DELETE FROM {table}")
            db.commit()
        db.execute("BEGIN")
        db.execute("SELECT * FROM tasks").fetchall()
        self.assertIn("in use", self.roll_back(code=1))  # Another program has it open.
        self.assertTrue((self.coord / "state.db").exists())
        self.assertFalse(list(self.coord.glob("v2-backup-*")))
        db.close()
        (self.coord / "tasks/NEW-1.md").write_text("view", "utf-8")
        self.roll_back()
        self.assertNotIn("NEW-1", self.new("status"))

    def test_interrupted_rollback_can_be_repeated(self):
        self.close_and_migrate()
        backup = self.coord / "v2-backup-20260101T000000Z"
        backup.mkdir()
        (self.coord / "state.db").rename(backup / "state.db")  # Stopped right after its first step.
        self.assertIn("ROLLED_BACK", self.roll_back())
        self.assertFalse((self.coord / ".lock").exists())
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.assertIn("nothing changed", self.roll_back(code=1))  # A real old lock stays.
        self.assertTrue((self.coord / ".lock/owner").exists())

    def test_project_without_old_layout_is_left_alone(self):
        self.close_and_migrate()
        (self.coord / "TEMPLATE.md").unlink()
        self.assertIn("never used", self.roll_back(code=1))
        self.assertTrue((self.coord / "state.db").exists())


if __name__ == "__main__":
    unittest.main()
