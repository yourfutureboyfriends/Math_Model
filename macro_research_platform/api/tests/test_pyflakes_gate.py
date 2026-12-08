"""pyflakes must never find an undefined name in the backend.

An undefined name is a guaranteed NameError the moment that line executes, and one
shipped: the tracking-error path built a covariance with pd.DataFrame in a module
that imported only numpy, so every call raised and the router reported the failure
as "available: false". The suite was green, because the tests asserted values that
held either way. pyflakes clears the whole backend in seconds and nothing ran it.

Only undefined names fail the build. The other categories pyflakes reports --
unused imports above all -- are numerous and often deliberate, so they are surfaced
without blocking. A line carrying `# noqa` is skipped: pyflakes does not honour that
convention, and api/main.py marks its optional-dependency availability probes with
it on purpose.
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TARGETS = ["api", "src", "scripts"]
BLOCKING = ("undefined name",)

FINDING = re.compile(r"^(?P<file>[^:]+):(?P<line>\d+):\d+: (?P<message>.+)$")


def _run_pyflakes():
    proc = subprocess.run(
        [sys.executable, "-m", "pyflakes", *TARGETS],
        cwd=ROOT, capture_output=True, text=True,
    )
    findings = []
    for line in proc.stdout.splitlines():
        m = FINDING.match(line)
        if m:
            findings.append((m["file"], int(m["line"]), m["message"]))
    return findings, proc.returncode


def _is_noqa(rel_path: str, lineno: int) -> bool:
    try:
        lines = (ROOT / rel_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    return 0 < lineno <= len(lines) and "# noqa" in lines[lineno - 1]


@pytest.fixture(scope="module")
def findings():
    """A full backend scan costs ~30s, so both assertions share one run."""
    found, _ = _run_pyflakes()
    return found


def test_the_gate_can_detect_an_undefined_name(tmp_path):
    """Prove the check is wired to something real, not passing on an empty scan."""
    bad = tmp_path / "broken.py"
    bad.write_text("import numpy\n\n\ndef f():\n    return pd.DataFrame()\n")
    proc = subprocess.run(
        [sys.executable, "-m", "pyflakes", str(bad)],
        capture_output=True, text=True,
    )
    assert "undefined name 'pd'" in proc.stdout, (
        "pyflakes did not flag a known undefined name -- the gate below is meaningless"
    )


def test_no_undefined_names_in_the_backend(findings):
    blocking = [
        f"{file}:{line}: {msg}"
        for file, line, msg in findings
        if any(kind in msg for kind in BLOCKING) and not _is_noqa(file, line)
    ]
    assert not blocking, (
        "pyflakes found names that do not exist; each is a NameError waiting for its "
        "line to run:\n  " + "\n  ".join(blocking)
    )


def test_noqa_lines_are_actually_the_only_ones_excused(findings):
    """Guard the escape hatch: an undefined name must not be silenceable by noqa
    sprinkled anywhere, and the excused set must stay small enough to eyeball."""
    excused = [
        f"{file}:{line}: {msg}"
        for file, line, msg in findings
        if any(kind in msg for kind in BLOCKING) and _is_noqa(file, line)
    ]
    assert len(excused) <= 5, (
        "too many undefined names are being waived by noqa -- review them:\n  "
        + "\n  ".join(excused)
    )
