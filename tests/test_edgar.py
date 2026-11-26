from pathlib import Path

import pytest
import yaml

from src.collect import edgar

# Synthetic responses shaped like EDGAR's; the filings themselves are made up.
ROWS = [
    ("0000000001-26-000005", "6-K", "2026-11-24", "2026-09-30", ""),
    ("0000000001-26-000004", "6-K", "2026-11-23", "2026-09-30", ""),
    ("0000000001-26-000003", "424B4", "2026-07-09", "", ""),
    ("0000000001-26-000002", "F-1/A", "2026-07-06", "", ""),
    ("0000000001-26-000001", "F-1", "2026-06-24", "", ""),
]
KEYS = ("accessionNumber", "form", "filingDate", "reportDate", "items")
SUBMISSIONS = {
    "name": "SK hynix Inc.",
    "filings": {"recent": {k: list(v) for k, v in zip(KEYS, zip(*ROWS))}},
}
TICKERS = {"0": {"ticker": "SKHY", "cik_str": 123, "title": "SK hynix Inc."}}
NAMES = ["d1d6k.htm", "dex991.htm", "deck.pdf", "R1.htm", "g1.jpg",
         "0000000001-26-000004-index.html", "0000000001-26-000004-index-headers.html"]


class Response:
    def __init__(self, data=None, content=b""):
        self.data, self.content = data, content

    def json(self):
        return self.data

    def raise_for_status(self):
        pass


class Session:
    def __init__(self):
        self.urls = []

    def get(self, url, timeout):
        self.urls.append(url)
        if url == edgar.TICKERS_URL:
            return Response(TICKERS)
        if "submissions" in url:
            return Response(SUBMISSIONS)
        if url.endswith("index.json"):
            return Response({"directory": {"item": [{"name": n} for n in NAMES]}})
        return Response(content=url.encode())


@pytest.fixture(autouse=True)
def no_delay(monkeypatch):
    monkeypatch.setattr(edgar, "REQUEST_INTERVAL", 0)


def test_select_respects_as_of_and_prefers_final_prospectus():
    selected = edgar.select_filings(edgar.parse_filings(SUBMISSIONS), "2026-11-23", 4)
    assert [f["form"] for f in selected] == ["424B4", "6-K"]
    assert selected[1]["filingDate"] == "2026-11-23"


def test_select_before_final_prospectus_uses_latest_amendment():
    selected = edgar.select_filings(edgar.parse_filings(SUBMISSIONS), "2026-07-07", 4)
    assert [f["form"] for f in selected] == ["F-1/A"]


def test_select_keeps_only_latest_20f_and_includes_6k_amendments():
    filings = [dict(zip(KEYS, (str(i), form, day, "", ""))) for i, (form, day) in enumerate(
        [("6-K/A", "2028-05-01"), ("20-F", "2028-04-01"), ("20-F", "2027-04-01")])]
    selected = edgar.select_filings(filings, "2028-12-31", 4)
    assert [f["filingDate"] for f in selected] == ["2028-04-01", "2028-05-01"]


def test_select_domestic_filer():
    filings = [dict(zip(KEYS, (str(i), form, day, "", items))) for i, (form, day, items) in enumerate([
        ("10-K", "2026-12-01", ""), ("10-K", "2026-10-09", ""), ("8-K", "2026-10-01", "5.02"),
        ("8-K", "2026-09-30", "2.02,9.01"), ("10-Q", "2026-06-25", ""),
        ("8-K", "2026-06-24", "2.02,9.01"), ("10-Q", "2026-03-19", "")])]
    selected = edgar.select_filings(filings, "2026-11-23", 1)
    assert [(f["form"], f["filingDate"]) for f in selected] == [
        ("10-K", "2026-10-09"), ("10-Q", "2026-06-25"), ("8-K", "2026-09-30")]


def test_find_cik_rejects_wrong_company():
    with pytest.raises(ValueError, match="expected"):
        edgar.find_cik(TICKERS, "SKHY", "Micron Technology")


def test_user_agent_is_required(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(SystemExit, match="SEC_USER_AGENT"):
        edgar.make_session()


def test_collect_with_project_config_and_rerun(tmp_path):
    config = yaml.safe_load(Path("config/target.yaml").read_text(encoding="utf-8"))
    config["as_of"] = "2026-11-23"
    config["peers"] = [p for p in config["peers"] if "edgar" not in p["sources"]]
    [manifest] = edgar.collect(config, Session(), tmp_path)
    assert len(manifest["documents"]) == 6  # 2 filings x 3 documents
    assert {Path(d["path"]).name for d in manifest["documents"]} == {
        "d1d6k.htm", "dex991.htm", "deck.pdf"}
    assert all(Path(d["path"]).is_file() for d in manifest["documents"])
    assert len({d["source_id"] for d in manifest["documents"]}) == 6

    rerun = Session()
    [again] = edgar.collect(config, rerun, tmp_path)
    assert again["documents"] == manifest["documents"]
    assert not any(u.endswith((".htm", ".pdf")) for u in rerun.urls)
