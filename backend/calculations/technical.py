"""Price indicators on a date-indexed pandas Series of closes (oldest first)."""

import numpy as np
import pandas as pd

TRADING_DAYS = 252
WINDOWS = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12}


def period_return(closes: pd.Series, months: int) -> float | None:
    """Percent change from the last close on or before `months` ago; None if history is too short."""
    if len(closes) < 2:
        return None
    start = closes.index[-1] - pd.DateOffset(months=months)
    past = closes[closes.index <= start]
    if past.empty:
        # tolerate a window that begins on a weekend or holiday
        if (closes.index[0] - start).days > 4:
            return None
        base = closes.iloc[0]
    else:
        base = past.iloc[-1]
    return float((closes.iloc[-1] / base - 1) * 100) if base > 0 else None


def sma(closes: pd.Series, window: int) -> pd.Series:
    return closes.rolling(window, min_periods=window).mean()


def rsi(closes: pd.Series, window: int = 14) -> pd.Series:
    """Wilder's RSI, seeded with the simple average of the first `window` changes."""
    out = pd.Series(np.nan, index=closes.index)
    if len(closes) <= window:
        return out
    delta = closes.diff().to_numpy()[1:]
    gains, losses = np.clip(delta, 0, None), np.clip(-delta, 0, None)
    gain, loss = gains[:window].mean(), losses[:window].mean()
    for i in range(window - 1, len(delta)):
        if i >= window:
            gain = (gain * (window - 1) + gains[i]) / window
            loss = (loss * (window - 1) + losses[i]) / window
        if loss == 0:
            out.iloc[i + 1] = 50.0 if gain == 0 else 100.0
        else:
            out.iloc[i + 1] = 100 - 100 / (1 + gain / loss)
    return out


def macd(closes: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = closes.ewm(span=fast, adjust=False).mean() - closes.ewm(span=slow, adjust=False).mean()
    line.iloc[: slow - 1] = np.nan
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "histogram": line - sig})


def annualized_volatility(closes: pd.Series, window: int = TRADING_DAYS) -> float | None:
    returns = closes.pct_change().dropna().tail(window)
    if len(returns) < 20:
        return None
    return float(returns.std(ddof=1) * np.sqrt(TRADING_DAYS) * 100)


def max_drawdown(closes: pd.Series) -> float | None:
    if len(closes) < 2:
        return None
    return float((closes / closes.cummax() - 1).min() * 100)


def notable_moves(closes: pd.Series, threshold: float = 7.0, limit: int = 5) -> list[tuple[str, float]]:
    moves = closes.pct_change().dropna() * 100
    big = moves[moves.abs() >= threshold]
    big = big.reindex(big.abs().sort_values(ascending=False).index).head(limit)
    return [(pd.Timestamp(str(d)).date().isoformat(), float(v)) for d, v in big.items()]
