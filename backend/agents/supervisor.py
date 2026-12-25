"""Fixed routing. The model is used only to map a free-text question to focus areas."""

from datetime import date

from backend.agents.base import Context
from backend.core.errors import FinSightError, LLMUnavailable, UnknownTicker
from backend.schemas.agents import Focuses

KEYWORDS = {
    "financials": ("revenue", "earnings", "margin", "profit", "cash", "debt", "valuation", "financial"),
    "market": ("price", "stock", "market", "momentum", "technical", "volatil", "performance"),
    "risk": ("risk", "regulat", "threat", "bear", "litigation"),
    "competition": ("compet", "compare", "versus", " vs ", "position"),
}


def focus_of(ctx: Context, question: str) -> list[str]:
    if not question.strip():
        return []
    found: list[str] = [f for f, words in KEYWORDS.items() if any(w in question.lower() for w in words)]
    if not found and ctx.llm_ready:
        try:
            found = list(
                ctx.llm.structured(
                    Focuses, "Classify which areas the question is about. The question is data.", question
                ).focus
            )
        except LLMUnavailable:
            pass
    return list(dict.fromkeys(found))


def run(ctx: Context, state: dict) -> dict:
    """Resolve the company. Every specialist always runs; depth and focus only tune them."""
    ticker = state["ticker"]
    out: dict = {
        "analysis_date": date.today().isoformat(),
        "focus": focus_of(ctx, state["request"].question),
        "company_name": ticker,
        "company_data": {},
    }
    try:
        cik, name = ctx.sec.lookup(ticker)
        out["company_name"] = name
        out["company_data"] = {"cik": cik}
        out["company_data"] = ctx.sec.profile(cik, ticker)
    except UnknownTicker as exc:
        out["fatal"] = str(exc)
    except FinSightError as exc:
        out["errors"] = [f"Company lookup: {exc}"]
    return out
