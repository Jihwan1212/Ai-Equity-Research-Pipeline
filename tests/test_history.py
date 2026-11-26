from src.collect.history import read_report


def test_read_report_spreads_three_years_and_both_prefixes():
    data = {"list": [
        {"account_id": "ifrs_Revenue", "sj_div": "CIS", "thstrm_amount": "3", "frmtrm_amount": "2",
         "bfefrmtrm_amount": "1"},
        {"account_id": "dart_OperatingIncomeLoss", "sj_div": "SCE", "thstrm_amount": "9"}]}
    assert list(read_report(data, 2018)) == [
        (2018, "revenue", 3.0), (2017, "revenue", 2.0), (2016, "revenue", 1.0)]
