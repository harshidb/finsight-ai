"""One HTTP path for every data provider: TTL cache, rate limit, retries, safe errors."""

import logging
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from backend.core.errors import ProviderError

log = logging.getLogger(__name__)

MIN_INTERVAL = {"www.sec.gov": 0.15, "data.sec.gov": 0.15, "www.alphavantage.co": 1.2, "finnhub.io": 0.05}


class Http:
    def __init__(self, client: httpx.Client | None = None, retries: int = 3, backoff: float = 0.5):
        self.client = client or httpx.Client(timeout=30, follow_redirects=True)
        self.retries = retries
        self.backoff = backoff
        # ponytail: in-process cache, lost on restart; move to disk/redis if quotas start to bite
        self._cache: dict[str, tuple[float, Any]] = {}
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def _throttle(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            wait = max(0.0, self._next.get(host, 0.0) - now)
            self._next[host] = now + wait + MIN_INTERVAL.get(host, 0.0)
        if wait:
            time.sleep(wait)

    def get(
        self,
        provider: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        ttl: float = 900,
        as_json: bool = True,
        reject: Any = None,
    ) -> Any:
        """GET with caching. `reject(data) -> str|None` flags error bodies so they are not cached."""
        key = f"{url}|{sorted((params or {}).items())}|{as_json}"
        hit = self._cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        host = urlsplit(url).netloc
        problem = "no response"
        for attempt in range(self.retries):
            self._throttle(host)
            delay = self.backoff * 2**attempt
            try:
                response = self.client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                problem = type(exc).__name__  # str(exc) can include the URL and its key
            else:
                if response.status_code == 200:
                    try:
                        data = response.json() if as_json else response.text
                    except ValueError:
                        raise ProviderError(f"{provider}: response was not valid JSON") from None
                    message = reject(data) if reject else None
                    if message:
                        raise ProviderError(f"{provider}: {message}")
                    self._cache[key] = (time.monotonic() + ttl, data)
                    return data
                problem = f"HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    break
                retry_after = response.headers.get("retry-after", "")
                if retry_after.isdigit():
                    delay = min(float(retry_after), 30)
            if attempt + 1 < self.retries:
                log.warning("%s request failed (%s), retrying", provider, problem)
                time.sleep(delay)
        raise ProviderError(f"{provider}: request failed ({problem})")
