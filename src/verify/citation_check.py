"""Check arguments against their citations: python -m src.verify.citation_check --run (billed)"""

import argparse
import json
from pathlib import Path
from typing import Literal

import anthropic
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel

from src.analyze import evidence
from src.analyze.agents import OUT_PATH as ARGUMENTS, log_call
from src.extract.schema import Argument
from src.verify import number_check

OUT_PATH = Path("data/processed/verification.json")
PROMPT = Path("prompts/verifier.md")


class Verdict(BaseModel):
    verdict: Literal["supported", "partly_supported", "unsupported"]
    problems: list[str]


def ask(client, argument, cited, models):
    settings = models["verify"]
    content = json.dumps({"argument": argument.claim, "evidence": [
        {"id": i, "text": e["text"], "original_quote": e["source"]["quote"]}
        for i, e in cited.items()]}, ensure_ascii=False)
    with client.beta.messages.stream(
        model=settings["model"], max_tokens=settings["max_tokens"],
        output_config={"effort": settings["effort"]},
        system=PROMPT.read_text(encoding="utf-8"),
        messages=[{"role": "user", "content": content}], output_format=Verdict,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    ) as stream:
        response = stream.get_final_message()
    log_call("verify", response, models["prices"])
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"{argument.id}: stopped with {response.stop_reason}")
    return response.parsed_output


def verify(argument, items, judge):
    cited = {i: items[i] for i in argument.evidence if i in items}
    unmatched, derived = number_check.check(
        argument.claim, [t for e in cited.values() for t in (e["text"], e["source"]["quote"])])
    verdict = judge(argument, cited)
    return {"id": argument.id, "verdict": verdict.verdict, "problems": verdict.problems,
            "unknown_evidence": [i for i in argument.evidence if i not in items],
            "numbers_not_in_evidence": unmatched, "numbers_derived": derived}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default="config/models.yaml")
    parser.add_argument("--run", action="store_true", help="call the API (billed)")
    args = parser.parse_args()
    if not args.run:
        raise SystemExit("Add --run to call the API (billed).")
    load_dotenv()
    models = yaml.safe_load(Path(args.models).read_text(encoding="utf-8"))
    client, items = anthropic.Anthropic(), evidence.build()
    arguments = [Argument.model_validate(a) for a in json.loads(ARGUMENTS.read_text(encoding="utf-8"))]
    results = [verify(a, items, lambda arg, cited: ask(client, arg, cited, models)) for a in arguments]
    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in results:
        print(r["id"], r["verdict"], "unmatched:", r["numbers_not_in_evidence"], *r["problems"], sep=" | ")


if __name__ == "__main__":
    main()
