"""Collect daily closes up to as_of from Yahoo Finance: python -m src.collect.prices"""

import argparse
from datetime import date, timedelta
from pathlib import Path

import yaml
import yfinance

RAW_DIR = Path("data/raw/prices")
START = "2016-01-01"


def collect(config, raw_dir=RAW_DIR):
    as_of = date.fromisoformat(str(config["as_of"]))
    raw_dir.mkdir(parents=True, exist_ok=True)
    tickers = []
    for company in [config["target"], *config["peers"]]:
        tickers += [t for k, t in company["tickers"].items() if k in ("local", "us_adr")]
    for ticker in tickers:
        history = yfinance.Ticker(ticker).history(
            start=START, end=str(as_of + timedelta(days=1)), auto_adjust=False)
        if history.empty:
            print(f"{ticker}: no data")
            continue
        history.index = history.index.date
        history[["Close"]].to_csv(raw_dir / f"{ticker}.csv", index_label="date")
        print(f"{ticker}: {len(history)} days to {history.index[-1]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    collect(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
