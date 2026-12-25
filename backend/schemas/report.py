from pydantic import BaseModel, Field

from backend.schemas.agents import FinancialFindings, MarketFindings, ResearchFindings, RiskFindings
from backend.schemas.common import Source, Statement

SECTIONS = (
    "company_overview",
    "business_model",
    "revenue_profitability",
    "financial_health",
    "market_performance",
    "risk_assessment",
    "bull_perspective",
    "bear_perspective",
    "key_findings",
)
TITLES = {
    "company_overview": "Company overview",
    "business_model": "Business model",
    "revenue_profitability": "Revenue and profitability trends",
    "financial_health": "Financial health and liquidity",
    "market_performance": "Market performance",
    "risk_assessment": "Risk assessment",
    "bull_perspective": "Bull perspective",
    "bear_perspective": "Bear perspective",
    "key_findings": "Key findings",
}
# General explanations of what the measures mean. Not claims about any company.
NOTES = {
    "revenue_profitability": (
        "Revenue is what was sold; margins are the share of it kept after direct costs (gross), "
        "operating costs (operating) and everything including tax (net). Rising revenue with falling "
        "margins means each sale is earning less than before."
    ),
    "financial_health": (
        "Free cash flow is cash left after investment, available without new funding. The current "
        "ratio compares assets and bills due within a year; below 1 means short-term obligations "
        "exceed short-term assets. Debt to equity shows how much the business relies on borrowing."
    ),
    "market_performance": (
        "Returns, moving averages, RSI and MACD describe past prices only. Volatility measures how "
        "much the price has swung; higher values mean larger moves in both directions."
    ),
    "bull_perspective": "A conditional reading of the favourable evidence. Not a forecast.",
    "bear_perspective": "A conditional reading of the unfavourable evidence. Not a forecast.",
}

DISCLAIMER = (
    "Educational research only. Not investment advice, a recommendation, or an offer to trade. "
    "All figures are historical; nothing here is a forecast. Data may be delayed, incomplete or "
    "wrong; verify against the cited sources."
)


class Critique(BaseModel):
    checked: int = 0
    issues: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    revisions: int = 0
    model_review: str = "not run"


class Report(BaseModel):
    ticker: str
    company_name: str
    analysis_date: str
    analysis_period: str = ""
    data_retrieved: str = ""
    depth: str
    question: str = ""
    llm: str
    sections: dict[str, list[Statement]]
    warnings: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    metrics_to_monitor: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    research: ResearchFindings
    financial: FinancialFindings
    market: MarketFindings
    risk: RiskFindings
    sources: list[Source]
    critique: Critique
    agent_status: dict[str, str] = Field(default_factory=dict)
    disclaimer: str = DISCLAIMER
