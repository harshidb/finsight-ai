"""SEC EDGAR: ticker lookup, filings and XBRL Company Facts.

Fiscal periods come from each fact's own start/end dates. The `fy`/`fp` fields in Company Facts
describe the *filing*, not the fact (prior-year comparatives carry the current filing's fy), so a
period is labelled from the first filing that reported it as its current period.
"""

from datetime import date, timedelta

from backend.core.config import Settings
from backend.core.errors import NotConfigured, ProviderError, UnknownTicker
from backend.core.http import Http
from backend.schemas.common import Source

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
# 8-K item codes worth surfacing. The index gives the code only, not what happened.
EVENT_ITEMS = {
    "1.01": "Entry into a material agreement",
    "1.02": "Termination of a material agreement",
    "1.03": "Bankruptcy or receivership",
    "1.05": "Material cybersecurity incident",
    "2.01": "Completed acquisition or disposal of assets",
    "2.05": "Costs from exit or disposal activities",
    "2.06": "Material impairment",
    "3.01": "Listing rule notice or delisting",
    "4.01": "Change of auditor",
    "4.02": "Previously issued financial statements should not be relied on",
    "5.01": "Change in control",
    "5.02": "Director or officer change, or compensation arrangement",
}
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/"

# Tags in priority order; later tags only fill periods the earlier ones do not cover.
CONCEPTS: dict[str, tuple[str, ...]] = {
    "revenue": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
    ),
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "eps_diluted": ("EarningsPerShareDiluted",),
    "operating_cash_flow": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
    "current_assets": ("AssetsCurrent",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "total_assets": ("Assets",),
    "equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "cash": ("CashAndCashEquivalentsAtCarryingValue",),
    "lt_debt_noncurrent": ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"),
    "lt_debt_current": ("LongTermDebtCurrent",),
    "lt_debt_total": ("LongTermDebt",),
    "debt_current": ("DebtCurrent",),
    "short_term_borrowings": ("ShortTermBorrowings",),
    "commercial_paper": ("CommercialPaper",),
}
INSTANT = {
    "current_assets",
    "current_liabilities",
    "total_assets",
    "equity",
    "cash",
    "lt_debt_noncurrent",
    "lt_debt_current",
    "lt_debt_total",
    "debt_current",
    "short_term_borrowings",
    "commercial_paper",
}
ANNUAL_FORMS = {"10-K", "10-K/A"}
QUARTERLY_FORMS = {"10-Q", "10-Q/A"}


def _span(row: dict) -> int | None:
    if "start" not in row:
        return None
    return (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days


def _fiscal_labels(rows: list[dict], forms: set[str]) -> dict[str, tuple[int, str]]:
    """end date -> (fiscal year, fiscal period), from filings where it was the current period."""
    current: dict[str, dict] = {}
    for row in rows:
        if row.get("form") not in forms or not row.get("fy"):
            continue
        best = current.get(row["accn"])
        if best is None or row["end"] > best["end"]:
            current[row["accn"]] = row
    labels: dict[str, tuple[int, str]] = {}
    for row in sorted(current.values(), key=lambda r: r.get("filed", "")):
        labels.setdefault(row["end"], (row["fy"], row.get("fp") or ""))
    return labels


def parse_company_facts(payload: dict) -> dict:
    """Company Facts JSON -> {"currency", "annual": {...}, "quarterly": {...}, "shares"}.

    Each entry is {end_date: fact}; a fact has value, unit, start, end, fy, fp, form, filed,
    accn, tag, restated and prior_value.
    """
    facts = payload.get("facts", {})
    gaap = facts.get("us-gaap")
    if not gaap:
        reason = "IFRS filer" if "ifrs-full" in facts else "no US-GAAP facts"
        raise ProviderError(f"SEC: structured financials unavailable ({reason})")

    money_units = [
        u for tag in CONCEPTS["revenue"] + CONCEPTS["net_income"] for u in gaap.get(tag, {}).get("units", {})
    ]
    currency = "USD" if "USD" in money_units or not money_units else money_units[0]

    def rows_for(tag: str, concept: str) -> list[dict]:
        unit = f"{currency}/shares" if concept == "eps_diluted" else currency
        return [dict(r, unit=unit, tag=tag) for r in gaap.get(tag, {}).get("units", {}).get(unit, [])]

    every = [r for concept, tags in CONCEPTS.items() for t in tags for r in rows_for(t, concept)]
    duration_rows = [r for r in every if "start" in r]
    annual_labels = _fiscal_labels(duration_rows, ANNUAL_FORMS)
    quarter_labels = _fiscal_labels(duration_rows, QUARTERLY_FORMS)

    result: dict = {"currency": currency, "annual": {}, "quarterly": {}}
    for concept, tags in CONCEPTS.items():
        for bucket, forms, labels in (
            ("annual", ANNUAL_FORMS, annual_labels),
            ("quarterly", QUARTERLY_FORMS, quarter_labels),
        ):
            merged: dict[str, dict] = {}
            for tag in tags:
                by_period: dict[str, list[dict]] = {}
                for row in rows_for(tag, concept):
                    if row.get("form") not in forms:
                        continue
                    span = _span(row)
                    if concept in INSTANT:
                        ok = span is None and row["end"] in labels
                    else:
                        low, high = (340, 380) if bucket == "annual" else (80, 100)
                        ok = span is not None and low <= span <= high
                    if ok:
                        by_period.setdefault(row["end"], []).append(row)
                for end, versions in by_period.items():
                    if end in merged:
                        continue
                    versions.sort(key=lambda r: r.get("filed", ""))
                    latest, first = versions[-1], versions[0]
                    fy, fp = labels.get(end, (date.fromisoformat(end).year, ""))
                    merged[end] = {
                        "value": latest["val"],
                        "unit": latest["unit"],
                        "start": latest.get("start"),
                        "end": end,
                        "fy": fy,
                        "fp": "FY" if bucket == "annual" else fp,
                        "form": latest["form"],
                        "filed": latest.get("filed"),
                        "accn": latest["accn"],
                        "tag": tag,
                        "restated": first["val"] != latest["val"],
                        "prior_value": first["val"] if first["val"] != latest["val"] else None,
                    }
            result[bucket][concept] = dict(sorted(merged.items()))

    shares = facts.get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {})
    rows = shares.get("shares", [])
    result["shares"] = max(rows, key=lambda r: (r["end"], r.get("filed", ""))) if rows else None
    return result


class SecClient:
    def __init__(self, settings: Settings, http: Http):
        self.settings = settings
        self.http = http

    def _get(self, url: str, **kwargs):
        if not self.settings.sec_configured:
            raise NotConfigured("SEC: set SEC_USER_AGENT (name and contact email) in .env")
        headers = {"User-Agent": self.settings.sec_user_agent.get_secret_value()}
        return self.http.get("SEC", url, headers=headers, **kwargs)

    def lookup(self, ticker: str) -> tuple[str, str]:
        """(10-digit CIK, company name)."""
        data = self._get(TICKERS_URL, ttl=86400)
        wanted = ticker.replace(".", "-")
        for row in data.values():
            if row["ticker"].upper() == wanted:
                return str(row["cik_str"]).zfill(10), row["title"]
        raise UnknownTicker(f"{ticker} is not in SEC's list of registrants")

    def search(self, query: str, limit: int = 10) -> list[dict]:
        """Match ticker or company name in SEC's registrant list."""
        wanted = query.upper()
        rows = self._get(TICKERS_URL, ttl=86400).values()
        hits = [r for r in rows if wanted in r["ticker"].upper() or wanted in r["title"].upper()]
        hits.sort(key=lambda r: (r["ticker"].upper() != wanted, not r["title"].upper().startswith(wanted)))
        return [{"symbol": r["ticker"], "description": r["title"]} for r in hits[:limit]]

    def profile(self, cik: str, ticker: str, limit: int = 12) -> dict:
        data = self._get(SUBMISSIONS_URL.format(cik=cik), ttl=3600)
        try:
            recent = data["filings"]["recent"]
            rows = zip(
                recent["form"],
                recent["filingDate"],
                recent["reportDate"],
                recent["accessionNumber"],
                recent["primaryDocument"],
                strict=False,
            )
        except (KeyError, TypeError):
            raise ProviderError("SEC: unexpected submissions format") from None
        filings = []
        for form, filed, report, accession, document in rows:
            if form not in ("10-K", "10-Q", "8-K", "20-F"):
                continue
            folder = {"cik": int(cik), "accession": accession.replace("-", "")}
            url = ARCHIVE_URL.format(**folder, document=document) if document else INDEX_URL.format(**folder)
            filings.append(
                {"form": form, "filed": filed, "report_date": report, "accession": accession, "url": url}
            )
        since = str(date.today() - timedelta(days=365))
        events = []
        event_rows = zip(
            recent["form"],
            recent["filingDate"],
            recent.get("items", []),
            recent["accessionNumber"],
            strict=False,
        )
        for form, filed, items, accession in event_rows:
            codes = [c for c in str(items).split(",") if c in EVENT_ITEMS]
            if form == "8-K" and filed >= since and codes:
                folder = accession.replace("-", "")
                events += [
                    {
                        "filed": filed,
                        "code": c,
                        "title": EVENT_ITEMS[c],
                        "url": INDEX_URL.format(cik=int(cik), accession=folder),
                    }
                    for c in codes
                ]
        wanted = [f for f in filings if f["form"] == "10-K"][:2]
        wanted += [f for f in filings if f["form"] == "10-Q"][:3]
        wanted += [f for f in filings if f["form"] not in ("10-K", "10-Q")][: max(0, limit - len(wanted))]
        source = Source.make(
            "SEC EDGAR",
            "submissions",
            source_url=SUBMISSIONS_URL.format(cik=cik),
            ticker=ticker,
            data_type="company profile and filing index",
        )
        return {
            "cik": cik,
            "name": data.get("name", ticker),
            "industry": data.get("sicDescription", ""),
            "exchanges": data.get("exchanges", []),
            "fiscal_year_end": data.get("fiscalYearEnd", ""),
            "events": events[:15],
            "filings": sorted(wanted, key=lambda f: f["filed"], reverse=True),
            "source": source,
        }

    def statements(self, cik: str) -> dict:
        return parse_company_facts(self._get(FACTS_URL.format(cik=cik), ttl=21600))

    def document(self, url: str) -> str:
        return self._get(url, ttl=86400, as_json=False)
