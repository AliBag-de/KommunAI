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
    timed = ("tests.test_process.", "tests.test_tools.")
    priority = [name for name in tests if name.endswith(".test_check_priority")]
    rest = [name for name in tests if not name.startswith(timed) and name not in priority]
    groups = [priority] + [rest[i::5] for i in range(5)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(run, filter(bool, groups)))
        # No Git-heavy core workers while the process deadlines are running.
        groups = [[name for name in tests if name.startswith(prefix)] for prefix in timed]
        codes.extend(pool.map(run, filter(bool, groups)))
    print(f"{len(tests)} tests in {time.monotonic() - start:.2f}s")
    return int(any(codes) or not tests)


if __name__ == "__main__":
    sys.exit(main())
