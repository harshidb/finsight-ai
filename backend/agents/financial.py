from backend.agents.base import Context, Evidence, interpret, metric_fact, metric_topics
from backend.agents.verification import Fact
from backend.core.errors import FinSightError
from backend.schemas.agents import FinancialFindings
from backend.schemas.common import Metric, Statement, display
from backend.tools import compare
from backend.tools.financials import Statements, analyze_statements

PEER_KEYS = tuple(compare.FINANCIAL) + ("return_on_equity",)
TREND_KEYS = (
    "revenue",
    "net_income",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "free_cash_flow",
    "current_ratio",
    "debt_to_equity",
)
TASK = (
    "Explain what {ticker}'s results mean: what is driving or limiting profitability, how growth and "
    "margins relate, and what cash flow, liquidity and debt say about its ability to fund itself and "
    "absorb a bad year. Connect facts to each other instead of describing them one at a time."
)


def load(ctx: Context, ticker: str, cik: str | None = None) -> tuple[Statements, dict]:
    cik = cik or ctx.sec.lookup(ticker)[0]
    st = Statements(ticker, cik, ctx.sec.statements(cik))
    return st, analyze_statements(st)


def latest(metrics: list[Metric]) -> dict[str, Metric]:
    """Latest value per key, only from the most recent period (never mixing years)."""
    if not metrics:
        return {}
    newest = metrics[-1].period
    return {m.key: m for m in metrics if m.period == newest}


def _previous(annual: list[Metric]) -> dict[str, Metric]:
    periods = list(dict.fromkeys(m.period for m in annual))
    return {m.key: m for m in annual if len(periods) > 1 and m.period == periods[-2]}


def change_facts(annual: list[Metric], subject: str) -> list[Fact]:
    """Latest year against the one before, with the direction stated by code."""
    now, before = latest(annual), _previous(annual)
    out = []
    for key in TREND_KEYS:
        a, b = now.get(key), before.get(key)
        if not a or not b or a.value is None or b.value is None:
            continue
        direction = (a.value > b.value) - (a.value < b.value)
        verb = {1: "rose", -1: "fell", 0: "was unchanged"}[direction]
        out.append(
            Fact(
                f"{subject} {a.name} {verb} from {display(b)} to {display(a)} ({b.period} to {a.period})",
                tuple(dict.fromkeys(a.source_ids + b.source_ids)),
                metric_topics(key),
                direction=direction,
            )
        )
    return out


def trend_statements(annual: list[Metric], years: int = 4) -> dict[str, Statement]:
    """'Revenue: FY2024 $60.92 billion -> FY2025 ...' for each tracked metric."""
    out = {}
    for key in TREND_KEYS:
        rows = [m for m in annual if m.key == key and m.value is not None][-years:]
        if rows:
            path = " -> ".join(f"{m.period.split(' (')[0]} {display(m)}" for m in rows)
            out[key] = Statement(
                text=f"{rows[-1].name}: {path}.",
                kind="calculated",
                source_ids=list(dict.fromkeys(i for m in rows for i in m.source_ids)),
            )
    return out


def observations(annual: list[Metric]) -> tuple[list[Statement], list[Statement]]:
    """Rule-based strengths and weaknesses from calculated metrics."""
    now, previous = latest(annual), _previous(annual)
    strengths: list[Statement] = []
    weaknesses: list[Statement] = []

    def say(target, key, text):
        m = now[key]
        target.append(
            Statement(text=text.format(v=display(m), p=m.period), source_ids=m.source_ids, kind="calculated")
        )

    rules = (
        ("revenue_growth", lambda v: v >= 10, strengths, "Revenue grew {v} in {p}."),
        ("revenue_growth", lambda v: v < 0, weaknesses, "Revenue changed {v} in {p}."),
        ("earnings_growth", lambda v: v >= 10, strengths, "Net income grew {v} in {p}."),
        ("earnings_growth", lambda v: v < 0, weaknesses, "Net income changed {v} in {p}."),
        ("net_margin", lambda v: v >= 15, strengths, "Net margin was {v} in {p}."),
        ("net_margin", lambda v: v < 0, weaknesses, "The company made a loss: net margin {v} in {p}."),
        ("free_cash_flow", lambda v: v > 0, strengths, "Free cash flow was positive at {v} in {p}."),
        ("free_cash_flow", lambda v: v < 0, weaknesses, "Free cash flow was negative at {v} in {p}."),
        ("current_ratio", lambda v: v >= 1.5, strengths, "Current ratio was {v} in {p}."),
        ("current_ratio", lambda v: v < 1, weaknesses, "Current ratio was below 1, at {v}, in {p}."),
        ("debt_to_equity", lambda v: v <= 0.5, strengths, "Debt to equity was low at {v} in {p}."),
        ("debt_to_equity", lambda v: v > 2, weaknesses, "Debt to equity was high at {v} in {p}."),
    )
    for key, test, target, text in rules:
        metric = now.get(key)
        if metric and metric.value is not None and test(metric.value):
            say(target, key, text)
    for key in ("gross_margin", "operating_margin"):
        current, before = now.get(key), previous.get(key)
        if current and before and current.value is not None and before.value is not None:
            change = current.value - before.value
            if abs(change) >= 2:
                direction = "expanded" if change > 0 else "contracted"
                (strengths if change > 0 else weaknesses).append(
                    Statement(
                        text=f"{current.name} {direction} from {display(before)} to {display(current)} "
                        f"in {current.period}.",
                        source_ids=list(dict.fromkeys(current.source_ids + before.source_ids)),
                        kind="calculated",
                    )
                )
    return strengths, weaknesses


def run(ctx: Context, state: dict) -> dict:
    ticker = state["ticker"]
    cik = (state.get("company_data") or {}).get("cik")
    st, analyzed = load(ctx, ticker, cik)
    findings = FinancialFindings(currency=st.currency, **analyzed)
    findings.strengths, findings.weaknesses = observations(findings.annual)

    for peer in state["request"].compare_tickers:
        try:
            peer_st, peer_data = load(ctx, peer)
        except FinSightError as exc:
            findings.limitations.append(f"Comparison with {peer} unavailable: {exc}")
            continue
        findings.peers[peer] = [m for k, m in latest(peer_data["annual"]).items() if k in PEER_KEYS]
        st.sources.update(peer_st.sources)
    findings.comparisons = compare.financial_comparisons(latest(findings.annual), findings.peers)
    if any(not c.comparable for c in findings.comparisons):
        findings.limitations.append("Some peer figures cover periods too far apart to compare")
    if not findings.annual:
        findings.limitations.append("No annual XBRL financial data found")
    findings.limitations += sorted(
        {f"{m.name}, {m.period}: {m.reason}" for m in latest(findings.annual).values() if m.value is None}
    )

    evidence = Evidence()
    for fact in change_facts(findings.annual, ticker):
        evidence.add(fact)
    for key, metric in latest(findings.annual).items():
        if key in TREND_KEYS or key.endswith("growth"):
            evidence.add(metric_fact(metric, ticker))
    for item in findings.comparisons:
        line = compare.statement(item, ticker)
        evidence.add(Fact(line.text, tuple(line.source_ids), frozenset({item.topic})))
    if state["request"].depth != "quick":
        findings.interpretation, notes = interpret(
            ctx, "financial analyst", TASK.format(ticker=ticker), evidence, findings.comparisons
        )
        findings.limitations += notes
    return {
        "financial_findings": findings,
        "financial_data": {"shares": st.parsed.get("shares"), "currency": st.currency},
        "sources": st.sources,
    }
