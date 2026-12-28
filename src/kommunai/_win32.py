from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time

PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
STILL_ACTIVE = 259
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102

_ERROR_INVALID_PARAMETER = 87

_PROCESS_ALIVE = "alive"
_PROCESS_ABSENT = "absent"
_PROCESS_UNKNOWN = "unknown"

_EPOCH_AS_FILETIME = 116444736000000000
_HUNDREDS_OF_NANOSECONDS = 10000000


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


def _get_kernel32() -> Any:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE

    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL

    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD

    k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME),
    ]
    k32.GetProcessTimes.restype = wintypes.BOOL

    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL

    k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetConsoleMode.restype = wintypes.BOOL

    k32.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    k32.GetVolumeInformationW.restype = wintypes.BOOL

    return k32


from typing import Any

_KERNEL32: Any | None = None


def _k32() -> Any:
    global _KERNEL32
    if _KERNEL32 is None:
        _KERNEL32 = _get_kernel32()
    return _KERNEL32


def _filetime_to_datetime(ft: FILETIME) -> datetime:
    ticks = (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)
    unix_100ns = ticks - _EPOCH_AS_FILETIME
    seconds, rem = divmod(unix_100ns, _HUNDREDS_OF_NANOSECONDS)
    microseconds = rem // 10
    return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(microsecond=microseconds)


def get_process_start_datetime(pid: int) -> datetime | None:
    """Return UTC start datetime if pid is currently alive on Windows, else None."""
    state, started = _query_process_start(pid)
    if state != _PROCESS_ALIVE:
        return None
    return started


def _query_process_start(pid: int) -> tuple[str, datetime | None]:
    """Return the process state and its UTC start time.

    ``unknown`` means the process could not be queried (for example access
    denied); callers must not treat that as a dead process.
    """
    if sys.platform != "win32" or pid <= 0:
        return _PROCESS_ABSENT, None
    k32 = _k32()
    has_sync = True
    h_proc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
    if not h_proc:
        has_sync = False
        h_proc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        if ctypes.get_last_error() == _ERROR_INVALID_PARAMETER:
            return _PROCESS_ABSENT, None
        return _PROCESS_UNKNOWN, None

    try:
        if has_sync:
            wait_res = k32.WaitForSingleObject(h_proc, 0)
            if wait_res == WAIT_OBJECT_0:
                return _PROCESS_ABSENT, None
            if wait_res != WAIT_TIMEOUT:
                return _PROCESS_UNKNOWN, None
        else:
            exit_code = wintypes.DWORD(0)
            if not k32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code)):
                return _PROCESS_UNKNOWN, None
            if exit_code.value != STILL_ACTIVE:
                return _PROCESS_ABSENT, None

        creation = FILETIME()
        exit_ft = FILETIME()
        kernel_ft = FILETIME()
        user_ft = FILETIME()
        if not k32.GetProcessTimes(
            h_proc,
            ctypes.byref(creation),
            ctypes.byref(exit_ft),
            ctypes.byref(kernel_ft),
            ctypes.byref(user_ft),
        ):
            return _PROCESS_UNKNOWN, None
        return _PROCESS_ALIVE, _filetime_to_datetime(creation)
    finally:
        k32.CloseHandle(h_proc)


def get_process_start_time_iso(pid: int) -> str | None:
    dt = get_process_start_datetime(pid)
    if dt is None:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(value: str) -> tuple[datetime, bool] | None:
    s = value.strip()
    if not s:
        return None
    has_fraction = "." in s
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt, has_fraction


def is_process_alive_and_matching(pid: int | None, expected_started_at: str | None) -> bool:
    """Verify that pid is alive and its OS creation time matches expected_started_at.

    Only a missing process or a different creation time counts as dead.  A
    process that cannot be queried keeps its ownership claim.
    """
    if pid is None or pid <= 0:
        return False
    state, actual_dt = _query_process_start(pid)
    if state == _PROCESS_ABSENT:
        return False
    if state == _PROCESS_UNKNOWN or actual_dt is None:
        return True
    if expected_started_at is None:
        return True
    parsed = _parse_iso_utc(expected_started_at)
    if parsed is None:
        return actual_dt.strftime("%Y-%m-%dT%H:%M:%SZ") == expected_started_at.strip()
    expected_dt, has_fraction = parsed
    if has_fraction:
        return abs((actual_dt - expected_dt).total_seconds()) < 0.05
    return int(actual_dt.timestamp()) == int(expected_dt.timestamp())


def is_pid_alive_not_newer_than(pid: int | None, claimed_at_iso: str | None) -> bool:
    """Check if claiming_pid for a SENDING notification is still alive (not reused later)."""
    if pid is None or pid <= 0:
        return False
    actual_dt = get_process_start_datetime(pid)
    if actual_dt is None:
        return False
    if not claimed_at_iso:
        return True
    parsed = _parse_iso_utc(claimed_at_iso)
    if parsed is None:
        return True
    claimed_dt, _ = parsed
    # Process creation time cannot be significantly after the claim timestamp.
    return int(actual_dt.timestamp()) <= int(claimed_dt.timestamp()) + 2


def terminate_orphan_process_tree(pid: int | None, expected_started_at: str | None) -> bool:
    """Force-kill an orphan child tree if still alive and matching start time."""
    if pid is None or pid <= 0:
        return True
    if not is_process_alive_and_matching(pid, expected_started_at):
        return True

    tree_killed = False
    try:
        completed = subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            timeout=15.0,
            check=False,
        )
        tree_killed = completed.returncode == 0
    except Exception:
        tree_killed = False

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if not is_process_alive_and_matching(pid, expected_started_at):
            return tree_killed
        time.sleep(0.05)

    # Direct fallback via Win32 TerminateProcess if taskkill did not finish it.
    if sys.platform == "win32" and is_process_alive_and_matching(pid, expected_started_at):
        k32 = _k32()
        h_proc = k32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
        if h_proc:
            try:
                k32.TerminateProcess(h_proc, 1)
                k32.WaitForSingleObject(h_proc, 2000)
            finally:
                k32.CloseHandle(h_proc)

    if not tree_killed:
        # Only the root may have been stopped; the tree is not verified dead.
        return False
    return not is_process_alive_and_matching(pid, expected_started_at)


def is_cloud_synced_path(path: Path) -> bool:
    """Detect Google Drive or cloud-synced directories (Rule 25)."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path

    lowered_parts = [part.lower() for part in resolved.parts]
    forbidden_markers = ("google drive", "googledrive", "my drive", "shared drives")
    for part in lowered_parts:
        if part in forbidden_markers:
            return True

    if sys.platform == "win32":
        drive = resolved.drive
        if drive:
            root = drive + os.sep
            fs_name = ctypes.create_unicode_buffer(64)
            ok = _k32().GetVolumeInformationW(
                root,
                None,
                0,
                None,
                None,
                None,
                fs_name,
                len(fs_name),
            )
            if ok and "googledrive" in fs_name.value.lower().replace(" ", ""):
                return True
    return False


def _is_valid_console_stream(stream: Any) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import msvcrt

        fileno = stream.fileno()
        handle = msvcrt.get_osfhandle(fileno)
        mode = wintypes.DWORD(0)
        return bool(_k32().GetConsoleMode(wintypes.HANDLE(handle), ctypes.byref(mode)))
    except Exception:
        return False


def interactive_console_confirm(prompt_description: str, timeout_sec: float = 120.0) -> bool:
    """Prompt interactive user via TTY or Windows CONIN$/CONOUT$ with a random code."""
    code = secrets.token_hex(3).upper()
    prompt_text = (
        f"CONFIRM [{prompt_description}]: Enter verification code '{code}' "
        f"within {int(timeout_sec)}s: "
    )

    in_stream: Any = None
    out_stream: Any = None
    close_in = False
    close_out = False

    try:
        if sys.stdin is not None and not sys.stdin.closed and sys.stdin.isatty():
            in_stream = sys.stdin
            if sys.stderr is not None and not sys.stderr.closed and sys.stderr.isatty():
                out_stream = sys.stderr
            else:
                try:
                    conout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
                    if _is_valid_console_stream(conout):
                        out_stream = conout
                        close_out = True
                    else:
                        conout.close()
                        out_stream = sys.stderr
                except OSError:
                    out_stream = sys.stderr
        elif sys.platform == "win32":
            try:
                conin = open("CONIN$", "r", encoding="utf-8")
                conout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
            except OSError:
                return False
            if not (_is_valid_console_stream(conin) and _is_valid_console_stream(conout)):
                conin.close()
                conout.close()
                return False
            in_stream = conin
            out_stream = conout
            close_in = True
            close_out = True
        else:
            return False

        if in_stream is None or out_stream is None:
            return False

        out_stream.write(prompt_text)
        out_stream.flush()

        result_q: queue.Queue[str | None] = queue.Queue(maxsize=1)

        def _reader() -> None:
            try:
                line = in_stream.readline()
                result_q.put(line)
            except Exception:
                result_q.put(None)

        reader_thread = threading.Thread(target=_reader, daemon=True)
        reader_thread.start()

        try:
            answer = result_q.get(timeout=timeout_sec)
        except queue.Empty:
            try:
                print(file=out_stream, flush=True)
            except Exception:
                pass
            return False

        if not answer:
            return False
        return answer.strip().upper() == code
    except Exception:
        return False
    finally:
        if close_in and in_stream is not None and not reader_thread_alive_safe(locals().get("reader_thread")):
            try:
                in_stream.close()
            except Exception:
                pass
        if close_out and out_stream is not None:
            try:
                out_stream.close()
            except Exception:
                pass


def reader_thread_alive_safe(thread: Any) -> bool:
    if thread is None:
        return False
    return bool(thread.is_alive())
