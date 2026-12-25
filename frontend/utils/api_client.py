"""The UI's only route to data. API keys live in the backend process, never here."""

import os
from typing import Any

import httpx
import streamlit as st

BASE = os.environ.get("API_URL", "http://127.0.0.1:8000")


class ApiError(Exception):
    pass


def request(method: str, path: str, **kwargs) -> Any:
    try:
        response = httpx.request(method, f"{BASE}{path}", timeout=90, **kwargs)
    except httpx.HTTPError:
        raise ApiError(f"Cannot reach the API at {BASE}. Start it with `make api`.") from None
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:200]
        if isinstance(detail, list):
            detail = "; ".join(d.get("msg", "") for d in detail)
        raise ApiError(str(detail))
    if response.status_code == 204:
        return None
    return response.json() if "json" in response.headers.get("content-type", "") else response.content


def get(path: str, **params) -> Any:
    return request("GET", path, params={k: v for k, v in params.items() if v is not None})


@st.cache_data(ttl=600, show_spinner=False)
def market_overview() -> dict:
    return get("/api/v1/market/overview")


@st.cache_data(show_spinner=False)
def export(analysis_id: str, fmt: str) -> bytes:
    return request("GET", f"/api/v1/analyses/{analysis_id}/report", params={"format": fmt})
