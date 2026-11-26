"""Build the research report: python -m src.report.build_memo [--final]

--final refuses to build until the author's conclusion is filled in and every chart and
table cites a source.
"""

import argparse
import json
import os
import re
import sys
from datetime import date
from html import escape
from pathlib import Path

import pandas as pd
import yaml
from lxml import html as lxml_html

from src.report import charts

PROCESSED, OUT_PATH = Path("data/processed"), Path("outputs/memo.pdf")
CONCLUSION, TEXT = Path("outputs/conclusion.yaml"), Path("config/report.yaml")
STYLE = Path(__file__).with_name("style.css")
TRILLION = 1e12
LEVELS = {"ok": "정상", "watch": "주의", "alert": "경고"}


def read_json(name):
    return json.loads((PROCESSED / name).read_text(encoding="utf-8"))


def figures(company, names=("financials.json", "snapshots.json")):
    """{(basis, period end, metric, segment): value}; the first file wins."""
    values = {}
    for name in names:
        for s in read_json(name):
            if s["company"] == company:
                for f in s["figures"]:
                    if f["value"] is not None and f["source"]["quote_verified"]:
                        key = (s["basis"], s["period_end"], f["metric"], normal_segment(f["segment"]))
                        values.setdefault(key, float(f["value"]))
    return values


def normal_segment(segment):
    return "NAND" if segment and segment.lower().startswith("nand") else segment


def quarter(values, end, metric, segment=None):
    """Reported quarter, or the year less nine months for the fourth."""
    value = values.get(("quarter", end, metric, segment))
    if value is None and end.endswith("-12-31"):
        value = (values["annual", end, metric, segment]
                 - values["year_to_date", f"{end[:4]}-09-30", metric, segment])
    return value


def target_quarters(values, ends):
    return [(label(e), quarter(values, e, "revenue") / TRILLION,
             quarter(values, e, "operating_profit") / quarter(values, e, "revenue")) for e in ends]


def label(end):
    return f"{end[2:4]}.{(int(end[5:7]) + 2) // 3}Q" + ("*" if end.endswith("12-31") else "")


def target_mix(values, ends):
    rows = []
    for end in ends:
        total = quarter(values, end, "revenue")
        dram, nand = (quarter(values, end, "revenue", s) / total for s in ("DRAM", "NAND"))
        rows.append((label(end), dram, nand, 1 - dram - nand))
    return rows


def micron_per_share():
    """Equity per share and the share count behind reported EPS, from the 10-K's iXBRL."""
    manifest = json.loads(Path("data/raw/edgar/MU/manifest.json").read_text())
    path = next(d["path"] for d in manifest["documents"]
                if d["form"] == "10-K" and Path(d["path"]).name.startswith("mu-"))
    found = {}
    for e in lxml_html.fromstring(Path(path).read_bytes()).iter("ix:nonfraction"):
        name = e.get("name").removeprefix("us-gaap:")
        if name in ("StockholdersEquity", "EarningsPerShareBasic", "NetIncomeLoss"):
            text = e.text_content().strip().replace(",", "")
            if text[:1].isdigit():
                found.setdefault(name, float(text) * 10 ** int(e.get("scale") or 0))
    return found["StockholdersEquity"] / (found["NetIncomeLoss"] / found["EarningsPerShareBasic"])


def samsung_per_share():
    rows = json.loads(next(Path("data/raw/dart/005930").glob("20261116*/financials_cfs.json"))
                      .read_text(encoding="utf-8"))["list"]
    get = lambda account, field: next(float(r[field]) for r in rows
                                      if r["account_id"] == account and r["sj_div"] in ("BS", "IS"))
    shares = (get("ifrs-full_ProfitLossAttributableToOwnersOfParent", "thstrm_add_amount")
              / get("ifrs-full_BasicEarningsLossPerShare", "thstrm_add_amount"))
    return get("ifrs-full_EquityAttributableToOwnersOfParent", "thstrm_amount") / shares


def close(ticker):
    return float(pd.read_csv(f"data/raw/prices/{ticker}.csv", index_col="date")["Close"].iloc[-1])


def peer_rows(v, consensus):
    hynix, samsung, micron = (figures(n) for n in ("SK hynix", "Samsung Electronics", "Micron Technology"))
    eps = {n: c["eps_trend"] for n, c in consensus["companies"].items()}
    year, nine = "2026-09-03", "2026-05-28"
    mu = lambda metric: micron["annual", year, metric, None] - micron["year_to_date", nine, metric, None]
    end = "2026-09-30"
    ratio = lambda x, basis, e, a, b: x[basis, e, a, None] / x[basis, e, b, None]
    return [
        ("SK하이닉스", ratio(hynix, "quarter", end, "operating_profit", "revenue"), v["forward_pe"],
         v["pbr_now"], ratio(hynix, "year_to_date", end, "capex", "revenue")),
        ("Micron", mu("operating_profit") / mu("revenue"),
         close("MU") / eps["Micron Technology"]["0y"]["current"], close("MU") / micron_per_share(),
         ratio(micron, "annual", year, "capex", "revenue")),
        ("삼성전자(전사)", ratio(samsung, "quarter", end, "operating_profit", "revenue"),
         close("005930.KS") / eps["Samsung Electronics"]["+1y"]["current"],
         close("005930.KS") / samsung_per_share(),
         ratio(samsung, "year_to_date", end, "capex", "revenue")),
    ]


def shade(value, values, color="31,78,121"):
    low, high = min(values), max(values)
    return f"background: rgba({color},{.06 + .34 * (value - low) / (high - low or 1):.2f})"


def peer_table(rows):
    formats = [lambda x: f"{x:.1%}", lambda x: f"{x:.1f}배", lambda x: f"{x:.1f}배", lambda x: f"{x:.1%}"]
    columns = list(zip(*rows))[1:]
    body = ""
    for row in rows:
        cells = "".join(f'<td style="{shade(x, col)}">{fmt(x)}</td>'
                        for x, col, fmt in zip(row[1:], columns, formats))
        body += f"<tr><td>{row[0]}</td>{cells}</tr>"
    return ("<table><thead><tr><th>회사</th><th>분기 영업이익률</th><th>선행 PER(2027년)</th><th>PBR</th>"
            f"<th>CAPEX/매출</th></tr></thead><tbody>{body}</tbody></table>")


def matrix(v, price):
    names = {"bust_like_2023": "2023년형 불황", "mid_cycle": "중간", "contract_covered": "계약 방어"}
    body = ""
    for key, s in v["scenarios"].items():
        boom = "호황 즉시 종료" if not s["years"] else f"2027 추정 수준 {s['years']}년"
        cells = ""
        for method in ("dcf", "normal_pe", "pbr"):
            value = s["per_share"][method]
            kind = "up" if value >= price else "down"
            cells += f'<td><b>{value / 1e4:.0f}</b> <span class="{kind}">{value / price - 1:+.0%}</span></td>'
        body += (f"<tr><td>{names[key]}</td><td>{boom} → 영업이익 {s['profit_tn']:.0f}조원<br>"
                 f"(정점의 {s['profit_share']:.0%})</td>{cells}</tr>")
    return ("<table><thead><tr><th>시나리오</th><th>가정</th><th>DCF</th><th>정상이익 PER</th><th>PBR</th></tr>"
            f"</thead><tbody>{body}</tbody></table>")


def thesis_table(theses, cite, fill):
    body = ""
    for t in theses:
        kind = {"검증됨": "ok", "부분": "watch", "미검증": "alert"}[t["status"]]
        body += (f'<tr><td>{t["side"]}</td><td class="text"><b>{fill(t["point"])}</b><br>{fill(t["evidence"])} '
                 f'{cite(t["sources"])}</td><td class="text"><span class="light {kind}"></span>{t["status"]}'
                 f'<br><small>{t["note"]}</small></td><td class="text">{t["breaks"]}</td></tr>')
    return ('<table class="wide"><thead><tr><th></th><th>논거와 근거</th><th>검증 상태</th><th>틀렸다고 볼 조건</th>'
            f"</tr></thead><tbody>{body}</tbody></table>")


def view_table(views, cite, fill):
    """Outside opinions and what the filings say about them."""
    body = ""
    for v in views:
        kind = {"일치": "ok", "부분": "watch", "미검증": "alert"}[v["status"]]
        body += (f'<tr><td class="text">{fill(v["claim"])}</td><td class="text">{v["who"]} {cite(v["sources"])}</td>'
                 f'<td class="text">{fill(v["check"])} {cite(v["check_sources"])}</td>'
                 f'<td class="text"><span class="light {kind}"></span>{v["status"]}</td></tr>')
    return ('<table class="views"><thead><tr><th>시장의 목소리</th><th>누가</th><th>공시·데이터로 확인한 것</th><th>판정</th>'
            f"</tr></thead><tbody>{body}</tbody></table>")


def kpi_table(kpis, cite, fill):
    body = "".join(
        f'<tr><td>{k["name"]}</td><td class="text">{fill(k["now"])}</td><td class="text">{k["rule"]}</td>'
        f'<td class="text"><span class="light {k["level"]}"></span>{LEVELS[k["level"]]}</td>'
        f'<td class="text">{fill(k["why"])} {cite([k["source"]])}</td></tr>' for k in kpis)
    return ("<table><thead><tr><th>지표</th><th>현재</th><th>경고 기준</th><th>상태</th><th>이유</th></tr></thead>"
            f"<tbody>{body}</tbody></table>")


def chart_html(chart):
    return (f'<figure><figcaption>{chart.title}</figcaption><img src="{chart.path.resolve().as_uri()}">'
            f'<p class="src">출처 [{", ".join(chart.sources)}] · 기준일 {chart.as_of}</p></figure>')


def source_line(ids, as_of):
    return f'<p class="src">출처 [{", ".join(ids)}] · 기준일 {as_of}</p>'


def problems(chart_list, text, conclusion):
    """Reasons a final report cannot be built."""
    found = [f"차트 {c.path.name}: 출처 ID 없음" for c in chart_list if not c.sources]
    found += [f"차트 {c.path.name}: 기준일 없음" for c in chart_list if not c.as_of]
    used = [s for c in chart_list for s in c.sources] + [s for t in text["theses"] for s in t["sources"]]
    used += [s for v in text.get("views", []) for s in v["sources"] + v["check_sources"]]
    found += [f"정의되지 않은 출처 {s}" for s in sorted(set(used) - set(text["sources"]))]
    if not (conclusion.get("stance") and conclusion.get("conviction")
            and len(conclusion.get("reasons") or []) >= 3):
        found.append("outputs/conclusion.yaml: 작성자 결론이 비어 있음")
    return found


def build_html(config, final=False):
    v, text = read_json("valuation.json"), yaml.safe_load(TEXT.read_text(encoding="utf-8"))
    conclusion = yaml.safe_load(CONCLUSION.read_text(encoding="utf-8"))
    consensus = json.loads(Path("data/raw/consensus.json").read_text())
    x, as_of, price = v["inputs"], str(config["as_of"]), v["inputs"]["price"]
    prices = pd.read_csv(f"data/raw/prices/{config['target']['tickers']['local']}.csv",
                         index_col="date", parse_dates=True)["Close"]
    trend = consensus["companies"][config["target"]["name"]]["eps_trend"]["+1y"]
    values = figures("SK hynix")
    ends = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    quarters, i = target_quarters(values, ends), v["implied"]["consensus"]
    stock = lambda e: values["point_in_time", e, "inventory", None]
    percent = lambda value: f"{value:.0%}"
    facts = {
        "drawdown": percent(-v["drawdown"]), "high": f"{x['high_2026'] / 1e4:.1f}", "forward_pe": f"{v['forward_pe']:.1f}",
        "fall_0": percent(-i["0"]["fall"]), "fall_3": percent(-i["3"]["fall"]),
        "fall_avg": percent(1 - v["cycle"]["after_2018_share"]),
        "fall_2_inv": percent(-v["implied_with_investments"]["2"]["fall"]),
        "net_cash": f"{v['net_cash_tn']:.0f}", "investments": f"{v['investments_per_share']:,.0f}",
        "after_share": percent(v["cycle"]["after_2018_share"]),
        "bust": f"{v['scenarios']['bust_like_2023']['per_share']['dcf'] / 1e4:.0f}",
        "margin": f"{quarters[-1][2]:.1%}", "eps_30d": f"{trend['current'] / trend['30daysAgo'] - 1:+.0%}",
        "inventory_growth": f"{stock(ends[-1]) / stock(ends[-2]) - 1:+.0%}",
        "revenue_growth": f"{quarters[-1][1] / quarters[-2][1] - 1:+.0%}",
        "fall_2": percent(-i["2"]["fall"]), "price": f"{price:,.0f}",
        # With costs fixed, a price cut of p lowers operating profit by p / margin.
        "price_cut_profit": percent(.2 / quarters[-1][2]),
        "price_cut_margin": percent((quarters[-1][2] - .2) / .8)}
    fill = lambda s: re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(s.format(**facts), quote=False))
    cite = lambda ids: f"<sup>[{','.join(ids)}]</sup>"

    c = {
        "football": charts.football(v["scenarios"], price, as_of, ["S2", "S13"]),
        "pe": charts.price_and_forward_pe(prices, trend, consensus["retrieved"], as_of, ["S2", "S3", "S16"],
                                          ("2026-11-20", "11.20 BNP\nMicron 하향")),
        "fall": charts.implied_fall(v, as_of, ["S4", "S13"]),
        "quarters": charts.revenue_margin(quarters, as_of, ["S1"]),
        "mix": charts.revenue_mix(target_mix(values, ends), as_of, ["S6", "S11"]),
        "grid": charts.sensitivity(v, config["valuation"]["sensitivity"], price, as_of, ["S13"]),
        "timeline": charts.timeline([(e["date"], e["label"], e["confirmed"]) for e in text["events"]],
                                    as_of, ["S10", "S14"])}
    found = problems(list(c.values()), text, conclusion)
    if final and found:
        raise SystemExit("최종본을 만들 수 없음:\n- " + "\n- ".join(found))

    low, high = (f(s["per_share"]["dcf"] for s in v["scenarios"].values()) for f in (min, max))
    cards = [("현재가", f"{price / 1e4:.1f}만원", f"{x['high_date'][5:].replace('-', '.')} 고점 대비 {v['drawdown']:.0%}", "S2"),
             ("2027년 선행 PER", f"{v['forward_pe']:.1f}배", f"{consensus['companies']['SK hynix']['analysts']}개 추정 평균", "S3"),
             ("시나리오 가치(DCF)", f"{low / 1e4:.0f}~{high / 1e4:.0f}만원", "주당, 할인율 12%", "S13"),
             ("하락 / 상승 여력", f"{low / price - 1:.0%} / {high / price - 1:+.0%}", "확률 아님, 가정의 범위", "S13")]
    card_html = '<div class="tiles">' + "".join(
        f'<div class="tile"><div class="label">{a}<sup>[{s}]</sup></div><div class="value">{b}</div>'
        f'<div class="note">{n}</div></div>' for a, b, n, s in cards) + "</div>"
    if conclusion.get("stance"):
        reasons = "".join(f"<li>{escape(r)}</li>" for r in conclusion.get("reasons") or [])
        verdict = (f"<strong>작성자 판단: {escape(conclusion['stance'])} "
                   f"(확신도 {escape(str(conclusion['conviction']))})</strong><ul>{reasons}</ul>")
    else:
        verdict = f"<strong>AI 제안 (작성자 판단 전)</strong><p>{fill(text['proposal'])}</p>"
    pair = lambda a, b: f'<div class="charts">{chart_html(a)}{chart_html(b)}</div>'
    sections = [
        ("투자 요약", f'<p class="lead">{fill(text["lead"])}</p>{card_html}{chart_html(c["football"])}'
                  f'<div class="callout">{verdict}</div>'),
        ("시장의 가정", pair(c["pe"], c["fall"]) + f"<p>{fill(text['reads']['market'])}</p>"
         + view_table(text["views"], cite, fill)),
        ("기업과 경쟁 구도", pair(c["quarters"], c["mix"]) + peer_table(peer_rows(v, consensus))
         + source_line(["S1", "S2", "S3", "S12"], as_of)
         + '<p class="note">* 4분기는 연간에서 9개월 누적을 뺀 계산값. HBM 매출은 공시되지 않아 DRAM에 포함. Micron은 회계연도 '
         '2027년(8월 말 무렵 종료) 추정치와 4분기(계산값) 이익률, 색이 진할수록 큰 값.</p>'
         + f"<p>{fill(text['reads']['business'])}</p>"),
        ("강세와 약세", thesis_table(text["theses"], cite, fill)),
        ("밸류에이션", '<div class="charts"><div class="cell">' + matrix(v, price)
         + '<p class="src">단위 만원, 현재가 대비. 출처 [S1, S4, S13] · 기준일 ' + as_of + "</p></div>"
         + chart_html(c["grid"]) + f"</div><p>{fill(text['reads']['valuation'])}</p>"
         + '<p class="note">불황의 이익은 2018년 이익 정점 뒤 5년(2019~2023년) 평균 비율을 적용. 정점은 영업이익 기준(분기 연환산)이며 주가 고점과 다름. 중간 25%·계약 방어 35%는 가정. 배수는 2016~2025년 말 '
         f"범위의 최저·25%·중앙값. 이익→현금 전환율은 2013~2025년 합계 {v['cycle']['conversion']:.0%}. "
         "민감도는 최근 4개 분기 매출 기준. 장기투자자산은 모두 제외.</p>"),
        ("촉매와 모니터링", chart_html(c["timeline"]) + kpi_table(text["kpis"], cite, fill)
         + '<p class="note">채운 점은 공시에 나온 날짜, 빈 점은 과거 관행에 따른 예상. 경고 기준은 제안.</p>'),
    ]
    body = "".join(f"<h2><b>{n}</b><span>{t}</span></h2>{h}" for n, (t, h) in enumerate(sections))
    source_html = "".join(f"<p><b>[{k}]</b> {escape(s)}</p>" for k, s in text["sources"].items())
    state = "" if final else " · 초안"
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{text['title']}</title></head><body>
<header><div class="kicker">000660.KS / SKHY · 메모리 반도체{state}</div><h1>{text['title']}</h1>
<div class="meta">기준일 {as_of} · AI 워크플로우로 공시 원문을 분석하고 사람이 판단</div></header>
<div class="footer">{text['title']}{state}</div>{body}
<div class="sources">{source_html}</div></body></html>"""


def write_pdf(html, path):
    if sys.platform == "darwin":  # where Homebrew installs pango
        os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib:/usr/local/lib")
    from weasyprint import CSS, HTML
    path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html).write_pdf(path, stylesheets=[CSS(filename=str(STYLE))])


def run(config, final=False):
    write_pdf(build_html(config, final), OUT_PATH)
    print(f"report -> {OUT_PATH}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    parser.add_argument("--final", action="store_true", help="check everything, drop the draft mark")
    args = parser.parse_args()
    run(yaml.safe_load(Path(args.config).read_text(encoding="utf-8")), args.final)


if __name__ == "__main__":
    main()
