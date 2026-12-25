import pandas as pd
import streamlit as st

from backend.schemas.common import display
from frontend.components import charts, report_view, theme
from frontend.utils import api_client

theme.header("Financial Dashboard", "Figures from SEC XBRL filings and price history")

try:
    analysis_id = report_view.pick_analysis()
    report = report_view.load(analysis_id) if analysis_id else None
except api_client.ApiError as exc:
    st.error(str(exc))
    report = None

if report:
    fin, market = report.financial, report.market
    statements_tab, price_tab, compare_tab = st.tabs(
        ["Financial statements", "Price and technicals", "Comparison"]
    )
    with statements_tab:
        if not fin.annual:
            st.warning("Financial statements were not available for this analysis.")
        else:
            latest = fin.annual[-1].period
            shown = {m.key: m for m in fin.annual if m.period == latest}
            st.caption(f"Latest fiscal year: {latest}")
            for column, key in zip(
                st.columns(4), ["revenue", "net_income", "operating_margin", "free_cash_flow"], strict=True
            ):
                if metric := shown.get(key):
                    column.metric(
                        metric.name, display(metric).replace(" billion", "B").replace(" million", "M")
                    )
            left, right = st.columns(2)
            with left:
                charts.period_bars(fin.annual, {"revenue": "Revenue"}, "Revenue")
                charts.period_bars(
                    fin.annual,
                    {"gross_margin": "Gross", "operating_margin": "Operating", "net_margin": "Net"},
                    "Profit margins",
                    "%",
                    line=True,
                )
                charts.period_bars(
                    fin.annual,
                    {"total_assets": "Total assets", "equity": "Equity", "cash": "Cash"},
                    "Balance sheet",
                )
            with right:
                charts.period_bars(fin.annual, {"net_income": "Net income"}, "Earnings")
                charts.period_bars(
                    fin.annual,
                    {"operating_cash_flow": "Operating cash flow", "free_cash_flow": "Free cash flow"},
                    "Cash flow",
                )
                charts.period_bars(
                    fin.annual,
                    {"current_ratio": "Current ratio", "debt_to_equity": "Debt to equity"},
                    "Liquidity and leverage",
                    line=True,
                )
            if fin.quarterly:
                charts.period_bars(fin.quarterly, {"revenue": "Revenue"}, "Quarterly revenue (from 10-Q)")
            with st.expander("All figures (table view)"):
                report_view.metric_table(fin.annual + fin.valuation)
    with price_tab:
        if not market.series:
            st.warning("Price history was not available for this analysis.")
        else:
            st.caption(f"{market.provider} · {market.data_type} · as of {market.as_of} · {market.currency}")
            for warning in market.limitations:
                st.caption(f"⚠ {warning}")
            charts.lines(
                market.series,
                {"close": "Close", "sma_50": "50-day average", "sma_200": "200-day average"},
                "Share price",
                420,
            )
            left, right = st.columns(2)
            with left:
                charts.lines(market.series, {"rsi": "RSI"}, "RSI (14)", 260)
            with right:
                charts.lines(market.series, {"macd": "MACD", "signal": "Signal"}, "MACD", 260)
            with st.expander("All indicators (table view)"):
                report_view.metric_table(market.metrics)
    with compare_tab:
        rows: dict[str, dict[str, str]] = {}
        own = {m.key: m for m in fin.annual if fin.annual and m.period == fin.annual[-1].period}
        for peer, metrics in fin.peers.items():
            for m in metrics:
                rows.setdefault(m.name, {report.ticker: display(own[m.key]) if m.key in own else "n/a"})
                rows[m.name][peer] = f"{display(m)} ({m.period.split(' (')[0]})"
        for peer, metrics in market.comparisons.items():
            mine = {m.key: m for m in market.metrics}
            for m in metrics:
                rows.setdefault(m.name, {report.ticker: display(mine[m.key]) if m.key in mine else "n/a"})
                rows[m.name][peer] = display(m)
        if rows:
            st.dataframe(pd.DataFrame(rows).T, width="stretch")
            st.caption("Each company is shown for its own latest fiscal year.")
        else:
            st.info("This analysis had no comparison tickers.")
