"""European procurement notices with explicit buyer and award-winner fields."""
import re
import unicodedata
from datetime import date, timedelta

import requests

from api.marketdata.core import Upstream, _cached, _info


def _key(name):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold()))


LEGAL_FORMS = [
    ("aktiengesellschaft", "ag"), ("gesellschaft mit beschränkter haftung", "gmbh"),
    ("public limited company", "plc"), ("incorporated", "inc"), ("corporation", "corp"),
    ("limited", "ltd"), ("société anonyme", "sa"), ("naamloze vennootschap", "nv"),
]


def _variants(name):
    term = _key(name)
    variants = {term}
    for full, short in LEGAL_FORMS:
        for suffix, alternate in ((full, short), (short, full)):
            if term.endswith(" " + suffix):
                variants.add(term[:-len(suffix)] + alternate)
    return sorted(variants)


def _local(field):
    if isinstance(field, dict):
        return field.get("eng") or next((value for value in field.values() if value), [])
    return field or []


def _names(field):
    values = _local(field)
    return list(dict.fromkeys([values] if isinstance(values, str) else values))


def awards(symbol):
    def fetch():
        name = (_info(symbol).get("longName") or "").strip()
        if not name:
            raise Upstream("A legal company name is required to match award notices.")
        variants = _variants(name)
        if not variants[0]:
            raise Upstream("Company name unavailable for award matching.")
        since = date.today() - timedelta(days=730)
        clauses = [f'{role}-name ~ "{variant}"' for variant in variants for role in ("winner", "buyer")]
        query = f"({' OR '.join(clauses)}) AND publication-date >= {since:%Y%m%d}"
        fields = ["publication-number", "publication-date", "buyer-name", "winner-name", "title-proc"]
        rows, seen = [], set()
        examined = skipped = 0
        status = "Complete for this query"
        for page in range(1, 4):
            try:
                response = requests.post("https://api.ted.europa.eu/v3/notices/search",
                    json={"query": query, "fields": fields, "limit": 100, "page": page, "scope": "ALL",
                          "sortField": "publication-date", "sortOrder": "DESC"}, timeout=8)
                response.raise_for_status()
                payload = response.json()
                notices = payload["notices"]
            except (requests.RequestException, ValueError, KeyError):
                status = "TED unavailable or interrupted"
                break
            for notice in notices:
                number = notice.get("publication-number", "")
                if number in seen:
                    continue
                seen.add(number)
                examined += 1
                buyers = _names(notice.get("buyer-name"))
                winners = _names(notice.get("winner-name"))
                if not re.fullmatch(r"\d+-\d{4}", number) or len(buyers) != 1 or not winners:
                    skipped += 1
                    continue
                buyer = buyers[0]
                if _key(buyer) in variants:
                    matches = [(w, "Supplier") for w in winners if _key(w) not in variants]
                else:
                    matches = [(buyer, "Customer")] if any(_key(w) in variants for w in winners) else []
                if not matches:
                    skipped += 1
                for party, role in matches:
                    rows.append({"party": party, "role": role, "date": notice["publication-date"][:10],
                                 "title": _local(notice.get("title-proc")) or "", "id": number,
                                 "url": f"https://ted.europa.eu/en/notice/-/detail/{number}"})
            if payload.get("timedOut"):
                status = "TED returned partial results"
                break
            if page * 100 >= payload["totalNoticeCount"] or not notices:
                break
            status = "300-notice search limit reached" if page == 3 else status
        rows.sort(key=lambda row: row["date"], reverse=True)
        return {"company": name, "rows": rows, "examined": examined, "excluded": skipped, "status": status}
    return _cached(f"supply:ted:v2:{symbol.upper()}", 900, fetch)
