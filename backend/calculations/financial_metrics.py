"""Deterministic ratios. Every function returns Result(value, reason); value is None when the
inputs are missing, incompatible or the ratio is not meaningful. Nothing here does I/O.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Amount:
    value: float
    unit: str = "USD"
    end: date | None = None
    start: date | None = None  # None for balance-sheet (point in time) values

    @property
    def days(self) -> int | None:
        return (self.end - self.start).days if self.start and self.end else None


@dataclass(frozen=True)
class Result:
    value: float | None
    reason: str = ""


SCALES = {"": 1.0, "units": 1.0, "thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}


def to_base_units(value: float | None, scale: str) -> float | None:
    """Convert e.g. (2.5, "billion") to 2_500_000_000. Unknown scales are an error, not a guess."""
    key = scale.lower().rstrip("s") if scale.lower() != "units" else "units"
    if key not in SCALES:
        raise ValueError(f"Unknown scale: {scale!r}")
    return None if value is None else value * SCALES[key]


def _incompatible(*amounts: Amount) -> str:
    units = {a.unit for a in amounts}
    if len(units) > 1:
        return f"Inputs use different currencies/units: {', '.join(sorted(units))}"
    ends = {a.end for a in amounts if a.end}
    if len(ends) > 1:
        return "Inputs are from different reporting period end dates"
    starts = {a.start for a in amounts if a.start}
    if len(starts) > 1:
        return "Inputs cover reporting periods of different lengths"
    return ""


def _missing(**amounts: Amount | None) -> str:
    names = [name.replace("_", " ") for name, a in amounts.items() if a is None]
    return f"Missing: {', '.join(names)}" if names else ""


def _ratio(num: Amount, den: Amount, *, percent: bool = False) -> Result:
    if reason := _incompatible(num, den):
        return Result(None, reason)
    if den.value == 0:
        return Result(None, "Denominator is zero")
    return Result(num.value / den.value * (100 if percent else 1))


def growth(current: Amount | None, prior: Amount | None) -> Result:
    """Year-over-year percent change between two comparable periods about one year apart."""
    if current is None or prior is None:
        return Result(None, _missing(current_period=current, prior_period=prior))
    if current.unit != prior.unit:
        return Result(None, "Periods are reported in different currencies/units")
    if current.end and prior.end and not 350 <= (current.end - prior.end).days <= 380:
        return Result(None, "Periods are not one year apart")
    if current.days is not None and prior.days is not None and abs(current.days - prior.days) > 10:
        return Result(None, "Periods have different lengths")
    if prior.value <= 0:
        return Result(None, "Growth is not meaningful from a zero or negative base")
    return Result((current.value - prior.value) / prior.value * 100)


def margin(profit: Amount | None, revenue: Amount | None) -> Result:
    """Gross, operating and net margin: profit / revenue."""
    if profit is None or revenue is None:
        return Result(None, _missing(profit=profit, revenue=revenue))
    if revenue.value < 0:
        return Result(None, "Revenue is negative")
    return _ratio(profit, revenue, percent=True)


def gross_profit(revenue: Amount | None, cost: Amount | None) -> Amount | None:
    if revenue is None or cost is None or _incompatible(revenue, cost):
        return None
    return Amount(revenue.value - cost.value, revenue.unit, revenue.end, revenue.start)


def free_cash_flow(operating_cash_flow: Amount | None, capex: Amount | None) -> Result:
    """Operating cash flow minus capital expenditure (capex is reported as a positive payment)."""
    if operating_cash_flow is None or capex is None:
        return Result(None, _missing(operating_cash_flow=operating_cash_flow, capital_expenditure=capex))
    if reason := _incompatible(operating_cash_flow, capex):
        return Result(None, reason)
    return Result(operating_cash_flow.value - abs(capex.value))


def current_ratio(assets: Amount | None, liabilities: Amount | None) -> Result:
    if assets is None or liabilities is None:
        return Result(None, _missing(current_assets=assets, current_liabilities=liabilities))
    return _ratio(assets, liabilities)


def debt_to_equity(debt: Amount | None, equity: Amount | None) -> Result:
    if debt is None or equity is None:
        return Result(None, _missing(total_debt=debt, shareholders_equity=equity))
    if equity.value <= 0:
        return Result(None, "Shareholders' equity is zero or negative")
    return _ratio(debt, equity)


def return_on(net_income: Amount | None, base: Amount | None) -> Result:
    """ROA / ROE: annual net income / period-end assets or equity."""
    if net_income is None or base is None:
        return Result(None, _missing(net_income=net_income, balance_sheet_base=base))
    if net_income.days is not None and net_income.days < 340:
        return Result(None, "Return ratios need a full year of net income")
    if base.value <= 0:
        return Result(None, "Balance sheet base is zero or negative")
    return _ratio(net_income, Amount(base.value, base.unit, base.end), percent=True)


def price_multiple(market_cap: float | None, market_currency: str, denominator: Amount | None) -> Result:
    """P/E and P/S: market capitalisation / latest fiscal-year earnings or revenue."""
    if market_cap is None:
        return Result(None, "Market capitalisation is unavailable")
    if denominator is None:
        return Result(None, "Missing: earnings or revenue")
    if market_currency != denominator.unit:
        return Result(None, f"Market cap is in {market_currency}, filings are in {denominator.unit}")
    if denominator.days is not None and denominator.days < 340:
        return Result(None, "Multiple needs a full year of earnings or revenue")
    if denominator.value <= 0:
        return Result(None, "Not meaningful with zero or negative earnings/revenue")
    return Result(market_cap / denominator.value)
