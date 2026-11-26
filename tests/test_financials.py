import json
from datetime import date

from src.extract import financials

DOCUMENT = {"source_id": "s", "report_name": "분기보고서 (2026.09)", "form": "10-Q",
            "period": "2026-09", "url": "u"}


def test_read_dart_separates_quarter_ytd_and_balances(tmp_path):
    def row(statement, account, amount, cumulative=None):
        return {"sj_div": statement, "sj_nm": "n", "account_id": account, "account_nm": "a",
                "thstrm_amount": amount, "thstrm_add_amount": cumulative, "currency": "KRW"}

    path = tmp_path / "f.json"
    capex = "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
    path.write_text(json.dumps({"list": [
        row("IS", "ifrs-full_Revenue", "100", "250"), row("BS", "ifrs-full_Inventories", "7"),
        row("CF", capex, "30"), row("CF", "ifrs-full_ProfitLoss", "99"),
        row("SCE", "ifrs-full_ProfitLoss", "98")]}))
    items = {(basis, f.metric): f.value
             for (_, basis, _), f in financials.read_dart({**DOCUMENT, "path": str(path)})}
    assert items == {("quarter", "revenue"): 100, ("year_to_date", "revenue"): 250,
                     ("point_in_time", "inventory"): 7, ("year_to_date", "capex"): 30}


def test_read_xbrl_keeps_totals_and_products_only(tmp_path):
    def context(name, member=""):
        segment = (f'<xbrli:segment><xbrldi:explicitMember dimension="x">{member}'
                   f'</xbrldi:explicitMember></xbrli:segment>' if member else "")
        return (f'<xbrli:context id="{name}"><xbrli:entity>{segment}</xbrli:entity><xbrli:period>'
                '<xbrli:startDate>2026-02-27</xbrli:startDate>'
                '<xbrli:endDate>2026-05-28</xbrli:endDate></xbrli:period></xbrli:context>')

    def fact(name, value, sign=""):
        return ('<ix:nonFraction name="us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"'
                f' contextRef="{name}" scale="6" {sign}>{value}</ix:nonFraction>')

    path = tmp_path / "f.htm"
    path.write_text("<html><body>" + context("t") + context("d", "mu:DRAMProductsMember")
                    + context("o", "mu:OtherMember") + fact("t", "41,456")
                    + fact("d", "31,328") + fact("o", "5") + fact("t", "—") + "</body></html>")
    items = list(financials.read_xbrl({**DOCUMENT, "path": str(path)}))
    assert [(f.segment, f.value) for _, f in items] == [(None, 41456000000), ("DRAM", 31328000000)]
    assert items[0][0] == (date(2026, 5, 28), "quarter", "USD")
