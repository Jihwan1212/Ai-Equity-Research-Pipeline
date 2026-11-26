"""Give every extracted fact an id that arguments must cite."""

import json
from pathlib import Path

from src.extract.schema import FinancialSnapshot, ManagementClaim

PROCESSED = Path("data/processed")
BASIS = {"quarter": "three months", "year_to_date": "year to date", "annual": "full year",
         "point_in_time": "balance"}


def load(name, model):
    path = PROCESSED / name
    return [model.model_validate(d) for d in json.loads(path.read_text(encoding="utf-8"))]


def display(value, currency):
    unit, name = (1e12, "trillion") if currency == "KRW" else (1e9, "billion")
    return f"{currency} {float(value) / unit:.2f} {name}"


def build():
    """Return {id: {kind, company, topic, text, source}}; unverified quotes are left out."""
    items = {}
    snapshots = load("financials.json", FinancialSnapshot) + load("snapshots.json", FinancialSnapshot)
    for snapshot in snapshots:
        for figure in snapshot.figures:
            if figure.value is None or not figure.source.quote_verified:
                continue
            label = f"{figure.segment} {figure.metric}" if figure.segment else figure.metric
            items[f"F{len(items) + 1:04d}"] = {
                "kind": "figure", "company": snapshot.company, "topic": figure.metric,
                "period": str(snapshot.period_end),
                "text": f"{snapshot.company} {label}, {BASIS[snapshot.basis]} ending "
                        f"{snapshot.period_end}: {display(figure.value, snapshot.currency)}",
                "source": figure.source.model_dump()}
    for claim in load("claims.json", ManagementClaim):
        if claim.source.quote_verified:
            items[f"C{len(items) + 1:04d}"] = {
                "kind": "claim", "company": claim.company, "topic": claim.topic,
                "period": str(claim.filing_date),
                "text": f"[{claim.statement_type}, filed {claim.filing_date}] {claim.claim}"
                        + (f" Guidance: {claim.guidance}" if claim.guidance else ""),
                "source": claim.source.model_dump()}
    valuation = json.loads((PROCESSED / "valuation.json").read_text(encoding="utf-8"))
    for text in valuation_lines(valuation):
        items[f"V{len(items) + 1:04d}"] = {
            "kind": "valuation", "company": "SK hynix", "topic": "valuation",
            "period": valuation["inputs"]["price_date"], "text": text,
            "source": {"source_id": "valuation.json; inputs: "
                       + ", ".join(valuation["inputs"]["source_ids"]), "quote": text}}
    return items


def valuation_lines(v):
    x = v["inputs"]
    yield (f"Price KRW {x['price']:,.0f} on {x['price_date']}; 2026 high close KRW "
           f"{x['high_2026']:,.0f} on {x['high_date']}; change {v['drawdown']:.1%}")
    yield (f"Market cap KRW {v['market_cap_tn']:.1f} trillion; net cash after tax payable and "
           f"buybacks KRW {v['net_cash_tn']:.1f} trillion; EV KRW {v['ev_tn']:.1f} trillion; "
           f"long-term investments are excluded")
    yield (f"P/E on annualized nine-month diluted EPS {v['pe_9m_annualized']:.1f}x; P/B {v['pbr']:.1f}x; "
           f"EV / annualized Q3 2026 operating profit {v['ev_to_annualized_quarter_ebit']:.1f}x; "
           f"EV / FY2025 operating profit {v['ev_to_last_year_ebit']:.1f}x")
    yield (f"Annualized nine-month free cash flow KRW {v['run_rate_fcf_tn']:.1f} trillion "
           f"(after accrued tax; includes a working-capital build); FY2025 free cash flow KRW "
           f"{v['fcf_annual_tn']:.1f} trillion")
    for rate, by_year in v["implied_normal_fcf_tn"].items():
        cells = ", ".join(f"{y} years {n:.1f}" for y, n in by_year.items())
        yield (f"Reverse DCF at a {rate} discount rate and 2% growth: normal free cash flow implied "
               f"by the price, KRW trillion per year, by years at the current run rate first: {cells}")
    for name, s in v["scenarios"].items():
        yield (f"Scenario {name} (assumption): {s['years']} years of {s['boom']} cash flow, then operating "
               f"profit KRW {s['profit_tn']:.0f} trillion; DCF value per share KRW {s['per_share']['dcf']:,.0f}")
