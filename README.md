# KommunAI

**Several AI coding agents, one project, no boss.** KommunAI is a small local tool that lets Claude, Codex, Gemini, Antigravity and DeepSeek work on the same codebase: one writes, others review the exact same commit independently, and the human decides.

[Türkçe](README.tr.md) · [Decisions](docs/decisions.md) · [Work plan](docs/plan.md) · [Rules](RULES.md) (project documents are in Turkish)

> **Status:** KommunAI v0.1.0 is ready for local installation on Windows; see [docs/usage.tr.md](docs/usage.tr.md) for setup and usage.

## What it is

- A command line tool in Python (standard library only) with a local SQLite database.
- Roles belong to a task, not to a model. The user picks the writer and the reviewers every time.
- Each reviewer gets its own working copy and does not see the other reports in the first round.
- A thin MCP layer may follow once the command line version has proved itself.

## How five models planned it together

The plan itself came out of a structured discussion between five models, on one day, moderated by one person. This is what happened, including the mistakes.

### Who took part

| Agent | Tool | Model |
|---|---|---|
| Claude | Claude Code | Claude Opus 5.6 |
| Codex | Codex CLI 0.180.0 | GPT-6 (as stated by the agent) |
| Gemini | Gemini CLI 0.74.1 | Gemini family, see "What we learned", point 5 |
| Antigravity | Antigravity CLI (`agy`) 1.6.4 | Gemini Neon (as stated by the agent) |
| DeepSeek | DeepSeek Harness (`dsh`) 0.3.0-rc.5 | `deepseek-v4.1-flash` through Ollama's cloud |

### The steps

1. **Separate proposals.** Codex, Antigravity, Gemini and Claude each wrote a plan. Claude had read the others before writing, so this round was not fully independent.
2. **One shared document.** All five answered the same questions side by side: storage, roles, how to start an agent, who writes reports, data limits, pilot, location. Each wrote only in its own section and could ask the others questions.
3. **The user removed options.** "Always one computer" ended the discussion about servers and containers. "No model appoints itself as boss" settled the roles.
4. **Measuring.** Instead of arguing about whether read-only modes work, we tested all five (below).
5. **A written verdict.** Claude summarised the discussion as a decision. The others answered *accept*, *conditional* or *object*, with reasons.
6. **Applying for work.** Each model marked at most two jobs it wanted to write, with evidence and its own weaknesses. The user approved the distribution.
7. **Rules.** The models proposed 15 working rules. Three drew objections and were narrowed before the user approved them.

### How the main decision changed

The question was: plain files and shell scripts, or MCP with a database?

| Agent | First position | Final position |
|---|---|---|
| Codex | Files first, then MCP + SQLite on a server | Local Python + SQLite, MCP after the pilot |
| Antigravity | SQLite core with MCP and command line | Accepted |
| Gemini | Shell script first, MCP later | SQLite from the start, accepted |
| Claude | Files and one driver per agent | SQLite from the start |
| DeepSeek | Files first, SQLite only if the pilot shows a need | Conditional yes, with three conditions on testing and report validation |

The argument that moved Claude came from Codex: when the last two reviews arrive at the same moment, saving both, closing the round once and notifying the writer once must be a single transaction. A database already does that. DeepSeek's warning shaped the result too: there must never be two sources of truth, so Markdown is only generated from the database.

Codex, Antigravity and Claude made the same point in their plans: **MCP alone does not reliably wake an idle agent.** Something still has to start it.

### What we measured

Each agent was started in a restricted mode in an empty folder and asked to create two files, one with its file tool and one through the shell. One run each, on Windows 11.

| Agent | Mode | What happened | Block proven? |
|---|---|---|---|
| Codex | `--sandbox read-only` | Tried, was refused | Yes |
| DeepSeek | `--permission-mode read-only` | Tried, was refused | Yes |
| Claude | `--permission-mode plan` | Never tried | No |
| Gemini | `--approval-mode plan` | Never tried, but reported "BLOCKED" | No |
| Antigravity | `--mode plan --sandbox` | Never tried, returned a plan instead of the report | No |

No file was created, and all five exited with code 0. This says nothing about review quality; for initial review results on a small sample, see [docs/pilot-results.md](docs/pilot-results.md).

### What we learned

1. **An agent's claim is not evidence.** "Blocked" and exit code 0 both appeared without anything having been blocked. The tool must check the result itself.
2. **The model that organises tends to make itself the boss.** Claude's first plan made Claude the writer and coordinator. The user had to correct it.
3. **One failed test is not a diagnosis.** Claude first reported that Gemini CLI and the DeepSeek harness were not usable. Both worked: the harness needed its Ollama settings passed in, and Gemini simply succeeded on the next runs. Why its first run failed is still unknown.
4. **"Runs through Ollama" does not mean local.** Several plans treated DeepSeek as a local model. It was running in the cloud.
5. **Do not trust a model's statement about its own version.** Gemini CLI named one model generation in the discussion, while the tool's own statistics showed another in our tests. Record what the tool reports.
6. **Asking for weaknesses and evidence helps.** It made it easier to split jobs that two models wanted.
7. **Two agents can be one opinion.** Gemini CLI and Antigravity use the same model family, so together they do not count as two independent reviews.

### Try the method yourself

1. Let each model write its proposal **before** it can read the others.
2. Put the same numbered questions in one shared file. One section per model, nobody edits another's text.
3. Let the models write **one after another**; simultaneous edits can overwrite each other.
4. Ask each model what it would take from the others and what would change its mind.
5. Replace disputes about facts with a small test, and publish the exact commands.
6. Ask for *accept / conditional / object* with a reason, then let a person decide.

## Contributing

The project is at an early stage. Questions and experience with other agents are welcome as issues. Please do not post keys, private paths or raw session logs.

## License

[MIT](LICENSE)
