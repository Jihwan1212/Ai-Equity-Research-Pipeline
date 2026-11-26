from pathlib import Path

import pytest

from src.report import build_memo
from src.report.charts import Chart

TEXT = {"theses": [{"sources": ["S1"]}], "sources": {"S1": "x"}}
DONE = {"stance": "관찰", "conviction": "중", "reasons": ["a", "b", "c"]}


def chart(sources):
    return Chart(Path("a.png"), "t", sources, "2026-11-23")


def test_final_passes_when_complete():
    assert build_memo.problems([chart(["S1"])], TEXT, DONE) == []


@pytest.mark.parametrize("sources, conclusion, message", [
    ([], DONE, "출처 ID 없음"),
    (["S9"], DONE, "정의되지 않은 출처 S9"),
    (["S1"], {**DONE, "reasons": ["a"]}, "작성자 결론"),
    (["S1"], {"stance": ""}, "작성자 결론"),
])
def test_final_is_blocked(sources, conclusion, message):
    assert message in build_memo.problems([chart(sources)], TEXT, conclusion)[0]


def test_fourth_quarter_is_the_year_less_nine_months():
    values = {("annual", "2025-12-31", "revenue", None): 97.0,
              ("year_to_date", "2025-09-30", "revenue", None): 64.0}
    assert build_memo.quarter(values, "2025-12-31", "revenue") == 33.0
    assert build_memo.label("2025-12-31") == "25.4Q*"
