#!/usr/bin/env bash
# Starts the demo in the online copy (GitHub Codespaces). The work is in windows/launch.py.
#
# The editor can type into this terminal by itself: when it notices the new .venv folder, it
# presses Ctrl+C and switches .venv on. So the demo runs on its own, and this terminal only
# shows what it writes. Opening the copy again shows the same demo, not a second one.
cd "$(dirname "$0")/.." || exit 1
notes="${TMPDIR:-/tmp}/crisisfusion-demo"

if [ "$1" != "work" ]; then
    trap '' INT
    if flock -n "$notes.lock" true; then
        : >"$notes.log"
        setsid flock -n "$notes.lock" bash .devcontainer/start.sh work >"$notes.log" 2>&1 </dev/null &
        echo $! >"$notes.pid"
    fi
    tail -n +1 --pid="$(cat "$notes.pid")" -f "$notes.log"
    echo "To start it again, reload this page in your browser."
    exit
fi

echo "Looking for a newer version."
GIT_TERMINAL_PROMPT=0 git pull --ff-only || echo "Carrying on with the version that is here."
[ -x .venv/bin/python ] || python3 -m venv .venv
# Docker starts together with this computer and can need a moment.
for _ in $(seq 60); do
    docker version >/dev/null 2>&1 && break
    sleep 1
done
exec .venv/bin/python -u windows/launch.py start
