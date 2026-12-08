"""World central-bank watch (api/marketdata/cbwatch.py): phrase scoring, decision actions, feed parsing and
classification, history windows, and the route — all offline (fetch is a fixture)."""
from __future__ import annotations

from datetime import date

import pytest

from api.marketdata import cbwatch as cb
from api.marketdata.core import Upstream


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STORE", tmp_path / "cbwatch")


def test_tone_longest_match_no_overlap_and_negation_stays_in_clause():
    t = cb.tone("There will be no rate cuts. Quantitative tightening continues; inflation remains too high. "
                "The labour market is cooling.")
    assert t["hawkish"] == {"quantitative tightening": 1, "inflation remains too high": 1}   # not also "tightening"
    assert t["dovish"] == {"labour market is cooling": 1}                                     # not also "cooling"
    assert t["negated"] == {"rate cuts": 1}
    assert t["label"] == "balanced" or t["label"] == "hawkish"
    assert t["score"] == pytest.approx((2 - 1) / t["words"] * 1000, abs=0.01)


def test_house_style_words_do_not_score():
    assert cb.tone("Price stability is our mandate and the economy is robust.")["score"] == 0


@pytest.mark.parametrize("title,text,want", [
    ("Federal Reserve issues FOMC statement", "Recent indicators … The Committee decided to maintain the target range", "hold"),
    ("Federal Reserve issues FOMC statement", "the Committee decided to lower the target range", "cut"),
    ("Bank rate increased to 4% - November 2026 Monetary Policy Summary", "", "hike"),
    ("Bank Rate maintained at 3.75% - July 2026", "", "hold"),
    ("Bank of Canada raises the policy rate by 25 basis points to 2½%", "", "hike"),
    ("Statement on Monetary Policy", "encourage the overnight call rate to remain at around 1.25 percent", None),
])
def test_action(title, text, want):
    assert cb.action(title, text) == want


def test_action_ignores_loose_wording_in_body_text():
    # a page body talks about raising and cutting in every context; only the decision sentence counts
    assert cb.action("Federal Reserve issues FOMC statement", "markets expect rates to be raised next year") is None


FEED = """<rss><channel>
<item><title>Philip R. Lane: Monetary policy now</title><link>https://www.ecb.europa.eu//press/key/date/2026/html/sp1.en.html</link>
<pubDate>Mon, 23 Nov 2026 15:30:00 +0100</pubDate></item>
<item><title><![CDATA[ECB expands collateral]]></title><link>https://www.ecb.europa.eu//press/pr/date/2026/html/pr1.en.html</link>
<pubDate>Mon, 23 Nov 2026 11:00:00 +0100</pubDate></item>
<item><title>Monetary policy decisions</title><link>https://www.ecb.europa.eu//press/pr/date/2026/html/pr2.en.html</link>
<dc:date>2026-10-29T14:15:00+01:00</dc:date></item>
</channel></rss>"""


def test_parse_feed_dates_links_and_ecb_classification():
    items = cb.parse_feed(FEED)
    assert [i["date"] for i in items] == ["2026-11-23", "2026-11-23", "2026-10-29"]
    assert items[0]["link"].startswith("https://www.ecb.europa.eu/press/key/")          # the double slash is fixed
    ecb = next(b for b in cb.BANKS if b["id"] == "ecb")
    assert [ecb["kind"](i) for i in items] == ["speech", None, "decision"]
    assert ecb["speaker"](items[0]) == "Philip R. Lane"


def test_speakers_and_kinds_elsewhere():
    banks = {b["id"]: b for b in cb.BANKS}
    boe = {"title": "The low-gear labour market − speech by Clare Lombardelli", "link": "https://x/speech/2026/a", "feed": 0}
    assert banks["boe"]["kind"](boe) == "speech" and banks["boe"]["speaker"](boe) == "Clare Lombardelli"
    boj = {"title": "Speech by Board Member TAKATA at a Meeting", "link": "http://www.boj.or.jp/en/x.htm"}
    assert banks["boj"]["kind"](boj) == "speech" and banks["boj"]["speaker"](boj) == "TAKATA"
    assert banks["boj"]["kind"]({"title": "BOJ Current Account Balances by Sector", "link": "x"}) is None
    news = {"title": "Bank of Canada Governor to step down in June", "link": "https://www.bankofcanada.ca/2026/11/x/", "feed": 1}
    assert banks["boc"]["kind"](news) is None                                          # press release, not a decision
    assert banks["boc"]["kind"]({**news, "title": "Bank of Canada maintains the policy rate at 2¼%"}) == "decision"
    assert banks["boc"]["kind"]({"title": "Media Availability: Club", "link": "https://www.bankofcanada.ca/multimedia/a", "feed": 0}) is None
    fed = {"title": "Waller, Opening Remarks", "link": "https://www.federalreserve.gov/newsevents/speech/waller20261120a.htm"}
    assert banks["fed"]["kind"](fed) == "speech" and banks["fed"]["speaker"](fed) == "Waller"


def test_summary_windows():
    rows = [{"date": "2026-11-20", "score": 2.0}, {"date": "2026-11-01", "score": 0.0},
            {"date": "2026-10-01", "score": -1.0}, {"date": "2026-06-01", "score": 9.0}, {"date": "2026-11-21", "score": None}]
    s = cb.summarise(rows, date(2026, 11, 24))
    assert s["mean_30d"] == 1.0 and s["n_30d"] == 2 and s["mean_prior_60d"] == -1.0 and s["n_prior_60d"] == 1
    assert s["change"] == 2.0 and s["label"] == "hawkish"


SPEECH = ("<html><nav><p>" + "menu item " * 10 + "</p></nav><p>We use cookies to make this site work and that is a long "
          "enough sentence to pass the length filter.</p>" + "<p>" + "Inflation remains too high and further tightening "
          "may be needed to bring it down to target over the medium term. " * 12 + "</p></html>")


def _fixture_fetch(fail=()):
    feeds = {"https://www.ecb.europa.eu/rss/press.html": FEED.encode()}

    def fetch(url):
        if any(f in url for f in fail):
            raise ConnectionError("HTTP 503")
        if url in feeds:
            return feeds[url]
        if url.endswith(".xml") or "rss" in url or "/feed/" in url:
            return b"<rss><channel></channel></rss>"
        return SPEECH.encode()
    return fetch


def test_build_scores_items_keeps_history_and_reports_feed_failures():
    d = cb.build(fetch=_fixture_fetch(fail=("boj.or.jp",)), today=date(2026, 11, 24))
    banks = {b["id"]: b for b in d["banks"]}
    ecb = banks["ecb"]
    assert ecb["status"] == "ok" and [r["kind"] for r in ecb["items"]] == ["speech", "decision"]
    assert all(r["score"] > 0 and r["label"] == "hawkish" for r in ecb["items"])
    assert "cookie" not in str(ecb["items"][0]["hawkish"]) and ecb["summary"]["n_30d"] == 2
    assert ecb["latest_decision"]["date"] == "2026-10-29"
    assert banks["boj"]["status"] == "unavailable" and "HTTP 503" in banks["boj"]["reasons"][0]
    assert banks["boe"]["status"] == "unavailable" and banks["boe"]["items"] == []    # empty feeds: nothing to read
    # history survives a feed rolling over: a later build with an empty ECB feed still averages the old items
    rolled = ("<rss><item><title>ECB expands collateral</title><link>https://www.ecb.europa.eu/press/pr/x.html</link>"
              "<pubDate>Tue, 24 Nov 2026 11:00:00 +0100</pubDate></item></rss>").encode()
    d2 = cb.build(fetch=lambda u: rolled if "rss" in u or "feed" in u or u.endswith(".xml") else SPEECH.encode(),
                  today=date(2026, 11, 25))
    assert next(b for b in d2["banks"] if b["id"] == "ecb")["summary"]["n_30d"] == 2


def test_build_raises_upstream_when_every_feed_fails():
    with pytest.raises(Upstream):
        cb.build(fetch=_fixture_fetch(fail=("http",)), today=date(2026, 11, 24))


def test_unreadable_page_is_listed_without_a_score():
    def fetch(url):
        if url == "https://www.ecb.europa.eu/rss/press.html":
            return FEED.encode()
        if "rss" in url or "feed" in url or url.endswith(".xml"):
            return b"<rss></rss>"
        return b"<html><p>Page not found.</p></html>"
    ecb = next(b for b in cb.build(fetch=fetch, today=date(2026, 11, 24))["banks"] if b["id"] == "ecb")
    assert ecb["items"][0]["score"] is None and "no readable text" in ecb["items"][0]["error"]


def test_route(monkeypatch):
    from fastapi.testclient import TestClient
    from api.main import app
    monkeypatch.setattr(cb, "cbwatch", lambda: {"banks": [], "method": "m", "source": "s", "as_of": "x"})
    r = TestClient(app).get("/api/v1/mkt/cbwatch")
    assert r.status_code in (200, 401)
    if r.status_code == 200:
        assert r.json()["method"] == "m"

    def down():
        raise Upstream("No central-bank feed answered")
    monkeypatch.setattr(cb, "cbwatch", down)
    r = TestClient(app).get("/api/v1/mkt/cbwatch")
    assert r.status_code in (503, 401)
