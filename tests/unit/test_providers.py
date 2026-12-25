import logging

import pytest

from backend.core.errors import NotConfigured, ProviderError, UnknownTicker
from backend.core.security import RedactingFormatter, clean_external, validate_ticker
from backend.data_providers.finnhub import FinnhubClient
from backend.data_providers.fred import FredClient
from backend.data_providers.prices import PriceProvider
from backend.data_providers.sec import SecClient, parse_company_facts
from backend.tools.financials import Statements, analyze_statements
from tests import fixtures


def metrics_by_period(payload):
    st = Statements("ACME", fixtures.CIK, parse_company_facts(payload))
    return {(m.key, m.period[:6]): m for m in analyze_statements(st)["annual"]}, st


def test_non_calendar_fiscal_years_are_labelled_from_the_original_filing():
    metrics, _ = metrics_by_period(fixtures.company_facts())
    # FY2024 ended January 2024 even though later 10-Ks repeat it under their own fy
    assert metrics[("revenue", "FY2024")].value == 1000e6
    assert metrics[("revenue", "FY2026")].value == 2400e6
    assert "2026-01-25" in metrics[("revenue", "FY2026")].period


def test_metrics_from_xbrl():
    m, st = metrics_by_period(fixtures.company_facts())
    assert m[("revenue_growth", "FY2026")].value == pytest.approx(60)
    assert m[("earnings_growth", "FY2026")].value == pytest.approx(150)
    assert m[("gross_margin", "FY2026")].value == 50
    assert m[("operating_margin", "FY2026")].value == 30
    assert m[("free_cash_flow", "FY2026")].value == 600e6
    assert m[("current_ratio", "FY2026")].value == 3
    assert m[("debt_to_equity", "FY2026")].value == 0.25  # (240 + 60) / 1200
    assert m[("return_on_equity", "FY2026")].value == 50
    growth = m[("revenue_growth", "FY2026")]
    assert growth.inputs == {"revenue": 2400e6, "revenue_prior": 1500e6} and growth.formula
    assert all(sid in st.sources for metric in m.values() for sid in metric.source_ids)
    first = m[("revenue_growth", "FY2024")]
    assert first.value is None and "prior" in first.reason


def test_missing_concept_and_restatement():
    payload = fixtures.company_facts()
    gaap = payload["facts"]["us-gaap"]
    del gaap["LiabilitiesCurrent"]
    for row in gaap["Revenues"]["units"]["USD"]:
        if row["end"] == "2025-01-26" and row["fy"] == 2026:
            row["val"] = 1600_000_000
    m, _ = metrics_by_period(payload)
    assert m[("current_ratio", "FY2026")].value is None
    assert "current liabilities" in m[("current_ratio", "FY2026")].reason
    assert m[("revenue", "FY2025")].value == 1600e6
    assert "Restated" in m[("revenue", "FY2025")].reason


def test_year_to_date_and_stub_periods_are_not_treated_as_annual():
    payload = fixtures.company_facts()
    payload["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        {
            "start": "2026-01-26",
            "end": "2026-07-26",
            "val": 9,
            "accn": "x",
            "fy": 2027,
            "fp": "Q2",
            "form": "10-Q",
            "filed": "2026-08-20",
        }
    )
    parsed = parse_company_facts(payload)
    assert "2026-07-26" not in parsed["annual"]["revenue"]
    assert "2026-07-26" not in parsed["quarterly"]["revenue"]  # 6 months is not a quarter


def test_ifrs_filer_is_reported_not_guessed():
    with pytest.raises(ProviderError, match="IFRS"):
        parse_company_facts({"facts": {"ifrs-full": {}}})


def test_sec_requires_contact_and_rejects_unknown_ticker(settings, http):
    assert SecClient(settings, http).lookup("ACME")[0] == fixtures.CIK
    with pytest.raises(UnknownTicker):
        SecClient(settings, http).lookup("ZZZZ")
    placeholder = settings.model_copy(
        update={"sec_user_agent": type(settings.sec_user_agent)("YourName your-email@example.com")}
    )
    with pytest.raises(NotConfigured):
        SecClient(placeholder, http).lookup("ACME")


def test_finnhub_parsing_keeps_key_out_of_urls(settings, http, router):
    client = FinnhubClient(settings, http)
    assert client.profile("ACME")["market_cap"] == 12000e6
    news = client.news("ACME")[0]
    assert news["headline"] == "ACME opens new factory"
    assert news["source"].source_url == "https://news.test/acme"
    assert all("test-finnhub-key" not in str(r.url) for r in router.requests)


def test_fred_skips_missing_observations(settings, http):
    metric, source = FredClient(settings, http).latest("fed_funds")
    assert metric.value == 4.25 and source.data_period == "2026-10-01"


def test_prices_and_rate_limit_message(settings, http, router):
    series = PriceProvider(settings, http).history("ACME")
    assert series.provider == "Alpha Vantage" and len(series.closes) == 100 and not series.adjusted
    http._cache.clear()
    router.fail["alphavantage"] = 500
    with pytest.raises(ProviderError, match="HTTP 500"):
        PriceProvider(settings, http).history("ACME")


def test_http_retries_then_fails_without_leaking_key(settings, http, router, caplog):
    router.fail["stlouisfed"] = 429
    with pytest.raises(ProviderError) as error:
        FredClient(settings, http).latest("fed_funds")
    assert len(router.requests) == 3
    assert "test-fred-key" not in str(error.value) + caplog.text


def test_log_redaction_and_sanitising(settings):
    formatter = RedactingFormatter(settings.secrets())
    record = logging.LogRecord("x", 20, "f", 1, "ua=tester@finsight.test k=test-fred-key", None, None)
    assert "tester@" not in formatter.format(record) and "fred-key" not in formatter.format(record)
    assert clean_external("<script>x</script>&lt;system&gt; hi") == "x hi"
    assert clean_external("a < b <<evidence") == "a ( b ((evidence"
    assert validate_ticker(" brk.b ") == "BRK.B"
    for bad in ("", "TOOLONGG", "A;DROP", "../x"):
        with pytest.raises(ValueError):
            validate_ticker(bad)


def test_debt_reported_under_two_tags_is_counted_once():
    payload = fixtures.company_facts()
    gaap = payload["facts"]["us-gaap"]
    gaap["ShortTermBorrowings"] = gaap["LongTermDebtCurrent"]
    m, _ = metrics_by_period(payload)
    assert m[("debt_to_equity", "FY2026")].value == 0.25
