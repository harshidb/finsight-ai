import pandas as pd
import streamlit as st

from backend.schemas.common import display
from frontend.components import report_view, theme
from frontend.utils import api_client

theme.header("Analysis History", "Saved reports on this machine")

try:
    rows = api_client.get("/api/v1/analyses", limit=200)
    if not rows:
        st.info("No analyses yet.")
    else:
        table = pd.DataFrame(
            [
                {
                    "Ticker": r["ticker"],
                    "Company": r["company_name"],
                    "Status": r["status"].replace("_", " "),
                    "Depth": r["request"]["depth"],
                    "Created (UTC)": r["created_at"][:16].replace("T", " "),
                }
                for r in rows
            ]
        )
        picked = st.dataframe(
            table, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row"
        )
        selected = [rows[i] for i in picked.selection.rows]
        st.caption("Select one row to open or delete it, or two to compare.")
        if len(selected) == 1:
            row = selected[0]
            left, right = st.columns(2)
            if row["status"].startswith("completed") and left.button("Open report", type="primary"):
                st.session_state["analysis_id"] = row["id"]
                st.switch_page("views/report.py")
            with right.popover("Delete"):
                st.write(f"Delete the {row['ticker']} analysis permanently?")
                if st.button("Yes, delete"):
                    api_client.request("DELETE", f"/api/v1/analyses/{row['id']}")
                    st.rerun()
        elif len(selected) == 2:
            reports = [x for r in selected if (x := report_view.load(r["id"]))]
            if len(reports) != 2:
                st.warning("Both analyses need a completed report.")
            else:
                columns: dict[str, dict[str, str]] = {}
                for row, report in zip(selected, reports, strict=True):
                    head = f"{report.ticker} {row['created_at'][:16].replace('T', ' ')}"
                    fin = report.financial.annual
                    latest = [m for m in fin if m.period == fin[-1].period] if fin else []
                    shown = latest + report.financial.valuation + report.market.metrics
                    columns[head] = {m.name: display(m) for m in shown}
                st.dataframe(pd.DataFrame(columns).fillna("n/a"), width="stretch")
except api_client.ApiError as exc:
    st.error(str(exc))
