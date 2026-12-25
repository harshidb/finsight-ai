"""Input validation, secret redaction and handling of untrusted external text."""

import html
import logging
import re

TICKER_RE = re.compile(r"^[A-Z]{1,5}([.-][A-Z]{1,2})?$")


def validate_ticker(value: str) -> str:
    ticker = value.strip().upper()
    if not TICKER_RE.match(ticker):
        raise ValueError("Ticker must be 1-5 letters, optionally with a class suffix (e.g. BRK.B)")
    return ticker


def redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, "[REDACTED]")
    return text


class RedactingFormatter(logging.Formatter):
    def __init__(self, secrets: list[str]):
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self.secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record), self.secrets)


def setup_logging(level: str, secrets: list[str]) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter(secrets))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx logs full URLs, which carry API keys for some providers.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def clean_external(text: str, limit: int = 2000) -> str:
    """Strip markup and control characters from news/filing text and neutralise our delimiters."""
    text = re.sub(r"<[^>]{0,500}>", " ", html.unescape(text or ""))
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text)
    text = text.replace("<", "(").replace(">", ")")
    return re.sub(r"\s+", " ", text).strip()[:limit]


def escape_markdown(text: str) -> str:
    """Neutralise Markdown/HTML in external or model text (no injected links or images)."""
    return re.sub(r"([\\`*_\[\]<>|#!$~])", r"\\\1", " ".join(str(text).split()))
