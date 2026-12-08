"""Revision history and point-in-time queries for the receipts archive (isolated research root)."""
import sqlite3
import threading
from datetime import datetime, timezone

import pytest

from api.ml import data_contracts as D, research_ledger as L


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(L, 'ROOT', tmp_path)
    return tmp_path


T = lambda d, h=0: datetime(2026, 11, d, h, tzinfo=timezone.utc)


def test_reversions_and_repeated_values_are_all_recorded(root):
    for day, value in ((1, 100.), (2, 105.), (3, 100.), (4, 105.)):
        D.receive('s', {'2026-09': value}, T(day), 'v')
    h = D.history('s', '2026-09')
    assert [e['value'] for e in h] == [100., 105., 100., 105.]
    assert [e['kind'] for e in h] == ['first', 'revision', 'reversion', 'reversion']
    assert [e['previous_value'] for e in h] == [None, 100., 105., 100.]
    assert D.first_observed('s')['2026-09']['value'] == 100.
    assert D.latest('s')['2026-09']['value'] == 105.


def test_duplicate_ingestion_is_idempotent(root):
    D.receive('s', {'2026-09': 1.}, T(1), 'v')
    assert D.receive('s', {'2026-09': 1.}, T(1), 'v') == (0, 0)
    assert D.receive('s', {'2026-09': 1.}, T(2), 'v') == (0, 0)  # unchanged value later: no event
    assert len(D.history('s', '2026-09')) == 1


def test_cutoff_boundaries_and_unknown_history(root):
    D.receive('s', {'2026-08': 1., '2026-09': 2.}, T(1, 12), 'v')
    D.receive('s', {'2026-09': 3.}, T(2, 12), 'v')
    assert D.as_known_at('s', T(1, 11)) == {}  # nothing invented before the archive saw it
    assert D.as_known_at('s', T(1, 12))['2026-09']['value'] == 2.  # inclusive at the exact receipt time
    assert D.as_known_at('s', T(2, 11))['2026-09']['value'] == 2.
    assert D.as_known_at('s', '2026-11-02T12:00:00+00:00')['2026-09']['value'] == 3.
    assert D.as_known_at('s', '2026-11-02T13:00:00+01:00')['2026-09']['value'] == 3.  # same instant, other zone
    with pytest.raises(ValueError):
        D.as_known_at('s', '2026-11-02T12:00:00')  # naive time refused


def test_out_of_order_and_tied_receipts(root):
    D.receive('s', {'p': 10.}, T(5), 'v')
    D.receive('s', {'p': 9.}, T(3), 'v')   # arrives late, describes an earlier time
    D.receive('s', {'p': 11.}, T(5), 'v')  # same receipt time as the first, different value
    h = D.history('s', 'p')
    assert [e['value'] for e in h] == [9., 10., 11.]
    assert h[0]['out_of_order'] and h[2]['tie']
    assert D.as_known_at('s', T(4))['p']['value'] == 9.
    assert D.as_known_at('s', T(5))['p']['value'] == 11.  # tie: later ingestion wins, deterministically
    assert D.first_observed('s')['p']['value'] == 9.


def test_release_time_is_kept_separate_from_receipt_time(root):
    D.receive('s', {'2026-08': 1., '2026-09': 2.}, T(10), 'v', released_at='2026-11-09T07:43:01-05:00')
    first = D.first_observed('s')
    assert first['2026-09']['released_at'].startswith('2026-11-09T12:43:01') and first['2026-09']['release_basis'] == 'provider'
    assert first['2026-08']['released_at'] is None and first['2026-08']['release_basis'] == 'unknown'


def test_concurrent_writers_record_each_change_once(root):
    D.receive('s', {'p': 0.}, T(1), 'v')
    errors = []

    def write(day):
        try:
            D.receive('s', {'p': float(day)}, T(day), 'v')
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=write, args=(d,)) for d in (2, 3, 4, 5) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert [e['value'] for e in D.history('s', 'p')] == [0., 2., 3., 4., 5.]


def test_events_are_append_only(root):
    D.receive('s', {'p': 1.}, T(1), 'v')
    with D.receipts_db() as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute('DELETE FROM observations')
        with pytest.raises(sqlite3.IntegrityError):
            c.execute('UPDATE observations SET value=2')


def test_v1_database_migrates_without_losing_or_upgrading_evidence(root):
    with sqlite3.connect(root / 'receipts.sqlite') as c:
        c.execute('CREATE TABLE receipts (series TEXT, period TEXT, value REAL, first_seen TEXT, version TEXT, PRIMARY KEY(series, period))')
        c.execute('CREATE TABLE revisions (series TEXT, period TEXT, previous REAL, revised REAL, seen TEXT, version TEXT, PRIMARY KEY(series, period, revised))')
        c.execute("INSERT INTO receipts VALUES('s','p',100,'2026-11-01T00:00:00+00:00','v1')")
        c.execute("INSERT INTO revisions VALUES('s','p',100,105,'2026-11-02T00:00:00+00:00','v2')")
    status = D.migration_status()
    assert status['schema'] == 2 and status['migration']['first_receipts'] == 1 and status['migration']['revision_rows'] == 1
    h = D.history('s', 'p')
    assert [e['value'] for e in h] == [100., 105.]
    assert h[1]['provenance'] == 'migrated_v1_revision_incomplete'
    D.migration_status()  # idempotent: re-opening does not migrate twice
    assert len(D.history('s', 'p')) == 2
    with sqlite3.connect(root / 'receipts.sqlite') as c:  # v1 rows untouched
        assert c.execute('SELECT count(*) FROM revisions').fetchone()[0] == 1
    D.receive('s', {'p': 100.}, '2026-11-03T00:00:00+00:00', 'v3')
    assert D.history('s', 'p')[-1]['kind'] == 'reversion'
