"""Run independent unittest groups in separate Windows processes."""
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def run(group):
    result = subprocess.run([sys.executable, "-B", "-m", "unittest", *group],
                            capture_output=True)
    sys.stderr.buffer.write(result.stdout + result.stderr)
    return result.returncode


def main():
    start = time.monotonic()
    tests = list(names(unittest.defaultTestLoader.discover("tests", top_level_dir=".")))
    core = [name for name in tests if name.startswith("tests.test_core.")]
    # Each priority case runs five isolated Git checks. Give it a separate worker.
    priority = [name for name in core if name.endswith(".test_check_priority")]
    rest = [name for name in core if name not in priority]
    groups = [priority] + [rest[i::6] for i in range(6)]
    other = [name for name in tests if name not in core]
    # Keep CLI, process and helper tests together to limit simultaneous processes.
    groups.append(other)
    with ThreadPoolExecutor(len(groups)) as pool:
        codes = list(pool.map(run, filter(bool, groups)))
    print(f"{len(tests)} tests in {time.monotonic() - start:.2f}s")
    return int(any(codes) or not tests)


if __name__ == "__main__":
    sys.exit(main())
