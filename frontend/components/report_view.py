import pandas as pd
import streamlit as st

from backend.core.security import escape_markdown as esc
from backend.schemas.common import Metric, Statement, display
from backend.schemas.report import Report
from frontend.utils import api_client

BADGE = {"retrieved": "Reported", "calculated": "Calculated", "ai_interpretation": "Model interpretation"}
COLOR = {"retrieved": "gray", "calculated": "blue", "ai_interpretation": "violet"}


def statements(items: list[Statement], refs: dict[str, int]) -> None:
    for s in items:
        cites = " ".join(f"\\[{refs[i]}\\]" for i in s.source_ids if i in refs)
        st.markdown(f"- {esc(s.text)} {cites} :{COLOR[s.kind]}-badge[{BADGE[s.kind]}]")
        for fact in s.support:
            st.caption(f"↳ based on: {esc(fact)}")


def metric_table(metrics: list[Metric]) -> None:
    if not metrics:
        st.caption("Not available.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Metric": m.name,
                    "Period": m.period,
                    "Value": display(m),
                    "Formula": m.formula or "as reported",
                    "Note": m.reason,
                }
                for m in metrics
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def load(analysis_id: str) -> Report | None:
    row = api_client.get(f"/api/v1/analyses/{analysis_id}")
    return Report.model_validate(row["report"]) if row["report"] else None


def pick_analysis() -> str | None:
    """Select box over analyses that have a report; remembers the choice across pages."""
    rows = [r for r in api_client.get("/api/v1/analyses") if r["status"].startswith("completed")]
    if not rows:
        st.info("No completed analyses yet. Run one on the Company Analysis page.")
        return None
    ids = [r["id"] for r in rows]
    labels = {
        r["id"]: f"{r['ticker']} · {r['created_at'][:16].replace('T', ' ')} UTC · {r['request']['depth']}"
        for r in rows
    }
    current = st.session_state.get("analysis_id")
    chosen = st.selectbox(
        "Analysis", ids, index=ids.index(current) if current in ids else 0, format_func=lambda i: labels[i]
    )
    st.session_state["analysis_id"] = chosen
    return chosen
