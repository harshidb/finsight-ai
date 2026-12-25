# Financial metrics

All values come from SEC XBRL Company Facts or price history and are computed in
`backend/calculations/`. A metric that cannot be computed is `null` with a reason.

| Metric | Formula | Returns null when |
|---|---|---|
| Revenue / net income growth | (current - prior) / prior | prior ≤ 0, periods not ~1 year apart or of different length |
| Gross margin | (gross profit, or revenue - cost of revenue) / revenue | inputs missing, revenue 0 |
| Operating / net margin | operating (net) income / revenue | inputs missing, revenue 0 |
| Free cash flow | operating cash flow - capital expenditure | either missing |
| Current ratio | current assets / current liabilities | either missing or liabilities 0 |
| Debt to equity | total debt / equity | debt missing, equity ≤ 0 |
| ROA / ROE | annual net income / period-end assets (equity) | base ≤ 0, less than a full year |
| P/E, P/S | last close × shares outstanding / latest fiscal-year net income (revenue) | denominator ≤ 0, currency mismatch |
| Returns | last close / close N months earlier - 1 | history too short |
| SMA 20/50/200 | rolling mean | history too short |
| RSI (14) | Wilder smoothing | fewer than 15 closes |
| MACD | EMA12 - EMA26, signal EMA9 | history too short |
| Volatility | stdev of daily returns (≤ 1 year) × √252 | fewer than 20 returns |

## Period and unit rules

- A period is identified by its start and end dates. Annual = 340-380 days, quarter = 80-100 days.
- The fiscal year label comes from the filing that first reported that period as current, so
  non-calendar years (NVIDIA, Microsoft, Apple) are labelled correctly.
- Restated values: the latest filing wins and the metric notes the originally reported value.
- Inputs with different currencies or period ends are never combined.
- Total debt = long-term noncurrent + current debt (or current portion + short-term borrowings),
  counting an amount reported under two tags once.

## Known simplifications

- ROA/ROE use period-end, not average, balances.
- P/E uses the latest fiscal year, not trailing twelve months.
- Quarterly figures exclude Q4 (not filed on 10-Q) and cash flow (filed year-to-date).
- Companies that file under IFRS, or use custom XBRL tags, will have gaps.

## Where indicators come from

Moving averages, RSI, MACD, volatility and drawdown are **calculated by this application** from
closing prices. Alpha Vantage's indicator endpoints are not called.

## Revenue by segment

SEC's Company Facts API omits dimensional facts, so segment revenue is read from the inline XBRL
inside the 10-K (business segment, product or service, and geography axes). A breakdown is shown
only if its parts add to consolidated revenue within 1%. It needs access to the filing document
(`SEC_USER_AGENT`), and filers using other axes or multi-dimensional contexts will show none.
**Tested on a constructed fixture, not yet against a real filing.**

## Price data quality

Provider values are never altered. Duplicated dates (last record used), empty or non-positive
closes (excluded), gaps over five days, recorded splits and one-day moves of 25% or more are
reported in the report's limitations; large moves are matched against 8-K filings within a day.
Yahoo prices are adjusted for splits and dividends; Alpha Vantage free data is not.

### Case: NVDA, +31.5% on 2026-11-23

| Check | Result |
|---|---|
| Raw vs adjusted close | 165.05 vs 164.79 (dividend adjustment only) |
| Splits or other actions near the date | none |
| Missing or duplicated sessions | none |
| Hourly bars | agree with the daily bar; the move is mostly an opening gap (167.04 open, 125.53 prior close) |
| Same day, other symbols | QQQ +7.0%, SMH +15.0%, AMD +6.9% |
| Independent reporting | [close of 165.05, +31.48%](https://cappnotes.substack.com/p/closing-look-monday-november-23-2026); [CEO reinstated](https://www.cnbc.com/2026/11/23/anthropic-nvidia-shares.html) |
| SEC filing index | 8-K item 5.02 filed 2026-11-23 |

Conclusion: a real market move, not a data error. No second price feed was available (no Alpha
Vantage key); the corroboration is published reporting and the SEC index.
