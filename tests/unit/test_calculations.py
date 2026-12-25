from datetime import date

import pandas as pd
import pytest

from backend.calculations import technical as ta
from backend.calculations.financial_metrics import (
    Amount,
    current_ratio,
    debt_to_equity,
    free_cash_flow,
    gross_profit,
    growth,
    margin,
    price_multiple,
    return_on,
    to_base_units,
)


def fy(value, year, unit="USD"):
    return Amount(value, unit, date(year, 12, 31), date(year, 1, 1))


def test_basic_ratios():
    assert growth(fy(120, 2025), fy(100, 2024)).value == pytest.approx(20)
    assert margin(fy(25, 2025), fy(100, 2025)).value == 25
    assert gross_profit(fy(100, 2025), fy(60, 2025)).value == 40
    assert free_cash_flow(fy(50, 2025), fy(20, 2025)).value == 30
    assert current_ratio(Amount(30), Amount(20)).value == 1.5
    assert debt_to_equity(Amount(10), Amount(40)).value == 0.25
    assert return_on(fy(10, 2025), Amount(200, end=date(2025, 12, 31))).value == 5


@pytest.mark.parametrize(
    "result",
    [
        growth(None, fy(1, 2024)),
        margin(None, fy(1, 2025)),
        free_cash_flow(fy(1, 2025), None),
        current_ratio(None, None),
        debt_to_equity(Amount(1), None),
        return_on(None, Amount(1)),
        price_multiple(None, "USD", fy(1, 2025)),
    ],
)
def test_missing_data_gives_none_with_reason(result):
    assert result.value is None and result.reason


def test_zero_and_negative_denominators():
    assert margin(fy(1, 2025), fy(0, 2025)).value is None
    assert current_ratio(Amount(1), Amount(0)).value is None
    assert debt_to_equity(Amount(1), Amount(-5)).value is None
    assert growth(fy(5, 2025), fy(-5, 2024)).value is None
    assert price_multiple(1000, "USD", fy(-10, 2025)).value is None
    assert margin(fy(-20, 2025), fy(100, 2025)).value == -20  # losses are real margins


def test_incorrect_fiscal_periods_are_refused():
    assert "one year apart" in growth(fy(2, 2025), fy(1, 2023)).reason
    quarter = Amount(30, "USD", date(2024, 12, 31), date(2024, 10, 1))
    assert "lengths" in growth(fy(100, 2025), quarter).reason
    assert "period end" in margin(fy(1, 2024), fy(10, 2025)).reason
    assert (
        "period end" in current_ratio(Amount(1, end=date(2025, 1, 1)), Amount(1, end=date(2024, 1, 1))).reason
    )
    assert return_on(quarter, Amount(10, end=quarter.end)).value is None
    assert price_multiple(1000, "USD", quarter).value is None


def test_currency_and_unit_conversion():
    assert "currencies" in margin(fy(1, 2025, "EUR"), fy(10, 2025)).reason
    assert growth(fy(2, 2025, "EUR"), fy(1, 2024)).value is None
    assert price_multiple(1000, "USD", fy(10, 2025, "JPY")).value is None
    assert to_base_units(2.5, "billion") == 2_500_000_000
    assert to_base_units(3, "Millions") == 3_000_000
    assert to_base_units(None, "million") is None
    with pytest.raises(ValueError):
        to_base_units(1, "lakh")


def series(values, end="2025-12-31"):
    return pd.Series(values, index=pd.bdate_range(end=end, periods=len(values)), dtype=float)


def test_returns_and_short_history():
    closes = series([100.0] * 300)
    closes.iloc[-1] = 110
    assert ta.period_return(closes, 1) == pytest.approx(10)
    assert ta.period_return(closes, 12) == pytest.approx(10)
    assert ta.period_return(series([1.0] * 40), 12) is None


def test_indicators():
    up = series(range(1, 101))
    assert ta.rsi(up).iloc[-1] == 100
    assert ta.rsi(series([5.0] * 30)).iloc[-1] == 50
    assert ta.sma(up, 10).iloc[-1] == 95.5
    assert ta.sma(series([1, 2]), 10).isna().all()
    m = ta.macd(up)
    assert m["macd"].iloc[-1] > 0 and pd.isna(m["macd"].iloc[0])
    assert ta.annualized_volatility(series([1.0] * 100)) == 0
    assert ta.annualized_volatility(series([1.0, 2.0])) is None
    assert ta.max_drawdown(series([10, 20, 5, 30])) == -75
    assert ta.notable_moves(series([100, 120, 121]))[0][1] == pytest.approx(20)


def test_rsi_matches_hand_calculation():
    # changes: +1, -1, +2 with window 3 -> avg gain 1, avg loss 1/3 -> RSI 75
    assert ta.rsi(series([10, 11, 10, 12]), 3).iloc[-1] == pytest.approx(75)
