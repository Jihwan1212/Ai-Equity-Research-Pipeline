"""What does the current price assume? python -m src.analyze.valuation

Reverse DCF: cash flow stays at a boom level for D years, then drops at once to a normal
level N and grows slowly. Solve for the N that justifies the price, convert it to operating
profit with the company's own cash conversion since 2013, and compare the implied fall with
past cycles.
"""

import argparse
import json
from pathlib import Path

import pandas as pd
import yaml

OUT_PATH = Path("data/processed/valuation.json")
TRILLION = 1e12
TAX_FOR_HISTORY = 0.25
SHARES_BEFORE_2026 = 728_002_365  # issued shares, DART 20260317000635


def equity_value(run_rate, normal, years, rate, growth, net_cash):
    """Year-end cash flows: `years` at the run rate, then `normal` growing forever."""
    harvest = sum(run_rate / (1 + rate) ** t for t in range(1, years + 1))
    terminal = normal / (rate - growth) / (1 + rate) ** years
    return net_cash + harvest + terminal


def implied_normal(price_equity, run_rate, years, rate, growth, net_cash):
    without = equity_value(run_rate, 0, years, rate, growth, net_cash)
    return (price_equity - without) * (rate - growth) * (1 + rate) ** years


def read_rows(folder):
    rows = json.loads((folder / "financials_cfs.json").read_text(encoding="utf-8"))["list"]
    return {(r["sj_div"], r["account_nm"]): r for r in rows}


def amount(rows, statement, name, field="thstrm_amount"):
    return float(rows[statement, name][field])


def load_inputs(config):
    target, settings = config["target"], config["valuation"]
    code = target["tickers"]["local"].split(".")[0]
    base = Path("data/raw/dart") / code
    documents = json.loads((base / "manifest.json").read_text(encoding="utf-8"))["documents"]
    folders = {d["period"]: base / d["rcept_no"] for d in documents}
    latest, annual = max(folders), next(d["period"] for d in documents if d["kind"] == "사업보고서")
    raw = json.loads((folders[latest] / "financials_cfs.json").read_text(encoding="utf-8"))["list"]
    rows, year = read_rows(folders[latest]), read_rows(folders[annual])

    def pick(account, statement, field="thstrm_amount", source=raw):
        return sum(float(r[field]) for r in source
                   if r["account_id"] == account and r["sj_div"] == statement and r.get(field))

    borrowings = (pick("ifrs-full_CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings", "BS")
                  + pick("ifrs-full_LongtermBorrowings", "BS"))
    tax, tax_before = (pick("ifrs-full_CurrentTaxLiabilities", "BS", f)
                       for f in ("thstrm_amount", "frmtrm_amount"))
    if not borrowings or not tax:
        raise ValueError("Borrowings or tax liabilities not found in DART statements")
    capex = "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
    operating = amount(rows, "CF", "영업활동 현금흐름")
    year_raw = list(year.values())
    prices = pd.read_csv(f"data/raw/prices/{target['tickers']['local']}.csv", index_col="date")["Close"]
    liquid = (amount(rows, "BS", "현금및현금성자산") + amount(rows, "BS", "단기금융상품")
              + sum(float(r["thstrm_amount"]) for (s, n), r in rows.items()
                    if s == "BS" and n == "단기투자자산"))
    return {
        "price": float(prices.iloc[-1]), "price_date": prices.index[-1],
        "high_2026": float(prices["2026":].max()), "high_date": prices["2026":].idxmax(),
        "shares": settings["shares"]["value"],
        "liquid_assets": liquid, "borrowings": borrowings, "tax_payable": tax,
        "buyback_after_quarter": settings["buyback_total"]["value"]
        - amount(rows, "CF", "자기주식의 취득"),
        "equity": amount(rows, "BS", "지배기업의 소유지분"),
        "operating_cash_9m": operating, "capex_9m": pick(capex, "CF"),
        "tax_accrued_9m": tax - tax_before,
        "fcf_annual": amount(year, "CF", "영업활동 현금흐름") - pick(capex, "CF", source=year_raw),
        "operating_profit_quarter": pick("dart_OperatingIncomeLoss", "CIS"),
        "operating_profit_year": pick("dart_OperatingIncomeLoss", "CIS", source=year_raw),
        "operating_profit_9m": pick("dart_OperatingIncomeLoss", "CIS", "thstrm_add_amount"),
        "tax_rate": amount(rows, "CIS", "법인세비용", "thstrm_add_amount")
        / amount(rows, "CIS", "법인세비용차감전순이익", "thstrm_add_amount"),
        "revenue_ttm": pick("ifrs-full_Revenue", "CIS", "thstrm_add_amount")
        + pick("ifrs-full_Revenue", "CIS", source=year_raw)
        - pick("ifrs-full_Revenue", "CIS", "frmtrm_add_amount"),
        "long_term_investments": amount(rows, "BS", "장기투자자산"),
        "latest": latest, "annual": annual,
        "eps_diluted_9m": float(next(r["thstrm_add_amount"] for r in raw if r["account_id"]
                                     == "ifrs-full_DilutedEarningsLossPerShare")),
        "source_ids": [f"dart:{folders[p].name}:financials_cfs.json" for p in (latest, annual)]
        + [settings["shares"]["source"], settings["buyback_total"]["source"],
           f"yfinance:{target['tickers']['local']}"],
    }


def read_cycle(code):
    """How far profit fell after past peaks, and how much of it became free cash flow."""
    path = Path("data/raw/history") / f"{code}.json"
    years = {int(y): v for y, v in json.loads(path.read_text()).items()}
    profit = {y: v["operating_profit"] for y, v in years.items()}
    after_2018 = [profit[y] for y in range(2019, 2024)]
    return {
        "years": years,
        "conversion": sum(v["operating_cash"] - v["capex"] for v in years.values())
        / sum(profit.values()),
        "fall_2019": profit[2019] / profit[2018] - 1,
        "fall_2023": profit[2023] / profit[2021] - 1,
        "after_2018_share": sum(after_2018) / len(after_2018) / profit[2018]}


def history_multiples(code, ticker, shares):
    """Year-end P/B and price to five-year average after-tax operating profit."""
    years = read_cycle(code)["years"]
    prices = pd.read_csv(f"data/raw/prices/{ticker}.csv", index_col="date")["Close"]
    pbr, normal_pe = [], []
    for year in range(2016, 2026):
        cap = float(prices[:f"{year}-12-31"].iloc[-1]) * shares
        pbr.append(cap / years[year]["equity"])
        average = sum(years[y]["operating_profit"] for y in range(year - 4, year + 1)
                      if y in years) / sum(y in years for y in range(year - 4, year + 1))
        if average > 0:
            normal_pe.append(cap / (average * (1 - TAX_FOR_HISTORY)))
    return pd.Series(pbr), pd.Series(normal_pe)


def evaluate_cycle(x, settings, cycle, pbr, normal_pe, next_year_eps):
    """Implied fall by boom length, scenarios by method, and a sensitivity grid."""
    cap, shares = x["price"] * x["shares"], x["shares"]
    net_cash = (x["liquid_assets"] - x["borrowings"] - x["tax_payable"]
                - x["buyback_after_quarter"])
    peak = x["operating_profit_quarter"] * 4
    reported = (x["operating_cash_9m"] - x["capex_9m"] - x["tax_accrued_9m"]) / 9 * 12
    after_tax = x["operating_profit_9m"] * (1 - x["tax_rate"]) / 9 * 12
    booms = {"reported": reported, "consensus": next_year_eps * shares * reported / after_tax}
    rate, growth = settings["base_rate"], settings["terminal_growth"]

    def implied(boom, years, cash):
        normal = implied_normal(cap, booms[boom], years, rate, growth, cash)
        profit = normal / cycle["conversion"]
        return {"normal_fcf_tn": normal / TRILLION, "profit_tn": profit / TRILLION,
                "fall": profit / peak - 1}

    years_list = settings["years_at_run_rate"]
    scenarios = {}
    for name, s in settings["scenarios"].items():
        share = cycle["after_2018_share"] if s["profit_share"] == "history" else s["profit_share"]
        profit = share * peak
        dcf = equity_value(booms[s["boom"]], profit * cycle["conversion"], s["years"], rate,
                           growth, net_cash)
        earnings = profit * (1 - x["tax_rate"])
        quantile = s["multiple_quantile"]
        # Earnings methods also keep the cash made during the boom, as the DCF does.
        harvest = equity_value(booms[s["boom"]], 0, s["years"], rate, growth, net_cash)
        values = {
            "dcf": dcf,
            "normal_pe": harvest + earnings * normal_pe.quantile(quantile) / (1 + rate) ** s["years"],
            "pbr": x["equity"] * pbr.quantile(quantile)}
        scenarios[name] = {**s, "profit_share": share, "profit_tn": profit / TRILLION,
                           "pe": float(normal_pe.quantile(quantile)), "pbr_multiple": float(pbr.quantile(quantile)),
                           "per_share": {k: float(v / shares) for k, v in values.items()}}
    margins, multiples = settings["sensitivity"]["margins"], settings["sensitivity"]["multiples"]
    return {
        "cycle": {k: v for k, v in cycle.items() if k != "years"},
        "history": cycle["years"], "peak_profit_tn": peak / TRILLION,
        "booms_tn": {k: v / TRILLION for k, v in booms.items()}, "tax_rate": x["tax_rate"],
        "implied": {b: {d: implied(b, d, net_cash) for d in years_list} for b in booms},
        "implied_with_investments": {
            d: implied("consensus", d, net_cash + x["long_term_investments"]) for d in years_list},
        "investments_per_share": x["long_term_investments"] / shares,
        "pbr_now": cap / x["equity"], "pbr_history": [float(v) for v in pbr],
        "normal_pe_history": [float(v) for v in normal_pe], "scenarios": scenarios,
        "sensitivity": [[(x["revenue_ttm"] * m * (1 - x["tax_rate"]) * k + net_cash) / shares
                         for k in multiples] for m in margins],
        "forward_pe": x["price"] / next_year_eps}


def evaluate(x, settings):
    cap = x["price"] * x["shares"]
    net_cash = (x["liquid_assets"] - x["borrowings"] - x["tax_payable"]
                - x["buyback_after_quarter"])
    run_rate = (x["operating_cash_9m"] - x["capex_9m"] - x["tax_accrued_9m"]) / 9 * 12
    growth = settings["terminal_growth"]
    implied = {
        f"{rate:.0%}": {
            years: implied_normal(cap, run_rate, years, rate, growth, net_cash) / TRILLION
            for years in settings["years_at_run_rate"]}
        for rate in settings["discount_rates"]}
    return {
        "inputs": x, "market_cap_tn": cap / TRILLION, "net_cash_tn": net_cash / TRILLION,
        "ev_tn": (cap - net_cash) / TRILLION, "run_rate_fcf_tn": run_rate / TRILLION,
        "fcf_annual_tn": x["fcf_annual"] / TRILLION, "drawdown": x["price"] / x["high_2026"] - 1,
        "pbr": cap / x["equity"],
        "ev_to_annualized_quarter_ebit": (cap - net_cash) / (x["operating_profit_quarter"] * 4),
        "ev_to_last_year_ebit": (cap - net_cash) / x["operating_profit_year"],
        "pe_9m_annualized": x["price"] / (x["eps_diluted_9m"] / 9 * 12),
        "implied_normal_fcf_tn": implied}


def run(config):
    x, settings = load_inputs(config), config["valuation"]
    ticker = config["target"]["tickers"]["local"]
    code = ticker.split(".")[0]
    consensus = json.loads(Path("data/raw/consensus.json").read_text())
    trend = consensus["companies"][config["target"]["name"]]["eps_trend"]["+1y"]
    result = evaluate(x, settings)
    result.update(evaluate_cycle(x, settings, read_cycle(code), *history_multiples(
        code, ticker, SHARES_BEFORE_2026), trend["current"]))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"valuation -> {OUT_PATH}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    args = parser.parse_args()
    run(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
