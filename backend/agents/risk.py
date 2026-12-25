import re

from backend.agents.base import SYSTEM, Context, Evidence, text_fact
from backend.agents.financial import latest
from backend.agents.verification import ADVICE, FORECAST, unsupported_numbers
from backend.core.errors import LLMUnavailable
from backend.schemas.agents import LLMRisks, Risk, RiskFindings, Severity
from backend.schemas.common import display

# metric key, category, title, high test, medium test, impact
RULES = (
    (
        "revenue_growth",
        "Financial",
        "Declining revenue",
        lambda v: v < -10,
        lambda v: v < 0,
        "Lower revenue can pressure margins and limit investment.",
    ),
    (
        "net_margin",
        "Financial",
        "Weak profitability",
        lambda v: v < 0,
        lambda v: v < 5,
        "Thin or negative margins leave little room for shocks.",
    ),
    (
        "free_cash_flow",
        "Liquidity",
        "Negative free cash flow",
        lambda v: False,
        lambda v: v < 0,
        "The business may need external funding.",
    ),
    (
        "current_ratio",
        "Liquidity",
        "Short-term liquidity",
        lambda v: v < 0.8,
        lambda v: v < 1,
        "Current liabilities exceed current assets.",
    ),
    (
        "debt_to_equity",
        "Financial",
        "Elevated leverage",
        lambda v: v > 3,
        lambda v: v > 1.5,
        "Debt service and refinancing become more sensitive to rates.",
    ),
    (
        "volatility",
        "Market",
        "High share price volatility",
        lambda v: v > 60,
        lambda v: v > 40,
        "Large price swings can occur with little notice.",
    ),
    (
        "max_drawdown",
        "Market",
        "Large recent drawdown",
        lambda v: v < -40,
        lambda v: v < -25,
        "The shares have recently fallen sharply from a peak.",
    ),
)


def rule_risks(metrics: dict) -> list[Risk]:
    risks = []
    for key, category, title, high, medium, impact in RULES:
        m = metrics.get(key)
        if m is None or m.value is None or not (high(m.value) or medium(m.value)):
            continue
        risks.append(
            Risk(
                title=title,
                category=category,
                severity="High" if high(m.value) else "Medium",
                description=f"{m.name} is {display(m)} ({m.period}).",
                basis="inferred",
                evidence=f"{m.name}: {display(m)}; rule threshold applied to a calculated metric",
                source_ids=m.source_ids,
                impact=impact,
            )
        )
    return risks


EVENT_SEVERITY: dict[str, Severity] = {
    "1.03": "High",
    "1.05": "High",
    "3.01": "High",
    "4.02": "High",
    "4.01": "Medium",
    "2.06": "Medium",
    "5.02": "Medium",
}


def event_risks(events: list[dict]) -> list[Risk]:
    """8-K item codes show that something was filed, not what it said."""
    risks = []
    for code, severity in EVENT_SEVERITY.items():
        hits = [e for e in events if e["code"] == code]
        if not hits:
            continue
        dates = ", ".join(e["filed"] for e in hits[:4])
        risks.append(
            Risk(
                title=f"8-K filed: {hits[0]['title'].lower()}",
                category="Operational" if code in ("5.02", "1.05") else "Financial",
                severity=severity,
                basis="documented",
                source_ids=[hits[0]["source_id"]],
                description=f"{len(hits)} filing(s) under item {code} in the past year, on {dates}. "
                "The filing text was not analysed.",
                evidence=f"SEC filing index: Form 8-K item {code} on {dates}",
                impact="Read the filings to judge the effect; the item code alone does not show it.",
            )
        )
    return risks


def _normal(text: str) -> str:
    return re.sub(r"\W+", " ", text).strip().lower()


def run(ctx: Context, state: dict) -> dict:
    financial, market = state.get("financial_findings"), state.get("market_findings")
    research = state.get("research_findings")
    findings = RiskFindings()
    sources = {}

    metrics = latest(financial.annual) if financial else {}
    if market:
        metrics |= {m.key: m for m in market.metrics}
    events = research.events if research else []
    findings.risks = event_risks(events) + rule_risks(metrics)
    if not financial:
        findings.needs_research.append("Financial risk: statements were not available")
    if not market:
        findings.needs_research.append("Market risk: price history was not available")

    findings.macro, macro_sources, problems = ctx.fred.snapshot()
    sources.update({s.id: s for s in macro_sources})
    findings.limitations += [f"Macro data unavailable: {p}" for p in problems]

    evidence = Evidence()
    for text, sid in state.get("risk_excerpts", []):
        evidence.add(text_fact(text, sid))
    for item in (research.news if research else [])[:4]:
        evidence.add(text_fact(f"{item['headline']}. {item['summary']}", item["source_id"]))
    if not state.get("risk_excerpts"):
        findings.needs_research.append("Documented risks: no filing Risk Factors text was analysed")

    if evidence.items and ctx.llm_ready and state["request"].depth != "quick":
        try:
            result = ctx.llm.structured(
                LLMRisks,
                SYSTEM.format(role="risk analyst"),
                "Identify up to 6 material, company-specific risks from the text. For each, copy one "
                "supporting sentence word for word into `quote`, put that fact's id in `source`, and say "
                f"how it could affect the business.\n\n{evidence.render()}",
            )
        except LLMUnavailable as exc:
            findings.limitations.append(f"AI risk extraction failed: {exc}")
        else:
            for risk in result.risks[:6]:
                found = evidence.facts([risk.source])
                quoted = _normal(risk.quote)
                if not found or len(quoted) < 25 or quoted not in _normal(found[0].text):
                    findings.limitations.append(f"Removed risk with unverifiable quote: {risk.title[:80]}")
                    continue
                prose = f"{risk.title}. {risk.description} {risk.impact}"
                if unsupported_numbers(prose, risk.quote) or ADVICE.search(prose) or FORECAST.search(prose):
                    findings.limitations.append(f"Removed risk with unverifiable claims: {risk.title[:80]}")
                    continue
                findings.risks.append(
                    Risk(
                        title=risk.title,
                        category=risk.category,
                        description=risk.description,
                        severity=risk.severity,
                        basis="documented",
                        evidence=risk.quote,
                        source_ids=list(found[0].source_ids),
                        impact=risk.impact,
                    )
                )
    elif not ctx.llm_ready:
        findings.limitations.append(f"Documented risks not extracted: {ctx.llm_problem}")
    order = {"High": 0, "Medium": 1, "Low": 2}
    findings.risks.sort(key=lambda r: order[r.severity])
    if any(r.basis == "documented" and not r.title.startswith("8-K") for r in findings.risks):
        findings.limitations.append("Severity of documented risks is an AI judgement")
    return {"risk_findings": findings, "sources": sources}
