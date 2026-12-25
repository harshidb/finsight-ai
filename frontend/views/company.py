import streamlit as st

from frontend.components import theme
from frontend.utils import api_client

NAMES = {
    "supervisor": "Supervisor",
    "research": "Research Agent",
    "financial": "Financial Analyst",
    "market": "Market Intelligence",
    "risk": "Risk Analyst",
    "strategist": "Portfolio Strategist",
    "critic": "Critic",
}
ICONS = {
    "pending": ":gray[○ Pending]",
    "running": ":blue[◐ Running]",
    "completed": ":green[● Completed]",
    "degraded": ":orange[▲ Completed with gaps]",
    "failed": ":red[✕ Failed]",
    "skipped": ":gray[– Skipped]",
}

theme.header("Company Analysis", "Run the agent workflow for one company")

with st.expander("Find a ticker by company name"):
    with st.form("search", border=False):
        query = st.text_input("Company name or symbol", max_chars=60)
        searched = st.form_submit_button("Search")
    if searched and query.strip():
        try:
            st.session_state["matches"] = api_client.get("/api/v1/search", q=query.strip())
        except api_client.ApiError as exc:
            st.session_state.pop("matches", None)
            st.error(str(exc))
    if found := st.session_state.get("matches"):
        st.caption(f"From {found['provider']}. Only US SEC filers can be fully analysed.")
        if not found["results"]:
            st.info("No matches.")
        for match in found["results"]:
            label = f"{match['symbol']} · {match['description']}"
            if st.button(label.replace("$", ""), key=f"match-{match['symbol']}"):
                st.session_state["ticker"] = match["symbol"]
                st.session_state.pop("matches")
                st.rerun()

with st.form("analyze"):
    left, right = st.columns(2)
    ticker = left.text_input("Ticker", value=st.session_state.get("ticker", ""))
    compare = right.text_input("Compare with (up to 3, comma separated)", placeholder="MSFT, AMD")
    depth = left.segmented_control("Depth", ["quick", "standard", "deep"], default="standard")
    question = right.text_input("Question (optional)", max_chars=1000)
    left.caption("quick: one model call, no filing text · deep: more filings and a model review")
    submitted = st.form_submit_button("Start analysis", type="primary")

if submitted:
    body = {
        "ticker": ticker,
        "depth": depth or "standard",
        "question": question,
        "compare_tickers": [t for t in compare.split(",") if t.strip()],
    }
    try:
        st.session_state["job"] = api_client.request("POST", "/api/v1/analyze", json=body)["analysis_id"]
    except api_client.ApiError as exc:
        st.error(str(exc))


@st.fragment(run_every=2)
def progress(job: str) -> None:
    try:
        row = api_client.get(f"/api/v1/analyses/{job}")
    except api_client.ApiError as exc:
        st.error(str(exc))
        return
    done = sum(a["status"] not in ("pending", "running") for a in row["agents"])
    st.progress(done / len(row["agents"]), f"{row['ticker']}: {row['status'].replace('_', ' ')}")
    order = list(NAMES)
    for agent in sorted(row["agents"], key=lambda a: order.index(a["agent"])):
        left, right = st.columns([1, 3])
        left.markdown(f"**{NAMES[agent['agent']]}**")
        right.markdown(ICONS[agent["status"]])
        if agent["detail"]:
            right.caption(agent["detail"].replace("$", "\\$"))
    if row["status"] == "failed":
        st.error(row["error"])
    elif row["status"].startswith("completed"):
        st.session_state["analysis_id"] = job
        left, right = st.columns(2)
        if left.button("Open research report", type="primary", width="stretch"):
            st.switch_page("views/report.py")
        if right.button("Open financial dashboard", width="stretch"):
            st.switch_page("views/financials.py")


if job := st.session_state.get("job"):
    progress(job)
