import io
import zipfile

import pytest
import requests

from src.collect import dart

# Synthetic responses shaped like DART's; receipt numbers are made up.
KEY = "secret-key"
CORP_XML = """<result><list><corp_code>00164779</corp_code><corp_name>SK하이닉스</corp_name>
<stock_code>000660</stock_code></list><list><corp_code>00126380</corp_code>
<corp_name>삼성전자</corp_name><stock_code>005930</stock_code></list></result>""".encode()
CONFIG = {
    "as_of": "2026-11-23",
    "target": {
        "tickers": {"local": "000660.KS"},
        "sources": {"dart": {"corp_name": "SK하이닉스"}},
        "filings": {"annual": "latest", "quarterly": "last_4"},
    },
    "peers": [
        {"tickers": {"local": "005930.KS"}, "sources": {"dart": {"corp_name": "삼성전자"}}},
        {"tickers": {"local": "MU"}, "sources": {"edgar": {"company": "Micron Technology"}}},
    ],
}


def row(name, number, day):
    return {"report_nm": name, "rcept_no": number, "rcept_dt": day}


ROWS = [
    row("분기보고서 (2026.09)", "7", "20261116"),
    row("[첨부추가]반기보고서 (2026.06)", "6", "20260901"),
    row("[기재정정]반기보고서 (2026.06)", "5", "20260820"),
    row("반기보고서 (2026.06)", "4", "20260814"),
    row("분기보고서 (2026.03)", "3", "20260515"),
    row("사업보고서 (2025.12)", "2", "20260317"),
    row("분기보고서 (2025.09)", "1", "20251114"),
    row("사업보고서 (2024.12)", "0", "20250319"),
]
BY_CODE = {("2025", "11011"): "2", ("2025", "11014"): "1", ("2026", "11013"): "3",
           ("2026", "11012"): "5", ("2026", "11014"): "7"}


def zipped(name, content):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


class Response:
    def __init__(self, data=None, content=b""):
        self.data, self.content = data, content

    def json(self):
        return self.data

    def raise_for_status(self):
        pass


@pytest.fixture
def calls(monkeypatch):
    log = []

    def get(url, params, timeout):
        endpoint = url.removeprefix(dart.API_URL)
        log.append((endpoint, params))
        if endpoint == "corpCode.xml":
            return Response(content=zipped("CORPCODE.xml", CORP_XML))
        if endpoint == "document.xml":
            return Response(content=zipped(f"{params['rcept_no']}.xml", "report"))
        if endpoint == "list.json":
            return Response({"status": "000", "message": "", "list": ROWS})
        number = BY_CODE[params["bsns_year"], params["reprt_code"]]
        return Response({"status": "000", "message": "", "list": [{"rcept_no": number}]})

    monkeypatch.setattr(dart.requests, "get", get)
    monkeypatch.setattr(dart, "REQUEST_INTERVAL", 0)
    return log


def test_select_uses_full_correction_and_latest_annual():
    selected = dart.select_reports(ROWS, 4)
    assert [r["rcept_no"] for r in selected] == ["2", "7", "5", "3", "1"]


def test_select_fails_when_reports_are_missing():
    with pytest.raises(ValueError, match="1 annual and 1 interim"):
        dart.select_reports([ROWS[0], ROWS[5]], 4)


def test_find_corp_code_rejects_wrong_company():
    with pytest.raises(ValueError, match="expected"):
        dart.find_corp_code(CORP_XML, "삼성전자", "000660")


def test_api_key_is_required(monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="DART_API_KEY"):
        dart.get_api_key()


def test_network_error_does_not_leak_key(monkeypatch):
    def fail(url, params, timeout):
        raise requests.ConnectionError(f"{url}?crtfc_key={params['crtfc_key']}")

    monkeypatch.setattr(dart.requests, "get", fail)
    with pytest.raises(RuntimeError) as error:
        dart.fetch(KEY, "list.json")
    assert KEY not in str(error.value)
    assert error.value.__suppress_context__


def test_financials_from_another_version_are_rejected(calls, tmp_path):
    report = {"rcept_no": "4", "kind": "반기보고서", "period": "2026-06"}
    with pytest.raises(ValueError, match="do not belong"):
        dart.collect_financials(KEY, "00164779", report, tmp_path)


def test_collect_and_rerun(calls, tmp_path):
    manifests = dart.collect(CONFIG, KEY, tmp_path)
    assert [m["corp_code"] for m in manifests] == ["00164779", "00126380"]
    assert all(len(m["documents"]) == 10 for m in manifests)  # 5 x (original + financials)
    listing = next(params for endpoint, params in calls if endpoint == "list.json")
    assert listing["end_de"] == "20261123"
    assert KEY not in (tmp_path / "000660/manifest.json").read_text()

    calls.clear()
    again = dart.collect(CONFIG, KEY, tmp_path)
    assert [m["documents"] for m in again] == [m["documents"] for m in manifests]
    assert [endpoint for endpoint, _ in calls] == ["corpCode.xml", "list.json", "list.json"]
