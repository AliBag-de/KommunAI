# Rules for Claude and Codex in this project

Commands: `sh coordination/pair.sh help`

1. **Roles.** Claude writes the code, Codex reviews. Only the user changes this. Who writes is settled before a task starts.
2. **One task, one session.** A task belongs to the session in its `Owner` line. Do not start or take over another session's task unless the user explicitly says so.
3. **Turns.** Only the agent whose turn it is changes the task file. Add new rounds at the end; never delete old ones. Hand over with `pass`.
4. **Lock.** Take the lock before you change files, commit, push or start something shared. Never break a lock you do not own: check Git and the task, then ask the user.
5. **Someone else's changes stay.** Look at branch and `git status` first. Add files by name, never `git add .` or `git add -u`.
6. **Exact commits.** Reviews name the full commit and the range. The reviewer works in a separate copy and writes no code.
7. **Large work gets its own branch.** It reaches the main branch only after review and the user's approval.
8. **The user decides** about going live, deleting data, sending messages, spending money. A clean review is not an approval. New commit, new approval.
9. **Honest reports.** Write what was tested, with the result, and what was not.
10. **Nothing secret** in tasks or messages: no passwords, keys, customer data.
11. **Two rounds without agreement:** the user decides.
12. **After every step** update the task file, so that a new session can go on from it alone.

## This project

- Code and branches:
- Tests:
- Going live / delivery:
- Needs the user's approval:
- Forbidden:
