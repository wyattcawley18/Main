#!/usr/bin/env bash
# Start Atlas Terminal (macOS / Linux). Usage: ./start.sh [--no-browser] [--port N] [--rebuild] [--dev]
set -e
cd "$(dirname "$0")"
for c in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    exec "$c" run.py "$@"
  fi
done
echo "Python 3.11+ not found. Install it from https://www.python.org/downloads/" >&2
exit 1
