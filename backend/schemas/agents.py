from typing import Literal

from pydantic import BaseModel, Field, field_validator

from backend.core.security import validate_ticker
from backend.schemas.common import Metric, Statement

Depth = Literal["quick", "standard", "deep"]
Focus = Literal["financials", "market", "risk", "competition"]
Severity = Literal["Low", "Medium", "High"]


class AnalysisRequest(BaseModel):
    ticker: str
    compare_tickers: list[str] = Field(default_factory=list, max_length=3)
    depth: Depth = "standard"
    question: str = Field("", max_length=1000)

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, value: str) -> str:
        return validate_ticker(value)

    @field_validator("compare_tickers")
    @classmethod
    def _peers(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(validate_ticker(v) for v in values if v.strip()))


# ---- what the LLM is asked to produce -----------------------------------------------------------
class Insight(BaseModel):
    facts: list[str] = Field(description="Ids of the facts this claim relies on, e.g. ['F2']")
    interpretation: str = Field(description="One or two sentences: what it means and why it matters")
    quote: str = Field(
        default="", description="If citing filing or news text: a sentence copied word for word from it"
    )


class Insights(BaseModel):
    claims: list[Insight]


class LLMRisk(BaseModel):
    title: str
    category: Literal[
        "Financial",
        "Market",
        "Competitive",
        "Operational",
        "Regulatory",
        "Liquidity",
        "Revenue concentration",
        "Macroeconomic",
    ]
    description: str
    severity: Severity
    quote: str = Field(description="Sentence copied word for word from the cited evidence")
    source: str = Field(description="Label of that evidence, e.g. 'E1'")
    impact: str


class LLMRisks(BaseModel):
    risks: list[LLMRisk]


class LLMReport(BaseModel):
    key_findings: list[Insight]
    bull_perspective: list[Insight]
    bear_perspective: list[Insight]


class Focuses(BaseModel):
    focus: list[Focus]


class ReviewVerdict(BaseModel):
    unsupported_ids: list[int] = Field(description="Numbers of statements the evidence does not support")


# ---- computed comparisons -----------------------------------------------------------------------
class Comparison(BaseModel):
    key: str
    name: str
    topic: str
    peer: str
    value: float
    peer_value: float
    shown: str
    peer_shown: str
    comparable: bool
    note: str
    source_ids: list[str]


# ---- agent outputs ------------------------------------------------------------------------------
class ResearchFindings(BaseModel):
    overview: dict = Field(default_factory=dict)
    filings: list[dict] = Field(default_factory=list)
    news: list[dict] = Field(default_factory=list)
    events: list[dict] = Field(default_factory=list)
    segments: dict[str, dict[str, float]] = Field(default_factory=dict)
    segment_source_id: str = ""
    peers: list[str] = Field(default_factory=list)
    excerpts: list[Statement] = Field(default_factory=list)
    summary: list[Statement] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class FinancialFindings(BaseModel):
    currency: str = "USD"
    annual: list[Metric] = Field(default_factory=list)
    quarterly: list[Metric] = Field(default_factory=list)
    peers: dict[str, list[Metric]] = Field(default_factory=dict)
    valuation: list[Metric] = Field(default_factory=list)
    comparisons: list[Comparison] = Field(default_factory=list)
    strengths: list[Statement] = Field(default_factory=list)
    weaknesses: list[Statement] = Field(default_factory=list)
    interpretation: list[Statement] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class MarketFindings(BaseModel):
    provider: str = ""
    currency: str = ""
    as_of: str = ""
    data_type: str = ""
    adjusted: bool = False
    metrics: list[Metric] = Field(default_factory=list)
    comparisons: dict[str, list[Metric]] = Field(default_factory=dict)
    series: dict[str, list] = Field(default_factory=dict)
    notable_moves: list[tuple[str, float]] = Field(default_factory=list)
    peer_comparisons: list[Comparison] = Field(default_factory=list)
    observations: list[Statement] = Field(default_factory=list)
    interpretation: list[Statement] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class Risk(BaseModel):
    title: str
    category: str
    description: str
    severity: Severity
    basis: Literal["documented", "inferred"]
    evidence: str
    source_ids: list[str]
    impact: str


class RiskFindings(BaseModel):
    risks: list[Risk] = Field(default_factory=list)
    macro: list[Metric] = Field(default_factory=list)
    needs_research: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
