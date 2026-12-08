"""
Instrument identity for orders and reconciliation.

A ticker string is a display key, not an identity. Each order carries a contract record:

  symbol (platform/Yahoo convention), broker_contract_id (IBKR conid / Alpaca asset id when known), asset_class,
  exchange/venue, currency and price unit (GBp = pence: prices ÷ 100 to GBP), tick size and quantity increment (None =
  not known — never guessed), multiplier, and expiry / strike / right for derivatives.

Execution support is decided here: cash equities and ETFs (and spot crypto in the local simulator only) can be
ordered; FX, futures, options and indices stay research-only until an adapter supports them with a full contract
record (multiplier, expiry, tick table). A blocked instrument can still be charted and researched.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# asset classes an execution adapter may route (simulator: wider; broker paper: equities/ETFs only)
EXECUTABLE = {"local_simulation": {"equity", "etf", "crypto"}, "broker_paper": {"equity", "etf"},
              "fixture_broker": {"equity", "etf"}}

ASSET_CLASSES = ("equity", "etf", "crypto", "future", "fx_spot", "fx_forward", "ndf", "bond", "swap", "option", "index")


def build_contract(symbol: str, asset_class: str, **specs: Any) -> Dict[str, Any]:
    """Construct a validated multi-asset contract record (instrument master entry).

    Supports equity, etf, crypto, future (root, contract_month, expiry, multiplier, tick_size,
    tick_value, exchange, initial_margin, maintenance_margin, roll_schedule), fx_spot, fx_forward,
    ndf (base_currency, quote_currency, settlement_date, forward_points, deliverable), bond
    (cusip, isin, coupon_rate, maturity_years, maturity_date, day_count, face_value, ytm, duration,
    convexity, credit_spread_bps), swap (notional, fixed_rate, floating_index, maturity_years,
    pay_receive, dv01), and option (underlying, strike, expiry, time_to_expiry, right, option_style,
    multiplier, implied_vol).
    """
    ac = (asset_class or "").strip().lower()
    if ac == "fx":
        ac = "fx_spot"
    if ac not in ASSET_CLASSES:
        raise ValueError(f"unsupported asset_class: {asset_class!r}")
    s = (symbol or "").strip().upper()
    if not s:
        raise ValueError("symbol is required")

    default_mult = 100.0 if ac == "option" else 1.0
    mult = float(specs.get("multiplier") or default_mult)
    if mult <= 0:
        raise ValueError("multiplier must be positive")

    rec: Dict[str, Any] = {
        "symbol": s,
        "asset_class": ac,
        "exchange": specs.get("exchange"),
        "currency": (specs.get("currency") or "USD").upper(),
        "quote_unit": specs.get("quote_unit") or (specs.get("currency") or "USD").upper(),
        "unit_divisor": float(specs.get("unit_divisor") or 1.0),
        "broker_contract_id": specs.get("broker_contract_id") or specs.get("conid") or specs.get("asset_id"),
        "tick_size": specs.get("tick_size"),
        "tick_value": specs.get("tick_value"),
        "quantity_increment": specs.get("quantity_increment") or (1.0 if ac in ("equity", "etf", "future", "option") else None),
        "multiplier": mult,
        "country": specs.get("country"),
    }

    if ac == "future":
        if not specs.get("expiry"):
            raise ValueError("future contract requires expiry")
        rec.update({
            "root": (specs.get("root") or s.split("=")[0]).upper(),
            "contract_month": specs.get("contract_month"),
            "expiry": str(specs["expiry"]),
            "initial_margin": float(specs["initial_margin"]) if specs.get("initial_margin") is not None else None,
            "maintenance_margin": float(specs["maintenance_margin"]) if specs.get("maintenance_margin") is not None else None,
            "roll_schedule": specs.get("roll_schedule") or "quarterly",
            "duration": float(specs["duration"]) if specs.get("duration") is not None else None,
            "dv01": float(specs["dv01"]) if specs.get("dv01") is not None else None,
        })
    elif ac in ("fx_spot", "fx_forward", "ndf"):
        base_ccy = (specs.get("base_currency") or (s[:3] if len(s) >= 6 else "EUR")).upper()
        quote_ccy = (specs.get("quote_currency") or (s[3:6] if len(s) >= 6 else "USD")).upper()
        if ac in ("fx_forward", "ndf") and not specs.get("settlement_date"):
            raise ValueError(f"{ac} requires settlement_date")
        rec.update({
            "base_currency": base_ccy,
            "quote_currency": quote_ccy,
            "currency": quote_ccy,
            "settlement_date": str(specs["settlement_date"]) if specs.get("settlement_date") else None,
            "forward_points": float(specs.get("forward_points") or 0.0),
            "deliverable": bool(specs.get("deliverable", ac != "ndf")),
        })
    elif ac == "bond":
        rec.update({
            "cusip": specs.get("cusip"),
            "isin": specs.get("isin"),
            "coupon_rate": float(specs.get("coupon_rate") or 0.0),
            "maturity_years": float(specs["maturity_years"]) if specs.get("maturity_years") is not None else None,
            "maturity_date": str(specs["maturity_date"]) if specs.get("maturity_date") else None,
            "day_count": specs.get("day_count") or "ACT/ACT",
            "face_value": float(specs.get("face_value") or 100.0),
            "ytm": float(specs["ytm"]) if specs.get("ytm") is not None else None,
            "duration": float(specs["duration"]) if specs.get("duration") is not None else None,
            "convexity": float(specs["convexity"]) if specs.get("convexity") is not None else None,
            "credit_spread_bps": float(specs["credit_spread_bps"]) if specs.get("credit_spread_bps") is not None else None,
            "is_treasury": bool(specs.get("is_treasury", False)),
        })
    elif ac == "swap":
        rec.update({
            "notional": float(specs.get("notional") or 1_000_000.0),
            "fixed_rate": float(specs["fixed_rate"]) if specs.get("fixed_rate") is not None else None,
            "floating_index": specs.get("floating_index") or "SOFR",
            "maturity_years": float(specs["maturity_years"]) if specs.get("maturity_years") is not None else None,
            "pay_receive": specs.get("pay_receive") or "receive_fixed",
            "dv01": float(specs["dv01"]) if specs.get("dv01") is not None else None,
        })
    elif ac == "option":
        right = str(specs.get("right") or "").strip().upper()
        if right not in ("C", "P", "CALL", "PUT"):
            raise ValueError("option contract requires right ('C' or 'P')")
        if specs.get("strike") is None or not specs.get("expiry"):
            raise ValueError("option contract requires strike and expiry")
        rec.update({
            "underlying": str(specs.get("underlying") or s).upper(),
            "strike": float(specs["strike"]),
            "expiry": str(specs["expiry"]),
            "time_to_expiry": float(specs["time_to_expiry"]) if specs.get("time_to_expiry") is not None else None,
            "right": "C" if right.startswith("C") else "P",
            "option_style": (specs.get("option_style") or "european").lower(),
            "implied_vol": float(specs["implied_vol"]) if specs.get("implied_vol") is not None else None,
            "underlying_price": float(specs["underlying_price"]) if specs.get("underlying_price") is not None else None,
        })
    return rec


def instrument_notional(rec: Dict[str, Any], quantity: float, price: float, fx_rate_to_base: float = 1.0) -> float:
    """Signed base-currency notional value accounting for unit divisor and contract multiplier."""
    mult = float(rec.get("multiplier") or 1.0)
    div = float(rec.get("unit_divisor") or 1.0) or 1.0
    return float(quantity) * (float(price) / div) * mult * float(fx_rate_to_base)


def margin_requirement(rec: Dict[str, Any], quantity: float, price: float, fx_rate_to_base: float = 1.0) -> Dict[str, float]:
    """Initial and maintenance margin requirement for an order/position in base currency."""
    from api.calculations.macro_risk import DEFAULT_MARGIN_RATES
    ac = str(rec.get("asset_class") or "equity").lower()
    if rec.get("initial_margin") is not None:
        im = abs(float(quantity)) * float(rec["initial_margin"]) * float(fx_rate_to_base)
    else:
        notional = abs(instrument_notional(rec, quantity, price, fx_rate_to_base))
        im = 0.0 if (ac == "option" and quantity > 0) else notional * DEFAULT_MARGIN_RATES.get(ac, 0.25)
    if rec.get("maintenance_margin") is not None:
        mm = abs(float(quantity)) * float(rec["maintenance_margin"]) * float(fx_rate_to_base)
    else:
        mm = im * 0.80
    return {"initial_margin": round(im, 2), "maintenance_margin": round(mm, 2)}


def identify(symbol: str, broker_contract: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The contract record of `symbol` (offline: listing rules and the instrument registry; no network)."""
    from api.markets import classify, minor_unit_factor
    s = (symbol or "").strip().upper()
    cls = classify(s)
    at = (cls.get("asset_type") or "").lower()
    asset_class = {"equity": "equity", "crypto": "crypto", "currency": "fx", "future": "future", "index": "index",
                   "option": "option", "etf": "etf"}.get(at, at or "unknown")
    quote_ccy = None
    try:
        from api.quant.instruments import meta
        m = meta([s]).get(s) or {}
        quote_ccy = m.get("quote_currency")
    except Exception:                                                          # noqa: BLE001 — registry unavailable
        m = {}
    ccy, divisor = minor_unit_factor(quote_ccy) if quote_ccy else (cls.get("home_currency"), 1.0)
    bc = broker_contract or {}
    rec = {
        "symbol": s, "asset_class": asset_class, "exchange": bc.get("exchange") or cls.get("country"),
        "venue_kind": "listing country" if not bc.get("exchange") else "broker listing exchange",
        "currency": ccy, "quote_unit": quote_ccy or ccy, "unit_divisor": divisor,
        "broker_contract_id": bc.get("conid") or bc.get("asset_id"),
        "tick_size": bc.get("tick_size"), "quantity_increment": bc.get("quantity_increment"),
        "multiplier": float(bc.get("multiplier") or 1.0), "expiry": bc.get("expiry"), "strike": bc.get("strike"),
        "right": bc.get("right"), "identity_basis": "broker contract" if bc else "ticker convention (no broker contract id)",
        "country": cls.get("country"),
    }
    if asset_class in ("equity", "etf") and rec["quantity_increment"] is None:
        rec["quantity_increment"] = 1.0                 # whole shares: fractional orders are not supported here
    return rec


def execution_support(rec: Dict[str, Any], mode: str) -> Optional[str]:
    """None when `mode` may route this instrument, else the reason it is research-only."""
    allowed = EXECUTABLE.get(mode, set())
    if rec["asset_class"] not in allowed:
        return (f"{rec['symbol']} is {rec['asset_class']}: not supported for {mode.replace('_', ' ')} "
                f"(research and charting only)")
    if mode == "broker_paper" and rec.get("country") not in ("US",):
        return (f"{rec['symbol']} is listed outside the US: the broker-paper adapter (Alpaca) routes US-listed equities "
                "and ETFs only")
    if rec["asset_class"] in ("future", "option") and not rec.get("expiry"):
        return "derivatives need a full contract (expiry, multiplier, tick table)"
    return None


def validate_terms(rec: Dict[str, Any], quantity: float, prices: Dict[str, Optional[float]]) -> Optional[str]:
    """Quantity increment and tick-size checks; None when valid. Unknown tick size is reported, not guessed."""
    if quantity is None or quantity <= 0:
        return "quantity must be positive"
    inc = rec.get("quantity_increment")
    if inc and abs(quantity / inc - round(quantity / inc)) > 1e-9:
        return f"quantity {quantity:g} is not a multiple of the increment {inc:g}"
    tick = rec.get("tick_size")
    for k, v in prices.items():
        if v is None:
            continue
        if v <= 0:
            return f"{k} must be positive"
        if tick and abs(v / tick - round(v / tick)) > 1e-6:
            return f"{k} {v:g} is not on the tick size {tick:g}"
    return None


# ── price and quantity increments ────────────────────────────────────────────
def rule_612_tick(price: float) -> float:
    """Minimum increment for QUOTES / ORDERS (limit, stop prices) in US NMS stocks — exchange-listed equities and ETFs —
    under SEC Reg NMS Rule 612 as in force on 2026-11-15: $0.01 at or above $1.00, $0.0001 below $1.00.

    Applicability (checked 2026-11-15): Rule 612 governs displayed/accepted order and quote prices, not execution prices
    (midpoint trades may print in sub-pennies); it covers NMS stocks only (not OTC non-NMS securities, options, futures,
    crypto, or non-US venues). The 2024 amendment adding a $0.005 increment for NMS stocks with a time-weighted average
    quoted spread ≤ $0.015 is NOT yet in effect: compliance was deferred to the first business day of November 2027 by
    SEC Release 34-105656 (11 June 2026). Re-check before then — this function would then be too strict for those names.
    Alpaca applies the same split to stock limit/stop prices (≤ 2 decimals at ≥ $1.00, ≤ 4 below) and rejects finer ones."""
    return 0.01 if price >= 1.0 else 0.0001


def simulation_rules(rec: Dict[str, Any]) -> Dict[str, Any]:
    """The local simulator's DECLARED rules — not a venue's: whole shares for equities / ETFs, 1e-8 for crypto; price
    increments by Rule 612 for US listings, and the same $0.01 / $0.0001 split as a stated simulation convention
    elsewhere (no venue tick table is loaded)."""
    us = rec.get("country") == "US"
    crypto = rec["asset_class"] == "crypto"
    return {"available": True, "source": "local simulation rule (declared, not a venue rule)",
            "quantity_increment": 1e-8 if crypto else 1.0, "min_quantity": 1e-8 if crypto else 1.0,
            "fractionable": crypto, "tick_rule": "rule_612" if us else ("fixed_0.01" if crypto else "sim_split"),
            "price_increment": None,
            "notes": ["US listings: Reg NMS Rule 612 increments" if us else
                      "non-US listings: $0.01 at or above 1, 0.0001 below — a simulation convention, not the venue's table"]}


def tick_for(rules: Dict[str, Any], price: float) -> Optional[float]:
    """The price increment that applies at `price` (price-dependent where the rule is)."""
    if rules.get("price_increment"):
        return float(rules["price_increment"])
    tr = rules.get("tick_rule")
    if tr in ("rule_612", "sim_split"):
        return rule_612_tick(price)
    if tr == "fixed_0.01":
        return 0.01
    return None


def check_rules(rules: Dict[str, Any], quantity: float, prices: Dict[str, Optional[float]]) -> list:
    """Problems with a ticket under `rules` (empty = valid). Unavailable rules are a refusal, never a guess."""
    if not rules.get("available"):
        return [f"price / quantity increments unavailable: {rules.get('reason') or 'no provider metadata'} — not submitted"]
    out = []
    if rules.get("tradable") is False:
        out.append(f"the provider marks this instrument not tradable ({rules.get('status') or 'inactive'})")
    inc, mn = rules.get("quantity_increment"), rules.get("min_quantity")
    if mn and quantity < mn - 1e-12:
        out.append(f"quantity {quantity:g} is below the minimum {mn:g}")
    if inc and abs(quantity / inc - round(quantity / inc)) > 1e-6:
        out.append(f"quantity {quantity:g} is not a multiple of {inc:g} ({rules.get('source')})")
    for k, v in prices.items():
        if v is None:
            continue
        t = tick_for(rules, float(v))
        if t and abs(float(v) / t - round(float(v) / t)) > 1e-6:
            out.append(f"{k.replace('_', ' ')} {float(v):g} is not on the {t:g} increment that applies at that price "
                       f"({rules.get('source')})")
    return out
