"""Charts for the report. Each returns a Chart; the report refuses charts without sources."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import PercentFormatter

OUT_DIR = Path("outputs/figures")
MAIN, ALERT, GRAYS, INK = "#1f4e79", "#c0392b", ["#7f8c8d", "#b4bcc2", "#dfe3e6"], "#222222"
plt.rcParams.update({
    "font.family": ["Apple SD Gothic Neo", "AppleGothic", "NanumGothic", "DejaVu Sans"], "axes.unicode_minus": False,
    "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": "#999999", "xtick.color": "#444444", "ytick.color": "#444444"})


@dataclass
class Chart:
    path: Path
    title: str
    sources: list
    as_of: str


def save(fig, name, title, sources, as_of, sample=False):
    if sample:
        fig.text(.5, .5, "SAMPLE", fontsize=46, color="#999999", alpha=.35, rotation=25,
                 ha="center", va="center")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{name}.png"
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
    return Chart(path, title, sources, as_of)


def football(scenarios, price, as_of, sources):
    names = {"dcf": "현금흐름(DCF)", "normal_pe": "정상이익 × PER", "pbr": "PBR 밴드"}
    fig, ax = plt.subplots(figsize=(7.4, 1.75))
    for row, (key, label) in enumerate(names.items()):
        values = [s["per_share"][key] / 1e4 for s in scenarios.values()]
        low, high = min(values), max(values)
        ax.barh(row, high - low, left=low, color=MAIN, height=.42)
        ax.plot([sorted(values)[1]] * 2, [row - .21, row + .21], color="white", lw=2)
        ax.text(low - 2, row, f"{low:.0f}", ha="right", va="center", fontsize=8.5)
        ax.text(high + 2, row, f"{high:.0f}", ha="left", va="center", fontsize=8.5)
    ax.axvline(price / 1e4, color=ALERT, lw=1.5)
    ax.text(price / 1e4 + 1.5, -.55, f"현재가 {price / 1e4:.1f}", color=ALERT, fontsize=8.5)
    ax.set_yticks(range(3), names.values())
    ax.set_ylim(2.5, -.9)
    ax.set_xlim(0, ax.get_xlim()[1] * 1.06)
    ax.set_xlabel("주당 가치 (만원). 흰 선은 중간 시나리오", fontsize=8)
    return save(fig, "football", "방법마다 답이 크게 달라, 현재가는 세 범위 중 둘의 안에 있다"
                if not price_outside(scenarios, price) else "방법마다 답이 크게 달라진다", sources, as_of)


def price_outside(scenarios, price):
    inside = 0
    for key in ("dcf", "normal_pe", "pbr"):
        values = [s["per_share"][key] for s in scenarios.values()]
        inside += min(values) <= price <= max(values)
    return inside != 2


def price_and_forward_pe(prices, trend, retrieved, as_of, sources, mark=None):
    """Forward P/E at the five dates Yahoo keeps; a longer consensus history is not available."""
    day = pd.Timestamp(retrieved)
    marks = {"90daysAgo": 90, "60daysAgo": 60, "30daysAgo": 30, "7daysAgo": 7, "current": 0}
    dates = [min(day - pd.Timedelta(days=n), prices.index[-1]) for n in marks.values()]
    pe = [prices[:d].iloc[-1] / trend[k] for d, k in zip(dates, marks)]
    recent = prices[dates[0]:]
    fig, ax = plt.subplots(figsize=(3.6, 2.15))
    ax.plot(recent.index, recent / 1e4, color=GRAYS[0], lw=1.4)
    ax.set_ylabel("주가 (만원)", color=GRAYS[0], fontsize=8)
    ax.set_ylim(0)
    ax.text(recent.index[0], recent.iloc[0] / 1e4 + 8, f"{recent.iloc[0] / 1e4:.0f}", fontsize=8)
    ax.text(recent.index[-1], recent.iloc[-1] / 1e4 + 8, f"{recent.iloc[-1] / 1e4:.1f}", fontsize=8, ha="right")
    if mark:  # (date, label) of an event worth pointing at
        when = pd.Timestamp(mark[0])
        ax.annotate(mark[1], (when, recent[:when].iloc[-1] / 1e4), xytext=(when, 28), fontsize=7,
                    color=ALERT, ha="center", arrowprops={"arrowstyle": "-", "color": ALERT, "lw": .8})
    right = ax.twinx()
    right.plot(dates, pe, color=MAIN, marker="o", lw=1.6)
    for n, (d, v) in enumerate(zip(dates, pe)):
        if n != 3:  # the last two dates are days apart
            right.text(d, v - .5, f"{v:.1f}배", color=MAIN, ha="left" if n == 0 else "center", fontsize=7.5, fontweight="bold")
    right.set_ylim(0, 5)
    right.set_ylabel("선행 PER (배)", color=MAIN, fontsize=8)
    ax.set_xticks([dates[0], dates[2], dates[4]], [f"{d:%m.%d}" for d in (dates[0], dates[2], dates[4])])
    change = trend["current"] / trend["90daysAgo"] - 1
    fall = recent.iloc[-1] / recent.iloc[0] - 1
    return save(fig, "price_pe", f"90일간 주가는 {-fall:.0%} 내렸지만 2027년 EPS 추정치는 {change:.0%} 올랐다",
                sources, as_of)


def implied_fall(v, as_of, sources):
    labels = ["'18→'19", "'18→\n'19~23\n평균", "'21→'23", "지금\n종료", "1년\n지속", "2년\n지속", "3년\n지속"]
    c, i = v["cycle"], v["implied"]["consensus"]
    values = [c["fall_2019"], c["after_2018_share"] - 1, c["fall_2023"],
              *(i[str(d)]["fall"] for d in (0, 1, 2, 3))]
    fig, ax = plt.subplots(figsize=(3.6, 2.15))
    ax.bar(range(7), [x * 100 for x in values], color=[GRAYS[0]] * 3 + [MAIN] * 4, width=.62)
    for n, x in enumerate(values):
        ax.text(n, x * 100 - 4, f"{x:.0%}", ha="center", va="top", fontsize=8, fontweight="bold")
    ax.axhline(0, color="#999999", lw=.8)
    ax.axvline(2.5, color="#999999", lw=.8, ls=":")
    ax.text(1, 6, "과거 이익 하락", ha="center", fontsize=8)
    ax.text(4.5, 6, "주가가 내포한 이익 하락", ha="center", fontsize=8, color=MAIN)
    ax.set_xticks(range(7), labels, fontsize=6.6)
    ax.set_yticks([])
    ax.set_ylim(-190, 20)
    ax.spines["left"].set_visible(False)
    return save(fig, "implied_fall", "호황이 길수록 주가가 내포한 이익 하락은 과거의 실제 하락에 가까워진다", sources, as_of)


def revenue_margin(quarters, as_of, sources):
    """quarters: list of (label, revenue tn, margin)."""
    labels, revenue, margin = zip(*quarters)
    fig, ax = plt.subplots(figsize=(3.6, 2.1))
    ax.bar(labels, revenue, color=[GRAYS[1]] * (len(labels) - 1) + [MAIN], width=.6)
    for n, r in enumerate(revenue):
        ax.text(n, r + 2, f"{r:.1f}조", ha="center", fontsize=8)
    ax.set_ylim(0, max(revenue) * 1.9)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    right = ax.twinx()
    right.plot(labels, [m * 100 for m in margin], color=ALERT if margin[-1] < margin[-2] else INK, marker="o", lw=1.4)
    for n, m in enumerate(margin):
        right.text(n, m * 100 + 5, f"{m:.0%}", ha="center", fontsize=8, fontweight="bold")
    right.set_ylim(-75, 100)
    right.set_yticks([])
    ax.tick_params(axis="x", labelsize=8)
    steps = [b - a for a, b in zip(margin, margin[1:])]
    return save(fig, "revenue_margin",
                f"매출은 1년 새 {revenue[-1] / revenue[0]:.1f}배가 됐고, 이익률 상승 폭은 "
                f"{steps[-2] * 100:.0f}%p에서 {steps[-1] * 100:.0f}%p로 줄었다", sources, as_of)


def revenue_mix(mix, as_of, sources):
    """mix: list of (label, dram share, nand share, other share)."""
    labels, *parts = zip(*mix)
    fig, ax = plt.subplots(figsize=(3.6, 2.1))
    bottom = np.zeros(len(labels))
    for name, values, color, ink in zip(("DRAM(HBM 포함)", "NAND", "기타"), parts,
                                        (MAIN, GRAYS[1], GRAYS[2]), ("white", INK, INK)):
        ax.bar(labels, np.array(values) * 100, bottom=bottom, color=color, width=.66, edgecolor="white")
        for n, x in enumerate(values):
            if x > .05:
                ax.text(n, bottom[n] + x * 50, f"{x:.0%}", ha="center", va="center", color=ink, fontsize=8)
        bottom += np.array(values) * 100
    ax.text(len(labels) - .5, parts[0][-1] * 50, "DRAM\n(HBM\n포함)", fontsize=7.5, va="center", color=MAIN)
    ax.text(len(labels) - .5, parts[0][-1] * 100 + parts[1][-1] * 50, "NAND", fontsize=7.5, va="center")
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="x", labelsize=7.5)
    return save(fig, "revenue_mix", f"DRAM 비중은 {min(parts[0]):.0%}~{max(parts[0]):.0%}에 머물러, "
                "이익 급증은 구성보다 가격의 결과다", sources, as_of)


def sensitivity(v, settings, price, as_of, sources):
    grid = np.array(v["sensitivity"]) / 1e4
    fig, ax = plt.subplots(figsize=(3.6, 2.1))
    ratio = grid / (price / 1e4) - 1
    cmap = matplotlib.colors.LinearSegmentedColormap.from_list("v", [ALERT, "#f4f4f4", MAIN])
    ax.imshow(np.clip(ratio, -1, 1), cmap=cmap, vmin=-1, vmax=1, aspect="auto")
    for r in range(grid.shape[0]):
        for c in range(grid.shape[1]):
            ax.text(c, r, f"{grid[r, c]:.0f}", ha="center", va="center", fontsize=8.5,
                    color="white" if ratio[r, c] > .6 else INK)
    ax.set_xticks(range(grid.shape[1]), [f"{m}배" for m in settings["multiples"]])
    ax.set_yticks(range(grid.shape[0]), [f"{m:.0%}" for m in settings["margins"]])
    ax.set_xlabel("정상이익 PER", fontsize=8)
    ax.set_ylabel("정상 영업이익률", fontsize=8)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    # The lowest margin that supports the price at the middle multiple.
    middle = grid.shape[1] // 2
    needed = next((settings["margins"][r] for r in range(grid.shape[0]) if ratio[r, middle] >= 0), None)
    title = (f"PER {settings['multiples'][middle]}배를 주면 정상 이익률 {needed:.0%} 근처에서 현재가가 설명된다"
             if needed else "현재가를 설명하려면 더 높은 이익률이 필요하다")
    return save(fig, "sensitivity", title, sources, as_of)


def timeline(events, as_of, sources):
    """events: list of (date, label, confirmed)."""
    fig, ax = plt.subplots(figsize=(7.4, 1.5))
    start = date.fromisoformat(as_of)
    days = [(d - start).days for d, _, _ in events]
    ax.plot([0, max(days) + 12], [0, 0], color="#999999", lw=1.2)
    for n, (x, (d, label, confirmed)) in enumerate(zip(days, events)):
        up = 1 if n % 2 == 0 else -1
        ax.plot([x, x], [0, up * .55], color="#bbbbbb", lw=.8)
        ax.scatter(x, 0, s=42, zorder=3, color=MAIN if confirmed else "white", edgecolor=MAIN)
        ax.text(x, up * .68, f"{d:%y.%m.%d}" if confirmed else f"{d:%y.%m}(예상)", ha="center",
                va="bottom" if up > 0 else "top", fontsize=7.5, color=MAIN, fontweight="bold")
        ax.text(x, up * (1.12 if up > 0 else 1.12), label, ha="center",
                va="bottom" if up > 0 else "top", fontsize=8)
    ax.set_ylim(-2.1, 2.1)
    ax.axis("off")
    return save(fig, "timeline", "계약과 공급을 확인할 사건이 앞으로 넉 달에 몰려 있다", sources, as_of)
