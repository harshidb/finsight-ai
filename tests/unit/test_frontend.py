"""Render every Streamlit page against the real API (external providers mocked)."""

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.api.main import create_app
from backend.schemas.agents import AnalysisRequest
from frontend.utils import api_client
from tests.unit.test_api import service  # noqa: F401  (fixture)

PAGES = [
    "views/dashboard.py",
    "views/company.py",
    "views/financials.py",
    "views/report.py",
    "views/history.py",
]


@pytest.fixture
def app(service, monkeypatch):  # noqa: F811
    api_client.market_overview.clear()
    api_client.export.clear()
    analysis_id = service.repository.create(AnalysisRequest(ticker="ACME"), ("supervisor",))
    with TestClient(create_app(service)) as client:
        analysis_id = client.post("/api/v1/analyze", json={"ticker": "ACME", "compare_tickers": ["ACME"]})
        analysis_id = analysis_id.json()["analysis_id"]
        service.wait(analysis_id, 60)

        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            if response.status_code >= 400:
                raise api_client.ApiError(response.text)
            if response.status_code == 204:
                return None
            is_json = "json" in response.headers.get("content-type", "")
            return response.json() if is_json else response.content

        monkeypatch.setattr(api_client, "request", request)
        at = AppTest.from_file("../../frontend/app.py", default_timeout=60)
        at.session_state["job"] = analysis_id
        yield at.run()


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_errors(app, page):
    app.switch_page(page).run()
    assert not app.exception, app.exception
    assert not app.error, [e.value for e in app.error]
    assert app.markdown


def test_report_page_shows_sections_and_history_lists_rows(app):
    app.switch_page("views/report.py").run()
    text = " ".join(m.value for m in app.markdown)
    assert "Company overview" in text and "Bull perspective" in text
    app.switch_page("views/history.py").run()
    assert "ACME" in set(app.dataframe[0].value["Ticker"])


def test_dashboard_reports_unreachable_api(monkeypatch):
    def down(*_, **__):
        raise api_client.ApiError("Cannot reach the API")

    api_client.market_overview.clear()
    monkeypatch.setattr(api_client, "request", down)
    at = AppTest.from_file("../../frontend/app.py", default_timeout=60).run()
    assert not at.exception and "Cannot reach" in at.error[0].value


def test_company_search_selects_a_ticker(app):
    app.switch_page("views/company.py").run()
    app.text_input[0].set_value("robot")
    app.button[0].click().run()
    assert not app.exception and not app.error
    next(b for b in app.button if b.label.startswith("ACME")).click().run()
    assert app.session_state["ticker"] == "ACME"
