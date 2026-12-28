"""Windows process supervision for KommunAI (I12).

This module implements the process layer described in ``docs/contract.md``
sections 6.2.2 and 7.2.  It is deliberately limited to Windows and to the
Python standard library (``ctypes`` plus small helpers from ``subprocess``).

Every child process is created in this exact order:

1. an inner Job Object with ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` is created;
2. the child is created with ``CREATE_SUSPENDED`` so it cannot run (or spawn
   grandchildren) before it is owned;
3. the suspended child is assigned to the inner Job Object and, for review
   runs, ``spec.on_start(ProcessStartInfo(pid, started_at_iso))`` is called;
4. only after steps 1-3 succeeded is the primary thread resumed.

If any of steps 1-3 fails, ``ResumeThread`` is never called, the suspended
child is terminated and a ``ProcessResult`` with
``termination_reason == "CRASHED"`` is returned.  The child can therefore
never run without its PID having been recorded by the caller.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .types import ProcessResult, ProcessSpec, ProcessStartInfo

_IS_WINDOWS = sys.platform == "win32"

# Win32 constants used by this module.
CREATE_SUSPENDED = 0x00000004
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x00000100
HANDLE_FLAG_INHERIT = 0x00000001
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
ERROR_HANDLE_EOF = 38
ERROR_BROKEN_PIPE = 109
ERROR_PIPE_NOT_CONNECTED = 233
ERROR_NO_DATA = 232

# Flags shared by every CreateProcessW call.  CREATE_NO_WINDOW keeps the
# child from sharing the console the user types confirmations into.
_CREATE_FLAGS = (
    CREATE_SUSPENDED
    | CREATE_UNICODE_ENVIRONMENT
    | EXTENDED_STARTUPINFO_PRESENT
    | CREATE_NO_WINDOW
)

# Combined stdout+stderr cap.  A process that crosses it is stopped and its
# output is discarded so that a truncated report can never be accepted.
_MAX_OUTPUT_BYTES = 64 * 1024 * 1024

# How often a running child is checked for cancellation.
_CANCEL_POLL_MS = 100
# How long cleanup waits for a killed process and its readers.
_CLEANUP_WAIT_MS = 5000

# Basic Windows types.  They are declared locally so the module can still be
# imported (but not used) on a non-Windows interpreter.
_DWORD = ctypes.c_uint32
_BOOL = ctypes.c_int
_HANDLE = ctypes.c_void_p
_ULONG_PTR = ctypes.c_size_t
_SIZE_T = ctypes.c_size_t


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", _DWORD),
        ("dwHighDateTime", _DWORD),
    ]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", _DWORD),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", _DWORD),
        ("dwY", _DWORD),
        ("dwXSize", _DWORD),
        ("dwYSize", _DWORD),
        ("dwXCountChars", _DWORD),
        ("dwYCountChars", _DWORD),
        ("dwFillAttribute", _DWORD),
        ("dwFlags", _DWORD),
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", _HANDLE),
        ("hStdOutput", _HANDLE),
        ("hStdError", _HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", _HANDLE),
        ("hThread", _HANDLE),
        ("dwProcessId", _DWORD),
        ("dwThreadId", _DWORD),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", _STARTUPINFOW),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", _DWORD),
        ("MinimumWorkingSetSize", _SIZE_T),
        ("MaximumWorkingSetSize", _SIZE_T),
        ("ActiveProcessLimit", _DWORD),
        ("Affinity", _ULONG_PTR),
        ("PriorityClass", _DWORD),
        ("SchedulingClass", _DWORD),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", _SIZE_T),
        ("JobMemoryLimit", _SIZE_T),
        ("PeakProcessMemoryUsed", _SIZE_T),
        ("PeakJobMemoryUsed", _SIZE_T),
    ]


if _IS_WINDOWS:
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:  # pragma: no cover - the public API refuses non-Windows platforms
    _kernel32 = None


def _configure_kernel32() -> None:
    """Declare the Win32 signatures used by this module."""

    kernel32 = _kernel32
    assert kernel32 is not None

    kernel32.CreateJobObjectW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    kernel32.CreateJobObjectW.restype = _HANDLE

    kernel32.SetInformationJobObject.argtypes = [
        _HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        _DWORD,
    ]
    kernel32.SetInformationJobObject.restype = _BOOL

    kernel32.AssignProcessToJobObject.argtypes = [_HANDLE, _HANDLE]
    kernel32.AssignProcessToJobObject.restype = _BOOL

    kernel32.TerminateJobObject.argtypes = [_HANDLE, ctypes.c_uint32]
    kernel32.TerminateJobObject.restype = _BOOL

    kernel32.CreatePipe.argtypes = [
        ctypes.POINTER(_HANDLE),
        ctypes.POINTER(_HANDLE),
        ctypes.c_void_p,
        _DWORD,
    ]
    kernel32.CreatePipe.restype = _BOOL

    kernel32.SetHandleInformation.argtypes = [_HANDLE, _DWORD, _DWORD]
    kernel32.SetHandleInformation.restype = _BOOL

    kernel32.CreateProcessW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        _BOOL,
        _DWORD,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(_STARTUPINFOEXW),
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = _BOOL

    kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        _DWORD,
        _DWORD,
        ctypes.POINTER(_SIZE_T),
    ]
    kernel32.InitializeProcThreadAttributeList.restype = _BOOL

    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        _DWORD,
        _ULONG_PTR,
        ctypes.c_void_p,
        _SIZE_T,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.UpdateProcThreadAttribute.restype = _BOOL

    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.DeleteProcThreadAttributeList.restype = None

    kernel32.ResumeThread.argtypes = [_HANDLE]
    kernel32.ResumeThread.restype = _DWORD

    kernel32.WaitForSingleObject.argtypes = [_HANDLE, _DWORD]
    kernel32.WaitForSingleObject.restype = _DWORD

    kernel32.GetExitCodeProcess.argtypes = [_HANDLE, ctypes.POINTER(_DWORD)]
    kernel32.GetExitCodeProcess.restype = _BOOL

    kernel32.GetProcessTimes.argtypes = [
        _HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    kernel32.GetProcessTimes.restype = _BOOL

    kernel32.TerminateProcess.argtypes = [_HANDLE, ctypes.c_uint32]
    kernel32.TerminateProcess.restype = _BOOL

    kernel32.CloseHandle.argtypes = [_HANDLE]
    kernel32.CloseHandle.restype = _BOOL

    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = _HANDLE

    kernel32.ReadFile.argtypes = [
        _HANDLE,
        ctypes.c_void_p,
        _DWORD,
        ctypes.POINTER(_DWORD),
        ctypes.c_void_p,
    ]
    kernel32.ReadFile.restype = _BOOL

    kernel32.WriteFile.argtypes = [
        _HANDLE,
        ctypes.c_void_p,
        _DWORD,
        ctypes.POINTER(_DWORD),
        ctypes.c_void_p,
    ]
    kernel32.WriteFile.restype = _BOOL


if _IS_WINDOWS:
    _configure_kernel32()


class JobHandle:
    """Guard for a kill-on-close Job Object created by :func:`enter_outer_job`.

    Keep the guard alive for the whole lifetime of the runner process.  The
    operating system closes the handle when the runner exits, which terminates
    every process still associated with the job.  Calling :meth:`close` while
    the current process is still a member has the same effect and therefore
    terminates the current process as well.
    """

    def __init__(self, handle: int) -> None:
        self._handle = handle

    @property
    def handle(self) -> int:
        """Raw Win32 job handle (0 after close)."""

        return self._handle

    def close(self) -> None:
        """Close the job handle; remaining job members are terminated."""

        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = 0

    def terminate(self, exit_code: int = 1) -> None:
        """Terminate all processes currently associated with the job."""

        if self._handle:
            _kernel32.TerminateJobObject(self._handle, exit_code)


def enter_outer_job() -> JobHandle:
    """Put the current runner process into a kill-on-close Job Object.

    ``kommunai review`` and ``kommunai check`` call this once, before the first
    agent is started.  Because every child created afterwards inherits the
    outer job, even a child that is still ``CREATE_SUSPENDED`` and has not been
    assigned to its inner job yet is terminated by the operating system if the
    runner is forcibly killed.

    Returns:
        A :class:`JobHandle` that must be kept alive until the runner exits.

    Raises:
        RuntimeError: on a non-Windows platform.
        OSError: if the job object cannot be created or the current process
            cannot be assigned to it.
    """

    _require_windows()
    job = _create_kill_on_close_job()
    current_process = _kernel32.GetCurrentProcess()
    if not _kernel32.AssignProcessToJobObject(job, current_process):
        error = ctypes.get_last_error()
        _close_handle(job)
        raise ctypes.WinError(error)
    return JobHandle(job)


class _HandleList:
    """``PROC_THREAD_ATTRIBUTE_HANDLE_LIST`` guard for ``CreateProcessW``.

    ``bInheritHandles`` copies every inheritable handle of the calling
    process.  When two ``run_process`` calls overlap, the second child would
    otherwise inherit the first child's pipe ends and keep its readers from
    seeing EOF until the longer child exits.  Listing the three child ends
    narrows inheritance to exactly those handles.

    Args:
        handles: Values of the handles the child is allowed to inherit.  They
            must already be marked inheritable.

    Raises:
        OSError: if the attribute list cannot be built.
    """

    def __init__(self, handles: list[int]) -> None:
        self._buffer: ctypes.Array | None = None
        self._handles: ctypes.Array | None = None
        self._initialized = False

        size = _SIZE_T(0)
        # The first call only reports the size the opaque buffer needs.
        _kernel32.InitializeProcThreadAttributeList(
            None, 1, 0, ctypes.byref(size)
        )
        if not size.value:
            raise ctypes.WinError(ctypes.get_last_error())

        buffer = ctypes.create_string_buffer(size.value)
        if not _kernel32.InitializeProcThreadAttributeList(
            ctypes.cast(buffer, ctypes.c_void_p), 1, 0, ctypes.byref(size)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        self._buffer = buffer
        self._initialized = True

        handle_array = (_HANDLE * len(handles))(*handles)
        self._handles = handle_array
        if not _kernel32.UpdateProcThreadAttribute(
            ctypes.cast(buffer, ctypes.c_void_p),
            0,
            PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
            ctypes.cast(handle_array, ctypes.c_void_p),
            ctypes.sizeof(handle_array),
            None,
            None,
        ):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    @property
    def address(self) -> int:
        """Raw pointer usable as ``STARTUPINFOEXW.lpAttributeList``."""

        assert self._buffer is not None
        return int(ctypes.cast(self._buffer, ctypes.c_void_p).value or 0)

    def close(self) -> None:
        """Release the attribute list (safe to call more than once)."""

        if self._initialized and self._buffer is not None:
            _kernel32.DeleteProcThreadAttributeList(
                ctypes.cast(self._buffer, ctypes.c_void_p)
            )
            self._initialized = False


def run_process(spec: ProcessSpec) -> ProcessResult:
    """Run one child process tree under the contract's four-step sequence.

    Args:
        spec: Command, working directory, environment, timeout, optional stdin
            and the optional ``on_start`` / ``cancel_event`` hooks.

    Returns:
        A :class:`ProcessResult` with the full stdout, stderr, duration, exit
        code and termination reason.  A child that never ran because setup or
        ``on_start`` failed yields ``termination_reason == "CRASHED"`` and
        ``exit_code == -1``.

    The child environment is ``os.environ`` updated case-insensitively with
    ``spec.env``.  ``empty_output`` is true only when **stdout** is blank;
    stderr is still decoded, stored and reported, but a warning written there
    does not hide an empty answer (contract §5.2 reads the answer from
    stdout).

    Raises:
        RuntimeError: on a non-Windows platform.
        ValueError: if ``spec.argv`` is empty.  This is the only validation
            performed before the launch sequence.  An environment entry that
            cannot be represented in a Windows environment block (empty name,
            ``=`` in the name, NUL in name or value) does **not** raise here:
            it aborts the launch and returns
            ``termination_reason == "CRASHED"``, ``exit_code == -1`` and the
            ``ValueError`` text in ``stderr``.
    """

    _require_windows()
    if not spec.argv:
        raise ValueError("ProcessSpec.argv must contain at least one element")

    state = _RunState()
    run_started = time.monotonic()

    try:
        state.stdin_read, state.stdin_write = _create_pipe_pair()
        state.stdout_read, state.stdout_write = _create_pipe_pair()
        state.stderr_read, state.stderr_write = _create_pipe_pair()

        # Child ends must be inheritable; parent ends must not be.
        _set_inheritable(state.stdin_read, True)
        _set_inheritable(state.stdin_write, False)
        _set_inheritable(state.stdout_read, False)
        _set_inheritable(state.stdout_write, True)
        _set_inheritable(state.stderr_read, False)
        _set_inheritable(state.stderr_write, True)

        state.job = _create_kill_on_close_job()

        startup = _STARTUPINFOEXW()
        startup.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        startup.StartupInfo.hStdInput = state.stdin_read
        startup.StartupInfo.hStdOutput = state.stdout_write
        startup.StartupInfo.hStdError = state.stderr_write

        command_line = ctypes.create_unicode_buffer(
            subprocess.list2cmdline([str(part) for part in spec.argv])
        )
        environment = _build_environment_block(spec.env)
        process_info = _PROCESS_INFORMATION()

        # Only the three child pipe ends may be inherited.  Without this list
        # a concurrently created child would also inherit the pipe ends of a
        # sibling run and delay that run's readers until the longer child
        # exits.
        attribute_list = _HandleList(
            [state.stdin_read, state.stdout_write, state.stderr_write]
        )
        create_error = 0
        try:
            startup.lpAttributeList = attribute_list.address

            # Step 2: create the child suspended.
            created = _kernel32.CreateProcessW(
                None,
                ctypes.cast(command_line, ctypes.c_wchar_p),
                None,
                None,
                True,
                _CREATE_FLAGS,
                ctypes.cast(environment, ctypes.c_void_p),
                str(Path(spec.cwd)),
                ctypes.byref(startup),
                ctypes.byref(process_info),
            )
            if not created:
                create_error = ctypes.get_last_error()
        finally:
            attribute_list.close()
        if not created:
            raise ctypes.WinError(create_error)

        state.process = _handle_value(process_info.hProcess)
        state.thread = _handle_value(process_info.hThread)
        state.pid = int(process_info.dwProcessId)
        state.started_at_iso = _process_started_at_iso(state.process)

        # Step 3: assign to the inner job, then record the PID.
        if not _kernel32.AssignProcessToJobObject(state.job, state.process):
            raise ctypes.WinError(ctypes.get_last_error())

        if spec.on_start is not None:
            spec.on_start(
                ProcessStartInfo(
                    pid=state.pid,
                    started_at_iso=state.started_at_iso,
                )
            )

        # The child owns its ends now; close the parent copies.
        _close_handle(state.stdin_read)
        state.stdin_read = 0
        _close_handle(state.stdout_write)
        state.stdout_write = 0
        _close_handle(state.stderr_write)
        state.stderr_write = 0

        state.stdout_thread = threading.Thread(
            target=_read_all,
            args=(
                state.stdout_read,
                state.stdout_chunks,
                state.read_errors,
                "stdout",
                state.output_budget,
            ),
            name="kommunai-stdout",
            daemon=True,
        )
        state.stderr_thread = threading.Thread(
            target=_read_all,
            args=(
                state.stderr_read,
                state.stderr_chunks,
                state.read_errors,
                "stderr",
                state.output_budget,
            ),
            name="kommunai-stderr",
            daemon=True,
        )
        # A thread that never started must never be joined, and a failure to
        # start one still has to close every handle: cleanup() only joins the
        # threads recorded here.
        state.start_thread(state.stdout_thread)
        state.start_thread(state.stderr_thread)

        if spec.stdin_text is None:
            _close_handle(state.stdin_write)
            state.stdin_write = 0
        else:
            stdin_data = spec.stdin_text.encode("utf-8")
            state.stdin_thread = threading.Thread(
                target=_write_all,
                args=(state.stdin_write, stdin_data, state.read_errors, "stdin"),
                name="kommunai-stdin",
                daemon=True,
            )
            state.start_thread(state.stdin_thread)
            # The writer thread owns and closes the handle.
            state.stdin_write = 0

        if spec.cancel_event is not None and spec.cancel_event.is_set():
            # Cancelled during on_start: the child is still suspended.
            state.reason = "CANCELLED"
            state.finished_at = time.monotonic()
            _kill_tree(state.pid, state.job, state.process)
        else:
            # Step 4: only now may the child execute its first instruction.
            state.resumed_at = time.monotonic()
            previous_suspend_count = _kernel32.ResumeThread(state.thread)
            if previous_suspend_count == WAIT_FAILED:
                raise ctypes.WinError(ctypes.get_last_error())
            _close_handle(state.thread)
            state.thread = 0

            state.reason = _wait_for_exit(
                state.process,
                spec.timeout_sec,
                spec.cancel_event,
                state.output_budget,
            )
            state.finished_at = time.monotonic()
            if state.reason is None and state.output_budget.exceeded:
                # The reader crossed the cap right after the child exited.
                state.reason = "OUTPUT_LIMIT"
            if state.reason == "TIMEOUT":
                state.timed_out = True
                _kill_tree(state.pid, state.job, state.process)
            elif state.reason in ("CANCELLED", "OUTPUT_LIMIT"):
                _kill_tree(state.pid, state.job, state.process)
            else:
                state.reason = None

        state.exit_code = _get_exit_code(state.process)

    except Exception as exc:  # noqa: BLE001 - cleanup must run for any error
        state.launch_error = exc
        state.finished_at = time.monotonic()
    finally:
        state.cleanup()

    stdout = _decode(state.stdout_chunks)
    stderr = _decode(state.stderr_chunks)

    if state.launch_error is not None:
        detail = _describe_exception(state.launch_error)
        stderr = f"{stderr}\n{detail}".strip() if stderr else detail
        if state.read_errors:
            stderr = f"{stderr}\n" + "\n".join(state.read_errors)
        exit_code = -1
        termination_reason = "CRASHED"
    elif state.output_budget.exceeded:
        # Never expose a partial answer: a truncated report is not valid.
        stdout = ""
        exit_code = -1
        detail = (
            f"output limit exceeded ({_MAX_OUTPUT_BYTES} bytes); "
            "process tree stopped"
        )
        if state.timed_out:
            # A timeout may land in the same wait as the limit.  The contract
            # checks ``timed_out`` before the reason (section 5.2), so a
            # CRASHED result here would contradict it.
            termination_reason = "TIMEOUT"
            stderr = f"{detail}; timeout expired"
        elif state.reason == "CANCELLED":
            # Cancellation may land in the same wait as the limit.  Cancelled
            # work stays cancelled; only the partial output is discarded.
            termination_reason = "CANCELLED"
            stderr = f"{detail}; cancelled"
        else:
            # "OUTPUT_LIMIT" is internal only; the contract's reason is
            # CRASHED and the cause is carried by the stderr text above.
            termination_reason = "CRASHED"
            stderr = detail
    else:
        if state.read_errors:
            extra = "\n".join(state.read_errors)
            stderr = f"{stderr}\n{extra}".strip() if stderr else extra
        exit_code = state.exit_code
        if state.reason is not None:
            termination_reason = state.reason
        elif exit_code == 0:
            termination_reason = "COMPLETED"
        else:
            termination_reason = "NON_ZERO_EXIT"

    duration_reference = (
        state.resumed_at if state.resumed_at is not None else run_started
    )
    duration_end = (
        state.finished_at if state.finished_at is not None else time.monotonic()
    )
    duration_ms = max(0, int(round((duration_end - duration_reference) * 1000)))

    return ProcessResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        duration_ms=duration_ms,
        timed_out=state.timed_out,
        termination_reason=termination_reason,
        # The review report is read from stdout, so a warning on stderr must
        # not turn an empty answer into a non-empty one (contract §5.2).
        empty_output=(stdout.strip() == ""),
        pid=state.pid,
        started_at_iso=state.started_at_iso,
    )


class _OutputBudget:
    """Combined stdout/stderr byte budget shared by the two readers."""

    def __init__(self, limit: int) -> None:
        self._limit = max(0, int(limit))
        self._total = 0
        self._lock = threading.Lock()
        self.exceeded = False

    def add(self, size: int) -> bool:
        """Count ``size`` bytes and return False once the limit is crossed."""

        with self._lock:
            if self.exceeded:
                return False
            if self._total + size > self._limit:
                self.exceeded = True
                return False
            self._total += size
            return True


class _RunState:
    """Mutable state shared by the launch sequence and the cleanup path."""

    def __init__(self) -> None:
        self.job = 0
        self.process = 0
        self.thread = 0
        self.stdin_read = 0
        self.stdin_write = 0
        self.stdout_read = 0
        self.stdout_write = 0
        self.stderr_read = 0
        self.stderr_write = 0
        self.pid: int | None = None
        self.started_at_iso: str | None = None
        self.resumed_at: float | None = None
        self.finished_at: float | None = None
        self.exit_code = -1
        self.timed_out = False
        self.reason: str | None = None
        self.launch_error: BaseException | None = None
        self.stdout_chunks: list[bytes] = []
        self.stderr_chunks: list[bytes] = []
        self.read_errors: list[str] = []
        self.output_budget = _OutputBudget(_MAX_OUTPUT_BYTES)
        self.stdout_thread: threading.Thread | None = None
        self.stderr_thread: threading.Thread | None = None
        self.stdin_thread: threading.Thread | None = None
        self.threads_started: list[threading.Thread] = []

    def start_thread(self, thread: threading.Thread) -> None:
        """Start ``thread`` and remember that it may be joined later.

        Only threads recorded here are joined during cleanup; a thread whose
        ``start()`` raised cannot be joined at all.
        """

        thread.start()
        self.threads_started.append(thread)

    def cleanup(self) -> None:
        """Terminate leftovers, close handles and drain the output readers."""

        # Every step runs even if an earlier one fails, so a broken launch
        # still releases all handles instead of leaking them.
        for step in (
            self._terminate_child,
            self._terminate_job,
            self._close_child_pipe_ends,
            self._drain_readers,
            self._release_stdin,
            self._release_process_handles,
        ):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - cleanup never raises
                self.read_errors.append(
                    f"cleanup step {step.__name__} failed: "
                    f"{_describe_exception(exc)}"
                )

    def _terminate_child(self) -> None:
        """Make sure the direct child is dead.

        On a normal exit this is a no-op; on a failed launch the child is
        still suspended and is killed here without ever having run.
        """

        if not self.process:
            return
        if _kernel32.WaitForSingleObject(self.process, 0) == WAIT_TIMEOUT:
            _kernel32.TerminateProcess(self.process, 1)
            _kernel32.WaitForSingleObject(self.process, _CLEANUP_WAIT_MS)

    def _terminate_job(self) -> None:
        """Kill every remaining process of the inner job, then close it."""

        if not self.job:
            return
        _kernel32.TerminateJobObject(self.job, 1)
        _close_handle(self.job)
        self.job = 0

    def _close_child_pipe_ends(self) -> None:
        """Close the parent copies of the child's pipe ends."""

        for attribute in ("stdin_read", "stdout_write", "stderr_write"):
            handle = getattr(self, attribute)
            if handle:
                _close_handle(handle)
                setattr(self, attribute, 0)

    def _drain_readers(self) -> None:
        """Close or join the stdout/stderr readers.

        Job termination closed every inherited write end, so a started reader
        sees EOF and its handle can be closed.  A reader that never started
        holds no handle of its own, so its read end is simply closed here.
        """

        self._join_reader(self.stdout_thread, "stdout_read")
        self._join_reader(self.stderr_thread, "stderr_read")

    def _release_stdin(self) -> None:
        """Close our stdin write end unless the writer thread owns it."""

        if self.stdin_write:
            _close_handle(self.stdin_write)
            self.stdin_write = 0
        self._join_thread(self.stdin_thread)

    def _release_process_handles(self) -> None:
        """Release the process and (unused) primary thread handles."""

        if self.thread:
            _close_handle(self.thread)
            self.thread = 0
        if self.process:
            _close_handle(self.process)
            self.process = 0

    def _join_thread(self, thread: threading.Thread | None) -> None:
        """Join ``thread`` only if it was actually started."""

        if thread is None or thread not in self.threads_started:
            return
        thread.join(timeout=_CLEANUP_WAIT_MS / 1000.0)

    def _join_reader(
        self,
        thread: threading.Thread | None,
        handle_attribute: str,
    ) -> None:
        handle = getattr(self, handle_attribute)
        if handle == 0:
            return
        if thread is not None and thread in self.threads_started:
            thread.join(timeout=_CLEANUP_WAIT_MS / 1000.0)
            if thread.is_alive():
                # Do not close a handle that a blocked ReadFile still uses.
                setattr(self, handle_attribute, 0)
                return
        _close_handle(handle)
        setattr(self, handle_attribute, 0)


def _require_windows() -> None:
    if not _IS_WINDOWS:
        raise RuntimeError(
            "kommunai.process supports Windows (win32) only"
        )


def _handle_value(value: object) -> int:
    if value is None:
        return 0
    if isinstance(value, ctypes.c_void_p):
        return int(value.value or 0)
    return int(value)  # type: ignore[arg-type]


def _close_handle(handle: int) -> None:
    if handle:
        _kernel32.CloseHandle(handle)


def _create_pipe_pair() -> tuple[int, int]:
    read_handle = _HANDLE()
    write_handle = _HANDLE()
    if not _kernel32.CreatePipe(
        ctypes.byref(read_handle),
        ctypes.byref(write_handle),
        None,
        0,
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return _handle_value(read_handle), _handle_value(write_handle)


def _set_inheritable(handle: int, inheritable: bool) -> None:
    flags = HANDLE_FLAG_INHERIT if inheritable else 0
    if not _kernel32.SetHandleInformation(handle, HANDLE_FLAG_INHERIT, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def _create_kill_on_close_job() -> int:
    job = _kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    information = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    information.BasicLimitInformation.LimitFlags = (
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    if not _kernel32.SetInformationJobObject(
        job,
        JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
        ctypes.byref(information),
        ctypes.sizeof(information),
    ):
        error = ctypes.get_last_error()
        _close_handle(job)
        raise ctypes.WinError(error)
    return _handle_value(job)


def _merged_environment(overrides: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Merge ``overrides`` over ``os.environ`` case-insensitively."""

    merged: dict[str, tuple[str, str]] = {}
    for key, value in os.environ.items():
        merged[key.upper()] = (key, value)
    for raw_key, raw_value in overrides.items():
        key = str(raw_key)
        value = str(raw_value)
        if not key or "=" in key or "\x00" in key or "\x00" in value:
            raise ValueError(f"invalid environment entry: {key!r}")
        merged[key.upper()] = (key, value)
    return merged


def _build_environment_block(overrides: dict[str, str]) -> ctypes.Array:
    entries = _merged_environment(overrides)
    ordered = sorted(entries.values(), key=lambda item: item[0].upper())
    text = "".join(f"{key}={value}\x00" for key, value in ordered) + "\x00"
    return ctypes.create_unicode_buffer(text)


def _read_all(
    handle: int,
    chunks: list[bytes],
    errors: list[str],
    stream_name: str,
    budget: _OutputBudget,
) -> None:
    buffer = ctypes.create_string_buffer(65536)
    read = _DWORD()
    while True:
        if not _kernel32.ReadFile(
            handle,
            buffer,
            len(buffer),
            ctypes.byref(read),
            None,
        ):
            error = ctypes.get_last_error()
            if error in (
                ERROR_BROKEN_PIPE,
                ERROR_PIPE_NOT_CONNECTED,
                ERROR_NO_DATA,
                ERROR_HANDLE_EOF,
            ):
                return
            errors.append(
                f"{stream_name} read failed: {ctypes.WinError(error)}"
            )
            return
        if read.value == 0:
            return
        chunk = buffer.raw[: read.value]
        if not budget.add(len(chunk)):
            return
        chunks.append(chunk)


def _write_all(
    handle: int,
    data: bytes,
    errors: list[str],
    stream_name: str,
) -> None:
    written = _DWORD()
    offset = 0
    try:
        while offset < len(data):
            chunk = ctypes.create_string_buffer(data[offset : offset + 65536])
            if not _kernel32.WriteFile(
                handle,
                chunk,
                len(chunk.raw) - 1,
                ctypes.byref(written),
                None,
            ):
                error = ctypes.get_last_error()
                if error not in (
                    ERROR_BROKEN_PIPE,
                    ERROR_PIPE_NOT_CONNECTED,
                    ERROR_NO_DATA,
                ):
                    errors.append(
                        f"{stream_name} write failed: {ctypes.WinError(error)}"
                    )
                return
            if written.value == 0:
                return
            offset += written.value
    finally:
        _close_handle(handle)


def _wait_for_exit(
    process_handle: int,
    timeout_sec: float,
    cancel_event: threading.Event | None,
    output_budget: _OutputBudget,
) -> str | None:
    """Wait for the child or return a termination reason."""

    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while True:
        if output_budget.exceeded:
            return "OUTPUT_LIMIT"
        if cancel_event is not None and cancel_event.is_set():
            return "CANCELLED"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            # A zero-time probe avoids reporting a timeout for a child that
            # exited just as the deadline passed.
            if _kernel32.WaitForSingleObject(process_handle, 0) == WAIT_OBJECT_0:
                return "OUTPUT_LIMIT" if output_budget.exceeded else None
            return "TIMEOUT"
        wait_ms = max(1, min(int(remaining * 1000.0), _CANCEL_POLL_MS))
        result = _kernel32.WaitForSingleObject(process_handle, wait_ms)
        if result == WAIT_OBJECT_0:
            return "OUTPUT_LIMIT" if output_budget.exceeded else None
        if result != WAIT_TIMEOUT:
            raise ctypes.WinError(ctypes.get_last_error())


def _kill_tree(pid: int, job: int, process_handle: int) -> None:
    """Kill the child tree with ``taskkill /F /T`` and the inner Job Object."""

    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        # A hung taskkill must not hang the caller: the Job Object termination
        # below still kills the whole tree.
        pass

    if job:
        _kernel32.TerminateJobObject(job, 1)

    if process_handle:
        _kernel32.WaitForSingleObject(process_handle, _CLEANUP_WAIT_MS)
        if _kernel32.WaitForSingleObject(process_handle, 0) == WAIT_TIMEOUT:
            _kernel32.TerminateProcess(process_handle, 1)
            _kernel32.WaitForSingleObject(process_handle, _CLEANUP_WAIT_MS)


def _get_exit_code(process_handle: int) -> int:
    exit_code = _DWORD()
    if not _kernel32.GetExitCodeProcess(process_handle, ctypes.byref(exit_code)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(exit_code.value)


def _process_started_at_iso(process_handle: int) -> str:
    creation = _FILETIME()
    exit_time = _FILETIME()
    kernel_time = _FILETIME()
    user_time = _FILETIME()
    if not _kernel32.GetProcessTimes(
        process_handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel_time),
        ctypes.byref(user_time),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return _filetime_to_iso(creation)


def _filetime_to_iso(filetime: _FILETIME) -> str:
    value = (int(filetime.dwHighDateTime) << 32) | int(filetime.dwLowDateTime)
    epoch = datetime(1601, 1, 1, tzinfo=timezone.utc)
    moment = epoch + timedelta(microseconds=value // 10)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _decode(chunks: list[bytes]) -> str:
    return b"".join(chunks).decode("utf-8", errors="replace")


def _describe_exception(exc: BaseException) -> str:
    message = str(exc)
    name = type(exc).__name__
    return f"{name}: {message}" if message else name
