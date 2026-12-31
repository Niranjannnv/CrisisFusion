#!/usr/bin/env bash
# Starts the demo in the online copy (GitHub Codespaces). The work is in windows/launch.py.
cd "$(dirname "$0")/.." || exit 1
echo "Looking for a newer version."
GIT_TERMINAL_PROMPT=0 git pull --ff-only || echo "Carrying on with the version that is here."
[ -x .venv/bin/python ] || python3 -m venv .venv
# Docker starts together with this computer and can need a moment.
for _ in $(seq 60); do
    docker version >/dev/null 2>&1 && break
    sleep 1
done
exec .venv/bin/python windows/launch.py start
