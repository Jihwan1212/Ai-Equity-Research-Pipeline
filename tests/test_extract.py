from types import SimpleNamespace

import pytest

from src.extract import extractor, schema
from src.extract.passages import Passage, read_passages, split_chunks

MODELS = {"extract": {"model": "test-model", "effort": "low", "max_tokens": 100},
          "prices": {"test-model": {"input": 2, "output": 10}}}
DOCUMENT = {"company": "SK hynix", "source_id": "dart:1:1.xml", "report_name": "분기보고서",
            "filing_date": "2026-11-16", "url": "u", "path": "1.xml"}
PASSAGE = Passage("P0001", "4. 매출", "매출액 | 1,234 | (56)\n장기공급 계약을 체결하고 있습니다.")


def figure(**changes):
    return schema.RawFigure(**{
        "metric": "revenue", "segment": None, "period_end": "2026-09-30", "basis": "quarter",
        "currency": "KRW", "value_as_printed": "1,234", "scale": 1000000, "is_negative": False,
        "passage_id": "P0001", "quote": "매출액 | 1,234", **changes})


CLAIM = schema.RawClaim(
    topic="long_term_agreements", statement_type="fact", claim="Has LTAs.", guidance=None,
    passage_id="P0001", quote="장기공급 계약을 체결하고 있습니다.")


class Client:
    def __init__(self, stop_reason="end_turn"):
        self.calls, self.stop_reason = 0, stop_reason
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kwargs):
        self.calls += 1
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get_final_message(self):
        return SimpleNamespace(
            model="test-model", stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
            parsed_output=schema.Extraction(figures=[figure()], claims=[CLAIM]))


@pytest.fixture(autouse=True)
def paths(monkeypatch, tmp_path):
    monkeypatch.setattr(extractor, "OUT_DIR", tmp_path / "processed")
    monkeypatch.setattr(extractor, "RUN_LOG", tmp_path / "outputs/run_log.jsonl")


def test_read_edgar_keeps_rows_and_sections(tmp_path):
    path = tmp_path / "a.htm"
    path.write_text("<html><body><p>Item 7. MD&amp;A</p><p>Sales <b>rose</b>.</p><table><tr>"
                    "<td>Revenue</td><td>$</td><td>41</td></tr></table></body></html>")
    [passage] = read_passages(path)
    assert passage.section == "Item 7. MD&A"
    assert passage.text == "Item 7. MD&A\nSales rose.\nRevenue | $ | 41"


def test_line_breaks_in_a_cell_do_not_join_numbers(tmp_path):
    path = tmp_path / "a.htm"
    path.write_text("<html><body><table><tr><td>Net</td><td>39,775<br>174,044</td>"
                    "<td><div>1</div><div>2</div></td><td>4<b>1</b><!-- x -->5</td></tr></table>"
                    "</body></html>")
    assert read_passages(path)[0].text == "Net | 39,775 174,044 | 1 2 | 415"


def test_sections_follow_uppercase_headings(tmp_path):
    path = tmp_path / "a.htm"
    path.write_text("<html><body><p>BUSINESS</p><p>a</p><div>13 | 2026 10-K</div><p>TAXATION</p><p>b</p></body></html>")
    assert [p.section for p in read_passages(path)] == ["BUSINESS", "TAXATION"]


def test_read_dart_selects_sections(tmp_path):
    path = tmp_path / "a.xml"
    path.write_text(
        "<DOCUMENT><BODY><TITLE>I. 회사의 개요</TITLE><P>제외</P>"
        "<TITLE>II. 사업의 내용</TITLE><P>포함1</P>"
        "<TITLE>III. 재무에 관한 사항</TITLE><TITLE>8. 재고자산 (연결)</TITLE>"
        "<TABLE><TR><TE>재고</TE><TE>9</TE></TR></TABLE>"
        "<TITLE>7. 재고자산</TITLE><P>별도제외</P></BODY></DOCUMENT>", encoding="utf-8")
    text = "\n".join(p.text for p in read_passages(path))
    assert "포함1" in text and "재고 | 9" in text
    assert "제외" not in text


def test_split_chunks_keeps_every_passage():
    passages = [Passage(f"P{i}", "", "x" * 50_000) for i in range(5)]
    chunks = split_chunks(passages)
    assert len(chunks) == 3
    assert [p for c in chunks for p in c] == passages


@pytest.mark.parametrize("changes, expected", [
    ({}, 1234000000),
    ({"value_as_printed": "(56)", "quote": "(56)", "is_negative": True}, -56000000),
    ({"value_as_printed": "234"}, None),  # only part of the printed number
    ({"value_as_printed": "999"}, None),
])
def test_parse_value(changes, expected):
    assert extractor.parse_value(figure(**changes)) == expected


def test_quotes_are_verified_against_the_cited_passage():
    result = schema.Extraction(figures=[
        figure(), figure(quote="매출액 | 9,999"), figure(passage_id="P9999")], claims=[CLAIM])
    [snapshot], [claim] = extractor.build_outputs([(DOCUMENT, [PASSAGE], result)])
    assert [f.source.quote_verified for f in snapshot.figures] == [True, False, False]
    assert claim.source.quote_verified and claim.source.section == "4. 매출"


def test_chunk_is_logged_and_not_paid_for_twice():
    client = Client()
    first = extractor.extract_chunk(client, MODELS, "s", [PASSAGE])
    assert extractor.extract_chunk(client, MODELS, "s", [PASSAGE]) == first
    assert client.calls == 1
    assert '"cost_usd": 0.003' in extractor.RUN_LOG.read_text()


def test_refusal_is_logged_but_not_stored():
    with pytest.raises(RuntimeError, match="refusal"):
        extractor.extract_chunk(Client("refusal"), MODELS, "s", [PASSAGE])
    assert "refusal" in extractor.RUN_LOG.read_text()
    assert not (extractor.OUT_DIR / "chunks").exists()


def test_estimate_does_not_call_api(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["extractor"])
    monkeypatch.setattr(extractor, "load_documents", lambda config: [])
    monkeypatch.setattr(extractor.anthropic, "Anthropic", lambda: pytest.fail("API used"))
    extractor.main()
    assert "0 calls" in capsys.readouterr().out


def test_product_revenue_note_is_relevant():
    assert extractor.RELEVANT.search("21. 매출액 (연결)\nDRAM | NAND Flash")


def test_only_relevant_new_passages_are_selected(monkeypatch):
    passages = {"a": [Passage("P1", "", "HBM demand"), Passage("P2", "", "dividends")],
                "b": [Passage("P1", "", "HBM demand"),
                      Passage("P2", "ITEM 1A. RISK FACTORS", "HBM risk")]}
    monkeypatch.setattr(extractor, "read_passages", passages.get)
    selected = list(extractor.select_passages(
        [{"path": "a", "form": "10-K"}, {"path": "b", "form": "10-Q"}]))
    assert selected == [({"path": "a", "form": "10-K"}, passages["a"][:1])]
