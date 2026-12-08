"""
Interactive Brokers link — READ-ONLY, per fund (e.g. BIFS's IBKR education account).

Two official routes, configured in .env by the fund (never entered through the app):

  Flex Web Service (statements, T+1)   IBKR_<FUND>_FLEX_TOKEN, IBKR_<FUND>_FLEX_QUERY_ID
      A Flex Query (Account Management → Reports → Flex Queries) with Open Positions, Trades and Cash Report
      sections, XML format; a Flex Web Service token (Reports → Settings → Flex Web Service). Daily statements —
      the broker-side record for reconciliation.
  Client Portal Gateway (live)          IBKR_GATEWAY_URL (default https://localhost:5000), IBKR_<FUND>_ACCOUNT_ID
      IBKR's gateway, run on this machine; the account holder signs in to it in their own browser. Positions and
      balances live while the session lasts.

The account is pinned per fund (IBKR_<FUND>_ACCOUNT_ID): data from any other account is refused, so two funds can
never mix. Nothing here places, modifies or cancels orders — routing would need separate, explicit authorisation.
<FUND> is the fund id in upper case (BIFS, MAIN).
"""
from __future__ import annotations

import logging
import os
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)
FLEX_BASE = os.getenv("IBKR_FLEX_BASE", "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService")

# IBKR listing exchange → Yahoo suffix (the platform's ticker convention)
EXCHANGE_SUFFIX = {"LSE": ".L", "LSEETF": ".L", "LSEIOB1": ".L", "IBIS": ".DE", "XETRA": ".DE", "FWB": ".F", "AEB": ".AS",
                   "SBF": ".PA", "BVME": ".MI", "BM": ".MC", "EBS": ".SW", "TSE": ".T", "SEHK": ".HK", "ASX": ".AX",
                   "TSEJ": ".T", "SGX": ".SI", "TSX": ".TO", "VENTURE": ".V", "OSE": ".OL", "SFB": ".ST", "KFB": ".CO",
                   "VSE": ".VI", "ENEXT.BE": ".BR", "IBIS2": ".DE"}
US_EXCHANGES = {"NYSE", "NASDAQ", "ARCA", "AMEX", "BATS", "ISLAND", "NYSEARCA", "PINK", "IEX", "SMART"}


def _env(fund: str, key: str) -> Optional[str]:
    v = os.getenv(f"IBKR_{fund.upper()}_{key}")
    return v.strip() if v else None


def config(fund: str) -> Dict[str, Any]:
    """What is configured for the fund (never the secrets themselves)."""
    gw = os.getenv("IBKR_GATEWAY_URL", "https://localhost:5000").rstrip("/")
    return {"fund": fund, "account_id": _env(fund, "ACCOUNT_ID"), "flex_configured": bool(_env(fund, "FLEX_TOKEN") and _env(fund, "FLEX_QUERY_ID")),
            "gateway_url": gw, "gateway_local": urlparse(gw).hostname in ("localhost", "127.0.0.1"),
            "env_keys": [f"IBKR_{fund.upper()}_ACCOUNT_ID", f"IBKR_{fund.upper()}_FLEX_TOKEN", f"IBKR_{fund.upper()}_FLEX_QUERY_ID",
                         "IBKR_GATEWAY_URL"], "order_routing": False}


def to_yahoo(symbol: str, exchange: Optional[str], currency: Optional[str] = None) -> str:
    """IBKR symbol + listing exchange → the platform's ticker (BRK B → BRK-B; VOD on LSE → VOD.L)."""
    s = (symbol or "").strip().upper().replace(" ", "-")
    ex = (exchange or "").upper()
    if ex in EXCHANGE_SUFFIX:
        s = s.rstrip(".") + EXCHANGE_SUFFIX[ex]
    elif ex not in US_EXCHANGES and currency and currency.upper() in ("GBP", "GBX"):
        s = s + ".L"
    return s


# ── Flex Web Service ─────────────────────────────────────────────────────────
def _flex_get(path: str, params: Dict[str, str]) -> ET.Element:
    r = requests.get(f"{FLEX_BASE}/{path}", params=params, timeout=40, headers={"User-Agent": "MacroTerminal/8 (python-requests)"})
    r.raise_for_status()
    return ET.fromstring(r.content)


def flex_statement(fund: str, max_wait_s: int = 60) -> ET.Element:
    """Request the fund's Flex statement and wait for it (IBKR generates it asynchronously)."""
    tok, q = _env(fund, "FLEX_TOKEN"), _env(fund, "FLEX_QUERY_ID")
    if not (tok and q):
        raise RuntimeError(f"Flex is not configured: set IBKR_{fund.upper()}_FLEX_TOKEN and IBKR_{fund.upper()}_FLEX_QUERY_ID in .env")
    root = _flex_get("SendRequest", {"t": tok, "q": q, "v": "3"})
    if (root.findtext("Status") or "").lower() != "success":
        raise RuntimeError(f"IBKR Flex refused the request: {root.findtext('ErrorMessage') or root.findtext('ErrorCode') or 'unknown error'}")
    ref = root.findtext("ReferenceCode")
    deadline = time.time() + max_wait_s
    while True:
        st = _flex_get("GetStatement", {"t": tok, "q": ref, "v": "3"})
        if st.tag != "FlexStatementResponse":
            return st                                  # the statement itself
        code = st.findtext("ErrorCode")
        if code not in ("1019", "1018") or time.time() > deadline:   # 1019: generation in progress; 1018: rate limit
            raise RuntimeError(f"IBKR Flex statement not available: {st.findtext('ErrorMessage') or code}")
        time.sleep(3)


def _f(x: Optional[str]) -> Optional[float]:
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def parse_flex(root: ET.Element) -> Dict[str, Any]:
    """Positions, trades and cash from a Flex XML statement (any field set; missing fields stay None)."""
    stmts = root.findall(".//FlexStatement")
    if not stmts:
        raise ValueError("no FlexStatement in the response")
    out: Dict[str, Any] = {"accounts": [], "positions": [], "trades": [], "cash": [], "sections": {}}
    for s in stmts:
        acct = s.get("accountId")
        out["sections"][acct] = {"OpenPositions": s.find(".//OpenPositions") is not None,
                                 "CashReport": s.find(".//CashReport") is not None,
                                 "Trades": s.find(".//Trades") is not None}
        out["accounts"].append({"account_id": acct, "from": s.get("fromDate"), "to": s.get("toDate"), "generated": s.get("whenGenerated")})
        for p in s.findall(".//OpenPositions/OpenPosition"):
            if (p.get("levelOfDetail") or "SUMMARY").upper() not in ("SUMMARY", ""):
                continue
            out["positions"].append({"account_id": acct, "symbol": p.get("symbol"), "conid": p.get("conid"),
                                     "asset_class": p.get("assetCategory"), "exchange": p.get("listingExchange"),
                                     "currency": p.get("currency"), "quantity": _f(p.get("position")),
                                     "mark_price": _f(p.get("markPrice")), "cost_price": _f(p.get("costBasisPrice")),
                                     "market_value": _f(p.get("positionValue")), "date": p.get("reportDate")})
        for t in s.findall(".//Trades/Trade"):
            out["trades"].append({"account_id": acct, "symbol": t.get("symbol"), "exchange": t.get("listingExchange"),
                                  "currency": t.get("currency"), "side": t.get("buySell"), "quantity": _f(t.get("quantity")),
                                  "price": _f(t.get("tradePrice")), "commission": _f(t.get("ibCommission")),
                                  "date": t.get("tradeDate"), "trade_id": t.get("tradeID")})
        for c in s.findall(".//CashReport/CashReportCurrency"):
            out["cash"].append({"account_id": acct, "currency": c.get("currency"), "ending_cash": _f(c.get("endingCash")),
                                "ending_settled": _f(c.get("endingSettledCash"))})
    return out


# ── Client Portal Gateway ────────────────────────────────────────────────────
def _gw(fund: str, path: str) -> Any:
    cfg = config(fund)
    if not cfg["gateway_local"]:
        raise RuntimeError("IBKR_GATEWAY_URL must point at this machine (localhost) — the gateway holds the signed-in session")
    # the gateway serves a self-signed certificate on localhost: verification is skipped for localhost only
    r = requests.get(f"{cfg['gateway_url']}/v1/api/{path}", timeout=15, verify=False)
    if r.status_code == 401:
        raise PermissionError("the IBKR gateway is running but not signed in — sign in at " + cfg["gateway_url"])
    r.raise_for_status()
    return r.json()


def gateway_status(fund: str) -> Dict[str, Any]:
    """Whether the local IBKR Client Portal Gateway is running and signed in (never raises; a stopped gateway reports
    reachable = False).
    """
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        st = _gw(fund, "iserver/auth/status")
        return {"reachable": True, "authenticated": bool(st.get("authenticated")), "connected": bool(st.get("connected")),
                "competing": bool(st.get("competing"))}
    except PermissionError as e:
        return {"reachable": True, "authenticated": False, "detail": str(e)}
    except Exception as e:                                                     # noqa: BLE001 — not running
        return {"reachable": False, "authenticated": False, "detail": f"{type(e).__name__}: {str(e)[:160]}"}


def gateway_snapshot(fund: str) -> Dict[str, Any]:
    """Live positions and balances of the fund's pinned account through the signed-in gateway."""
    acct = _env(fund, "ACCOUNT_ID")
    if not acct:
        raise RuntimeError(f"set IBKR_{fund.upper()}_ACCOUNT_ID so only this fund's account is read")
    accts = [a.get("accountId") or a.get("id") for a in (_gw(fund, "portfolio/accounts") or [])]
    if acct not in accts:
        raise PermissionError(f"account {acct} is not available in the signed-in gateway session")
    pos, page, complete = [], 0, False
    while page < 20:
        chunk = _gw(fund, f"portfolio/{acct}/positions/{page}") or []
        pos += chunk
        if len(chunk) < 100:
            complete = True
            break
        page += 1
    ledger = _gw(fund, f"portfolio/{acct}/ledger") or {}
    return {"account_id": acct, "source": "gateway", "complete": complete,
            "positions": [{"account_id": acct, "symbol": p.get("contractDesc") or p.get("ticker"), "conid": p.get("conid"),
                           "asset_class": p.get("assetClass"), "exchange": p.get("listingExchange"), "currency": p.get("currency"),
                           "quantity": p.get("position"), "mark_price": p.get("mktPrice"), "cost_price": p.get("avgCost"),
                           "market_value": p.get("mktValue")} for p in pos],
            "cash": [{"account_id": acct, "currency": k, "ending_cash": v.get("cashbalance"), "ending_settled": v.get("settledcash")}
                     for k, v in ledger.items() if isinstance(v, dict)]}


def broker_snapshot(fund: str, source: str = "auto") -> Dict[str, Any]:
    """The broker's view of the fund's account: live gateway when signed in, else the latest Flex statement."""
    acct = _env(fund, "ACCOUNT_ID")
    if source in ("auto", "gateway") and gateway_status(fund).get("authenticated"):
        return gateway_snapshot(fund)
    if source == "gateway":
        raise RuntimeError("the IBKR gateway is not signed in")
    data = parse_flex(flex_statement(fund))
    accounts = {a["account_id"] for a in data["accounts"]}
    if acct and accounts - {acct}:
        raise PermissionError(f"the Flex statement contains account(s) {sorted(accounts - {acct})} that are not this fund's ({acct})")
    if not acct and len(accounts) > 1:
        raise PermissionError("the Flex statement covers several accounts: set IBKR_<FUND>_ACCOUNT_ID")
    return {**data, "account_id": acct or next(iter(accounts), None), "source": "flex"}


def _contract(b: Dict[str, Any]) -> Dict[str, Any]:
    return {"conid": str(b.get("conid")) if b.get("conid") not in (None, "") else None, "broker_symbol": b.get("symbol"),
            "exchange": b.get("exchange"), "currency": b.get("currency"), "asset_class": (b.get("asset_class") or "").upper() or None,
            "platform_ticker": to_yahoo(b.get("symbol") or "", b.get("exchange"), b.get("currency"))}


def reconcile_positions(platform: List[Dict[str, Any]], broker: List[Dict[str, Any]],
                        account_id: Optional[str] = None) -> Dict[str, Any]:
    """Platform book vs broker positions by BROKER CONTRACT (conid), scoped to one account.

    - platform rows carrying a conid (and this account, or no account recorded) match broker rows with that conid;
      quantities are summed over books; exchange, currency and asset class are reported from the contract;
    - platform rows WITHOUT a conid (older ticker-only rows) are never matched by ticker: they are reported as
      `unmapped`, with the broker contracts whose ticker would convert to theirs as candidates — resolved only through
      the explicit mapping process (`propose_mappings` / an applied, validated mapping);
    - rows carrying another account's id are left out (another account's book), listed in `other_account`.
    A break (quantity, broker-only, platform-only or unmapped) makes ok = False."""
    theirs: Dict[str, Dict[str, Any]] = {}
    for b in broker:
        if (b.get("asset_class") or "STK").upper() == "CASH":
            continue
        c = _contract(b)
        key = c["conid"] or f"nocon:{c['platform_ticker']}"
        cur = theirs.setdefault(key, {**c, "broker": 0.0})
        cur["broker"] += float(b.get("quantity") or 0)
    mine: Dict[str, Dict[str, Any]] = {}
    unmapped: Dict[str, float] = {}
    other: List[Dict[str, Any]] = []
    for p in platform:
        con = p.get("broker_contract_id")
        acct = p.get("broker_account")
        if con and acct and account_id and acct != account_id:
            other.append({"symbol": p.get("symbol"), "conid": con, "account": acct})
            continue
        if con:
            m = mine.setdefault(str(con), {"platform": 0.0, "symbols": set()})
            m["platform"] += float(p.get("quantity") or 0)
            m["symbols"].add(str(p["symbol"]).upper())
        else:
            s = str(p["symbol"]).upper()
            unmapped[s] = unmapped.get(s, 0.0) + float(p.get("quantity") or 0)
    rows = []
    for key in sorted(set(mine) | set(theirs)):
        a = mine.get(key, {"platform": 0.0, "symbols": set()})
        c = theirs.get(key)
        bq = c["broker"] if c else 0.0
        if c is None:
            status = "platform_only"
        elif key not in mine:
            status = "broker_only"
        else:
            status = "match" if abs(a["platform"] - bq) < 1e-6 else "quantity_break"
        rows.append({"conid": None if key.startswith("nocon:") else key, "ticker": (c or {}).get("platform_ticker") or
                     next(iter(a["symbols"]), None), "platform_symbols": sorted(a["symbols"]), "platform": a["platform"],
                     "broker": bq, "difference": a["platform"] - bq, "status": status,
                     "broker_symbol": (c or {}).get("broker_symbol"), "exchange": (c or {}).get("exchange"),
                     "currency": (c or {}).get("currency"), "asset_class": (c or {}).get("asset_class")})
    for s, q in sorted(unmapped.items()):
        cands = [c for c in theirs.values() if c["platform_ticker"] == s and c.get("conid")]
        rows.append({"conid": None, "ticker": s, "platform_symbols": [s], "platform": q, "broker": None, "difference": None,
                     "status": "unmapped", "candidates": [{k: c[k] for k in ("conid", "broker_symbol", "exchange", "currency",
                                                                              "asset_class", "broker")} for c in cands]})
    breaks = [r for r in rows if r["status"] != "match"]
    return {"ok": not breaks, "rows": rows, "breaks": breaks, "matched": len(rows) - len(breaks),
            "account_id": account_id, "other_account": other, "identity": "broker contract id (conid), account-scoped"}


def propose_mappings(platform: List[Dict[str, Any]], broker: List[Dict[str, Any]], account_id: Optional[str]) -> List[Dict[str, Any]]:
    """For platform positions without a contract id: the broker contracts they could be. Nothing is changed here.
    status: `proposed` (exactly one candidate whose ticker, currency family and asset class agree), `ambiguous` (several),
    `no_candidate`, or `conflict` (one candidate, but its currency or asset class disagrees with the platform listing)."""
    from api.oms.instruments import identify
    out = []
    contracts = [_contract(b) | {"quantity": float(b.get("quantity") or 0)} for b in broker
                 if (b.get("asset_class") or "STK").upper() != "CASH" and b.get("conid")]
    for p in platform:
        if p.get("broker_contract_id"):
            continue
        s = str(p["symbol"]).upper()
        rec = identify(s)
        cands = [c for c in contracts if c["platform_ticker"] == s]
        row = {"position_id": p.get("id"), "symbol": s, "book": p.get("book"), "quantity": p.get("quantity"),
               "platform_currency": rec.get("currency"), "platform_unit": rec.get("quote_unit"), "account_id": account_id,
               "candidates": cands}
        if not cands:
            row["status"] = "no_candidate"
        elif len(cands) > 1:
            row["status"] = "ambiguous"
        else:
            c = cands[0]
            ccy_ok = (c["currency"] or "").upper() in {(rec.get("currency") or "").upper(), (rec.get("quote_unit") or "").upper(),
                                                       "GBX" if rec.get("quote_unit") == "GBp" else "-"}
            ac_ok = (c["asset_class"] or "STK") == "STK" and rec.get("asset_class") in ("equity", "etf")
            row["status"] = "proposed" if ccy_ok and ac_ok else "conflict"
            if not ccy_ok:
                row["problem"] = f"broker currency {c['currency']} vs platform {rec.get('currency')} ({rec.get('quote_unit')})"
            elif not ac_ok:
                row["problem"] = f"broker asset class {c['asset_class']} vs platform {rec.get('asset_class')}"
        out.append(row)
    return out


def validate_mapping(selections: List[Dict[str, Any]], platform: List[Dict[str, Any]], broker: List[Dict[str, Any]],
                     account_id: Optional[str]) -> Dict[str, Any]:
    """Check explicit selections [{position_id, conid}] against a FRESH snapshot: the position exists and has no
    contract id yet; the conid is in this account's snapshot; its ticker converts to the position's symbol; the
    proposal for that position is not `conflict`; no conid is given to positions in two different symbols. Ambiguous
    positions are accepted only with an explicit conid among their candidates. Returns {ok, rows, problems}."""
    props = {p["position_id"]: p for p in propose_mappings(platform, broker, account_id)}
    problems, rows, seen = [], [], {}
    for sel in selections:
        pid, con = sel.get("position_id"), str(sel.get("conid") or "")
        p = props.get(pid)
        if p is None:
            problems.append(f"position {pid}: not found or already mapped")
            continue
        cand = next((c for c in p["candidates"] if c["conid"] == con), None)
        if cand is None:
            problems.append(f"{p['symbol']} (#{pid}): conid {con or '—'} is not one of its candidates in account {account_id}")
            continue
        if p["status"] == "conflict":
            problems.append(f"{p['symbol']} (#{pid}): {p.get('problem')}")
            continue
        if con in seen and seen[con] != p["symbol"]:
            problems.append(f"conid {con} selected for both {seen[con]} and {p['symbol']}")
            continue
        seen[con] = p["symbol"]
        rows.append({"position_id": pid, "symbol": p["symbol"], "conid": con, "broker_account": account_id,
                     "contract_exchange": cand["exchange"], "contract_currency": cand["currency"],
                     "price_unit": p["platform_unit"], "was": p["status"]})
    return {"ok": not problems and bool(rows), "rows": rows, "problems": problems}


# ── staged import ────────────────────────────────────────────────────────────
IMPORTABLE = {"STK"}


def stage_import(snap: Dict[str, Any], price_fn=None) -> Dict[str, Any]:
    """Validate a complete broker snapshot before it may replace a book. Returns {rows, problems, notes, ok}.

    Refused (problems) when: the snapshot is not known to be complete (Flex statement without an OpenPositions
    section, gateway pagination cut off); a row lacks symbol / quantity / currency / contract id; an asset class is not
    importable (it would silently drop exposure); or the price unit can't be established. Missing cost basis is kept
    as UNKNOWN (cost_basis_known = 0, placeholder = the broker's mark, labelled) — never filled with another number
    silently. Price units come from metadata first: the platform's quote unit (e.g. GBp) vs the broker's currency
    (GBX = pence, GBP = pounds or IBKR's pence-quoted LSE lines); a market-price ratio only resolves the documented
    GBP ambiguity and must agree, else the row is refused."""
    from api.oms.instruments import identify
    problems: List[str] = []
    notes: List[str] = []
    rows: List[Dict[str, Any]] = []
    if snap.get("source") == "flex":
        secs = snap.get("sections") or {}
        if not secs or not all(v.get("OpenPositions") for v in secs.values()):
            problems.append("the Flex statement has no Open Positions section — configure it in the Flex Query; an "
                            "empty section is not the same as no positions")
    if snap.get("source") == "gateway" and not snap.get("complete", False):
        problems.append("gateway position pages were cut off (over 2,000 rows): snapshot incomplete")
    if not snap.get("account_id"):
        problems.append("snapshot has no account id")
    for b in snap.get("positions") or []:
        ac = (b.get("asset_class") or "").upper()
        if ac == "CASH":
            continue
        label = f"{b.get('symbol')} ({b.get('conid') or 'no conid'})"
        if not b.get("symbol") or b.get("quantity") is None or not b.get("currency"):
            problems.append(f"{label}: incomplete row (symbol / quantity / currency missing)")
            continue
        if not b.get("conid"):
            problems.append(f"{label}: no broker contract id — identity can't be pinned")
            continue
        if ac not in IMPORTABLE:
            problems.append(f"{label}: asset class {ac or 'unknown'} is not importable (options / futures / FX need a "
                            "full contract record); importing the rest would understate exposure")
            continue
        if not float(b["quantity"]):
            continue
        t = to_yahoo(b["symbol"], b.get("exchange"), b.get("currency"))
        unit = identify(t).get("quote_unit")
        bccy = str(b["currency"]).upper()
        factor = 1.0
        if unit == "GBp" and bccy == "GBX":
            factor = 1.0
        elif unit == "GBp" and bccy == "GBP":
            last = None
            try:
                last = (price_fn(t) if price_fn else None)
            except Exception:                                                  # noqa: BLE001 — no price to confirm
                last = None
            mark = b.get("mark_price")
            if last and mark:
                r = last / mark
                if 80 < r < 120:
                    factor = 100.0
                    notes.append(f"{t}: broker prices in GBP, platform quotes GBp — converted ×100 (confirmed by price)")
                elif 0.8 < r < 1.2:
                    factor = 1.0
                    notes.append(f"{t}: broker GBP line already in pence (confirmed by price)")
                else:
                    problems.append(f"{t}: unit check failed (market {last:g} vs broker mark {mark:g})")
                    continue
            else:
                problems.append(f"{t}: GBP vs GBp unit can't be confirmed without a market price and broker mark")
                continue
        elif unit and bccy not in (unit.upper(), (identify(t).get("currency") or "").upper()):
            problems.append(f"{t}: broker currency {bccy} does not match the platform listing ({unit})")
            continue
        cost = b.get("cost_price")
        known = cost is not None
        if not known:
            notes.append(f"{t}: broker supplied no cost basis — kept as UNKNOWN (placeholder = mark at import)")
        base_px = cost if known else b.get("mark_price")
        if base_px is None:
            problems.append(f"{t}: neither cost basis nor mark price")
            continue
        rows.append({"symbol": t, "quantity": float(b["quantity"]), "avg_cost": float(base_px) * factor,
                     "cost_basis_known": 1 if known else 0, "asset_class": "Equity",
                     "broker_contract_id": str(b["conid"]), "broker_account": b.get("account_id") or snap.get("account_id"),
                     "contract_exchange": b.get("exchange"), "contract_currency": bccy,
                     "price_unit": unit or bccy, "broker_currency": bccy, "unit_factor": factor})
    return {"ok": not problems, "rows": rows, "problems": problems, "notes": notes,
            "account_id": snap.get("account_id"), "source": snap.get("source")}
