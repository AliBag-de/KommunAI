#!/bin/sh
# Entry point for both layouts. Run it in the project folder.
# A project with coordination/ but no state.db still uses the old script and its own files.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -d coordination ] && [ ! -e coordination/state.db ] && [ "${1:-}" != init ]; then
  [ -f coordination/pair.sh ] || { echo "ERROR: coordination/pair.sh is missing" >&2; exit 1; }
  exec sh coordination/pair.sh "$@"
fi
src=$(CDPATH= cd -- "$here/../src" && pwd)
if command -v cygpath >/dev/null 2>&1; then src=$(cygpath -w "$src"); sep=';'; else sep=:; fi
PYTHONPATH="$src${PYTHONPATH:+$sep$PYTHONPATH}"; export PYTHONPATH
exec python -m kommunai --root . "$@"
