import httpx
import pytest

from backend.core.config import Settings
from backend.core.http import Http
from tests import fixtures


class Router:
    """Mock transport for every external API. `fail` maps a URL fragment to a status code."""

    def __init__(self):
        self.fail: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for fragment, status in self.fail.items():
            if fragment in url:
                return httpx.Response(status)
        if "company_tickers" in url:
            return httpx.Response(200, json=fixtures.tickers())
        if "submissions" in url:
            return httpx.Response(200, json=fixtures.submissions())
        if "companyfacts" in url:
            return httpx.Response(200, json=fixtures.company_facts())
        if "/Archives/" in url:
            return httpx.Response(200, text=fixtures.FILING_HTML)
        if "alphavantage" in url:
            return httpx.Response(200, json=fixtures.av_daily())
        if "finnhub" in url:
            return _finnhub(request)
        if "stlouisfed" in url:
            return httpx.Response(
                200,
                json={
                    "observations": [
                        {"date": "2026-11-01", "value": "."},
                        {"date": "2026-10-01", "value": "4.25"},
                    ]
                },
            )
        return httpx.Response(404)


def _finnhub(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("profile2"):
        return httpx.Response(
            200,
            json={
                "name": "ACME Robotics",
                "currency": "USD",
                "marketCapitalization": 12000,
                "exchange": "NASDAQ",
            },
        )
    if path.endswith("company-news"):
        return httpx.Response(
            200,
            json=[
                {
                    "headline": "ACME <b>opens</b> new factory",
                    "summary": "Capacity expansion announced.",
                    "source": "Test Wire",
                    "url": "https://news.test/acme",
                    "datetime": 1_790_000_000,
                }
            ],
        )
    if path.endswith("peers"):
        return httpx.Response(200, json=["ACME", "GLBX"])
    if path.endswith("quote"):
        return httpx.Response(200, json={"c": 80.0, "dp": 1.0, "t": 1_790_000_000})
    return httpx.Response(404)


@pytest.fixture
def router() -> Router:
    return Router()


@pytest.fixture
def http(router) -> Http:
    return Http(httpx.Client(transport=httpx.MockTransport(router)), backoff=0)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        sec_user_agent="Test Suite tester@finsight.test",
        finnhub_api_key="test-finnhub-key",
        fred_api_key="test-fred-key",
        alpha_vantage_api_key="test-av-key",
        enable_yfinance=False,
        database_url=f"sqlite:///{tmp_path}/test.db",
    )
