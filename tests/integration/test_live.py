"""Real external services. Run with `make integration`; each test skips if not configured."""

import pytest

from backend.core.config import Settings
from backend.core.http import Http
from backend.data_providers.finnhub import FinnhubClient
from backend.data_providers.fred import FredClient
from backend.data_providers.prices import PriceProvider
from backend.data_providers.sec import SecClient
from backend.llm.providers import LLM
from backend.rag.filing_parser import html_to_text, split_sections
from backend.schemas.agents import Insights
from backend.tools.financials import Statements, analyze_statements

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings() -> Settings:
    return Settings()


def test_sec_financials_and_filing_sections(settings):
    if not settings.sec_configured:
        pytest.skip("SEC_USER_AGENT not set")
    sec = SecClient(settings, Http())
    cik, _ = sec.lookup("NVDA")
    revenue = {
        m.period[:6]: m.value
        for m in analyze_statements(Statements("NVDA", cik, sec.statements(cik)))["annual"]
        if m.key == "revenue"
    }
    assert revenue["FY2025"] == 130_497_000_000  # NVIDIA fiscal 2025, ended January 2025
    filing = next(f for f in sec.profile(cik, "NVDA")["filings"] if f["form"] == "10-K")
    sections = split_sections(html_to_text(sec.document(filing["url"])))
    assert len(sections.get("risk_factors", "")) > 5000 and len(sections.get("business", "")) > 2000


@pytest.mark.parametrize(
    "client, call, key",
    [
        (FinnhubClient, lambda c: c.profile("AAPL")["name"], "finnhub_api_key"),
        (FredClient, lambda c: c.latest("fed_funds")[0].value, "fred_api_key"),
    ],
)
def test_keyed_providers(settings, client, call, key):
    if not getattr(settings, key).get_secret_value():
        pytest.skip(f"{key} not set")
    assert call(client(settings, Http())) is not None


def test_price_history(settings):
    if not (settings.enable_yfinance or settings.alpha_vantage_api_key.get_secret_value()):
        pytest.skip("no price provider configured")
    assert len(PriceProvider(settings, Http()).history("AAPL").closes) >= 60


def test_llm_structured_output(settings):
    llm = LLM(settings)
    ready, problem = llm.check()
    if not ready:
        pytest.skip(problem)
    result = llm.structured(Insights, "Cite the fact id. Write no numbers.", "[F1] Revenue rose.")
    assert result.claims
