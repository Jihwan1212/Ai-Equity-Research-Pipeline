"""Collect SEC EDGAR filings for the target and its peers: python -m src.collect.edgar"""

import argparse
import hashlib
import json
import os
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}"
REQUEST_INTERVAL = 0.2  # seconds; SEC allows at most 10 requests/second
RAW_DIR = Path("data/raw/edgar")

# The final prospectus supersedes amendments, which supersede the first F-1.
PROSPECTUS_FORMS = ("424B4", "F-1/A", "F-1")


def make_session():
    user_agent = os.environ.get("SEC_USER_AGENT", "")
    if "@" not in user_agent:
        raise SystemExit("Set SEC_USER_AGENT in .env (see .env.example).")
    session = requests.Session()
    session.headers["User-Agent"] = user_agent
    return session


def fetch(session, url):
    time.sleep(REQUEST_INTERVAL)
    response = session.get(url, timeout=60)
    response.raise_for_status()
    return response


def find_cik(tickers, ticker, company):
    """Look up the CIK by ticker and check that it belongs to the expected company."""
    matches = [row for row in tickers.values() if row["ticker"] == ticker]
    if not matches:
        raise ValueError(f"{ticker} not found in {TICKERS_URL}")
    if company.lower() not in matches[0]["title"].lower():
        raise ValueError(f"{ticker} is {matches[0]['title']!r}, expected {company!r}")
    return matches[0]["cik_str"]


def parse_filings(submissions):
    """Turn EDGAR's column arrays into one dict per filing, newest first."""
    recent = submissions["filings"]["recent"]
    keys = ("accessionNumber", "form", "filingDate", "reportDate", "items")
    rows = [dict(zip(keys, values)) for values in zip(*(recent[k] for k in keys))]
    return sorted(rows, key=lambda f: f["filingDate"], reverse=True)


def select_filings(filings, as_of, quarters):
    """Filings known at as_of: domestic filers (10-K) and foreign filers differ in form types."""
    known = [f for f in filings if f["filingDate"] <= as_of]
    if any(f["form"] == "10-K" for f in known):
        return select_domestic(known, quarters)
    return select_foreign(known)


def select_domestic(known, quarters):
    """Latest 10-K, last N 10-Qs, and last N earnings releases (8-K Item 2.02)."""
    annual = [f for f in known if f["form"] == "10-K"][:1]
    interim = [f for f in known if f["form"] == "10-Q"][:quarters]
    earnings = [
        f for f in known if f["form"] == "8-K" and "2.02" in f["items"].split(",")
    ][:quarters]
    return annual + interim + earnings


def select_foreign(known):
    """Latest 20-F (if any), best available prospectus, and every 6-K and 6-K/A."""
    selected = [f for f in known if f["form"] == "20-F"][:1]
    for form in PROSPECTUS_FORMS:
        prospectus = [f for f in known if f["form"] == form][:1]
        if prospectus:
            selected += prospectus
            break
    return selected + [f for f in known if f["form"] in ("6-K", "6-K/A")]


def document_names(index):
    """Main documents and exhibits, without index pages, XBRL viewer pages and images."""
    names = [item["name"] for item in index["directory"]["item"]]
    return [
        name for name in names
        if name.lower().endswith((".htm", ".html", ".pdf"))
        and "-index" not in name
        and not re.fullmatch(r"R\d+\.html?", name)
    ]


def collect_filing(session, cik, filing, out_dir):
    """Download a filing's documents and return one manifest record per document."""
    accession = filing["accessionNumber"]
    base_url = ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""))
    names = document_names(fetch(session, f"{base_url}/index.json").json())
    if not names:
        raise ValueError(f"No documents found in {base_url}")

    folder = out_dir / accession
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    for name in names:
        url, path = f"{base_url}/{name}", folder / name
        if not path.exists():
            partial = path.with_name(path.name + ".part")
            partial.write_bytes(fetch(session, url).content)
            partial.replace(path)
        content = path.read_bytes()
        records.append({
            "source_id": f"edgar:{accession}:{name}",
            "form": filing["form"],
            "filing_date": filing["filingDate"],
            "report_date": filing["reportDate"],
            "url": url,
            "path": path.as_posix(),
            "sha256": hashlib.sha256(content).hexdigest(),
        })
    return records


def collect(config, session, raw_dir=RAW_DIR):
    as_of = date.fromisoformat(str(config["as_of"])).isoformat()
    quarters = int(config["target"]["filings"]["quarterly"].removeprefix("last_"))
    tickers = fetch(session, TICKERS_URL).json()
    return [
        collect_company(company, tickers, as_of, quarters, session, raw_dir)
        for company in [config["target"], *config["peers"]]
        if "edgar" in company["sources"]
    ]


def collect_company(company, tickers, as_of, quarters, session, raw_dir):
    ticker = company["tickers"].get("us_adr") or company["tickers"]["local"]
    cik = find_cik(tickers, ticker, company["sources"]["edgar"]["company"])
    submissions = fetch(session, SUBMISSIONS_URL.format(cik=cik)).json()
    filings = select_filings(parse_filings(submissions), as_of, quarters)
    if not filings:
        raise ValueError(f"No matching filings for {ticker} up to {as_of}")

    out_dir = raw_dir / ticker
    documents = []
    for filing in filings:
        documents += collect_filing(session, cik, filing, out_dir)

    manifest = {
        "company": submissions["name"],
        "cik": cik,
        "as_of": as_of,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "documents": documents,
    }
    path = out_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{ticker}: {len(filings)} filings, {len(documents)} documents -> {path}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    load_dotenv()
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    collect(config, make_session())


if __name__ == "__main__":
    main()
