"""Composition root."""

from backend.agents.base import Context
from backend.core.config import Settings
from backend.core.http import Http
from backend.data_providers.finnhub import FinnhubClient
from backend.data_providers.fred import FredClient
from backend.data_providers.prices import PriceProvider
from backend.data_providers.sec import SecClient
from backend.llm.providers import LLM


class Container:
    def __init__(self, settings: Settings, http: Http | None = None, llm: LLM | None = None):
        self.settings = settings
        self.http = http or Http()
        self.llm = llm or LLM(settings)
        self.sec = SecClient(settings, self.http)
        self.finnhub = FinnhubClient(settings, self.http)
        self.fred = FredClient(settings, self.http)
        self.prices = PriceProvider(settings, self.http)

    def context(self) -> Context:
        ready, problem = self.llm.check()
        embed = None
        if self.settings.enable_vector_retrieval:
            from langchain_ollama import OllamaEmbeddings

            embed = OllamaEmbeddings(
                model=self.settings.embedding_model, base_url=self.settings.ollama_base_url
            )
        return Context(
            self.settings, self.llm, ready, problem, self.sec, self.finnhub, self.fred, self.prices, embed
        )
