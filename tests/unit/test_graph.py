import pytest

from backend.agents import market, supervisor
from backend.agents.base import Context
from backend.core.errors import LLMUnavailable
from backend.data_providers.finnhub import FinnhubClient
from backend.data_providers.fred import FredClient
from backend.data_providers.prices import PriceProvider
from backend.data_providers.sec import SecClient
from backend.graph.workflow import AGENTS, run_analysis
from backend.llm.providers import LLM
from backend.schemas.agents import AnalysisRequest, Insight, Insights
from backend.schemas.report import SECTIONS
from tests.fixtures import BAD_CLAIMS, FakeLLM, HallucinatingLLM


def make_context(settings, http, llm):
    ready, problem = llm.check()
    return Context(
        settings,
        llm,
        ready,
        problem,
        SecClient(settings, http),
        FinnhubClient(settings, http),
        FredClient(settings, http),
        PriceProvider(settings, http),
    )


def analyze(settings, http, llm=None, **request):
    events = []
    state = run_analysis(
        make_context(settings, http, llm or FakeLLM()),
        AnalysisRequest(ticker="ACME", **request),
        lambda *event: events.append(event),
    )
    return state, events


def test_full_run_produces_cited_report(settings, http):
    state, events = analyze(settings, http)
    report = state["final_report"]
    assert report.company_name == "ACME Robotics, Inc."
    assert set(state["execution_metadata"]) == set(AGENTS)
    assert {e[0] for e in events} == set(AGENTS)
    known = {s.id for s in report.sources}
    statements = [s for items in report.sections.values() for s in items]
    assert statements and all(s.source_ids and set(s.source_ids) <= known for s in statements)
    assert any(r.basis == "documented" and "supplier" in r.evidence for r in report.risk.risks)
    close = next(m.value for m in report.market.metrics if m.key == "last_close")
    valuation = {m.key: m.value for m in report.financial.valuation}
    assert valuation["pe_ratio"] == pytest.approx(close * 100e6 / 600e6)
    assert valuation["ps_ratio"] == pytest.approx(close * 100e6 / 2400e6)
    assert report.market.provider == "Alpha Vantage" and report.market.data_type


def test_parallel_agents_run_before_risk(settings, http):
    _, events = analyze(settings, http)
    order = [name for name, status, _ in events if status != "running"]
    assert set(order[1:4]) == {"research", "financial", "market"} and order[4] == "risk"


def test_failed_agent_is_reported_and_run_continues(settings, http, router, monkeypatch):
    def boom(*_):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(market, "run", boom)
    state, events = analyze(settings, http)
    report = state["final_report"]
    assert report.agent_status["market"] == "failed"
    assert report.agent_status["financial"] == "completed"
    assert "Market analysis could not be completed" in report.missing_data
    assert "secret internal detail" not in report.model_dump_json()


def test_provider_outage_degrades(settings, http, router):
    router.fail = {"companyfacts": 500, "finnhub": 403}
    state, _ = analyze(settings, http)
    report = state["final_report"]
    assert report.agent_status["financial"] == "failed"
    assert report.agent_status["research"] == "degraded"
    assert report.market.metrics and "Financial analysis could not be completed" in report.missing_data


def test_timeout(settings, http, monkeypatch):
    import time

    monkeypatch.setattr(market, "run", lambda *_: time.sleep(1))
    state, _ = analyze(settings.model_copy(update={"agent_timeout": 0.3}), http)
    assert "timed out" in state["execution_metadata"]["market"]["detail"]


def test_deep_depth_runs_model_review(settings, http):
    llm = FakeLLM()
    state, _ = analyze(settings, http, llm, depth="deep")
    assert "ReviewVerdict" in llm.calls
    assert state["final_report"].critique.model_review.startswith("completed")


def test_unknown_ticker_stops_early(settings, http):
    ctx = make_context(settings, http, FakeLLM())
    state = run_analysis(ctx, AnalysisRequest(ticker="ZZZZ"))
    assert "not in SEC" in state["fatal"] and "final_report" not in state


def test_supervisor_focus(settings, http):
    llm = FakeLLM()
    ctx = make_context(settings, http, llm)
    assert supervisor.focus_of(ctx, "What are the revenue trends?") == ["financials"]
    assert llm.calls == []
    assert supervisor.focus_of(ctx, "Tell me something") == ["risk"]
    assert llm.calls == ["Focuses"]


def ai_text(report):
    return " ".join(
        s.text for items in report.sections.values() for s in items if s.kind == "ai_interpretation"
    )


def test_report_structure_labels_and_period(settings, http):
    state, _ = analyze(settings, http)
    report = state["final_report"]
    assert list(report.sections) == list(SECTIONS)
    assert "financial statements FY2024" in report.analysis_period and "prices to" in report.analysis_period
    assert report.data_retrieved.endswith("UTC")
    overview = " ".join(s.text for s in report.sections["company_overview"])
    assert "Industrial Robots" in overview and "item 5.02" in overview
    model = " ".join(s.text for s in report.sections["business_model"])
    assert "revenue by business segment: Hardware 75.0%, Software And Services 25.0%" in model
    ai = [s for items in report.sections.values() for s in items if s.kind == "ai_interpretation"]
    assert ai and all(s.support and s.source_ids for s in ai)


def test_missing_evidence_is_stated(settings, http, router):
    router.fail = {"/Archives/": 403}
    state, _ = analyze(settings, http)
    report = state["final_report"]
    assert report.warnings["business_model"].startswith("Not established")
    assert report.warnings["risk_assessment"].startswith("Uncertain")
    assert report.research.summary == []  # never asked to describe a business it has not read


def test_hallucinations_are_removed_after_one_revision(settings, http):
    llm = HallucinatingLLM()
    state, _ = analyze(settings, http, llm)
    report = state["final_report"]
    assert llm.calls.count("LLMReport") == 2 and report.critique.revisions == 1
    assert ai_text(report) == ""
    for text in (*list(BAD_CLAIMS.values())[:2], "superb"):
        assert text not in report.model_dump_json(include={"sections"})
    assert any("no evidence cited" in r for r in report.critique.removed)
    assert any("(financial analyst)" in r for r in report.critique.removed)
    assert not any(r.title == "Invented" for r in report.risk.risks)
    assert report.sections["financial_health"]  # facts remain without any model text
    assert "No verified interpretation" in report.warnings["financial_health"]


def test_failed_revision_keeps_the_verified_part_of_the_first_draft(settings, http):
    class DiesOnRevision(FakeLLM):
        def structured(self, schema, system, user):
            if schema.__name__ != "LLMReport":
                return super().structured(schema, system, user)
            if "LLMReport" in self.calls:
                raise LLMUnavailable("gone")
            report = super().structured(schema, system, user)
            report.bull_perspective = [Insight(facts=["F1"], interpretation=BAD_CLAIMS["figure"])]
            return report

    state, _ = analyze(settings, http, DiesOnRevision())
    report = state["final_report"]
    assert any(s.kind == "ai_interpretation" for s in report.sections["key_findings"])
    assert "99.0" not in report.model_dump_json(include={"sections"})


def test_invalid_model_responses_degrade_cleanly(settings, http):
    class Garbage(FakeLLM):
        def structured(self, schema, system, user):
            raise LLMUnavailable("fake: ValidationError")

    state, _ = analyze(settings, http, Garbage())
    report = state["final_report"]
    assert report.agent_status["financial"] == "failed"
    assert report.agent_status["strategist"] == "completed"
    assert "AI synthesis failed" in report.missing_data[0] and ai_text(report) == ""


def test_without_llm_only_facts_are_reported(settings, http):
    llm = FakeLLM(ok=False)
    state, _ = analyze(settings, http, llm)
    report = state["final_report"]
    assert llm.calls == [] and "not used" in report.llm
    assert report.missing_data[0].startswith("No AI synthesis")
    assert report.sections["financial_health"] and report.sections["key_findings"]


def test_quick_depth_uses_one_model_call_and_skips_filings(settings, http, router):
    llm = FakeLLM()
    analyze(settings, http, llm, depth="quick")
    assert llm.calls == ["LLMReport"]
    assert not any("/Archives/" in str(r.url) for r in router.requests)


def test_peer_comparisons_are_computed_in_code(settings, http):
    state, _ = analyze(settings, http, compare_tickers=["ACME"])
    report = state["final_report"]
    assert report.market.peer_comparisons and report.financial.comparisons
    assert any("equal at this precision" in s.text for s in report.sections["market_performance"])


def test_invalid_structured_output_is_retried_then_refused(settings):
    class Model:
        calls = 0

        def with_structured_output(self, schema, **_):
            outer = self

            class Runnable:
                def invoke(self, messages):
                    outer.calls += 1
                    return {"wrong": "shape"}

            return Runnable()

    llm = LLM(settings)
    llm._model = Model()
    with pytest.raises(LLMUnavailable):
        llm.structured(Insights, "s", "u")
    assert llm._model.calls == 2
