from datetime import date

from backend.calculations import technical as ta
from backend.data_providers.prices import PriceSeries
from backend.schemas.common import Metric


def price_metrics(series: PriceSeries) -> list[Metric]:
    closes, sid = series.closes, [series.source.id]
    out: list[Metric] = []

    def add(key, name, value, unit, formula, reason="not enough price history"):
        out.append(
            Metric(
                key=key,
                name=name,
                value=None if value is None else float(value),
                unit=unit,
                period=f"as of {series.as_of}",
                formula=formula,
                source_ids=sid,
                currency=series.currency,
                reason="" if value is not None else reason,
            )
        )

    def last(values):
        value = values.iloc[-1]
        return None if value != value else value  # NaN check

    add("last_close", "Last close", closes.iloc[-1], "per_share", "provider end-of-day close")
    out[-1].kind = "retrieved"
    for label, months in ta.WINDOWS.items():
        add(
            f"return_{label}",
            f"{label} price return",
            ta.period_return(closes, months),
            "percent",
            f"last close / close {months} month(s) earlier - 1",
        )
    for window in (20, 50, 200):
        add(
            f"sma_{window}",
            f"{window}-day moving average",
            last(ta.sma(closes, window)),
            "per_share",
            f"mean of last {window} closes",
        )
    add("rsi_14", "RSI (14)", last(ta.rsi(closes)), "number", "Wilder RSI over 14 sessions")
    macd = ta.macd(closes)
    add("macd", "MACD (12/26)", last(macd["macd"]), "number", "EMA12 - EMA26")
    add("macd_signal", "MACD signal (9)", last(macd["signal"]), "number", "EMA9 of MACD")
    add(
        "volatility",
        "Annualised volatility",
        ta.annualized_volatility(closes),
        "percent",
        "stdev of daily returns (up to 1 year) x sqrt(252)",
    )
    add(
        "max_drawdown",
        "Maximum drawdown",
        ta.max_drawdown(closes.tail(ta.TRADING_DAYS)),
        "percent",
        "largest peak-to-trough fall in up to 1 year",
    )
    return out


def quality_warnings(
    series: PriceSeries, today: date | None = None, events: list[dict] | None = None
) -> list[str]:
    warnings = list(series.issues)
    age = ((today or date.today()) - series.closes.index[-1].date()).days
    if age > 4:
        warnings.append(f"Prices are stale: latest close is {series.as_of} ({age} days old)")
    for day, move in ta.notable_moves(series.closes.tail(ta.TRADING_DAYS), threshold=25, limit=3):
        near = [
            f"8-K item {e['code']} ({e['title']}) filed {e['filed']}"
            for e in events or []
            if abs((date.fromisoformat(e["filed"]) - date.fromisoformat(day)).days) <= 1
        ]
        context = f"; same time as {', '.join(near)}" if near else "; no 8-K event filed within a day"
        warnings.append(
            f"Unusually large one-day move on {day} ({move:+.1f}%){context if events is not None else ''}. "
            "The provider's figure is used unchanged; confirm it independently."
        )
    if not series.adjusted:
        warnings.append(f"{series.provider} prices are not adjusted for splits or dividends")
        if (series.closes.pct_change().abs() > 0.4).any():
            warnings.append("A daily move above 40% suggests a split; returns may be distorted")
    return warnings


def chart_series(series: PriceSeries, points: int = 260) -> dict[str, list]:
    closes = series.closes
    frame = {
        "close": closes,
        "sma_50": ta.sma(closes, 50),
        "sma_200": ta.sma(closes, 200),
        "rsi": ta.rsi(closes),
        **ta.macd(closes),
    }
    out = {"date": [d.date().isoformat() for d in closes.index[-points:]]}
    for name, values in frame.items():
        out[name] = [None if v != v else round(float(v), 4) for v in values.iloc[-points:]]
    return out
