"""Extract management claims and segment figures from collected filings.

Consolidated figures come from src.extract.financials, which needs no API.

python -m src.extract.extractor          # list documents and estimate cost, no API calls
python -m src.extract.extractor --run    # call the Claude API (billed)
"""

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import anthropic
import yaml
from dotenv import load_dotenv

from src.extract import schema
from src.extract.passages import read_passages, render, split_chunks

RAW_DIR = Path("data/raw")
OUT_DIR = Path("data/processed")
RUN_LOG = Path("outputs/run_log.jsonl")
PROMPT = Path("prompts/extract.md")
# English versions of reports already collected from DART in the original.
TRANSLATION = "ORIGINALLY PREPARED IN KOREAN"
# Only passages about the KPIs in config/target.yaml are sent.
RELEVANT = re.compile(
    r"long[- ]term (supply |purchase )?(agreement|contract)|\bLTAs?\b|"
    r"strategic customer agreement|\bSCAs?\b|\bHBM|high[- ]bandwidth memory|"
    r"capital expenditure|supply (constraint|shortage)|undersupply|"
    r"export (control|licen)|Wuxi|Dalian|average selling price|"
    r"approved (the|an) (investment|increase)|media report|reported that|"
    r"장기공급|고대역폭|설비투자|투자계획|증설|생산능력|수출 ?통제|우시|다롄|"
    r"공급 ?부족|판매가격|부문별|영업부문|매출액 \(연결\)|주요 ?고객|"
    r"remaining performance obligation|10% or more of|shareholder return|주주환원", re.I)


def load_documents(config):
    """Main documents and earnings releases of the target and peers."""
    documents = []
    for company in [config["target"], *config["peers"]]:
        tickers = company["tickers"]
        folders = []
        if "edgar" in company["sources"]:
            folders.append(RAW_DIR / "edgar" / (tickers.get("us_adr") or tickers["local"]))
        if "dart" in company["sources"]:
            folders.append(RAW_DIR / "dart" / tickers["local"].split(".")[0])
        for folder in folders:
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            documents += [
                {"company": company["name"], **d} for d in manifest["documents"] if is_wanted(d)]
    return documents


def is_wanted(document):
    path = Path(document["path"])
    if path.suffix == ".xml":
        return path.stem == document["rcept_no"]  # the rest are audit report attachments
    if path.suffix != ".htm" or re.search(r"ex(?!99)\d", path.name):
        return False
    return TRANSLATION not in path.read_text(encoding="utf-8", errors="replace")


def select_passages(documents):
    """Yield (document, relevant passages), sending repeated text only once."""
    seen = set()
    for document in documents:
        selected = []
        for passage in read_passages(document["path"]):
            # Quarterly risk factors repeat the 10-K's.
            repeated = document.get("form") == "10-Q" and "RISK FACTORS" in passage.section.upper()
            if (not repeated and passage.text not in seen
                    and RELEVANT.search(f"{passage.section}\n{passage.text}")):
                seen.add(passage.text)
                selected.append(passage)
        if selected:
            yield document, selected


def estimate_tokens(text):
    """Rough: 3 ASCII characters per token, 1.5 tokens per Korean character (from a pilot run)."""
    korean = sum(ord(c) > 127 for c in text)
    return (len(text) - korean) // 3 + korean * 3 // 2


def cost(prices, model, input_tokens, output_tokens):
    if model not in prices:
        return None
    price = prices[model]
    return (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000


def log_call(source_id, response, prices):
    usage = response.usage
    RUN_LOG.parent.mkdir(exist_ok=True)
    with RUN_LOG.open("a", encoding="utf-8") as log:
        log.write(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(),
            "stage": "extract",
            "source_id": source_id,
            "model": response.model,
            "stop_reason": response.stop_reason,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost_usd": cost(prices, response.model, usage.input_tokens, usage.output_tokens),
        }) + "\n")


def call_model(client, settings, prices, source_id, text):
    with client.beta.messages.stream(
        model=settings["model"],
        max_tokens=settings["max_tokens"],
        output_config={"effort": settings["effort"]},
        system=PROMPT.read_text(encoding="utf-8"),
        messages=[{"role": "user", "content": text}],
        output_format=schema.Extraction,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        response = stream.get_final_message()
    log_call(source_id, response, prices)
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"{source_id}: stopped with {response.stop_reason}")
    return response.parsed_output


def extract_chunk(client, models, source_id, chunk):
    """Extract one chunk, reusing the stored result if nothing that affects it changed."""
    settings, text = models["extract"], render(chunk)
    key = hashlib.sha256("\0".join([
        json.dumps(settings, sort_keys=True), PROMPT.read_text(encoding="utf-8"),
        json.dumps(schema.Extraction.model_json_schema(), sort_keys=True), source_id, text,
    ]).encode()).hexdigest()[:24]
    path = OUT_DIR / "chunks" / f"{key}.json"
    if path.exists():
        return schema.Extraction.model_validate_json(path.read_text(encoding="utf-8"))
    result = call_model(client, settings, models["prices"], source_id, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result


def make_source(document, passages, item):
    passage = passages.get(item.passage_id)
    quote = " ".join(item.quote.split())
    return schema.SourceRef(
        source_id=document["source_id"],
        doc_type=document.get("form") or document["report_name"],
        url=document["url"],
        path=document["path"],
        section=passage.section if passage else "",
        passage_id=item.passage_id,
        quote=item.quote,
        quote_verified=bool(
            quote and passage and quote in " ".join(passage.text.split())),
    )


def parse_value(raw):
    """Printed number times scale, or None if it is not a number printed in the quote."""
    number = re.sub(r"[^\d.]", "", raw.value_as_printed)
    printed = re.findall(r"\d[\d,]*(?:\.\d+)?", raw.quote)
    if number not in [p.replace(",", "") for p in printed]:
        return None
    try:
        value = Decimal(number) * raw.scale
    except InvalidOperation:
        return None
    return -value if raw.is_negative else value


def build_outputs(results):
    """Group figures into snapshots and attach sources; duplicates across filings are kept."""
    groups, claims = defaultdict(list), []
    for document, passages, extraction in results:
        by_id = {p.id: p for p in passages}
        for raw in extraction.figures:
            key = (document["company"], raw.period_end, raw.basis, raw.currency)
            groups[key].append(schema.Figure(
                metric=raw.metric, segment=raw.segment, value=parse_value(raw),
                source=make_source(document, by_id, raw)))
        for raw in extraction.claims:
            claims.append(schema.ManagementClaim(
                company=document["company"], filing_date=document["filing_date"],
                topic=raw.topic, statement_type=raw.statement_type, claim=raw.claim,
                guidance=raw.guidance, source=make_source(document, by_id, raw)))
    snapshots = [
        schema.FinancialSnapshot(
            company=company, period_end=end, basis=basis, currency=currency, figures=figures)
        for (company, end, basis, currency), figures in sorted(groups.items())]
    return snapshots, claims


def write_json(name, items):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = [item.model_dump(mode="json") for item in items]
    (OUT_DIR / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default="config/target.yaml")
    parser.add_argument("--models", default="config/models.yaml")
    parser.add_argument("--only", default="", help="only source_ids containing this text")
    parser.add_argument("--run", action="store_true", help="call the API (billed)")
    args = parser.parse_args()
    load_dotenv()
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    models = yaml.safe_load(Path(args.models).read_text(encoding="utf-8"))

    jobs = []
    documents = [d for d in load_documents(config) if args.only in d["source_id"]]
    for document, passages in select_passages(documents):
        jobs += [(document, chunk) for chunk in split_chunks(passages)]

    settings = models["extract"]
    prompt_tokens = estimate_tokens(PROMPT.read_text(encoding="utf-8"))
    total_in = total_out = 0
    for document, chunk in jobs:
        tokens = estimate_tokens(render(chunk)) + prompt_tokens
        total_in += tokens
        total_out += 1000 + tokens // 4  # planning assumption, includes thinking
        print(f"{document['company']:20} {tokens:>8,}  {document['source_id']}")
    dollars = cost(models["prices"], settings["model"], total_in, total_out)
    print(f"{len(jobs)} calls to {settings['model']}: ~{total_in:,} input + ~{total_out:,} "
          f"output tokens, ~${dollars:.2f} (rough estimate)")
    if not args.run:
        return

    client = anthropic.Anthropic()
    results = []
    for number, (document, chunk) in enumerate(jobs, 1):
        print(f"[{number}/{len(jobs)}] {document['source_id']}", flush=True)
        results.append((document, chunk, extract_chunk(
            client, models, document["source_id"], chunk)))
    snapshots, claims = build_outputs(results)
    suffix = ".partial.json" if args.only else ".json"
    write_json("snapshots" + suffix, snapshots)
    write_json("claims" + suffix, claims)
    sources = [f.source for s in snapshots for f in s.figures] + [c.source for c in claims]
    bad = sum(not s.quote_verified for s in sources)
    print(f"{len(snapshots)} snapshots, {len(claims)} claims, {bad} of {len(sources)} "
          f"quotes not found in the source (flagged)")


if __name__ == "__main__":
    main()
