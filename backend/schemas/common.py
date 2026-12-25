import hashlib
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["retrieved", "calculated", "ai_interpretation"]
Unit = Literal["currency", "percent", "ratio", "shares", "per_share", "number"]


def now() -> datetime:
    return datetime.now(UTC)


class Source(BaseModel):
    id: str
    provider: str
    endpoint: str
    source_url: str = ""
    retrieved_at: datetime = Field(default_factory=now)
    published_at: date | None = None
    ticker: str = ""
    data_period: str = ""
    data_type: str = ""

    @classmethod
    def make(cls, provider: str, endpoint: str, **fields) -> "Source":
        """Id is derived from content, so parallel agents citing the same thing agree on it."""
        seed = "|".join(
            [provider, endpoint]
            + [str(fields.get(k, "")) for k in ("source_url", "ticker", "data_period", "data_type")]
        )
        digest = hashlib.sha256(seed.encode()).hexdigest()[:10]
        return cls(id=f"src_{digest}", provider=provider, endpoint=endpoint, **fields)


class Metric(BaseModel):
    """A retrieved or calculated number. `value` is None when unavailable, with `reason`."""

    key: str
    name: str
    value: float | None
    unit: Unit
    period: str = ""
    formula: str = ""
    inputs: dict[str, float | None] = Field(default_factory=dict)
    source_ids: list[str] = Field(default_factory=list)
    reason: str = ""
    kind: Kind = "calculated"
    currency: str = "USD"


class Statement(BaseModel):
    text: str
    source_ids: list[str] = Field(default_factory=list)
    kind: Kind = "ai_interpretation"
    support: list[str] = Field(default_factory=list)  # the facts an interpretation relies on


def display(metric: Metric) -> str:
    v = metric.value
    if v is None:
        return "n/a"
    money = "$" if metric.currency == "USD" else f"{metric.currency} "
    if metric.unit == "percent":
        return f"{v:.1f}%"
    if metric.unit == "ratio":
        return f"{v:.2f}"
    if metric.unit == "per_share":
        return f"{money}{v:,.2f}"
    if metric.unit in ("currency", "shares"):
        prefix = money if metric.unit == "currency" else ""
        for scale, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
            if abs(v) >= scale:
                return f"{'-' if v < 0 else ''}{prefix}{abs(v) / scale:,.2f} {word}"
        return f"{'-' if v < 0 else ''}{prefix}{abs(v):,.2f}"
    return f"{v:,.2f}"
