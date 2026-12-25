from backend.agents.base import Context, Evidence, interpret, metric_fact
from backend.agents.verification import Fact
from backend.calculations.technical import notable_moves
from backend.core.errors import FinSightError
from backend.schemas.agents import MarketFindings
from backend.schemas.common import Statement, display
from backend.tools import compare
from backend.tools.market import chart_series, price_metrics, quality_warnings

TASK = (
    "Explain what the price history says about how the market has treated {ticker}: the direction "
    "and durability of the trend, how turbulent it has been and why that matters to a reader of the "
    "financials. Historical only: say nothing about where the price is going."
)


def observations(findings: MarketFindings) -> list[Statement]:
    by_key = {m.key: m for m in findings.metrics if m.value is not None}
    values = {k: float(m.value) for k, m in by_key.items() if m.value is not None}
    out: list[Statement] = []

    def say(text, *keys):
        ids = list(dict.fromkeys(i for k in keys for i in by_key[k].source_ids))
        out.append(Statement(text=text, source_ids=ids, kind="calculated"))

    for window in (50, 200):
        key = f"sma_{window}"
        if key in by_key:
            side = "above" if values["last_close"] > values[key] else "below"
            say(
                f"The last close of {display(by_key['last_close'])} is {side} its {window}-day moving "
                f"average of {display(by_key[key])}.",
                "last_close",
                key,
            )
    if "rsi_14" in by_key:
        rsi = values["rsi_14"]
        zone = "overbought" if rsi > 70 else "oversold" if rsi < 30 else "neutral"
        say(f"RSI (14) is {rsi:.2f}, in the {zone} range.", "rsi_14")
    if "macd" in by_key and "macd_signal" in by_key:
        side = "above" if values["macd"] > values["macd_signal"] else "below"
        say(f"MACD is {side} its signal line.", "macd", "macd_signal")
    for label in ("3M", "1Y"):
        key = f"return_{label}"
        if key in by_key:
            say(f"The {label} price return is {display(by_key[key])}.", key)
    if "volatility" in by_key:
        say(f"Annualised volatility is {display(by_key['volatility'])}.", "volatility")
    return out


def run(ctx: Context, state: dict) -> dict:
    ticker = state["ticker"]
    series = ctx.prices.history(ticker)
    sources = {series.source.id: series.source}
    events = (state.get("company_data") or {}).get("events")
    findings = MarketFindings(
        provider=series.provider,
        currency=series.currency,
        as_of=series.as_of,
        data_type=series.data_type,
        adjusted=series.adjusted,
        metrics=price_metrics(series),
        series=chart_series(series),
        limitations=quality_warnings(series, events=events),
    )
    findings.notable_moves = notable_moves(series.closes.tail(252))
    for peer in state["request"].compare_tickers:
        try:
            other = ctx.prices.history(peer)
        except FinSightError as exc:
            findings.limitations.append(f"Price comparison with {peer} unavailable: {exc}")
            continue
        sources[other.source.id] = other.source
        findings.comparisons[peer] = [
            m for m in price_metrics(other) if m.key.startswith("return_") or m.key == "volatility"
        ]
        computed = compare.market_comparisons(series, other)
        if not computed:
            findings.limitations.append(f"Too few shared trading days to compare with {peer}")
        findings.peer_comparisons += computed
    short = [m.name for m in findings.metrics if m.value is None]
    if short:
        findings.limitations.append(f"Not enough price history for: {', '.join(short)}")
    findings.observations = observations(findings)

    evidence = Evidence()
    for metric in findings.metrics:
        if metric.value is not None and not metric.key.startswith("macd"):
            evidence.add(metric_fact(metric, ticker))
    for seen in findings.observations:
        if seen.text.startswith(("The last close", "MACD")):
            evidence.add(Fact(seen.text, tuple(seen.source_ids), frozenset({"momentum", "price"})))
    for item in findings.peer_comparisons:
        line = compare.statement(item, ticker)
        evidence.add(Fact(line.text, tuple(line.source_ids), frozenset({item.topic})))
    if state["request"].depth != "quick":
        findings.interpretation, notes = interpret(
            ctx, "market analyst", TASK.format(ticker=ticker), evidence, findings.peer_comparisons, 3
        )
        findings.limitations += notes
    return {"market_findings": findings, "sources": sources}
