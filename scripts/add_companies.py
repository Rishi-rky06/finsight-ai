"""Add NSE companies to backend/companies/nse.csv. Makes no model calls.

    cd backend && uv run python ../scripts/add_companies.py "RELIANCE|Reliance|RIL" ZYDUSLIFE

Each argument is an NSE ticker, then optional everyday names. Name, website and industry come from
Yahoo Finance. A company is refused when its fiscal years do not all end in March, because its
figures could not be compared with the others.
"""

import csv
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import yfinance

FILE = Path(__file__).resolve().parents[1] / "backend" / "companies" / "nse.csv"
FIELDS = ["ticker", "name", "industry", "domain", "aliases"]


def look_up(entry: str) -> dict[str, str] | str:
    ticker, *nicknames = entry.split("|")
    try:
        source = yfinance.Ticker(f"{ticker}.NS")
        info, income = source.info, source.income_stmt
    except Exception as e:  # yfinance raises many unrelated types
        return f"{ticker}: Yahoo failed ({type(e).__name__})"
    if not info.get("longName") or income is None or income.empty:
        return f"{ticker}: Yahoo has no statements"
    if info.get("financialCurrency") not in ("INR", "USD"):
        return f"{ticker}: statements are not in rupees or dollars"
    years = [c.year for c in income.columns]
    if any(c.month != 3 for c in income.columns):
        return f"{ticker}: fiscal years do not all end in March"
    if len(years) < 2 or years != list(range(years[0], years[0] - len(years), -1)):
        return f"{ticker}: fewer than two years in a row"
    host = urlsplit(info.get("website") or "").hostname or ""
    name = " ".join(info["longName"].split())
    short = re.sub(r"^The | \(.*?\)|,? (Limited|Ltd\.?)$", "", name).strip()
    return {"ticker": ticker, "name": name, "industry": info.get("industry") or "", "domain": re.sub(r"^(www|new)\.", "", host),
            "aliases": "|".join(dict.fromkeys([*nicknames, short]))}


def main() -> None:
    rows = {r["ticker"]: r for r in csv.DictReader(FILE.open(encoding="utf-8"))} if FILE.exists() else {}
    with ThreadPoolExecutor(4) as pool:
        for found in pool.map(look_up, sys.argv[1:]):
            if isinstance(found, str):
                print("Not added -", found)
            else:
                rows[found["ticker"]] = found
    with FILE.open("w", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, FIELDS, lineterminator="\n")
        out.writeheader()
        out.writerows(rows[t] for t in sorted(rows))
    print(f"{len(rows)} companies in {FILE.name}")


if __name__ == "__main__":
    main()
