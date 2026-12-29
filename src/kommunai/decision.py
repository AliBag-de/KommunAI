"""What the user needs to know to decide about a task."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import subprocess
from typing import Any

from .drivers.base import _git

PARTS = ("done", "look_at", "not_tested")
MAX_CHARS = 600


def brief_error(brief: Any) -> str | None:
    if not isinstance(brief, dict) or set(brief) != set(PARTS):
        missing = "all of them" if not isinstance(brief, dict) else ", ".join(sorted(set(PARTS) ^ set(brief)))
        return (
            "The user cannot decide without an explanation. Write in the user's language and without technical words: done "
            f"(what they get), look_at (what they should look at or decide, and where), not_tested. Missing: {missing}."
        )
    for name in PARTS:
        value = brief[name]
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_CHARS or not value.isprintable():
            return f"'{name}' must be one line of 1 to {MAX_CHARS} characters."
    return None


def main_sha(root: Path) -> str | None:
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", "refs/heads/main^{commit}").strip()
    except (OSError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=256)
def _contains(root: Path, main: str, commit: str) -> bool:
    try:
        _git(root, "merge-base", "--is-ancestor", commit, main)
        return True
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:
            return False
        raise


def on_main(root: Path, main: str | None, commit: str | None) -> bool | None:
    """None means unknown. Only a clear answer from Git is remembered."""
    if main is None or commit is None:
        return None
    try:
        return _contains(root, main, commit)
    except (OSError, subprocess.SubprocessError):
        return None
