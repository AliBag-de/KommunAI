"""Take a migrated project back to the old pair.sh. Nothing is deleted.

Usage: python legacy/rollback.py PROJECT-FOLDER
The new database and its task views move to coordination/v2-backup-<time>/.
If it was interrupted, run it again.
"""
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

OLD_SCRIPT = Path(__file__).parent / "pair-work-v1" / "scripts" / "pair.sh"
BLOCKERS = {
    "the writer lock is taken": "SELECT 1 FROM writer_lock",
    "a task is not closed": "SELECT 1 FROM tasks WHERE status != 'CLOSED'",
    "a review is running": "SELECT 1 FROM review_assignments WHERE claim_token IS NOT NULL",
}


def roll_back(project: Path) -> Path:
    coordination = project / "coordination"
    database = coordination / "state.db"
    if not database.is_file():
        backups = sorted(coordination.glob("v2-backup-*"))
        if is_marked(coordination):
            for backup in backups:
                if (backup / "state.db").exists() and not (backup / ".lock").exists():
                    return finish(coordination, backup)  # An earlier run was interrupted.
            backup = new_backup(coordination)  # The move to v2 stopped before its database existed.
            (coordination / ".lock").rename(backup / ".lock")
            return backup
        raise SystemExit("ERROR: no coordination/state.db here; nothing changed")
    if not (coordination / "TEMPLATE.md").is_file():
        raise SystemExit("ERROR: this project never used the old pair.sh; nothing changed")
    db = sqlite3.connect(database, isolation_level=None, timeout=5)
    try:
        for reason, query in BLOCKERS.items():
            if db.execute(query).fetchone():
                raise SystemExit(f"ERROR: {reason}; nothing changed")
        # Empties the -wal file, so that state.db alone is complete.
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise SystemExit("ERROR: the database is in use; nothing changed")
    finally:
        db.close()

    backup = new_backup(coordination)
    # The database goes first: Windows refuses to move it while a program uses it.
    try:
        database.rename(backup / "state.db")
    except OSError as error:
        backup.rmdir()
        raise SystemExit(f"ERROR: the database is in use; nothing changed ({error})")
    for suffix in ("-wal", "-shm"):
        rest = coordination / f"state.db{suffix}"
        if rest.exists():
            rest.rename(backup / rest.name)
    return finish(coordination, backup)


def new_backup(coordination: Path) -> Path:
    backup = coordination / f"v2-backup-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"
    backup.mkdir()
    return backup


def is_marked(coordination: Path) -> bool:
    owner = coordination / ".lock" / "owner"
    return owner.is_file() and owner.read_bytes() == b"kommunai-v2\n"


def finish(coordination: Path, backup: Path) -> Path:
    db = sqlite3.connect(backup / "state.db")
    task_ids = [row[0] for row in db.execute("SELECT task_id FROM tasks")]
    db.close()
    for task_id in task_ids:
        view = coordination / "tasks" / f"{task_id}.md"
        if view.exists():
            view.rename(backup / view.name)
    script = coordination / "pair.sh"
    if script.exists() and not (backup / "pair.sh").exists():
        script.rename(backup / "pair.sh")
    shutil.copyfile(OLD_SCRIPT, coordination / "pair.sh")
    # Last step: until here the old script cannot give out its lock.
    if is_marked(coordination):
        (coordination / ".lock").rename(backup / ".lock")
    return backup


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(f"ROLLED_BACK, new files kept in {roll_back(Path(sys.argv[1])).name}")
