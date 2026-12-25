# Architecture

The design takes general ideas, not code, from other filing-research projects.

## 1. Components

```mermaid
flowchart LR
  UI[Streamlit + Plotly] -- HTTP --> API[FastAPI routes]
  API --> SVC[Services]
  SVC --> G[LangGraph]
  SVC --> DB[(SQLite / PostgreSQL)]
  G --> A[Agents]
  A --> T[Tools]
  A --> LLM[LLM adapters<br/>Ollama, Gemini, Anthropic]
  T --> P[Data providers<br/>SEC, Finnhub, FRED,<br/>Alpha Vantage, yfinance]
  T --> R[RAG<br/>BM25 + optional FAISS]
  T --> C[Calculations]
```

Dependencies point one way: `api → services → graph → agents → tools → {data_providers, rag,
calculations}`; `schemas` and `core` are imported by all and import none of them.

| Layer | Job | Must not |
|---|---|---|
| data_providers | HTTP, caching, rate limits, raw → typed records with `Source` | compute metrics |
| calculations | pure functions | do I/O or call an LLM |
| tools | compose providers, RAG and calculations into one typed, failure-tolerant step | call an LLM |
| agents | run tools, ask the LLM to interpret, validate output | do arithmetic or HTTP |
| services | run analyses, persist, render reports | contain agent logic |
| api | validate, map errors | contain business logic |

## 2. Folder structure

```
backend/
  core/            config, logging, http (retry, cache, rate limit, redaction), security
  schemas/         common (Source, Fact), agents, report, api
  data_providers/  sec, finnhub, fred, alphavantage, yahoo
  rag/             filing_parser, chunking, retrieval
  calculations/    financial_metrics, technical
  tools/           financials, market
  llm/             providers (retry + validation)
  agents/          base, research, financial, market, risk, strategist, critic, supervisor, verification
  graph/           state, workflow
  services/        container, analysis, report_render
  database/        models, repository
  api/             main
frontend/          app.py, views/, components/, utils/api_client.py
tests/             unit/, integration/, fixtures/
docs/  .github/workflows/
```

## 3. Agents

| Agent | Deterministic work | LLM work | Output |
|---|---|---|---|
| Supervisor | validate ticker, resolve company, choose agents from depth/config, set retrieval queries | only if the user gave a free-text question: pick focus areas; falls back to all agents | `Plan` |
| Research | profile, filing list, ingest latest 10-K/10-Q, news, retrieve Business/Competition | summarise business, developments, competition | `ResearchFindings` |
| Financial Analyst | XBRL facts, ratios, growth, trends, restatement detection | strengths and weaknesses | `FinancialFindings` |
| Market Intelligence | prices, returns, SMA, RSI, MACD, volatility, peer comparison | observations | `MarketFindings` |
| Risk Analyst | rule-based signals from metrics, market and macro; retrieve Risk Factors | risks, each with a verbatim evidence quote or marked inferred | `RiskFindings` |
| Portfolio Strategist | assemble sections, attach citations | executive summary, bull/bear, outlook, conclusion | `DraftReport` |
| Critic | numbers match facts (value and unit), citations exist, quotes verbatim, no advice language, missing sections, conflicting signals | optional check that cited text supports each claim | `Critique` |

Every agent returns a Pydantic model and an execution record (`completed`, `degraded`, `failed`).
With no LLM available, deterministic results are still returned and interpretation is marked
unavailable.

## 4. LangGraph execution flow

```mermaid
flowchart TD
  S([request]) --> SUP[supervisor]
  SUP -->|unknown ticker| END1([error])
  SUP --> R[research]
  SUP --> F[financial]
  SUP --> M[market]
  R --> K[risk]
  F --> K
  M --> K
  K --> P[strategist]
  P --> C[critic]
  C -->|fixable issues, first time| P
  C --> Z[finalize: strip unsupported text, record limitations]
  Z --> E([persist report])
```

- State: `TypedDict` with reducers for `sources`, `errors` and `executions`, so parallel writes merge.
- Parallel: research, financial, market. Risk waits for all three.
- Retries: HTTP (429/5xx/transport, backoff, `Retry-After`); LLM (invalid structure, twice).
- Timeouts: per HTTP call, per LLM call, and a deadline per agent.
- A failed node records an error and returns empty findings; the run continues.

## 5. Data flow

```mermaid
flowchart LR
  P[provider response] --> N["Fact(value, unit, period, source_id)"]
  N --> C[calculation] --> M["Metric(formula, inputs, value or null + reason)"]
  F[filing HTML] --> K["chunks(ticker, form, fiscal period, section, accession, url)"]
  M --> A[agent prompt]
  K --> A
  A --> I["Interpretation(text, source_ids)"] --> CR[critic] --> REP[report]
```

The report keeps four labelled categories apart: retrieved, calculated, AI interpretation,
unavailable.

## 6. Data reliability

- **Stale:** every fact carries `as_of`. Flag prices older than 4 days and latest filings older
  than 135 days (10-Q cadence) or 15 months (10-K).
- **Missing:** `null` plus a reason; never zero, never estimated.
- **Conflicting:** restated XBRL values use the latest filing and are flagged; provider
  disagreement above a tolerance is reported, not averaged.
- **Incompatible:** mismatched periods or currencies return `null`.
- **RAG:** filter by ticker, forms, periods and sections *before* ranking. BM25 by default; FAISS
  with a local Ollama embedding model optionally, fused by reciprocal rank.

## 7. API

| Method | Route | Notes |
|---|---|---|
| GET | `/health` | status of database, LLM and provider configuration |
| GET | `/api/v1/company/{ticker}` | profile, filings |
| GET | `/api/v1/company/{ticker}/financials` | facts and metrics |
| GET | `/api/v1/company/{ticker}/market` | prices and indicators |
| GET | `/api/v1/market/overview` | dashboard data |
| POST | `/api/v1/analyze` | `202` with `analysis_id`; runs in background |
| GET | `/api/v1/analyses` | history |
| GET | `/api/v1/analyses/{id}` | live per-agent status and findings |
| DELETE | `/api/v1/analyses/{id}` | |
| GET | `/api/v1/analyses/{id}/report?format=json\|md\|pdf` | |

Localhost binding, trusted-host check, strict ticker validation, safe error messages.

## 8. Testing

| Level | Covers |
|---|---|
| Unit | every formula, including zero denominators, negative earnings, mismatched periods; parsers against recorded-shape fixtures |
| Failure | timeouts, 429, 500, malformed JSON, missing keys, unknown ticker |
| RAG | section detection, metadata filtering, ranking on a fixture filing |
| Agents and critic | fake and deliberately hallucinating LLMs |
| Graph | routing, parallel join, degraded paths, single revision loop |
| API and database | TestClient, temporary SQLite, report export |
| Integration (opt-in) | real SEC, providers, Ollama; marked and excluded from CI |
| Eval | small hand-checked set over real filings: faithfulness and context recall |

Fixtures live only in `tests/` and are clearly labelled as fictional.

## 9. As built

Differences from the design above:

- A `valuation` step runs after the three parallel agents, because P/E needs filings and price.
- Retrieval lives in `rag/`; tools are `financials` and `market` only, since research and risk
  steps are used by one agent each.
- Routes are in `api/main.py` and LLM retry logic in `llm/providers.py`.
- Restatement and staleness are flagged; disagreement between providers is not compared, because
  only one price provider is used per series.
- Models no longer write figures or comparisons; see `agents.md` for the claim checks.
- No `eval/` set yet.
