"""Start `kommunai` commands in their own process and see later whether they still run."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Iterator

from ._win32 import get_process_start_time_iso, is_process_alive_and_matching


def job_log(root: Path, *identity: str) -> Path:
    # Task ids differ by case, Windows file names do not; so the id is part of the hash.
    key = hashlib.sha256("\n".join((os.path.normcase(str(root)), *identity)).encode("utf-8")).hexdigest()[:24]
    return Path(tempfile.gettempdir()) / "kommunai-mcp" / f"{key}.log"


def record_job(log: Path, pid: int) -> None:
    """Let any program, also one started later, see a job that has not claimed its work yet."""
    record = {"pid": pid, "started_at": get_process_start_time_iso(pid)}
    log.parent.mkdir(parents=True, exist_ok=True)
    log.with_suffix(".pid").write_text(json.dumps(record), encoding="utf-8")


def job_alive(log: Path) -> bool:
    try:
        record = json.loads(log.with_suffix(".pid").read_text("utf-8"))
        return is_process_alive_and_matching(record["pid"], record["started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


@contextmanager
def exclusive(log: Path, wait: bool = True) -> Iterator[None]:
    """One program at a time, across processes. Without wait a taken lock raises OSError at once."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.with_suffix(".lock").open("a+b") as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def job_error(log: Path, fallback: bool = True) -> tuple[int | None, str | None]:
    """Exit code and text of the last error in the log; with fallback also its raw end."""
    try:
        lines = log.read_text("utf-8", "replace").split("\n")
    except OSError:
        return None, "The review process is not running." if fallback else None
    for line in reversed(lines):
        try:
            envelope = json.loads(line)
        except ValueError:
            continue
        if isinstance(envelope, dict) and envelope.get("error"):
            return envelope.get("exit_code"), str(envelope["error"])
        if isinstance(envelope, dict) and envelope.get("ok") and not fallback:
            return None, None
    tail = " ".join(line.strip() for line in lines if line.strip())[-500:]
    return None, tail or "The process ended without a result."


def start_job(root: Path, log: Path, *command: str) -> None:
    """Start `kommunai <command>` apart from the streams and the window of this process."""
    # -P and the explicit path keep a kommunai/ folder in the project from being imported.
    package_parent = str(Path(__file__).resolve().parents[1])
    code = "import sys; sys.path.insert(0, sys.argv.pop(1)); from kommunai.cli import main; sys.exit(main())"
    argv = [sys.executable, "-P", "-c", code, package_parent, "--root", str(root), "--json", *command]
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    with log.open("wb") as out:
        def start(extra: int) -> subprocess.Popen[bytes]:
            return subprocess.Popen(
                argv, cwd=str(root), stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, creationflags=flags | extra,
            )

        try:
            # Outlive the client when its job object allows that.
            process = start(subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except PermissionError:
            process = start(0)
    try:
        record_job(log, process.pid)
    except OSError:
        pass  # The job runs; a review becomes visible when it claims its work in the database.
