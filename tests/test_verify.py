from types import SimpleNamespace

import pytest

from src.analyze import agents
from src.extract.schema import Argument
from src.verify import citation_check, number_check

TEXT = "SK hynix revenue, three months ending 2026-09-30: KRW 104.62 trillion"


@pytest.mark.parametrize("claim, unmatched", [
    ("Revenue was KRW 104.6 trillion in Q3 2026.", []),
    ("Revenue was KRW 140.6 trillion.", [140.6]),
    ("HBM4 drove FY2026 growth.", []),
])
def test_numbers_must_come_from_evidence(claim, unmatched):
    assert number_check.check(claim, [TEXT])[0] == unmatched


def test_derived_numbers_are_reported_separately():
    unmatched, derived = number_check.check(
        "Margin was 79.7%.", [TEXT, "operating profit: KRW 83.33 trillion"])
    assert (unmatched, derived) == ([], [79.7])


def test_unknown_evidence_is_reported():
    argument = Argument(id="bull-1", side="bull", claim="x", evidence=["F1", "F9"], falsified_by="y")
    result = citation_check.verify(
        argument, {"F1": {"text": TEXT, "source": {"quote": "q"}}},
        lambda a, cited: citation_check.Verdict(verdict="supported", problems=[]))
    assert result["unknown_evidence"] == ["F9"]


class Client:
    """Reads one tool, then submits."""

    def __init__(self):
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))
        block = lambda name, data: SimpleNamespace(type="tool_use", id="t", name=name, input=data)
        self.blocks = iter([block("get_valuation", {}), block("submit_arguments", {"arguments": [
            {"claim": "c", "evidence": ["V1"], "falsified_by": "f"}]})])

    def stream(self, **kwargs):
        self.requests.append(list(kwargs["messages"]))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get_final_message(self):
        usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                                cache_creation_input_tokens=None)
        return SimpleNamespace(model="m", stop_reason="tool_use", usage=usage, content=[next(self.blocks)])


def test_agent_loop_returns_tool_results_then_arguments(monkeypatch, tmp_path):
    monkeypatch.setattr(agents, "RUN_LOG", tmp_path / "log.jsonl")
    models = {"analyze": {"model": "m", "effort": "low", "max_tokens": 9, "max_turns": 3}, "prices": {}}
    client = Client()
    items = {"V1": {"kind": "valuation", "text": "P/E 3.4x"}}
    [argument] = agents.run_agent(client, "bull", models, items)
    assert argument.id == "bull-1" and argument.evidence == ["V1"]
    assert "V1: P/E 3.4x" in client.requests[1][-1]["content"][0]["content"]
