# FinSight AI

Multi-agent financial research for US-listed companies: deterministic financials from SEC filings,
specialist agents on LangGraph, and a critic that removes AI claims it cannot verify.

> **Educational research tool. Not investment advice.** It makes no recommendations and places no
> trades. Data may be delayed, incomplete or wrong. Verify against the cited sources.

## The problem

Language models write convincing financial analysis and invent the numbers in it. FinSight
separates the two jobs: code retrieves and calculates, the model interprets, and every AI sentence
must cite a source that contains its figures.

## Features

- Ratios, growth and cash flow computed from SEC XBRL, with formula, inputs and filing link
- Peer comparisons calculated over the same dates, never left to the model
- Recent 8-K events (officer changes, restatements, incidents) from SEC's filing index
- Revenue by segment from the 10-K's inline XBRL, when it reconciles with total revenue
- Symbol search (Finnhub, or SEC's registrant list without a key)
- Price returns, moving averages, RSI, MACD, volatility and drawdown
- 10-K section extraction and retrieval (BM25, optional FAISS)
- Risk register separating **documented** risks (verbatim filing quote) from **inferred** ones
- Every AI claim cites specific facts, states no figures, and is checked for comparisons,
  direction, forecasts and advice language
- Ten-part report that labels reported, calculated and model-written content
- Partial reports when a provider, key or agent fails, listing what is missing
- Streamlit terminal, REST API, history, Markdown and PDF export
- Local model by default (Ollama); Gemini and Anthropic optional

## Verification status

| Verified | Not yet verified |
|---|---|
| 99 offline tests on Python 3.12; lint and type checks | The current claim-checking pipeline with a real model |
| XBRL financials for NVDA, MSFT, AAPL, AMD against real SEC data | 10-K text, documented risks and segment revenue on a real filing |
| Price history via yfinance | Finnhub, FRED, Alpha Vantage, Gemini, Anthropic with real keys |
| API and UI startup | Docker image build, PostgreSQL |

A [sample report](docs/sample_report.md) built from SEC data alone shows the output format.

## Architecture

```mermaid
flowchart LR
  UI[Streamlit + Plotly] -- HTTP --> API[FastAPI]
  API --> SVC[Background analysis jobs]
  SVC --> G[LangGraph]
  SVC --> DB[(SQLite / PostgreSQL)]
  G --> P[SEC, Finnhub, FRED,<br/>Alpha Vantage, yfinance]
  G --> C[Calculations]
  G --> L[Ollama / Gemini / Anthropic]
```

## Agent workflow

```mermaid
flowchart TD
  S([request]) --> SUP[Supervisor]
  SUP --> R[Research]
  SUP --> F[Financial Analyst]
  SUP --> M[Market Intelligence]
  R --> V[Valuation multiples]
  F --> V
  M --> V
  V --> K[Risk Analyst]
  K --> P[Portfolio Strategist]
  P --> C[Critic]
  C -->|one revision| P
  C --> Z([Report])
```

More: [architecture](docs/architecture.md) · [agents](docs/agents.md) ·
[metrics](docs/financial_metrics.md) · [data providers](docs/api_integrations.md)

## Stack

Python 3.11+, FastAPI, Pydantic, LangGraph, LangChain, SQLAlchemy, pandas, NumPy, Streamlit,
Plotly, fpdf2, pytest, Ruff, mypy, Docker.

## Setup

```bash
make install                 # creates .venv; needs Python 3.11+ (make install VENV=... to change)
cp .env.example .env         # then edit
ollama serve                 # in another terminal
ollama pull qwen2.5:7b       # about 5 GB
```

If `python3` is older than 3.11: `python3.12 -m venv .venv` (or `uv venv --python 3.12 --seed`)
before `make install`.

### Environment variables

| Variable | Needed for | Default |
|---|---|---|
| `SEC_USER_AGENT` | **all SEC data**: your name and contact email | unset |
| `FINNHUB_API_KEY` | news, profile, peers | unset |
| `FRED_API_KEY` | macro data | unset |
| `ALPHA_VANTAGE_API_KEY` | prices | unset |
| `ENABLE_YFINANCE` | prices (read the [terms](docs/api_integrations.md#yfinance)) | `false` |
| `LLM_PROVIDER` / `LLM_MODEL` | model choice | `ollama` / `qwen2.5:7b` |
| `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | hosted models | unset |
| `LLM_TIMEOUT` | seconds per model call | `300` |
| `ENABLE_VECTOR_RETRIEVAL` | FAISS (`ollama pull nomic-embed-text`) | `false` |
| `DATABASE_URL` | storage | `sqlite:///./finsight.db` |

PostgreSQL: `pip install -e ".[postgres]"` and set `DATABASE_URL=postgresql+psycopg://...`.

## Run

```bash
make api     # http://127.0.0.1:8000/docs
make ui      # http://localhost:8501
```

If a port is taken, pass the same values to both: `make api API_PORT=8020` and
`make ui API_PORT=8020 UI_PORT=8521`.

Or with Docker (needs `.env`; Ollama runs on the host): `docker compose up --build`.
For yfinance in Docker: `docker compose build --build-arg EXTRAS="[yahoo]"`.

### API

| Method | Route |
|---|---|
| GET | `/health` |
| GET | `/api/v1/company/{ticker}`, `.../financials`, `.../market` |
| GET | `/api/v1/market/overview`, `/api/v1/search?q=` |
| POST | `/api/v1/analyze` (returns 202 with `analysis_id`) |
| GET | `/api/v1/analyses`, `/api/v1/analyses/{id}` (status per agent) |
| DELETE | `/api/v1/analyses/{id}` |
| GET | `/api/v1/analyses/{id}/report?format=json\|md\|pdf` |

## Tests

```bash
make check         # ruff, mypy, pytest: offline, no keys
make integration   # real services; skips what is not configured
```

Offline tests use a fictional company and fake models, including one that deliberately
hallucinates.

## Screenshots

![Financial dashboard built from NVIDIA's SEC filings](docs/screenshots/financial-dashboard.png)

_Still to capture: dashboard, live agent progress, research report._

## Example

```bash
curl -X POST localhost:8000/api/v1/analyze -H 'content-type: application/json' \
  -d '{"ticker":"NVDA","compare_tickers":["MSFT","AMD"],"depth":"standard"}'
```

Calculated from SEC filings for NVIDIA's fiscal year ended 2026-01-25: revenue $215.94 billion
(+65.5%), gross margin 71.1%, operating margin 60.4%, free cash flow $96.68 billion, debt to
equity 0.05.

## Limitations

- US-GAAP filers only; segment revenue only where the 10-K tags it on standard axes
- 8-K events are identified by item code; their text is not read
- Verification is rule-based: it blocks specific errors and cannot prove a sentence true
  ([details](docs/agents.md#what-verification-does-not-catch))
- Local-model commentary is likely to be generic, with many claims rejected, and a report takes
  several minutes on a 7B model
- Prices are end of day; free providers are limited
- Jobs run in the API process: a restart fails running analyses
- Single user, no authentication, localhost only
- No database migrations yet

## Security

See [SECURITY.md](SECURITY.md).

## Future work

Evaluation set with faithfulness scoring, trailing-twelve-month figures, XBRL segment data, IFRS
support, persistent HTTP cache, migrations.

## License

[MIT](LICENSE) for the code. Third-party data keeps its provider's terms.
