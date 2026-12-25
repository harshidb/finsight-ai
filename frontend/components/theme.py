import html

import streamlit as st

CSS = """
<style>
.block-container {padding-top: 2.5rem; max-width: 1300px;}
h1, h2, h3 {letter-spacing: -0.01em;}
[data-testid="stMetric"] {background:#222224; border:1px solid #333; border-radius:6px; padding:12px 16px;}
[data-testid="stMetricValue"] {font-size:1.55rem;}
[data-testid="stMetricValue"], .mono {font-family: ui-monospace, SFMono-Regular, Menlo, monospace;}
.brand {border-bottom:1px solid #333; padding-bottom:10px; margin-bottom:18px;}
.brand b {font-size:1.6rem; letter-spacing:.04em;}
.brand span {color:#9c9c9c; margin-left:12px; font-size:.9rem;}
</style>
"""


def apply() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def header(title: str, subtitle: str = "") -> None:
    st.markdown(
        f'<div class="brand"><b>{html.escape(title)}</b><span>{html.escape(subtitle)}</span></div>',
        unsafe_allow_html=True,
    )
