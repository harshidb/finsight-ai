"""supervisor -> [research | financial | market] -> valuation -> risk -> strategist <-> critic -> finalize"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Timeout

from langgraph.graph import END, START, StateGraph

from backend.agents import critic, financial, market, research, risk, strategist, supervisor
from backend.agents.base import Context
from backend.calculations import financial_metrics as fm
from backend.core.errors import FinSightError
from backend.graph.state import FinancialAnalysisState
from backend.schemas.agents import AnalysisRequest
from backend.schemas.common import Metric, now
from backend.schemas.report import Critique

log = logging.getLogger(__name__)

AGENTS = ("supervisor", "research", "financial", "market", "risk", "strategist", "critic")
StatusCallback = Callable[[str, str, str], None]


def valuation(state: dict) -> dict:
    """P/E and P/S need both filings and a price, so they run after the parallel agents join."""
    findings, prices = state.get("financial_findings"), state.get("market_findings")
    if not findings or not prices:
        return {}
    by_key = financial.latest(findings.annual)
    close = next((m for m in prices.metrics if m.key == "last_close"), None)
    shares = (state.get("financial_data") or {}).get("shares")
    if not close or not shares:
        return {"errors": ["Valuation multiples unavailable: no shares outstanding or price"]}
    market_cap = close.value * shares["val"]
    updated = findings.model_copy(deep=True)
    if shares["end"] < state["analysis_date"][:4] + "-01-01":
        updated.limitations.append(f"Share count used for market cap is dated {shares['end']}")
    for key, name, concept in (
        ("pe_ratio", "Price to earnings", "net_income"),
        ("ps_ratio", "Price to sales", "revenue"),
    ):
        base = by_key.get(concept)
        has_value = base is not None and base.value is not None
        amount = fm.Amount(float(base.value or 0), findings.currency) if base and has_value else None
        result = fm.price_multiple(market_cap, prices.currency, amount)
        updated.valuation.append(
            Metric(
                key=key,
                name=name,
                value=result.value,
                unit="ratio",
                reason=result.reason,
                period=f"price {prices.as_of} vs {base.period}" if base else "",
                formula=f"(last close x shares outstanding at {shares['end']}) / {concept.replace('_', ' ')}",
                inputs={
                    "last_close": close.value,
                    "shares": shares["val"],
                    concept: base.value if base else None,
                },
                source_ids=close.source_ids + (base.source_ids if base else []),
                currency=findings.currency,
            )
        )
    return {"financial_findings": updated}


def build_graph(ctx: Context, on_status: StatusCallback = lambda *_: None):
    def guarded(name: str, agent: Callable):
        """Status tracking, deadline and failure isolation for one agent."""

        def node(state: dict) -> dict:
            on_status(name, "running", "")
            started, clock = now(), time.monotonic()
            detail, status, update = "", "completed", {}
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                update = pool.submit(agent, ctx, state).result(timeout=ctx.settings.agent_timeout)
            except Timeout:
                status, detail = "failed", f"timed out after {ctx.settings.agent_timeout:.0f}s"
            except FinSightError as exc:
                status, detail = "failed", str(exc)
            except Exception as exc:  # one agent must never take down the run
                log.exception("%s agent crashed", name)
                status, detail = "failed", f"internal error ({type(exc).__name__})"
            finally:
                # ponytail: a timed-out thread cannot be killed; its HTTP/LLM timeouts end it
                pool.shutdown(wait=False, cancel_futures=True)
            if status == "completed":
                notes = [
                    x
                    for key in ("research_findings", "financial_findings", "market_findings", "risk_findings")
                    if key in update
                    for x in update[key].limitations
                    if "unavailable" in x.lower() or "Removed" in x
                ]
                if notes or update.get("errors"):
                    status, detail = "degraded", "; ".join(notes or update["errors"])[:400]
            else:
                update = {**update, "errors": [f"{name}: {detail}"]}
            on_status(name, status, detail)
            update["execution_metadata"] = {
                name: {
                    "status": status,
                    "detail": detail,
                    "started_at": started.isoformat(),
                    "seconds": round(time.monotonic() - clock, 2),
                }
            }
            return update

        return node

    def critic_node(ctx, state):
        return critic.run(ctx, state)

    graph = StateGraph(FinancialAnalysisState)
    for name, agent in (
        ("supervisor", supervisor.run),
        ("research", research.run),
        ("financial", financial.run),
        ("market", market.run),
        ("risk", risk.run),
        ("strategist", strategist.run),
        ("critic", critic_node),
    ):
        graph.add_node(name, guarded(name, agent))  # type: ignore[type-var]

    def valuation_node(state: dict) -> dict:
        try:
            return valuation(state)
        except Exception as exc:  # optional step
            log.exception("valuation failed")
            return {"errors": [f"Valuation multiples unavailable ({type(exc).__name__})"]}

    graph.add_node("valuation", valuation_node)  # type: ignore[type-var]

    def finalize(state: dict) -> dict:
        if "draft" not in state:
            raise FinSightError("Synthesis failed; no report could be produced")
        state = dict(state)
        if "critique" not in state:  # the critic itself failed: do not publish unchecked model text
            state["draft"] = {
                **state["draft"],
                "claims": {},
                "by_model": False,
                "note": "Critic failed; unchecked AI synthesis was discarded",
            }
            state["critique"] = Critique(model_review="critic failed")
        return {"final_report": critic.assemble(state, ctx.llm.name)}

    graph.add_node("finalize", finalize)  # type: ignore[type-var]
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda s: END if s.get("fatal") else ["research", "financial", "market"],
        ["research", "financial", "market", END],
    )
    graph.add_edge(["research", "financial", "market"], "valuation")
    graph.add_edge("valuation", "risk")
    graph.add_edge("risk", "strategist")
    graph.add_edge("strategist", "critic")
    graph.add_conditional_edges(
        "critic",
        lambda s: "strategist" if s.get("critic_issues") else "finalize",
        ["strategist", "finalize"],
    )
    graph.add_edge("finalize", END)
    return graph.compile()


def run_analysis(ctx: Context, request: AnalysisRequest, on_status: StatusCallback = lambda *_: None) -> dict:
    return build_graph(ctx, on_status).invoke(
        {"request": request, "ticker": request.ticker, "sources": {}, "errors": [], "execution_metadata": {}}
    )
