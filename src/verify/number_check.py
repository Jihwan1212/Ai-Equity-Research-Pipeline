"""Match every number in an argument to its cited evidence: no API calls."""

import re

TOLERANCE = 0.006  # allows rounding such as 104.62 -> 104.6
# Dates and period labels are not figures.
LABELS = re.compile(
    r"\b(?:FY|CY|F?Q[1-4]|[1-4]Q|H[12])\s?'?\d{0,4}\b|\b20[12]\d(?:-\d\d(?:-\d\d)?)?\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}\b|"
    r"\bHBM\d\w*|\bDDR\d\w*|\b[CFV]\d{4}\b|\b10-[KQ]\b")


def numbers(text):
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", LABELS.sub(" ", text))]


def close(a, b):
    return abs(a - b) <= TOLERANCE * max(abs(a), abs(b))


def is_derived(value, pool):
    """A ratio, percentage change, share or difference of two cited numbers."""
    for a in pool:
        for b in pool:
            if b and any(close(value, r) for r in (a / b, a / b * 100, abs(a / b - 1) * 100)):
                return True
            if a != b and close(value, abs(a - b)):
                return True
    return False


def check(claim, cited_texts):
    """Return (numbers not in the evidence, numbers that are only derivable from it)."""
    pool = [n for text in cited_texts for n in numbers(text)]
    unmatched, derived = [], []
    for value in numbers(claim):
        if any(close(value, n) for n in pool):
            continue
        (derived if is_derived(value, [n for n in pool if n > 1]) else unmatched).append(value)
    return unmatched, derived
