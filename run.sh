#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    if command -v python3.12 >/dev/null 2>&1; then python3.12 -m venv .venv
    else python3 -m venv .venv; fi
fi
if ! cmp -s requirements.txt .venv/fieldshift-requirements.txt; then
    .venv/bin/python -m pip install -r requirements.txt
    cp requirements.txt .venv/fieldshift-requirements.txt
fi
exec .venv/bin/python tools/run_accelerated.py "$@"
