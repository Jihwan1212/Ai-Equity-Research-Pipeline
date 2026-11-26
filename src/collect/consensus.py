"""Snapshot consensus EPS from Yahoo Finance: python -m src.collect.consensus

Secondary source, and only today's view is available, so the retrieval date is stored.
"""

import argparse
import json
from datetime import date
from pathlib import Path

import yaml
import yfinance

OUT_PATH = Path("data/raw/consensus.json")


def collect(config):
    result = {"retrieved": str(date.today()), "companies": {}}
    for company in [config["target"], *config["peers"]]:
        ticker = company["tickers"]["local"]
        trend = yfinance.Ticker(ticker).eps_trend
        estimate = yfinance.Ticker(ticker).earnings_estimate
        if trend is None or trend.empty or "+1y" not in trend.index:
            print(f"{ticker}: no consensus")
            continue
        result["companies"][company["name"]] = {
            "ticker": ticker,
            "eps_trend": {p: {k: float(v) for k, v in trend.loc[p].items() if k not in
                              ("currency", "methodology")} for p in ("0y", "+1y")},
            "low": float(estimate.loc["+1y", "low"]), "high": float(estimate.loc["+1y", "high"]),
            "analysts": int(estimate.loc["+1y", "numberOfAnalysts"])}
    OUT_PATH.write_text(json.dumps(result, indent=2))
    print(f"consensus {result['retrieved']} -> {OUT_PATH}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    collect(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
