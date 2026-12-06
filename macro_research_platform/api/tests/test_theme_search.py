"""Thematic filing search (THEME): query checks, EDGAR hit grouping, new-to-theme flags, quarterly trend and snippets.
EDGAR full-text search is replaced by a fake; no network."""
from datetime import date

import pytest

from api.marketdata import theme_search as ts


def hit(cik, adsh, name, filed, form="10-Q", doc="main.htm", file_type=None, tickers="ACME"):
    return {"_id": f"{adsh}:{doc}", "_source": {
        "ciks": [f"{cik:010d}"], "display_names": [f"{name}  ({tickers})  (CIK {cik:010d})" if tickers else f"{name}  (CIK {cik:010d})"],
        "file_date": filed, "form": form, "root_forms": [form], "adsh": adsh, "sics": ["2834"],
        "file_type": file_type or form}}


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    from api.marketdata import core
    monkeypatch.setattr(core, "_cached", lambda key, ttl, fn, *a, **k: fn())
    from api.marketdata import fundamental_screen as fs
    monkeypatch.setattr(fs, "load_table", lambda: {"rows": [
        {"cik": 1, "symbol": "ACME", "name": "Acme Corp", "sector": "Health Care", "market_cap": 5e9, "factor_value": 70}]})


def fake_efts(windows):
    """windows: {(startdt, enddt): [hits]} — pages them 2 at a time like EDGAR does 100."""
    calls = []

    def f(params):
        calls.append(params)
        docs = windows.get((params["startdt"], params["enddt"]), [])
        off = params["from"]
        return {"hits": {"total": {"value": len(docs), "relation": "eq"}, "hits": docs[off:off + 2]}}
    f.calls = calls
    return f


def test_query_validation():
    assert ts.validate_query('  "data  center"   power ') == '"data center" power'
    for bad in ("ab", "x" * 201, '"unclosed phrase'):
        with pytest.raises(ValueError):
            ts.validate_query(bad)


def test_display_name_and_url_parsing():
    assert ts.parse_display("BOX INC  (BOX, BXCAP)  (CIK 0001372612)") == ("BOX INC", ["BOX", "BXCAP"])
    assert ts.parse_display("Private Co  (CIK 0000000009)") == ("Private Co", [])
    h = hit(59478, "0000059478-26-000108", "ELI LILLY & Co", "2026-11-05", doc="lly-20260930.htm")
    assert ts.doc_url(h) == "https://www.sec.gov/Archives/edgar/data/59478/000005947826000108/lly-20260930.htm"


def test_search_groups_companies_and_flags_new(monkeypatch):
    today = date(2026, 12, 6)
    cur = [hit(1, "a-1", "ACME CORP", "2026-11-01"),
           hit(1, "a-1", "ACME CORP", "2026-11-01", doc="ex99.htm", file_type="EX-99.1"),   # an exhibit of the same filing
           hit(1, "a-2", "ACME CORP", "2026-08-01", form="10-K"),
           hit(2, "b-1", "NEWCO INC", "2026-10-15", tickers="NEWC"),
           hit(3, "c-1", "QUIET LLC", "2026-07-01", tickers="")]
    prev = [hit(1, "a-0", "ACME CORP", "2026-03-01"), hit(3, "c-0", "QUIET LLC", "2026-02-01", tickers="")]
    f = fake_efts({("2026-06-10", "2026-12-06"): cur, ("2025-12-12", "2026-06-09"): prev})
    monkeypatch.setattr(ts, "_efts", f)
    r = ts.search("tariff", "periodic", 180, today=today)
    assert r["window"] == {"start": "2026-06-10", "end": "2026-12-06"}
    assert r["documents"] == 5 and r["documents_read"] == 5 and r["complete"]
    by = {c["cik"]: c for c in r["companies"]}
    acme = by[1]
    assert acme["symbol"] == "ACME" and acme["filings"] == 2 and acme["documents"] == 3
    assert acme["first"] == "2026-08-01" and acme["latest"] == "2026-11-01" and acme["latest_url"].endswith("/main.htm")
    assert acme["forms"] == ["10-K", "10-Q"] and acme["sector"] == "Health Care" and acme["profile"]["factor_value"] == 70
    assert not acme["new"] and by[2]["new"] and not by[3]["new"]
    assert by[2]["symbol"] == "NEWC" and by[3]["symbol"] is None
    assert r["companies"][0]["cik"] == 1 and r["new_count"] == 1 and r["sectors"] == [("Health Care", 1)]
    assert all(c["forms"] == "10-K,10-Q,20-F,40-F" for c in f.calls)


def test_search_rejects_unknown_forms_and_windows():
    with pytest.raises(ValueError):
        ts.search("tariff", "everything", 180)
    with pytest.raises(ValueError):
        ts.search("tariff", "periodic", 45)


def test_trend_per_quarter_with_yardstick(monkeypatch):
    def f(params):
        n = 5 if params["q"] == "tariff" else 1000
        return {"hits": {"total": {"value": n, "relation": "eq"}, "hits": []}}
    monkeypatch.setattr(ts, "_efts", f)
    r = ts.trend("tariff", "periodic", n=3, today=date(2026, 12, 6))
    assert [q["quarter"] for q in r["quarters"]] == ["2026Q2", "2026Q3", "2026Q4"]
    assert r["quarters"][0]["per_1000"] == 5.0 and not r["quarters"][0]["partial"] and r["quarters"][-1]["partial"]
    assert r["quarters"][-1]["end"] == "2026-12-06"


def test_snippets_and_terms():
    assert ts._terms('"data center" power OR -crypto AND ai') == ["data center", "power", "ai"]
    text = ts.html_to_text("<html><style>x{}</style><p>Our results &amp; outlook.</p><p>We sell semaglutide in "
                           "many markets. Later, Semaglutide sales rose.</p></html>")
    assert "x{}" not in text and "&amp;" not in text
    snips = ts.extract_snippets(text, '"GLP-1" OR semaglutide', width=40)
    assert len(snips) == 2 and "semaglutide" in snips[0] and "Semaglutide" in snips[1]
    assert ts.extract_snippets(text, "-crypto OR") == []


def test_snippet_only_reads_sec_archive_urls():
    for bad in ("https://evil.example.com/x.htm", "https://www.sec.gov/cgi-bin/browse-edgar?x=1",
                "https://www.sec.gov/Archives/edgar/data/1/000000000000000001/../../x"):
        with pytest.raises(ValueError):
            ts.snippet(bad, "tariff")
