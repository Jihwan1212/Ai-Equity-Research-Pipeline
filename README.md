# Asia Semiconductor Thesis Engine

Turns primary filings in Korean and English into a cited bull case, bear case and valuation for SK hynix and its peers. Agents propose; a person decides.

```
DART, EDGAR, prices -> collect -> extract -> bull / bear agents -> verify -> person decides -> memo.pdf
                                  |           (tool-calling loop)   |
                 code: statements, iXBRL                number match (code)
                 Claude: claims, segments               citation check (Claude)
```

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # PDF output also needs pango
cp .env.example .env                                                  # add your keys

.venv/bin/python -m src.run --collect                  # filings, prices, statements, valuation, PDFs (no Claude API)
.venv/bin/python -m src.extract.extractor              # cost estimate only
.venv/bin/python -m src.extract.extractor --run        # billed
.venv/bin/python -m src.analyze.agents --run           # billed
.venv/bin/python -m src.verify.citation_check --run    # billed
.venv/bin/python -m pytest
```

Outputs: `outputs/memo.pdf` (the report; `python -m src.report.build_memo --final` requires the conclusion in `outputs/conclusion.yaml`), `outputs/judgment_log.md`, `outputs/run_log.jsonl` (model, tokens and cost of every call).

## Design choices

- **Code before model.** Consolidated figures come from DART JSON and inline XBRL. The model reads only passages about the KPIs, which cut the estimated cost of extraction from about $11 to about $2.
- **Every item cites a passage.** Code checks that the quote is in the cited passage; what fails is flagged and kept out of the analysis.
- **Point in time.** `as_of` filters filings and prices, and a statement that belongs to a later correction is rejected.
- **Billed steps need `--run`.**

## What the checks caught, and missed

| Error | Caught by |
|---|---|
| A Gartner forecast attributed to SK hynix, with a genuine quote | source review; prompt and `third_party` type added |
| A price not in the cited evidence | number check and citation check |
| Nine-month customer share described as the latest quarter | source review; **both automatic checks missed it** |
| Verifier said an SK hynix prospectus passage looked like Micron's | source review; the verifier was wrong |
| A June purchase commitment used after the September figure was filed | source review; both automatic checks missed it |

Source review so far was done with Claude Code against the original passages; the author's own review is recorded in `outputs/judgment_log.md`. Quote matching shows that words exist, not that they mean what the model says. That is why the last step is a person.

## Outside views

Earnings-call notes and analyst commentary (a YouTube market review) enter as the author's own summaries, never as transcripts. The report treats them as what the market believes, not as evidence: each claim is checked against filings and prices and marked consistent, partly supported or unverified (`views` in `config/report.yaml`). The call summary was accepted only after its net cash and dividend totals matched the filings.

## Limits

SK hynix only, with Micron and Samsung as peers. Kioxia (EDINET) and earnings-call transcripts are not included. Consensus EPS is a secondary-source snapshot from Yahoo Finance. Scenario multiples are assumptions in `config/target.yaml`. Report text in `config/report.yaml` was drafted with Claude Code from the agents' arguments and checked against sources; its numbers are filled in by code. The stored agent arguments predate the current scenarios.

Built with Claude Code.
