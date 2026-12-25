"""Plotly charts. Series colours are a validated dark-mode categorical order; one y-axis each."""

import plotly.graph_objects as go
import streamlit as st

from backend.schemas.common import Metric, display

COLORS = ["#338ced", "#e76624", "#00a888"]
GRID = "#333333"


def _layout(fig: go.Figure, title: str, height: int, suffix: str = "") -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0, xref="paper", y=0.98, yanchor="top"),
        height=height,
        margin=dict(l=10, r=10, t=80, b=10),
        hovermode="x unified",
        paper_bgcolor="#191919",
        plot_bgcolor="#191919",
        font=dict(color="#efefef", size=12),
        legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, xanchor="left"),
        colorway=COLORS,
        barcornerradius=4,
        bargap=0.3,
        bargroupgap=0.08,
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, automargin=True)
    fig.update_yaxes(gridcolor=GRID, zerolinecolor="#666666", ticksuffix=suffix, automargin=True)
    return fig


def show(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", theme=None, config={"displayModeBar": False})


def period_bars(
    metrics: list[Metric], keys: dict[str, str], title: str, suffix: str = "", line: bool = False
) -> None:
    """One trace per metric key, x = fiscal period."""
    fig = go.Figure()
    currency = metrics[0].currency if metrics else "USD"
    for color, (key, name) in zip(COLORS, keys.items(), strict=False):
        rows = [m for m in metrics if m.key == key and m.value is not None]
        if not rows:
            continue
        common = dict(
            x=[m.period.split(" (")[0] for m in rows],
            y=[m.value for m in rows],
            name=name,
            customdata=[display(m) for m in rows],
            hovertemplate="%{customdata}",
        )
        if line:
            fig.add_scatter(
                mode="lines+markers", line=dict(width=2, color=color), marker=dict(size=8), **common
            )
        else:
            fig.add_bar(marker_color=color, **common)
    if not fig.data:
        st.info(f"{title}: no data available")
        return
    fig.update_layout(showlegend=len(keys) > 1)
    fig.update_xaxes(type="category")
    units = {m.unit for m in metrics if m.key in keys}
    label = f"{title} ({currency})" if units == {"currency"} else title
    show(_layout(fig, label, 320, suffix))


def lines(series: dict[str, list], keys: dict[str, str], title: str, height: int = 320) -> None:
    fig = go.Figure()
    for color, (key, name) in zip(COLORS, keys.items(), strict=False):
        if any(v is not None for v in series.get(key, [])):
            fig.add_scatter(
                x=series["date"], y=series[key], name=name, mode="lines", line=dict(width=2, color=color)
            )
    if not fig.data:
        st.info(f"{title}: not enough price history")
        return
    fig.update_layout(showlegend=len(keys) > 1)
    show(_layout(fig, title, height))
