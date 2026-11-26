from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

Metric = Literal["revenue", "gross_profit", "operating_profit", "net_income",
                 "capex", "inventory", "cash", "borrowings"]
Basis = Literal["quarter", "year_to_date", "annual", "point_in_time"]
Topic = Literal["long_term_agreements", "hbm", "dram", "nand", "capex",
                "supply_capacity", "china_export", "customers", "other"]


# What the model returns.

class RawFigure(BaseModel):
    metric: Metric
    segment: str | None
    period_end: date
    basis: Basis
    currency: Literal["KRW", "USD", "JPY"]
    value_as_printed: str
    scale: Literal[1, 1000, 1000000, 100000000, 1000000000, 1000000000000]
    is_negative: bool
    passage_id: str
    quote: str


class RawClaim(BaseModel):
    topic: Topic
    statement_type: Literal["fact", "guidance", "risk", "media_response", "third_party"]
    claim: str
    guidance: str | None
    passage_id: str
    quote: str


class Extraction(BaseModel):
    figures: list[RawFigure]
    claims: list[RawClaim]


# What the pipeline stores.

class SourceRef(BaseModel):
    source_id: str
    doc_type: str
    url: str
    path: str
    section: str
    passage_id: str
    quote: str
    quote_verified: bool


class Figure(BaseModel):
    metric: Metric
    segment: str | None
    value: Decimal | None  # None when the printed value could not be parsed
    source: SourceRef


class FinancialSnapshot(BaseModel):
    company: str
    period_end: date
    basis: Basis
    currency: str
    figures: list[Figure]


class ManagementClaim(BaseModel):
    company: str
    filing_date: date
    topic: Topic
    statement_type: str
    claim: str
    guidance: str | None
    source: SourceRef


class Argument(BaseModel):
    id: str
    side: Literal["bull", "bear"]
    claim: str
    evidence: list[str]  # evidence ids from src.analyze.evidence
    falsified_by: str


class Catalyst(BaseModel):
    event: str
    expected_timing: str
    direction: Literal["positive", "negative", "unclear"]
    observable_signal: str
