"""Disposable Windows runner for the pre-assignment crash window."""
import ctypes
import os
import sys
import time
from pathlib import Path

from kommunai import process
from kommunai.types import ProcessSpec


def main(root):
    outer = process.enter_outer_job()
    get_pid = ctypes.WinDLL("kernel32").GetProcessId
    get_pid.argtypes = [ctypes.c_void_p]
    get_pid.restype = ctypes.c_ulong

    def pause(job, child):
        pid = get_pid(child)
        if not pid:
            raise ctypes.WinError()
        pending = root / "pending"
        pending.write_text(str(pid), encoding="ascii")
        pending.rename(root / "child.pid")
        time.sleep(20)
        raise TimeoutError("parent did not stop runner")

    # Cover both a cached function and a call through a kernel32 DLL object.
    name = "AssignProcessToJobObject"
    setattr(ctypes.windll.kernel32, name, pause)
    for key, value in list(vars(process).items()):
        if isinstance(value, ctypes.WinDLL):
            setattr(value, name, pause)
        elif getattr(value, "__name__", None) == name:
            setattr(process, key, pause)

    process.run_process(ProcessSpec(
        [sys.executable, "-B", "-c", "open('ran','w').close()"],
        root, dict(os.environ), 5))
    raise RuntimeError("runner should have been terminated")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
