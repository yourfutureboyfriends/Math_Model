"""
QuantConnect-style algorithms on the Code Lab's event engine — a compatibility layer, so an imported LEAN Python
algorithm keeps its structure (initialize, on_data, scheduled events, universe changes, order events, stateful
indicators, warm-up) instead of being rewritten as a pandas weight table.

    class MyAlgo(QCAlgorithm):
        def initialize(self):
            self.set_start_date(2015, 1, 1); self.set_cash(100_000)
            self.spy = self.add_equity("SPY", Resolution.DAILY).symbol
            self.fast, self.slow = self.ema(self.spy, 50), self.ema(self.spy, 200)
            self.schedule.on(self.date_rules.month_start(self.spy), self.time_rules.after_market_open(self.spy, 30),
                             self.rebalance)
        def rebalance(self):
            self.set_holdings(self.spy, 1.0 if self.fast.current.value > self.slow.current.value else 0.0)

Both the snake_case API and the older PascalCase one (SetStartDate, AddEquity, OnData, …) are accepted.

Semantics (API version qc-compat/1, DAILY resolution — every result says so):
  data          daily bars only. A requested minute/second/hour resolution runs on daily bars (reported).
  time          on_data(slice) and scheduled events run after each session's close (LEAN delivers a daily bar after
                the close too). Time rules (after_market_open(30), before_market_close(5), at(10, 0)) cannot be honoured
                within the day: the event runs at that session's close decision, orders fill per below (reported).
  orders        market orders fill at the next session's open (LEAN converts daily-data market orders placed after
                the close to market-on-open); market_on_close_order fills at the next session's close; limit, stop,
                stop-limit and trailing-stop orders are checked against each later session's range (gap-through fills
                at the open). Quantities are shares; participation caps can split a market order over days
                (PARTIALLY_FILLED events). Costs, borrow, margin calls, lots: the Code Lab's cost model.
  indicators    stateful, updated bar by bar with LEAN's definitions (SMA, EMA seeded with the SMA of its first n inputs,
                Wilder RSI and ATR, MACD, Bollinger Bands on population standard deviation, ROC, momentum, max/min of the
                close, std, ADX) — checked against LEAN's own reference data (api/tests/test_qcalgo_lean_parity.py).
  warm-up       indicators are primed from the history before the start date, bar by bar; set_warm_up(n) also calls
                on_data for those bars with is_warming_up = True (orders are refused, as in LEAN).
  universes     add_universe(selector) runs the selector each session on every point-in-time S&P 500 member with a
                bar (symbol, price, volume, dollar_volume, and SEC point-in-time fundamentals with LEAN's names when used:
                market_cap, valuation_ratios.*, operation_ratios.*, earning_reports.*); additions and removals call
                on_securities_changed. self.universe.etf("SPY" | "IVV" | "VOO") = point-in-time S&P 500.
  framework     alpha → portfolio construction → risk → execution models (LEAN's built-ins and your own), insights with
                periods in sessions, manual and fundamental universe selection models.
  consolidators daily bars → weekly / monthly / quarterly / yearly / n-session bars (Calendar, TradeBarConsolidator).
  storage       object_store kept between server runs of the same algorithm class; add_data(…, "name") = uploaded CSV.
  not available historical option / future chains, intraday bars, live brokerages — the importer's compatibility
                report lists them by line.
"""
from __future__ import annotations

import ast
import math
from collections import deque
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

API_VERSION = "qc-compat/1 (daily)"


# ── enums ────────────────────────────────────────────────────────────────────
class _Enum:
    pass


class Resolution(_Enum):
    """LEAN's data resolutions. DAILY and HOUR are simulated (HOUR on Yahoo 60-minute bars, ~2 years); MINUTE, SECOND and
    TICK run on hourly bars (reported)."""
    TICK, SECOND, MINUTE, HOUR, DAILY = "tick", "second", "minute", "hour", "daily"
    Tick, Second, Minute, Hour, Daily = TICK, SECOND, MINUTE, HOUR, DAILY


class OrderStatus(_Enum):
    """LEAN's order statuses (NEW, SUBMITTED, PARTIALLY_FILLED, FILLED, CANCELED, INVALID)."""
    NEW, SUBMITTED, PARTIALLY_FILLED, FILLED, CANCELED, NONE, INVALID, CANCEL_PENDING, UPDATE_SUBMITTED = (
        "new", "submitted", "partially_filled", "filled", "canceled", "none", "invalid", "cancel_pending", "update_submitted")
    New, Submitted, PartiallyFilled, Filled, Canceled, Invalid = NEW, SUBMITTED, PARTIALLY_FILLED, FILLED, CANCELED, INVALID


class OrderDirection(_Enum):
    """LEAN's order direction (BUY, SELL, HOLD)."""
    BUY, SELL, HOLD = "buy", "sell", "hold"
    Buy, Sell, Hold = BUY, SELL, HOLD


class OrderType(_Enum):
    """LEAN's order types (market, limit, stop, market-on-open / close, trailing stop)."""
    MARKET, LIMIT, STOP_MARKET, STOP_LIMIT, MARKET_ON_OPEN, MARKET_ON_CLOSE, TRAILING_STOP = (
        "market", "limit", "stop_market", "stop_limit", "market_on_open", "market_on_close", "trailing_stop")
    Market, Limit, StopMarket, StopLimit, MarketOnOpen, MarketOnClose, TrailingStop = (
        MARKET, LIMIT, STOP_MARKET, STOP_LIMIT, MARKET_ON_OPEN, MARKET_ON_CLOSE, TRAILING_STOP)


class MovingAverageType(_Enum):
    """LEAN's moving-average kinds for indicators that take one (SIMPLE, EXPONENTIAL, WILDERS …)."""
    SIMPLE, EXPONENTIAL, WILDERS = "simple", "exponential", "wilders"
    Simple, Exponential, Wilders = SIMPLE, EXPONENTIAL, WILDERS


# `DataNormalizationMode`, `BrokerageName` and `SecurityType` are defined once, further down, with _PassThroughMeta
# (which also resolves the PascalCase spellings); earlier stubs here were silently shadowed by them.


class AccountType(_Enum):
    """LEAN's account types (CASH, MARGIN). Accepted for compatibility."""
    MARGIN, CASH = "margin", "cash"
    Margin, Cash = MARGIN, CASH


class DayOfWeek(_Enum):
    """Days of the week for date rules."""
    MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY = range(5)
    Monday, Tuesday, Wednesday, Thursday, Friday = range(5)


# `Market` is defined once, further down, with the full LEAN market list and _PassThroughMeta.
# A two-member stub used to sit here and was silently shadowed by it.


# ── symbols and data ─────────────────────────────────────────────────────────
class Symbol:
    """A security identifier. Wraps the ticker; `value` and `id` are the upper-case ticker."""
    def __init__(self, ticker: str):
        self.value = str(ticker).upper()
        self.id = self.value

    def __str__(self):
        return self.value

    def __repr__(self):
        return self.value

    def __eq__(self, other):
        return str(other).upper() == self.value

    def __hash__(self):
        return hash(self.value)

    @staticmethod
    def create(ticker: str, *a, **k) -> "Symbol":
        """LEAN's Symbol.create: a Symbol for `ticker` (market and type are ignored)."""
        return Symbol(ticker)


# quote currencies, longest first: BTCUSDT → BTC / USDT (not BTCU / SDT)
_CRYPTO_QUOTES = ("FDUSD", "USDT", "USDC", "BUSD", "TUSD", "USDP", "DAI", "USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF",
                  "BTC", "ETH", "BNB")
_STABLE = {"USDT", "USDC", "BUSD", "TUSD", "USDP", "DAI", "FDUSD"}


def crypto_pair(ticker: str):
    """'BTCUSDT' / 'BTC-USDT' / 'BTC/USDT' → ('BTC', 'USDT'); None when no known quote currency ends it."""
    t = str(ticker).upper().replace("/", "-")
    if "-" in t:
        b, q = t.split("-", 1)
        return (b, q) if b and q else None
    for q in _CRYPTO_QUOTES:
        if t.endswith(q) and len(t) > len(q):
            return t[:-len(q)], q
    return None


def crypto_yahoo(ticker: str):
    """The free daily series for a crypto pair: Yahoo's BASE-QUOTE; a stablecoin quote uses BASE-USD (≈ 1:1). Returns
    (yahoo ticker, approximation note or None)."""
    p = crypto_pair(ticker)
    if p is None:
        return str(ticker).upper(), None
    b, q = p
    if q in _STABLE:
        return f"{b}-USD", f"{b}{q}: priced from {b}-USD ({q} taken as 1 USD)"
    return f"{b}-{q}", None


def _fut():
    """api/quant/futures.py: in the sandbox child it is pre-loaded by file path as 'ql_futures' (the child cannot import
    the platform package); everywhere else, the normal import."""
    import sys as _sys
    m = _sys.modules.get("ql_futures")
    if m is None:
        from api.quant import futures as m
    return m


def _sym(x: Any) -> str:
    return x.value if isinstance(x, Symbol) else (x.symbol.value if isinstance(x, Security) else str(x).upper())


class TradeBar:
    """A daily OHLCV bar for one symbol."""
    def __init__(self, symbol: Symbol, time: datetime, o: float, h: float, l: float, c: float, v: float):
        self.symbol, self.time, self.end_time = symbol, time, time
        self.open, self.high, self.low, self.close, self.volume = o, h, l, c, v
        self.value = self.price = c
        self.period = timedelta(days=1)
        self.Open, self.High, self.Low, self.Close, self.Volume, self.Value = o, h, l, c, v, c


class PythonData:
    """Custom data (LEAN's PythonData). Subclass it — get_source / reader are not called: the data is the CSV uploaded
    under the name passed to add_data (Quant Lab → Custom data), aligned as of each session. A point exposes .value
    (the 'value' column, else the first), .time, .symbol and every column: point["sentiment"] or point.sentiment."""

    def __init__(self, symbol=None, time=None, values: Optional[Dict[str, float]] = None):
        self.symbol = Symbol(_sym(symbol)) if symbol is not None else None
        self.time = self.end_time = time
        self._v = dict(values or {})
        self.value = float(self._v.get("value", next(iter(self._v.values()), float("nan"))))
        self.price = self.close = self.value
        self.Value, self.Symbol, self.Time = self.value, self.symbol, time

    def __getitem__(self, k):
        return self._v[str(k).lower()]

    def __getattr__(self, k):
        v = self.__dict__.get("_v") or {}
        if k.lower() in v:
            return v[k.lower()]
        raise AttributeError(k)

    def get_source(self, *a, **k):
        """LEAN custom-data hook. Not used: custom data comes from uploaded CSVs (add_data)."""
        return None

    def reader(self, *a, **k):
        """LEAN custom-data hook. Not used: custom data comes from uploaded CSVs (add_data)."""
        return None

    GetSource, Reader = get_source, reader


class Slice:
    """One session's bars: slice[symbol], slice.bars[symbol], symbol in slice, slice.contains_key(symbol)."""

    def __init__(self, time: datetime, bars: Dict[str, TradeBar]):
        self.time = time
        self._b = bars
        self.bars = _SymbolDict(bars)
        self.Bars = self.bars

    def __getitem__(self, s):
        return self._b[_sym(s)]

    def __contains__(self, s):
        return _sym(s) in self._b

    def contains_key(self, s) -> bool:
        """Whether this slice has a bar for `symbol`."""
        return _sym(s) in self._b

    ContainsKey = contains_key

    def get(self, s, default=None):
        """The bar for `symbol`, or `default`."""
        return self._b.get(_sym(s), default)

    def keys(self):
        """Symbols with a bar in this slice."""
        return [b.symbol for b in self._b.values()]

    def values(self):
        """The bars in this slice."""
        return list(self._b.values())

    def items(self):
        """(symbol, bar) pairs in this slice."""
        return [(b.symbol, b) for b in self._b.values()]

    def __len__(self):
        return len(self._b)


class _SymbolDict(dict):
    def __getitem__(self, s):
        return dict.__getitem__(self, _sym(s))

    def __contains__(self, s):
        return dict.__contains__(self, _sym(s))

    def contains_key(self, s) -> bool:
        """Whether `symbol` (a Symbol or ticker) is a key."""
        return _sym(s) in self

    ContainsKey = contains_key

    def get(self, s, default=None):
        """The value for `symbol` (a Symbol or ticker), or `default`."""
        return dict.get(self, _sym(s), default)


# ── indicators (stateful, LEAN definitions) ─────────────────────────────────
class IndicatorDataPoint:
    """An indicator value at a time (LEAN's IndicatorDataPoint)."""
    def __init__(self, time=None, value: float = 0.0):
        self.time, self.value = time, float(value)
        self.Value = self.value

    def __float__(self):
        return self.value

    def __repr__(self):
        return f"{self.value:.6g}"


class Indicator:
    """Update with update(time, value) or update(trade_bar); read .current.value, .is_ready, .samples."""
    warm_up_period = 1

    def __init__(self, name: str = ""):
        self.name = name
        self.samples = 0
        self.current = IndicatorDataPoint()
        self.updated: List[Callable] = []

    @property
    def is_ready(self) -> bool:
        """Whether the indicator has seen enough samples to be valid."""
        return self.samples >= self.warm_up_period

    IsReady = is_ready

    @property
    def value(self) -> float:
        """The current value (shorthand for `current.value`)."""
        return self.current.value

    @property
    def Current(self):
        """PascalCase alias of `current`."""
        return self.current

    def __float__(self):
        return self.current.value

    def update(self, time, value=None) -> bool:
        """Feed one input (a value, or a TradeBar / data point).

        Returns:
            Whether the indicator is ready after this input.
        """
        if value is None and isinstance(time, (TradeBar, IndicatorDataPoint)):
            bar = time
            time, value = bar.time, bar
        self.samples += 1
        v = self._compute(value)
        if v is not None and np.isfinite(v):
            self.current = IndicatorDataPoint(time, v)
        for cb in self.updated:
            cb(self, self.current)
        return self.is_ready

    Update = update

    def reset(self) -> None:
        """Clear the indicator's state and sample count."""
        self.__init__(*self._args) if hasattr(self, "_args") else None

    Reset = reset

    def _x(self, value) -> float:
        return float(value.close if isinstance(value, TradeBar) else value.value if isinstance(value, IndicatorDataPoint) else value)

    def _compute(self, value):
        raise NotImplementedError


class SimpleMovingAverage(Indicator):
    """Simple moving average of the last `period` inputs. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"SMA({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return sum(self._w) / len(self._w)


class ExponentialMovingAverage(Indicator):
    """LEAN: 0 until ready; the value at sample n is the simple average of the first n inputs; then
    k·x + (1 − k)·previous with k = 2/(n + 1)."""

    def __init__(self, period: int, smoothing_factor: Optional[float] = None, name: str = ""):
        super().__init__(name or f"EMA({period})")
        self._args = (period, smoothing_factor, name)
        self.period = self.warm_up_period = int(period)
        self.k = smoothing_factor if smoothing_factor is not None else 2.0 / (period + 1)
        self._v: Optional[float] = None
        self._seed: List[float] = []

    def _compute(self, value):
        x = self._x(value)
        if self._v is None:
            self._seed.append(x)
            if len(self._seed) < self.period:
                return 0.0
            self._v = sum(self._seed) / self.period
            return self._v
        self._v = self.k * x + (1 - self.k) * self._v
        return self._v


class WildersMovingAverage(Indicator):
    """LEAN: a simple average of the first n inputs, then (previous·(n − 1) + x) / n."""

    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"WWMA({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._buf: List[float] = []
        self._v: Optional[float] = None

    def _compute(self, value):
        x = self._x(value)
        if self._v is None:
            self._buf.append(x)
            if len(self._buf) < self.period:
                return sum(self._buf) / len(self._buf)
            self._v = sum(self._buf) / self.period
            return self._v
        self._v = (self._v * (self.period - 1) + x) / self.period
        return self._v


def _ma(kind: str, period: int):
    return {MovingAverageType.SIMPLE: SimpleMovingAverage, MovingAverageType.EXPONENTIAL: ExponentialMovingAverage,
            MovingAverageType.WILDERS: WildersMovingAverage}.get(kind, SimpleMovingAverage)(period)


class RelativeStrengthIndex(Indicator):
    """Relative Strength Index (Wilder's smoothing by default). LEAN-compatible."""
    def __init__(self, period: int, moving_average_type: str = MovingAverageType.WILDERS, name: str = ""):
        super().__init__(name or f"RSI({period})")
        self._args = (period, moving_average_type, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self.average_gain, self.average_loss = _ma(moving_average_type, period), _ma(moving_average_type, period)
        self._prev: Optional[float] = None

    def _compute(self, value):
        x = self._x(value)
        if self._prev is None:
            self._prev = x
            return None
        ch = x - self._prev
        self._prev = x
        self.average_gain.update(None, max(ch, 0.0))
        self.average_loss.update(None, max(-ch, 0.0))
        g, l = self.average_gain.current.value, self.average_loss.current.value
        return 100.0 if l == 0 else 100.0 - 100.0 / (1 + g / l)


class AverageTrueRange(Indicator):
    """Average True Range (Wilder's smoothing). LEAN-compatible."""
    def __init__(self, period: int, moving_average_type: str = MovingAverageType.WILDERS, name: str = ""):
        super().__init__(name or f"ATR({period})")
        self._args = (period, moving_average_type, name)
        self.period = self.warm_up_period = int(period)
        self._ma = _ma(moving_average_type, period)
        self._prev_close: Optional[float] = None
        self.true_range = IndicatorDataPoint()

    def _compute(self, bar):
        if not isinstance(bar, TradeBar):
            raise ValueError("ATR needs trade bars (it is updated automatically when created with self.atr()).")
        tr = bar.high - bar.low if self._prev_close is None else max(bar.high - bar.low, abs(bar.high - self._prev_close),
                                                                      abs(bar.low - self._prev_close))
        self._prev_close = bar.close
        self.true_range = IndicatorDataPoint(bar.time, tr)
        self._ma.update(bar.time, tr)
        return self._ma.current.value


class StandardDeviation(Indicator):
    """Population standard deviation over the window (LEAN)."""

    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"STD({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return float(np.std(self._w)) if len(self._w) > 1 else 0.0


class Variance(Indicator):
    """N-period population variance of the selected daily input."""
    def __init__(self, period: int, name: str = ""):
        if period < 1:
            raise ValueError("Variance period must be positive")
        super().__init__(name or f"VAR({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return float(np.var(self._w))


class BollingerBands(Indicator):
    """Bollinger Bands: middle SMA ± k population standard deviations. LEAN-compatible."""
    def __init__(self, period: int, k: float, moving_average_type: str = MovingAverageType.SIMPLE, name: str = ""):
        super().__init__(name or f"BB({period},{k})")
        self._args = (period, k, moving_average_type, name)
        self.period = self.warm_up_period = int(period)
        self.k = float(k)
        self.middle_band, self.standard_deviation = _ma(moving_average_type, period), StandardDeviation(period)
        self.upper_band, self.lower_band = IndicatorDataPoint(), IndicatorDataPoint()
        self.band_width, self.percent_b = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        x = self._x(value)
        self.middle_band.update(None, x)
        self.standard_deviation.update(None, x)
        m, sd = self.middle_band.current.value, self.standard_deviation.current.value
        self.upper_band, self.lower_band = IndicatorDataPoint(None, m + self.k * sd), IndicatorDataPoint(None, m - self.k * sd)
        width = self.upper_band.value - self.lower_band.value
        self.band_width = IndicatorDataPoint(None, width / m if m else 0.0)
        self.percent_b = IndicatorDataPoint(None, (x - self.lower_band.value) / width if width else 0.0)
        return m


class MovingAverageConvergenceDivergence(Indicator):
    """MACD: fast EMA − slow EMA, with its signal line and histogram. LEAN-compatible."""
    def __init__(self, fast: int, slow: int, signal: int, moving_average_type: str = MovingAverageType.EXPONENTIAL,
                 name: str = ""):
        super().__init__(name or f"MACD({fast},{slow},{signal})")
        self._args = (fast, slow, signal, moving_average_type, name)
        self.warm_up_period = int(slow) + int(signal) - 1
        self.fast, self.slow = _ma(moving_average_type, fast), _ma(moving_average_type, slow)
        self.signal = _ma(moving_average_type, signal)
        self.histogram = IndicatorDataPoint()

    def _compute(self, value):
        x = self._x(value)
        self.fast.update(None, x)
        self.slow.update(None, x)
        if not self.slow.is_ready:
            return None
        macd = self.fast.current.value - self.slow.current.value
        self.signal.update(None, macd)
        self.histogram = IndicatorDataPoint(None, macd - self.signal.current.value)
        return macd


class RateOfChange(Indicator):
    """Rate of change over `period` (a fraction). LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"ROC({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        return (self._w[-1] / self._w[0] - 1) if len(self._w) == self._w.maxlen and self._w[0] else 0.0


class RateOfChangePercent(RateOfChange):
    """Rate of change over `period` in percent. LEAN-compatible."""
    def _compute(self, value):
        r = super()._compute(value)
        return None if r is None else 100 * r


class Momentum(Indicator):
    """Difference between the input and its value `period` inputs ago. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MOM({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        return self._w[-1] - self._w[0]


class Maximum(Indicator):
    """Maximum over the last `period` inputs. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MAX({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))                    # LEAN's helpers feed the close
        return max(self._w)


class Minimum(Maximum):
    """Minimum over the last `period` inputs. LEAN-compatible."""
    def _compute(self, value):
        self._w.append(self._x(value))
        return min(self._w)


class AverageDirectionalIndex(Indicator):
    """Average Directional Index (trend strength). LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"ADX({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = 2 * self.period
        self._prev: Optional[TradeBar] = None
        self._tr, self._pdm, self._ndm = WildersMovingAverage(period), WildersMovingAverage(period), WildersMovingAverage(period)
        self._adx = WildersMovingAverage(period)
        self.positive_directional_index, self.negative_directional_index = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, bar):
        if not isinstance(bar, TradeBar):
            raise ValueError("ADX needs trade bars (created with self.adx()).")
        p = self._prev
        self._prev = bar
        if p is None:
            return None
        up, dn = bar.high - p.high, p.low - bar.low
        tr = max(bar.high - bar.low, abs(bar.high - p.close), abs(bar.low - p.close))
        self._tr.update(None, tr)
        self._pdm.update(None, up if up > dn and up > 0 else 0.0)
        self._ndm.update(None, dn if dn > up and dn > 0 else 0.0)
        t = self._tr.current.value
        pdi = 100 * self._pdm.current.value / t if t else 0.0
        ndi = 100 * self._ndm.current.value / t if t else 0.0
        if self._tr.samples < self.period:                  # LEAN: DI is 0 until the smoothed sums are ready
            return 0.0
        self.positive_directional_index, self.negative_directional_index = IndicatorDataPoint(None, pdi), IndicatorDataPoint(None, ndi)
        if pdi + ndi == 0:
            return 50.0
        self._adx.update(None, 100 * abs(pdi - ndi) / (pdi + ndi))
        return self._adx.current.value


class RollingWindow:
    """window[0] is the newest value. add(), count, size, is_ready, is_full, samples, most_recently_removed; slices
    (window[0:5]) return lists, newest first."""

    def __init__(self, size: int):
        self.size = int(size)
        self._d: deque = deque(maxlen=self.size)
        self.samples = 0
        self.most_recently_removed = None

    def add(self, x) -> None:
        """Push a value. Index 0 is the newest; the oldest drops off when full."""
        if len(self._d) == self.size:
            self.most_recently_removed = self._d[-1]
        self._d.appendleft(x)
        self.samples += 1

    Add = add

    def __getitem__(self, i):
        return list(self._d)[i] if isinstance(i, slice) else self._d[i]

    def __len__(self):
        return len(self._d)

    def __iter__(self):
        return iter(self._d)

    def __contains__(self, x):
        return x in self._d

    def __repr__(self):
        return f"RollingWindow({list(self._d)!r}, size={self.size})"

    @property
    def count(self) -> int:
        """Number of values held."""
        return len(self._d)

    Count = count

    @property
    def is_ready(self) -> bool:
        """Whether the window is full."""
        return len(self._d) == self.size

    IsReady = is_full = IsFull = is_ready
    Size = property(lambda self: self.size)
    Samples = property(lambda self: self.samples)
    MostRecentlyRemoved = property(lambda self: self.most_recently_removed)

    def reset(self) -> None:
        """Empty the window."""
        self._d.clear()

    Reset = reset


# ── portfolio, securities, orders ────────────────────────────────────────────
class Security:
    """A subscribed security: symbol, resolution, latest OHLC prices and holdings."""
    def __init__(self, ticker: str, resolution: str):
        self.symbol = Symbol(ticker)
        self.Symbol = self.symbol
        self.resolution = resolution
        self.price = self.close = self.open = self.high = self.low = float("nan")
        self.volume = 0.0
        self.has_data = False
        self.fee_model = self.fill_model = self.slippage_model = None

    @property
    def Price(self):
        """PascalCase alias of `price`."""
        return self.price

    mapped = Mapped = None                                     # set by add_future: the tradable continuous contract

    def set_filter(self, *a, **k) -> None:
        """Accepted for compatibility: a future trades its continuous front month (no contract chain)."""
        pass

    SetFilter = set_filter

    def set_data_normalization_mode(self, mode) -> None:
        """Accepted for compatibility; prices are always adjusted (reported)."""
        pass                                                     # prices are total-return adjusted (reported)

    SetDataNormalizationMode = set_data_normalization_mode

    def set_leverage(self, leverage) -> None:
        """Accepted for compatibility; leverage follows the Code Lab's margin rules (reported)."""
        pass

    SetLeverage = set_leverage


class SecurityHolding:
    """Holdings of one security: quantity, average price and market value."""
    def __init__(self, symbol: Symbol):
        self.symbol = symbol
        self.quantity = 0.0
        self.average_price = 0.0
        self.price = float("nan")

    @property
    def invested(self) -> bool:
        """Whether any quantity is held."""
        return abs(self.quantity) > 1e-9

    Invested = invested

    @property
    def is_long(self) -> bool:
        """Whether the position is long."""
        return self.quantity > 1e-9

    @property
    def is_short(self) -> bool:
        """Whether the position is short."""
        return self.quantity < -1e-9

    @property
    def holdings_value(self) -> float:
        """Signed market value (quantity × price)."""
        return self.quantity * (self.price if np.isfinite(self.price) else 0.0)

    HoldingsValue = holdings_value

    @property
    def absolute_holdings_value(self) -> float:
        """Absolute market value."""
        return abs(self.holdings_value)

    @property
    def unrealized_profit(self) -> float:
        """Unrealised P&L against the average price."""
        return self.quantity * ((self.price if np.isfinite(self.price) else 0.0) - self.average_price)

    UnrealizedProfit = unrealized_profit

    @property
    def Quantity(self):
        """PascalCase alias of `quantity`."""
        return self.quantity


class Portfolio(dict):
    """The algorithm's portfolio: cash and holdings by symbol (LEAN's SecurityPortfolioManager)."""
    def __init__(self, algo: "QCAlgorithm"):
        super().__init__()
        self._algo = algo

    def __getitem__(self, s):
        k = _sym(s)
        if not dict.__contains__(self, k):
            dict.__setitem__(self, k, SecurityHolding(Symbol(k)))
        return dict.__getitem__(self, k)

    def __contains__(self, s):
        return dict.__contains__(self, _sym(s))

    @property
    def total_portfolio_value(self) -> float:
        """Cash plus the market value of all holdings."""
        return self._algo._ql_ctx.nav * self._algo._ql_capital

    TotalPortfolioValue = total_portfolio_value

    @property
    def cash(self) -> float:
        """Cash balance."""
        return self._algo._ql_ctx.cash * self._algo._ql_capital

    Cash = cash

    @property
    def total_holdings_value(self) -> float:
        """Gross market value of all holdings."""
        return sum(abs(h.holdings_value) for h in self.values())

    TotalHoldingsValue = total_holdings_value

    @property
    def invested(self) -> bool:
        """Whether any position is held."""
        return any(h.invested for h in self.values())

    Invested = invested

    @property
    def margin_remaining(self) -> float:
        """Approximate margin remaining: equity less 50% of gross holdings (Reg-T style)."""
        return self.total_portfolio_value - 0.5 * self.total_holdings_value


class OrderEvent:
    """An order fill or status change passed to on_order_event."""
    def __init__(self, order_id: int, symbol: Symbol, time, status: str, fill_price: float = 0.0, fill_quantity: float = 0.0,
                 message: str = ""):
        self.order_id, self.symbol, self.utc_time, self.status = order_id, symbol, time, status
        self.fill_price, self.fill_quantity, self.message = fill_price, fill_quantity, message
        self.direction = OrderDirection.BUY if fill_quantity > 0 else OrderDirection.SELL if fill_quantity < 0 else OrderDirection.HOLD
        self.is_assignment = False
        self.OrderId, self.Symbol, self.Status, self.FillPrice, self.FillQuantity, self.Direction = (
            order_id, symbol, status, fill_price, fill_quantity, self.direction)

    def __repr__(self):
        return f"OrderEvent({self.order_id} {self.symbol} {self.status} {self.fill_quantity}@{self.fill_price:.4f})"


class OrderTicket:
    """A handle on a submitted order: status, filled quantity and average fill price."""
    def __init__(self, algo, order_id: int, symbol: Symbol, quantity: float, order_type: str, tag: str = "", **prices):
        self._algo = algo
        self.order_id, self.symbol, self.quantity, self.order_type, self.tag = order_id, symbol, quantity, order_type, tag
        self.status = OrderStatus.SUBMITTED if order_id else OrderStatus.INVALID
        self.quantity_filled = 0.0
        self.average_fill_price = 0.0
        self.time = algo.time
        self.prices = prices
        self.OrderId, self.Quantity = order_id, quantity

    @property
    def Status(self):
        """PascalCase alias of `status`."""
        return self.status

    @property
    def QuantityFilled(self):
        """PascalCase alias of `quantity_filled`."""
        return self.quantity_filled

    @property
    def AverageFillPrice(self):
        """PascalCase alias of `average_fill_price`."""
        return self.average_fill_price

    def cancel(self, tag: str = "") -> bool:
        """Cancel the order if still open."""
        if self.status in (OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.INVALID):
            return False
        ok = self._algo._ql_ctx.cancel_order(self.order_id)
        if ok:
            self.status = OrderStatus.CANCELED
            self._algo._ql_emit(OrderEvent(self.order_id, self.symbol, self._algo.time, OrderStatus.CANCELED, message=tag))
        return ok

    Cancel = cancel

    def _fill(self, qty: float, price: float, time) -> str:
        tot = self.quantity_filled + qty
        if tot:
            self.average_fill_price = (self.average_fill_price * self.quantity_filled + price * qty) / tot
        self.quantity_filled = tot
        done = abs(tot) >= abs(self.quantity) - 1e-6
        self.status = OrderStatus.FILLED if done else OrderStatus.PARTIALLY_FILLED
        return self.status


class Transactions:
    """Order management (LEAN's SecurityTransactionManager)."""
    def __init__(self, algo):
        self._algo = algo

    def get_open_orders(self, symbol=None) -> List[OrderTicket]:
        """Open orders, optionally for one symbol."""
        return [t for t in self._algo._ql_tickets.values() if t.status in (OrderStatus.SUBMITTED, OrderStatus.PARTIALLY_FILLED)
                and (symbol is None or t.symbol == _sym(symbol))]

    GetOpenOrders = get_open_orders
    get_open_order_tickets = get_open_orders
    GetOpenOrderTickets = get_open_orders

    def cancel_open_orders(self, symbol=None, tag: str = "") -> List[OrderTicket]:
        """Cancel open orders, optionally for one symbol."""
        out = []
        for t in self.get_open_orders(symbol):
            if t.cancel(tag):
                out.append(t)
        return out

    CancelOpenOrders = cancel_open_orders

    def get_order_ticket(self, order_id: int) -> Optional[OrderTicket]:
        """The ticket of an order id, or None."""
        return self._algo._ql_tickets.get(order_id)

    GetOrderTicket = get_order_ticket

    def get_order_tickets(self) -> List[OrderTicket]:
        """All order tickets."""
        return list(self._algo._ql_tickets.values())


# ── schedule ─────────────────────────────────────────────────────────────────
class DateRule:
    """Which sessions a scheduled event runs on."""
    def __init__(self, name: str, fn: Callable[[pd.Timestamp, pd.DatetimeIndex, int], bool]):
        self.name, self._fn = name, fn


class TimeRule:
    """When in the session a scheduled event runs. Daily data: at the close decision. Hourly data: on the first bar of
    the day that ends at or after `at` (minutes after midnight, New York) — a bar labelled 10:00 ends at 11:00; None =
    every bar ("every interval")."""
    def __init__(self, name: str, at: Optional[float] = 0.0):
        self.name = name
        self.at = at


class DateRules:
    """Factory of date rules (LEAN's self.date_rules)."""
    def __init__(self, algo):
        self._a = algo

    def every_day(self, *a, **k) -> DateRule:
        """Every trading session."""
        return DateRule("every_day", lambda d, idx, i: True)

    def every(self, *days) -> DateRule:
        """Sessions on the given days of the week."""
        ds = set()
        for d in days:
            ds |= set(d) if isinstance(d, (list, tuple, set)) else {d}
        return DateRule("every", lambda d, idx, i: d.weekday() in ds)

    def _nth(self, period: str, from_end: bool, offset: int) -> DateRule:
        def f(d, idx, i):
            per = idx.to_period(period)
            same = np.nonzero(per == per[i])[0]
            k = (len(same) - 1 - offset) if from_end else offset
            return 0 <= k < len(same) and same[k] == i
        return DateRule(f"{'end' if from_end else 'start'} of {period}+{offset}", f)

    def week_start(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The first session of each week (optionally offset)."""
        return self._nth("W", False, days_offset)

    def week_end(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The last session of each week."""
        return self._nth("W", True, days_offset)

    def month_start(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The first session of each month (optionally offset)."""
        return self._nth("M", False, days_offset)

    def month_end(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The last session of each month."""
        return self._nth("M", True, days_offset)

    def year_start(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The first session of each year."""
        return self._nth("Y", False, days_offset)

    def year_end(self, symbol=None, days_offset: int = 0) -> DateRule:
        """The last session of each year."""
        return self._nth("Y", True, days_offset)

    def on(self, *dates) -> DateRule:
        """Specific dates."""
        ds = {pd.Timestamp(d).normalize() for d in (dates[0] if len(dates) == 1 and isinstance(dates[0], (list, tuple)) else dates)}
        return DateRule("on", lambda d, idx, i: d.normalize() in ds)

    EveryDay, Every, WeekStart, WeekEnd, MonthStart, MonthEnd, YearStart, YearEnd, On = (
        every_day, every, week_start, week_end, month_start, month_end, year_start, year_end, on)


class TimeRules:
    """Factory of time rules (LEAN's self.time_rules)."""
    def __init__(self, algo):
        self._a = algo

    def at(self, hour: int = 0, minute: int = 0, *a, **k) -> TimeRule:
        """A clock time, New York (daily data: the session's close decision)."""
        return TimeRule(f"at {hour:02d}:{minute:02d}", hour * 60 + minute)

    def after_market_open(self, symbol=None, minutes_after_open: float = 0, *a, **k) -> TimeRule:
        """Minutes after the 9:30 open (daily data: the close decision)."""
        return TimeRule(f"{minutes_after_open} min after the open", 9 * 60 + 30 + float(minutes_after_open))

    def before_market_close(self, symbol=None, minutes_before_close: float = 0, *a, **k) -> TimeRule:
        """Minutes before the 16:00 close."""
        return TimeRule(f"{minutes_before_close} min before the close", 16 * 60 - float(minutes_before_close))

    def every(self, interval=None) -> TimeRule:
        """Every interval (hourly data: every bar; daily data: once per session)."""
        return TimeRule("every interval", None)

    @property
    def midnight(self) -> TimeRule:
        """Midnight."""
        return TimeRule("midnight", 0.0)

    @property
    def noon(self) -> TimeRule:
        """Noon."""
        return TimeRule("noon", 12 * 60.0)

    At, AfterMarketOpen, BeforeMarketClose, Every = at, after_market_open, before_market_close, every


def _intraday_events(events, idx: pd.DatetimeIndex, i: int) -> List[Callable]:
    """Hourly data: date rules decide the day (over the dates, not the bars); a time rule fires on the first bar of that
    day ending at or after its time (bar label + 1 hour), or on the day's last bar if none does; 'every interval' fires
    on every bar."""
    t = idx[i]
    day = t.normalize()
    days = idx.normalize().unique()
    di = int(days.get_loc(day))
    today = idx[(idx >= day) & (idx < day + pd.Timedelta(days=1))]
    ends = (today.hour * 60 + today.minute + 60).to_numpy()
    out = []
    for dr, tr, cb in events:
        if not dr._fn(day, days, di):
            continue
        at = getattr(tr, "at", 0.0)
        if at is None:
            out.append(cb)
            continue
        hit = np.nonzero(ends >= at)[0]
        k = int(hit[0]) if len(hit) else len(today) - 1
        if today[k] == t:
            out.append(cb)
    return out


class Schedule:
    """Scheduled events (LEAN's self.schedule)."""
    def __init__(self, algo):
        self._a = algo
        self.events: List[tuple] = []

    def on(self, date_rule: DateRule, time_rule: TimeRule, callback: Callable, *a) -> None:
        """Run `callback` on sessions matching `date_rule` at `time_rule`."""
        if not callable(callback):
            raise ValueError("schedule.on(date_rule, time_rule, callback): the callback must be a method or function.")
        self.events.append((date_rule, time_rule, callback))
        if time_rule.name not in ("midnight",) and not getattr(self._a, "_ql_intraday", False):
            self._a._ql_approx.add(f"schedule: '{time_rule.name}' runs at the session's close decision (daily data)")

    On = on


class _UniverseHelper:
    def __init__(self, algo):
        self._a = algo
        self.dollar_volume = _DollarVolume(algo)

    def etf(self, ticker, *a, **k):
        """A constituents universe. Only the S&P 500 (SPY, IVV, VOO, SPLG) has free point-in-time members.

        Raises:
            NotImplementedError: any other ETF.
        """
        t = _sym(ticker)
        if t in ("SPY", "IVV", "VOO", "SPLG"):
            return "__SP500_PIT__"
        raise NotImplementedError(f"universe.etf('{t}'): no free point-in-time constituents for this ETF — only the "
                                  "S&P 500 (SPY, IVV, VOO) is available. Use add_universe(selector) on the S&P 500.")

    ETF = etf


class _DollarVolume:
    def __init__(self, algo):
        self._a = algo

    def top(self, n: int):
        """A selector keeping the `n` symbols with the highest dollar volume."""
        return lambda funds: [f.symbol for f in sorted(funds, key=lambda f: -f.dollar_volume)[:int(n)]]

    Top = top


class _Field(float):
    """A Morningstar-style multi-period field: usable as a number, or via .value / .one_year / .twelve_months."""

    @property
    def value(self):
        """The fundamental field as a float (LEAN's `.value`)."""
        return float(self)

    one_year = twelve_months = three_months = value


class _Group:
    def __init__(self, **kv):
        for k, v in kv.items():
            setattr(self, k, v)


class MorningstarSectorCode(_Enum):
    """Morningstar sector codes (LEAN's MorningstarSectorCode)."""
    BASIC_MATERIALS, CONSUMER_CYCLICAL, FINANCIAL_SERVICES, REAL_ESTATE = 101, 102, 103, 104
    CONSUMER_DEFENSIVE, HEALTHCARE, UTILITIES = 205, 206, 207
    COMMUNICATION_SERVICES, ENERGY, INDUSTRIALS, TECHNOLOGY = 308, 309, 310, 311
    BasicMaterials, ConsumerCyclical, FinancialServices, RealEstate = 101, 102, 103, 104
    ConsumerDefensive, Healthcare, Utilities = 205, 206, 207
    CommunicationServices, Energy, Industrials, Technology = 308, 309, 310, 311


# Yahoo and GICS sector names → Morningstar sector codes (LEAN's asset_classification.morningstar_sector_code)
_MS_SECTOR = {"technology": 311, "information technology": 311, "financial services": 103, "financials": 103,
              "healthcare": 206, "health care": 206, "consumer cyclical": 102, "consumer discretionary": 102,
              "consumer defensive": 205, "consumer staples": 205, "energy": 309, "utilities": 207, "industrials": 310,
              "basic materials": 101, "materials": 101, "real estate": 104, "communication services": 308,
              "communication": 308, "telecommunication services": 308}


def morningstar_sector(name: Optional[str]) -> float:
    """The Morningstar sector code of a sector name, or NaN."""
    return float(_MS_SECTOR.get(str(name or "").strip().lower(), float("nan")))


# LEAN Fundamental field → Code Lab point-in-time fundamental (SEC filings as first filed, from the next session)
FUND_FIELDS = {"market_cap": "market_cap", "pe_ratio": "earnings_yield", "earning_yield": "earnings_yield",
               "pb_ratio": "book_to_price", "book_value_yield": "book_to_price", "ps_ratio": "sales_to_price",
               "sales_yield": "sales_to_price", "fcf_yield": "fcf_yield", "roe": "roe", "gross_margin": "gross_profitability",
               "debt_to_assets": "leverage", "basic_eps": "eps_ttm", "diluted_eps": "eps_ttm"}


class Fundamental:
    """What a universe selector receives per stock and session: price, volume, dollar volume, and — when the selector
    uses
    them — point-in-time fundamentals from SEC filings (US filers): market_cap; valuation_ratios.pe_ratio, pb_ratio,
    ps_ratio, earning_yield, fcf_yield; operation_ratios.roe, gross_margin, debt_to_assets;
    earning_reports.basic_eps.twelve_months. Missing values are NaN; has_fundamental_data says whether any exist."""

    def __init__(self, symbol: Symbol, price: float, volume: float, fund: Optional[Dict[str, float]] = None,
                 sector: Optional[str] = None):
        self.symbol, self.price, self.volume = symbol, price, volume
        self.dollar_volume = price * volume
        f = fund or {}
        g = lambda k: float(f.get(k, np.nan)) if f.get(k) is not None else float("nan")
        inv = lambda k: (1.0 / g(k)) if g(k) and np.isfinite(g(k)) and g(k) > 0 else float("nan")
        self.has_fundamental_data = any(np.isfinite(v) for v in f.values() if v is not None)
        self.market_cap = g("market_cap")
        self.valuation_ratios = _Group(pe_ratio=inv("earnings_yield"), earning_yield=g("earnings_yield"),
                                       pb_ratio=inv("book_to_price"), book_value_yield=g("book_to_price"),
                                       ps_ratio=inv("sales_to_price"), sales_yield=g("sales_to_price"), fcf_yield=g("fcf_yield"))
        self.operation_ratios = _Group(roe=_Field(g("roe")), gross_margin=_Field(g("gross_profitability")),
                                       debt_to_assets=_Field(g("leverage")))
        self.earning_reports = _Group(basic_eps=_Field(g("eps_ttm")), diluted_eps=_Field(g("eps_ttm")))
        # today's sector for every date (point-in-time sector history is not free) — reported as approximated
        code = morningstar_sector(sector)
        self.asset_classification = _Group(morningstar_sector_code=code, MorningstarSectorCode=code,
                                           morningstar_industry_group_code=float("nan"), morningstar_industry_code=float("nan"),
                                           sector_name=sector)
        self.AssetClassification = self.asset_classification
        self.Symbol, self.Price, self.Volume, self.DollarVolume, self.HasFundamentalData, self.MarketCap = (
            symbol, price, volume, self.dollar_volume, self.has_fundamental_data, self.market_cap)
        self.ValuationRatios, self.OperationRatios, self.EarningReports = self.valuation_ratios, self.operation_ratios, self.earning_reports


CoarseFundamental = Fundamental


class SecurityChanges:
    """Securities added to and removed from the universe, passed to on_securities_changed."""
    def __init__(self, added: List[Security], removed: List[Security]):
        self.added_securities, self.removed_securities = added, removed
        self.AddedSecurities, self.RemovedSecurities = added, removed


class PortfolioTarget:
    """A target holding. In the framework `quantity` is shares (PortfolioTarget.percent converts a fraction of portfolio
    value); in a set_holdings([...]) list it is a fraction, as in LEAN."""

    def __init__(self, symbol, quantity_or_percent: float, tag: str = ""):
        self.symbol, self.quantity = Symbol(_sym(symbol)), float(quantity_or_percent)
        self.percent_target = None
        self.tag = tag
        self.Symbol, self.Quantity = self.symbol, self.quantity

    @staticmethod
    def percent(algorithm, symbol, percent: float, *a, **k) -> Optional["PortfolioTarget"]:
        """A target of `percent` of portfolio value in `symbol`, converted to shares at the latest price (None without
        a price).
        """
        t = _sym(symbol)
        px = algorithm._ql_price(t)
        if not px or not np.isfinite(px):
            return None
        tpv = algorithm.portfolio.total_portfolio_value * (1 - algorithm.settings.free_portfolio_value_percentage)
        q = math.floor(abs(percent) * tpv / px) * (1 if percent >= 0 else -1)
        tg = PortfolioTarget(t, q)
        tg.percent_target = float(percent)
        return tg

    Percent = percent


class _Settings:
    def __init__(self):
        self.free_portfolio_value_percentage = 0.0025
        self.minimum_order_margin_portfolio_percentage = 0.0
        self.rebalance_portfolio_on_security_changes = False


class _UniverseSettings:
    def __init__(self):
        self.resolution = Resolution.DAILY
        self.leverage = 1.0
        self.data_normalization_mode = DataNormalizationMode.ADJUSTED


# ── Algorithm Framework (alpha → portfolio construction → risk → execution) ──
class InsightDirection(_Enum):
    """Insight direction: UP, DOWN, FLAT."""
    UP, DOWN, FLAT = 1, -1, 0
    Up, Down, Flat = UP, DOWN, FLAT


class InsightType(_Enum):
    """Insight type: PRICE or VOLATILITY."""
    PRICE, VOLATILITY = "price", "volatility"
    Price, Volatility = PRICE, VOLATILITY


class PortfolioBias(_Enum):
    """Allowed direction for portfolio construction: LONG, SHORT, LONG_SHORT."""
    LONG, SHORT, LONG_SHORT = 1, -1, 0
    Long, Short, LongShort = LONG, SHORT, LONG_SHORT


def _period_days(period) -> int:
    """An insight period in sessions: timedelta → its days (≥ 1), an int → that many daily bars, a Resolution → 1."""
    if isinstance(period, timedelta):
        return max(1, int(round(period.total_seconds() / 86400)))
    if isinstance(period, (int, float)) and not isinstance(period, bool):
        return max(1, int(period))
    return 1


class Insight:
    """A prediction: symbol, direction (UP / DOWN / FLAT), how long it holds (period), optional magnitude, confidence
    and
    weight. Active from the session it is emitted until its period (in sessions on daily data) has passed."""

    def __init__(self, symbol, period, type=InsightType.PRICE, direction=InsightDirection.FLAT, magnitude=None,
                 confidence=None, source_model=None, weight=None, tag=""):
        self.symbol = Symbol(_sym(symbol))
        self.period = period
        self.type, self.direction = type, int(direction)
        self.magnitude, self.confidence, self.weight = magnitude, confidence, weight
        self.source_model, self.tag = source_model, tag
        self.generated_time = self.close_time = None
        self._bars = _period_days(period)
        self._born = None
        self.Symbol, self.Direction, self.Period, self.Magnitude, self.Confidence, self.Weight = (
            self.symbol, self.direction, period, magnitude, confidence, weight)

    @staticmethod
    def price(symbol, period, direction, magnitude=None, confidence=None, source_model=None, weight=None, tag="") -> "Insight":
        """A price insight for `symbol` over `period` sessions."""
        return Insight(symbol, period, InsightType.PRICE, direction, magnitude, confidence, source_model, weight, tag)

    Price = price

    @staticmethod
    def group(*insights) -> List["Insight"]:
        """Insights as one list (accepts a list or varargs)."""
        return list(insights[0]) if len(insights) == 1 and isinstance(insights[0], (list, tuple)) else list(insights)

    Group = group

    def is_active(self, i: int) -> bool:
        """Whether the insight's period has not yet expired."""
        return self._born is not None and i < self._born + self._bars

    def __repr__(self):
        return f"Insight({self.symbol} {['DOWN', 'FLAT', 'UP'][self.direction + 1]} {self._bars}d)"


def _call(obj, snake: str, *args):
    """A model method by its snake_case or PascalCase name (LEAN Python accepts both)."""
    pas = "".join(w[:1].upper() + w[1:] for w in snake.split("_"))
    fn = getattr(obj, pas, None) if type(obj).__dict__.get(pas) or any(pas in c.__dict__ for c in type(obj).__mro__[:-1]
                                                                     if c.__module__ != __name__) else None
    return (fn or getattr(obj, snake))(*args)


def _as_list(x) -> list:
    if x is None:
        return []
    if isinstance(x, (list, tuple)):
        return list(x)
    if isinstance(x, Insight):
        return [x]
    return list(x)


class AlphaModel:
    """Override update(algorithm, data) → list of Insight; optionally on_securities_changed(algorithm, changes)."""

    def __init__(self, *a, **k):
        self.name = type(self).__name__

    def update(self, algorithm, data) -> List[Insight]:
        """Emit insights for this slice (override)."""
        return []

    def on_securities_changed(self, algorithm, changes) -> None:
        """React to universe changes (override)."""
        pass


class NullAlphaModel(AlphaModel):
    """An alpha model that emits nothing."""
    pass


class ConstantAlphaModel(AlphaModel):
    """The same insight for every security, re-emitted when the previous one expires."""

    def __init__(self, type, direction, period, magnitude=None, confidence=None, weight=None):
        super().__init__()
        self.type, self.direction, self.period = type, direction, period
        self.magnitude, self.confidence, self.weight = magnitude, confidence, weight
        self._last: Dict[str, int] = {}

    def update(self, algorithm, data):
        """Emit the same insight for every security each period."""
        out, i, n = [], algorithm._ql_ctx.i, _period_days(self.period)
        for t in list(algorithm.securities.keys()):
            if t in data and (t not in self._last or i - self._last[t] >= n):
                self._last[t] = i
                out.append(Insight(t, self.period, self.type, self.direction, self.magnitude, self.confidence,
                                   self.name, self.weight))
        return out


class EmaCrossAlphaModel(AlphaModel):
    """UP when the fast EMA crosses above the slow one, DOWN when below (LEAN's model); insight period = fast bars."""

    def __init__(self, fast_period: int = 12, slow_period: int = 26, resolution=Resolution.DAILY):
        super().__init__()
        self.fast_period, self.slow_period = int(fast_period), int(slow_period)
        self._s: Dict[str, Dict[str, Any]] = {}

    def on_securities_changed(self, algorithm, changes):
        """Create or drop the fast / slow EMAs for changed securities."""
        for sec in changes.added_securities:
            t = _sym(sec)
            if t not in self._s:
                f, s = algorithm.ema(t, self.fast_period), algorithm.ema(t, self.slow_period)
                algorithm.warm_up_indicator(t, f)
                algorithm.warm_up_indicator(t, s)
                self._s[t] = {"fast": f, "slow": s, "above": None}
        for sec in changes.removed_securities:
            self._s.pop(_sym(sec), None)

    def update(self, algorithm, data):
        """UP when the fast EMA crosses above the slow, DOWN when it crosses below."""
        out = []
        for t, st in self._s.items():
            f, s = st["fast"], st["slow"]
            if not (f.is_ready and s.is_ready) or t not in data:
                continue
            above = f.current.value > s.current.value
            if st["above"] is not None and above != st["above"]:
                out.append(Insight.price(t, timedelta(days=self.fast_period),
                                         InsightDirection.UP if above else InsightDirection.DOWN, source_model=self.name))
            st["above"] = above
        return out


class MacdAlphaModel(AlphaModel):
    """Direction of the MACD histogram (normalised by price) beyond a small bounce threshold; LEAN's model."""

    def __init__(self, fast_period: int = 12, slow_period: int = 26, signal_period: int = 9,
                 moving_average_type=MovingAverageType.EXPONENTIAL, resolution=Resolution.DAILY):
        super().__init__()
        self.args = (int(fast_period), int(slow_period), int(signal_period), moving_average_type)
        self._s: Dict[str, Dict[str, Any]] = {}
        self.bounce = 0.01

    def on_securities_changed(self, algorithm, changes):
        """Create or drop the MACD for changed securities."""
        for sec in changes.added_securities:
            t = _sym(sec)
            if t not in self._s:
                m = algorithm.macd(t, *self.args)
                algorithm.warm_up_indicator(t, m)
                self._s[t] = {"macd": m, "dir": InsightDirection.FLAT}
        for sec in changes.removed_securities:
            self._s.pop(_sym(sec), None)

    def update(self, algorithm, data):
        """Direction from the MACD signal crossing, with a bounce threshold."""
        out = []
        for t, st in self._s.items():
            m = st["macd"]
            px = algorithm.securities[t].price if t in algorithm.securities else float("nan")
            if not m.is_ready or not px or not np.isfinite(px) or t not in data:
                continue
            nh = (m.current.value - m.signal.current.value) / px
            d = InsightDirection.UP if nh > self.bounce else InsightDirection.DOWN if nh < -self.bounce else InsightDirection.FLAT
            if d != st["dir"]:
                st["dir"] = d
                out.append(Insight.price(t, timedelta(days=self.args[0]), d, source_model=self.name))
        return out


class RsiAlphaModel(AlphaModel):
    """RSI below 30 → UP, above 70 → DOWN, emitted when the state changes (LEAN's model); period = RSI period."""

    def __init__(self, period: int = 14, resolution=Resolution.DAILY):
        super().__init__()
        self.period = int(period)
        self._s: Dict[str, Dict[str, Any]] = {}

    def on_securities_changed(self, algorithm, changes):
        """Create or drop the RSI for changed securities."""
        for sec in changes.added_securities:
            t = _sym(sec)
            if t not in self._s:
                r = algorithm.rsi(t, self.period, MovingAverageType.WILDERS)
                algorithm.warm_up_indicator(t, r)
                self._s[t] = {"rsi": r, "state": "middle"}
        for sec in changes.removed_securities:
            self._s.pop(_sym(sec), None)

    def update(self, algorithm, data):
        """UP when RSI leaves oversold (below 30), DOWN when it leaves overbought (above 70)."""
        out = []
        for t, st in self._s.items():
            r = st["rsi"]
            if not r.is_ready or t not in data:
                continue
            v = r.current.value
            state = "low" if v < 30 else "high" if v > 70 else "middle"
            if state != st["state"] and state != "middle":
                out.append(Insight.price(t, timedelta(days=self.period),
                                         InsightDirection.UP if state == "low" else InsightDirection.DOWN,
                                         source_model=self.name))
            st["state"] = state
        return out


class HistoricalReturnsAlphaModel(AlphaModel):
    """Direction of each security's return over the lookback, with that return as the magnitude."""

    def __init__(self, lookback: int = 1, resolution=Resolution.DAILY):
        super().__init__()
        self.lookback = int(lookback)

    def update(self, algorithm, data):
        """Direction and magnitude from each security's return over the lookback."""
        out = []
        for t in list(algorithm.securities.keys()):
            if t not in data:
                continue
            h = algorithm.history(t, self.lookback + 1)
            if len(h) < self.lookback + 1:
                continue
            c = h["close"].to_numpy()
            r = c[-1] / c[0] - 1
            out.append(Insight.price(t, timedelta(days=self.lookback), InsightDirection.UP if r > 0 else
                                     InsightDirection.DOWN if r < 0 else InsightDirection.FLAT, magnitude=float(r),
                                     source_model=self.name))
        return out


class PortfolioConstructionModel:
    """Override create_targets(algorithm, insights) → list of PortfolioTarget. `rebalance`: a Resolution (every
    session), a timedelta, a function of the time returning the next rebalance time, or None (only when insights
    change)."""

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, *a, **k):
        self.rebalance, self.portfolio_bias = rebalance, portfolio_bias
        self._next = None

    def create_targets(self, algorithm, insights) -> List["PortfolioTarget"]:
        """Turn active insights into portfolio targets (override)."""
        return []

    def on_securities_changed(self, algorithm, changes) -> None:
        """React to universe changes (override)."""
        pass

    def _due(self, algorithm) -> bool:
        r, now = self.rebalance, algorithm.time
        if r is None:
            return False
        if isinstance(r, str):                               # a Resolution: every session on daily data
            return True
        if isinstance(r, timedelta):
            if self._next is None or now >= self._next:
                self._next = now + r
                return True
            return False
        if callable(r):
            if self._next is None or now >= self._next:
                nxt = r(now)
                self._next = nxt if isinstance(nxt, datetime) else now + timedelta(days=1)
                return True
        return False

    def _bias_ok(self, d: int) -> bool:
        return not ((self.portfolio_bias == PortfolioBias.LONG and d < 0) or (self.portfolio_bias == PortfolioBias.SHORT and d > 0))

    def _weights_to_targets(self, algorithm, weights: Dict[str, float], insights: List[Insight]) -> List["PortfolioTarget"]:
        tg = [PortfolioTarget.percent(algorithm, t, w) for t, w in weights.items()]
        for ins in insights:                                 # filtered out by the bias → flat
            if ins.symbol.value not in weights:
                tg.append(PortfolioTarget(ins.symbol, 0))
        return [t for t in tg if t is not None]


class NullPortfolioConstructionModel(PortfolioConstructionModel):
    """Portfolio construction that creates no targets."""
    def __init__(self, *a, **k):
        super().__init__(None)


class EqualWeightingPortfolioConstructionModel(PortfolioConstructionModel):
    """Equal weight across the active insights' directions (FLAT → 0), as LEAN."""

    def create_targets(self, algorithm, insights):
        """Equal weight across securities with an active UP / DOWN insight."""
        act = [i for i in insights if self._bias_ok(i.direction)]
        n = sum(1 for i in act if i.direction != 0)
        w = {i.symbol.value: (i.direction / n if n else 0.0) for i in act}
        return self._weights_to_targets(algorithm, w, insights)


class InsightWeightingPortfolioConstructionModel(PortfolioConstructionModel):
    """Weights ∝ each insight's |weight| (scaled down so gross ≤ 100%), signed by direction."""

    _attr = "weight"

    def create_targets(self, algorithm, insights):
        """Weights in proportion to each insight's weight (scaled down if they exceed 100%)."""
        act = [i for i in insights if self._bias_ok(i.direction) and getattr(i, self._attr) is not None]
        tot = sum(abs(float(getattr(i, self._attr))) for i in act)
        scale = 1.0 / tot if tot > 1 else 1.0
        w = {i.symbol.value: i.direction * abs(float(getattr(i, self._attr))) * scale for i in act}
        return self._weights_to_targets(algorithm, w, insights)


class ConfidenceWeightingPortfolioConstructionModel(InsightWeightingPortfolioConstructionModel):
    """Weights in proportion to each insight's confidence."""
    _attr = "confidence"


class RiskParityPortfolioConstructionModel(PortfolioConstructionModel):
    """Inverse-volatility weights (60 sessions) across the insights' directions — a simple risk-parity allocation."""

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, lookback: int = 60, *a, **k):
        super().__init__(rebalance, portfolio_bias)
        self.lookback = int(lookback)

    def create_targets(self, algorithm, insights):
        """Inverse-volatility (risk-parity) weights across active insights."""
        act = [i for i in insights if self._bias_ok(i.direction) and i.direction != 0]
        inv = {}
        for i in act:
            h = algorithm.history(i.symbol, self.lookback + 1)
            r = h["close"].pct_change().dropna() if len(h) > 2 else None
            sd = float(r.std()) if r is not None and len(r) > 2 else 0.0
            if sd > 0:
                inv[i.symbol.value] = (i.direction, 1.0 / sd)
        tot = sum(v for _, v in inv.values())
        w = {t: d * v / tot for t, (d, v) in inv.items()} if tot else {}
        return self._weights_to_targets(algorithm, w, insights)


class RiskManagementModel:
    """Override manage_risk(algorithm, targets) → targets that override the portfolio model's for their symbols."""

    def manage_risk(self, algorithm, targets) -> List["PortfolioTarget"]:
        """Adjust targets to manage risk (override)."""
        return []

    def on_securities_changed(self, algorithm, changes) -> None:
        """React to universe changes (override)."""
        pass


class NullRiskManagementModel(RiskManagementModel):
    """Risk management that changes nothing."""
    pass


class MaximumDrawdownPercentPerSecurity(RiskManagementModel):
    """Flatten a holding once its unrealized loss exceeds the limit (LEAN: 5%)."""

    def __init__(self, maximum_drawdown_percent: float = 0.05):
        self.limit = abs(float(maximum_drawdown_percent))

    def manage_risk(self, algorithm, targets):
        """Liquidate a security whose unrealised loss exceeds the limit."""
        out = []
        for t, h in algorithm.portfolio.items():
            if h.invested and h.average_price and np.isfinite(h.price):
                pnl = (h.price / h.average_price - 1) * (1 if h.quantity > 0 else -1)
                if pnl < -self.limit:
                    out.append(PortfolioTarget(t, 0))
        return out


class MaximumUnrealizedProfitPercentPerSecurity(RiskManagementModel):
    """Take profit: flatten a holding once its unrealized gain exceeds the limit (LEAN: 5%)."""

    def __init__(self, maximum_unrealized_profit_percent: float = 0.05):
        self.limit = abs(float(maximum_unrealized_profit_percent))

    def manage_risk(self, algorithm, targets):
        """Take profit on a security whose unrealised gain exceeds the limit."""
        out = []
        for t, h in algorithm.portfolio.items():
            if h.invested and h.average_price and np.isfinite(h.price):
                pnl = (h.price / h.average_price - 1) * (1 if h.quantity > 0 else -1)
                if pnl > self.limit:
                    out.append(PortfolioTarget(t, 0))
        return out


class MaximumDrawdownPercentPortfolio(RiskManagementModel):
    """Flatten everything once the portfolio is down more than the limit from its start (or, trailing, its peak)."""

    def __init__(self, maximum_drawdown_percent: float = 0.05, is_trailing: bool = False):
        self.limit, self.trailing = abs(float(maximum_drawdown_percent)), bool(is_trailing)
        self._ref = None

    def manage_risk(self, algorithm, targets):
        """Liquidate everything when the portfolio's drawdown (from start or peak) exceeds the limit."""
        v = algorithm.portfolio.total_portfolio_value
        if self._ref is None or (self.trailing and v > self._ref):
            self._ref = v
        if self._ref and v / self._ref - 1 < -self.limit:
            self._ref = v                                       # reset after liquidating, as LEAN
            return [PortfolioTarget(t, 0) for t, h in algorithm.portfolio.items() if h.invested]
        return []


class TrailingStopRiskManagementModel(RiskManagementModel):
    """Flatten a holding once it falls the given fraction from its best price since entry."""

    def __init__(self, maximum_drawdown_percent: float = 0.05):
        self.limit = abs(float(maximum_drawdown_percent))
        self._best: Dict[str, float] = {}

    def manage_risk(self, algorithm, targets):
        """Liquidate a security that falls the given percentage from its high since entry."""
        out = []
        for t, h in algorithm.portfolio.items():
            if not h.invested or not np.isfinite(h.price):
                self._best.pop(t, None)
                continue
            long = h.quantity > 0
            b = self._best.get(t, h.price)
            b = max(b, h.price) if long else min(b, h.price)
            self._best[t] = b
            dd = (h.price / b - 1) if long else (b / h.price - 1)
            if dd < -self.limit:
                out.append(PortfolioTarget(t, 0))
                self._best.pop(t, None)
        return out


class CompositeRiskManagementModel(RiskManagementModel):
    """Several risk models applied in turn."""
    def __init__(self, *models):
        self.models = list(models[0]) if len(models) == 1 and isinstance(models[0], (list, tuple)) else list(models)

    def manage_risk(self, algorithm, targets):
        """Apply each risk model in order."""
        out = []
        for m in self.models:
            out += _as_list(_call(m, "manage_risk", algorithm, targets))
        return out


class ExecutionModel:
    """Override execute(algorithm, targets): place the orders that move holdings to the targets."""

    def execute(self, algorithm, targets) -> None:
        """Place orders to reach the targets (override)."""
        pass

    def on_securities_changed(self, algorithm, changes) -> None:
        """React to universe changes (override)."""
        pass


class NullExecutionModel(ExecutionModel):
    """Execution that places no orders."""
    pass


class ImmediateExecutionModel(ExecutionModel):
    """Market orders for the difference between each target and holdings plus open orders (LEAN)."""

    def execute(self, algorithm, targets):
        """Market orders for the difference between targets and holdings."""
        for tg in targets:
            t = _sym(tg.symbol)
            q = tg.quantity - algorithm.portfolio[t].quantity - algorithm._ql_open_quantity_all(t)
            if abs(q) >= 1:
                algorithm.market_order(t, math.floor(abs(q)) * (1 if q > 0 else -1), tag="framework")


# daily data: these execute at the next session's open like ImmediateExecutionModel (reported)
VolumeWeightedAveragePriceExecutionModel = StandardDeviationExecutionModel = SpreadExecutionModel = ImmediateExecutionModel


class UniverseSelectionModel:
    """Base of universe selection models."""
    pass


class ManualUniverseSelectionModel(UniverseSelectionModel):
    """A fixed list of securities (read without running the code, like add_equity)."""

    def __init__(self, symbols=None, *a, **k):
        self.symbols = [_sym(s) for s in (symbols or [])]


class FundamentalUniverseSelectionModel(UniverseSelectionModel):
    """select(fundamentals) → symbols each session on point-in-time S&P 500 members (as add_universe)."""

    def __init__(self, selector=None, *a, **k):
        self.selector = selector

    def select(self, algorithm, fundamentals):
        """Run the selector on this session's fundamentals."""
        return self.selector(fundamentals) if self.selector else []


CoarseFundamentalUniverseSelectionModel = FundamentalUniverseSelectionModel


# ── more LEAN framework models: optimisers, sector / accumulative / mean-reversion construction, sector risk, pairs ──
def _ql_sector_of(algorithm, t: str) -> float:
    """The Morningstar sector code of a security (today's sector, as Fundamental), NaN when unknown."""
    ctx = algorithm._ql_ctx
    info = (getattr(getattr(ctx, "_data", None), "instruments", {}) or {}) if ctx is not None else {}
    return morningstar_sector((info.get(_sym(t)) or {}).get("sector"))


def _ql_returns(algorithm, symbols: List[str], period: int, lookback: int = 1) -> pd.DataFrame:
    """`lookback`-session returns over the last `period` sessions, one column per symbol (rows with gaps dropped)."""
    cols = {}
    for t in symbols:
        h = algorithm.history(t, period * max(1, lookback) + max(1, lookback))
        if len(h):
            c = h["close"].droplevel(0) if isinstance(h.index, pd.MultiIndex) else h["close"]
            cols[t] = c.pct_change(max(1, lookback)).iloc[max(1, lookback)::max(1, lookback)]
    return pd.DataFrame(cols).dropna() if cols else pd.DataFrame()


class _Optimizer:
    """Base of the portfolio optimisers: optimize(historical_returns, expected_returns=None, covariance=None) → weights
    (an array in the returns' column order). Bounds per weight are lower..upper; the weights sum to 1."""

    def __init__(self, minimum_weight: float = -1.0, maximum_weight: float = 1.0, *a, **k):
        self.lower, self.upper = float(minimum_weight), float(maximum_weight)

    def _inputs(self, historical_returns, expected_returns, covariance):
        r = pd.DataFrame(historical_returns)
        mu = np.asarray(expected_returns if expected_returns is not None else r.mean(), float)
        cov = np.asarray(covariance if covariance is not None else r.cov(), float)
        return mu, cov

    def _solve(self, objective, n: int, extra=()) -> np.ndarray:
        from scipy.optimize import minimize
        x0 = np.full(n, 1.0 / n)
        cons = [{"type": "eq", "fun": lambda w: np.sum(w) - 1.0}, *extra]
        res = minimize(objective, x0, method="SLSQP", bounds=[(self.lower, self.upper)] * n, constraints=cons,
                       options={"maxiter": 200, "ftol": 1e-10})
        return res.x if res.success and np.all(np.isfinite(res.x)) else None


class MinimumVariancePortfolioOptimizer(_Optimizer):
    """LEAN's minimum-variance optimiser: minimise wᵀΣw with Σw = 1, aiming at `target_return` (per period); when the
    target can't be met it falls back to the plain minimum-variance portfolio, then to equal weights."""

    def __init__(self, minimum_weight: float = -1.0, maximum_weight: float = 1.0, target_return: float = 0.02, *a, **k):
        super().__init__(minimum_weight, maximum_weight)
        self.target_return = target_return

    def optimize(self, historical_returns, expected_returns=None, covariance=None) -> np.ndarray:
        """Minimum-variance weights (target return when feasible)."""
        mu, cov = self._inputs(historical_returns, expected_returns, covariance)
        n = len(mu)
        if n == 0:
            return np.array([])
        var = lambda w: float(w @ cov @ w)
        w = None
        if self.target_return is not None:
            w = self._solve(var, n, ({"type": "eq", "fun": lambda w: float(w @ mu) - self.target_return},))
        if w is None:
            w = self._solve(var, n)
        return w if w is not None else np.full(n, 1.0 / n)

    Optimize = optimize


class MaximumSharpeRatioPortfolioOptimizer(_Optimizer):
    """LEAN's maximum-Sharpe optimiser: maximise (wᵀμ − rf) / √(wᵀΣw) with Σw = 1 (equal weights if it fails)."""

    def __init__(self, minimum_weight: float = -1.0, maximum_weight: float = 1.0, risk_free_rate: float = 0.0, *a, **k):
        super().__init__(minimum_weight, maximum_weight)
        self.risk_free_rate = float(risk_free_rate)

    def optimize(self, historical_returns, expected_returns=None, covariance=None) -> np.ndarray:
        """Maximum-Sharpe weights."""
        mu, cov = self._inputs(historical_returns, expected_returns, covariance)
        n = len(mu)
        if n == 0:
            return np.array([])
        neg_sharpe = lambda w: -(float(w @ mu) - self.risk_free_rate) / math.sqrt(max(float(w @ cov @ w), 1e-18))
        w = self._solve(neg_sharpe, n)
        return w if w is not None else np.full(n, 1.0 / n)

    Optimize = optimize


def _optimise(opt, returns: pd.DataFrame, mu=None, cov=None) -> np.ndarray:
    fn = getattr(opt, "optimize", None) or getattr(opt, "Optimize")
    return np.asarray(fn(returns, mu, cov) if (mu is not None or cov is not None) else fn(returns), float)


class MeanVarianceOptimizationPortfolioConstructionModel(PortfolioConstructionModel):
    """LEAN's mean-variance model: weights from an optimiser (default MinimumVariancePortfolioOptimizer, target return
    2%) over `period` returns of `lookback` sessions for the securities with active insights. As in LEAN the weights
    come from the optimiser, not the insight directions; a bias other than LONG_SHORT zeroes weights of the wrong sign."""

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, lookback: int = 1,
                 period: int = 63, resolution=Resolution.DAILY, target_return: float = 0.02, optimizer=None, *a, **k):
        super().__init__(rebalance, portfolio_bias)
        self.lookback, self.period = int(lookback), int(period)
        lo = 0.0 if portfolio_bias == PortfolioBias.LONG else -1.0
        hi = 0.0 if portfolio_bias == PortfolioBias.SHORT else 1.0
        self.optimizer = optimizer or MinimumVariancePortfolioOptimizer(lo, hi, target_return)

    def _weights(self, algorithm, insights, syms, returns) -> np.ndarray:
        return _optimise(self.optimizer, returns)

    def create_targets(self, algorithm, insights):
        """Optimised weights for the securities with active insights."""
        syms = sorted({i.symbol.value for i in insights})
        if not syms:
            return []
        returns = _ql_returns(algorithm, syms, self.period, self.lookback)
        if returns.shape[0] < 3 or returns.shape[1] == 0:
            return self._weights_to_targets(algorithm, {}, insights)       # not enough history yet → flat
        w = self._weights(algorithm, insights, list(returns.columns), returns)
        weights = {t: float(x) for t, x in zip(returns.columns, w) if self._bias_ok(int(np.sign(x)))}
        return self._weights_to_targets(algorithm, weights, insights)


class BlackLittermanOptimizationPortfolioConstructionModel(MeanVarianceOptimizationPortfolioConstructionModel):
    """Black-Litterman: an equal-weight equilibrium prior Π = δΣw, blended with views from the insights that carry a
    magnitude (each such insight is an absolute view: that security returns direction × |magnitude| per period), view
    uncertainty Ω = diag(P τΣ Pᵀ); the posterior returns and covariance go to a maximum-Sharpe optimiser. Insights
    without a magnitude are not views; with no views the prior is used."""

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, lookback: int = 1,
                 period: int = 63, resolution=Resolution.DAILY, risk_free_rate: float = 0.0, delta: float = 2.5,
                 tau: float = 0.05, optimizer=None, *a, **k):
        lo = 0.0 if portfolio_bias == PortfolioBias.LONG else -1.0
        hi = 0.0 if portfolio_bias == PortfolioBias.SHORT else 1.0
        super().__init__(rebalance, portfolio_bias, lookback, period, resolution, None,
                         optimizer or MaximumSharpeRatioPortfolioOptimizer(lo, hi, risk_free_rate))
        self.delta, self.tau = float(delta), float(tau)

    def posterior(self, returns: pd.DataFrame, insights) -> Tuple[np.ndarray, np.ndarray]:
        """Posterior expected returns and covariance for the returns' columns given the insights' views."""
        syms = list(returns.columns)
        cov = returns.cov().to_numpy(float)
        n = len(syms)
        pi = self.delta * cov @ np.full(n, 1.0 / n)
        views = [i for i in insights if i.magnitude is not None and i.symbol.value in syms and i.direction != 0]
        if not views:
            return pi, cov
        P = np.zeros((len(views), n))
        Q = np.zeros(len(views))
        for r, i in enumerate(views):
            P[r, syms.index(i.symbol.value)] = 1.0
            Q[r] = i.direction * abs(float(i.magnitude))
        ts = self.tau * cov
        omega = np.diag(np.maximum(np.diag(P @ ts @ P.T), 1e-12))
        inv_ts = np.linalg.pinv(ts)
        inv_om = np.linalg.inv(omega)
        m = np.linalg.pinv(inv_ts + P.T @ inv_om @ P)
        mu = m @ (inv_ts @ pi + P.T @ inv_om @ Q)
        return mu, cov + m

    def _weights(self, algorithm, insights, syms, returns):
        mu, cov = self.posterior(returns, insights)
        return _optimise(self.optimizer, returns, mu, cov)


class SectorWeightingPortfolioConstructionModel(PortfolioConstructionModel):
    """Equal weight per sector, then equal within each sector across its UP / DOWN insights (LEAN). Securities with
    no known sector are left out. Sectors are today's (no free sector history)."""

    def create_targets(self, algorithm, insights):
        """Equal weight per sector, then equal within the sector."""
        groups: Dict[float, List[Insight]] = {}
        for i in insights:
            code = _ql_sector_of(algorithm, i.symbol.value)
            if i.direction != 0 and self._bias_ok(i.direction) and np.isfinite(code):
                groups.setdefault(code, []).append(i)
        w = {}
        for members in groups.values():
            for i in members:
                w[i.symbol.value] = i.direction / len(groups) / len(members)
        return self._weights_to_targets(algorithm, w, insights)


class AccumulativeInsightPortfolioConstructionModel(PortfolioConstructionModel):
    """Every active insight adds direction × `percent` (default 3%) to its security's weight, so repeated insights
    accumulate (LEAN); a gross weight above 100% is scaled down."""

    _ql_all_insights = True                                   # receives every active insight, not just the latest

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, percent: float = 0.03, *a, **k):
        super().__init__(rebalance, portfolio_bias)
        self.percent = abs(float(percent))

    def create_targets(self, algorithm, insights):
        """Sum of direction × percent over all active insights per security."""
        w: Dict[str, float] = {}
        for i in insights:
            if self._bias_ok(i.direction):
                w[i.symbol.value] = w.get(i.symbol.value, 0.0) + i.direction * self.percent
        gross = sum(abs(v) for v in w.values())
        if gross > 1:
            w = {t: v / gross for t, v in w.items()}
        latest = {i.symbol.value: i for i in insights}
        return self._weights_to_targets(algorithm, w, list(latest.values()))


def _simplex(v: np.ndarray) -> np.ndarray:
    """Euclidean projection onto the simplex {w ≥ 0, Σw = 1}."""
    u = np.sort(v)[::-1]
    css = np.cumsum(u)
    rho = np.nonzero(u * np.arange(1, len(v) + 1) > (css - 1))[0][-1]
    return np.maximum(v - (css[rho] - 1) / (rho + 1.0), 0.0)


class MeanReversionPortfolioConstructionModel(PortfolioConstructionModel):
    """On-Line Moving Average Reversion (OLMAR, Li & Hoi 2012), as LEAN: each security's expected price relative is
    1 + direction × magnitude when the insight has a magnitude, else its `window_size`-session average ÷ price; the
    weights move from the current ones towards the expected reverters by the passive-aggressive step and are projected
    onto long-only weights summing to 1."""

    def __init__(self, rebalance=Resolution.DAILY, portfolio_bias=PortfolioBias.LONG_SHORT, reversion_threshold: float = 1,
                 window_size: int = 20, resolution=Resolution.DAILY, *a, **k):
        super().__init__(rebalance, portfolio_bias)
        self.epsilon, self.window = float(reversion_threshold), int(window_size)

    def create_targets(self, algorithm, insights):
        """OLMAR weights across the securities with active insights."""
        act = [i for i in insights if i.direction != 0]
        syms, rel = [], []
        for i in act:
            t = i.symbol.value
            if i.magnitude is not None:
                x = 1 + i.direction * float(i.magnitude)
            else:
                h = algorithm.history(t, self.window)
                px = algorithm._ql_price(t)
                x = float(h["close"].mean()) / px if len(h) >= self.window and px and np.isfinite(px) else float("nan")
            if np.isfinite(x):
                syms.append(t)
                rel.append(x)
        if not syms:
            return self._weights_to_targets(algorithm, {}, insights)
        x = np.array(rel)
        tpv = algorithm.portfolio.total_portfolio_value or 1.0
        b = np.array([max(algorithm.portfolio[t].quantity * (algorithm._ql_price(t) or 0.0), 0.0) / tpv for t in syms])
        b = b / b.sum() if b.sum() > 0 else np.full(len(syms), 1.0 / len(syms))
        dev = x - x.mean()
        norm = float(dev @ dev)
        lam = max(0.0, (self.epsilon - float(b @ x)) / norm) if norm > 0 else 0.0
        w = _simplex(b + lam * dev)
        return self._weights_to_targets(algorithm, dict(zip(syms, map(float, w))), insights)


class MaximumSectorExposureRiskManagementModel(RiskManagementModel):
    """Scales down the targets of any sector whose gross target value exceeds `maximum_sector_exposure` (default 20%)
    of portfolio value (LEAN). Securities with no known sector are not limited."""

    def __init__(self, maximum_sector_exposure: float = 0.20):
        if maximum_sector_exposure <= 0:
            raise ValueError("MaximumSectorExposureRiskManagementModel: maximum_sector_exposure must be positive.")
        self.limit = float(maximum_sector_exposure)

    def manage_risk(self, algorithm, targets):
        """Proportionally smaller targets for sectors over the limit."""
        tpv = algorithm.portfolio.total_portfolio_value
        if not tpv or tpv <= 0:
            return []
        by: Dict[float, List[Tuple[Any, float]]] = {}
        for tg in targets:
            t = _sym(tg.symbol)
            code, px = _ql_sector_of(algorithm, t), algorithm._ql_price(t)
            if np.isfinite(code) and px and np.isfinite(px):
                by.setdefault(code, []).append((tg, abs(tg.quantity) * px))
        out = []
        for members in by.values():
            gross = sum(v for _, v in members)
            if gross > self.limit * tpv:
                ratio = self.limit * tpv / gross
                for tg, _ in members:
                    q = math.floor(abs(tg.quantity) * ratio) * (1 if tg.quantity >= 0 else -1)
                    out.append(PortfolioTarget(tg.symbol, q))
        return out


class BasePairsTradingAlphaModel(AlphaModel):
    """Pairs trading on the price ratio of each pair that passes has_passed_test (LEAN): above mean + threshold × std
    → the first DOWN and the second UP; below mean − threshold × std → the reverse; back across the mean → both FLAT.
    Mean and std are a 500-session exponential mean and standard deviation of the ratio (fewer when less history
    exists, from 60 sessions); insights last `lookback` sessions."""

    _window, _min_bars = 500, 60

    def __init__(self, lookback: int = 1, resolution=Resolution.DAILY, threshold: float = 1, *a, **k):
        super().__init__()
        self.lookback, self.threshold = max(1, int(lookback)), float(threshold)
        self.securities: List[str] = []
        self.pairs: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def has_passed_test(self, algorithm, asset1, asset2) -> bool:
        """Whether the pair is traded (override; every pair by default)."""
        return True

    def _rebuild(self, algorithm) -> None:
        keep = {}
        for a_i, a in enumerate(self.securities):
            for b in self.securities[a_i + 1:]:
                if _call(self, "has_passed_test", algorithm, Symbol(a), Symbol(b)):
                    keep[(a, b)] = self.pairs.get((a, b)) or {"state": 0}
        self.pairs = keep

    def on_securities_changed(self, algorithm, changes):
        """Track the universe and rebuild the pairs."""
        for sec in changes.added_securities:
            if _sym(sec) not in self.securities:
                self.securities.append(_sym(sec))
        for sec in changes.removed_securities:
            if _sym(sec) in self.securities:
                self.securities.remove(_sym(sec))
        self._rebuild(algorithm)

    def _ratio(self, algorithm, a: str, b: str) -> Optional[pd.Series]:
        ha, hb = algorithm.history(a, self._window), algorithm.history(b, self._window)
        if not len(ha) or not len(hb):
            return None
        ca = ha["close"].droplevel(0) if isinstance(ha.index, pd.MultiIndex) else ha["close"]
        cb = hb["close"].droplevel(0) if isinstance(hb.index, pd.MultiIndex) else hb["close"]
        r = (ca / cb).replace([np.inf, -np.inf], np.nan).dropna()
        return r if len(r) >= self._min_bars else None

    def update(self, algorithm, data):
        """Insight pairs when a ratio leaves or returns inside its band."""
        out = []
        period = timedelta(days=self.lookback)
        for (a, b), st in self.pairs.items():
            if a not in data or b not in data:
                continue
            r = self._ratio(algorithm, a, b)
            if r is None:
                continue
            mean = float(r.ewm(span=self._window, adjust=False).mean().iloc[-1])
            std = float(r.std())
            x = float(r.iloc[-1])
            state = st["state"]
            if x > mean + self.threshold * std and state != -1:
                st["state"] = -1                                   # ratio rich: short the first, long the second
                out += [Insight.price(a, period, InsightDirection.DOWN, source_model=self.name),
                        Insight.price(b, period, InsightDirection.UP, source_model=self.name)]
            elif x < mean - self.threshold * std and state != 1:
                st["state"] = 1
                out += [Insight.price(a, period, InsightDirection.UP, source_model=self.name),
                        Insight.price(b, period, InsightDirection.DOWN, source_model=self.name)]
            elif state != 0 and ((state == -1 and x <= mean) or (state == 1 and x >= mean)):
                st["state"] = 0
                out += [Insight.price(a, period, InsightDirection.FLAT, source_model=self.name),
                        Insight.price(b, period, InsightDirection.FLAT, source_model=self.name)]
        return out


class PearsonCorrelationPairsTradingAlphaModel(BasePairsTradingAlphaModel):
    """Trades the single most correlated pair (Pearson correlation of daily returns over `lookback` sessions, at least
    `minimum_correlation`) with the base pairs model (LEAN; default lookback 15, threshold 1, minimum 0.5)."""

    def __init__(self, lookback: int = 15, resolution=Resolution.DAILY, threshold: float = 1,
                 minimum_correlation: float = 0.5, *a, **k):
        super().__init__(lookback, resolution, threshold)
        self.minimum_correlation = float(minimum_correlation)
        self.best_pair: Optional[Tuple[str, str]] = None

    def on_securities_changed(self, algorithm, changes):
        """Recompute the best-correlated pair, then rebuild."""
        for sec in changes.added_securities:
            if _sym(sec) not in self.securities:
                self.securities.append(_sym(sec))
        for sec in changes.removed_securities:
            if _sym(sec) in self.securities:
                self.securities.remove(_sym(sec))
        rets = _ql_returns(algorithm, self.securities, self.lookback)
        self.best_pair = None
        if rets.shape[0] >= 3 and rets.shape[1] >= 2:
            corr = rets.corr().to_numpy(dtype=float, copy=True)
            cols = list(rets.columns)
            np.fill_diagonal(corr, -np.inf)
            k = int(np.nanargmax(corr))
            i, j = divmod(k, len(cols))
            if np.isfinite(corr[i, j]) and corr[i, j] >= self.minimum_correlation:
                a, b = sorted((cols[i], cols[j]), key=self.securities.index)
                self.best_pair = (a, b)
        self._rebuild(algorithm)

    def has_passed_test(self, algorithm, asset1, asset2) -> bool:
        """Only the best-correlated pair passes."""
        return self.best_pair == (_sym(asset1), _sym(asset2))



class _Framework:
    """The per-algorithm framework state: models, active insights per symbol, last targets."""

    def __init__(self):
        self.alphas: List[Any] = []
        self.pcm: Any = None
        self.execution: Any = None
        self.risk: List[Any] = []
        self.active: Dict[str, Insight] = {}
        self.all: List[Insight] = []                         # every active insight (accumulative models)
        self.emitted: List[Insight] = []
        self.targets: Dict[str, Any] = {}
        self.count = 0
        self.used = False

    def models(self) -> list:
        """Every framework model: alphas, portfolio construction, execution and risk."""
        return self.alphas + [m for m in (self.pcm, self.execution) if m is not None] + self.risk

    def securities_changed(self, algo, changes) -> None:
        """Pass universe changes to every model that handles them."""
        for m in self.models():
            if hasattr(m, "on_securities_changed") or hasattr(m, "OnSecuritiesChanged"):
                _call(m, "on_securities_changed", algo, changes)

    def step(self, algo, data) -> None:
        """One session: insights from the alphas → targets (when insights change or the model's rebalance is due) →
        risk adjustments → execution."""
        if not self.used:
            return
        i = algo._ql_ctx.i
        new = list(self.emitted)
        self.emitted.clear()
        for a in self.alphas:
            new += _as_list(_call(a, "update", algo, data))
        for ins in new:
            ins._born = i
            ins.generated_time = algo.time
            ins.close_time = algo.time + timedelta(days=ins._bars)
            self.active[ins.symbol.value] = ins
        self.count += len(new)
        self.all += new
        aged = [x for x in self.all if not x.is_active(i)]
        self.all = [x for x in self.all if x.is_active(i)]
        expired = [t for t, ins in self.active.items() if not ins.is_active(i)]
        pcm = self.pcm or NullPortfolioConstructionModel()
        due = pcm._due(algo) if isinstance(pcm, PortfolioConstructionModel) else True
        if new or expired or due or (aged and getattr(pcm, "_ql_all_insights", False)):
            for t in expired:                                   # an insight whose period ended no longer counts
                self.active.pop(t, None)
            live = list(self.all) if getattr(pcm, "_ql_all_insights", False) else list(self.active.values())
            tg = _as_list(_call(pcm, "create_targets", algo, live))
            got = {_sym(t.symbol) for t in tg}
            if not isinstance(pcm, NullPortfolioConstructionModel):
                tg += [PortfolioTarget(t, 0) for t in expired if t not in got and algo.portfolio[t].invested]
            for t in tg:
                self.targets[_sym(t.symbol)] = t
        adj = []
        for r in self.risk:
            adj += _as_list(_call(r, "manage_risk", algo, list(self.targets.values())))
        for t in adj:
            self.targets[_sym(t.symbol)] = t
        if self.targets:
            _call(self.execution or ImmediateExecutionModel(), "execute", algo, list(self.targets.values()))
            # targets reached (or already flat) are done; unfilled ones stay for the next session
            self.targets = {s: t for s, t in self.targets.items()
                            if abs(t.quantity - algo.portfolio[s].quantity - algo._ql_open_quantity_all(s)) >= 1}


# ── consolidators: daily bars → weekly, monthly, quarterly or n-session bars ──
class Calendar(_Enum):
    """Consolidation calendars: weekly, monthly, quarterly, yearly."""
    WEEKLY, MONTHLY, QUARTERLY, YEARLY = "W", "M", "Q", "Y"
    Weekly, Monthly, Quarterly, Yearly = WEEKLY, MONTHLY, QUARTERLY, YEARLY


class _Event:
    """`consolidator.data_consolidated += handler` (handler(sender, bar)), as in LEAN."""

    def __init__(self):
        self.handlers: List[Callable] = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def __isub__(self, fn):
        if fn in self.handlers:
            self.handlers.remove(fn)
        return self

    def fire(self, sender, bar) -> None:
        """Call every handler with the consolidated bar."""
        for h in list(self.handlers):
            h(sender, bar)


class TradeBarConsolidator:
    """Builds bars from daily bars: a Calendar period (WEEKLY / MONTHLY / QUARTERLY / YEARLY), a whole number of
    sessions,
    or a timedelta of whole days (7 → weekly, 30/31 → monthly, else that many sessions). A bar is emitted on the last
    session of its period. Intraday periods need intraday data, which the platform does not have."""

    def __init__(self, period):
        if isinstance(period, timedelta):
            d = period.total_seconds() / 86400
            if d < 1:
                raise NotImplementedError("consolidating into intraday bars needs intraday data — only daily bars are "
                                          "available. Use a period of one or more days, or Calendar.WEEKLY / MONTHLY.")
            d = int(round(d))
            period = Calendar.WEEKLY if d == 7 else Calendar.MONTHLY if d in (28, 29, 30, 31) else d
        elif callable(period) and not isinstance(period, str):
            period = Calendar.WEEKLY
        elif isinstance(period, str) and period in (Resolution.MINUTE, Resolution.HOUR, Resolution.SECOND, Resolution.TICK):
            raise NotImplementedError(f"consolidating {period} bars needs intraday data — only daily bars are available.")
        elif period == Resolution.DAILY:
            period = 1
        self.period = period
        self.data_consolidated = _Event()
        self.DataConsolidated = self.data_consolidated
        self.consolidated = None
        self._bars: List[TradeBar] = []

    def _close(self) -> None:
        b = self._bars
        bar = TradeBar(b[0].symbol, b[0].time, b[0].open, max(x.high for x in b), min(x.low for x in b), b[-1].close,
                       sum(x.volume for x in b))
        bar.end_time = b[-1].time
        bar.period = b[-1].time - b[0].time + timedelta(days=1)
        self._bars = []
        self.consolidated = bar
        self.data_consolidated.fire(self, bar)

    def update(self, bar: TradeBar, next_time=None) -> None:
        """Add a daily bar; emit the consolidated bar when its period (sessions or calendar) completes."""
        self._bars.append(bar)
        if isinstance(self.period, int):
            if len(self._bars) >= self.period:
                self._close()
            return
        ends = next_time is None or pd.Timestamp(next_time).to_period(self.period) != pd.Timestamp(bar.time).to_period(self.period)
        if ends:
            self._close()

    Update = update


TradeBarConsolidatorBase = TradeBarConsolidator


class _SubscriptionManager:
    def __init__(self, algo):
        self._a = algo

    def add_consolidator(self, symbol, consolidator) -> None:
        """Feed a symbol's daily bars into a consolidator."""
        self._a._ql_consolidators.append((_sym(symbol), consolidator))

    def remove_consolidator(self, symbol, consolidator) -> None:
        """Stop feeding a consolidator."""
        self._a._ql_consolidators = [(s, c) for s, c in self._a._ql_consolidators if c is not consolidator]

    AddConsolidator, RemoveConsolidator = add_consolidator, remove_consolidator


# ── object store: state kept between backtests (per algorithm class) ─────────
class ObjectStore:
    """save / read text, save_bytes / read_bytes, save_json / read_json, contains_key, delete, keys. Kept between runs
    of the same algorithm class on the server (10 MB); a browser run keeps it for that run only."""

    LIMIT = 10_000_000

    def __init__(self, seed: Optional[Dict[str, str]] = None):
        self._d: Dict[str, str] = dict(seed or {})

    def _size(self) -> int:
        return sum(len(k) + len(v) for k, v in self._d.items())

    def save(self, key: str, value) -> bool:
        """Store a string under `key` (kept between runs of the same algorithm)."""
        v = value if isinstance(value, str) else str(value)
        old = self._d.get(str(key))
        self._d[str(key)] = v
        if self._size() > self.LIMIT:
            if old is None:
                self._d.pop(str(key))
            else:
                self._d[str(key)] = old
            raise ValueError("object store limit (10 MB) reached")
        return True

    def read(self, key: str) -> str:
        """The string under `key`."""
        if str(key) not in self._d:
            raise KeyError(f"object store has no key '{key}'")
        return self._d[str(key)]

    def save_bytes(self, key: str, data) -> bool:
        """Store bytes under `key`."""
        import base64
        return self.save(key, "b64:" + base64.b64encode(bytes(data)).decode())

    def read_bytes(self, key: str) -> bytes:
        """The bytes under `key`."""
        import base64
        v = self.read(key)
        return base64.b64decode(v[4:]) if v.startswith("b64:") else v.encode()

    def save_json(self, key: str, obj) -> bool:
        """Store a JSON-serialisable object under `key`."""
        import json as _json
        return self.save(key, _json.dumps(obj, default=str))

    def read_json(self, key: str):
        """The object under `key`."""
        import json as _json
        return _json.loads(self.read(key))

    def contains_key(self, key: str) -> bool:
        """Whether `key` is stored."""
        return str(key) in self._d

    def delete(self, key: str) -> bool:
        """Remove `key`."""
        return self._d.pop(str(key), None) is not None

    @property
    def keys(self) -> List[str]:
        """All stored keys."""
        return list(self._d)

    def get_file_path(self, key: str):
        """Not available: strategy code has no file access.

        Raises:
            NotImplementedError: always.
        """
        raise NotImplementedError("object_store.get_file_path: strategy code has no file access — use save / read.")

    Save, Read, SaveBytes, ReadBytes, ContainsKey, Delete, GetFilePath = (
        save, read, save_bytes, read_bytes, contains_key, delete, get_file_path)
    SaveJson, ReadJson = save_json, read_json


OBJECT_STORE_SEED: Dict[str, Dict[str, str]] = {}           # class name → stored keys (set by the runner)


# ── the algorithm base class ─────────────────────────────────────────────────
class QCAlgorithm:
    """Subclass this; define initialize() and on_data(slice) (and optionally on_securities_changed, on_order_event,
    on_end_of_day, on_warmup_finished, on_end_of_algorithm). See the module docstring for the semantics."""

    def __init__(self):
        self._ql_ctx = None
        self._ql_capital = 100_000.0
        self.portfolio = Portfolio(self)
        self.securities: Dict[str, Security] = _SymbolDict()
        self.transactions = Transactions(self)
        self.schedule = Schedule(self)
        self.date_rules, self.time_rules = DateRules(self), TimeRules(self)
        self.universe = _UniverseHelper(self)
        self.universe_settings = _UniverseSettings()
        self.settings = _Settings()
        self.time = None
        self.start_date = self.end_date = None
        self.is_warming_up = False
        self.live_mode = False
        self._ql_tickets: Dict[int, OrderTicket] = {}
        self._ql_indicators: Dict[str, List[Indicator]] = {}
        self._ql_selectors: List[Callable] = []
        self._ql_warm = 0
        self._ql_approx: set = set()
        self._ql_params: Dict[str, Any] = {}
        self._ql_log: List[str] = []
        # account model (LEAN-style pre-trade checks): margin (Reg-T 2× buying power) or cash (settled cash, no shorts)
        self._ql_account = AccountType.MARGIN
        self._ql_unsettled: List[tuple] = []                  # (settlement session position, proceeds)
        self._ql_lots: Dict[str, List[List[Any]]] = {}       # symbol → FIFO lots [shares (signed), price, date]
        self._ql_realized = {"short_term": 0.0, "long_term": 0.0}
        self._ql_rejected: List[Dict[str, Any]] = []
        self.benchmark = None
        self._ql_framework = _Framework()
        self._ql_custom: Dict[str, Security] = {}
        self._ql_consolidators: List[tuple] = []
        self.subscription_manager = _SubscriptionManager(self)
        self.object_store = ObjectStore(OBJECT_STORE_SEED.get(type(self).__name__))
        self.SubscriptionManager, self.ObjectStore = self.subscription_manager, self.object_store
        # PascalCase aliases (the older LEAN Python API)
        self.Portfolio, self.Securities, self.Transactions, self.Schedule = self.portfolio, self.securities, self.transactions, self.schedule
        self.DateRules, self.TimeRules, self.UniverseSettings, self.Settings = self.date_rules, self.time_rules, self.universe_settings, self.settings

    # lifecycle (overridden by the user)
    def initialize(self) -> None:
        """Set up the algorithm: dates, cash, securities, indicators and schedules (override)."""
        pass

    def on_data(self, data: Slice) -> None:
        """Called after each session's close with that day's slice (override)."""
        pass

    def on_securities_changed(self, changes: SecurityChanges) -> None:
        """Called when the universe adds or removes securities (override)."""
        pass

    def on_order_event(self, order_event: OrderEvent) -> None:
        """Called on each fill or order status change (override)."""
        pass

    def on_end_of_day(self, symbol=None) -> None:
        """Called at the end of each session (override)."""
        pass

    def on_warmup_finished(self) -> None:
        """Called once warm-up ends (override)."""
        pass

    def on_end_of_algorithm(self) -> None:
        """Called after the last session (override)."""
        pass

    @property
    def Time(self):
        """PascalCase alias of `time`."""
        return self.time

    @property
    def IsWarmingUp(self):
        """PascalCase alias of `is_warming_up`."""
        return self.is_warming_up

    # set-up (the static importer reads the literal arguments of these; at run time they only record)
    def set_start_date(self, *a, **k) -> None:
        """First backtest date (year, month, day or a date)."""
        pass

    def set_end_date(self, *a, **k) -> None:
        """Last backtest date."""
        pass

    def set_cash(self, *a, **k) -> None:
        """Starting cash."""
        pass

    def set_benchmark(self, symbol) -> None:
        """Benchmark symbol for the statistics."""
        self.benchmark = _sym(symbol)

    def set_time_zone(self, *a, **k) -> None:
        """Accepted for compatibility; daily bars are exchange-dated."""
        pass

    def set_brokerage_model(self, *a, **k) -> None:
        """Accepted for compatibility; the Code Lab's cost model applies (reported)."""
        if AccountType.CASH in a or k.get("account_type") == AccountType.CASH or k.get("accountType") == AccountType.CASH:
            self._ql_account = AccountType.CASH

    def set_security_initializer(self, *a, **k) -> None:
        """Ignored; the Code Lab's cost and fill models apply (reported)."""
        self._ql_approx.add("set_security_initializer: ignored (the Code Lab's cost and fill models apply)")

    def set_warm_up(self, period, resolution=None) -> None:
        """Warm up for `n` sessions (or a timedelta) before the start: indicators are primed and on_data runs with
        is_warming_up = True; orders are refused.
        """
        n = period.days if isinstance(period, timedelta) else int(period)
        self._ql_warm = max(self._ql_warm, n)

    def add_equity(self, ticker: str, resolution: str = Resolution.DAILY, *a, **k) -> Security:
        """Subscribe to a US equity or ETF; returns its Security."""
        t = _sym(ticker)
        if resolution in (Resolution.MINUTE, Resolution.SECOND, Resolution.TICK):
            self._ql_approx.add(f"add_equity('{t}', {resolution}): runs on hourly bars")
        return self._ql_add(t, resolution)

    def add_forex(self, ticker: str, resolution: str = Resolution.DAILY, *a, **k) -> Security:
        """Subscribe to an FX pair (Yahoo daily rates)."""
        return self._ql_add(_sym(ticker), resolution)

    def add_crypto(self, ticker: str, resolution: str = Resolution.DAILY, *a, **k) -> Security:
        """Subscribe to a crypto pair (daily bars)."""
        t, approx = crypto_yahoo(_sym(ticker))
        if approx:
            self._ql_approx.add(approx)
        return self._ql_add(t, resolution)

    def add_option(self, *a, **k):
        """Not available: no free historical option chains.

        Raises:
            NotImplementedError: always.
        """
        raise NotImplementedError("add_option: no free historical option chains. Use the Options research tab "
                                  "(model-based, labelled) or OPTIONS = [...] synthetic options in a strategy.")

    def add_future(self, ticker, resolution: str = Resolution.DAILY, *a, **k) -> Security:
        """Subscribe to a continuous front-month future ('ES', Futures.Indices.SP_500_E_MINI …): free Yahoo data,
        collateralised (futures return + cash rate), roll jumps corrected where a spot reference exists
        (api/quant/futures.py). `security.mapped` is the tradable continuous contract; trade it with set_holdings."""
        fut_mod = _fut()
        t = fut_mod.yahoo(ticker)
        self._ql_approx.add(f"add_future('{ticker}'): continuous front month ({t}); "
                            + fut_mod.CONTRACTS[t[:-2]].name + " — see the run's futures notes for roll treatment")
        sec = self._ql_add(t, resolution)
        sec.mapped = sec.Mapped = sec.symbol
        return sec

    add_index_option = add_future_option = add_option

    def add_data(self, data_type=None, ticker: Optional[str] = None, resolution=None, *a, **k) -> Security:
        """Custom data uploaded under `ticker` (Quant Lab → Custom data): delivered in on_data as slice[symbol] on the
        sessions with a fresh row, and through history(symbol). Not tradable."""
        name = str(ticker if ticker is not None else data_type).strip().lower()
        d = getattr(self._ql_ctx, "_data", None) if self._ql_ctx is not None else None
        if d is not None and name not in getattr(d, "custom", {}):
            raise ValueError(f"Custom data '{name}' is not loaded — upload it (Quant Lab → Custom data) and keep the "
                             "name a literal in add_data(…, \"name\").")
        sec = Security(name, resolution or Resolution.DAILY)
        sec._custom_type = data_type if isinstance(data_type, type) else PythonData
        self._ql_custom[name] = sec
        return sec

    def remove_security(self, symbol) -> None:
        """Unsubscribe from a security (liquidating it)."""
        t = _sym(symbol)
        sec = self.securities.get(t)
        if sec is not None:
            self.liquidate(t)
            dict.pop(self.securities, t, None)

    def add_universe(self, selector=None, *a, **k) -> None:
        """Add a universe: a selector run each session on point-in-time S&P 500 members (with fundamentals when used).
        """
        if selector == "__SP500_PIT__":
            self._ql_selectors.append(lambda funds: [f.symbol for f in funds])
        elif callable(selector):
            self._ql_selectors.append(selector)
        else:
            raise NotImplementedError("add_universe: pass a selector function (fundamentals → symbols) or "
                                      "self.universe.etf('SPY').")

    def _ql_add(self, t: str, resolution) -> Security:
        if t not in self.securities:
            dict.__setitem__(self.securities, t, Security(t, resolution))
        return self.securities[t]

    def symbol(self, ticker: str) -> Symbol:
        """The Symbol for a ticker."""
        return Symbol(ticker)

    def get_parameter(self, name: str, default=None):
        """PARAMS = {"name": [values]} at the top of the file drives walk-forward; get_parameter reads the current one.
        """
        return getattr(self, "_ql_params", {}).get(name, default)

    # data
    def history(self, *args, **kw) -> pd.DataFrame:
        """Daily bars up to the current session (never later): DataFrame indexed by (symbol, time) with open, high, low,
        close, volume. Every LEAN form: history(symbols, n), history(symbols, timedelta), history(symbols, start, end),
        history(symbols, start), a data type first (history(TradeBar, symbols, …)), and the keywords periods / start /
        end / resolution. history[TradeBar](…) returns TradeBar objects instead of a DataFrame."""
        args = list(args)
        if args and isinstance(args[0], type):                         # history(TradeBar, symbols, …)
            args.pop(0)
        symbols = args.pop(0) if args else kw.pop("symbols", kw.pop("symbol", None))
        span = [x for x in args if not (isinstance(x, str) and x in _RESOLUTIONS)]
        periods, start, end = kw.get("periods"), kw.get("start"), kw.get("end")
        if span and isinstance(span[0], (datetime, date, str)) and not _is_number(span[0]):
            start = span[0]
            end = span[1] if len(span) > 1 and not _is_number(span[1]) else end
        elif span:
            periods = span[0]
        if symbols is None:
            syms = list(self.securities.keys())
        elif isinstance(symbols, (str, Symbol, Security)):
            syms = [_sym(symbols)]
        else:
            syms = [_sym(s) for s in symbols]
        d = self._ql_ctx._data
        i = self._ql_ctx.i
        idx = d.close.index
        hi = i
        if end is not None:                                             # bars that ended by `end`; never past today
            hi = min(i, int(idx.searchsorted(_as_ts(end), side="left")) - 1)
        if start is not None:
            lo = int(idx.searchsorted(_as_ts(start), side="left"))
        elif isinstance(periods, timedelta):
            lo = int(idx.searchsorted(idx[hi] - periods, side="right")) if hi >= 0 else 0
        elif periods is None:
            lo = 0
        else:
            lo = hi + 1 - int(periods)
        lo = max(0, lo)
        frames = []
        for s in syms:
            cust = getattr(d, "custom", {}).get(s.lower())
            if cust is not None and s.lower() in self._ql_custom:
                f = cust.iloc[lo:hi + 1]
                f = f[f["_new"] > 0].drop(columns=["_new"])
                f.index.name = "time"
                frames.append(pd.concat({s.lower(): f}, names=["symbol"]))
                continue
            if s not in d.close.columns or hi < lo:
                continue
            sl = slice(lo, hi + 1)
            obs = d.observed[s].iloc[sl]
            f = pd.DataFrame({"open": d.open[s].iloc[sl], "high": d.high[s].iloc[sl], "low": d.low[s].iloc[sl],
                              "close": d.close[s].iloc[sl], "volume": d.volume[s].iloc[sl]})[obs.to_numpy()]
            f.index.name = "time"
            frames.append(pd.concat({s: f}, names=["symbol"]))
        return pd.concat(frames) if frames else pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    # indicators (created and updated automatically with each daily bar)
    def _ql_reg(self, symbol, ind: Indicator, bars: bool = False) -> Indicator:
        ind._bars = bars
        self._ql_indicators.setdefault(_sym(symbol), []).append(ind)
        return ind

    def register_indicator(self, symbol, indicator: Indicator, *a, **k) -> None:
        """Updated with each daily bar — or, given a consolidator (or a Calendar / timedelta period), with its bars."""
        bars = isinstance(indicator, (AverageTrueRange, AverageDirectionalIndex))
        src = a[0] if a else k.get("consolidator") or k.get("resolution")
        if src is not None and not (isinstance(src, str) and src == Resolution.DAILY):
            c = src if isinstance(src, TradeBarConsolidator) else TradeBarConsolidator(src)
            if not isinstance(src, TradeBarConsolidator):
                self.subscription_manager.add_consolidator(symbol, c)
            c.data_consolidated += (lambda sender, bar: indicator.update(bar) if bars else indicator.update(bar.time, bar.close))
            return
        self._ql_reg(symbol, indicator, bars)

    def v(self, symbol, period: int, resolution=None):
        """Register rolling population variance on the daily data stream."""
        return self._ql_reg(symbol, Variance(period))

    def wwma(self, symbol, period: int, resolution=None):
        """Register Wilder smoothing on the daily data stream."""
        return self._ql_reg(symbol, WildersMovingAverage(period))

    def sma(self, symbol, period: int, *a, **k) -> SimpleMovingAverage:
        """Create a SimpleMovingAverage for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, SimpleMovingAverage(period))

    def ema(self, symbol, period: int, *a, **k) -> ExponentialMovingAverage:
        """Create a exponential moving average for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, ExponentialMovingAverage(period))

    def rsi(self, symbol, period: int, moving_average_type=MovingAverageType.WILDERS, *a, **k) -> RelativeStrengthIndex:
        """Create a RelativeStrengthIndex for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, RelativeStrengthIndex(period, moving_average_type))

    def atr(self, symbol, period: int, moving_average_type=MovingAverageType.WILDERS, *a, **k) -> AverageTrueRange:
        """Create a AverageTrueRange for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, AverageTrueRange(period, moving_average_type), True)

    def bb(self, symbol, period: int, k: float, moving_average_type=MovingAverageType.SIMPLE, *a, **kw) -> BollingerBands:
        """Create a BollingerBands for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, BollingerBands(period, k, moving_average_type))

    def macd(self, symbol, fast: int, slow: int, signal: int, moving_average_type=MovingAverageType.EXPONENTIAL, *a, **k):
        """Create a MACD for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, MovingAverageConvergenceDivergence(fast, slow, signal, moving_average_type))

    def roc(self, symbol, period: int, *a, **k) -> RateOfChange:
        """Create a RateOfChange for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, RateOfChange(period))

    def rocp(self, symbol, period: int, *a, **k) -> RateOfChangePercent:
        """Create a RateOfChangePercent for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, RateOfChangePercent(period))

    momp = rocp

    def mom(self, symbol, period: int, *a, **k) -> Momentum:
        """Create a Momentum for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, Momentum(period))

    def max(self, symbol, period: int, *a, **k) -> Maximum:
        """Create a Maximum for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, Maximum(period))

    def min(self, symbol, period: int, *a, **k) -> Minimum:
        """Create a Minimum for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, Minimum(period))

    def std(self, symbol, period: int, *a, **k) -> StandardDeviation:
        """Create a rolling standard deviation for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, StandardDeviation(period))

    def adx(self, symbol, period: int, *a, **k) -> AverageDirectionalIndex:
        """Create a AverageDirectionalIndex for `symbol`, updated automatically with each daily bar."""
        return self._ql_reg(symbol, AverageDirectionalIndex(period), True)

    def warm_up_indicator(self, symbol, indicator: Indicator, *a, **k) -> None:
        """Prime an indicator from the history before the current time."""
        h = self.history(symbol, indicator.warm_up_period + 1)
        if len(h):
            for t, r in h.loc[_sym(symbol)].iterrows():
                bar = TradeBar(Symbol(_sym(symbol)), t, r.open, r.high, r.low, r.close, r.volume)
                indicator.update(bar if isinstance(indicator, (AverageTrueRange, AverageDirectionalIndex)) else t,
                                 None if isinstance(indicator, (AverageTrueRange, AverageDirectionalIndex)) else r.close)

    def consolidate(self, symbol, period, handler=None, *a, **k) -> TradeBarConsolidator:
        """Weekly / monthly / n-session bars built from daily bars: handler(bar) on the last session of each period."""
        if handler is None and a and callable(a[0]):
            handler = a[0]
        if not callable(handler):
            raise ValueError("consolidate(symbol, period, handler): the handler must be a method or function.")
        c = TradeBarConsolidator(period)
        c.data_consolidated += (lambda sender, bar: handler(bar))
        self.subscription_manager.add_consolidator(symbol, c)
        return c

    # ── Algorithm Framework ──
    def set_alpha(self, model) -> None:
        """Use this alpha model (framework)."""
        self._ql_framework.alphas = [model]
        self._ql_framework.used = True

    def add_alpha(self, model) -> None:
        """Add an alpha model (framework)."""
        self._ql_framework.alphas.append(model)
        self._ql_framework.used = True

    def set_portfolio_construction(self, model) -> None:
        """Use this portfolio construction model."""
        self._ql_framework.pcm = model
        self._ql_framework.used = True

    def set_execution(self, model) -> None:
        """Use this execution model."""
        self._ql_framework.execution = model
        self._ql_framework.used = True

    def set_risk_management(self, model) -> None:
        """Use this risk model."""
        self._ql_framework.risk = [model]
        self._ql_framework.used = True

    def add_risk_management(self, model) -> None:
        """Add a risk model."""
        self._ql_framework.risk.append(model)
        self._ql_framework.used = True

    def set_universe_selection(self, model) -> None:
        """Use this universe selection model."""
        if isinstance(model, ManualUniverseSelectionModel):
            for t in model.symbols:
                self._ql_add(t, self.universe_settings.resolution)
        elif isinstance(model, FundamentalUniverseSelectionModel):
            self.add_universe(lambda funds: _call(model, "select", self, funds))
        else:
            raise NotImplementedError("set_universe_selection: ManualUniverseSelectionModel([...]) or "
                                      "FundamentalUniverseSelectionModel(selector) are supported.")

    add_universe_selection = set_universe_selection

    def emit_insights(self, *insights) -> List[Insight]:
        """Emit insights manually into the framework."""
        ins = Insight.group(*insights)
        self._ql_framework.emitted += ins
        self._ql_framework.used = True
        return ins

    @property
    def insights(self) -> List[Insight]:
        """The active insights."""
        return list(self._ql_framework.active.values())

    Insights = insights

    # orders
    def _ql_order(self, symbol, quantity: float, kind: str, tag: str = "", **prices) -> OrderTicket:
        t = _sym(symbol)
        q = float(int(quantity)) if abs(quantity - int(quantity)) < 1e-9 else float(quantity)
        if self.is_warming_up:
            self._ql_log.append(f"{self.time}: order for {t} ignored during warm-up")
            return OrderTicket(self, 0, Symbol(t), q, kind, tag)
        if t not in self._ql_ctx._data.close.columns:
            if t.lower() in self._ql_custom:
                raise ValueError(f"Order for {t}: custom data is not tradable.")
            raise ValueError(f"Order for {t}: not in the universe (add_equity it, or select it in add_universe).")
        if not q:
            return OrderTicket(self, 0, Symbol(t), 0.0, kind, tag)
        k = self._ql_k(t)                                     # futures: q is in contracts
        q_engine = q * k if k else q
        reason = self._ql_pretrade(t, q_engine, prices.get("limit") or prices.get("price"))
        if reason:
            tk = OrderTicket(self, 0, Symbol(t), q, kind, tag, **prices)
            tk.status = OrderStatus.INVALID
            self._ql_rejected.append({"time": str(self.time)[:10], "symbol": t, "quantity": q, "type": kind, "reason": reason})
            self._ql_emit(OrderEvent(0, tk.symbol, self.time, OrderStatus.INVALID, message=reason))
            return tk
        engine_kind = {OrderType.MARKET: "market", OrderType.MARKET_ON_OPEN: "market", OrderType.MARKET_ON_CLOSE: "moc",
                       OrderType.LIMIT: "limit", OrderType.STOP_MARKET: "stop", OrderType.STOP_LIMIT: "stop_limit",
                       OrderType.TRAILING_STOP: "trailing"}[kind]
        oid = self._ql_ctx.order_shares(t, q_engine, engine_kind, price=prices.get("price"), limit=prices.get("limit"),
                                     trail=prices.get("trail"))
        tk = OrderTicket(self, oid, Symbol(t), q, kind, tag, **prices)
        self._ql_tickets[oid] = tk
        self._ql_emit(OrderEvent(oid, tk.symbol, self.time, OrderStatus.SUBMITTED, message=tag))
        return tk

    def _ql_k(self, t: str, i: Optional[int] = None) -> Optional[float]:
        """Futures: engine units per contract at bar i — contract value (multiplier × front-month price) over the
        collateralised instrument's level. None for anything else (quantities are then shares)."""
        d = getattr(getattr(self, "_ql_ctx", None), "_data", None)
        cv = getattr(d, "contract_value", None) if d is not None else None
        if cv is None or t not in cv.columns:
            return None
        i = self._ql_ctx.i if i is None else i
        v, lvl = float(cv[t].iloc[i]), float(d.close[t].iloc[i])
        return v / lvl if np.isfinite(v) and np.isfinite(lvl) and lvl > 0 and v > 0 else None

    # ── account model ──
    def _ql_price(self, t: str, hint=None) -> float:
        if hint:
            return float(hint)
        sec = self.securities.get(t)
        px = sec.price if sec is not None and np.isfinite(sec.price) else float(self._ql_ctx.close.get(t, np.nan))
        return px

    def _ql_open_quantity_all(self, t: Optional[str] = None) -> float:
        return sum(tk.quantity - tk.quantity_filled for tk in self.transactions.get_open_orders(t))

    def _ql_reserved(self, buys_only: bool) -> float:
        tot = 0.0
        for tk in self.transactions.get_open_orders():
            rem = tk.quantity - tk.quantity_filled
            if buys_only and rem <= 0:
                continue
            tot += abs(rem) * (self._ql_price(_sym(tk.symbol), tk.prices.get("limit") or tk.prices.get("price")) or 0.0)
        return tot

    def settled_cash(self) -> float:
        """Cash minus sale proceeds not yet settled (T+2 before 2024-05-28, T+1 after; cash accounts trade on this)."""
        i = self._ql_ctx.i
        return self.portfolio.cash - sum(a for due, a in self._ql_unsettled if due > i)

    def _ql_adv(self, t: str) -> float:
        d, i = self._ql_ctx._data, self._ql_ctx.i
        sl = slice(max(0, i - 62), i + 1)
        v = (d.close[t].iloc[sl] * d.volume[t].iloc[sl]).where(d.observed[t].iloc[sl])
        return float(v.mean()) if v.notna().any() else 0.0

    def _ql_pretrade(self, t: str, q: float, price_hint=None) -> Optional[str]:
        """LEAN-style pre-trade validation; a reason string rejects the order (status INVALID)."""
        px = self._ql_price(t, price_hint)
        if not np.isfinite(px) or px <= 0:
            return "No price for this security yet"
        cur = self.portfolio[t].quantity + self._ql_open_quantity_all(t)
        new = cur + q
        grows = abs(new) > abs(cur) + 1e-9 or (cur != 0 and np.sign(new) != np.sign(cur) and new != 0)
        if self._ql_account == AccountType.CASH:
            if new < -1e-9:
                return "Cash accounts cannot sell short"
            if q > 0:
                need = q * px
                avail = self.settled_cash() - self._ql_reserved(buys_only=True)
                if need > avail + 1e-6:
                    return (f"Insufficient settled cash: the order needs ${need:,.0f}, settled cash available is ${avail:,.0f} "
                            "(sale proceeds settle T+1; T+2 before 28 May 2024)")
            return None
        if grows:
            # gross exposure once every open order and this one have filled: Σ |shares held + pending| × price
            names = {k for k, h in self.portfolio.items() if h.invested} | {_sym(tk.symbol) for tk in self.transactions.get_open_orders()} | {t}
            gross = 0.0
            for k in names:
                qk = self.portfolio[k].quantity + self._ql_open_quantity_all(k) + (q if k == t else 0.0)
                pk = px if k == t else self._ql_price(k)
                gross += abs(qk) * (pk if np.isfinite(pk) else 0.0)
            limit = 2.0 * self.portfolio.total_portfolio_value               # Reg-T initial margin: 50%
            if gross > limit + 1e-6:
                return (f"Insufficient buying power: gross exposure would be ${gross:,.0f} against ${limit:,.0f} "
                        "(2× portfolio value, Reg-T initial margin)")
            if new < -1e-9 and (cur >= 0 or new < cur):
                if px < 5.0 or self._ql_adv(t) < 5e6:
                    return ("No shares located to borrow (policy assumption: no shorting below $5 a share or under "
                            "$5m average daily traded value)")
        return None

    def tax_lots(self, symbol) -> List[Dict[str, Any]]:
        """Open lots (FIFO) for a symbol: shares (negative = short), price, date opened."""
        return [{"shares": s_, "price": p_, "date": d_} for s_, p_, d_ in self._ql_lots.get(_sym(symbol), [])]

    def _ql_book_lots(self, t: str, shares: float, px: float, when: str, i: int) -> None:
        lots = self._ql_lots.setdefault(t, [])
        rem = shares
        while abs(rem) > 1e-9 and lots and np.sign(lots[0][0]) != np.sign(rem):
            lot = lots[0]
            closed = min(abs(rem), abs(lot[0])) * np.sign(lot[0])           # signed, as the lot
            pnl = closed * (px - lot[1])
            held = (pd.Timestamp(when) - pd.Timestamp(lot[2])).days
            # US rules: more than a year held → long-term; short sales are short-term
            self._ql_realized["long_term" if (closed > 0 and held > 365) else "short_term"] += pnl
            lot[0] -= closed
            rem += closed
            if abs(lot[0]) < 1e-9:
                lots.pop(0)
        if abs(rem) > 1e-9:
            lots.append([rem, px, when])
        if shares < 0:                                                    # sale proceeds settle later
            lag = 1 if pd.Timestamp(when) >= pd.Timestamp("2024-05-28") else 2
            self._ql_unsettled.append((i + lag, -shares * px))

    def _ql_report(self, final: bool = False) -> Dict[str, Any]:
        reasons: Dict[str, int] = {}
        for r in self._ql_rejected:
            key = r["reason"].split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
        return {"api_version": API_VERSION, "account_type": self._ql_account,
                "orders": len(self._ql_tickets), "rejected": len(self._ql_rejected), "rejected_by_reason": reasons,
                "rejected_last": self._ql_rejected[-20:],
                "realized_pnl": {k: round(v, 2) for k, v in self._ql_realized.items()},
                "open_lots": sum(len(v) for v in self._ql_lots.values()), "approximations": sorted(self._ql_approx),
                "log_tail": self._ql_log[-30:],
                **({"framework": {"insights": self._ql_framework.count, "active_insights": len(self._ql_framework.active),
                                  "models": [type(m).__name__ for m in self._ql_framework.models()]}}
                   if self._ql_framework.used else {}),
                **({"object_store": {"class": type(self).__name__, "data": dict(self.object_store._d)}}
                   if self.object_store._d else {})}

    def market_order(self, symbol, quantity: float, asynchronous: bool = False, tag: str = "", *a, **k) -> OrderTicket:
        """A market order for `quantity` shares; fills at the next session's open."""
        return self._ql_order(symbol, quantity, OrderType.MARKET, tag)

    def market_on_open_order(self, symbol, quantity: float, tag: str = "", *a, **k) -> OrderTicket:
        """A market-on-open order; fills at the next session's open."""
        return self._ql_order(symbol, quantity, OrderType.MARKET_ON_OPEN, tag)

    def market_on_close_order(self, symbol, quantity: float, tag: str = "", *a, **k) -> OrderTicket:
        """A market-on-close order; fills at the next session's close."""
        return self._ql_order(symbol, quantity, OrderType.MARKET_ON_CLOSE, tag)

    def limit_order(self, symbol, quantity: float, limit_price: float, tag: str = "", *a, **k) -> OrderTicket:
        """A limit order, checked against each later session's range (gap-through fills at the open)."""
        return self._ql_order(symbol, quantity, OrderType.LIMIT, tag, price=limit_price)

    def stop_market_order(self, symbol, quantity: float, stop_price: float, tag: str = "", *a, **k) -> OrderTicket:
        """A stop-market order, triggered by a later session's range."""
        return self._ql_order(symbol, quantity, OrderType.STOP_MARKET, tag, price=stop_price)

    def stop_limit_order(self, symbol, quantity: float, stop_price: float, limit_price: float, tag: str = "", *a, **k):
        """A stop-limit order: becomes a limit once the stop triggers."""
        return self._ql_order(symbol, quantity, OrderType.STOP_LIMIT, tag, price=stop_price, limit=limit_price)

    def trailing_stop_order(self, symbol, quantity: float, trailing_amount: float, trailing_as_percentage: bool = True,
                            tag: str = "", *a, **k) -> OrderTicket:
        """A trailing stop by amount or percentage, updated each session."""
        if not trailing_as_percentage:
            px = self.securities[_sym(symbol)].price
            trailing_amount = trailing_amount / px if px else trailing_amount
        return self._ql_order(symbol, quantity, OrderType.TRAILING_STOP, tag, trail=trailing_amount)

    def calculate_order_quantity(self, symbol, target: float) -> float:
        """Shares to trade to bring `symbol` to `target` of portfolio value (0 without a price)."""
        t = _sym(symbol)
        sec = self.securities.get(t)
        px = sec.price if sec is not None else float(self._ql_ctx.close.get(t, np.nan))
        k = self._ql_k(t)
        if k and px and np.isfinite(px):
            px = px * k                                          # futures: size in contracts (one contract's value)
        if not px or not np.isfinite(px):
            return 0.0
        tpv = self.portfolio.total_portfolio_value * (1 - self.settings.free_portfolio_value_percentage)
        want = math.floor(abs(target) * tpv / px) * (1 if target >= 0 else -1)
        held = self.portfolio[t].quantity
        if k:
            held = float(round(held))                   # futures: whole contracts (the held count drifts slightly, §116)
        return float(want - held - self._ql_open_quantity(t))

    def _ql_open_quantity(self, t: str) -> float:
        return sum(tk.quantity - tk.quantity_filled for tk in self.transactions.get_open_orders(t)
                   if tk.order_type in (OrderType.MARKET, OrderType.MARKET_ON_OPEN))

    def set_holdings(self, symbol, percentage: float = None, liquidate_existing_holdings: bool = False, tag: str = "",
                     *a, **k) -> List[OrderTicket]:
        """Target a fraction of portfolio value (LEAN: quantity from the current price, less the free-cash buffer);
        a list of PortfolioTarget sets several at once."""
        if isinstance(symbol, (list, tuple)):
            targets = {_sym(p.symbol): p.quantity for p in symbol}
        else:
            targets = {_sym(symbol): float(percentage)}
        out = []
        if liquidate_existing_holdings:
            for t, h in list(self.portfolio.items()):
                if h.invested and t not in targets:
                    out += self.liquidate(t)
        for t, w in targets.items():
            q = self.calculate_order_quantity(t, w)
            if q:
                out.append(self.market_order(t, q, tag=tag))
        return out

    def liquidate(self, symbol=None, tag: str = "Liquidated", *a, **k) -> List[OrderTicket]:
        """Close all positions, or one symbol's, with market orders."""
        names = [_sym(symbol)] if symbol is not None else [t for t, h in self.portfolio.items() if h.invested]
        out = []
        for t in names:
            self.transactions.cancel_open_orders(t)
            q = self.portfolio[t].quantity
            if abs(q) > 1e-9:
                out.append(self.market_order(t, -q, tag=tag))
        return out

    # output
    def debug(self, msg) -> None:
        """Write a line to the run's log."""
        self._ql_log.append(f"{self.time}: {msg}")
        print(f"{self.time.date() if self.time is not None else ''} {msg}")

    log = error = debug

    def plot(self, chart: str, series: str, value: float) -> None:
        """Add a point to a custom chart series (skipped during warm-up)."""
        if self._ql_ctx is not None and not self.is_warming_up:
            self._ql_ctx.plot(chart, series, float(value))

    def quit(self, message: str = "") -> None:
        """Stop the backtest now, with a message."""
        raise _Quit(message)

    def _ql_emit(self, ev: OrderEvent) -> None:
        self.on_order_event(ev)

    # PascalCase API
    Initialize, OnData = initialize, on_data
    SetStartDate, SetEndDate, SetCash, SetBenchmark, SetWarmUp, SetBrokerageModel, SetTimeZone = (
        set_start_date, set_end_date, set_cash, set_benchmark, set_warm_up, set_brokerage_model, set_time_zone)
    AddEquity, AddForex, AddCrypto, AddOption, AddFuture, AddUniverse, RemoveSecurity, AddData = (
        add_equity, add_forex, add_crypto, add_option, add_future, add_universe, remove_security, add_data)
    History, RegisterIndicator, WarmUpIndicator, Consolidate = history, register_indicator, warm_up_indicator, consolidate
    SMA, EMA, RSI, ATR, BB, MACD, ROC, ROCP, MOMP, MOM, MAX, MIN, STD, ADX = (
        sma, ema, rsi, atr, bb, macd, roc, rocp, momp, mom, max, min, std, adx)
    MarketOrder, MarketOnOpenOrder, MarketOnCloseOrder, LimitOrder, StopMarketOrder, StopLimitOrder, TrailingStopOrder = (
        market_order, market_on_open_order, market_on_close_order, limit_order, stop_market_order, stop_limit_order,
        trailing_stop_order)
    SetHoldings, Liquidate, CalculateOrderQuantity, Debug, Log, Error, Plot, Quit, Symbol, GetParameter = (
        set_holdings, liquidate, calculate_order_quantity, debug, debug, debug, plot, quit, symbol, get_parameter)
    SettledCash, TaxLots = settled_cash, tax_lots
    SetAlpha, AddAlpha, SetPortfolioConstruction, SetExecution, SetRiskManagement, AddRiskManagement = (
        set_alpha, add_alpha, set_portfolio_construction, set_execution, set_risk_management, add_risk_management)
    SetUniverseSelection, AddUniverseSelection, EmitInsights = set_universe_selection, add_universe_selection, emit_insights


class _Quit(Exception):
    pass


# The user's class may define PascalCase handlers (OnData, OnSecuritiesChanged, …); the runtime calls whichever exists.
_HANDLERS = {"on_data": "OnData", "on_securities_changed": "OnSecuritiesChanged", "on_order_event": "OnOrderEvent",
             "on_end_of_day": "OnEndOfDay", "on_warmup_finished": "OnWarmupFinished",
             "on_end_of_algorithm": "OnEndOfAlgorithm", "initialize": "Initialize"}


def _handler(algo, name: str) -> Callable:
    cls = type(algo)
    pas = _HANDLERS[name]
    if pas in cls.__dict__ or any(pas in c.__dict__ for c in cls.__mro__[:-1] if c is not QCAlgorithm):
        return getattr(algo, pas)
    return getattr(algo, name)


# ── the runtime: an on_bar(ctx) driving the algorithm ───────────────────────
def adapter(cls, header: Dict[str, Any]) -> Callable:
    """on_bar(ctx) for the engine: builds the algorithm on the first bar (the close before the start), primes indicators
    from the history before the start bar by bar, then each session: fills → order events, universe changes,
    indicator updates, scheduled events, on_data."""
    st: Dict[str, Any] = {}

    def bar_of(d, t, i) -> Optional[TradeBar]:
        if t not in d.close.columns or not bool(d.observed[t].iloc[i]):
            return None
        return TradeBar(Symbol(t), d.close.index[i].to_pydatetime(), float(d.open[t].iloc[i]), float(d.high[t].iloc[i]),
                        float(d.low[t].iloc[i]), float(d.close[t].iloc[i]), float(d.volume[t].iloc[i]))

    def update_indicators(algo, d, i):
        for t, inds in algo._ql_indicators.items():
            b = bar_of(d, t, i)
            if b is None:
                continue
            for ind in inds:
                sel = getattr(ind, "_selector", None)
                if sel is not None:
                    ind.update(b.time, float(sel(b)))
                elif getattr(ind, "_bars", False):
                    ind.update(b)
                else:
                    ind.update(b.time, b.close)
        for b_ in getattr(algo, "_ql_betas", []):
            for t in (b_.target, b_.reference):
                bb = bar_of(d, t, i)
                if bb is not None:
                    b_.update_pair(bb.time, t, bb.close)
        idx = d.close.index
        nxt = idx[i + 1].to_pydatetime() if i + 1 < len(idx) else None    # the trading calendar, not future prices
        for t, c in list(algo._ql_consolidators):
            b = bar_of(d, t, i)
            if b is not None:
                c.update(b, nxt)

    def select(algo, d, i, ctx) -> None:
        if not algo._ql_selectors:
            return
        mem = getattr(d, "members", None)
        cols = list(d.close.columns)
        obs = d.observed.iloc[i].to_numpy()
        ok = obs & (mem.iloc[i].to_numpy() if mem is not None else np.ones(len(cols), bool))
        px, vol = d.close.iloc[i].to_numpy(), d.volume.iloc[i].to_numpy()
        fr = {n: d.fund[n].iloc[i].to_numpy() for n in getattr(d, "fund", {}) or {}}
        info = getattr(d, "instruments", {}) or {}
        funds = [Fundamental(Symbol(c), float(px[k]), float(vol[k]), {n: v[k] for n, v in fr.items()} if fr else None,
                             (info.get(c) or {}).get("sector"))
                 for k, c in enumerate(cols) if ok[k] and c not in st["static"]]
        chosen = set()
        for f in algo._ql_selectors:
            chosen |= {_sym(s) for s in (f(funds) or [])}
        cur = st["dynamic"]
        added = sorted(chosen - cur)
        removed = sorted(cur - chosen)
        st["dynamic"] = chosen
        if added or removed:
            add_s = [algo._ql_add(t, algo.universe_settings.resolution) for t in added]
            rem_s = [algo.securities.get(t) or Security(t, Resolution.DAILY) for t in removed]
            for t in removed:
                dict.pop(algo.securities, t, None)
            ch = SecurityChanges(add_s, rem_s)
            _handler(algo, "on_securities_changed")(ch)
            algo._ql_framework.securities_changed(algo, ch)

    def sync(algo, ctx, i):
        d = ctx._data
        algo.time = d.close.index[i].to_pydatetime()
        units = ctx.units
        cap = algo._ql_capital
        for t in set(list(algo.securities.keys()) + [k for k, h in algo.portfolio.items() if h.invested]):
            if t in d.close.columns:
                px = float(d.close[t].iloc[i])
                sec = algo.securities.get(t)
                if sec is not None:
                    b = bar_of(d, t, i)
                    sec.price = sec.close = px
                    if b is not None:
                        sec.open, sec.high, sec.low, sec.volume, sec.has_data = b.open, b.high, b.low, b.volume, True
                h = algo.portfolio[t]
                k = algo._ql_k(t, i)
                if k:                                            # futures: contracts, valued at one contract's value
                    h.price = px * k
                    h.quantity = round(float(units.get(t, 0.0)) * cap / k, 6)
                else:
                    h.price = px
                    h.quantity = round(float(units.get(t, 0.0)) * cap, 6)        # shares (engine units × capital)

    def process_fills(algo, ctx):
        for ex in ctx.executions:
            ids = ex.get("ids") or []
            t = ex["ticker"]
            k = algo._ql_k(t, ctx.i)
            shares = ex["shares"] / k if k else ex["shares"]     # futures: contracts at one contract's value
            qty_left = round(shares, 6)
            px = ex["price"] * (k if k else 1.0)
            h = algo.portfolio[t]
            prev_q = h.quantity - shares
            if abs(h.quantity) > 1e-9 and (prev_q == 0 or np.sign(prev_q) == np.sign(shares)):
                h.average_price = ((h.average_price * abs(prev_q)) + px * abs(shares)) / abs(h.quantity)
            elif abs(h.quantity) <= 1e-9:
                h.average_price = 0.0
            algo._ql_book_lots(t, round(shares, 6), px, ex["date"], ctx.i)
            for oid in ids:
                tk = algo._ql_tickets.get(oid)
                if tk is None or abs(qty_left) < 1e-9:
                    continue
                want = tk.quantity - tk.quantity_filled
                q = want if abs(qty_left) >= abs(want) - 1e-6 else qty_left
                status = tk._fill(q, px, ex["date"])
                qty_left -= q
                algo._ql_emit(OrderEvent(tk.order_id, tk.symbol, algo.time, status, px, q))   # the ticket's id (stable across updates)

    def on_bar(ctx, **params):
        d = ctx._data
        i = ctx.i
        if st.get("ctx") is not ctx:                                     # a new backtest run: a fresh algorithm
            st.clear()
            st["ctx"] = ctx
        if "algo" not in st:
            algo = cls()
            algo._ql_intraday = bool(getattr(d, "intraday", False))       # hourly data: schedules keep their clock times
            algo._ql_ctx = ctx
            algo._ql_params = dict(params)
            algo._ql_capital = ctx.capital
            ctx.hold_by_default = True
            algo.time = d.close.index[max(i, 0)].to_pydatetime()
            _handler(algo, "initialize")()
            st["algo"] = algo
            st["static"] = set(algo.securities.keys())
            st["dynamic"] = set()
            if algo._ql_framework.used and algo.securities:          # framework models see the initial securities
                algo._ql_framework.securities_changed(algo, SecurityChanges(list(algo.securities.values()), []))
            # prime indicators bar by bar on the history before the start; set_warm_up(n) replays its last n bars
            # through on_data with is_warming_up (orders refused)
            first_live = max(i, 0)
            warm_from = max(0, first_live - algo._ql_warm + 1) if algo._ql_warm else first_live + 1   # the n bars ending at the close before the start
            for k in range(0, first_live + 1):
                algo.is_warming_up = k < first_live or algo._ql_warm > 0
                sync(algo, ctx, k) if k >= warm_from else None
                update_indicators(algo, d, k)
                if algo._ql_warm and k >= warm_from:
                    ctx_i = ctx.i
                    ctx.i = k
                    select(algo, d, k, ctx)
                    bars = {t: b for t in algo.securities.keys() if (b := bar_of(d, t, k)) is not None}
                    _handler(algo, "on_data")(Slice(algo.time, bars))
                    ctx.i = ctx_i
            if algo._ql_warm:
                algo.is_warming_up = False
                _handler(algo, "on_warmup_finished")()
            algo.is_warming_up = False
            sync(algo, ctx, i)
            select(algo, d, i, ctx)
            return
        algo = st["algo"]
        algo._ql_ctx = ctx
        sync(algo, ctx, i)
        process_fills(algo, ctx)
        update_indicators(algo, d, i)
        select(algo, d, i, ctx)
        idx = d.close.index
        if getattr(d, "intraday", False):
            fire = _intraday_events(algo.schedule.events, idx, i)
        else:
            fire = [cb for dr, tr, cb in algo.schedule.events if dr._fn(idx[i], idx, i)]
        for cb in fire:
            cb()
        bars = {t: b for t in algo.securities.keys() if (b := bar_of(d, t, i)) is not None}
        for name, sec in algo._ql_custom.items():                        # custom data: sessions with a fresh row
            cf = getattr(d, "custom", {}).get(name)
            if cf is not None and cf["_new"].iloc[i] > 0:
                row = {k: float(v) for k, v in cf.iloc[i].items() if k != "_new"}
                pt = sec._custom_type(name, algo.time, row) if sec._custom_type is not PythonData else PythonData(name, algo.time, row)
                if not isinstance(pt, PythonData) or pt.symbol is None:
                    pt = PythonData(name, algo.time, row)
                bars[_sym(sec.symbol)] = pt
                sec.price = pt.value
        if bars:
            sl = Slice(algo.time, bars)
            _handler(algo, "on_data")(sl)
            algo._ql_framework.step(algo, sl)
        last = i == len(idx) - 1
        if last:
            _handler(algo, "on_end_of_algorithm")()
        ctx.report = algo._ql_report(final=last)

    on_bar.state = st
    return on_bar


# ── static import: header and compatibility report (no user code is executed) ─
SUPPORTED = {
    "v", "wwma",
    "initialize", "on_data", "on_securities_changed", "on_order_event", "on_end_of_day", "on_warmup_finished",
    "on_end_of_algorithm", "set_start_date", "set_end_date", "set_cash", "set_benchmark", "set_warm_up", "add_equity",
    "add_forex", "add_crypto", "add_future", "set_filter", "add_universe", "remove_security", "history", "sma", "ema", "rsi", "atr", "bb", "macd",
    "roc", "rocp", "momp", "mom", "max", "min", "std", "adx", "register_indicator", "warm_up_indicator",
    "market_order", "market_on_open_order", "market_on_close_order", "limit_order", "stop_market_order",
    "stop_limit_order", "trailing_stop_order", "set_holdings", "liquidate", "calculate_order_quantity", "debug", "log",
    "error", "plot", "quit", "symbol", "get_parameter", "settled_cash", "tax_lots", "schedule", "portfolio", "securities", "transactions", "time", "is_warming_up",
    "date_rules", "time_rules", "universe", "universe_settings", "settings", "set_brokerage_model", "set_time_zone",
    "set_alpha", "add_alpha", "set_portfolio_construction", "set_execution", "set_risk_management", "add_risk_management",
    "set_universe_selection", "add_universe_selection", "emit_insights", "insights", "consolidate", "subscription_manager",
    "add_consolidator", "object_store", "add_data",
}
APPROXIMATED = {
    "after_market_open": "runs at the session's close decision (daily data)",
    "before_market_close": "runs at the session's close decision (daily data)",
    "at": "runs at the session's close decision (daily data)",
    "set_security_initializer": "ignored — the Code Lab's cost and fill models apply",
    "set_brokerage_model": "commission model mapped to the Code Lab's broker presets where known; otherwise defaults",
    "set_data_normalization_mode": "prices are split- and dividend-adjusted (total return); raw prices are not used",
    "Resolution.MINUTE": "runs on hourly bars (Yahoo 60-minute, ~2-year window)",
    "Resolution.HOUR": "Yahoo 60-minute bars in LEAN's hourly slots, ~2-year window; US listings and crypto in a USD account",
    "Resolution.SECOND": "runs on hourly bars", "Resolution.TICK": "runs on hourly bars",
    "dollar_volume": "selection by daily dollar volume of point-in-time S&P 500 members",
    "asset_classification": "today's sector as a Morningstar sector code for every date (no free sector history; "
                            "industry codes are NaN)",
    "VolumeWeightedAveragePriceExecutionModel": "fills like ImmediateExecutionModel (next open) — no intraday volume profile",
    "StandardDeviationExecutionModel": "fills like ImmediateExecutionModel (next open) — no intraday prices",
    "SpreadExecutionModel": "fills like ImmediateExecutionModel (next open) — no quotes",
    "MeanVarianceOptimizationPortfolioConstructionModel": "SciPy SLSQP; if the target return can't be met, the plain "
                                                          "minimum-variance portfolio (then equal weights)",
    "BlackLittermanOptimizationPortfolioConstructionModel": "equal-weight equilibrium prior; each insight with a magnitude "
                                                            "is one absolute view (LEAN groups views by alpha model)",
    "SectorWeightingPortfolioConstructionModel": "today's sector for every date (no free sector history)",
    "MaximumSectorExposureRiskManagementModel": "today's sector for every date (no free sector history)",
    "BasePairsTradingAlphaModel": "ratio band from up to 500 sessions of history, usable from 60 (LEAN waits for 500)",
    "PearsonCorrelationPairsTradingAlphaModel": "ratio band from up to 500 sessions of history, usable from 60 (LEAN waits for 500)",
}
UNSUPPORTED = {
    "add_option": "no free historical option chains",
    "add_index_option": "no free historical option chains", "add_future_option": "no free historical option chains",
    "option_chain_provider": "no option chains",

    "download": "no network access from strategy code", "train": "no background training",
}


def _snake(name: str) -> str:
    out = []
    for i, ch in enumerate(name):
        if ch.isupper() and i and (not name[i - 1].isupper() or (i + 1 < len(name) and name[i + 1].islower())):
            out.append("_")
        out.append(ch.lower())
    return "".join(out)


def find_class(tree: ast.Module) -> Optional[ast.ClassDef]:
    """The algorithm: a class deriving from QCAlgorithm directly or through your own base classes; when several do, the
    last one that defines initialize() (the most derived)."""
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    by_name = {c.name: c for c in classes}

    def is_algo(c, seen=()):
        for b in c.bases:
            nm = b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else None
            if nm in ("QCAlgorithm", "QCAlgorithmFramework"):
                return True
            if nm in by_name and nm not in seen and is_algo(by_name[nm], seen + (c.name,)):
                return True
        return False

    def defines_init(c, seen=()):
        if any(isinstance(f, ast.FunctionDef) and f.name in ("initialize", "Initialize") for f in c.body):
            return True
        return any(isinstance(b, ast.Name) and b.id in by_name and b.id not in seen and defines_init(by_name[b.id], seen + (c.name,))
                   for b in c.bases)
    algos = [c for c in classes if is_algo(c)]
    with_init = [c for c in algos if defines_init(c)]
    return (with_init or algos or [None])[-1]


def _init_of(tree: ast.Module, cls: ast.ClassDef) -> Optional[ast.FunctionDef]:
    """initialize() of the algorithm class, or of the nearest base class in the file that defines it."""
    by_name = {c.name: c for c in tree.body if isinstance(c, ast.ClassDef)}
    todo, seen = [cls], set()
    while todo:
        c = todo.pop(0)
        if c.name in seen:
            continue
        seen.add(c.name)
        f = next((f for f in c.body if isinstance(f, ast.FunctionDef) and f.name in ("initialize", "Initialize")), None)
        if f is not None:
            return f
        todo += [by_name[b.id] for b in c.bases if isinstance(b, ast.Name) and b.id in by_name]
    return None


def _lit(node) -> Any:
    try:
        return ast.literal_eval(node)
    except Exception:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("datetime", "date"):
            try:
                return date(*[ast.literal_eval(a) for a in node.args[:3]])
            except Exception:
                return None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "Resolution":
            return getattr(Resolution, node.attr, None)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and \
                isinstance(node.value.value, ast.Name) and node.value.value.id == "Futures":
            return node.attr                                     # Futures.Indices.SP_500_E_MINI → 'SP_500_E_MINI'
        return None


def _read_call(m: str, args: List[Any], n, h: Dict[str, Any], note) -> None:
    if not args or not isinstance(args[0], str):
        note("unsupported", n.lineno, m, UNRESOLVED, discover=True)
        return
    t = args[0].upper()
    if m == "add_forex":
        t = t if t.endswith("=X") else f"{t}=X"
    elif m == "add_crypto":
        t, approx = crypto_yahoo(t)
        if approx:
            note("approximated", n.lineno, f"add_crypto('{args[0]}')", approx)
    elif m == "add_future":
        fut_mod = _fut()
        try:
            t = fut_mod.yahoo(args[0])
        except ValueError as e:
            note("unsupported", n.lineno, f"add_future('{args[0]}')", str(e))
            return
        note("approximated", n.lineno, f"add_future('{args[0]}')", f"continuous front month {t}, collateralised; "
             "roll jumps corrected only where a spot reference exists; trade with set_holdings")
    if t not in h["universe"]:
        h["universe"].append(t)
    if len(args) > 1 and args[1] not in (None, Resolution.DAILY):
        h.setdefault("resolutions", []).append(args[1])
        if args[1] in (Resolution.MINUTE, Resolution.SECOND, Resolution.TICK):
            note("approximated", n.lineno, f"{m} resolution {args[1]}", "runs on hourly bars (free data: Yahoo 60-minute)")


def static_header(code: str) -> Dict[str, Any]:
    """Read initialize() without running it: START, END, CAPITAL, UNIVERSE, BENCHMARK, a dynamic universe, the broker
    model, and a compatibility report by line. Raises ValueError when the header cannot be determined."""
    tree = ast.parse(code)
    cls = find_class(tree)
    if cls is None:
        raise ValueError("No class derived from QCAlgorithm.")
    init = _init_of(tree, cls)
    if init is None:
        raise ValueError("The algorithm has no initialize(self) method.")
    h: Dict[str, Any] = {"universe": [], "dynamic_universe": False, "class": cls.name}
    rep: List[Dict[str, Any]] = []
    seen = set()

    def note(level, line, feature, msg, discover=False):
        key = (level, feature, line)
        if key not in seen:
            seen.add(key)
            rep.append({"level": level, "line": line, "feature": feature, "message": msg, **({"discover": True} if discover else {})})
    # literal names: class attributes and assignments in initialize (`tickers = [...]`, `self._tickers = [...]`);
    # a call inside `for t in <literal list>:` is read once per element
    env: Dict[str, Any] = {}

    def key(t):
        if isinstance(t, ast.Name):
            return t.id
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
            return "self." + t.attr
        return None
    for n in list(cls.body) + list(ast.walk(init)):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and key(n.targets[0]):
            v = _lit(n.value)
            if v is not None:
                env[key(n.targets[0])] = v
                if isinstance(n.targets[0], ast.Name) and n in cls.body:
                    env["self." + n.targets[0].id] = v
    loops: Dict[int, tuple] = {}
    for n in ast.walk(init):
        if isinstance(n, ast.For) and isinstance(n.target, ast.Name):
            items = env.get(key(n.iter)) if key(n.iter) else _lit(n.iter)
            if isinstance(items, (list, tuple)):
                for c in ast.walk(n):
                    loops[id(c)] = (n.target.id, list(items))

    def resolve(node, call):
        v = _lit(node)
        if v is not None:
            return [v]
        k = key(node)
        if k and k in env and not isinstance(env[k], (list, tuple)):
            return [env[k]]
        lp = loops.get(id(call))
        if lp and isinstance(node, ast.Name) and node.id == lp[0]:
            return lp[1]
        return [None]
    for n in ast.walk(init):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "self":
            m = _snake(n.func.attr)
            if m in ("add_equity", "add_forex", "add_crypto", "add_cfd", "add_index", "add_future") and n.args:
                firsts = resolve(n.args[0], n)
                rest = [_lit(a) for a in n.args[1:]]
                for f0 in firsts:
                    if m == "add_index" and isinstance(f0, str):
                        f0 = _INDEX_STATIC.get(f0.upper().lstrip("^"), f0 if f0.startswith("^") else "^" + f0.upper())
                    _read_call("add_equity" if m in ("add_cfd", "add_index") else m, [f0] + rest, n, h, note)
                continue
            args = [_lit(a) for a in n.args]
            if m in ("set_start_date", "set_end_date"):
                v = args[0] if len(args) == 1 else (date(*args[:3]) if len(args) >= 3 and all(isinstance(a, int) for a in args[:3]) else None)
                if v is None:
                    note("unsupported", n.lineno, m, "the date is not a literal — read by running initialize()", discover=True)
                else:
                    h["start" if m == "set_start_date" else "end"] = str(v)[:10]
            elif m == "set_cash":
                amt = next((a for a in reversed(args) if isinstance(a, (int, float)) and not isinstance(a, bool)), None)
                if amt is not None:
                    h["capital"] = float(amt)
                else:
                    note("unsupported", n.lineno, m, "the amount is not a literal — read by running initialize()", discover=True)
            elif m == "set_benchmark":
                if args and isinstance(args[0], str):
                    h["benchmark"] = args[0].upper()
                else:
                    note("unsupported", n.lineno, m, "the benchmark is not a literal — read by running initialize()", discover=True)
            elif m in ("set_universe_selection", "add_universe_selection"):
                src = ast.unparse(n)
                if "Fundamental" in src or "Coarse" in src:
                    h["dynamic_universe"] = True
                for c in ast.walk(n):                              # Symbol.create("SPY", …) / "SPY" in the manual list
                    if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("create", "Create") \
                            and c.args and isinstance(_lit(c.args[0]), str):
                        _read_call("add_equity", [_lit(c.args[0])], n, h, note)
                    elif isinstance(c, (ast.List, ast.Tuple)):
                        for e in c.elts:
                            if isinstance(_lit(e), str):
                                _read_call("add_equity", [_lit(e)], n, h, note)
            elif m == "add_data":
                lits = [a for a in args if isinstance(a, str)]
                if lits:
                    h.setdefault("custom", []).append(lits[0].strip().lower())
                    note("approximated", n.lineno, "add_data", "custom data = the CSV uploaded under this name (Quant Lab "
                         "→ Custom data), as of each session; get_source / reader are not called")
                else:
                    note("unsupported", n.lineno, "add_data", "the dataset name must be a literal: add_data(MyData, \"name\")")
            elif m == "add_universe":
                h["dynamic_universe"] = True
                note("approximated", n.lineno, "add_universe", "selection runs each session on point-in-time S&P 500 "
                     "members: price, volume, dollar volume, point-in-time SEC fundamentals (market cap, valuation and "
                     "operation ratios, EPS) and today's sector")
            elif m == "set_brokerage_model":
                src = ast.unparse(n)
                h["broker"] = "ibkr" if "Interactive" in src or "INTERACTIVE" in src else "alpaca" if "Alpaca" in src or "ALPACA" in src else None
                h["account_type"] = "cash" if ("AccountType.CASH" in src or "AccountType.Cash" in src) else "margin"
    for n in ast.walk(tree):
        line = getattr(n, "lineno", None)
        if isinstance(n, ast.Attribute):
            a = _snake(n.attr)
            full = f"{n.value.id}.{n.attr}" if isinstance(n.value, ast.Name) else n.attr
            if full in APPROXIMATED:
                note("approximated", line, full, APPROXIMATED[full])
            elif a in UNSUPPORTED:
                note("unsupported", line, n.attr, UNSUPPORTED[a])
            elif a in APPROXIMATED:
                note("approximated", line, n.attr, APPROXIMATED[a])
        elif isinstance(n, ast.Name) and n.id in APPROXIMATED:
            note("approximated", line, n.id, APPROXIMATED[n.id])
    _check_unknown(tree, cls, note)
    used = {_snake(n.attr) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    need = sorted({FUND_FIELDS[u] for u in used if u in FUND_FIELDS})
    if need:
        h["fundamentals"] = need
        note("approximated", None, "fundamentals", "point-in-time SEC filings (US filers, as first filed, from the next "
             "session) in place of Morningstar: " + ", ".join(need))
    if not h["universe"] and not h["dynamic_universe"] and not any(r.get("discover") for r in rep):
        if h.get("custom"):
            h["universe"] = [h.get("benchmark") or "SPY"]          # custom data only: the benchmark sets the calendar
        else:                                                      # built in code (a variable, a model): run it to see
            note("unsupported", init.lineno, "universe", "no ticker is readable without running initialize()", discover=True)
    # any finer-than-daily subscription runs the whole algorithm on hourly bars (Resolution.Hour; built-in layer, §115)
    h["resolution"] = "hour" if h.get("resolutions") else "daily"
    h["report"] = sorted(rep, key=lambda r: ({"unsupported": 0, "check": 1, "approximated": 2}.get(r["level"], 3), r["line"] or 0))
    h["api_version"] = API_VERSION
    return h


UNRESOLVED = "the ticker must be a literal (or a literal list looped over) in initialize()"
_INDEX_STATIC = {"SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX", "DJI": "^DJI", "RUT": "^RUT"}


def _known_algo_attrs() -> set:
    a = QCAlgorithm()
    names = set(dir(a)) | set(a.__dict__)
    return names | {_snake(n) for n in names} | {_pascal(n) for n in names if n.islower()}


def _check_unknown(tree: ast.Module, cls: ast.ClassDef, note) -> None:
    """Report, before running, every `self.X` on the algorithm and every global name the layer does not provide — so a
    gap shows up as a line in the report, not as an error halfway through a backtest."""
    import builtins
    import symtable
    known = _known_algo_attrs()
    mine = set()
    for c in ast.walk(tree):
        if isinstance(c, ast.ClassDef):
            for b in c.body:
                if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    mine.add(b.name)
                elif isinstance(b, ast.Assign):
                    mine |= {t.id for t in b.targets if isinstance(t, ast.Name)}
                elif isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                    mine.add(b.target.id)
        if isinstance(c, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            for t in (c.targets if isinstance(c, ast.Assign) else [c.target]):
                for e in ([t] + (list(t.elts) if isinstance(t, (ast.Tuple, ast.List)) else [])):
                    if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == "self":
                        mine.add(e.attr)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "setattr" and len(c.args) > 1 \
                and isinstance(c.args[1], ast.Constant):
            mine.add(str(c.args[1].value))
    mine |= {_snake(n) for n in mine} | {_pascal(n) for n in mine}
    for fn in [b for b in cls.body if isinstance(b, ast.FunctionDef)]:
        for c in ast.walk(fn):
            if isinstance(c, ast.Attribute) and isinstance(c.value, ast.Name) and c.value.id == "self" \
                    and isinstance(c.ctx, ast.Load) and c.attr not in known and _snake(c.attr) not in known \
                    and c.attr not in mine and _snake(c.attr) not in mine:
                kind = "unsupported" if _snake(c.attr) in UNSUPPORTED else "check"
                note(kind, c.lineno, f"self.{c.attr}", UNSUPPORTED.get(_snake(c.attr)) or
                     "not part of the compatibility layer — the run stops with an error if this line executes")
    # global names: referenced somewhere, defined nowhere in the file, not a builtin, not provided by the layer
    try:
        top = symtable.symtable(ast.unparse(tree), "<strategy>", "exec")
    except SyntaxError:
        return
    defined = {s_.get_name() for s_ in top.get_symbols() if s_.is_assigned() or s_.is_imported() or s_.is_namespace()}
    refs = {}

    def walk(t):
        for s_ in t.get_symbols():
            if s_.is_referenced() and (t is top or s_.is_global()):
                refs.setdefault(s_.get_name(), None)
        for ch in t.get_children():
            walk(ch)
    walk(top)
    provided = set(NAMES) | set(dir(builtins)) | {"np", "pd", "math", "self", "cls", "AlgorithmImports"}
    lines = {n.id: n.lineno for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for name in sorted(set(refs) - defined - provided):
        note("check", lines.get(name), name, "not defined in this file or by the compatibility layer — the run stops "
             "with a NameError if this line executes")


def needs_discovery(header: Dict[str, Any]) -> bool:
    """Whether an imported algorithm's compatibility report has calls that still need resolving."""
    return any(r.get("discover") or r["message"] == UNRESOLVED for r in header.get("report") or [])


def discover(cls) -> Dict[str, Any]:
    """Run the algorithm's initialize() without data to learn what it adds — for tickers the static reader cannot follow
    (variables, constants, comprehensions, helpers). Only ever called where user code may run (the browser, the
    sandbox). Calls that need prices (history, warm-up) fail harmlessly here: what was added before them is kept."""
    algo = cls()
    algo._ql_ctx = None
    algo.time = datetime(2000, 1, 1)
    err = None
    try:
        _handler(algo, "initialize")()
    except Exception as e:                                      # noqa: BLE001 — partial discovery is still useful
        err = f"{type(e).__name__}: {str(e)[:160]}"
    for m in getattr(algo._ql_framework, "models", lambda: [])():
        if isinstance(m, ManualUniverseSelectionModel):
            for t in m.symbols:
                algo._ql_add(t, Resolution.DAILY)
    hdr = getattr(algo, "_ql_hdr", {}) or {}
    return {"universe": [t for t in algo.securities.keys()], "custom": list(algo._ql_custom.keys()),
            "custom_sources": _custom_sources(algo, hdr.get("start"), hdr.get("end")),
            "dynamic_universe": bool(algo._ql_selectors), "error": err,
            **{k: hdr[k] for k in ("start", "end", "capital", "benchmark") if k in hdr}}


def resolve(header: Dict[str, Any], found: Dict[str, Any]) -> Dict[str, Any]:
    """Merge a discovery run into the static header; the unreadable-ticker notes become approximations."""
    h = dict(header)
    h["universe"] = list(dict.fromkeys(list(h.get("universe") or []) + [str(t).upper() for t in found.get("universe") or []]))
    if found.get("custom"):
        h["custom"] = list(dict.fromkeys(list(h.get("custom") or []) + list(found["custom"])))
    if found.get("dynamic_universe"):
        h["dynamic_universe"] = True
    for k in ("start", "end", "capital", "benchmark"):
        if found.get(k) is not None and h.get(k) is None:
            h[k] = found[k]
    field = {"set_start_date": "start", "set_end_date": "end", "set_cash": "capital", "set_benchmark": "benchmark"}
    err = found.get("error")

    def done(r) -> bool:
        k = field.get(r["feature"])
        return (found.get(k) is not None) if k else bool(found.get("universe") or found.get("dynamic_universe"))
    out = []
    for r in h.get("report") or []:
        if not (r.get("discover") or r["message"] == UNRESOLVED):
            out.append(r)
            continue
        base = {k: v for k, v in r.items() if k != "discover"}
        if done(r):
            out.append({**base, "level": "approximated", "message": "resolved by running initialize() in the sandbox"
                        + (f" (it stopped early: {err})" if err else "")})
        else:
            out.append({**base, "level": "unsupported", "message": "could not be read: running initialize() failed with "
                        + (err or "no value set") + " — fix that error and check again"})
    h["report"] = out
    h["discovered"] = True
    return h


def prepare_source(code: str) -> str:
    """`from AlgorithmImports import *` / `from QuantConnect… import` lines become no-ops (every name is already in the
    namespace); line numbers are preserved."""
    out = []
    for ln in code.splitlines():
        s = ln.strip()
        if s.startswith("from AlgorithmImports import") or s.startswith("from QuantConnect") or s == "import AlgorithmImports":
            out.append(ln[:len(ln) - len(ln.lstrip())] + "pass")
        else:
            out.append(ln)
    return "\n".join(out)


NAMES = {k: v for k, v in globals().items() if k in (
    "QCAlgorithm", "Resolution", "OrderStatus", "OrderDirection", "OrderType", "MovingAverageType",
    "DataNormalizationMode", "BrokerageName", "AccountType", "DayOfWeek", "Market", "SecurityType", "MorningstarSectorCode",
    "Symbol", "TradeBar", "Slice",
    "RollingWindow", "SimpleMovingAverage", "ExponentialMovingAverage", "WildersMovingAverage", "RelativeStrengthIndex",
    "AverageTrueRange", "BollingerBands", "MovingAverageConvergenceDivergence", "RateOfChange", "RateOfChangePercent",
    "Momentum", "Maximum", "Minimum", "StandardDeviation", "AverageDirectionalIndex", "IndicatorDataPoint",
    "PortfolioTarget", "SecurityChanges", "Fundamental", "CoarseFundamental", "OrderEvent", "OrderTicket",
    # Algorithm Framework
    "Insight", "InsightDirection", "InsightType", "PortfolioBias", "AlphaModel", "NullAlphaModel", "ConstantAlphaModel",
    "EmaCrossAlphaModel", "MacdAlphaModel", "RsiAlphaModel", "HistoricalReturnsAlphaModel", "PortfolioConstructionModel",
    "NullPortfolioConstructionModel", "EqualWeightingPortfolioConstructionModel", "InsightWeightingPortfolioConstructionModel",
    "ConfidenceWeightingPortfolioConstructionModel", "RiskParityPortfolioConstructionModel", "RiskManagementModel",
    "NullRiskManagementModel", "MaximumDrawdownPercentPerSecurity", "MaximumUnrealizedProfitPercentPerSecurity",
    "MaximumDrawdownPercentPortfolio", "TrailingStopRiskManagementModel", "CompositeRiskManagementModel", "ExecutionModel",
    "NullExecutionModel", "ImmediateExecutionModel", "VolumeWeightedAveragePriceExecutionModel",
    "StandardDeviationExecutionModel", "SpreadExecutionModel", "UniverseSelectionModel", "ManualUniverseSelectionModel",
    "FundamentalUniverseSelectionModel", "CoarseFundamentalUniverseSelectionModel",
    "MinimumVariancePortfolioOptimizer", "MaximumSharpeRatioPortfolioOptimizer",
    "MeanVarianceOptimizationPortfolioConstructionModel", "BlackLittermanOptimizationPortfolioConstructionModel",
    "SectorWeightingPortfolioConstructionModel", "AccumulativeInsightPortfolioConstructionModel",
    "MeanReversionPortfolioConstructionModel", "MaximumSectorExposureRiskManagementModel", "BasePairsTradingAlphaModel",
    "PearsonCorrelationPairsTradingAlphaModel",
    # consolidators, object store
    "Calendar", "TradeBarConsolidator", "TradeBarConsolidatorBase", "ObjectStore", "PythonData")}
NAMES.update({"WilderMovingAverage": WildersMovingAverage, "timedelta": timedelta, "datetime": datetime, "date": date})


# ════════════════════════════════════════════════════════════════════════════
# Breadth: the rest of the commonly used LEAN surface, and both naming styles everywhere
# ════════════════════════════════════════════════════════════════════════════
def _pascal(name: str) -> str:
    return "".join(w[:1].upper() + w[1:] for w in name.split("_") if w)


def _case_getattr(self, name: str):
    """LEAN Python accepts SetHoldings and set_holdings, IsReady and is_ready: whichever spelling is missing resolves to
    the other; anything else is a clear 'not in the compatibility layer' error instead of a bare AttributeError."""
    if name.startswith("_"):
        raise AttributeError(name)
    for alt in ({_snake(name), _snake(name).replace("warmup", "warm_up")} if any(c.isupper() for c in name)
                else {_pascal(name), _pascal(name.replace("warm_up", "warmup"))}):
        if alt != name:
            try:
                return object.__getattribute__(self, alt)
            except AttributeError:
                pass
    raise AttributeError(f"'{type(self).__name__}' has no '{name}' in the QuantConnect compatibility layer ({API_VERSION}); "
                         "see Code Lab → QuantConnect API for what is available")


class _Updated(list):
    """indicator.updated += handler (C#-style event, as LEAN Python allows); handler(sender, point)."""

    def __iadd__(self, fn):
        if callable(fn):
            self.append(fn)
            return self
        return list.__iadd__(self, fn)

    def __isub__(self, fn):
        if fn in self:
            self.remove(fn)
        return self


_orig_ind_init = Indicator.__init__


def _ind_init(self, name: str = ""):
    _orig_ind_init(self, name)
    self.updated = _Updated()


Indicator.__init__ = _ind_init


class _BarIndicator(Indicator):
    needs_bars = True

    def _bar(self, value) -> TradeBar:
        if not isinstance(value, TradeBar):
            raise ValueError(f"{type(self).__name__} needs trade bars (created with its self.<helper>(), or register_indicator "
                             "with a symbol).")
        return value


class LinearWeightedMovingAverage(Indicator):
    """Linearly weighted moving average. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"LWMA({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        n = len(self._w)
        wts = range(1, n + 1)
        return sum(w * x for w, x in zip(wts, self._w)) / sum(wts)


class HullMovingAverage(Indicator):
    """Hull moving average. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"HMA({period})")
        self._args = (period, name)
        p = int(period)
        self.period = p
        self._a, self._b = LinearWeightedMovingAverage(max(1, p // 2)), LinearWeightedMovingAverage(p)
        self._h = LinearWeightedMovingAverage(max(1, int(round(math.sqrt(p)))))
        self.warm_up_period = p + self._h.period - 1

    def _compute(self, value):
        x = self._x(value)
        self._a.update(None, x)
        self._b.update(None, x)
        if not self._b.is_ready:
            return None
        self._h.update(None, 2 * self._a.current.value - self._b.current.value)
        return self._h.current.value


class DoubleExponentialMovingAverage(Indicator):
    """Double exponential moving average (DEMA). LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"DEMA({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = 2 * self.period - 1
        self._e1, self._e2 = ExponentialMovingAverage(period), ExponentialMovingAverage(period)

    def _compute(self, value):
        self._e1.update(None, self._x(value))
        if not self._e1.is_ready:
            return 0.0
        self._e2.update(None, self._e1.current.value)
        return 2 * self._e1.current.value - self._e2.current.value if self._e2.is_ready else self._e1.current.value


class TripleExponentialMovingAverage(Indicator):
    """Triple exponential moving average (TEMA). LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"TEMA({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = 3 * self.period - 2
        self._e = [ExponentialMovingAverage(period) for _ in range(3)]

    def _compute(self, value):
        v = self._x(value)
        for k, e in enumerate(self._e):
            e.update(None, v)
            if not e.is_ready:
                return self._e[0].current.value if k else 0.0
            v = e.current.value
        e1, e2, e3 = (e.current.value for e in self._e)
        return 3 * e1 - 3 * e2 + e3


class KaufmanAdaptiveMovingAverage(Indicator):
    """Kaufman adaptive moving average (KAMA). LEAN-compatible."""
    def __init__(self, period: int, fast_ema_period: int = 2, slow_ema_period: int = 30, name: str = ""):
        super().__init__(name or f"KAMA({period})")
        self._args = (period, fast_ema_period, slow_ema_period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)
        self._fast, self._slow = 2 / (fast_ema_period + 1), 2 / (slow_ema_period + 1)
        self._v: Optional[float] = None

    def _compute(self, value):
        x = self._x(value)
        self._w.append(x)
        if len(self._w) <= self.period:
            return x
        if self._v is None:
            self._v = self._w[-2]
        w = list(self._w)
        vol = sum(abs(w[k] - w[k - 1]) for k in range(1, len(w)))
        er = abs(w[-1] - w[0]) / vol if vol else 0.0
        sc = (er * (self._fast - self._slow) + self._slow) ** 2
        self._v = self._v + sc * (x - self._v)
        return self._v


class Trix(Indicator):
    """TRIX: rate of change of a triple-smoothed EMA. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"TRIX({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = 3 * self.period
        self._e = [ExponentialMovingAverage(period) for _ in range(3)]
        self._prev: Optional[float] = None

    def _compute(self, value):
        v = self._x(value)
        for e in self._e:
            e.update(None, v)
            if not e.is_ready:
                return 0.0
            v = e.current.value
        out = 100 * (v / self._prev - 1) if self._prev else 0.0
        self._prev = v
        return out


class AbsolutePriceOscillator(Indicator):
    """Absolute price oscillator: fast MA − slow MA. LEAN-compatible."""
    def __init__(self, fast_period: int, slow_period: int, moving_average_type=MovingAverageType.SIMPLE, name: str = ""):
        super().__init__(name or f"APO({fast_period},{slow_period})")
        self._args = (fast_period, slow_period, moving_average_type, name)
        self.fast, self.slow = _ma(moving_average_type, fast_period), _ma(moving_average_type, slow_period)
        self.warm_up_period = int(slow_period)

    def _compute(self, value):
        x = self._x(value)
        self.fast.update(None, x)
        self.slow.update(None, x)
        return self.fast.current.value - self.slow.current.value if self.slow.is_ready else 0.0


class PercentagePriceOscillator(AbsolutePriceOscillator):
    """Percentage price oscillator: (fast − slow) / slow. LEAN-compatible."""
    def _compute(self, value):
        d = super()._compute(value)
        s = self.slow.current.value
        return 100 * d / s if self.slow.is_ready and s else 0.0


class ChandeMomentumOscillator(Indicator):
    """Chande momentum oscillator. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"CMO({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        w = list(self._w)
        ch = [w[k] - w[k - 1] for k in range(1, len(w))]
        up, dn = sum(c for c in ch if c > 0), -sum(c for c in ch if c < 0)
        return 100 * (up - dn) / (up + dn) if up + dn else 0.0


class LogReturn(Indicator):
    """Log return over `period`. LEAN-compatible."""
    def __init__(self, period: int = 1, name: str = ""):
        super().__init__(name or f"LOGR({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        return math.log(self._w[-1] / self._w[0]) if len(self._w) == self._w.maxlen and self._w[0] > 0 and self._w[-1] > 0 else 0.0


class Delay(Indicator):
    """The input `period` steps ago. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"DELAY({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        return self._w[0]


class Identity(Indicator):
    """Passes the input through. LEAN-compatible."""
    def __init__(self, name: str = ""):
        super().__init__(name or "IDENTITY")
        self._args = (name,)

    def _compute(self, value):
        return self._x(value)


class TrueRange(_BarIndicator):
    """True range of each bar. LEAN-compatible."""
    def __init__(self, name: str = ""):
        super().__init__(name or "TR")
        self._args = (name,)
        self.warm_up_period = 2
        self._prev: Optional[float] = None

    def _compute(self, value):
        b = self._bar(value)
        tr = b.high - b.low if self._prev is None else max(b.high - b.low, abs(b.high - self._prev), abs(b.low - self._prev))
        self._prev = b.close
        return tr


class NormalizedAverageTrueRange(_BarIndicator):
    """ATR as a percentage of the close. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"NATR({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._atr = AverageTrueRange(period)

    def _compute(self, value):
        b = self._bar(value)
        self._atr.update(b)
        return 100 * self._atr.current.value / b.close if b.close else 0.0


class CommodityChannelIndex(_BarIndicator):
    """Commodity Channel Index. LEAN-compatible."""
    def __init__(self, period: int, moving_average_type=MovingAverageType.SIMPLE, name: str = ""):
        super().__init__(name or f"CCI({period})")
        self._args = (period, moving_average_type, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        tp = (b.high + b.low + b.close) / 3
        self._w.append(tp)
        m = sum(self._w) / len(self._w)
        md = sum(abs(x - m) for x in self._w) / len(self._w)
        return (tp - m) / (0.015 * md) if md else 0.0


class Stochastic(_BarIndicator):
    """fast_stoch (raw %K over `period`), stoch_k (SMA of it over k_period), stoch_d (SMA of %K over d_period);
    the current value is fast_stoch, as LEAN."""

    def __init__(self, period: int, k_period: int, d_period: int, name: str = ""):
        super().__init__(name or f"STO({period},{k_period},{d_period})")
        self._args = (period, k_period, d_period, name)
        self.period = int(period)
        self.warm_up_period = self.period + max(int(k_period), 1) + max(int(d_period), 1) - 2
        self._hi: deque = deque(maxlen=self.period)
        self._lo: deque = deque(maxlen=self.period)
        self._k, self._d = SimpleMovingAverage(k_period), SimpleMovingAverage(d_period)
        self.fast_stoch, self.stoch_k, self.stoch_d = IndicatorDataPoint(), IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        b = self._bar(value)
        self._hi.append(b.high)
        self._lo.append(b.low)
        hh, ll = max(self._hi), min(self._lo)
        fast = 100 * (b.close - ll) / (hh - ll) if hh > ll else 0.0
        self._k.update(None, fast)
        self._d.update(None, self._k.current.value)
        self.fast_stoch = IndicatorDataPoint(b.time, fast)
        self.stoch_k = IndicatorDataPoint(b.time, self._k.current.value)
        self.stoch_d = IndicatorDataPoint(b.time, self._d.current.value)
        return fast


class WilliamsPercentR(_BarIndicator):
    """Williams %R. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"WILR({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._hi: deque = deque(maxlen=self.period)
        self._lo: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        self._hi.append(b.high)
        self._lo.append(b.low)
        hh, ll = max(self._hi), min(self._lo)
        return -100 * (hh - b.close) / (hh - ll) if hh > ll else 0.0


class AroonOscillator(_BarIndicator):
    """Aroon oscillator (Aroon up − Aroon down). LEAN-compatible."""
    def __init__(self, up_period: int, down_period: int, name: str = ""):
        super().__init__(name or f"AROON({up_period},{down_period})")
        self._args = (up_period, down_period, name)
        self.up_period, self.down_period = int(up_period), int(down_period)
        self.warm_up_period = max(self.up_period, self.down_period) + 1
        self._hi: deque = deque(maxlen=self.up_period + 1)
        self._lo: deque = deque(maxlen=self.down_period + 1)
        self.aroon_up, self.aroon_down = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        b = self._bar(value)
        self._hi.append(b.high)
        self._lo.append(b.low)
        hi, lo = list(self._hi), list(self._lo)
        since_hi = len(hi) - 1 - max(range(len(hi)), key=lambda k: (hi[k], k))
        since_lo = len(lo) - 1 - min(range(len(lo)), key=lambda k: (lo[k], -k))
        up = 100 * (self.up_period - since_hi) / self.up_period
        dn = 100 * (self.down_period - since_lo) / self.down_period
        self.aroon_up, self.aroon_down = IndicatorDataPoint(b.time, up), IndicatorDataPoint(b.time, dn)
        return up - dn


class DonchianChannel(_BarIndicator):
    """Donchian channel: highest high and lowest low over `period`. LEAN-compatible."""
    def __init__(self, upper_period: int, lower_period: Optional[int] = None, name: str = ""):
        super().__init__(name or f"DCH({upper_period})")
        lower_period = int(lower_period or upper_period)
        self._args = (upper_period, lower_period, name)
        self.warm_up_period = max(int(upper_period), lower_period)
        self._hi: deque = deque(maxlen=int(upper_period))
        self._lo: deque = deque(maxlen=lower_period)
        self.upper_band, self.lower_band = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        b = self._bar(value)
        self._hi.append(b.high)
        self._lo.append(b.low)
        u, l = max(self._hi), min(self._lo)
        self.upper_band, self.lower_band = IndicatorDataPoint(b.time, u), IndicatorDataPoint(b.time, l)
        return (u + l) / 2


class KeltnerChannels(_BarIndicator):
    """Keltner channels: MA ± k × ATR. LEAN-compatible."""
    def __init__(self, period: int, k: float, moving_average_type=MovingAverageType.SIMPLE, name: str = ""):
        super().__init__(name or f"KCH({period},{k})")
        self._args = (period, k, moving_average_type, name)
        self.period = self.warm_up_period = int(period)
        self.k = float(k)
        self.middle_band, self.average_true_range = _ma(moving_average_type, period), AverageTrueRange(period, moving_average_type)
        self.upper_band, self.lower_band = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        b = self._bar(value)
        self.middle_band.update(None, b.close)
        self.average_true_range.update(b)
        m, a = self.middle_band.current.value, self.average_true_range.current.value
        self.upper_band, self.lower_band = IndicatorDataPoint(b.time, m + self.k * a), IndicatorDataPoint(b.time, m - self.k * a)
        return m


class OnBalanceVolume(_BarIndicator):
    """On-balance volume. LEAN-compatible."""
    def __init__(self, name: str = ""):
        super().__init__(name or "OBV")
        self._args = (name,)
        self.warm_up_period = 2
        self._prev: Optional[float] = None
        self._v = 0.0

    def _compute(self, value):
        b = self._bar(value)
        if self._prev is not None:
            self._v += b.volume if b.close > self._prev else -b.volume if b.close < self._prev else 0.0
        self._prev = b.close
        return self._v


class VolumeWeightedAveragePriceIndicator(_BarIndicator):
    """Volume-weighted average price over `period`. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"VWAP({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        self._w.append(((b.high + b.low + b.close) / 3, b.volume))
        v = sum(x[1] for x in self._w)
        return sum(x[0] * x[1] for x in self._w) / v if v else b.close


class MoneyFlowIndex(_BarIndicator):
    """Money Flow Index. LEAN-compatible."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MFI({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._prev: Optional[float] = None
        self._pos: deque = deque(maxlen=self.period)
        self._neg: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        tp = (b.high + b.low + b.close) / 3
        mf = tp * b.volume
        if self._prev is not None:
            self._pos.append(mf if tp > self._prev else 0.0)
            self._neg.append(mf if tp < self._prev else 0.0)
        self._prev = tp
        p, n = sum(self._pos), sum(self._neg)
        return 100.0 if n == 0 and p > 0 else (100 * p / (p + n) if p + n else 50.0)


class ParabolicStopAndReverse(_BarIndicator):
    """Parabolic SAR. LEAN-compatible."""
    def __init__(self, af_start: float = 0.02, af_increment: float = 0.02, af_max: float = 0.2, name: str = ""):
        super().__init__(name or "PSAR")
        self._args = (af_start, af_increment, af_max, name)
        self.warm_up_period = 2
        self._s, self._i, self._m = af_start, af_increment, af_max
        self._long, self._sar, self._ep, self._af, self._prev = True, None, None, af_start, None

    def _compute(self, value):
        b = self._bar(value)
        if self._prev is None:
            self._prev = b
            return b.close
        if self._sar is None:
            self._long = b.close >= self._prev.close
            self._sar = self._prev.low if self._long else self._prev.high
            self._ep = b.high if self._long else b.low
        else:
            self._sar = self._sar + self._af * (self._ep - self._sar)
            if self._long:
                self._sar = min(self._sar, self._prev.low, b.low)
                if b.low < self._sar:
                    self._long, self._sar, self._ep, self._af = False, self._ep, b.low, self._s
                elif b.high > self._ep:
                    self._ep, self._af = b.high, min(self._af + self._i, self._m)
            else:
                self._sar = max(self._sar, self._prev.high, b.high)
                if b.high > self._sar:
                    self._long, self._sar, self._ep, self._af = True, self._ep, b.high, self._s
                elif b.low < self._ep:
                    self._ep, self._af = b.low, min(self._af + self._i, self._m)
        self._prev = b
        return self._sar


class Beta(Indicator):
    """Beta of `target` returns on `reference` returns over `period` sessions (fed with both symbols' closes)."""

    def __init__(self, target, reference, period: int, name: str = ""):
        super().__init__(name or f"BETA({_sym(target)},{_sym(reference)},{period})")
        self._args = (target, reference, period, name)
        self.target, self.reference = _sym(target), _sym(reference)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._last: Dict[str, Any] = {}
        self._prev: Dict[str, float] = {}
        self._rt: deque = deque(maxlen=self.period)
        self._rr: deque = deque(maxlen=self.period)

    def update_pair(self, time, symbol: str, close: float) -> None:
        """Record a close for the target or reference; when both have the same date, update beta from their returns."""
        self._last[symbol] = (time, close)
        if all(k in self._last for k in (self.target, self.reference)) and \
                self._last[self.target][0] == self._last[self.reference][0]:
            t, r = self._last[self.target][1], self._last[self.reference][1]
            if self.target in self._prev:
                self._rt.append(t / self._prev[self.target] - 1)
                self._rr.append(r / self._prev[self.reference] - 1)
            self._prev = {self.target: t, self.reference: r}
            self.samples += 1
            if len(self._rr) > 2:
                rr, rt = np.array(self._rr), np.array(self._rt)
                v = float(np.var(rr, ddof=1))
                if v > 0:
                    self.current = IndicatorDataPoint(time, float(np.cov(rt, rr, ddof=1)[0, 1] / v))
            for cb in self.updated:
                cb(self, self.current)
            self._last.clear()

    def _compute(self, value):
        return None


class _Composite(Indicator):
    """IndicatorExtensions: an indicator over another indicator's values, or a combination of two."""

    def __init__(self, name: str, fn: Callable[[], Optional[float]], sources: List[Indicator], warm: int):
        super().__init__(name)
        self._fn = fn
        self.warm_up_period = warm
        for s_ in sources:
            s_.updated += (lambda sender, pt: self._tick(pt))

    def _tick(self, pt) -> None:
        self.samples += 1
        v = self._fn()
        if v is not None and np.isfinite(v):
            self.current = IndicatorDataPoint(pt.time, v)
        for cb in self.updated:
            cb(self, self.current)

    def _compute(self, value):
        return None


class IndicatorExtensions:
    """LEAN's indicator composition: an indicator of another (`of`), or arithmetic between two."""
    @staticmethod
    def _over(inner: Indicator, outer: Indicator, name: str) -> Indicator:
        def fn():
            if inner.is_ready:
                outer.update(None, inner.current.value)
            return outer.current.value
        return _Composite(name, fn, [inner], inner.warm_up_period + outer.warm_up_period - 1)

    @staticmethod
    def sma(indicator: Indicator, period: int, *a) -> Indicator:
        """An SMA of another indicator's values."""
        return IndicatorExtensions._over(indicator, SimpleMovingAverage(period), f"SMA({period}) of {indicator.name}")

    @staticmethod
    def ema(indicator: Indicator, period: int, *a) -> Indicator:
        """An EMA of another indicator's values."""
        return IndicatorExtensions._over(indicator, ExponentialMovingAverage(period), f"EMA({period}) of {indicator.name}")

    @staticmethod
    def of(second: Indicator, first: Indicator, *a) -> Indicator:
        """`second` fed by `first`'s values."""
        return IndicatorExtensions._over(first, second, f"{second.name} of {first.name}")

    @staticmethod
    def _combine(a, b, op, sym) -> Indicator:
        val = (lambda x: x.current.value if isinstance(x, Indicator) else float(x))
        srcs = [x for x in (a, b) if isinstance(x, Indicator)]
        name = f"{getattr(a, 'name', a)} {sym} {getattr(b, 'name', b)}"
        return _Composite(name, lambda: op(val(a), val(b)), srcs, max(x.warm_up_period for x in srcs))

    @staticmethod
    def plus(a, b) -> Indicator:
        """The sum of two indicators."""
        return IndicatorExtensions._combine(a, b, lambda x, y: x + y, "+")

    @staticmethod
    def minus(a, b) -> Indicator:
        """The difference of two indicators."""
        return IndicatorExtensions._combine(a, b, lambda x, y: x - y, "-")

    @staticmethod
    def times(a, b) -> Indicator:
        """The product of two indicators."""
        return IndicatorExtensions._combine(a, b, lambda x, y: x * y, "×")

    @staticmethod
    def over(a, b) -> Indicator:
        """The ratio of two indicators."""
        return IndicatorExtensions._combine(a, b, lambda x, y: x / y if y else float("nan"), "/")

    SMA, EMA, Of, Plus, Minus, Times, Over = sma, ema, of, plus, minus, times, over


# ── QCAlgorithm: more of LEAN's helpers ──────────────────────────────────────
def _bars_ind(ind) -> bool:
    return isinstance(ind, (AverageTrueRange, AverageDirectionalIndex)) or getattr(ind, "needs_bars", False)


def _helper(cls_):
    def make(self, symbol, *a, **k):
        ind = cls_(*a, **{kk: v for kk, v in k.items() if kk not in ("resolution", "selector")})
        return self._ql_reg(symbol, ind, _bars_ind(ind))
    make.__doc__ = f"{cls_.__name__}, created and updated with each daily bar."
    return make


for _n, _c in {"wma": LinearWeightedMovingAverage, "lwma": LinearWeightedMovingAverage, "hma": HullMovingAverage,
               "dema": DoubleExponentialMovingAverage, "tema": TripleExponentialMovingAverage,
               "kama": KaufmanAdaptiveMovingAverage, "trix": Trix, "apo": AbsolutePriceOscillator,
               "ppo": PercentagePriceOscillator, "cmo": ChandeMomentumOscillator, "logr": LogReturn,
               "tr": TrueRange, "natr": NormalizedAverageTrueRange, "cci": CommodityChannelIndex, "sto": Stochastic,
               "wilr": WilliamsPercentR, "aroon": AroonOscillator, "dch": DonchianChannel, "kch": KeltnerChannels,
               "obv": OnBalanceVolume, "vwap": VolumeWeightedAveragePriceIndicator, "mfi": MoneyFlowIndex,
               "psar": ParabolicStopAndReverse, "delay": Delay, "identity": Identity}.items():
    setattr(QCAlgorithm, _n, _helper(_c))


def _beta(self, target, reference, period: int, *a, **k) -> Beta:
    b = Beta(target, reference, period)
    self._ql_betas.append(b)
    return b


def _record(self, key: str, value) -> None:
    hdr = self.__dict__.setdefault("_ql_hdr", {})
    hdr[key] = value


def _date_of(args) -> Optional[str]:
    if len(args) >= 3 and all(isinstance(a, (int, np.integer)) for a in args[:3]):
        return str(date(int(args[0]), int(args[1]), int(args[2])))
    if args and isinstance(args[0], (datetime, date, pd.Timestamp)):
        return str(pd.Timestamp(args[0]).date())
    if args and isinstance(args[0], str):
        return str(pd.Timestamp(args[0]).date())
    return None


def _set_start_date(self, *a, **k):
    d = _date_of(a)
    if d:
        _record(self, "start", d)
        self.start_date = pd.Timestamp(d).to_pydatetime()


def _set_end_date(self, *a, **k):
    d = _date_of(a)
    if d:
        _record(self, "end", d)
        self.end_date = pd.Timestamp(d).to_pydatetime()


def _set_cash(self, *a, **k):
    amt = next((x for x in reversed(a) if isinstance(x, (int, float)) and not isinstance(x, bool)), None)
    if amt is not None:
        _record(self, "capital", float(amt))


_orig_set_benchmark = QCAlgorithm.set_benchmark


def _set_benchmark(self, symbol):
    _orig_set_benchmark(self, symbol)
    _record(self, "benchmark", _sym(symbol))


_INDEX = {"SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX", "DJI": "^DJI", "RUT": "^RUT", "SPY": "SPY"}


def _add_index(self, ticker: str, resolution=Resolution.DAILY, *a, **k) -> Security:
    t = _INDEX.get(_sym(ticker).lstrip("^"), _sym(ticker) if _sym(ticker).startswith("^") else "^" + _sym(ticker))
    return self._ql_add(t, resolution)


class _Notify:
    def __getattr__(self, name):                       # email / sms / web / telegram: no live channel in backtests
        return lambda *a, **k: True


def _train(self, *a, **k):
    fn = next((x for x in a if callable(x)), None)
    if fn is not None:
        self._ql_approx.add("train: runs the function immediately (no background training in a backtest)")
        fn()


_extra = {
    "beta": _beta, "set_start_date": _set_start_date, "set_end_date": _set_end_date, "set_cash": _set_cash,
    "set_benchmark": _set_benchmark, "add_index": _add_index, "add_cfd": QCAlgorithm.add_equity,
    "set_warmup": QCAlgorithm.set_warm_up, "train": _train,
    "buy": lambda self, symbol, quantity, *a, **k: self.market_order(symbol, abs(quantity), tag=k.get("tag", "")),
    "sell": lambda self, symbol, quantity, *a, **k: self.market_order(symbol, -abs(quantity), tag=k.get("tag", "")),
    "order": lambda self, symbol, quantity, *a, **k: self.market_order(symbol, quantity, tag=k.get("tag", "")),
    "is_market_open": lambda self, symbol=None: True,
    "set_account_currency": lambda self, ccy, *a, **k: (None if str(ccy).upper() == "USD" else self._ql_approx.add(
        "set_account_currency: use ACCOUNT_CURRENCY = \"…\" at the top of the file for a non-USD account")),
    "set_run_mode": lambda self, *a, **k: None, "set_runtime_statistic": lambda self, name, value: _record(self, f"stat:{name}", str(value)),
    "set_parameters": lambda self, params: self.__dict__.setdefault("_ql_params", {}).update(params or {}),
    "set_security_initializer": QCAlgorithm.set_security_initializer,
    "on_margin_call": lambda self, requests: requests, "on_margin_call_warning": lambda self: None,
    "on_dividends": lambda self, dividends: None, "on_splits": lambda self, splits: None,
    "on_delistings": lambda self, delistings: None, "on_symbol_changed_events": lambda self, events: None,
    "on_brokerage_message": lambda self, message: None, "on_assignment_order_event": lambda self, event: None,
}
for _n, _f in _extra.items():
    setattr(QCAlgorithm, _n, _f)

_orig_qc_init = QCAlgorithm.__init__


def _qc_init(self):
    _orig_qc_init(self)
    self._ql_betas: List[Beta] = []
    self._ql_hdr: Dict[str, Any] = {}
    self.notify = self.Notify = _Notify()


QCAlgorithm.__init__ = _qc_init


# The engine's own set-up runs when the object is created, so an algorithm may define __init__ (with or without
# super().__init__()), as LEAN allows.
def _qc_new(cls, *a, **k):
    obj = object.__new__(cls)
    _qc_init(obj)
    return obj


QCAlgorithm.__new__ = _qc_new
QCAlgorithm.__init__ = lambda self, *a, **k: None

# The backtest context (it holds the whole price history, future included) is kept off the instance: self.__dict__,
# vars(self) and copies of the algorithm never contain it.
_CTX: Dict[int, Any] = {}


def _ctx_get(self):
    return _CTX.get(id(self))


def _ctx_set(self, value) -> None:
    import weakref
    k = id(self)
    if k not in _CTX:
        try:
            weakref.finalize(self, _CTX.pop, k, None)
        except TypeError:                                    # not weak-referenceable (__slots__): kept until replaced
            pass
    _CTX[k] = value


QCAlgorithm._ql_ctx = property(_ctx_get, _ctx_set)
QCAlgorithm.utc_time = property(lambda self: self.time)

# ── portfolio, holdings, securities, transactions, events, slices ───────────
SecurityHolding.unrealized_profit_percent = property(
    lambda self: (self.price / self.average_price - 1) * (1 if self.quantity > 0 else -1)
    if self.average_price and np.isfinite(self.price) and self.invested else 0.0)
SecurityHolding.holdings_cost = property(lambda self: self.quantity * self.average_price)
SecurityHolding.absolute_quantity = property(lambda self: abs(self.quantity))
SecurityHolding.average_price_ = SecurityHolding.average_price if hasattr(SecurityHolding, "average_price") else None
Portfolio.total_unrealized_profit = property(lambda self: sum(h.unrealized_profit for h in self.values()))
Portfolio.total_absolute_holdings_cost = property(lambda self: sum(abs(h.holdings_cost) for h in self.values()))
Portfolio.total_margin_used = property(lambda self: 0.5 * self.total_holdings_value)
Portfolio.get_buying_power = lambda self, *a, **k: 2.0 * self.total_portfolio_value - self.total_holdings_value
Portfolio.keys_ = dict.keys


class _Exchange:
    exchange_open = True
    ExchangeOpen = True

    def date_is_open(self, *a, **k) -> bool:
        """Always True: only trading sessions are delivered."""
        return True

    DateIsOpen = date_is_open


Security.holdings = property(lambda self: getattr(self, "_holding", None) or SecurityHolding(self.symbol))
Security.is_tradable = property(lambda self: not getattr(self, "_custom_type", None))
Security.exchange = property(lambda self: _Exchange())
Security.ask_price = Security.bid_price = property(lambda self: self.price)
Security.is_delisted = False
Security.fundamentals = None

Transactions.get_orders = lambda self, *a, **k: list(self._algo._ql_tickets.values())
Transactions.get_order_by_id = lambda self, order_id: self._algo._ql_tickets.get(order_id)
Transactions.cancel_order = lambda self, order_id, *a, **k: (self._algo._ql_tickets[order_id].cancel()
                                                           if order_id in self._algo._ql_tickets else False)
Transactions.orders_count = property(lambda self: len(self._algo._ql_tickets))
OrderEvent.quantity = property(lambda self: self.fill_quantity)
OrderEvent.absolute_fill_quantity = property(lambda self: abs(self.fill_quantity))
OrderEvent.order_fee = property(lambda self: 0.0)

_orig_slice_init = Slice.__init__


def _slice_init(self, time, bars):
    _orig_slice_init(self, time, bars)
    # prices are split- and dividend-adjusted, so these corporate-action collections are always empty
    self.splits, self.dividends, self.delistings, self.symbol_changed_events = (_SymbolDict(), _SymbolDict(),
                                                                                _SymbolDict(), _SymbolDict())
    self.quote_bars, self.ticks = _SymbolDict(), _SymbolDict()


Slice.__init__ = _slice_init
Slice.has_data = property(lambda self: len(self._b) > 0)

# both spellings on every object strategy code touches
for _cls in (QCAlgorithm, Security, SecurityHolding, Portfolio, Slice, TradeBar, OrderTicket, OrderEvent, Indicator,
             IndicatorDataPoint, RollingWindow, Insight, Fundamental, PortfolioTarget, ObjectStore, Transactions, Schedule,
             DateRules, TimeRules, SecurityChanges, _Group, TradeBarConsolidator, _SubscriptionManager, AlphaModel,
             PortfolioConstructionModel, RiskManagementModel, ExecutionModel, _UniverseHelper, _Settings, _UniverseSettings):
    if "__getattr__" not in _cls.__dict__:
        _cls.__getattr__ = _case_getattr

# ── More of LEAN's indicators (§127) ─────────────────────────────────────────
# Each returns None (the current value stays 0) until it has seen `warm_up_period` inputs, so `is_ready` and the first
# real value coincide. Formulas follow the standard definitions LEAN implements; where LEAN exposes components they are
# attributes (tsi.signal, kst.signal_line, srsi.k / srsi.d, vtx.plus_vortex / vtx.minus_vortex).
class Sum(Indicator):
    """Sum of the last `period` inputs. LEAN's SUM."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"SUM({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return sum(self._w) if len(self._w) == self.period else None


class TriangularMovingAverage(Indicator):
    """Triangular moving average: an SMA of an SMA (periods n/2 and n/2 + 1 when n is even, (n + 1)/2 twice when odd).
    LEAN's TRIMA."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"TRIMA({period})")
        self._args = (period, name)
        p = self.period = self.warm_up_period = int(period)
        a, b = (p // 2, p // 2 + 1) if p % 2 == 0 else ((p + 1) // 2, (p + 1) // 2)
        self._s1, self._s2 = SimpleMovingAverage(a), SimpleMovingAverage(b)

    def _compute(self, value):
        self._s1.update(None, self._x(value))
        if not self._s1.is_ready:
            return None
        self._s2.update(None, self._s1.current.value)
        return self._s2.current.value if self._s2.is_ready else None


class T3MovingAverage(Indicator):
    """Tillson T3: six chained EMAs combined with the volume factor `a` (0.7 by default). LEAN's T3."""
    def __init__(self, period: int, volume_factor: float = 0.7, name: str = ""):
        super().__init__(name or f"T3({period},{volume_factor})")
        self._args = (period, volume_factor, name)
        self.period = int(period)
        self.warm_up_period = 6 * (self.period - 1) + 1
        self._e = [ExponentialMovingAverage(period) for _ in range(6)]
        a = float(volume_factor)
        self._c = (-a ** 3, 3 * a ** 2 + 3 * a ** 3, -6 * a ** 2 - 3 * a - 3 * a ** 3, 1 + 3 * a + a ** 3 + 3 * a ** 2)

    def _compute(self, value):
        v = self._x(value)
        for e in self._e:
            e.update(None, v)
            if not e.is_ready:
                return None
            v = e.current.value
        e3, e4, e5, e6 = (e.current.value for e in self._e[2:])
        c1, c2, c3, c4 = self._c
        return c1 * e6 + c2 * e5 + c3 * e4 + c4 * e3


class MeanAbsoluteDeviation(Indicator):
    """Mean absolute deviation from the window's mean. LEAN's MAD."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MAD({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        m = sum(self._w) / len(self._w)
        return sum(abs(x - m) for x in self._w) / len(self._w)


class LeastSquaresMovingAverage(Indicator):
    """End point of the least-squares line through the last `period` inputs. LEAN's LSMA."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"LSMA({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)
        self.slope, self.intercept = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        self._w.append(self._x(value))
        if len(self._w) < max(self.period, 2):
            return None
        t = np.arange(len(self._w), dtype=float)
        b, a = np.polyfit(t, np.asarray(self._w, dtype=float), 1)
        self.slope, self.intercept = IndicatorDataPoint(None, b), IndicatorDataPoint(None, a)
        return a + b * t[-1]


class ArnaudLegouxMovingAverage(Indicator):
    """ALMA: Gaussian-weighted average centred at `offset` (0.85) of the window, width period / `sigma` (6). LEAN's ALMA."""
    def __init__(self, period: int, sigma: float = 6, offset: float = 0.85, name: str = ""):
        super().__init__(name or f"ALMA({period},{sigma},{offset})")
        self._args = (period, sigma, offset, name)
        self.period = self.warm_up_period = int(period)
        m, s = offset * (self.period - 1), self.period / sigma
        w = np.exp(-((np.arange(self.period) - m) ** 2) / (2 * s * s))
        self._wts = w / w.sum()
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return float(np.dot(self._wts, self._w)) if len(self._w) == self.period else None


class McGinleyDynamic(Indicator):
    """McGinley dynamic: seeded with the SMA of the first `period` inputs, then MD + (x − MD) / (N·(x / MD)⁴). LEAN's MGD."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MGD({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._seed: List[float] = []
        self._v: Optional[float] = None

    def _compute(self, value):
        x = self._x(value)
        if self._v is None:
            self._seed.append(x)
            if len(self._seed) < self.period:
                return None
            self._v = sum(self._seed) / self.period
            return self._v
        if self._v and x:
            self._v = self._v + (x - self._v) / (self.period * (x / self._v) ** 4)
        return self._v


class RateOfChangeRatio(Indicator):
    """x / x `period` inputs ago. LEAN's ROCR."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"ROCR({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._w: deque = deque(maxlen=self.period + 1)

    def _compute(self, value):
        self._w.append(self._x(value))
        return self._w[-1] / self._w[0] if len(self._w) == self.period + 1 and self._w[0] else None


class DetrendedPriceOscillator(Indicator):
    """The input period / 2 + 1 steps ago minus the current SMA(period). LEAN's DPO."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"DPO({period})")
        self._args = (period, name)
        self.period = int(period)
        self._lag = self.period // 2 + 1
        self.warm_up_period = max(self.period, self._lag + 1)
        self._sma = SimpleMovingAverage(self.period)
        self._w: deque = deque(maxlen=self._lag + 1)

    def _compute(self, value):
        x = self._x(value)
        self._w.append(x)
        self._sma.update(None, x)
        return self._w[0] - self._sma.current.value if self.samples >= self.warm_up_period else None


class TrueStrengthIndex(Indicator):
    """TSI = 100 · EMA_short(EMA_long(Δx)) / EMA_short(EMA_long(|Δx|)); `.signal` is its EMA(signal_period). LEAN's TSI."""
    def __init__(self, long_term_period: int = 25, short_term_period: int = 13, signal_period: int = 7, name: str = ""):
        super().__init__(name or f"TSI({long_term_period},{short_term_period})")
        self._args = (long_term_period, short_term_period, signal_period, name)
        self.warm_up_period = int(long_term_period) + int(short_term_period)
        self._l, self._la = ExponentialMovingAverage(long_term_period), ExponentialMovingAverage(long_term_period)
        self._s, self._sa = ExponentialMovingAverage(short_term_period), ExponentialMovingAverage(short_term_period)
        self._sig = ExponentialMovingAverage(signal_period)
        self.signal = IndicatorDataPoint()
        self._prev: Optional[float] = None

    def _compute(self, value):
        x = self._x(value)
        p, self._prev = self._prev, x
        if p is None:
            return None
        self._l.update(None, x - p)
        self._la.update(None, abs(x - p))
        if not self._l.is_ready:
            return None
        self._s.update(None, self._l.current.value)
        self._sa.update(None, self._la.current.value)
        if not self._s.is_ready or not self._sa.current.value:
            return None
        tsi = 100 * self._s.current.value / self._sa.current.value
        self._sig.update(None, tsi)
        if self._sig.is_ready:
            self.signal = IndicatorDataPoint(None, self._sig.current.value)
        return tsi


class KnowSureThing(Indicator):
    """KST: 1·SMA(ROC%₁) + 2·SMA(ROC%₂) + 3·SMA(ROC%₃) + 4·SMA(ROC%₄) (periods 10/15/20/30, smoothing 10/10/10/15);
    `.signal_line` is its SMA(signal_period). LEAN's KST."""
    def __init__(self, roc1_period=10, roc1_ma_period=10, roc2_period=15, roc2_ma_period=10, roc3_period=20,
                 roc3_ma_period=10, roc4_period=30, roc4_ma_period=15, signal_period=9, name: str = ""):
        super().__init__(name or "KST")
        self._args = (roc1_period, roc1_ma_period, roc2_period, roc2_ma_period, roc3_period, roc3_ma_period,
                      roc4_period, roc4_ma_period, signal_period, name)
        pairs = [(roc1_period, roc1_ma_period), (roc2_period, roc2_ma_period), (roc3_period, roc3_ma_period),
                 (roc4_period, roc4_ma_period)]
        self._parts = [(RateOfChange(r), SimpleMovingAverage(m)) for r, m in pairs]
        self.warm_up_period = max(int(r) + int(m) for r, m in pairs)
        self._sig = SimpleMovingAverage(signal_period)
        self.signal_line = IndicatorDataPoint()

    def _compute(self, value):
        x = self._x(value)
        for roc, ma in self._parts:
            roc.update(None, x)
            if roc.is_ready:
                ma.update(None, 100 * roc.current.value)
        if not all(ma.is_ready for _, ma in self._parts):
            return None
        kst = sum((k + 1) * ma.current.value for k, (_, ma) in enumerate(self._parts))
        self._sig.update(None, kst)
        if self._sig.is_ready:
            self.signal_line = IndicatorDataPoint(None, self._sig.current.value)
        return kst


class SharpeRatio(Indicator):
    """(mean one-step return − risk_free_rate) / standard deviation of those returns over `period` steps (per step, not
    annualised; population deviation). LEAN's SR."""
    def __init__(self, period: int, risk_free_rate: float = 0.0, name: str = ""):
        super().__init__(name or f"SR({period})")
        self._args = (period, risk_free_rate, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._rf = float(risk_free_rate)
        self._r: deque = deque(maxlen=self.period)
        self._prev: Optional[float] = None

    def _returns(self, value) -> bool:
        x = self._x(value)
        p, self._prev = self._prev, x
        if p:
            self._r.append(x / p - 1)
        return len(self._r) == self.period

    def _compute(self, value):
        if not self._returns(value):
            return None
        sd = float(np.std(self._r))
        return (float(np.mean(self._r)) - self._rf) / sd if sd else None


class SortinoRatio(SharpeRatio):
    """(mean one-step return − minimum_acceptable_return) / downside deviation √mean(min(r − MAR, 0)²) over `period`
    steps (per step). LEAN's SORTINO."""
    def __init__(self, period: int, minimum_acceptable_return: float = 0.0, name: str = ""):
        super().__init__(period, minimum_acceptable_return, name or f"SORTINO({period})")
        self._args = (period, minimum_acceptable_return, name)

    def _compute(self, value):
        if not self._returns(value):
            return None
        r = np.asarray(self._r) - self._rf
        dd = float(np.sqrt(np.mean(np.minimum(r, 0.0) ** 2)))
        return float(np.mean(r)) / dd if dd else None


class MidPoint(Indicator):
    """(highest + lowest input) / 2 over `period`. LEAN's MIDPOINT."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MIDPOINT({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)

    def _compute(self, value):
        self._w.append(self._x(value))
        return (max(self._w) + min(self._w)) / 2 if len(self._w) == self.period else None


class StochasticRelativeStrengthIndex(Indicator):
    """Stochastic RSI: the stochastic of RSI(rsi_period) over stoch_period, as 0–100; `.k` is its SMA(k_smoothing_period)
    (also the current value) and `.d` the SMA(d_smoothing_period) of k. LEAN's SRSI."""
    def __init__(self, rsi_period: int = 14, stoch_period: int = 14, k_smoothing_period: int = 3,
                 d_smoothing_period: int = 3, moving_average_type=MovingAverageType.SIMPLE, name: str = ""):
        super().__init__(name or f"SRSI({rsi_period},{stoch_period},{k_smoothing_period},{d_smoothing_period})")
        self._args = (rsi_period, stoch_period, k_smoothing_period, d_smoothing_period, moving_average_type, name)
        self._rsi = RelativeStrengthIndex(rsi_period)
        self._w: deque = deque(maxlen=int(stoch_period))
        self._k, self._d = SimpleMovingAverage(k_smoothing_period), SimpleMovingAverage(d_smoothing_period)
        self.warm_up_period = int(rsi_period) + int(stoch_period) + int(k_smoothing_period) + int(d_smoothing_period) - 2
        self.k, self.d = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        self._rsi.update(None, self._x(value))
        if not self._rsi.is_ready:
            return None
        self._w.append(self._rsi.current.value)
        if len(self._w) < self._w.maxlen:
            return None
        hi, lo = max(self._w), min(self._w)
        self._k.update(None, 100 * (self._w[-1] - lo) / (hi - lo) if hi > lo else 0.0)
        if not self._k.is_ready:
            return None
        self.k = IndicatorDataPoint(None, self._k.current.value)
        self._d.update(None, self._k.current.value)
        if not self._d.is_ready:
            return None
        self.d = IndicatorDataPoint(None, self._d.current.value)
        return self._k.current.value


class FisherTransform(_BarIndicator):
    """Ehlers' Fisher transform of the bar's median price (high + low) / 2 normalised over `period`. LEAN's FISH."""
    def __init__(self, period: int = 10, name: str = ""):
        super().__init__(name or f"FISH({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._w: deque = deque(maxlen=self.period)
        self._v = self._f = 0.0

    def _compute(self, value):
        b = self._bar(value)
        mp = (b.high + b.low) / 2
        self._w.append(mp)
        hi, lo = max(self._w), min(self._w)
        x = 0.66 * ((mp - lo) / (hi - lo) - 0.5) + 0.67 * self._v if hi > lo else 0.67 * self._v
        self._v = min(max(x, -0.999), 0.999)
        self._f = 0.5 * math.log((1 + self._v) / (1 - self._v)) + 0.5 * self._f
        return self._f if len(self._w) == self.period else None


class UltimateOscillator(_BarIndicator):
    """100 · (4·A₁ + 2·A₂ + A₃) / 7, Aᵢ = Σ buying pressure / Σ true range over periods 7 / 14 / 28. LEAN's ULTOSC."""
    def __init__(self, period1: int = 7, period2: int = 14, period3: int = 28, name: str = ""):
        super().__init__(name or f"ULTOSC({period1},{period2},{period3})")
        self._args = (period1, period2, period3, name)
        self._p = (int(period1), int(period2), int(period3))
        self.warm_up_period = max(self._p) + 1
        self._bp: deque = deque(maxlen=max(self._p))
        self._tr: deque = deque(maxlen=max(self._p))
        self._prev: Optional[float] = None

    def _compute(self, value):
        b = self._bar(value)
        p, self._prev = self._prev, b.close
        if p is None:
            return None
        lo, hi = min(b.low, p), max(b.high, p)
        self._bp.append(b.close - lo)
        self._tr.append(hi - lo)
        if len(self._tr) < max(self._p):
            return None
        bp, tr = list(self._bp), list(self._tr)
        avg = [sum(bp[-n:]) / sum(tr[-n:]) if sum(tr[-n:]) else 0.0 for n in self._p]
        return 100 * (4 * avg[0] + 2 * avg[1] + avg[2]) / 7


class AccumulationDistribution(_BarIndicator):
    """Accumulation/distribution line: Σ ((close − low) − (high − close)) / (high − low) · volume. LEAN's AD."""
    def __init__(self, name: str = ""):
        super().__init__(name or "AD")
        self._args = (name,)
        self._ad = 0.0

    def _compute(self, value):
        b = self._bar(value)
        if b.high > b.low:
            self._ad += ((b.close - b.low) - (b.high - b.close)) / (b.high - b.low) * b.volume
        return self._ad


class AccumulationDistributionOscillator(_BarIndicator):
    """Chaikin oscillator: EMA(fast) − EMA(slow) of the accumulation/distribution line (3 / 10). LEAN's ADOSC."""
    def __init__(self, fast_period: int = 3, slow_period: int = 10, name: str = ""):
        super().__init__(name or f"ADOSC({fast_period},{slow_period})")
        self._args = (fast_period, slow_period, name)
        self.warm_up_period = max(int(fast_period), int(slow_period))
        self._ad = AccumulationDistribution()
        self._f, self._s = ExponentialMovingAverage(fast_period), ExponentialMovingAverage(slow_period)

    def _compute(self, value):
        self._ad.update(self._bar(value))
        a = self._ad.current.value
        self._f.update(None, a)
        self._s.update(None, a)
        return self._f.current.value - self._s.current.value if self._f.is_ready and self._s.is_ready else None


class ChaikinMoneyFlow(_BarIndicator):
    """Σ money-flow volume / Σ volume over `period`. LEAN's CMF."""
    def __init__(self, period: int = 20, name: str = ""):
        super().__init__(name or f"CMF({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._mfv: deque = deque(maxlen=self.period)
        self._v: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        mfm = ((b.close - b.low) - (b.high - b.close)) / (b.high - b.low) if b.high > b.low else 0.0
        self._mfv.append(mfm * b.volume)
        self._v.append(b.volume)
        if len(self._v) < self.period:
            return None
        return sum(self._mfv) / sum(self._v) if sum(self._v) else 0.0


class BalanceOfPower(_BarIndicator):
    """(close − open) / (high − low). LEAN's BOP."""
    def __init__(self, name: str = ""):
        super().__init__(name or "BOP")
        self._args = (name,)

    def _compute(self, value):
        b = self._bar(value)
        return (b.close - b.open) / (b.high - b.low) if b.high > b.low else 0.0


class AverageDirectionalMovementIndexRating(_BarIndicator):
    """ADXR = (ADX + ADX period − 1 bars ago) / 2. LEAN's ADXR."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"ADXR({period})")
        self._args = (period, name)
        self.period = int(period)
        self._adx = AverageDirectionalIndex(period)
        self._w: deque = deque(maxlen=self.period)
        self.warm_up_period = self._adx.warm_up_period + self.period - 1

    def _compute(self, value):
        self._adx.update(self._bar(value))
        if not self._adx.is_ready:
            return None
        self._w.append(self._adx.current.value)
        return (self._w[-1] + self._w[0]) / 2 if len(self._w) == self.period else None


class MidPrice(_BarIndicator):
    """(highest high + lowest low) / 2 over `period`. LEAN's MIDPRICE."""
    def __init__(self, period: int, name: str = ""):
        super().__init__(name or f"MIDPRICE({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._h: deque = deque(maxlen=self.period)
        self._l: deque = deque(maxlen=self.period)

    def _compute(self, value):
        b = self._bar(value)
        self._h.append(b.high)
        self._l.append(b.low)
        return (max(self._h) + min(self._l)) / 2 if len(self._h) == self.period else None


class ChoppinessIndex(_BarIndicator):
    """100 · log₁₀(Σ true range / (highest high − lowest low)) / log₁₀(period). LEAN's CHOP."""
    def __init__(self, period: int = 14, name: str = ""):
        super().__init__(name or f"CHOP({period})")
        self._args = (period, name)
        self.period = self.warm_up_period = int(period)
        self._tr, self._h, self._l = (deque(maxlen=self.period) for _ in range(3))
        self._prev: Optional[float] = None

    def _compute(self, value):
        b = self._bar(value)
        p, self._prev = self._prev, b.close
        self._tr.append(b.high - b.low if p is None else max(b.high, p) - min(b.low, p))
        self._h.append(b.high)
        self._l.append(b.low)
        rng = max(self._h) - min(self._l)
        if len(self._tr) < self.period or rng <= 0 or self.period < 2:
            return None
        return 100 * math.log10(sum(self._tr) / rng) / math.log10(self.period)


class VortexIndicator(_BarIndicator):
    """VI+ = Σ|high − previous low| / Σ true range and VI− = Σ|low − previous high| / Σ true range over `period`
    (`.plus_vortex`, `.minus_vortex`); the current value is VI+ − VI−. LEAN's VTX."""
    def __init__(self, period: int = 14, name: str = ""):
        super().__init__(name or f"VTX({period})")
        self._args = (period, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._vp, self._vm, self._tr = (deque(maxlen=self.period) for _ in range(3))
        self._prev: Optional[TradeBar] = None
        self.plus_vortex, self.minus_vortex = IndicatorDataPoint(), IndicatorDataPoint()

    def _compute(self, value):
        b = self._bar(value)
        p, self._prev = self._prev, b
        if p is None:
            return None
        self._vp.append(abs(b.high - p.low))
        self._vm.append(abs(b.low - p.high))
        self._tr.append(max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close)))
        if len(self._tr) < self.period or not sum(self._tr):
            return None
        vp, vm = sum(self._vp) / sum(self._tr), sum(self._vm) / sum(self._tr)
        self.plus_vortex, self.minus_vortex = IndicatorDataPoint(b.time, vp), IndicatorDataPoint(b.time, vm)
        return vp - vm


class AwesomeOscillator(_BarIndicator):
    """SMA(fast) − SMA(slow) of the median price (high + low) / 2 (5 / 34). LEAN's AO."""
    def __init__(self, fast_period: int = 5, slow_period: int = 34, moving_average_type=MovingAverageType.SIMPLE,
                 name: str = ""):
        super().__init__(name or f"AO({fast_period},{slow_period})")
        self._args = (fast_period, slow_period, moving_average_type, name)
        self.warm_up_period = max(int(fast_period), int(slow_period))
        self._f, self._s = _ma(moving_average_type, fast_period), _ma(moving_average_type, slow_period)

    def _compute(self, value):
        b = self._bar(value)
        mp = (b.high + b.low) / 2
        self._f.update(None, mp)
        self._s.update(None, mp)
        return self._f.current.value - self._s.current.value if self._f.is_ready and self._s.is_ready else None


class EaseOfMovementValue(_BarIndicator):
    """SMA(period) of (Δ median price) / ((volume / scale) / (high − low)), scale 10,000. LEAN's EMV."""
    def __init__(self, period: int = 1, scale: float = 10000, name: str = ""):
        super().__init__(name or f"EMV({period},{scale})")
        self._args = (period, scale, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._scale = float(scale)
        self._sma = SimpleMovingAverage(self.period)
        self._prev: Optional[float] = None

    def _compute(self, value):
        b = self._bar(value)
        mp = (b.high + b.low) / 2
        p, self._prev = self._prev, mp
        if p is None:
            return None
        box = (b.volume / self._scale) / (b.high - b.low) if b.high > b.low else 0.0
        self._sma.update(None, (mp - p) / box if box else 0.0)
        return self._sma.current.value if self._sma.is_ready else None


class ForceIndex(_BarIndicator):
    """EMA(period) of (close − previous close) · volume. LEAN's FI."""
    def __init__(self, period: int = 13, moving_average_type=MovingAverageType.EXPONENTIAL, name: str = ""):
        super().__init__(name or f"FI({period})")
        self._args = (period, moving_average_type, name)
        self.period = int(period)
        self.warm_up_period = self.period + 1
        self._ma = _ma(moving_average_type, period)
        self._prev: Optional[float] = None

    def _compute(self, value):
        b = self._bar(value)
        p, self._prev = self._prev, b.close
        if p is None:
            return None
        self._ma.update(None, (b.close - p) * b.volume)
        return self._ma.current.value if self._ma.is_ready else None


_MORE_INDICATORS = {
    "sum": Sum, "var": Variance, "trima": TriangularMovingAverage, "t3": T3MovingAverage, "mad": MeanAbsoluteDeviation,
    "lsma": LeastSquaresMovingAverage, "alma": ArnaudLegouxMovingAverage, "mgd": McGinleyDynamic,
    "rocr": RateOfChangeRatio, "dpo": DetrendedPriceOscillator, "tsi": TrueStrengthIndex, "kst": KnowSureThing,
    "sr": SharpeRatio, "sortino": SortinoRatio, "midpoint": MidPoint, "srsi": StochasticRelativeStrengthIndex,
    "fish": FisherTransform, "ultosc": UltimateOscillator, "ad": AccumulationDistribution,
    "adosc": AccumulationDistributionOscillator, "cmf": ChaikinMoneyFlow, "bop": BalanceOfPower,
    "adxr": AverageDirectionalMovementIndexRating, "midprice": MidPrice, "chop": ChoppinessIndex,
    "vtx": VortexIndicator, "ao": AwesomeOscillator, "emv": EaseOfMovementValue, "fi": ForceIndex}
for _n, _c in _MORE_INDICATORS.items():
    setattr(QCAlgorithm, _n, _helper(_c))
# value indicators also take LEAN's selector argument (e.g. Field.HIGH); bar indicators read the whole bar
_MORE_VALUE_HELPERS = tuple(n for n, c in _MORE_INDICATORS.items() if not getattr(c, "needs_bars", False))
NAMES.update({c.__name__: c for c in _MORE_INDICATORS.values()})


NAMES.update({k: v for k, v in globals().items() if k in (
    "LinearWeightedMovingAverage", "HullMovingAverage", "DoubleExponentialMovingAverage", "TripleExponentialMovingAverage",
    "KaufmanAdaptiveMovingAverage", "Trix", "AbsolutePriceOscillator", "PercentagePriceOscillator",
    "Variance", "ChandeMomentumOscillator", "LogReturn", "Delay", "Identity", "TrueRange", "NormalizedAverageTrueRange",
    "CommodityChannelIndex", "Stochastic", "WilliamsPercentR", "AroonOscillator", "DonchianChannel", "KeltnerChannels",
    "OnBalanceVolume", "VolumeWeightedAveragePriceIndicator", "MoneyFlowIndex", "ParabolicStopAndReverse", "Beta",
    "IndicatorExtensions", "Indicator", "PythonIndicator")})
NAMES["PythonIndicator"] = Indicator                     # custom indicators: subclass and implement update / _compute
NAMES["QCAlgorithmFramework"] = QCAlgorithm


class UpdateOrderFields:
    """ticket.update(UpdateOrderFields(stop_price=…, limit_price=…, quantity=…, tag=…)) — LEAN's order update."""

    def __init__(self, quantity=None, limit_price=None, stop_price=None, trigger_price=None, trailing_amount=None, tag=None,
                 **k):
        self.quantity = k.get("Quantity", quantity)
        self.limit_price = k.get("LimitPrice", limit_price)
        self.stop_price = k.get("StopPrice", stop_price)
        self.trailing_amount = k.get("TrailingAmount", trailing_amount)
        self.tag = k.get("Tag", tag)

    def __setattr__(self, name, value):                 # fields.LimitPrice = 101 works too
        object.__setattr__(self, _snake(name) if any(c.isupper() for c in name) else name, value)


def _ticket_update(self, fields: UpdateOrderFields):
    """Cancel-and-replace the working order with the new prices / quantity (the ticket keeps its id)."""
    if self.status not in (OrderStatus.SUBMITTED, OrderStatus.PARTIALLY_FILLED):
        return _Response(False, "the order is no longer open")
    algo = self._algo
    q = float(fields.quantity) if fields.quantity is not None else self.quantity
    price = fields.stop_price if fields.stop_price is not None else (
        fields.limit_price if self.order_type == OrderType.LIMIT and fields.limit_price is not None else self.prices.get("price"))
    limit = fields.limit_price if self.order_type == OrderType.STOP_LIMIT and fields.limit_price is not None else self.prices.get("limit")
    trail = fields.trailing_amount if fields.trailing_amount is not None else self.prices.get("trail")
    kind = {OrderType.LIMIT: "limit", OrderType.STOP_MARKET: "stop", OrderType.STOP_LIMIT: "stop_limit",
            OrderType.TRAILING_STOP: "trailing"}.get(self.order_type)
    if kind is None:
        return _Response(False, "market orders fill at the next open and cannot be updated")
    ids = [oid for oid, tk in algo._ql_tickets.items() if tk is self]
    for oid in ids:
        algo._ql_ctx.cancel_order(oid)
    rem = q - self.quantity_filled
    new_id = algo._ql_ctx.order_shares(_sym(self.symbol), rem, kind, price=price, limit=limit, trail=trail)
    algo._ql_tickets[new_id] = self
    self.quantity = q
    self.prices.update({k_: v for k_, v in (("price", price), ("limit", limit), ("trail", trail)) if v is not None})
    if fields.tag is not None:
        self.tag = fields.tag
    algo._ql_emit(OrderEvent(self.order_id, self.symbol, algo.time, OrderStatus.UPDATE_SUBMITTED, message=self.tag))
    return _Response(True, "")


class _Response:
    def __init__(self, ok: bool, message: str):
        self.is_success, self.error_message = ok, message
        self.IsSuccess, self.ErrorMessage = ok, message


OrderTicket.update = _ticket_update
OrderTicket.update_stop_price = lambda self, p, tag=None: self.update(UpdateOrderFields(stop_price=p, tag=tag))
OrderTicket.update_limit_price = lambda self, p, tag=None: self.update(UpdateOrderFields(limit_price=p, tag=tag))
OrderTicket.update_quantity = lambda self, q, tag=None: self.update(UpdateOrderFields(quantity=q, tag=tag))
OrderTicket.get = lambda self, field, *a: {"stop_price": self.prices.get("price"), "limit_price": self.prices.get("limit")}.get(
    _snake(str(field)), None)
NAMES["UpdateOrderFields"] = UpdateOrderFields
NAMES["OrderField"] = type("OrderField", (), {"STOP_PRICE": "stop_price", "LIMIT_PRICE": "limit_price",
                                              "StopPrice": "stop_price", "LimitPrice": "limit_price"})


# custom-data plumbing names used inside PythonData subclasses (get_source / reader are never called — the uploaded CSV
# is the data — but the class body must still import cleanly)
class SubscriptionDataSource:
    """LEAN custom-data source description. Accepted for compatibility."""
    def __init__(self, source=None, transport=None, format=None, *a, **k):
        self.source, self.transport, self.format = source, transport, format


class SubscriptionTransportMedium(_Enum):
    """LEAN custom-data transport. Accepted for compatibility."""
    LOCAL_FILE, REMOTE_FILE, REST, STREAMING, OBJECT_STORE = "local", "remote", "rest", "streaming", "object_store"
    LocalFile, RemoteFile, Rest, Streaming, ObjectStore = LOCAL_FILE, REMOTE_FILE, REST, STREAMING, OBJECT_STORE


class FileFormat(_Enum):
    """LEAN custom-data file format. Accepted for compatibility."""
    CSV, UNFOLDING_COLLECTION, ZIP_ENTRY_NAME, INDEX = "csv", "unfolding", "zip", "index"
    Csv, UnfoldingCollection, ZipEntryName, Index = CSV, UNFOLDING_COLLECTION, ZIP_ENTRY_NAME, INDEX


NAMES.update({"SubscriptionDataSource": SubscriptionDataSource, "SubscriptionTransportMedium": SubscriptionTransportMedium,
              "FileFormat": FileFormat})


UNSUPPORTED.pop("train", None)
APPROXIMATED["train"] = "runs the function immediately (no background training in a backtest)"


def _alias_both_spellings(cls) -> None:
    """Class-level aliases (Symbol.Create / Symbol.create, Insight.Price / Insight.price, constants): what instance
    __getattr__ cannot cover, because it is reached through the class itself."""
    for name, val in list(cls.__dict__.items()):
        if name.startswith("_") or isinstance(val, property):
            continue                                       # properties: instance __getattr__ covers them (no setter clash)
        alts = {_snake(name)} if any(ch.isupper() for ch in name) else {_pascal(name)}
        for alt in alts:
            if alt and alt != name and alt not in cls.__dict__ and not any(alt in b.__dict__ for b in cls.__mro__[1:]):
                try:
                    setattr(cls, alt, val)
                except (AttributeError, TypeError):
                    pass


for _cls in {v for v in list(globals().values()) if isinstance(v, type) and v.__module__ == __name__}:
    _alias_both_spellings(_cls)



# ── C# collections: Keys / Values / Count are properties, and iterating yields key–value pairs ─────────
class _KVP(str):
    """What iterating Portfolio / Securities / a Slice yields: the ticker (a str, so `symbol in …`, dict lookups and
    printing work as before) that also carries LEAN's KeyValuePair fields — kvp.Key, kvp.Value."""

    def __new__(cls, key, value):
        o = str.__new__(cls, str(key))
        o.key = o.Key = Symbol(str(key))
        o.value = o.Value = value
        return o


def _dict_like(cls, getter):
    cls.Keys = property(lambda self: [Symbol(k) for k in dict.keys(self)] if issubclass(cls, dict) else list(self.keys()))
    cls.Values = property(lambda self: list(dict.values(self)) if issubclass(cls, dict) else list(self.values()))
    cls.Count = property(lambda self: len(self))
    cls.count = property(lambda self: len(self)) if "count" not in cls.__dict__ else cls.__dict__["count"]


for _c in (_SymbolDict, Portfolio):
    _dict_like(_c, None)
    _c.__iter__ = lambda self: iter([_KVP(k, dict.__getitem__(self, k)) for k in dict.keys(self)])

Slice.Keys = property(lambda self: self.keys())
Slice.Values = property(lambda self: self.values())
Slice.Count = property(lambda self: len(self))
Slice.__iter__ = lambda self: iter([_KVP(b.symbol, b) for b in self._b.values()])
ObjectStore.Keys = property(lambda self: list(self._d))


# ── label enums: every LEAN member works (unknown ones pass through as their name) ──────────────────────
class _PassThroughMeta(type):
    """Market.COINBASE, BrokerageName.KRAKEN, TimeZones.TOKYO …: these only label things on daily data, so any member
    LEAN
    has resolves (to its lower-case name) instead of stopping the algorithm."""

    def __getattr__(cls, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return _snake(name)


class _FutureGroup(type):
    """Futures.<Group>.<NAME>: resolves any LEAN name to its root ('ES'); an unknown name stays as written and add_future
    says which contracts exist."""
    def __getattr__(cls, name):
        if name.startswith("_"):
            raise AttributeError(name)
        fut_mod = _fut()
        return fut_mod.QC_NAMES.get(name.replace("_", "").upper(), name)


class Futures:
    """LEAN's Futures.* names (continuous front months on free data — api/quant/futures.py)."""
    class Indices(metaclass=_FutureGroup): pass
    class Metals(metaclass=_FutureGroup): pass
    class Energies(metaclass=_FutureGroup): pass
    Energy = Energies
    class Financials(metaclass=_FutureGroup): pass
    class Grains(metaclass=_FutureGroup): pass
    class Currencies(metaclass=_FutureGroup): pass


class Market(_Enum, metaclass=_PassThroughMeta):
    """LEAN's market names (USA, Oanda …). Accepted for compatibility."""
    USA, OANDA, FXCM, DUKASCOPY, BITFINEX, GDAX, COINBASE, BINANCE, BINANCE_US, KRAKEN, BYBIT, BITSTAMP = (
        "usa", "oanda", "fxcm", "dukascopy", "bitfinex", "coinbase", "coinbase", "binance", "binanceus", "kraken", "bybit",
        "bitstamp")
    CME, CBOT, NYMEX, COMEX, ICE, CFE, CBOE, NASDAQ, NYSE, INDIA, NSE, SGX, HKFE, EUREX, OSE, JAPAN, FTX, INTERACTIVE_BROKERS = (
        "cme", "cbot", "nymex", "comex", "ice", "cfe", "cboe", "nasdaq", "nyse", "india", "nse", "sgx", "hkfe", "eurex",
        "ose", "japan", "ftx", "interactivebrokers")


class BrokerageName(_Enum, metaclass=_PassThroughMeta):
    """LEAN's brokerage names. Accepted for compatibility; the Code Lab's cost model applies."""
    DEFAULT, INTERACTIVE_BROKERS_BROKERAGE, ALPACA, TRADIER_BROKERAGE, QUANTCONNECT_BROKERAGE = (
        "default", "ibkr", "alpaca", "tradier", "default")
    COINBASE, GDAX, BINANCE, BINANCE_US, KRAKEN, BITFINEX, BYBIT, OANDA_BROKERAGE, FXCM_BROKERAGE, TD_AMERITRADE, CHARLES_SCHWAB = (
        "coinbase", "coinbase", "binance", "binanceus", "kraken", "bitfinex", "bybit", "oanda", "fxcm", "tdameritrade",
        "schwab")


class SecurityType(_Enum, metaclass=_PassThroughMeta):
    """LEAN's security types (EQUITY, FOREX, CRYPTO …)."""
    EQUITY, FOREX, CRYPTO, CRYPTO_FUTURE, CFD, INDEX, OPTION, FUTURE, FUTURE_OPTION, INDEX_OPTION, BASE = (
        "equity", "forex", "crypto", "cryptofuture", "cfd", "index", "option", "future", "futureoption", "indexoption", "base")


class DataNormalizationMode(_Enum, metaclass=_PassThroughMeta):
    """LEAN's price normalisation modes. Accepted for compatibility; prices are always split- and dividend-adjusted."""
    ADJUSTED, RAW, SPLIT_ADJUSTED, TOTAL_RETURN, FORWARD_PANAMA_CANAL, BACKWARDS_RATIO = (
        "adjusted", "raw", "split_adjusted", "total_return", "forward_panama_canal", "backwards_ratio")


class TimeZones(_Enum, metaclass=_PassThroughMeta):
    """LEAN's time-zone names. Accepted for compatibility."""
    NEW_YORK, UTC, CHICAGO, LONDON, TOKYO, HONG_KONG, SINGAPORE, SYDNEY, FRANKFURT, PARIS, ZURICH, TORONTO, KOLKATA = (
        "America/New_York", "UTC", "America/Chicago", "Europe/London", "Asia/Tokyo", "Asia/Hong_Kong", "Asia/Singapore",
        "Australia/Sydney", "Europe/Berlin", "Europe/Paris", "Europe/Zurich", "America/Toronto", "Asia/Kolkata")


class OptionRight(_Enum, metaclass=_PassThroughMeta):
    """Option right: CALL or PUT."""
    CALL, PUT = "call", "put"


class OptionStyle(_Enum, metaclass=_PassThroughMeta):
    """Option style: AMERICAN or EUROPEAN."""
    AMERICAN, EUROPEAN = "american", "european"


class Field:
    """Indicator input selectors: self.sma(symbol, 20, Resolution.DAILY, Field.HIGH)."""
    OPEN = staticmethod(lambda b: b.open)
    HIGH = staticmethod(lambda b: b.high)
    LOW = staticmethod(lambda b: b.low)
    CLOSE = VALUE = staticmethod(lambda b: b.close)
    VOLUME = staticmethod(lambda b: b.volume)
    AVERAGE = staticmethod(lambda b: (b.open + b.high + b.low + b.close) / 4)
    MEDIAN = staticmethod(lambda b: (b.high + b.low) / 2)
    TYPICAL_PRICE = staticmethod(lambda b: (b.high + b.low + b.close) / 3)
    WEIGHTED_CLOSE = staticmethod(lambda b: (b.high + b.low + 2 * b.close) / 4)
    SEVEN_BAR = SDEV = None


for _cls in (Market, BrokerageName, SecurityType, DataNormalizationMode, TimeZones, OptionRight, OptionStyle, Field):
    _alias_both_spellings(_cls)
for _n in ("Open", "High", "Low", "Close", "Value", "Volume", "Average", "Median", "TypicalPrice", "WeightedClose"):
    setattr(Field, _n, getattr(Field, _snake(_n).upper()))
NAMES.update({"Futures": Futures, "Market": Market, "BrokerageName": BrokerageName, "SecurityType": SecurityType,
              "DataNormalizationMode": DataNormalizationMode, "TimeZones": TimeZones, "OptionRight": OptionRight,
              "OptionStyle": OptionStyle, "Field": Field})

# ── indicator selectors: a callable (Field.HIGH, lambda bar: …) after the period feeds that value, not the close ──
_SELECTOR_HELPERS = ("v", "wwma", "sma", "ema", "rsi", "bb", "macd", "roc", "rocp", "momp", "mom", "max", "min", "std", "wma", "lwma",
                     "hma", "dema", "tema", "kama", "trix", "apo", "ppo", "cmo", "logr", "delay", "identity") + _MORE_VALUE_HELPERS


def _with_selector(fn):
    def wrapped(self, symbol, *a, **k):
        sel = k.pop("selector", None)
        rest = []
        for x in a:
            if sel is None and callable(x) and not isinstance(x, type) and not isinstance(x, str):
                sel = x
            else:
                rest.append(x)
        ind = fn(self, symbol, *rest, **k)
        if sel is not None:
            ind._selector = sel
        return ind
    wrapped.__doc__ = fn.__doc__
    return wrapped


for _n in _SELECTOR_HELPERS:
    if _n in QCAlgorithm.__dict__:
        setattr(QCAlgorithm, _n, _with_selector(QCAlgorithm.__dict__[_n]))
        setattr(QCAlgorithm, _n.upper(), getattr(QCAlgorithm, _n))


# ── C# generics: RollingWindow[float](10), RollingWindow[TradeBar](5), List[Symbol](), Dictionary[Symbol, float]() …
# Python has no type parameters at run time, so the [T] part is accepted and ignored on every class the layer provides.
class _NetList(list):
    """System.Collections.Generic.List[T]: a Python list that also answers Add / Count / Contains / Remove …"""
    Add = list.append
    AddRange = list.extend
    Contains = list.__contains__
    IndexOf = list.index
    Insert = list.insert
    Clear = list.clear
    Reverse = list.reverse
    Count = property(len)

    def Remove(self, x) -> bool:
        """Remove the first occurrence; False when absent (.NET List.Remove)."""
        if x in self:
            self.remove(x)
            return True
        return False

    def RemoveAt(self, i) -> None:
        """Remove the item at an index."""
        del self[i]

    def Sort(self, key=None) -> None:
        """Sort in place."""
        self.sort(key=key)

    def ToArray(self):
        """A copy as a list."""
        return list(self)

    def ToList(self):
        """A copy as a list."""
        return _NetList(self)


class Dictionary(dict):
    """System.Collections.Generic.Dictionary[K, V]: a Python dict with Add / ContainsKey / TryGetValue / Keys / Values
    …
    """
    def Add(self, k, v) -> None:
        """Add a key (.NET Dictionary.Add)."""
        if k in self:
            raise KeyError(f"An item with the same key has already been added: {k}")
        self[k] = v

    ContainsKey = dict.__contains__
    Clear = dict.clear
    Count = property(len)
    Keys = property(lambda self: list(self.keys()))
    Values = property(lambda self: list(self.values()))

    def ContainsValue(self, v) -> bool:
        """Whether a value is present."""
        return v in self.values()

    def Remove(self, k) -> bool:
        """Remove a key; False when absent."""
        return self.pop(k, _MISSING) is not _MISSING

    def TryGetValue(self, k, default=None):
        """Python form of C#'s out parameter: returns (found, value)."""
        return (True, self[k]) if k in self else (False, default)


_MISSING = object()


class HashSet(set):
    """A .NET-style HashSet over Python's set."""
    Add = set.add
    Contains = set.__contains__
    Clear = set.clear
    Count = property(len)
    UnionWith = set.update
    IntersectWith = set.intersection_update
    ExceptWith = set.difference_update

    def Remove(self, x) -> bool:
        """Remove an item; False when absent."""
        if x in self:
            self.discard(x)
            return True
        return False


def _generic(cls, _params):
    return cls


for _v in list(NAMES.values()) + [_NetList, Dictionary, HashSet]:
    if isinstance(_v, type) and _v.__module__ == __name__ and "__class_getitem__" not in _v.__dict__:
        try:
            _v.__class_getitem__ = classmethod(_generic)
        except (TypeError, AttributeError):
            pass
NAMES.update({"List": _NetList, "Dictionary": Dictionary, "HashSet": HashSet})


# ── history(): every LEAN call form, plus history[TradeBar](…) → TradeBar objects ───────────────────────────────
_RESOLUTIONS = {"tick", "second", "minute", "hour", "daily"}


def _is_number(x) -> bool:
    return isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, bool)


def _as_ts(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize(None) if t.tzinfo is not None else t


class _HistoryMethod:
    """self.history(...) → DataFrame; self.history[TradeBar](...) → a list of TradeBar, oldest first."""
    def __init__(self, fn):
        self.fn = fn

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        fn = self.fn

        class Bound:
            def __call__(_, *a, **k):
                return fn(obj, *a, **k)

            def __getitem__(_, _type):
                def bars(*a, **k):
                    df = fn(obj, *a, **k)
                    return [TradeBar(Symbol(sym), t.to_pydatetime(), r.open, r.high, r.low, r.close, r.volume)
                            for (sym, t), r in df.iterrows()] if len(df) else []
                return bars
        return Bound()


QCAlgorithm.history = QCAlgorithm.History = _HistoryMethod(QCAlgorithm.__dict__["history"])


# ── custom data sources: what each PythonData class's own get_source returns over the backtest (for real LEAN, which
# reads them; the files are fetched by the platform because LEAN's container has no network) ────────────────────────
class _DiscoverConfig:
    def __init__(self, ticker: str):
        self.symbol = self.Symbol = Symbol(ticker)
        self.resolution = self.Resolution = Resolution.DAILY
        self.market = self.Market = "usa"
        self.is_custom_data = self.IsCustomData = True
        self.time_zone = self.TimeZone = "America/New_York"
        self.type = self.Type = None


def _user_method(inst, *names):
    for k in type(inst).__mro__:
        if k is PythonData or k is object:
            break
        for n in names:
            if n in k.__dict__:
                return getattr(inst, n)
    return None


def _custom_sources(algo, start, end) -> List[Dict[str, Any]]:
    out = []
    lo = pd.Timestamp(start or "2010-01-01")
    hi = pd.Timestamp(end) if end else pd.Timestamp.today().normalize()
    dates = sorted({lo, hi, *pd.date_range(lo, hi, freq="MS")})
    for name, sec in getattr(algo, "_ql_custom", {}).items():
        cls = getattr(sec, "_custom_type", None)
        rec = {"ticker": name, "class": getattr(cls, "__name__", None), "sources": [], "error": None}
        out.append(rec)
        if not isinstance(cls, type) or cls is PythonData:
            continue
        try:
            inst = cls()
            gs = _user_method(inst, "get_source", "GetSource")
            if gs is None:
                rec["error"] = "no get_source"
                continue
            seen = {}
            for d in dates:
                src = gs(_DiscoverConfig(name), d.to_pydatetime(), False)
                if src is None:
                    continue
                url = str(getattr(src, "source", getattr(src, "Source", src)))
                seen[url] = str(getattr(src, "transport", getattr(src, "TransportMedium", "")) or "")
                if len(seen) > 40:
                    rec["error"] = "get_source returns a different file for each date (over 40): not supported"
                    break
            rec["sources"] = [{"url": u, "transport": t} for u, t in seen.items()]
        except Exception as e:                                                # noqa: BLE001
            rec["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    return out


# ── last: every PascalCase / UPPER twin of a QCAlgorithm method is the same object as its snake_case name. Twins bound in
# the class body go stale when the snake_case method is replaced later in this file (SetStartDate kept the no-op) ──
def _sync_twins(cls) -> None:
    import inspect
    for n in [x for x in dir(cls) if not x.startswith("_") and x == x.lower()]:
        raw = inspect.getattr_static(cls, n)
        for twin in {_pascal(n), n.upper()} - {n}:
            if hasattr(cls, twin) and inspect.getattr_static(cls, twin) is not raw:
                setattr(cls, twin, raw)


_sync_twins(QCAlgorithm)


# ── research notebook (QuantConnect's QuantBook) ─────────────────────────────
class QuantBook:
    """The research notebook's handle on the platform's data (QuantConnect's QuantBook), in a notebook cell:

        qb = QuantBook()
        spy = qb.add_equity("SPY").symbol
        df = qb.history(spy, 252)                       # MultiIndex (symbol, time): open, high, low, close, volume
        qb.chart("SPY close", df.loc["SPY"]["close"])

    Prices are split- and dividend-adjusted, daily (hourly when a cell adds a security with Resolution.HOUR). The
    notebook loads the securities its cells add before running them, so add_* must name its ticker literally."""
    _DATA = None                                   # codelab.Data for this notebook run (set by the sandbox child)
    _CHARTS: List[Dict[str, Any]] = []

    def __init__(self, *a, **k):
        if QuantBook._DATA is None:
            raise RuntimeError("QuantBook has no data: add a security with a literal ticker, e.g. qb.add_equity(\"SPY\").")
        self._data = QuantBook._DATA
        self.securities: Dict[str, Security] = {}
        self.time = self._data.close.index[-1].to_pydatetime()

    def _add(self, t: str, resolution=None) -> Security:
        if t not in self._data.close.columns:
            raise ValueError(f"{t}: not loaded — add it with a literal ticker so the notebook can load it before running.")
        sec = self.securities.get(t) or Security(t, resolution or Resolution.DAILY)
        c = self._data.close[t].dropna()
        if len(c):
            sec.price = sec.close = float(c.iloc[-1])
        self.securities[t] = sec
        return sec

    def add_equity(self, ticker, resolution=None, *a, **k) -> Security:
        return self._add(_sym(ticker), resolution)

    def add_forex(self, ticker, resolution=None, *a, **k) -> Security:
        t = _sym(ticker)
        return self._add(t if t.endswith("=X") else f"{t}=X", resolution)

    def add_crypto(self, ticker, resolution=None, *a, **k) -> Security:
        return self._add(crypto_yahoo(_sym(ticker))[0], resolution)

    def add_future(self, ticker, resolution=None, *a, **k) -> Security:
        fut_mod = _fut()
        sec = self._add(fut_mod.yahoo(ticker), resolution)
        sec.mapped = sec.Mapped = sec.symbol
        return sec

    def symbol(self, ticker) -> Symbol:
        return Symbol(_sym(ticker))

    def history(self, symbols, *args, resolution=None, periods=None, start=None, end=None, **k) -> pd.DataFrame:
        """LEAN forms: history(symbols, n), history(symbols, timedelta), history(symbols, start, end), and the keywords
        periods / start / end. Rows (symbol, time); columns open, high, low, close, volume."""
        syms = [_sym(s) for s in (symbols if isinstance(symbols, (list, tuple, set)) else [symbols])]
        args = [a for a in args if a not in (Resolution.DAILY, Resolution.HOUR, Resolution.MINUTE, Resolution.SECOND,
                                             Resolution.TICK)]
        if args:
            if isinstance(args[0], (int, np.integer)):
                periods = int(args[0])
            elif isinstance(args[0], timedelta):
                start = self._data.close.index[-1] - args[0]
            else:
                start = args[0]
                end = args[1] if len(args) > 1 else end
        d = self._data
        out = []
        for t in syms:
            if t not in d.close.columns:
                raise ValueError(f"{t}: not loaded — add it first (qb.add_equity(\"{t}\")).")
            obs = d.observed[t] if t in d.observed.columns else d.close[t].notna()
            f = pd.DataFrame({"open": d.open[t], "high": d.high[t], "low": d.low[t], "close": d.close[t],
                              "volume": d.volume[t]})[obs.to_numpy()]
            if start is not None:
                f = f[f.index >= pd.Timestamp(start)]
            if end is not None:
                f = f[f.index <= pd.Timestamp(end)]
            if periods is not None:
                f = f.iloc[-int(periods):]
            f.index = pd.MultiIndex.from_product([[t], f.index], names=["symbol", "time"])
            out.append(f)
        return pd.concat(out) if out else pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

    def indicator(self, indicator, symbol, *args, resolution=None, selector=None, **k) -> pd.DataFrame:
        """LEAN's qb.indicator(indicator, symbol, n | timedelta | start, end): the indicator fed with every loaded bar
        up to the end (so its warm-up is real) and its ready values over the requested window — one column named after
        the indicator, plus one per component for composite indicators (Bollinger bands, MACD signal …)."""
        t = _sym(symbol)
        d = self._data
        if t not in d.close.columns:
            raise ValueError(f"{t}: not loaded — add it first (qb.add_equity(\"{t}\")).")
        full = self.history(t)
        f = full.loc[t] if len(full) else full
        args = [a for a in args if a not in (Resolution.DAILY, Resolution.HOUR, Resolution.MINUTE, Resolution.SECOND,
                                             Resolution.TICK)]
        periods = start = end = None
        if args:
            if isinstance(args[0], (int, np.integer)):
                periods = int(args[0])
            elif isinstance(args[0], timedelta):
                start = d.close.index[-1] - args[0]
            else:
                start, end = args[0], (args[1] if len(args) > 1 else None)
        name = _snake(type(indicator).__name__)
        def parts():                       # sub-indicators and value components (re-read: some are replaced each update)
            out = {}
            for a, v in vars(indicator).items():
                if a.startswith("_") or a in ("current", "updated") or v is indicator:
                    continue
                if isinstance(v, Indicator):
                    out[_snake(a)] = v.current.value
                elif isinstance(v, IndicatorDataPoint):
                    out[_snake(a)] = v.value
            return out
        rows = []
        for ts, r in f.iterrows():
            if end is not None and ts > pd.Timestamp(end):
                break
            bar = TradeBar(Symbol(t), ts.to_pydatetime(), r["open"], r["high"], r["low"], r["close"], r["volume"])
            indicator.update(bar if selector is None else IndicatorDataPoint(ts.to_pydatetime(), float(selector(bar))))
            if indicator.is_ready:
                row = {"time": ts, name: indicator.current.value}
                row.update(parts())
                rows.append(row)
        out = pd.DataFrame(rows).set_index("time") if rows else pd.DataFrame(columns=[name])
        if start is not None:
            out = out[out.index >= pd.Timestamp(start)]
        if periods is not None:
            out = out.iloc[-periods:]
        return out

    def chart(self, name: str, values) -> None:
        """Plot a Series (or each column of a DataFrame) against its index in the notebook's output."""
        s = values.to_frame(name) if isinstance(values, pd.Series) else pd.DataFrame(values)
        s = s.dropna(how="all").iloc[-2000:]
        QuantBook._CHARTS.append({"name": str(name), "series": {str(c): [[str(i)[:19], None if pd.isna(v) else float(v)]
                                                                         for i, v in s[c].items()] for c in s.columns}})

    AddEquity, AddForex, AddCrypto, AddFuture, History, Symbol, Chart, Indicator = (
        add_equity, add_forex, add_crypto, add_future, history, symbol, chart, indicator)


NAMES["QuantBook"] = QuantBook
QuantBook.__class_getitem__ = classmethod(_generic)        # defined after the generics loop above
