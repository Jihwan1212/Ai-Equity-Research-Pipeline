# Asia Semiconductor Thesis Engine

An AI-assisted research workflow that turns primary sources (filings, earnings materials, price data)
into an investment thesis, a bear case, and a monitoring plan for one Asian semiconductor company
and its cross-border peers. The final investment judgment is made by a human, and every judgment is logged.

## Principles (do not violate)

1. **Human makes the final call.** Agents propose; the author accepts or rejects. Every accept/reject goes to `outputs/judgment_log.md` with a reason.
2. **No number without a source.** Every figure in any output must carry `source_id` + page/section. Unsourced claims are flagged, not silently kept.
3. **Primary sources first.** Filings and company IR materials over news and secondary summaries.
4. **No copyrighted third-party text in the repo.** Do not commit analyst report text, paywalled transcripts, or news articles. Store only our own summaries plus citations. `data/raw/` is gitignored.
5. **Secrets stay out of git.** API keys live in `.env` only; `.env.example` lists the variable names.

## Target (edit before running)

See `config/target.yaml`:
- `target`: the company the thesis is about
- `peers`: 3-5 cross-border peers in the same value chain (KR / JP / TW / US-listed)
- `filings`: which reports to pull (latest annual + last 4 quarters)

## Pipeline

```
[1 collect] -> [2 extract] -> [3 analyze] -> [4 verify] -> [5 human judgment]
```

| Stage | Module | What it does |
|---|---|---|
| 1 collect | `src/collect/` | DART OpenAPI (KR), EDINET API (JP), SEC EDGAR (US-listed / 20-F filers), IR PDFs placed manually in `data/raw/ir/`, prices via pykrx / yfinance |
| 2 extract | `src/extract/` | Claude API with structured output into Pydantic schemas (`schema.py`). Non-English sources are normalized to English fields while keeping the original-language quote for verification |
| 3 analyze | `src/analyze/` | Bull agent and Bear agent (tool-calling loop over extracted data, each must cite). Reverse DCF: growth implied by current price vs. our estimate. Catalyst timeline |
| 4 verify | `src/verify/` | `number_check.py`: every figure in agent output is re-matched against extracted tables (tolerance rules in code). `citation_check.py`: a separate Claude call checks each claim against the cited original passage |
| 5 human | `outputs/` | Author reviews, writes `judgment_log.md`, finalizes `memo.md`, defines KPIs in `kpi_tracker.csv` |

## Core schemas (`src/extract/schema.py`)

- `FinancialSnapshot`: company, period, currency, revenue by segment, gross/operating margin, capex, inventory, source refs
- `ManagementClaim`: topic, claim, guidance (numeric if given), original-language quote, source ref
- `Argument`: side (bull/bear), claim, evidence list (source refs), what would falsify it
- `Catalyst`: event, expected timing, direction, observable signal
- `SourceRef`: source_id, doc type, url or file path, page/section

## Claude API usage

- SDK: `anthropic` (Python). Model names are set in `config/models.yaml`, never hardcoded.
- Use a cheaper model for bulk extraction and a stronger model for bull/bear reasoning and verification.
- Use tool use for the agent loop (tools: `get_financials`, `get_claims`, `get_peer_table`, `get_price_history`).
- Use prompt caching for long filings that are queried repeatedly.
- Prompts live in `prompts/*.md` and are versioned in git; do not inline long prompts in code.
- Log every API call (model, tokens, cost estimate) to `outputs/run_log.jsonl`.

## Directory layout

```
CLAUDE.md
README.md                  # English, for reviewers
.env.example
config/target.yaml
config/models.yaml
prompts/extract.md  bull.md  bear.md  verifier.md
src/collect/  dart.py  edinet.py  edgar.py  prices.py
src/extract/  schema.py  extractor.py
src/analyze/  agents.py  tools.py  valuation.py  catalysts.py
src/verify/   number_check.py  citation_check.py
src/report/   build_memo.py
notebooks/    01_peer_comps.ipynb  02_reverse_dcf.ipynb
data/raw/        # gitignored
data/processed/  # extracted JSON, committed only if no third-party text
outputs/      memo.md  judgment_log.md  kpi_tracker.csv  run_log.jsonl
tests/
```

## Conventions

- Python 3.11+, virtualenv, dependencies pinned in `requirements.txt`.
- pandas for tables, pydantic for schemas, matplotlib for charts in notebooks.
- Small, single-purpose functions; each stage runnable alone: `python -m src.collect.dart`, etc.
- One command for the full run: `python -m src.run --config config/target.yaml`.
- Commit after each working stage with a clear message.

## Judgment log format (`outputs/judgment_log.md`)

```
## [date] <claim id>
- Agent said: ...
- Checked against: <source ref>
- Decision: accept / reject / modify
- Reason: ...
```

## 3-day milestones

- Day 1: target and peers fixed, stage 1-2 working, extracted JSON for target + peers
- Day 2: stage 3-4 working, reverse DCF notebook, first bull/bear draft with verification report
- Day 3: human review, judgment log, final memo, README with architecture diagram and sample output
