"""Peer comparisons computed from underlying data, on the same dates and with the same method."""

import re
from datetime import date

from backend.data_providers.prices import PriceSeries
from backend.schemas.agents import Comparison
from backend.schemas.common import Metric, Statement, display
from backend.tools.market import price_metrics

# metric -> topic a claim would use for it
FINANCIAL = {
    "revenue_growth": "growth",
    "revenue": "revenue",
    "gross_margin": "profitability",
    "operating_margin": "profitability",
    "net_margin": "profitability",
    "free_cash_flow": "cash_flow",
    "current_ratio": "liquidity",
    "debt_to_equity": "leverage",
}
MARKET = {"volatility": "volatility", "return_3M": "price", "return_1Y": "price"}
MAX_PERIOD_GAP_DAYS = 190
MIN_COMMON_SESSIONS = 60


def _period_end(period: str) -> date | None:
    match = re.search(r"ended (\d{4}-\d{2}-\d{2})", period)
    return date.fromisoformat(match.group(1)) if match else None


def _comparison(
    mine: Metric, theirs: Metric, peer: str, topic: str, note: str, comparable: bool
) -> Comparison | None:
    if mine.value is None or theirs.value is None:
        return None
    if mine.unit == "currency" and mine.currency != theirs.currency:
        comparable, note = False, "different currencies"
    return Comparison(
        key=mine.key,
        name=mine.name,
        topic=topic,
        peer=peer,
        value=mine.value,
        peer_value=theirs.value,
        shown=display(mine),
        peer_shown=display(theirs),
        note=note,
        comparable=comparable,
        source_ids=list(dict.fromkeys(mine.source_ids + theirs.source_ids)),
    )


def financial_comparisons(own: dict[str, Metric], peers: dict[str, list[Metric]]) -> list[Comparison]:
    """Latest fiscal year of each company; flagged not comparable if their ends are far apart."""
    out = []
    for peer, metrics in peers.items():
        for theirs in metrics:
            mine = own.get(theirs.key)
            if mine is None or theirs.key not in FINANCIAL:
                continue
            a, b = _period_end(mine.period), _period_end(theirs.period)
            comparable = bool(a and b and abs((a - b).days) <= MAX_PERIOD_GAP_DAYS)
            note = f"fiscal years ended {a} and {b}"
            if item := _comparison(mine, theirs, peer, FINANCIAL[theirs.key], note, comparable):
                out.append(item)
    return out


def market_comparisons(own: PriceSeries, peer: PriceSeries) -> list[Comparison]:
    """Recalculate both companies over only the dates both have."""
    common = own.closes.index.intersection(peer.closes.index)
    if len(common) < MIN_COMMON_SESSIONS:
        return []
    mine = price_metrics(PriceSeries(**{**own.__dict__, "closes": own.closes.loc[common]}))
    theirs = price_metrics(PriceSeries(**{**peer.__dict__, "closes": peer.closes.loc[common]}))
    note = f"both over {len(common)} shared sessions, {common[0].date()} to {common[-1].date()}"
    comparable = own.adjusted == peer.adjusted
    if not comparable:
        note += "; one series is adjusted and the other is not"
    out = []
    for a, b in zip(mine, theirs, strict=True):
        if a.key in MARKET:
            if item := _comparison(a, b, peer.ticker, MARKET[a.key], note, comparable):
                out.append(item)
    return out


def statement(item: Comparison, ticker: str) -> Statement:
    if not item.comparable:
        verdict = "not directly comparable"
    elif item.shown == item.peer_shown:
        verdict = "the two are equal at this precision"
    else:
        verdict = f"{ticker} is {'higher' if item.value > item.peer_value else 'lower'}"
    return Statement(
        text=f"{item.name}: {ticker} {item.shown} vs {item.peer} {item.peer_shown}; {verdict} ({item.note}).",
        source_ids=item.source_ids,
        kind="calculated",
    )
