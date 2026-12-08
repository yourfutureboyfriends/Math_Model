"""Preflight for the test suites: is this interpreter the project environment?

    python scripts/check_test_env.py [offline|torch|network|live]

Run by the Makefile before every pytest target. It exits non-zero, naming the interpreter, the missing modules and
the command that fixes it, instead of letting pytest fail dozens of unrelated tests with ModuleNotFoundError (which
is what happens when a bare `pytest` on PATH belongs to another Python).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_PYTHON = (3, 11)

# Imported by the offline suite (api/tests, excluding the torch group). Installed from requirements.txt.
OFFLINE = ["pytest", "fastapi", "httpx", "numpy", "pandas", "scipy", "sklearn", "lightgbm", "yfinance",
           "ib_async", "pyflakes", "socketio", "openpyxl", "pdfplumber"]
SUITES = {"offline": OFFLINE, "torch": OFFLINE + ["torch"], "network": OFFLINE, "live": ["pytest", "httpx", "requests"]}


def main() -> int:
    suite = sys.argv[1] if len(sys.argv) > 1 else "offline"
    need = SUITES.get(suite)
    if need is None:
        print(f"check_test_env: unknown suite {suite!r} (expected one of {', '.join(SUITES)})", file=sys.stderr)
        return 2
    problems = []
    if sys.version_info[:2] < MIN_PYTHON:
        problems.append(f"Python {sys.version.split()[0]} is older than {'.'.join(map(str, MIN_PYTHON))}")
    missing = [m for m in need if importlib.util.find_spec(m) is None]
    if missing:
        problems.append("missing modules: " + ", ".join(missing))
    if not problems:
        return 0
    venv = ROOT.parent / ".venv"
    print("\n".join([
        f"The {suite} test suite cannot run with this interpreter:",
        f"  interpreter: {sys.executable}",
        *(f"  {p}" for p in problems),
        "",
        "Use the project environment (the Makefile picks ../.venv automatically when it exists):",
        f"  python3 -m venv {venv}",
        f"  {venv}/bin/pip install -r {ROOT / 'requirements.txt'}",
        "  (ib_async is pinned with --no-deps in production; see the comment in requirements.txt)",
        "or point the Makefile at another environment:  make test-backend PYTHON=/path/to/python",
    ]), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
