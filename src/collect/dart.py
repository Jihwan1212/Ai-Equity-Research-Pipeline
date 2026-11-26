"""Collect DART periodic reports for the target and its peers: python -m src.collect.dart"""

import argparse
import hashlib
import io
import json
import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv

API_URL = "https://opendart.fss.or.kr/api/"
VIEWER_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"
REQUEST_INTERVAL = 0.2  # seconds
LOOKBACK_DAYS = 730
RAW_DIR = Path("data/raw/dart")

# Full reports and full corrections only; "[첨부추가]" etc. may not contain the report.
REPORT_NAME = re.compile(
    r"^(?:\[기재정정\])?(사업보고서|반기보고서|분기보고서) \((\d{4})\.(\d{2})\)$")
REPORT_CODES = {  # December fiscal year-end
    ("사업보고서", "12"): "11011",
    ("반기보고서", "06"): "11012",
    ("분기보고서", "03"): "11013",
    ("분기보고서", "09"): "11014",
}


def get_api_key():
    key = os.environ.get("DART_API_KEY", "")
    if not key:
        raise SystemExit("Set DART_API_KEY in .env (see .env.example).")
    return key


def fetch(key, endpoint, **params):
    time.sleep(REQUEST_INTERVAL)
    try:
        response = requests.get(
            API_URL + endpoint, params={"crtfc_key": key, **params}, timeout=60)
        response.raise_for_status()
    except requests.RequestException as error:
        # requests' messages contain the URL, which contains the API key.
        raise RuntimeError(f"DART {endpoint} failed: {type(error).__name__}") from None
    return response


def fetch_json(key, endpoint, **params):
    data = fetch(key, endpoint, **params).json()
    if data["status"] != "000":
        raise ValueError(f"DART {endpoint}: {data['status']} {data['message']}")
    return data


def fetch_zip(key, endpoint, **params):
    content = fetch(key, endpoint, **params).content
    if not content.startswith(b"PK"):  # errors come back as XML
        raise ValueError(f"DART {endpoint}: {content[:300].decode('utf-8', 'replace')}")
    return zipfile.ZipFile(io.BytesIO(content))


def find_corp_code(xml, corp_name, stock_code):
    """Look up the DART code by stock code and check the company name."""
    for row in ET.fromstring(xml):
        if (row.findtext("stock_code") or "").strip() == stock_code:
            if row.findtext("corp_name") != corp_name:
                raise ValueError(
                    f"{stock_code} is {row.findtext('corp_name')!r}, expected {corp_name!r}")
            return row.findtext("corp_code")
    raise ValueError(f"{stock_code} not found in DART corpCode.xml")


def parse_report(row):
    match = REPORT_NAME.match(row["report_nm"].strip())
    if not match:
        return None
    kind, year, month = match.groups()
    return {
        "rcept_no": row["rcept_no"],
        "report_name": row["report_nm"].strip(),
        "filing_date": datetime.strptime(row["rcept_dt"], "%Y%m%d").date().isoformat(),
        "kind": kind,
        "period": f"{year}-{month}",
    }


def select_reports(rows, quarters):
    """Latest annual report and the last N quarterly/half-year reports, latest version of each."""
    latest = {}
    for row in sorted(rows, key=lambda r: (r["rcept_dt"], r["rcept_no"])):
        report = parse_report(row)
        if report:
            latest[report["period"]] = report
    reports = sorted(latest.values(), key=lambda r: r["period"], reverse=True)
    annual = [r for r in reports if r["kind"] == "사업보고서"][:1]
    interim = [r for r in reports if r["kind"] != "사업보고서"][:quarters]
    if not annual or len(interim) < quarters:
        raise ValueError(f"Found {len(annual)} annual and {len(interim)} interim reports")
    return annual + interim


def write_file(path, content):
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(content)
    partial.replace(path)


def collect_documents(key, report, folder):
    """Download the original report unless it is already there."""
    paths = sorted(folder.glob("*.xml"))
    if not paths:
        archive = fetch_zip(key, "document.xml", rcept_no=report["rcept_no"])
        for name in archive.namelist():
            write_file(folder / Path(name).name, archive.read(name))
        paths = sorted(folder.glob("*.xml"))
    if not paths:
        raise ValueError(f"No documents in {report['rcept_no']}")
    return paths


def collect_financials(key, corp_code, report, folder):
    """Download the consolidated statements unless they are already there."""
    path = folder / "financials_cfs.json"
    if not path.exists():
        year, month = report["period"].split("-")
        data = fetch_json(
            key, "fnlttSinglAcntAll.json", corp_code=corp_code, bsns_year=year,
            reprt_code=REPORT_CODES[report["kind"], month], fs_div="CFS")
        # The API serves the current version, which could postdate as_of.
        if {row["rcept_no"] for row in data["list"]} != {report["rcept_no"]}:
            raise ValueError(f"Financials do not belong to {report['rcept_no']}")
        write_file(path, json.dumps(data, ensure_ascii=False, indent=2).encode())
    return path


def collect(config, key, raw_dir=RAW_DIR):
    as_of = date.fromisoformat(str(config["as_of"]))
    quarters = int(config["target"]["filings"]["quarterly"].removeprefix("last_"))
    archive = fetch_zip(key, "corpCode.xml")
    corp_codes = archive.read(archive.namelist()[0])
    return [
        collect_company(company, corp_codes, as_of, quarters, key, raw_dir)
        for company in [config["target"], *config["peers"]]
        if "dart" in company["sources"]
    ]


def collect_company(company, corp_codes, as_of, quarters, key, raw_dir):
    stock_code = company["tickers"]["local"].split(".")[0]
    corp_name = company["sources"]["dart"]["corp_name"]
    corp_code = find_corp_code(corp_codes, corp_name, stock_code)
    # last_reprt_at=N keeps originals, so a correction after as_of cannot hide one.
    rows = fetch_json(
        key, "list.json", corp_code=corp_code, pblntf_ty="A", last_reprt_at="N",
        bgn_de=f"{as_of - timedelta(days=LOOKBACK_DAYS):%Y%m%d}",
        end_de=f"{as_of:%Y%m%d}", page_count=100)["list"]
    reports = select_reports(rows, quarters)

    out_dir = raw_dir / stock_code
    documents = []
    for report in reports:
        folder = out_dir / report["rcept_no"]
        folder.mkdir(parents=True, exist_ok=True)
        paths = collect_documents(key, report, folder)
        paths.append(collect_financials(key, corp_code, report, folder))
        for path in paths:
            documents.append({
                "source_id": f"dart:{report['rcept_no']}:{path.name}",
                **report,
                "url": VIEWER_URL.format(rcept_no=report["rcept_no"]),
                "path": path.as_posix(),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            })

    manifest = {
        "company": corp_name,
        "corp_code": corp_code,
        "as_of": as_of.isoformat(),
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "documents": documents,
    }
    path = out_dir / "manifest.json"
    write_file(path, json.dumps(manifest, indent=2, ensure_ascii=False).encode())
    print(f"{stock_code}: {len(reports)} reports, {len(documents)} documents -> {path}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    load_dotenv()
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    collect(config, get_api_key())


if __name__ == "__main__":
    main()
