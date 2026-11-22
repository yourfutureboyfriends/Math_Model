"""Reviewed disclosures, viewed in either direction at Moriah's observation date."""
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

OBSERVED = date(2026, 11, 20)
APPLE = "https://s203.q4cdn.com/367071867/files/doc_downloads/2024/04/Apple-Supplier-List.pdf"
TENCENT = "https://static.www.tencent.com/uploads/2025/04/08/1132b72b565389d1b913aea60a648d73.pdf"
ASML = "https://ourbrand.asml.com/m/1d935e9653a216d7/original/2024-Annual-Report-based-on-IFRS.pdf"
ROLLS = "https://www.rolls-royce.com/media/press-releases/2024/21-02-2024-poweroftrent-rr-wins-trent-7000-and-trent-xwb-97-engine-order-from-starlux-airlines.aspx"
ALIASES = {
    "MSFT": "Microsoft", "JPM": "JPMorgan Chase",
    "7735.T": "SCREEN Holdings Co., Ltd.", "AMAT": "Applied Materials, Inc.", "KLAC": "KLA Corporation",
    "AAPL": "Apple", "0700.HK": "Tencent", "TCEHY": "Tencent", "ASML.AS": "ASML",
    "RR.L": "Rolls-Royce", "RYCEY": "Rolls-Royce", "2646.TW": "STARLUX Airlines",
    "TSM": "Taiwan Semiconductor Manufacturing Company Limited",
    "2330.TW": "Taiwan Semiconductor Manufacturing Company Limited",
    "2317.TW": "Hon Hai Precision Industry Company Limited (Foxconn)",
    "005930.KS": "Samsung Electronics Company Limited", "MMM": "3M", "IFX.DE": "Infineon Technologies AG",
}


@lru_cache(maxsize=1)
def records():
    rows = []
    def add(supplier, buyer, issuer, period, url, detail, locations=(), percent=None):
        rows.append(dict(supplier=supplier, buyer=buyer, issuer=issuer, period=period, url=url,
                         detail=detail, locations=locations, percent=percent))
    for supplier in json.loads(Path(__file__).with_name("disclosures").joinpath("apple_fy2023.json").read_text()):
        add(supplier["name"], "Apple", "Apple", "FY2023", f'{APPLE}#page={supplier["page"]}',
            "Listed manufacturing locations", supplier["locations"])
    add("Rolls-Royce", "STARLUX Airlines", "Rolls-Royce", "2024-02-21", ROLLS,
        "Order for Trent 7000 and Trent XWB-97 engines")
    for role, group, percent in [("customer","largest",3.73),("customer","five largest",7.4),
                                 ("supplier","largest",5.5),("supplier","five largest",19.76)]:
        customer = role == "customer"
        add("Tencent" if customer else None, None if customer else "Tencent", "Tencent", "FY2024",
            TENCENT, f"{group.capitalize()} {role} share of group {'revenue' if customer else 'purchases'}", percent=percent)
    add("ASML", None, "ASML", "FY2024", ASML, "Largest customer share of net sales (€4,682.4m)", percent=16.6)
    add("Microsoft", None, "Microsoft", "FY2025",
        "https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm",
        "Individual customer concentration upper bound: no customer exceeded 10% of revenue")
    add("Amazon Web Services", "JPMorgan Chase", "JPMorgan Chase", "AWS re:Invent 2024",
        "https://www.jpmorganchase.com/about/technology/blog/jpmc-global-cio-showcases-advancements-at-aws-re-invent",
        "Bank reports use of AWS data management tools")
    for english, chinese in bilingual_names():
        add(english, ALIASES["TSM"], "TSMC", "2024-12-02", "https://pr.tsmc.com/chinese/news/3192",
            "Named supplier award recipient · "+chinese)
    return rows


@lru_cache(maxsize=1)
def bilingual_names():
    return json.loads(Path(__file__).with_name("disclosures").joinpath("tsmc_2024.json").read_text())


GROUPS = {"SCREEN Holdings Co., Ltd.": {
    "member": "SCREEN Semiconductor Solutions Co., Ltd.",
    "source": "https://www.screen.co.jp/en/news/NR220526E", "period": "2022-05-26"}}


def network(company, as_of=None, group=False):
    from api.marketdata.supply_archive import ownership_at, lookup
    name = ALIASES.get(company.upper(), company)
    cutoff = as_of or date.today()
    snapshot = list(records()) if cutoff >= OBSERVED else []
    if cutoff >= OBSERVED:
        name = next((en for en, zh in bilingual_names() if zh == name), name)
    membership = GROUPS.get(name) if cutoff >= OBSERVED else None
    memberships, ownership = ownership_at("Apple Inc." if name == "Apple" else name, cutoff.isoformat())
    if membership:
        memberships.append(membership)
    entities = {name.casefold()}
    if group:
        entities.update(m["member"].casefold() for m in memberships)
    live, total, last, providers = lookup(entities, cutoff.isoformat())
    shipments = [row for kind, row in live if kind == "shipment"]
    reviewed = {r["issuer"] for r in snapshot}
    pilot = {"US": ["Apple", "Microsoft", "JPMorgan Chase"], "UK": ["Rolls-Royce"],
             "Hong Kong": ["Tencent"], "Netherlands": ["ASML"]}
    coverage = [{"market": market, "reviewed": [n for n in names if n in reviewed],
                 "unreviewed": [n for n in names if n not in reviewed]} for market, names in pilot.items()]
    issuers = sum(len(c["reviewed"]) for c in coverage)
    directory = Path(__file__).with_name("disclosures")
    awards = {}
    for path in sorted(directory.glob("uk_awards_*.json")):
        for row in json.loads(path.read_text())["rows"]:
            if row["observed"] <= cutoff.isoformat():
                awards.setdefault(row["record_id"], row)
    seed_count = len(awards)
    for kind, row in live:
        if kind == "award":
            awards.setdefault(row["record_id"], row)
    snapshot.extend(awards.values())
    directory_names = sorted({p for r in snapshot for p in (r["supplier"], r["buyer"]) if p})

    rows = [r for r in snapshot if any(str(r.get(field) or "").casefold() in entities
            for field in ("supplier", "buyer", "supplier_id", "buyer_id"))]
    names = set()
    label = name
    for row in rows:
        for side, opposite in (("supplier", "buyer"), ("buyer", "supplier")):
            if entities.intersection({str(row.get(side) or "").casefold(), str(row.get(side+"_id") or "").casefold()}):
                if not (group and memberships):
                    label = row[side]
                if row[opposite]:
                    names.add(row.get(opposite+"_id") or row[opposite].casefold())
    sources = {r["url"].split("#")[0] for r in rows}
    return dict(company=label, rows=rows, observed=OBSERVED, counterparties=len(names), sources=len(sources),
                quantified=sum(r["percent"] is not None for r in rows),
                reviewed_issuers=issuers, coverage=coverage, directory=sorted(set(directory_names) | (set(GROUPS) if cutoff >= OBSERVED else set())),
                uk_award_rows=seed_count+total, shipments=shipments, shipment_providers=providers, memberships=memberships, ownership=ownership, latest_window=last)
