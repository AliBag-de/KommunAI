"""Agent drivers (I03): one read-only, one-shot driver per supported CLI."""

from __future__ import annotations

from .agents import AgyDriver, ClaudeDriver, CodexDriver, DshDriver, GeminiDriver
from .base import CliDriver

__all__ = [
    "AgyDriver",
    "ClaudeDriver",
    "CliDriver",
    "CodexDriver",
    "DshDriver",
    "GeminiDriver",
    "get_default_drivers",
]


def get_default_drivers() -> dict[str, CliDriver]:
    """Return a new driver instance for every supported agent, keyed by agent id."""
    drivers = (ClaudeDriver(), CodexDriver(), GeminiDriver(), AgyDriver(), DshDriver())
    return {driver.agent_id: driver for driver in drivers}
