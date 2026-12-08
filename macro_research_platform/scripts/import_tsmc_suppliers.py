"""Refresh paired supplier names from TSMC's reviewed 2024 bilingual award list."""
import json
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DOCUMENT = "https://pr.tsmc.com/{}/news/3192"
OUTPUT = Path(__file__).resolve().parents[1]/"api/marketdata/disclosures/tsmc_2024.json"


def names(html, separator):
    rows = []
    for item in BeautifulSoup(html, "html.parser").select(".field--name-body li"):
        cells = re.split(separator, item.get_text("", strip=True), maxsplit=1)
        if len(cells) != 2:
            raise ValueError("Unexpected supplier list layout")
        rows.append(cells[0].strip())
    return rows


def extract(en, zh):
    english = names(en, r"\s*[-–]\s+(?=[A-Z])")
    chinese = names(zh, "－")
    if len(set(english)) != 27 or len(english) != len(chinese) or len(english) != 27:
        raise ValueError("Review the changed lists before updating the bilingual mapping")
    return list(zip(english, chinese))


if __name__ == "__main__":
    pages = []
    for lang in ("english", "chinese"):
        response = requests.get(DOCUMENT.format(lang), timeout=20)
        response.raise_for_status()
        pages.append(response.content)
    rows = extract(*pages)
    if OUTPUT.exists() and json.loads(OUTPUT.read_text()) != [list(row) for row in rows]:
        raise ValueError("Published name pairs changed; manual review required")
    OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n")
