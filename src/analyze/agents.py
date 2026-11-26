"""Bull and bear agents: python -m src.analyze.agents --run (billed)"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import yaml
from dotenv import load_dotenv

from src.analyze import evidence, tools
from src.extract.schema import Argument

OUT_PATH = Path("data/processed/arguments.json")
RUN_LOG = Path("outputs/run_log.jsonl")


def log_call(stage, response, prices):
    usage = response.usage
    read, write = usage.cache_read_input_tokens or 0, usage.cache_creation_input_tokens or 0
    price = prices.get(response.model)
    # Cache writes cost 1.25x input. Reads are logged at 0.1x, an upper bound for these models.
    dollars = price and ((usage.input_tokens + 1.25 * write + 0.1 * read) * price["input"]
                         + usage.output_tokens * price["output"]) / 1e6
    RUN_LOG.parent.mkdir(exist_ok=True)
    with RUN_LOG.open("a", encoding="utf-8") as log:
        log.write(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(), "stage": stage,
            "model": response.model, "stop_reason": response.stop_reason,
            "input_tokens": usage.input_tokens, "cache_read": read, "cache_write": write,
            "output_tokens": usage.output_tokens, "cost_usd": dollars}) + "\n")


def run_agent(client, side, models, items):
    settings = models["analyze"]
    system = "\n\n".join(Path(f"prompts/{n}.md").read_text(encoding="utf-8") for n in (side, "rules"))
    messages = [{"role": "user", "content": "Build your case."}]
    for _ in range(settings["max_turns"]):
        with client.beta.messages.stream(
            model=settings["model"], max_tokens=settings["max_tokens"],
            output_config={"effort": settings["effort"]}, system=system, tools=tools.TOOLS,
            messages=messages, cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        ) as stream:
            response = stream.get_final_message()
        log_call(f"analyze:{side}", response, models["prices"])
        if response.stop_reason not in ("tool_use", "end_turn"):
            raise RuntimeError(f"{side}: stopped with {response.stop_reason}")
        messages.append({"role": "assistant", "content": response.content})
        calls = [b for b in response.content if b.type == "tool_use"]
        for block in calls:
            if block.name == "submit_arguments":
                return [Argument(id=f"{side}-{n}", side=side, **a)
                        for n, a in enumerate(block.input["arguments"], 1)]
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": b.id, "content": tools.call(b.name, b.input, items)}
            for b in calls] or "Call submit_arguments with your arguments."})
    raise RuntimeError(f"{side}: no arguments after {settings['max_turns']} turns")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default="config/models.yaml")
    parser.add_argument("--run", action="store_true", help="call the API (billed)")
    args = parser.parse_args()
    load_dotenv()
    models = yaml.safe_load(Path(args.models).read_text(encoding="utf-8"))
    items = evidence.build()
    size = sum(len(e["text"]) + 8 for e in items.values()) // 3
    print(f"{len(items)} evidence items, ~{size:,} tokens if one agent reads everything")
    if not args.run:
        return
    client = anthropic.Anthropic()
    arguments = [a for side in ("bull", "bear") for a in run_agent(client, side, models, items)]
    OUT_PATH.write_text(json.dumps([a.model_dump() for a in arguments], ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(f"{len(arguments)} arguments -> {OUT_PATH}")


if __name__ == "__main__":
    main()
