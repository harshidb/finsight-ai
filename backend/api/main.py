"""FastAPI application. Intended for localhost; there is no authentication."""

import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from backend.core.config import get_settings
from backend.core.errors import (
    FinSightError,
    LLMUnavailable,
    NotConfigured,
    ProviderError,
    UnknownTicker,
)
from backend.core.security import setup_logging, validate_ticker
from backend.database.repository import Repository
from backend.schemas.agents import AnalysisRequest
from backend.schemas.report import Report
from backend.services import report_render
from backend.services.analysis import AnalysisService
from backend.services.container import Container
from backend.tools.financials import Statements, analyze_statements
from backend.tools.market import chart_series, price_metrics, quality_warnings

log = logging.getLogger(__name__)
STATUS = {UnknownTicker: 404, NotConfigured: 503, ProviderError: 502, LLMUnavailable: 503}


def _ticker(value: str) -> str:
    try:
        return validate_ticker(value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def create_app(service: AnalysisService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.service is None:
            settings = get_settings()
            setup_logging(settings.log_level, settings.secrets())
            app.state.service = AnalysisService(Container(settings), Repository(settings.database_url))
        app.state.service.repository.fail_interrupted()
        yield

    app = FastAPI(
        title="FinSight AI",
        version="0.1.0",
        lifespan=lifespan,
        description="Educational financial research. Not investment advice.",
    )
    app.state.service = service
    # blocks DNS-rebinding from a web page to this unauthenticated local server
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "api", "testserver"])

    @app.exception_handler(FinSightError)
    async def known_error(_: Request, exc: FinSightError):
        return JSONResponse({"detail": str(exc)}, status_code=STATUS.get(type(exc), 500))

    @app.exception_handler(Exception)
    async def unknown_error(_: Request, exc: Exception):
        log.error("unhandled error", exc_info=exc)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    def svc() -> AnalysisService:
        return app.state.service

    def analysis_or_404(analysis_id: str) -> dict:
        if row := svc().repository.get(analysis_id):
            return row
        raise HTTPException(404, "Analysis not found")

    @app.get("/health")
    def health() -> dict:
        c = svc().container
        ready, problem = c.llm.check()
        key = lambda secret: bool(secret.get_secret_value())  # noqa: E731
        return {
            "status": "ok",
            "llm": {"name": c.llm.name, "available": ready, "detail": problem},
            "configured": {
                "sec": c.settings.sec_configured,
                "finnhub": key(c.settings.finnhub_api_key),
                "fred": key(c.settings.fred_api_key),
                "alpha_vantage": key(c.settings.alpha_vantage_api_key),
                "yfinance": c.settings.enable_yfinance,
            },
        }

    @app.get("/api/v1/search")
    def search(q: str) -> dict:
        query = q.strip()
        if not 1 <= len(query) <= 60:
            raise HTTPException(422, "Search text must be 1-60 characters")
        c = svc().container
        if c.finnhub.configured:
            try:
                return {"provider": "Finnhub", "results": c.finnhub.search(query)}
            except ProviderError as exc:
                log.warning("Finnhub search failed: %s", exc)
        return {"provider": "SEC registrant list", "results": c.sec.search(query)}

    @app.get("/api/v1/company/{ticker}")
    def company(ticker: str) -> dict:
        ticker = _ticker(ticker)
        sec = svc().container.sec
        return sec.profile(sec.lookup(ticker)[0], ticker)

    @app.get("/api/v1/company/{ticker}/financials")
    def company_financials(ticker: str) -> dict:
        ticker = _ticker(ticker)
        sec = svc().container.sec
        cik = sec.lookup(ticker)[0]
        statements = Statements(ticker, cik, sec.statements(cik))
        data = analyze_statements(statements)
        return {
            "ticker": ticker,
            "currency": statements.currency,
            **data,
            "sources": list(statements.sources.values()),
        }

    @app.get("/api/v1/company/{ticker}/market")
    def company_market(ticker: str) -> dict:
        series = svc().container.prices.history(_ticker(ticker))
        return {
            "ticker": series.ticker,
            "provider": series.provider,
            "currency": series.currency,
            "as_of": series.as_of,
            "data_type": series.data_type,
            "adjusted": series.adjusted,
            "metrics": price_metrics(series),
            "series": chart_series(series),
            "warnings": quality_warnings(series),
            "sources": [series.source],
        }

    @app.get("/api/v1/market/overview")
    def market_overview() -> dict:
        c = svc().container
        indices, problems = [], []
        for symbol, name in (("SPY", "S&P 500 (SPY)"), ("QQQ", "Nasdaq 100 (QQQ)"), ("DIA", "Dow 30 (DIA)")):
            try:
                series = c.prices.history(symbol)
            except FinSightError as exc:
                problems.append(f"{name}: {exc}")
                if isinstance(exc, NotConfigured):
                    break
                continue
            closes = series.closes
            change = float((closes.iloc[-1] / closes.iloc[-2] - 1) * 100) if len(closes) > 1 else None
            indices.append(
                {
                    "name": name,
                    "close": float(closes.iloc[-1]),
                    "change_pct": change,
                    "as_of": series.as_of,
                    "provider": series.provider,
                }
            )
        macro, _, macro_problems = c.fred.snapshot()
        return {"indices": indices, "macro": macro, "problems": problems + macro_problems[:1]}

    @app.post("/api/v1/analyze", status_code=202)
    def analyze(request: AnalysisRequest) -> dict:
        analysis_id = svc().submit(request)
        return {"analysis_id": analysis_id, "status": "queued"}

    @app.get("/api/v1/analyses")
    def analyses(ticker: str | None = None, limit: int = 50) -> list[dict]:
        return svc().repository.list(_ticker(ticker) if ticker else None, max(1, min(limit, 200)))

    @app.get("/api/v1/analyses/{analysis_id}")
    def analysis(analysis_id: str) -> dict:
        return analysis_or_404(analysis_id)

    @app.delete("/api/v1/analyses/{analysis_id}", status_code=204)
    def delete(analysis_id: str) -> None:
        if not svc().repository.delete(analysis_id):
            raise HTTPException(404, "Analysis not found")

    @app.get("/api/v1/analyses/{analysis_id}/report")
    def report(analysis_id: str, format: Literal["json", "md", "pdf"] = "json"):
        row = analysis_or_404(analysis_id)
        if not row["report"]:
            raise HTTPException(409, f"No report: analysis is {row['status']}")
        data = Report.model_validate(row["report"])
        if format == "json":
            return data
        content = report_render.markdown(data) if format == "md" else report_render.pdf(data)
        media = "text/markdown; charset=utf-8" if format == "md" else "application/pdf"
        name = f"{data.ticker}-{data.analysis_date}.{format}"
        return Response(
            content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    return app


app = create_app()
