import streamlit as st

from backend.core.security import escape_markdown as esc
from backend.schemas.common import Metric, display
from frontend.components import theme
from frontend.utils import api_client

EXAMPLES = ["NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "GOOGL"]

theme.header("FinSight AI", "Multi-agent financial research terminal")


def analyze(ticker: str) -> None:
    st.session_state["ticker"] = ticker
    st.switch_page("views/company.py")


with st.form("search", border=False):
    left, right = st.columns([5, 1], vertical_alignment="bottom")
    ticker = left.text_input("Ticker", placeholder="Enter a ticker, e.g. NVDA")
    if right.form_submit_button("Analyze", type="primary", width="stretch") and ticker.strip():
        analyze(ticker.strip().upper())
for column, symbol in zip(st.columns(len(EXAMPLES)), EXAMPLES, strict=True):
    if column.button(symbol, width="stretch"):
        analyze(symbol)

try:
    health = api_client.get("/health")
    if not health["llm"]["available"]:
        st.warning(
            f"Local or hosted model unavailable: {health['llm']['detail']}. Reports will be rule-based."
        )
    missing = [k for k, v in health["configured"].items() if not v and k != "yfinance"]
    if missing:
        st.caption(f"Not configured: {', '.join(missing)}. Related sections will be marked unavailable.")

    st.subheader("Market overview")
    with st.spinner("Loading market data"):
        overview = api_client.market_overview()
    if overview["indices"]:
        for column, index in zip(st.columns(len(overview["indices"])), overview["indices"], strict=True):
            change = f"{index['change_pct']:+.2f}%" if index["change_pct"] is not None else None
            column.metric(index["name"], f"{index['close']:,.2f}", change)
            column.caption(f"Close of {index['as_of']} · {index['provider']}")
    if overview["macro"]:
        for column, raw in zip(st.columns(len(overview["macro"])), overview["macro"], strict=True):
            metric = Metric.model_validate(raw)
            column.metric(metric.name, display(metric), help=f"FRED observation {metric.period}")
    if not overview["indices"] and not overview["macro"]:
        st.info("Market data unavailable. " + " ".join(overview["problems"]))

    st.subheader("Recent analyses")
    rows = api_client.get("/api/v1/analyses", limit=8)
    if not rows:
        st.caption("None yet.")
    for row in rows:
        left, middle, right = st.columns([4, 3, 1])
        left.markdown(f"**{row['ticker']}** {esc(row['company_name'])}")
        middle.caption(f"{row['created_at'][:16].replace('T', ' ')} UTC · {row['status'].replace('_', ' ')}")
        if row["status"].startswith("completed") and right.button("Open", key=row["id"]):
            st.session_state["analysis_id"] = row["id"]
            st.switch_page("views/report.py")
except api_client.ApiError as exc:
    st.error(str(exc))
