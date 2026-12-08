"""The suite's live-data guard (api/tests/_data_guard.py) refuses writes into data/ and allows everything else."""
import os
import sqlite3

import pytest

from api.tests import _data_guard as G

pytestmark = pytest.mark.skipif(G.MODE != "block", reason="guard not in block mode")
PROBE = os.path.join(G.DATA, "processed", "_guard_probe_never_written")


def test_writes_renames_and_databases_under_data_are_refused(tmp_path):
    before = dict(G.attempts)
    with pytest.raises(PermissionError):
        open(PROBE + ".txt", "w")
    with pytest.raises(PermissionError):
        sqlite3.connect(PROBE + ".sqlite")
    from pathlib import Path
    with pytest.raises(PermissionError):
        sqlite3.connect(Path(PROBE + ".sqlite"))          # a Path, not a str
    src = tmp_path / "x"
    src.write_text("x")
    with pytest.raises(PermissionError):
        os.replace(src, PROBE + ".json")
    assert not any(os.path.exists(PROBE + ext) for ext in (".txt", ".sqlite", ".json"))
    # the probes are expected here; keep them out of the end-of-run list of real offenders
    G.attempts.clear()
    G.attempts.update(before)


def test_reads_and_other_folders_are_allowed(tmp_path):
    (tmp_path / "ok.txt").write_text("fine")
    sqlite3.connect(str(tmp_path / "ok.sqlite")).close()
    sqlite3.connect(":memory:").close()
    assert os.listdir(G.DATA)


def test_target_resolves_relative_and_uri_paths():
    assert G._target(os.path.join(G.DATA, "processed", "a.json")) == os.path.join("processed", "a.json")
    assert G._target("file:" + os.path.join(G.DATA, "x.sqlite") + "?mode=ro") == "x.sqlite"
    assert G._target(":memory:") is None and G._target(3) is None
    from pathlib import Path
    assert G._target(Path(G.DATA) / "y.sqlite") == "y.sqlite"


def test_read_only_uri_connections_are_allowed():
    import glob
    dbs = glob.glob(os.path.join(G.DATA, "processed", "*.sqlite"))
    if not dbs:
        pytest.skip("no database under data/processed")
    sqlite3.connect(f"file:{dbs[0]}?mode=ro", uri=True).close()
