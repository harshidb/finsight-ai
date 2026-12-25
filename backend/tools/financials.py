"""XBRL statements -> metrics, with one Source per filing used."""

from datetime import date

from backend.calculations import financial_metrics as fm
from backend.data_providers.sec import FACTS_URL
from backend.schemas.common import Metric, Source, Unit

RAW = {
    "revenue": "Revenue",
    "gross_profit": "Gross profit",
    "operating_income": "Operating income",
    "net_income": "Net income",
    "eps_diluted": "Diluted EPS",
    "operating_cash_flow": "Operating cash flow",
    "capex": "Capital expenditure",
    "current_assets": "Current assets",
    "current_liabilities": "Current liabilities",
    "total_assets": "Total assets",
    "equity": "Shareholders' equity",
    "cash": "Cash and cash equivalents",
}


class Statements:
    def __init__(self, ticker: str, cik: str, parsed: dict):
        self.ticker, self.cik, self.parsed = ticker, cik, parsed
        self.currency = parsed["currency"]
        self.sources: dict[str, Source] = {}

    def source_for(self, fact: dict) -> str:
        folder = fact["accn"].replace("-", "")
        source = Source.make(
            "SEC EDGAR",
            "companyfacts",
            ticker=self.ticker,
            source_url=f"https://www.sec.gov/Archives/edgar/data/{int(self.cik)}/{folder}/",
            published_at=date.fromisoformat(fact["filed"]) if fact.get("filed") else None,
            data_type=f"XBRL facts from {fact['form']} (via {FACTS_URL.format(cik=self.cik)})",
            data_period=f"filing {fact['accn']}",
        )
        self.sources[source.id] = source
        return source.id

    def fact(self, concept: str, end: str, bucket: str = "annual") -> dict | None:
        return self.parsed[bucket].get(concept, {}).get(end)

    def amount(self, concept: str, end: str, bucket: str = "annual") -> fm.Amount | None:
        fact = self.fact(concept, end, bucket)
        if fact is None:
            return None
        return fm.Amount(
            fact["value"],
            fact["unit"],
            date.fromisoformat(end),
            date.fromisoformat(fact["start"]) if fact.get("start") else None,
        )

    def ends(self, bucket: str = "annual", limit: int = 5) -> list[str]:
        data = self.parsed[bucket]
        found = set(data.get("revenue", {})) | set(data.get("net_income", {}))
        return sorted(found)[-limit:]

    def label(self, end: str, bucket: str = "annual") -> str:
        for concept in ("revenue", "net_income"):
            if fact := self.fact(concept, end, bucket):
                quarter = f" {fact['fp']}" if bucket == "quarterly" and fact["fp"] else ""
                return f"FY{fact['fy']}{quarter} (ended {end})"
        return f"period ended {end}"

    def gross(self, end: str, bucket: str = "annual") -> tuple[fm.Amount | None, list[str]]:
        if reported := self.amount("gross_profit", end, bucket):
            return reported, ["gross_profit"]
        derived = fm.gross_profit(
            self.amount("revenue", end, bucket), self.amount("cost_of_revenue", end, bucket)
        )
        return derived, ["revenue", "cost_of_revenue"]

    def total_debt(self, end: str) -> tuple[fm.Amount | None, list[str]]:
        """Interest-bearing debt without double counting current portions."""

        def get(c):
            return self.amount(c, end)

        def short_term(counted: list[str]) -> list[str]:
            """One short-term tag, unless it repeats an amount already counted (e.g. AMD)."""
            name = next((c for c in ("short_term_borrowings", "commercial_paper") if get(c)), None)
            current = get("lt_debt_current")
            if name is None or (
                "lt_debt_current" in counted and current and current.value == get(name).value
            ):
                return []
            return [name]

        if get("lt_debt_noncurrent"):
            used = ["lt_debt_noncurrent"]
            if get("debt_current"):  # already includes current maturities and short borrowings
                used.append("debt_current")
            else:
                used += ["lt_debt_current"] if get("lt_debt_current") else []
                used += short_term(used)
        elif get("lt_debt_total"):
            used = ["lt_debt_total"]
            repeat = get("lt_debt_current")  # the total already includes the current portion
            used += [c for c in short_term([]) if not (repeat and get(c).value == repeat.value)]
        else:
            return None, []
        total = sum(get(c).value for c in used)
        return fm.Amount(total, self.currency, date.fromisoformat(end)), used


def _metric(
    st: Statements,
    key: str,
    name: str,
    result: fm.Result,
    unit: Unit,
    end: str,
    formula: str,
    concepts: list[str],
    bucket: str = "annual",
    extra_ends: tuple[str, ...] = (),
) -> Metric:
    inputs, source_ids = {}, []
    for period in (end, *extra_ends):
        suffix = "" if period == end else "_prior"
        for concept in concepts:
            fact = st.fact(concept, period, bucket)
            inputs[concept + suffix] = fact["value"] if fact else None
            if fact:
                source_ids.append(st.source_for(fact))
    return Metric(
        key=key,
        name=name,
        value=result.value,
        reason=result.reason,
        unit=unit,
        period=st.label(end, bucket),
        formula=formula,
        inputs=inputs,
        source_ids=list(dict.fromkeys(source_ids)),
        currency=st.currency,
    )


def _prior_end(ends: list[str], end: str) -> str | None:
    target = date.fromisoformat(end)
    return next((e for e in ends if 350 <= (target - date.fromisoformat(e)).days <= 380), None)


def period_metrics(st: Statements, end: str, bucket: str = "annual") -> list[Metric]:
    all_ends = st.ends(bucket, limit=40)
    prior = _prior_end(all_ends, end)
    out: list[Metric] = []

    for concept, name in RAW.items():
        fact = st.fact(concept, end, bucket)
        if concept == "gross_profit" and not fact:
            derived, used = st.gross(end, bucket)
            if derived:
                out.append(
                    _metric(
                        st,
                        "gross_profit",
                        name,
                        fm.Result(derived.value),
                        "currency",
                        end,
                        "revenue - cost of revenue",
                        used,
                        bucket,
                    )
                )
            continue
        if fact:
            unit: Unit = "per_share" if concept == "eps_diluted" else "currency"
            sid = st.source_for(fact)
            note = ""
            if fact["restated"]:
                note = f"Restated: first reported as {fact['prior_value']:,}"
            out.append(
                Metric(
                    key=concept,
                    name=name,
                    value=fact["value"],
                    unit=unit,
                    period=st.label(end, bucket),
                    source_ids=[sid],
                    kind="retrieved",
                    currency=st.currency,
                    reason=note,
                )
            )

    def amt(concept, period=end):
        return st.amount(concept, period, bucket) if period else None

    def add(key, name, result, unit, formula, concepts, extra=()):
        out.append(_metric(st, key, name, result, unit, end, formula, concepts, bucket, extra))

    extra = (prior,) if prior else ()
    add(
        "revenue_growth",
        "Revenue growth (year over year)",
        fm.growth(amt("revenue"), amt("revenue", prior)),
        "percent",
        "(revenue - prior revenue) / prior revenue",
        ["revenue"],
        extra,
    )
    add(
        "earnings_growth",
        "Net income growth (year over year)",
        fm.growth(amt("net_income"), amt("net_income", prior)),
        "percent",
        "(net income - prior net income) / prior net income",
        ["net_income"],
        extra,
    )
    gross, gross_inputs = st.gross(end, bucket)
    add(
        "gross_margin",
        "Gross margin",
        fm.margin(gross, amt("revenue")),
        "percent",
        "gross profit / revenue",
        sorted({*gross_inputs, "revenue"}),
    )
    add(
        "operating_margin",
        "Operating margin",
        fm.margin(amt("operating_income"), amt("revenue")),
        "percent",
        "operating income / revenue",
        ["operating_income", "revenue"],
    )
    add(
        "net_margin",
        "Net margin",
        fm.margin(amt("net_income"), amt("revenue")),
        "percent",
        "net income / revenue",
        ["net_income", "revenue"],
    )

    if bucket == "annual":  # balance-sheet and cash-flow ratios; 10-Q cash flows are year-to-date
        add(
            "free_cash_flow",
            "Free cash flow",
            fm.free_cash_flow(amt("operating_cash_flow"), amt("capex")),
            "currency",
            "operating cash flow - capital expenditure",
            ["operating_cash_flow", "capex"],
        )
        add(
            "current_ratio",
            "Current ratio",
            fm.current_ratio(amt("current_assets"), amt("current_liabilities")),
            "ratio",
            "current assets / current liabilities",
            ["current_assets", "current_liabilities"],
        )
        debt, debt_inputs = st.total_debt(end)
        add(
            "debt_to_equity",
            "Debt to equity",
            fm.debt_to_equity(debt, amt("equity")),
            "ratio",
            "total debt / shareholders' equity",
            [*debt_inputs, "equity"],
        )
        add(
            "return_on_assets",
            "Return on assets",
            fm.return_on(amt("net_income"), amt("total_assets")),
            "percent",
            "net income / period-end total assets",
            ["net_income", "total_assets"],
        )
        add(
            "return_on_equity",
            "Return on equity",
            fm.return_on(amt("net_income"), amt("equity")),
            "percent",
            "net income / period-end shareholders' equity",
            ["net_income", "equity"],
        )
    return out


def analyze_statements(st: Statements) -> dict:
    """{"annual": [metric...], "quarterly": [...]} ordered oldest to newest."""
    annual = [m for end in st.ends("annual") for m in period_metrics(st, end)]
    quarterly = [m for end in st.ends("quarterly", 6) for m in period_metrics(st, end, "quarterly")]
    return {"annual": annual, "quarterly": quarterly}
