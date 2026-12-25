import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.database.repository import Repository
from backend.schemas.agents import AnalysisRequest
from backend.services.analysis import AnalysisService
from backend.services.container import Container
from tests.fixtures import FakeLLM


@pytest.fixture
def service(settings, http) -> AnalysisService:
    return AnalysisService(Container(settings, http, FakeLLM()), Repository(settings.database_url))


@pytest.fixture
def client(service):
    with TestClient(create_app(service)) as test_client:
        yield test_client


def run(client, service, **body) -> str:
    response = client.post("/api/v1/analyze", json={"ticker": "acme", **body})
    assert response.status_code == 202
    analysis_id = response.json()["analysis_id"]
    service.wait(analysis_id, 60)
    return analysis_id


def test_health_and_company_routes(client, settings):
    health = client.get("/health")
    assert health.json()["configured"]["sec"] is True
    assert "test-fred-key" not in health.text and "tester@" not in health.text
    assert client.get("/api/v1/company/ACME").json()["name"] == "ACME Robotics, Inc."
    financials = client.get("/api/v1/company/ACME/financials").json()
    assert financials["annual"] and financials["sources"]
    assert client.get("/api/v1/company/ACME/market").json()["provider"] == "Alpha Vantage"
    overview = client.get("/api/v1/market/overview").json()
    assert len(overview["indices"]) == 3 and overview["macro"]


def test_analysis_lifecycle_and_reports(client, service):
    analysis_id = run(client, service)
    row = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert row["status"] == "completed", row
    assert {a["status"] for a in row["agents"]} == {"completed"}
    assert client.get("/api/v1/analyses").json()[0]["company_name"] == "ACME Robotics, Inc."
    base = f"/api/v1/analyses/{analysis_id}/report"
    assert client.get(base).json()["ticker"] == "ACME"
    text = client.get(base, params={"format": "md"}).text
    for heading in (
        "1. Company overview",
        "7. Bull perspective",
        "10. Data limitations",
        "Sources and citations",
    ):
        assert f"# {heading}" in text
    assert "https://www.sec.gov/Archives/" in text and "revenue=2.4e+09" in text
    assert client.get(base, params={"format": "pdf"}).content.startswith(b"%PDF")
    assert client.delete(f"/api/v1/analyses/{analysis_id}").status_code == 204
    assert client.get(f"/api/v1/analyses/{analysis_id}").status_code == 404
    assert client.delete(f"/api/v1/analyses/{analysis_id}").status_code == 404


def test_search_endpoint(client, router):
    assert client.get("/api/v1/search", params={"q": "robot"}).json()["provider"] == "SEC registrant list"
    assert client.get("/api/v1/search", params={"q": " "}).status_code == 422
    assert client.get("/api/v1/search").status_code == 422


def test_errors_and_validation(client, service, router):
    assert client.post("/api/v1/analyze", json={"ticker": "bad ticker!"}).status_code == 422
    assert client.get("/api/v1/company/TOOLONGG").status_code == 422
    assert client.get("/api/v1/company/ZZZZ").status_code == 404
    router.fail = {"companyfacts": 500}
    response = client.get("/api/v1/company/ACME/financials")
    assert response.status_code == 502 and "HTTP 500" in response.json()["detail"]
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400


def test_unknown_ticker_fails_the_job(client, service):
    analysis_id = run(client, service, ticker="ZZZZ")
    row = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert row["status"] == "failed" and "not in SEC" in row["error"]
    assert client.get(f"/api/v1/analyses/{analysis_id}/report").status_code == 409


def test_partial_failure_is_persisted(client, service, router):
    router.fail = {"companyfacts": 500}
    analysis_id = run(client, service)
    row = client.get(f"/api/v1/analyses/{analysis_id}").json()
    assert row["status"] == "completed_with_errors"
    assert next(a for a in row["agents"] if a["agent"] == "financial")["status"] == "failed"


def test_interrupted_jobs_are_marked_failed_on_restart(service):
    analysis_id = service.repository.create(AnalysisRequest(ticker="ACME"), ("research",))
    service.repository.set_status(analysis_id, "running")
    with TestClient(create_app(service)):
        pass
    row = service.repository.get(analysis_id)
    assert row["status"] == "failed" and row["agents"][0]["status"] == "skipped"


async def test_async_client(service):
    transport = httpx.ASGITransport(app=create_app(service))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        assert (await client.get("/health")).status_code == 200
