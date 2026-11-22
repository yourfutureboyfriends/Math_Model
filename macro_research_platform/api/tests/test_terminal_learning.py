import json
from datetime import date, timedelta

from api.ml.release_opinion import opinion
from api.ml.terminal_inputs import load


def test_monthly_ingestion_waits_for_completed_month(tmp_path):
    (tmp_path / 'stock_ideas_log.json').write_text(json.dumps([
        {'date': '2026-10-29', 'benchmark': 'ACWI', 'buy': []},
        {'date': '2026-11-01', 'benchmark': 'ACWI', 'buy': [1]}]))
    values = load(tmp_path, date(2026, 11, 20))
    assert values['desk_buy_count'] == {'2026-11': 0}
    assert values['desk_value_breadth'] == {}


def test_future_releases_never_change_opinion():
    start = date(2010, 1, 1)
    rows = [{'event': 'us_cpi', 'date': (start + timedelta(days=i*30)).isoformat(),
             'surprise_z': (-1)**i} for i in range(85)]
    cutoff = start + timedelta(days=75*30)
    estimate = opinion(rows, 'us_cpi', cutoff)
    assert estimate == opinion(list(reversed(rows[:75])), 'us_cpi', cutoff)
    assert estimate['evaluated'] == 38 and estimate['forecast'] < 0
