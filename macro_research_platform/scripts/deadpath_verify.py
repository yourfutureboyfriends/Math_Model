#!/usr/bin/env python3
"""Verify dead-path candidates against a TRUE repo-wide token index.

The sweep only parsed api/ src/ scripts/ tests/ frontend/src. A function could
still be called from a notebook, a dashboard script, a shell file, or CI config.
This pass indexes every text file in the repo (excluding vendored/generated and
bulk-data trees) and re-counts each candidate.

Prose is not a call, so mentions in PROSE_SUFFIXES never count as evidence of life.
Without that rule the sweep defeats itself: its own report names every candidate it
found, so committing the report turns all of them LIVE and a re-run finds nothing.

Verdict per candidate:
  CONFIRMED    - the name appears exactly once in the whole repo: its own def.
  PROSE-ONLY   - written about somewhere, called from nowhere.
  SAME-FILE-ONLY appears only in its defining file (could be a doc/log mention).
  LIVE         - appears in some other executable file -> the sweep was wrong, discard.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
report_path = Path(sys.argv[2])
out_path = Path(sys.argv[3])

SKIP_DIRS = {
    "node_modules", ".venv", "venv", ".git", "__pycache__", "site-packages",
    "dist", "build", ".next", "coverage", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", "data", "logs", "backups", "outputs", ".DS_Store",
}
SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".parquet",
    ".pkl", ".h5", ".npy", ".npz", ".woff", ".woff2", ".ttf", ".mp4", ".lock",
}
# Indexed, but a mention here is documentation about a name, not a use of it.
PROSE_SUFFIXES = {".md", ".markdown", ".rst", ".txt"}
MAX_BYTES = 3_000_000

rep = json.load(open(report_path))
cand_names = {c["name"] for c in rep["pass_a_defined_never_called"]}
cand_keys = {c["key"] for c in rep["pass_b_returned_never_read"]}
wanted = cand_names | cand_keys
print(f"verifying {len(cand_names)} names + {len(cand_keys)} keys", file=sys.stderr)

pattern = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, wanted), key=len, reverse=True)) + r")\b"
)

# token -> list of (relpath, lineno)
hits = defaultdict(list)
files_scanned = 0
for p in ROOT.rglob("*"):
    if not p.is_file():
        continue
    if any(part in SKIP_DIRS for part in p.parts):
        continue
    if p.suffix.lower() in SKIP_SUFFIXES:
        continue
    try:
        if p.stat().st_size > MAX_BYTES:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        continue
    files_scanned += 1
    rel = str(p.relative_to(ROOT))
    for lineno, line in enumerate(txt.splitlines(), 1):
        for m in pattern.finditer(line):
            hits[m.group(1)].append((rel, lineno))

print(f"indexed {files_scanned} text files", file=sys.stderr)


def classify(cand, site_field, get_files):
    token = cand[site_field]
    h = hits.get(token, [])
    deffiles = set(get_files(cand))
    elsewhere = [(f, ln) for f, ln in h if f not in deffiles]
    called = [(f, ln) for f, ln in elsewhere
              if Path(f).suffix.lower() not in PROSE_SUFFIXES]
    if called:
        return "LIVE", called
    if elsewhere:
        return "PROSE-ONLY", elsewhere
    # every mention is inside the defining file(s)
    if len(h) <= len(deffiles):
        return "CONFIRMED", h
    return "SAME-FILE-ONLY", h


out_a = []
for c in rep["pass_a_defined_never_called"]:
    verdict, h = classify(c, "name", lambda x: set(x["files"]))
    c["verdict"] = verdict
    c["mentions"] = [f"{f}:{ln}" for f, ln in h][:8]
    c["n_mentions"] = len(h)
    out_a.append(c)

out_b = []
for c in rep["pass_b_returned_never_read"]:
    verdict, h = classify(c, "key", lambda x: set(x["files"]))
    c["verdict"] = verdict
    c["mentions"] = [f"{f}:{ln}" for f, ln in h][:8]
    c["n_mentions"] = len(h)
    out_b.append(c)

import collections
print("\n=== PASS A verdicts ===")
for k, v in collections.Counter(c["verdict"] for c in out_a).most_common():
    print(f"  {v:4}  {k}")
print("=== PASS A CONFIRMED, by surface ===")
for k, v in collections.Counter(c["surface"] for c in out_a if c["verdict"] == "CONFIRMED").most_common():
    print(f"  {v:4}  {k}")
print("\n=== PASS B verdicts ===")
for k, v in collections.Counter(c["verdict"] for c in out_b).most_common():
    print(f"  {v:4}  {k}")

json.dump({"pass_a": out_a, "pass_b": out_b, "meta": rep["meta"]},
          open(out_path, "w"), indent=1)
print(f"\nwrote {out_path}")
