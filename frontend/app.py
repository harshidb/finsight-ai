"""Streamlit entry point: streamlit run frontend/app.py"""

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frontend.components import theme  # noqa: E402

st.set_page_config(page_title="FinSight AI", page_icon=":material/monitoring:", layout="wide")
theme.apply()
st.navigation(
    [
        st.Page("views/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
        st.Page("views/company.py", title="Company Analysis", icon=":material/search:"),
        st.Page("views/financials.py", title="Financial Dashboard", icon=":material/bar_chart:"),
        st.Page("views/report.py", title="Research Report", icon=":material/article:"),
        st.Page("views/history.py", title="History", icon=":material/history:"),
    ]
).run()
st.sidebar.caption("Educational research only. Not investment advice.")
