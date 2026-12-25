# Security

## Scope

FinSight AI is a single-user research tool for **localhost**. It has no authentication, so do not
expose the API or UI to a network. It places no trades, connects to no brokerage and stores no
financial account credentials.

## Secrets

- Keys and the SEC contact address live only in `.env` (git-ignored). `.env.example` has placeholders.
- They are read into `SecretStr` fields, redacted from logs, sent in headers where the provider
  allows it, and left out of error messages. FRED and Alpha Vantage require the key in the query
  string; request URLs are therefore never logged.
- The UI process never needs a key.

## Untrusted content

News and filing text can contain instructions aimed at a model. Defences: markup and control
characters are stripped, evidence is delimited and declared as data, models have no tools, output
must match a schema, and claims are checked for sources, figures, comparisons and advice language.
These reduce, but do not eliminate, prompt-injection risk. Treat AI text as unverified.

## Other controls

Strict ticker validation, trusted-host check (DNS rebinding), escaped Markdown in the UI and
exports, parameterised queries through SQLAlchemy, and safe error messages.

## Reporting

Open a private security advisory on the repository; do not file a public issue.
