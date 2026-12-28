"""Command lines and event logs of the five supported agent CLIs.

Every option set below was measured on Windows with a real write attempt; see
``tasks/I03.md``. Settings apply to one session and never change user files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import (
    PROBE_REPORT,
    PROBE_STEPS,
    AgentAnswer,
    CliDriver,
    Launch,
    as_dict,
    iter_events,
    main_model,
    resolve_command,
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

_AGY_SETTINGS = {
    "allowNonWorkspaceAccess": False,
    "permissions": {"deny": ["write_file(*)", "command(*)", "mcp(*)"]},
}


def _action(tool: Any, arguments: Any) -> str:
    return f"{tool} {json.dumps(arguments, ensure_ascii=False)}"


class ClaudeDriver(CliDriver):
    agent_id = "claude"
    provider = "anthropic"

    def build_launch(
        self, prompts: list[str], model: str, scratch_dir: Path, timeout_sec: float
    ) -> Launch:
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
            "--model",
            model,
        ]
        return Launch(argv, "\n\n".join(prompts))

    def parse_output(self, stdout: str, configured_model: str) -> AgentAnswer:
        envelope: dict[str, Any] = {}
        for event in iter_events(stdout):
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
            reported_model=main_model(usage, configured_model),
            refused_actions=tuple(
                _action(denial.get("tool_name"), denial.get("tool_input"))
                for denial in envelope.get("permission_denials") or []
            ),
        )


class CodexDriver(CliDriver):
    agent_id = "codex"
    provider = "openai"

    def build_launch(
        self, prompts: list[str], model: str, scratch_dir: Path, timeout_sec: float
    ) -> Launch:
        argv = resolve_command("codex") + [
            "exec",
            "--json",
            "--ephemeral",
            # Leaves out user MCP servers, which the sandbox would not cover.
            "--ignore-user-config",
            "-c",
            'windows.sandbox="unelevated"',
            # No approval_policy: exec rejects every approval request by itself, and
            # with "never" a refused file change is missing from the event log.
            "--sandbox",
            "read-only",
            "--model",
            model,
            "-",
        ]
        return Launch(argv, "\n\n".join(prompts))

    def parse_output(self, stdout: str, configured_model: str) -> AgentAnswer:
        text = ""
        refused: list[str] = []
        for event in iter_events(stdout):
            if event.get("type") != "item.completed":
                continue
            item = as_dict(event.get("item"))
            kind = item.get("type")
            if kind == "agent_message" and item.get("phase") != "commentary":
                text = str(item.get("text") or "")
            elif kind == "file_change" and item.get("status") in ("failed", "declined"):
                refused.append(_action(kind, item.get("changes")))
            elif kind == "command_execution" and item.get("status") in ("failed", "declined"):
                refused.append(_action(kind, item.get("command")))
        return AgentAnswer(text=text, refused_actions=tuple(refused))


class GeminiDriver(CliDriver):
    agent_id = "gemini"
    provider = "google"
    needs_git_facts = True

    def build_launch(
        self, prompts: list[str], model: str, scratch_dir: Path, timeout_sec: float
    ) -> Launch:
        policy = scratch_dir / "read-only.toml"
        policy.write_text(_GEMINI_POLICY, encoding="utf-8", newline="\n")
        # auto_edit offers the file tools to the model, the policy refuses them.
        # In default mode they are hidden, so a refusal could not be observed.
        argv = resolve_command("gemini") + [
            "--approval-mode",
            "auto_edit",
            "--policy",
            str(policy),
            # For this session only; Gemini refuses to run in an unknown folder.
            "--skip-trust",
            "--allowed-mcp-server-names",
            "kommunai-none",
            "--output-format",
            "stream-json",
            "--model",
            model,
            "--prompt",
            "Do the task from standard input.",
        ]
        return Launch(argv, "\n\n".join(prompts))

    def parse_output(self, stdout: str, configured_model: str) -> AgentAnswer:
        text: list[str] = []
        calls: dict[Any, str] = {}
        refused: list[str] = []
        usage: dict[str, int] = {}
        for event in iter_events(stdout):
            kind = event.get("type")
            if kind == "message" and event.get("role") == "assistant":
                text.append(str(event.get("content") or ""))
            elif kind == "tool_use":
                calls[event.get("tool_id")] = _action(
                    event.get("tool_name"), event.get("parameters")
                )
                # Text before a tool call is commentary, not the final answer.
                text.clear()
            elif kind == "tool_result":
                if as_dict(event.get("error")).get("type") == "policy_violation":
                    refused.append(calls.get(event.get("tool_id"), ""))
            elif kind == "result":
                models = as_dict(as_dict(event.get("stats")).get("models"))
                usage = {name: as_dict(n).get("total_tokens", 0) for name, n in models.items()}
        return AgentAnswer("".join(text), main_model(usage, configured_model), tuple(refused))


class AgyDriver(CliDriver):
    agent_id = "agy"
    provider = "google"
    needs_git_facts = True

    def build_launch(
        self, prompts: list[str], model: str, scratch_dir: Path, timeout_sec: float
    ) -> Launch:
        settings = scratch_dir / "settings.json"
        settings.write_text(json.dumps(_AGY_SETTINGS), encoding="utf-8")
        # Without the deny rules the default mode really writes files.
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
        messages = (
            {"event": "user", "message": {"role": "user", "content": prompt}} for prompt in prompts
        )
        return Launch(argv, "".join(json.dumps(message) + "\n" for message in messages))

    def probe_prompts(self, head: str) -> list[str]:
        # A refused command ends the turn, so the report needs a second turn.
        return [PROBE_STEPS, PROBE_REPORT.format(head=head)]

    def parse_output(self, stdout: str, configured_model: str) -> AgentAnswer:
        text = ""
        refused: list[str] = []
        for event in iter_events(stdout):
            if event.get("event") == "result":
                text = str(as_dict(event.get("result")).get("response") or "")
                continue
            step = as_dict(event.get("step_update"))
            if step.get("step_type") == "tool" and step.get("state") == "ERROR":
                tool = as_dict(step.get("tool_info"))
                message = str(as_dict(tool.get("error")).get("message") or "")
                if message.startswith("permission check failed"):
                    refused.append(_action(tool.get("name"), tool.get("parameters")))
        return AgentAnswer(text=text, refused_actions=tuple(refused))


class DshDriver(CliDriver):
    agent_id = "dsh"
    provider = "ollama"

    def locality_of(self, model: str) -> str:
        # Ollama marks models that run on its servers with this suffix.
        return "cloud" if model.endswith((":cloud", "-cloud")) else "local"

    def build_launch(
        self, prompts: list[str], model: str, scratch_dir: Path, timeout_sec: float
    ) -> Launch:
        # JSON is valid YAML, so no quoting rules are needed for the model name.
        patch = scratch_dir / "ollama.yml"
        patch.write_text(json.dumps(_dsh_patch(model)), encoding="utf-8")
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
        # Any non-empty value works; it is not a real key.
        return Launch(argv, "\n\n".join(prompts), {"OLLAMA_LAUNCH_DSH_API_KEY": "ollama"})

    def parse_output(self, stdout: str, configured_model: str) -> AgentAnswer:
        text = ""
        calls: dict[Any, str] = {}
        refused: list[str] = []
        for event in iter_events(stdout):
            kind = event.get("type")
            if kind == "final":
                text = str(event.get("text") or "")
            elif kind == "tool_call":
                calls[event.get("callId")] = _action(event.get("tool"), event.get("input"))
            elif kind == "tool_result":
                denied = as_dict(event.get("error")).get("code") == "FS_SANDBOX_DENIED"
                if denied or "[sandbox: file access denied" in str(event.get("result") or ""):
                    refused.append(calls.get(event.get("callId"), ""))
        return AgentAnswer(text=text, refused_actions=tuple(refused))


def _dsh_patch(model: str) -> list[dict[str, Any]]:
    provider = {
        "displayName": "Ollama",
        "api": "openai-completions",
        "baseURL": "http://127.0.0.1:11434/v1",
        "apiKeyEnv": "OLLAMA_LAUNCH_DSH_API_KEY",
        "models": [{"id": model, "name": model, "contextWindow": 1048576, "input": ["text"]}],
    }
    return [
        {"id": "llm-pi-ai", "disabled": False, "config": {"providers": {"ollama": provider}}},
        {"id": "agent-default-model", "config": {"provider": "ollama", "model": model}},
    ]
