#!/bin/sh
# Run Python with the project environment, by the Makefile's rule: $PYTHON if set, else ../.venv or .venv
# (relative to macro_research_platform/), else python3 on PATH. Used by the frontend's pre-build schema export.
here=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "$PYTHON" ]; then py=$PYTHON
elif [ -x "$here/../.venv/bin/python" ]; then py=$here/../.venv/bin/python
elif [ -x "$here/.venv/bin/python" ]; then py=$here/.venv/bin/python
else py=python3; fi
exec "$py" "$@"
