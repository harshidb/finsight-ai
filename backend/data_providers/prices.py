"""End-of-day price history. Alpha Vantage, or yfinance when explicitly enabled."""

from dataclasses import dataclass, field

import pandas as pd

from backend.core.config import Settings
from backend.core.errors import NotConfigured, ProviderError
from backend.core.http import Http
from backend.schemas.common import Source

AV_URL = "https://www.alphavantage.co/query"


@dataclass
class PriceSeries:
    ticker: str
    provider: str
    currency: str
    closes: pd.Series  # date-indexed, oldest first
    adjusted: bool
    source: Source
    data_type: str = "historical end-of-day"
    issues: list[str] = field(default_factory=list)  # anything odd in the provider's records

    @property
    def as_of(self) -> str:
        return self.closes.index[-1].date().isoformat()


def _series(
    ticker: str,
    provider: str,
    closes: pd.Series,
    currency: str,
    adjusted: bool,
    url: str,
    endpoint: str,
    splits: pd.Series | None = None,
) -> PriceSeries:
    """Order the records and report, never silently repair, anything wrong with them."""
    issues = []
    closes = closes.sort_index()
    if repeated := int(closes.index.duplicated().sum()):
        issues.append(f"{provider} returned {repeated} duplicated date(s); the last record was used")
        closes = closes[~closes.index.duplicated(keep="last")]
    valid = closes.notna() & (closes > 0)
    if (~valid).any():
        days = ", ".join(str(d.date()) for d in closes[~valid].index[:5])
        issues.append(f"{provider} returned {int((~valid).sum())} empty or non-positive close(s): {days}")
        closes = closes[valid]
    if closes.empty:
        raise ProviderError(f"{provider}: no price history for {ticker}")
    gaps = closes.index.to_series().diff().dt.days
    if (missing := gaps[gaps > 5]).size:
        spans = ", ".join(f"{int(n)} days before {str(d)[:10]}" for d, n in missing.tail(3).items())
        issues.append(f"Missing trading sessions: {spans}")
    if splits is not None and (splits := splits[splits.fillna(0) != 0]).size:
        listed = ", ".join(f"{str(d)[:10]} ({r:g}:1)" for d, r in splits.items())
        issues.append(f"Provider records stock split(s) on {listed}")
    span = f"{closes.index[0].date()} to {closes.index[-1].date()}"
    source = Source.make(
        provider,
        endpoint,
        source_url=url,
        ticker=ticker,
        data_period=span,
        data_type="historical end-of-day prices",
    )
    return PriceSeries(ticker, provider, currency, closes, adjusted, source, issues=issues)


def _alpha_vantage_error(data: dict) -> str | None:
    # Alpha Vantage reports quota and key problems with HTTP 200 (and can echo the key back).
    if "Time Series (Daily)" in data:
        return None
    if "Note" in data or "Information" in data:
        return "request limit reached or endpoint requires a paid plan"
    return "no data returned (unknown symbol or bad request)"


class PriceProvider:
    def __init__(self, settings: Settings, http: Http):
        self.settings = settings
        self.http = http

    def _yahoo(self, ticker: str) -> PriceSeries:
        try:
            import yfinance
        except ImportError:
            raise NotConfigured('yfinance: install with pip install -e ".[yahoo]"') from None
        try:
            stock = yfinance.Ticker(ticker.replace(".", "-"))
            frame = stock.history(period="2y", auto_adjust=True, timeout=20)
            currency = stock.history_metadata.get("currency", "USD")
            frame.index = frame.index.tz_localize(None).normalize()
            closes, splits = frame["Close"], frame.get("Stock Splits")
        except Exception as exc:  # the library raises many unrelated types
            raise ProviderError(f"yfinance: request failed ({type(exc).__name__})") from None
        return _series(
            ticker,
            "Yahoo Finance (yfinance)",
            closes,
            currency,
            True,
            f"https://finance.yahoo.com/quote/{ticker.replace('.', '-')}/history",
            "Ticker.history",
            splits,
        )

    def _alpha_vantage(self, ticker: str) -> PriceSeries:
        data = self.http.get(
            "Alpha Vantage",
            AV_URL,
            ttl=43200,
            reject=_alpha_vantage_error,
            params={
                "function": "TIME_SERIES_DAILY",
                "symbol": ticker,
                "outputsize": "compact",
                "apikey": self.settings.alpha_vantage_api_key.get_secret_value(),
            },
        )
        rows = data["Time Series (Daily)"]
        closes = pd.Series({pd.Timestamp(day): float(row["4. close"]) for day, row in rows.items()})
        return _series(
            ticker,
            "Alpha Vantage",
            closes,
            "USD",
            False,
            "https://www.alphavantage.co/documentation/#daily",
            "TIME_SERIES_DAILY",
        )

    def history(self, ticker: str) -> PriceSeries:
        providers = []
        if self.settings.enable_yfinance:
            providers.append(self._yahoo)
        if self.settings.alpha_vantage_api_key.get_secret_value():
            providers.append(self._alpha_vantage)
        if not providers:
            raise NotConfigured(
                "Price history: set ALPHA_VANTAGE_API_KEY, or ENABLE_YFINANCE=true (see README)"
            )
        problems = []
        for provider in providers:
            try:
                return provider(ticker)
            except (ProviderError, NotConfigured) as exc:
                problems.append(str(exc))
        raise ProviderError("; ".join(problems))
