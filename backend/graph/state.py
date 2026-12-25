import operator
from typing import Annotated, Any, TypedDict

from backend.schemas.agents import (
    AnalysisRequest,
    FinancialFindings,
    MarketFindings,
    ResearchFindings,
    RiskFindings,
)
from backend.schemas.common import Source
from backend.schemas.report import Critique, Report


def merge(left: dict, right: dict) -> dict:
    return {**left, **right}


class FinancialAnalysisState(TypedDict, total=False):
    request: AnalysisRequest
    ticker: str
    company_name: str
    analysis_date: str
    focus: list[str]
    company_data: dict[str, Any]
    financial_data: dict[str, Any]
    market_data: dict[str, Any]
    research_findings: ResearchFindings
    financial_findings: FinancialFindings
    market_findings: MarketFindings
    risk_findings: RiskFindings
    risk_excerpts: list[tuple[str, str]]
    draft: dict[str, Any]
    revisions: int
    critic_issues: list[str]
    critique: Critique
    final_report: Report
    fatal: str
    sources: Annotated[dict[str, Source], merge]
    errors: Annotated[list[str], operator.add]
    execution_metadata: Annotated[dict[str, dict], merge]
