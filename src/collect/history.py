"""Collect annual results across past cycles from DART: python -m src.collect.history"""

import argparse
import json
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.collect import dart

OUT_DIR = Path("data/raw/history")
REPORTS = (2015, 2018, 2021, 2023, 2025)  # each annual report holds three years
FIELDS = ("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")
METRICS = {  # ifrs_ was the prefix before 2019
    "Revenue": "revenue", "EquityAttributableToOwnersOfParent": "equity",
    "CashFlowsFromUsedInOperatingActivities": "operating_cash",
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "capex",
    "dart_OperatingIncomeLoss": "operating_profit"}


def read_report(data, year):
    """Yield (year, metric, value) from one annual report."""
    for row in data["list"]:
        name = row["account_id"].removeprefix("ifrs-full_").removeprefix("ifrs_")
        if name not in METRICS or row["sj_div"] not in ("BS", "IS", "CIS", "CF"):
            continue
        for offset, field in enumerate(FIELDS):
            if row.get(field):
                yield year - offset, METRICS[name], float(row[field])


def collect(config, key):
    target = config["target"]
    stock_code = target["tickers"]["local"].split(".")[0]
    archive = dart.fetch_zip(key, "corpCode.xml")
    corp_code = dart.find_corp_code(
        archive.read(archive.namelist()[0]), target["sources"]["dart"]["corp_name"], stock_code)
    years = {}
    for year in REPORTS:  # later reports overwrite restated years
        data = dart.fetch_json(key, "fnlttSinglAcntAll.json", corp_code=corp_code,
                               bsns_year=str(year), reprt_code="11011", fs_div="CFS")
        for y, metric, value in read_report(data, year):
            years.setdefault(y, {})[metric] = value
            years[y]["source_id"] = f"dart:{data['list'][0]['rcept_no']}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{stock_code}.json"
    path.write_text(json.dumps(dict(sorted(years.items())), indent=2))
    print(f"{len(years)} years -> {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    load_dotenv()
    collect(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")), dart.get_api_key())


if __name__ == "__main__":
    main()
