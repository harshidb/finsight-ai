"""LangChain chat models behind one structured-output call."""

import logging
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from backend.core.config import Settings
from backend.core.errors import LLMUnavailable
from backend.core.security import redact

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLM:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.name = f"{settings.llm_provider}:{settings.model_name}"
        self._model: Any = None

    def check(self) -> tuple[bool, str]:
        """Verify the provider is actually reachable, not merely configured."""
        s = self.settings
        try:
            if s.llm_provider == "ollama":
                response = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=3)
                response.raise_for_status()
                names = [m["name"] for m in response.json().get("models", [])]
                if s.model_name not in names and f"{s.model_name}:latest" not in names:
                    return False, f"Ollama is running but model {s.model_name!r} is not pulled"
                return True, "ok"
            if s.llm_provider == "gemini":
                key = s.gemini_api_key.get_secret_value()
                url = "https://generativelanguage.googleapis.com/v1beta/models"
                headers = {"x-goog-api-key": key}
            else:
                key = s.anthropic_api_key.get_secret_value()
                url = "https://api.anthropic.com/v1/models"
                headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            if not key:
                return False, f"{s.llm_provider.upper()}_API_KEY is not set"
            response = httpx.get(url, headers=headers, timeout=10)
            if response.status_code != 200:
                return False, f"{s.llm_provider} rejected the request (HTTP {response.status_code})"
            return True, "ok"
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            return False, f"cannot reach {s.llm_provider} ({type(exc).__name__})"

    def _build(self):
        s = self.settings
        if s.llm_provider == "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(
                model=s.model_name,
                base_url=s.ollama_base_url,
                temperature=0,
                num_ctx=8192,
                num_predict=2500,
                client_kwargs={"timeout": s.llm_timeout},
            )
        if s.llm_provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=s.model_name,
                google_api_key=s.gemini_api_key.get_secret_value(),
                temperature=0,
                timeout=s.llm_timeout,
                max_retries=1,
            )
        from langchain_anthropic import ChatAnthropic

        options: dict = {
            "model": s.model_name,
            "api_key": s.anthropic_api_key,
            "max_tokens": 4096,
            "timeout": s.llm_timeout,
            "max_retries": 1,
        }
        return ChatAnthropic(**options)

    def structured(self, schema: type[T], system: str, user: str) -> T:
        """Return a validated `schema`, retrying once on invalid output."""
        problem = ""
        for _ in range(2):
            try:
                if self._model is None:
                    self._model = self._build()
                kwargs = {"method": "json_schema"} if self.settings.llm_provider == "ollama" else {}
                runnable = self._model.with_structured_output(schema, **kwargs)
                result = runnable.invoke([("system", system), ("human", user)])
                return result if isinstance(result, schema) else schema.model_validate(result)
            except Exception as exc:  # provider SDKs raise many unrelated types
                problem = type(exc).__name__
                log.warning("LLM call failed: %s", redact(str(exc), self.settings.secrets())[:200])
                if "Connect" in problem or "Timeout" in problem:
                    break
        raise LLMUnavailable(f"{self.name}: {problem}")
