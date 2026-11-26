"""Tools the bull and bear agents use to read evidence."""

import pandas as pd

COMPANY = {"type": "string", "enum": ["SK hynix", "Micron Technology", "Samsung Electronics"]}


def tool(name, description, properties):
    return {"name": name, "description": description, "strict": True, "input_schema": {
        "type": "object", "properties": properties, "required": list(properties),
        "additionalProperties": False}}


TOOLS = [
    tool("get_financials", "Reported figures of one company, with evidence ids.", {"company": COMPANY}),
    tool("get_claims", "Statements from one company's filings, with evidence ids. "
         "statement_type matters: third_party and media_response are not company views.",
         {"company": COMPANY}),
    tool("get_peer_table", "Latest reported revenue, operating profit and inventory per company.", {}),
    tool("get_price_history", "Month-end closes since 2025 for SK hynix.", {}),
    tool("get_valuation", "Current multiples, reverse DCF and scenarios, with evidence ids.", {}),
    tool("submit_arguments", "Submit the final arguments. Call once, when done.", {
        "arguments": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["claim", "evidence", "falsified_by"],
            "properties": {
                "claim": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "falsified_by": {"type": "string"}}}}}),
]


def lines(items, keep):
    return "\n".join(f"{i}: {e['text']}" for i, e in items.items() if keep(e)) or "none"


def call(name, arguments, items):
    company = arguments.get("company")
    if name == "get_financials":
        return lines(items, lambda e: e["kind"] == "figure" and e["company"] == company
                     and e["period"] >= "2025-01")
    if name == "get_claims":
        return lines(items, lambda e: e["kind"] == "claim" and e["company"] == company)
    if name == "get_valuation":
        return lines(items, lambda e: e["kind"] == "valuation")
    if name == "get_peer_table":
        return lines(items, lambda e: e["kind"] == "figure" and e["period"] >= "2026-08"
                     and e["topic"] in ("revenue", "operating_profit", "inventory"))
    if name == "get_price_history":
        prices = pd.read_csv("data/raw/prices/000660.KS.csv", index_col="date", parse_dates=True)
        return prices["2025":].resample("ME").last().to_string()
    raise ValueError(f"Unknown tool {name}")
