#!/bin/sh
# Claude and Codex on one project: tasks, turns, writer lock, messages. Needs a POSIX shell (Windows: Git Bash).
set -eu
export LC_ALL=C.UTF-8
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
die() { echo "ERROR: $*" >&2; exit 1; }
usage() {
  cat <<'T'
sh coordination/pair.sh <command>
  init                         set up the project in the current folder (from the skill)
  join [SESSION-ID]            Codex: remember this session as the one that gets messages
  sessions                     list the latest Codex sessions
  status                       lock, connected session and all open tasks
  new TASK-ID "title"          make a task file
  lock AGENT TASK-ID           take the writer lock (AGENT: claude or codex)
  unlock AGENT TASK-ID         give it back
  pass TASK-ID AGENT "status"  hand over the turn; Codex is woken by a message (again: only the message)
  wait TASK-ID AGENT           return when it is that agent's turn
  review-copy COMMIT           separate copy of exactly this commit for the reviewer
T
}
id_ok() { case "$1" in ''|-*|*[!A-Za-z0-9_-]*) die "ID may hold only letters, digits, - and _" ;; esac; }
agent_ok() { case "$1" in claude) name=Claude ;; codex) name=Codex ;; *) die "agent is claude or codex" ;; esac; }
one_line() { case "$1" in *"
"*) die "one line only" ;; esac; }
task_file() { id_ok "$1"; f="$here/tasks/$1.md"; [ -f "$f" ] || die "no task $1"; }
field() { tr -d '\r' < "$2" | sed -n "s/^$1: *//p" | head -n 1; }
# Several codex versions can be installed; one may refuse while another works. The first that queues wins.
send_codex() {
  for c in "${PAIR_CODEX:-}" codex $(ls -t "${CODEX_HOME:-$HOME/.codex}"/packages/standalone/releases/*/bin/codex* 2>/dev/null); do
    [ -n "$c" ] || continue
    "$c" queue --help </dev/null >/dev/null 2>&1 || continue
    if "$c" queue --thread "$1" --message "$2" --resume </dev/null; then return 0; fi
  done
  return 1
}
cmd=${1:-help}; [ "$#" = 0 ] || shift
case "$cmd" in
  help|-h|--help) usage; exit 0 ;;
  init)
    assets="$here/../assets"; [ -f "$assets/RULES.md" ] || die "run init from the skill's scripts folder"
    [ ! -e coordination ] || die "coordination/ is already here; nothing changed"
    mkdir -p coordination/tasks
    cp "$assets/RULES.md" "$assets/TEMPLATE.md" coordination/; cp "$here/pair.sh" coordination/pair.sh
    printf '.lock/\nsession\nreview/\n' > coordination/.gitignore
    printf '* text eol=lf\n' > coordination/.gitattributes
    for f in AGENTS.md CLAUDE.md; do
      if [ -f "$f" ] && grep -q 'coordination/RULES.md' "$f"; then continue; fi
      [ ! -s "$f" ] || printf '\n' >> "$f"
      printf '## Claude and Codex work together\n\nRead `coordination/RULES.md` before you change anything. Commands: `sh coordination/pair.sh help`.\n' >> "$f"
    done
    echo "READY. Next: fill in 'This project' in coordination/RULES.md; in Codex: use the pair-work skill and join this project."
    exit 0 ;;
esac
[ -d "$here/tasks" ] || die "not set up here; run init in the project folder"
case "$cmd" in
  join)
    s=${1:-${CODEX_THREAD_ID:-}}; [ -n "$s" ] || die "session ID not found; see: pair.sh sessions, then join SESSION-ID"
    id_ok "$s"; printf '%s\n' "$s" > "$here/session"; echo "JOINED $s" ;;
  sessions)
    tail -n "${1:-10}" "${CODEX_HOME:-$HOME/.codex}/session_index.jsonl" | sed 's/.*"id":"\([^"]*\)","thread_name":"\([^"]*\)","updated_at":"\([^"]*\)".*/\1  \3  \2/' ;;
  status)
    if [ -d "$here/.lock" ]; then echo "LOCK: $(cat "$here/.lock/owner" 2>/dev/null || echo 'incomplete, look at it by hand')"; else echo "LOCK: free"; fi
    echo "CODEX SESSION: $(cat "$here/session" 2>/dev/null || echo 'not connected')"
    for f in "$here"/tasks/*.md; do [ -f "$f" ] || continue
      s=$(field Status "$f"); [ "$s" = Closed ] || echo "$(basename "$f" .md) | turn: $(field Turn "$f") | $s"; done ;;
  new)
    [ "$#" = 2 ] || die 'new TASK-ID "title"'; id_ok "$1"; one_line "$2"; f="$here/tasks/$1.md"
    ( set -C; : > "$f" ) 2>/dev/null || die "task $1 exists"
    T_ID=$1 T_TITLE=$2 awk 'NR==1{print "# " ENVIRON["T_ID"] " | " ENVIRON["T_TITLE"]; next}{print}' "$here/TEMPLATE.md" > "$f"
    echo "coordination/tasks/$1.md" ;;
  lock)
    [ "$#" = 2 ] || die 'lock AGENT TASK-ID'; agent_ok "$1"; task_file "$2"
    if ! mkdir "$here/.lock" 2>/dev/null; then
      case "$(cat "$here/.lock/owner" 2>/dev/null || :)" in "$1 $2 "*) echo "LOCK_OK already yours"; exit 0 ;; esac
      die "busy: $(cat "$here/.lock/owner" 2>/dev/null || echo 'incomplete lock'). Do not break it; ask the user."
    fi
    printf '%s %s since %s\n' "$1" "$2" "$(date -u +%FT%TZ)" > "$here/.lock/owner"; echo LOCK_OK ;;
  unlock)
    [ "$#" = 2 ] || die 'unlock AGENT TASK-ID'; agent_ok "$1"; id_ok "$2"
    case "$(cat "$here/.lock/owner" 2>/dev/null || :)" in "$1 $2 "*) rm -- "$here/.lock/owner"; rmdir "$here/.lock"; echo UNLOCKED ;; *) die "this lock is not yours; unchanged" ;; esac ;;
  pass)
    [ "$#" = 3 ] || die 'pass TASK-ID AGENT "status"'; task_file "$1"; agent_ok "$2"; one_line "$3"
    if [ "$(field Turn "$f")" = "$name" ]; then echo "already $name's turn, file unchanged"; else
    tmp="$f.new"; T_TURN=$name T_STATUS=$3 awk '{r=sub(/\r$/,"")?"\r":""}
      !t&&/^Turn:/{$0="Turn: " ENVIRON["T_TURN"];t=1} !s&&/^Status:/{$0="Status: " ENVIRON["T_STATUS"];s=1} {print $0 r} END{exit !(t&&s)}' "$f" > "$tmp" || { rm -- "$tmp"; die "Turn or Status line is missing in $1"; }
    mv -- "$tmp" "$f"; echo "TURN $name"; fi
    if [ "$2" = codex ]; then
      s=$(cat "$here/session" 2>/dev/null) || die "turn is set, but Codex is not connected (join); tell the user"
      send_codex "$s" "$1: it is your turn ($3). Read coordination/RULES.md and the end of coordination/tasks/$1.md in this project, do your part, then hand over with: sh coordination/pair.sh pass $1 claude \"...\"" || die "turn is set, but the message was not sent; try the same pass again, then tell the user"
    fi ;;
  wait)
    [ "$#" = 2 ] || die 'wait TASK-ID AGENT'; task_file "$1"; agent_ok "$2"
    until [ "$(field Turn "$f" 2>/dev/null)" = "$name" ]; do sleep "${PAIR_SLEEP:-10}"; done
    echo "$1: $name's turn. $(field Status "$f")" ;;
  review-copy)
    [ "$#" = 1 ] || die 'review-copy COMMIT'; case "$1" in *[!0-9a-f]*|'') die "full commit needed" ;; esac; [ "${#1}" -ge 40 ] || die "full commit needed"
    cd "$here/.."; w="$here/review"
    if [ -e "$w" ]; then
      [ -z "$(git -C "$w" status --porcelain)" ] || die "review copy has changes; look at them first"
      git -C "$w" switch -q --detach "$1"
    else git worktree add -q --detach "$w" "$1"; fi
    [ "$(git -C "$w" rev-parse HEAD)" = "$1" ] || die "wrong commit"; echo "REVIEW COPY coordination/review at $1" ;;
  *) usage; exit 2 ;;
esac
