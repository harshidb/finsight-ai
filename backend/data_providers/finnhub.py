from datetime import date, timedelta

from backend.core.config import Settings
from backend.core.errors import NotConfigured, ProviderError
from backend.core.http import Http
from backend.core.security import clean_external
from backend.schemas.common import Source

BASE = "https://finnhub.io/api/v1"


class FinnhubClient:
    def __init__(self, settings: Settings, http: Http):
        self.settings = settings
        self.http = http

    @property
    def configured(self) -> bool:
        return bool(self.settings.finnhub_api_key.get_secret_value())

    def _get(self, path: str, params: dict, ttl: float):
        if not self.configured:
            raise NotConfigured("Finnhub: FINNHUB_API_KEY is not set")
        # header, not ?token=, so the key never appears in URLs or logs
        headers = {"X-Finnhub-Token": self.settings.finnhub_api_key.get_secret_value()}
        return self.http.get("Finnhub", f"{BASE}{path}", params=params, headers=headers, ttl=ttl)

    def _source(self, path: str, ticker: str, data_type: str, **fields) -> Source:
        return Source.make(
            "Finnhub",
            path,
            source_url="https://finnhub.io/docs/api",
            ticker=ticker,
            data_type=data_type,
            **fields,
        )

    def profile(self, ticker: str) -> dict:
        data = self._get("/stock/profile2", {"symbol": ticker}, 86400)
        if not data:
            raise ProviderError(f"Finnhub: no profile for {ticker}")
        cap = data.get("marketCapitalization")  # reported in millions of `currency`
        return {
            "name": data.get("name", ""),
            "industry": data.get("finnhubIndustry", ""),
            "exchange": data.get("exchange", ""),
            "currency": data.get("currency", "USD"),
            "website": data.get("weburl", ""),
            "market_cap": cap * 1e6 if cap else None,
            "source": self._source("/stock/profile2", ticker, "company profile"),
        }

    def quote(self, ticker: str) -> dict:
        data = self._get("/quote", {"symbol": ticker}, 60)
        if not data or not data.get("c"):
            raise ProviderError(f"Finnhub: no quote for {ticker}")
        return {
            "price": data["c"],
            "change_pct": data.get("dp"),
            "timestamp": data.get("t"),
            "source": self._source("/quote", ticker, "quote (timeliness depends on plan/exchange)"),
        }

    def news(self, ticker: str, days: int = 30, limit: int = 12) -> list[dict]:
        today = date.today()
        data = self._get(
            "/company-news",
            {"symbol": ticker, "from": str(today - timedelta(days=days)), "to": str(today)},
            1800,
        )
        if not isinstance(data, list):
            raise ProviderError("Finnhub: unexpected news format")
        items = []
        for row in sorted(data, key=lambda r: r.get("datetime", 0), reverse=True)[:limit]:
            published = date.fromtimestamp(row["datetime"]) if row.get("datetime") else None
            url = row.get("url", "")
            url = url if url.startswith(("https://", "http://")) else ""
            headline = clean_external(row.get("headline", ""), 300)
            source = Source.make(
                "Finnhub",
                "/company-news",
                source_url=url,
                ticker=ticker,
                published_at=published,
                data_type="news",
                data_period=headline[:60],
            )
            items.append(
                {
                    "headline": headline,
                    "summary": clean_external(row.get("summary", ""), 500),
                    "publisher": clean_external(row.get("source", ""), 60),
                    "published": str(published or ""),
                    "url": url,
                    "source": source,
                }
            )
        return items

    def peers(self, ticker: str) -> list[str]:
        data = self._get("/stock/peers", {"symbol": ticker}, 86400)
        return [p for p in data if isinstance(p, str) and p != ticker][:8]

    def search(self, query: str) -> list[dict]:
        data = self._get("/search", {"q": query}, 86400)
        return [
            {"symbol": r.get("symbol"), "description": r.get("description")}
            for r in data.get("result", [])[:10]
        ]
