"""Earnings-call sentiment (CSNT): word scoring with negation and boilerplate removal, splitting a call into prepared
remarks / management answers / analyst questions, guidance direction by proximity, change against the company's own
history, rising words without people's names — all on synthetic calls, offline."""
import pytest

from api.marketdata import call_sentiment as cs


def P(speaker, text):
    return {"speaker": speaker, "text": text}


def call(cid, date, ceo_text, answer_text="We are confident.", analyst_text="Can you talk about margins?", extra=()):
    return {"id": cid, "date": date, "fiscal_year": 2026, "fiscal_quarter": 1, "paragraphs": [
        P("Operator", "Good day and welcome. Later we will hold a question-and-answer session."),
        P("Jane IR", "This call contains forward-looking statements with risks and uncertainties that may differ materially."),
        P("Sam CEO", ceo_text),
        *extra,
        P("Operator", "Our first question is from Erik Woodring of Morgan Stanley. Please go ahead."),
        P("Erik Woodring", analyst_text),
        P("Sam CEO", answer_text),
        P("Pat CFO", "Our cost discipline keeps working."),
        P("Operator", "Our next question comes from the line of Amit Daryanani with Evercore."),
        P("Amit Daryanani", "Thanks. Demand looks weak, is there a risk?"),
    ]}


def test_scoring_counts_negation_and_ignores_safe_harbour():
    c = cs.score_text("Revenue was strong and margins improved, but demand was not strong and costs were a headwind.")
    assert (c["pos"], c["neg"]) == (2, 2)                          # strong, improved | not strong, headwind
    assert cs.score_text("liability tax cost growth")["pos"] + cs.score_text("liability tax cost growth")["neg"] == 0
    assert cs.score_text(cs.strip_boilerplate("These statements involve risks and uncertainties that could differ materially. "
                                             "Results were excellent."))["neg"] == 0
    s = cs._summ({"words": 1000, "pos": 30, "neg": 10, "unc": 5})
    assert s["tone"] == pytest.approx(0.5) and s["positive_per_1k"] == 30 and s["uncertainty_per_1k"] == 5


def test_a_call_splits_into_prepared_answers_and_questions_by_the_operators_introductions():
    sp = cs.split_call(call(1, "2026-05-01", "Record quarter.")["paragraphs"])
    assert sp["has_qa"]
    assert sp["analysts"] == ["Amit Daryanani", "Erik Woodring"]
    assert [p["speaker"] for p in sp["answers"]] == ["Sam CEO", "Pat CFO"]      # CFO only spoke in Q&A: still management
    assert {p["speaker"] for p in sp["prepared"]} == {"Jane IR", "Sam CEO"}
    assert all(p["speaker"] != "Operator" for k in ("prepared", "answers", "questions") for p in sp[k])


def test_guidance_direction_is_the_word_nearest_the_guidance_word():
    g = cs.guidance([P("CFO", "We are raising our full-year guidance to 12%."),
                     P("CFO", "We reaffirm the outlook, even though costs increased sharply because of freight across every region this year."),
                     P("CFO", "Revenue increased. Guidance is on the website.")])
    assert g["counts"] == {"raised": 1, "reaffirmed": 1}


def test_change_against_own_history_z_score_gaps_and_rising_words():
    calm = "Results were solid, but demand was weak and pricing was a headwind. " * 3
    calls = [call(9, "2026-11-01", "Exceptional, record, strong, excellent quarter with accelerating tariff relief and tariff savings. "
                                   "Tariff costs fell. Tariff exposure shrank.")]
    calls += [call(8 - i, d, calm) for i, d in enumerate(["2025-02-01", "2024-11-01", "2024-08-01", "2024-05-01", "2024-02-01"])]
    r = cs.analyse_calls(calls)
    latest, prev = r["calls"][0], r["calls"][1]
    assert latest["management"]["tone"] > prev["management"]["tone"]
    assert latest["tone_change"] == pytest.approx(latest["management"]["tone"] - prev["management"]["tone"])
    assert r["calls"][-1]["tone_z"] is None                                       # needs four earlier calls
    assert r["gaps"] == [{"from": "2025-02-01", "to": "2026-11-01", "days": 638}]
    terms = [t["term"] for t in r["latest"]["rising"]]
    assert "tariff" in terms
    assert not any(n in " ".join(terms) for n in ("woodring", "erik", "amit", "sam"))   # names never count
    assert r["latest"]["analyst_names"] == ["Amit Daryanani", "Erik Woodring"]
    assert r["latest"]["drivers"]["positive"][0]["speaker"] == "Sam CEO"


def test_peers_report_errors_per_company(monkeypatch):
    def fake(sym, max_calls=12):
        if sym == "BAD":
            raise cs.NotFound("No earnings-call transcripts for BAD in the open dataset.")
        return {"calls": [{"date": "2026-11-01", "fiscal_year": 2026, "fiscal_quarter": 4, "management": {"tone": 0.5, "uncertainty_per_1k": 3},
                           "tone_change": 0.1, "tone_z": 1.2, "qa_minus_prepared": -0.2, "questions": {"tone": 0.1}, "reaction": {"day1": 0.02}}]}
    monkeypatch.setattr(cs, "company", fake)
    r = cs.peers(["aapl", "BAD", "AAPL"])
    assert [x["symbol"] for x in r["rows"]] == ["AAPL", "BAD"]
    assert r["rows"][0]["tone_z"] == 1.2 and "BAD" in r["rows"][1]["error"]
