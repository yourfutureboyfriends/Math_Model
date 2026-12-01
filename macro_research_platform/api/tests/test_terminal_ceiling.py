"""Long-run growth in the cash-flow model: the economy's rate is a ceiling, not a target (§87)."""
from api.marketdata import dcf


def test_slow_grower_is_held_at_its_own_growth_not_faded_up():
    inp = {"risk_free": 0.047, "currency": "USD", "growth": 0.0186}
    assert dcf.default_terminal_growth(inp) == 0.04
    assert dcf.fcff_terminal_growth(inp) == dcf.LT_INFLATION["USD"]           # below inflation: held at inflation (2.3%)
    assert round(dcf.fcff_terminal_growth({**inp, "growth": 0.031}), 4) == 0.031
    assert dcf.fcff_terminal_growth({**inp, "growth": 0.20}) == 0.04          # fast growers still fade to the ceiling
    assert dcf.fcff_terminal_growth({**inp, "growth": None}) == 0.04


def test_the_rule_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(dcf, "TERMINAL_CEILING_FOR_SLOW_GROWERS", False)
    assert dcf.fcff_terminal_growth({"risk_free": 0.047, "currency": "USD", "growth": 0.01}) == 0.04
