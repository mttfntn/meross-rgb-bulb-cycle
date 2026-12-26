#!/bin/bash
cd "$(dirname "$0")" || exit 1

fail() { echo; echo "${1:-Something went wrong: see the message above.}"; exit 1; }

if [ ! -x .venv/bin/python ]; then
  for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
    if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      python=$candidate; break
    fi
  done
  [ -n "$python" ] || fail "Python 3.11 or later not found. Install it from https://www.python.org/downloads/ and open this file again."
  echo "First run: setting up the Python environment..."
  "$python" -m venv .venv || fail
fi

if ! cmp -s requirements.txt .venv/installed.txt; then
  echo "Installing libraries..."
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt || fail
  cp requirements.txt .venv/installed.txt
fi

.venv/bin/python meross_rgb_cycle.py "$@" || fail
