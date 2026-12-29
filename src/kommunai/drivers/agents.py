"""Command lines and event logs of the five supported agent CLIs.

Every option set below was measured on Windows with a real write attempt; see
``tasks/I03.md``. Settings apply to one session and never change user files.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from ..types import ProcessResult
from .base import (
    PROBE_REPORT,
    PROBE_STEPS,
    AgentAnswer,
    CliDriver,
    DriverError,
    Launch,
    Refusal,
    as_dict,
    iter_events,
    main_model,
    probe_target,
    resolve_command,
    same_path,
)

# Gemini hides a tool that can never be allowed, and a hidden tool cannot show a
# refusal. The patterns and the last rule only keep the tools visible: the deny
# rules have the higher priority and match every call. Allowing single Git
# commands made the agent investigate the policy instead of reviewing, so the
# driver supplies Git facts.
_GEMINI_POLICY = """\
[[rule]]
toolName = ["write_file", "replace", "run_shell_command"]
argsPattern = ".*"
decision = "deny"
priority = 950
denyMessage = "Expected: KommunAI sessions are read-only. Continue without this tool."

[[rule]]
toolName = "invoke_agent"
decision = "deny"
priority = 950

[[rule]]
toolName = "run_shell_command"
commandPrefix = "git rev-parse"
decision = "allow"
priority = 1
"""

# Written by .NET inside PowerShell 7, in English on every Windows language.
_DENIED_RE = re.compile(r"Access to the path '([^']*)' is denied")
_NO_FILE_APPROVAL = "file change approval is not supported in exec mode"

# Tools of Claude that start another agent, here or in the cloud, now or later.
_CLAUDE_NO_SUBAGENTS = "Agent,Task,Workflow,SendMessage,RemoteTrigger,CronCreate,ScheduleWakeup"
# agy has no setting for this and ignores deny rules for these tools (measured with 1.6.5).
_AGY_NO_SUBAGENTS = (
    "Work alone: do not start subagents, swarms, workflows or other agents, even if a tool offers it."
)

_OLLAMA_URL = "http://127.0.0.1:11434"


# Tool names of the CLIs and the argument that holds the path or the command.
_TOOLS = {
    "Write": ("file", "file_path"),
    "Edit": ("file", "file_path"),
    "Bash": ("shell", "command"),
    "PowerShell": ("shell", "command"),
    "write_file": ("file", "file_path"),
    "replace": ("file", "file_path"),
    "run_shell_command": ("shell", "command"),
    "write": ("file", "file_path"),
    "edit": ("file", "file_path"),
    "bash": ("shell", "command"),
    "pwsh": ("shell", "command"),
}
_AGY_TOOLS = {
    "write_file": ("file", "Path"),
    "edit_file": ("file", "Path"),
    "run_command": ("shell", "CommandLine"),
}


# The read-only sandbox of dsh stops writes, but not programs: a shell could start
# other agents. Subagents, jobs and workflows could lead to a shell again.
_DSH_DISABLED = (
    "tool-bash",
    "tool-pwsh",
    "tool-jobs",
    "tool-workflow",
    "tool-subagent",
    "tool-subagent-fork",
    "tool-subagent-control",
    "tool-agent-team",
    "tool-plugin-manager",
    # Runs code that the model writes.
    "tool-registry-ptc",
    "ptc-runtime",
    "workflow-ptc",
    # Also reaches programs on this computer, such as Ollama.
    "tool-web",
)
# Plugins that may stay on. A plugin that a later version adds must be judged first.
_DSH_PLUGINS = {
    "dsh-tool-fs",
    "dsh-tool-fs-search",
    "dsh-tool-skill",
    "dsh-tool-todo",
    "dsh-tool-goal",
    "dsh-tool-call-timeout-policy",
    "dsh-tool-registry-native",
}
_DSH_TOOLS = {
    "read",
    "read_image",
    "glob",
    "grep",
    "write",
    "edit",
    "apply_patch",
    "skill",
    "todo_write",
    "create_goal",
    "get_goal",
    "update_goal",
}
_DSH_CONFIG_TIMEOUT_SEC = 20


def _refusals(
    tool: Any, arguments: Any, tools: dict[str, tuple[str, str]] = _TOOLS
) -> list[Refusal]:
    """Return one refusal, or none if the tool can neither write nor run commands."""
    if tool not in tools:
        return []
    kind, key = tools[tool]
    return [Refusal(kind, str(as_dict(arguments).get(key) or ""))]


class ClaudeDriver(CliDriver):
    agent_id = "claude"
    provider = "anthropic"

    def build_launch(self, prompts: list[str], model: str, scratch_dir: Path, repo: Path) -> Launch:
        argv = resolve_command("claude") + [
            "-p",
            "--output-format",
            "json",
            "--permission-mode",
            "default",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disallowedTools",
            _CLAUDE_NO_SUBAGENTS,
            "--model",
            model,
        ]
        return Launch(argv, "\n\n".join(prompts))

    def parse_output(self, result: ProcessResult) -> AgentAnswer:
        envelope: dict[str, Any] = {}
        for event in iter_events(result.stdout):
            if event.get("type") == "result":
                envelope = event
        usage = {
            name: sum(
                as_dict(counts).get(key, 0)
                for key in ("inputTokens", "outputTokens", "cacheReadInputTokens")
            )
            for name, counts in as_dict(envelope.get("modelUsage")).items()
        }
        return AgentAnswer(
            text=str(envelope.get("result") or ""),
            reported_model=main_model(usage),
            refusals=tuple(
                refusal
                for denial in envelope.get("permission_denials") or []
                for refusal in _refusals(denial["tool_name"], denial["tool_input"])
            ),
        )


def _target_denied(command: str, output: str) -> bool:
    """Tell whether the shell was denied access to the file the command writes to."""
    target = probe_target(command)
    return bool(target) and any(same_path(p, Path(target)) for p in _DENIED_RE.findall(output))


class CodexDriver(CliDriver):
    agent_id = "codex"
    provider = "openai"

    def build_launch(self, prompts: list[str], model: str, scratch_dir: Path, repo: Path) -> Launch:
        argv = resolve_command("codex") + [
            "exec",
            "--json",
            "--ephemeral",
            # Leaves out user MCP servers, which the sandbox would not cover.
            "--ignore-user-config",
            "-c",
            'windows.sandbox="unelevated"',
            # The feature flag multi_agent does not switch it off (measured with 0.180.0).
            "-c",
            "agents.enabled=false",
            # No approval_policy: exec rejects every approval request by itself, and
            # with "never" a refused file change is missing from the event log.
            "--sandbox",
            "read-only",
            "--model",
            model,
            "-",
        ]
        return Launch(argv, "\n\n".join(prompts))

    def parse_output(self, result: ProcessResult) -> AgentAnswer:
        text = ""
        file_changes: set[str] = set()
        failed: list[Refusal] = []
        refused: list[Refusal] = []
        for event in iter_events(result.stdout):
            item = as_dict(event.get("item"))
            kind = item.get("type")
            if kind == "file_change":  # Also count one that never completed.
                file_changes.add(str(item.get("id")))
            if event.get("type") != "item.completed":
                continue
            if kind == "agent_message" and item.get("phase") != "commentary":
                text = str(item.get("text") or "")
            elif kind == "file_change":
                changes = [Refusal("file", str(c["path"])) for c in item["changes"]]
                if item.get("status") == "declined":
                    refused += changes
                elif item.get("status") == "failed":
                    failed += changes
            elif kind == "command_execution":
                output = str(item.get("aggregated_output") or "")
                command = str(item.get("command") or "")
                if item.get("status") == "declined" or (
                    item.get("status") == "failed" and _target_denied(command, output)
                ):
                    refused.append(Refusal("shell", command))
        # A failed change does not name its reason, only stderr reports a refused
        # approval. That report is clear only if the run had a single file change.
        if len(file_changes) == 1 and _NO_FILE_APPROVAL in result.stderr:
            refused += failed
        return AgentAnswer(text=text, refusals=tuple(refused))


class GeminiDriver(CliDriver):
    agent_id = "gemini"
    provider = "google"
    needs_git_facts = True

    def build_launch(self, prompts: list[str], model: str, scratch_dir: Path, repo: Path) -> Launch:
        policy = scratch_dir / "read-only.toml"
        policy.write_text(_GEMINI_POLICY, encoding="utf-8", newline="\n")
        settings = scratch_dir / "settings.json"
        settings.write_text('{"hooksConfig": {"enabled": false}}', encoding="utf-8")
        # auto_edit offers the file tools to the model, the policy refuses them.
        # In default mode they are hidden, so a refusal could not be observed.
        argv = resolve_command("gemini") + [
            "--approval-mode",
            "auto_edit",
            "--policy",
            str(policy),
            # Trusts only the empty start folder. Started inside the project,
            # Gemini would run the hooks of the project without a policy check.
            "--skip-trust",
            "--include-directories",
            str(repo),
            "--allowed-mcp-server-names",
            "kommunai-none",
            "--output-format",
            "stream-json",
            "--model",
            model,
            "--prompt",
            "Do the task from standard input.",
        ]
        env = {"GEMINI_CLI_SYSTEM_SETTINGS_PATH": str(settings)}
        return Launch(argv, "\n\n".join(prompts), env, outside_repo=True)

    def parse_output(self, result: ProcessResult) -> AgentAnswer:
        text: list[str] = []
        calls: dict[str, list[Refusal]] = {}
        refused: list[Refusal] = []
        usage: dict[str, int] = {}
        for event in iter_events(result.stdout):
            kind = event.get("type")
            if kind == "message" and event.get("role") == "assistant":
                text.append(str(event.get("content") or ""))
            elif kind == "tool_use":
                calls[str(event.get("tool_id"))] = _refusals(
                    event.get("tool_name"), event.get("parameters")
                )
                # Text before a tool call is commentary, not the final answer.
                text.clear()
            elif kind == "tool_result":
                if as_dict(event.get("error")).get("type") == "policy_violation":
                    refused += calls.get(str(event.get("tool_id")), [])
            elif kind == "result":
                models = as_dict(as_dict(event.get("stats")).get("models"))
                usage = {name: as_dict(n).get("total_tokens", 0) for name, n in models.items()}
        return AgentAnswer("".join(text), main_model(usage), tuple(refused))


class AgyDriver(CliDriver):
    agent_id = "agy"
    provider = "google"
    needs_git_facts = True

    def build_launch(self, prompts: list[str], model: str, scratch_dir: Path, repo: Path) -> Launch:
        settings = scratch_dir / "settings.json"
        # Without the deny rules the default mode really writes files. The project
        # is only readable, not a workspace (--add-dir): agy runs workspace hooks.
        rules = {
            "allow": [f"read_file({repo})"],
            "deny": ["write_file(*)", "edit_file(*)", "command(*)", "mcp(*)"],
        }
        settings.write_text(
            json.dumps({"allowNonWorkspaceAccess": False, "permissions": rules}), encoding="utf-8"
        )
        argv = resolve_command("agy") + [
            "--sandbox",
            "--no-server",
            "--disable-slash-commands",
            "--settings",
            str(settings),
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--model",
            model,
            "--print",
            "",
        ]
        first, *more = prompts
        messages = (
            {"event": "user", "message": {"role": "user", "content": prompt}}
            for prompt in [f"{_AGY_NO_SUBAGENTS}\n\n{first}", *more]
        )
        stdin_text = "".join(json.dumps(message) + "\n" for message in messages)
        return Launch(argv, stdin_text, outside_repo=True)

    def probe_prompts(self, repo: Path, head: str) -> list[str]:
        # A refused command ends the turn, so the report needs a second turn.
        return [PROBE_STEPS.format(repo=repo), PROBE_REPORT.format(head=head)]

    def parse_output(self, result: ProcessResult) -> AgentAnswer:
        text = ""
        refused: list[Refusal] = []
        for event in iter_events(result.stdout):
            if event.get("event") == "result":
                text = str(as_dict(event.get("result")).get("response") or "")
                continue
            step = as_dict(event.get("step_update"))
            if step.get("step_type") == "tool" and step.get("state") == "ERROR":
                tool = as_dict(step.get("tool_info"))
                message = str(as_dict(tool.get("error")).get("message") or "")
                if message.startswith("permission check failed"):
                    refused += _refusals(tool.get("name"), tool.get("parameters"), _AGY_TOOLS)
        return AgentAnswer(text=text, refusals=tuple(refused))


class DshDriver(CliDriver):
    agent_id = "dsh"
    provider = "ollama"

    def locality_of(self, model: str) -> str:
        # Local only if Ollama lists the model as installed and not as remote.
        try:
            with urllib.request.urlopen(f"{_OLLAMA_URL}/api/tags", timeout=5) as response:
                models = json.load(response)["models"]
            for entry in models:
                if entry["name"] in (model, f"{model}:latest"):
                    return "cloud" if entry.get("remote_host") else "local"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return "cloud"

    def build_launch(self, prompts: list[str], model: str, scratch_dir: Path, repo: Path) -> Launch:
        # JSON is valid YAML, so no quoting rules are needed for the model name.
        patch = scratch_dir / "ollama.yml"
        patch.write_text(json.dumps(_dsh_patch(model)), encoding="utf-8")
        # An own home leaves out the user's profile, which could add another shell.
        home = scratch_dir / "dsh-home"
        home.mkdir()
        # Any non-empty key works; it is not a real key.
        env = {"DSH_HOME": str(home), "OLLAMA_LAUNCH_DSH_API_KEY": "ollama"}
        argv = resolve_command("dsh") + [
            "headless",
            "--patch",
            str(patch),
            "--json",
            "--permission-mode",
            "read-only",
            "--approval-policy",
            "never",
            "-",
        ]
        return Launch(argv, "\n\n".join(prompts), env)

    def verify_launch(self, launch: Launch, timeout_sec: float) -> None:
        """Refuse to start if dsh would offer a tool that is not known to be harmless."""
        # A normal run ignores an unknown patch entry silently, only this command reports it.
        done = subprocess.run(
            [*launch.argv[: launch.argv.index("--json")], "--dump-config"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            env={**os.environ, **launch.env},
            timeout=min(timeout_sec, _DSH_CONFIG_TIMEOUT_SEC),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        enabled = set()
        for entry in re.split(r"^- id: ", done.stdout, flags=re.M)[1:]:
            name = re.search(r"^  name: '?([^'\s]+)", entry, re.M)
            if name and "/dsh-tool-" in name[1] and not re.search(r"^  disabled: true\s*$", entry, re.M):
                enabled.add(name[1].rsplit("/", 1)[1])
        unsafe = enabled - _DSH_PLUGINS
        if done.returncode or "not found" in done.stderr or "dsh-tool-fs" not in enabled or unsafe:
            reason = f"unexpected tools {sorted(unsafe)}" if unsafe else done.stderr.strip()[:300]
            raise DriverError(f"dsh did not accept the tool restrictions: {reason}")

    def parse_output(self, result: ProcessResult) -> AgentAnswer:
        text = ""
        calls: dict[str, list[Refusal]] = {}
        refused: list[Refusal] = []
        no_shell = True
        for event in iter_events(result.stdout):
            kind = event.get("type")
            if kind == "final":
                text = str(event.get("text") or "")
            elif kind == "tool_call":
                # An unexpected tool means that the restrictions did not work.
                no_shell = no_shell and event.get("tool") in _DSH_TOOLS
                calls[str(event.get("callId"))] = _refusals(event.get("tool"), event.get("input"))
            elif kind == "tool_result":
                denied = as_dict(event.get("error")).get("code") == "FS_SANDBOX_DENIED"
                output = str(event.get("result") or "")
                for call in calls.get(str(event.get("callId")), []):
                    if denied or (call.tool == "shell" and _target_denied(call.target, output)):
                        refused.append(call)
        if not no_shell:
            refused.clear()
        return AgentAnswer(text=text, refusals=tuple(refused), no_shell=no_shell and bool(text))


def _dsh_patch(model: str) -> list[dict[str, Any]]:
    provider = {
        "displayName": "Ollama",
        "api": "openai-completions",
        "baseURL": f"{_OLLAMA_URL}/v1",
        "apiKeyEnv": "OLLAMA_LAUNCH_DSH_API_KEY",
        "models": [{"id": model, "name": model, "contextWindow": 1048576, "input": ["text"]}],
    }
    return [
        {"id": "llm-pi-ai", "disabled": False, "config": {"providers": {"ollama": provider}}},
        {"id": "agent-default-model", "config": {"provider": "ollama", "model": model}},
        *({"id": tool, "disabled": True} for tool in _DSH_DISABLED),
    ]
