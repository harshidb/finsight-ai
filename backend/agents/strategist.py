"""Synthesis. Code assembles every factual section; the model adds cross-cutting readings."""

from backend.agents.base import SYSTEM, Context, Evidence
from backend.agents.financial import change_facts, latest, trend_statements
from backend.agents.verification import Fact, topics_in
from backend.core.errors import LLMUnavailable
from backend.schemas.agents import LLMReport
from backend.schemas.common import Statement, display
from backend.schemas.report import SECTIONS
from backend.tools import compare

MONITOR = [
    "Revenue growth",
    "Gross and operating margin",
    "Free cash flow",
    "Debt to equity",
    "New 8-K filings",
    "Price relative to the 200-day moving average",
]
HEALTH_TOPICS = {"liquidity", "leverage", "cash_flow"}
MODEL_SECTIONS = ("key_findings", "bull_perspective", "bear_perspective")
TASK = (
    "Synthesise across the financial, market and risk facts for {ticker}.\n"
    "key_findings: at most 3 claims that connect two different areas (for example results against "
    "share price, or strength against a documented risk) and say why the tension or agreement matters.\n"
    "bull_perspective: at most 2 conditional claims (use 'could') on what the favourable facts would "
    "support if they persisted, and what that depends on.\n"
    "bear_perspective: at most 2 conditional claims on what could undermine the business, grounded in "
    "the unfavourable facts and risks."
)


def _risk_statements(state: dict) -> list[Statement]:
    risk = state.get("risk_findings")
    return [
        Statement(
            text=f"{r.severity} {r.category.lower()} risk ({r.basis}) - {r.title}: {r.description}",
            source_ids=r.source_ids,
            kind="calculated" if r.basis == "inferred" else "retrieved",
        )
        for r in (risk.risks if risk else [])
    ]


def contradictions(state: dict) -> list[str]:
    financial, market = state.get("financial_findings"), state.get("market_findings")
    f = latest(financial.annual) if financial else {}
    m = {x.key: x for x in market.metrics} if market else {}

    def v(table, key):
        return table[key].value if key in table else None

    out = []
    growth, returns = v(f, "revenue_growth"), v(m, "return_6M")
    if growth is not None and returns is not None:
        if growth > 10 and returns < -10:
            out.append("Revenue grew strongly in the last fiscal year, but the shares fell over 6 months.")
        if growth < 0 and returns > 10:
            out.append("Revenue declined in the last fiscal year, but the shares rose over 6 months.")
    earnings, margin = v(f, "earnings_growth"), v(f, "net_margin")
    cash = v(f, "free_cash_flow")
    if cash is not None and cash < 0 and margin is not None and margin > 0:
        out.append("The company reports a profit but negative free cash flow.")
    if growth is not None and earnings is not None and growth > 0 and earnings < 0:
        out.append("Revenue rose while net income fell.")
    return out


def missing_data(state: dict) -> list[str]:
    out = []
    for key, title in (
        ("research_findings", "Research"),
        ("financial_findings", "Financial analysis"),
        ("market_findings", "Market analysis"),
        ("risk_findings", "Risk assessment"),
    ):
        if not state.get(key):
            out.append(f"{title} could not be completed")
    out += list(state.get("errors", []))
    for key in ("research_findings", "financial_findings", "market_findings", "risk_findings"):
        if findings := state.get(key):
            out += [x for x in findings.limitations if not x.startswith("Removed")]
    return list(dict.fromkeys(out))


def build_sections(state: dict) -> dict[str, list[Statement]]:
    """Everything that can be said from retrieved and calculated data, plus verified agent readings."""
    ticker = state["ticker"]
    financial, market = state.get("financial_findings"), state.get("market_findings")
    research = state.get("research_findings")
    sections: dict[str, list[Statement]] = {name: [] for name in SECTIONS}
    strengths = financial.strengths if financial else []
    weaknesses = financial.weaknesses if financial else []
    risks = _risk_statements(state)

    def retrieved(text, source_id):
        return Statement(text=text, source_ids=[source_id], kind="retrieved")

    if research and research.overview:
        profile = next((s for s in state.get("sources", {}).values() if s.endpoint == "submissions"), None)
        if profile:
            o = research.overview
            exchanges = ", ".join(x for x in o.get("exchanges", []) if x)
            listed = f", listed on {exchanges}" if exchanges else ""
            sections["company_overview"].append(
                retrieved(f"{o['name']} is classified by SEC as: {o['industry']}{listed}.", profile.id)
            )
        for e in research.events[:6]:
            sections["company_overview"].append(
                retrieved(f"{e['filed']}: Form 8-K item {e['code']}, {e['title'].lower()}.", e["source_id"])
            )
    if research:
        for axis, parts in research.segments.items():
            total = sum(parts.values())
            listed = ", ".join(
                f"{name} {value / total:.1%}" for name, value in sorted(parts.items(), key=lambda p: -p[1])
            )
            sections["business_model"].append(
                Statement(
                    text=f"Latest fiscal year revenue by {axis}: {listed}.",
                    source_ids=[research.segment_source_id],
                    kind="calculated",
                )
            )
        sections["business_model"] += research.summary + research.excerpts[:2]

    if financial:
        trends = trend_statements(financial.annual)
        health = ("free_cash_flow", "current_ratio", "debt_to_equity")
        sections["revenue_profitability"] = [s for k, s in trends.items() if k not in health]
        sections["financial_health"] = [s for k, s in trends.items() if k in health]
        for item in financial.comparisons:
            name = "financial_health" if item.topic in HEALTH_TOPICS else "revenue_profitability"
            sections[name].append(compare.statement(item, ticker))
        for reading in financial.interpretation:
            name = "financial_health" if topics_in(reading.text) & HEALTH_TOPICS else "revenue_profitability"
            sections[name].append(reading)
    if market:
        sections["market_performance"] = (
            market.observations
            + [compare.statement(c, ticker) for c in market.peer_comparisons]
            + market.interpretation
        )
    sections["risk_assessment"] = risks[:8]
    sections["bull_perspective"] = strengths[:4]
    sections["bear_perspective"] = (weaknesses + risks)[:5]
    sections["key_findings"] = (
        strengths[:2]
        + weaknesses[:2]
        + risks[:2]
        + [
            Statement(
                text=text,
                kind="calculated",
                source_ids=list(
                    dict.fromkeys(
                        i
                        for s in strengths[:1] + weaknesses[:1] + (market.observations[-1:] if market else [])
                        for i in s.source_ids
                    )
                ),
            )
            for text in contradictions(state)
        ]
    )
    return sections


def evidence_for(state: dict) -> tuple[Evidence, list]:
    """Facts for the synthesis prompt, and the computed comparisons claims are checked against."""
    ticker = state["ticker"]
    financial, market = state.get("financial_findings"), state.get("market_findings")
    risk = state.get("risk_findings")
    evidence, comparisons = Evidence(budget=12000), []
    if financial:
        for fact in change_facts(financial.annual, ticker):
            evidence.add(fact)
        comparisons += financial.comparisons
    if market:
        for s in market.observations:
            topics = frozenset(topics_in(s.text) | {"price", "momentum"})
            direction = 0
            if "return" in s.text:
                direction = -1 if " -" in s.text else 1
            evidence.add(Fact(s.text, tuple(s.source_ids), topics, direction=direction))
        comparisons += market.peer_comparisons
    for item in comparisons:
        line = compare.statement(item, ticker)
        evidence.add(Fact(line.text, tuple(line.source_ids), frozenset({item.topic})))
    if risk:
        for r in risk.risks[:8]:
            text = f"Risk ({r.severity}, {r.basis}) {r.title}: {r.description}"
            evidence.add(Fact(text, tuple(r.source_ids), frozenset(topics_in(text))))
        for m in risk.macro:
            evidence.add(Fact(f"Macro: {m.name}: {display(m)}", tuple(m.source_ids)))
    return evidence, comparisons


def run(ctx: Context, state: dict) -> dict:
    """Produce (or, when the critic sent issues back, revise) the draft."""
    draft = {
        "sections": build_sections(state),
        "claims": {},
        "monitor": MONITOR,
        "by_model": False,
        "note": "",
    }
    evidence, comparisons = evidence_for(state)
    if not ctx.llm_ready:
        draft["note"] = f"No AI synthesis; only retrieved and calculated content: {ctx.llm_problem}"
    elif evidence.items:
        task = TASK.format(ticker=state["ticker"])
        if state["request"].question:
            task += f"\nThe reader asked: {state['request'].question!r}."
        if issues := state.get("critic_issues"):
            task += "\nYour previous claims were rejected. Fix these problems: " + " | ".join(issues[:6])
        try:
            result = ctx.llm.structured(
                LLMReport, SYSTEM.format(role="portfolio strategist"), f"{task}\n\n{evidence.render()}"
            )
        except LLMUnavailable as exc:
            if state.get("critic_issues") and state.get("draft"):
                return {}  # keep the first draft; the critic still strips what failed verification
            draft["note"] = f"AI synthesis failed; only retrieved and calculated content: {exc}"
        else:
            draft.update(
                claims={name: getattr(result, name)[:3] for name in MODEL_SECTIONS},
                evidence=evidence,
                comparisons=comparisons,
                by_model=True,
            )
    return {"draft": draft}
