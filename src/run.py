"""Run the pipeline and write outputs/memo.pdf: python -m src.run

Uses filings already collected. --collect downloads new ones. Never calls the Claude API;
claims extracted earlier with src.extract.extractor are included in the report.
"""

import argparse
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.analyze import valuation
from src.collect import consensus, dart, edgar, history, prices
from src.extract import financials
from src.report import build_memo


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    parser.add_argument("--collect", action="store_true", help="download filings first")
    args = parser.parse_args()
    load_dotenv()
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if args.collect:
        edgar.collect(config, edgar.make_session())
        dart.collect(config, dart.get_api_key())
        prices.collect(config)
        history.collect(config, dart.get_api_key())
        consensus.collect(config)
    financials.run(config)
    valuation.run(config)
    build_memo.run(config)


if __name__ == "__main__":
    main()
