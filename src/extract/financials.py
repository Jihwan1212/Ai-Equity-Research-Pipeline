"""Read consolidated figures from machine-readable filings, without the Claude API.

python -m src.extract.financials

DART statements are JSON. Micron's 10-K/10-Q tag each number with inline XBRL.
"""

import argparse
import calendar
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml
from lxml import html

from src.extract import schema

RAW_DIR = Path("data/raw")
OUT_PATH = Path("data/processed/financials.json")

DART_METRICS = {
    "ifrs-full_Revenue": "revenue",
    "ifrs-full_GrossProfit": "gross_profit",
    "dart_OperatingIncomeLoss": "operating_profit",
    "ifrs-full_ProfitLoss": "net_income",
    "ifrs-full_Inventories": "inventory",
    "ifrs-full_CashAndCashEquivalents": "cash",
    "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "capex",
}
XBRL_METRICS = {
    "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "us-gaap:GrossProfit": "gross_profit",
    "us-gaap:OperatingIncomeLoss": "operating_profit",
    "us-gaap:NetIncomeLoss": "net_income",
    "us-gaap:InventoryNet": "inventory",
    "us-gaap:CashAndCashEquivalentsAtCarryingValue": "cash",
    "us-gaap:PaymentsToAcquirePropertyPlantAndEquipment": "capex",
}
XBRL_PRODUCTS = {"mu:DRAMProductsMember": "DRAM", "mu:NANDProductsMember": "NAND"}


def make_item(document, section, tag, quote, metric, segment, value, end, basis, currency):
    source = schema.SourceRef(
        source_id=document["source_id"],
        doc_type=document.get("form") or document["report_name"],
        url=document["url"], path=document["path"], section=section,
        passage_id=tag, quote=quote, quote_verified=True)
    figure = schema.Figure(metric=metric, segment=segment, value=value, source=source)
    return (end, basis, currency), figure


def read_dart(document):
    year, month = map(int, document["period"].split("-"))
    end = date(year, month, calendar.monthrange(year, month)[1])
    rows = json.loads(Path(document["path"]).read_text(encoding="utf-8"))["list"]
    for row in rows:
        metric = DART_METRICS.get(row["account_id"])
        statement = row["sj_div"]
        if not metric or statement not in ("BS", "IS", "CIS", "CF"):
            continue
        if metric == "net_income" and statement == "CF":  # cash-flow starting line, year to date
            continue
        amounts = [(row["thstrm_amount"], dart_basis(statement, month))]
        if statement in ("IS", "CIS") and month != 12:
            amounts.append((row.get("thstrm_add_amount"), "year_to_date"))
        for amount, basis in amounts:
            if amount:
                yield make_item(
                    document, row["sj_nm"], row["account_id"],
                    f"{row['account_nm']} {amount}", metric, None, Decimal(amount),
                    end, basis, row["currency"])


def dart_basis(statement, month):
    if statement == "BS":
        return "point_in_time"
    if month == 12:
        return "annual"
    return "quarter" if statement in ("IS", "CIS") else "year_to_date"


def read_contexts(root):
    """Map XBRL context id to (start, end, product); skip any other breakdown."""
    contexts = {}
    for context in root.iter("xbrli:context"):
        dates, members, segments = {}, [], False
        for element in context.iter():
            name = element.tag if isinstance(element.tag, str) else ""
            if name in ("xbrli:startdate", "xbrli:enddate", "xbrli:instant"):
                dates[name] = date.fromisoformat(element.text.strip())
            elif name == "xbrldi:explicitmember":
                members.append(element.text.strip())
            elif name == "xbrli:segment":
                segments = True
        product = XBRL_PRODUCTS.get(members[0]) if len(members) == 1 else None
        if segments and not product:
            continue
        end = dates.get("xbrli:enddate") or dates["xbrli:instant"]
        contexts[context.get("id")] = (dates.get("xbrli:startdate"), end, product)
    return contexts


def xbrl_basis(start, end):
    if start is None:
        return "point_in_time"
    days = (end - start).days
    if days < 100:
        return "quarter"
    return "annual" if days > 350 else "year_to_date"


def read_xbrl(document):
    root = html.fromstring(Path(document["path"]).read_bytes())
    contexts = read_contexts(root)
    for element in root.iter("ix:nonfraction"):
        metric = XBRL_METRICS.get(element.get("name"))
        if not metric or element.get("contextref") not in contexts:
            continue
        printed = element.text_content().strip()
        if not printed[:1].isdigit():  # a dash
            continue
        start, end, product = contexts[element.get("contextref")]
        value = Decimal(printed.replace(",", "")) * Decimal(10) ** int(element.get("scale") or 0)
        if element.get("sign") == "-":
            value = -value
        yield make_item(
            document, "Inline XBRL", element.get("name"), printed, metric, product, value,
            end, xbrl_basis(start, end), "USD")


def read_company(company):
    """Figures keyed by period; a later filing replaces an earlier one's comparative."""
    tickers, documents = company["tickers"], []
    if "dart" in company["sources"]:
        path = RAW_DIR / "dart" / tickers["local"].split(".")[0] / "manifest.json"
        documents += [(d, read_dart) for d in json.loads(path.read_text(encoding="utf-8"))["documents"]
                      if d["path"].endswith(".json")]
    elif "edgar" in company["sources"]:
        path = RAW_DIR / "edgar" / tickers["local"] / "manifest.json"
        documents += [(d, read_xbrl) for d in json.loads(path.read_text(encoding="utf-8"))["documents"]
                      if d["form"] in ("10-K", "10-Q")]
    figures = {}
    for document, read in sorted(documents, key=lambda item: item[0]["filing_date"]):
        for period, figure in read(document):
            figures[(*period, figure.metric, figure.segment)] = figure
    return figures


def build_snapshots(config):
    snapshots = []
    for company in [config["target"], *config["peers"]]:
        groups = {}
        for (end, basis, currency, _, _), figure in read_company(company).items():
            groups.setdefault((end, basis, currency), []).append(figure)
        snapshots += [
            schema.FinancialSnapshot(company=company["name"], period_end=end, basis=basis,
                                     currency=currency, figures=figures)
            for (end, basis, currency), figures in sorted(groups.items())]
    return snapshots


def run(config):
    snapshots = build_snapshots(config)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(
        [s.model_dump(mode="json") for s in snapshots], ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"{len(snapshots)} snapshots -> {OUT_PATH}")
    return snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    run(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
