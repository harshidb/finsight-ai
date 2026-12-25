"""Price anomalies, period mismatches, events, segments and symbol search."""

from datetime import date

import pandas as pd

from backend.agents.risk import event_risks
from backend.data_providers.prices import PriceSeries, _series
from backend.data_providers.sec import SecClient
from backend.schemas.common import Metric
from backend.tools import compare
from backend.tools.market import quality_warnings
from backend.tools.segments import segment_revenue
from tests import fixtures


def series(values, ticker="AAA", end="2026-12-24", adjusted=True, index=None):
    index = pd.bdate_range(end=end, periods=len(values)) if index is None else index
    return _series(ticker, "Test", pd.Series(values, index=index, dtype=float), "USD", adjusted, "u", "e")


def test_large_move_is_kept_unchanged_and_explained():
    closes = [145.75, 125.33, 164.79, 155.13]
    days = pd.to_datetime(["2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24"])
    data = series(closes, index=days)
    events = [{"code": "5.02", "title": "Director or officer change", "filed": "2026-11-23"}]
    [warning] = [w for w in quality_warnings(data, date(2026, 11, 25), events) if "one-day" in w]
    assert "+31.5%" in warning and "item 5.02" in warning
    assert list(data.closes) == closes  # not smoothed, clipped or dropped
    [bare] = [w for w in quality_warnings(data, date(2026, 11, 25), []) if "one-day" in w]
    assert "no 8-K event" in bare


def test_bad_records_are_reported_not_silently_fixed():
    days = pd.to_datetime(["2026-01-05", "2026-01-05", "2026-01-06", "2026-01-20"])
    data = series([10, 11, float("nan"), 12], index=days)
    text = " ".join(data.issues)
    assert "1 duplicated" in text and "empty or non-positive close(s): 2026-01-06" in text
    assert "Missing trading sessions" in text and list(data.closes) == [11, 12]
    split = pd.Series([0, 4.0], index=pd.to_datetime(["2026-01-05", "2026-01-06"]))
    days = split.index
    with_split = _series("A", "Test", pd.Series([1.0, 1.0], index=days), "USD", True, "u", "e", split)
    assert "stock split(s) on 2026-01-06 (4:1)" in with_split.issues[0]


def test_market_comparison_uses_only_shared_dates():
    calm = series([100 + i % 2 for i in range(300)], "CALM")
    wild = series([100 + 8 * (i % 2) for i in range(100)], "WILD")
    by_key = {c.key: c for c in compare.market_comparisons(wild, calm)}
    vol = by_key["volatility"]
    assert "100 shared sessions" in vol.note and vol.value > vol.peer_value and vol.comparable
    assert "return_1Y" not in by_key  # not enough shared history, so not compared
    assert compare.market_comparisons(series([1.0] * 30), calm) == []
    raw = PriceSeries(**{**calm.__dict__, "adjusted": False})
    assert not compare.market_comparisons(wild, raw)[0].comparable


def margin(value, end):
    return Metric(
        key="net_margin",
        name="Net margin",
        value=value,
        unit="percent",
        period=f"FY (ended {end})",
        source_ids=[f"s{value}"],
    )


def test_fiscal_period_mismatch_is_not_compared():
    own = {"net_margin": margin(50, "2026-01-25")}
    [close] = compare.financial_comparisons(own, {"MSFT": [margin(40, "2026-06-30")]})
    [far] = compare.financial_comparisons(own, {"OLD": [margin(40, "2024-06-30")]})
    assert close.comparable and not far.comparable
    assert "not directly comparable" in compare.statement(far, "X").text
    assert "X is higher" in compare.statement(close, "X").text
    assert compare.financial_comparisons(own, {"N": [margin(None, "2026-01-25")]}) == []


def test_segments_must_reconcile_with_total_revenue():
    found = segment_revenue(fixtures.FILING_HTML, "2026-01-25", 2400e6)
    assert found == {"business segment": {"Hardware": 1800e6, "Software And Services": 600e6}}
    assert segment_revenue(fixtures.FILING_HTML, "2026-01-25", 5000e6) == {}  # parts do not add up
    assert segment_revenue("<html></html>", "2026-01-25", 1) == {}


def test_events_from_filing_index(settings, http):
    profile = SecClient(settings, http).profile(fixtures.CIK, "ACME")
    assert [e["code"] for e in profile["events"]] == ["5.02"]
    [risk] = event_risks([{**profile["events"][0], "source_id": "s"}])
    assert risk.severity == "Medium" and "not analysed" in risk.description
    assert event_risks([]) == []


def test_symbol_search(settings, http):
    assert SecClient(settings, http).search("robot")[0]["symbol"] == "ACME"
    assert SecClient(settings, http).search("zzz") == []
