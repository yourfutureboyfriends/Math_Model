"""Research assistant: the citation check (api/ai/grounding.py), source links, the comparison and central-bank
document tools (api/ai/doc_search.py), and the chat loop returning both — offline."""
import hashlib
import json

import pytest

from api.ai import assistant, doc_search, grounding

SRC = {1: '[1] source: SEC\n{"revenue":391035000000,"growth":0.0202,"margin":46.21,"date":"2026-09-27"}',
       2: '[2] source: Yahoo\n{"price":227.48,"pe":34.6}'}
OK = {1: True, 2: True}


def test_supported_figures_allow_rounding_percent_and_scale():
    r = grounding.check("Revenue was **$391.0 billion** in 2026, up 2.0% [1]. Gross margin was 46.2% [1]. "
                        "The shares trade at 227.48, or 34.6x earnings [2].", SRC, OK)
    assert r["figures_checked"] == 5 and r["figures_supported"] == 5 and r["unsupported"] == []
    assert r["figures_uncited"] == 0 and r["bad_citations"] == []


def test_invented_or_miscited_figures_are_flagged():
    r = grounding.check("Revenue was $412 billion [1]. The P/E is 34.6 [1]. Margins should reach 50% next year.", SRC, OK)
    assert [u["figure"] for u in r["unsupported"]] == ["$412 billion", "34.6"]        # wrong number; right number, wrong source
    assert r["figures_uncited"] == 1


def test_bad_citation_numbers_and_failed_tools():
    r = grounding.check("Price 227.48 [2]. Something [7].", SRC, {1: True, 2: False})
    assert r["bad_citations"] == [2, 7] and r["figures_supported"] == 0


def test_years_counts_and_ordinals_are_not_figures():
    assert grounding.check("In 2026 the 3 segments ranked 1st [1].", SRC, OK)["figures_checked"] == 0


def test_links_from_nested_results():
    raw = {"companies": [{"company": "AAPL", "passages": [{"company": "AAPL", "filing": "10-K filed 2026-11-01", "url": "https://sec.gov/a"},
                                                         {"company": "AAPL", "filing": "10-Q", "url": "https://sec.gov/a"}]},
                         {"company": "MSFT", "passages": [{"company": "MSFT", "filing": "10-K", "url": "https://sec.gov/b"}]}]}
    assert grounding.links(raw) == [{"url": "https://sec.gov/a", "label": "AAPL · 10-K filed 2026-11-01"},
                                    {"url": "https://sec.gov/b", "label": "MSFT · 10-K"}]
    assert grounding.links("not json {") == []


def test_compare_filings_reports_each_company_and_gaps(monkeypatch):
    from api.marketdata import bbgplus

    def fake(sym, query, limit):
        if sym == "ZZZZ":
            raise ValueError("No filings found for ZZZZ")
        return {"hits": [{"form": "10-K", "filed": "2026-11-01", "period": "2026-09-27", "section": "Item 1A", "url": f"https://sec/{sym}",
                          "text": f"{sym} tariff text"}], "documents": [{"form": "10-K", "filed": "2026-11-01"}]}
    monkeypatch.setattr(bbgplus, "filing_search", fake)
    r = doc_search.compare_filings("aapl, msft zzzz aapl", "tariff impact")
    assert [c["company"] for c in r["companies"]] == ["AAPL", "MSFT", "ZZZZ"]
    assert r["companies"][0]["passages"][0]["url"] == "https://sec/AAPL" and "No filings" in r["companies"][2]["error"]
    with pytest.raises(ValueError):
        doc_search.compare_filings([], "x")


def test_central_bank_search_ranks_stored_passages(tmp_path, monkeypatch):
    from api.marketdata import cbwatch
    monkeypatch.setattr(cbwatch, "STORE", tmp_path)
    docs = {"https://ecb/1": ("ecb", "Lane", "Wage growth remains strong and services inflation is sticky. " * 12),
            "https://boe/2": ("boe", "Bailey", "The balance sheet will shrink gradually through gilt sales. " * 12)}
    hist = {}
    for link, (bank, who, text) in docs.items():
        hist[link] = {"bank": bank, "date": "2026-11-20", "kind": "speech", "speaker": who, "title": "t", "score": 1.0}
        (tmp_path / ("doc_" + hashlib.sha1(link.encode()).hexdigest()[:20] + ".txt")).write_text(text)
    (tmp_path / "history.json").write_text(json.dumps(hist))
    r = doc_search.central_bank_search("wage growth")
    assert r["passages"][0]["bank"] == "European Central Bank" and r["passages"][0]["url"] == "https://ecb/1"
    assert r["documents_searched"] == 2
    assert doc_search.central_bank_search("wage growth", bank="England")["passages"] == []


def test_chat_returns_links_and_the_check(monkeypatch):
    monkeypatch.setattr(assistant, "config", lambda: {"provider": "fake", "available": True, "model": "m", "models": ["m"],
                                                     "base_url": "x", "key": "k", "note": ""})
    monkeypatch.setitem(assistant.TOOLS, "compare_filings", (lambda symbols, query: {"companies": [{"company": "AAPL", "passages": [
        {"company": "AAPL", "filing": "10-K", "url": "https://sec/aapl", "text": "tariffs cost $1.1 billion"}]}]},
        "c", assistant.TOOLS["compare_filings"][2]))
    script = [{"content": "", "tool_calls": [{"id": "a", "type": "function", "function": {"name": "compare_filings",
                                                                                      "arguments": json.dumps({"symbols": ["AAPL"], "query": "tariff"})}}]},
              {"content": "Apple says tariffs cost $1.1 billion [1], and $9 billion more next year [1]."}]
    monkeypatch.setattr(assistant, "_complete", lambda cfg, msgs, model: script.pop(0))
    out = assistant.chat([{"role": "user", "content": "tariffs?"}])
    c = out["citations"][0]
    assert c["label"] == "compare filings AAPL “tariff”" and c["links"] == [{"url": "https://sec/aapl", "label": "AAPL · 10-K"}]
    assert c["target"] == {"mode": "markets", "code": "DS", "symbol": None}
    v = out["verification"]
    assert v["figures_checked"] == 2 and v["figures_supported"] == 1 and v["unsupported"][0]["figure"] == "$9 billion"


def test_rate_limit_is_waited_out_then_reported(monkeypatch):
    class R:
        def __init__(self, code, text="", body=None):
            self.status_code, self.text, self.headers, self._b = code, text, {}, body
            self.ok = code < 400

        def json(self):
            return self._b
    replies = [R(429, "Please try again in 2.3175s."), R(200, body={"choices": [{"message": {"content": "hi"}}]})]
    monkeypatch.setattr(assistant.requests, "post", lambda *a, **k: replies.pop(0))
    waits = []
    out = assistant._post({"base_url": "x", "key": "k", "provider": "groq"}, {}, sleep=waits.append)
    assert out["choices"][0]["message"]["content"] == "hi" and waits == [pytest.approx(2.8175)]
    monkeypatch.setattr(assistant.requests, "post", lambda *a, **k: R(429, "try again in 90s"))
    waits.clear()
    with pytest.raises(RuntimeError, match="per-minute token limit"):
        assistant._post({"base_url": "x", "key": "k", "provider": "groq"}, {}, sleep=waits.append)
    assert waits == [assistant.RATE_LIMIT_MAX_WAIT] * assistant.RATE_LIMIT_TRIES


def test_other_citation_styles_dates_and_form_names():
    assert grounding.normalise("wages are muted【1†L5-L7】.") == "wages are muted[1]."
    assert grounding.normalise("margins around **10%**【1】.") == "margins around **10%**[1]."      # the short form too
    r = grounding.check("On Nov 26, 2026 the 10-K and 10‑Q (filed 13 Nov) showed revenue of 391,035 million【1†L2】.", SRC, OK)
    assert r["figures_checked"] == 1 and r["figures_supported"] == 1 and r["figures_uncited"] == 0


def test_optional_tool_arguments_accept_null():
    specs = {s["function"]["name"]: s["function"]["parameters"] for s in assistant.tool_specs()}
    cb = specs["search_central_banks"]
    assert cb["properties"]["bank"]["type"] == ["string", "null"] and cb["properties"]["query"]["type"] == "string"
    assert specs["get_earnings_call"]["properties"]["query"]["type"] == ["string", "null"]
    ok, _ = assistant.run_tool("search_central_banks", {"query": "zzzz", "bank": None})
    assert ok
