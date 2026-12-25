# External services

| Service | Used for | Key | Limits and terms |
|---|---|---|---|
| [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | tickers, filings, XBRL facts, documents | none; `SEC_USER_AGENT` with contact email | 10 requests/s fair-access rule; public data |
| [Finnhub](https://finnhub.io/docs/api) | profile, quote, news, peers, search | `FINNHUB_API_KEY` | free tier is rate limited; redistribution restricted |
| [FRED](https://fred.stlouisfed.org/docs/api/fred/) | rates, CPI, unemployment, GDP, yields | `FRED_API_KEY` | some series are third-party copyrighted |
| [Alpha Vantage](https://www.alphavantage.co/documentation/) | daily prices | `ALPHA_VANTAGE_API_KEY` | free: 25 requests/day, 100 rows, unadjusted |
| Yahoo Finance via `yfinance` | daily prices (optional) | none | see below |
| Ollama / Gemini / Anthropic | interpretation | provider-specific | hosted providers receive the retrieved text |

## yfinance

Off by default. `yfinance` is an unofficial library, not affiliated with or endorsed by Yahoo.
Yahoo's [terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) restrict automated
access and redistribution; use it for personal research only, do not republish its data, and
expect it to break without notice. When enabled it is preferred over Alpha Vantage.

## Provider terms and published output

Check each provider's terms before sharing reports or screenshots that contain its data.

## Behaviour

Responses are cached in memory (1 minute to 24 hours by data type), requests are rate limited and
retried on 429/5xx, and a missing key marks only the affected section unavailable. Indicators are
computed locally, so Alpha Vantage's indicator endpoints are not used.
