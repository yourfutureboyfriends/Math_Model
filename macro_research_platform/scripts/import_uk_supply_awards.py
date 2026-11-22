"""Import one publication day from both official UK procurement feeds."""
import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests

DIRECTORY = Path(__file__).resolve().parents[1] / "api/marketdata/disclosures"
FEEDS = {
    "Find a Tender": ("https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages", "updated"),
    "Contracts Finder": ("https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search", "published"),
}


def import_day(day, directory=DIRECTORY, sources=None):
    path = directory / f"uk_awards_{day}.json"
    existing = json.loads(path.read_text()) if path.exists() else {}
    rows = {row["record_id"]: row for row in existing.get("rows", [])}
    for source in sources or FEEDS:
        endpoint, field = FEEDS[source]
        params = {"stages": "award", "limit": 40, field+"From": f"{day}T00:00:00",
                  field+"To": f"{day+timedelta(days=1)}T00:00:00"}
        url = endpoint
        visited = set()
        while url:
            if url in visited or urlsplit(url)[:2] != urlsplit(endpoint)[:2]:
                raise ValueError("Unexpected pagination link")
            visited.add(url)
            response = requests.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            for release in data["releases"]:
                buyer = release.get("buyer") or {}
                if not buyer.get("name"):
                    continue
                for award in release.get("awards", []):
                    if award.get("status") != "active":
                        continue
                    suppliers = award.get("suppliers") or []
                    for supplier in suppliers:
                        if not supplier.get("name"):
                            continue
                        identity = "|".join([source,release["ocid"],release["id"],award["id"],supplier.get("id") or supplier["name"]])
                        if source == "Find a Tender":
                            link = "https://www.find-tender.service.gov.uk/Notice/"+release["id"]
                        else:
                            link = next((d["url"] for d in award.get("documents",[]) if d.get("documentType")=="awardNotice" and d.get("url","").startswith("https://www.contractsfinder.service.gov.uk/")),endpoint+"?ocid="+release["ocid"])
                        value = award.get("value") or {}
                        rows.setdefault(identity, dict(record_id=identity, issuer=source, supplier=supplier["name"],
                            buyer=buyer["name"], buyer_id=buyer.get("id"), supplier_id=supplier.get("id"),
                            period=release["date"][:10], observed=datetime.now(timezone.utc).date().isoformat(),
                            detail=award.get("title") or release.get("tender",{}).get("title") or "Award notice",
                            percent=None, locations=[], url=link, lots=award.get("relatedLots",[]),
                            award_amount=value.get("amount"), currency=value.get("currency"), winners=len(suppliers),
                            contract_period=award.get("contractPeriod"), ocid=release["ocid"]))
            url = (data.get("links") or {}).get("next")
            params = None
    with NamedTemporaryFile("w",dir=directory,delete=False) as temp:
        json.dump({"day":str(day),"rows":list(rows.values())},temp,ensure_ascii=False)
    Path(temp.name).replace(path)
    print(day,len(rows),"award-party records")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day",type=date.fromisoformat)
    import_day(parser.parse_args().day)
