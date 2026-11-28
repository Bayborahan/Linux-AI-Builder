#!/usr/bin/env bash
cd "$(dirname "$0")"

if [ -f "venv/bin/python" ]; then
    ./venv/bin/python main.py "$@"
elif [ -f ".venv/bin/python" ]; then
    ./.venv/bin/python main.py "$@"
else
    python3 main.py "$@"
fi
