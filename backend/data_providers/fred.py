from datetime import date

from backend.core.config import Settings
from backend.core.errors import NotConfigured, ProviderError
from backend.core.http import Http
from backend.schemas.common import Metric, Source, Unit

URL = "https://api.stlouisfed.org/fred/series/observations"
# key -> (series id, name, unit, FRED transformation)
SERIES: dict[str, tuple[str, str, Unit, str]] = {
    "fed_funds": ("FEDFUNDS", "Federal funds rate", "percent", "lin"),
    "cpi_yoy": ("CPIAUCSL", "CPI inflation, year over year", "percent", "pc1"),
    "unemployment": ("UNRATE", "Unemployment rate", "percent", "lin"),
    "gdp": ("GDP", "Gross domestic product (annualised)", "currency", "lin"),
    "treasury_2y": ("DGS2", "2-year Treasury yield", "percent", "lin"),
    "treasury_10y": ("DGS10", "10-year Treasury yield", "percent", "lin"),
}


class FredClient:
    def __init__(self, settings: Settings, http: Http):
        self.settings = settings
        self.http = http

    @property
    def configured(self) -> bool:
        return bool(self.settings.fred_api_key.get_secret_value())

    def latest(self, key: str) -> tuple[Metric, Source]:
        series, name, unit, units = SERIES[key]
        if not self.configured:
            raise NotConfigured("FRED: FRED_API_KEY is not set")
        data = self.http.get(
            "FRED",
            URL,
            ttl=21600,
            params={
                "series_id": series,
                "units": units,
                "sort_order": "desc",
                "limit": 10,
                "file_type": "json",
                "api_key": self.settings.fred_api_key.get_secret_value(),
            },
        )
        row = next((o for o in data.get("observations", []) if o.get("value") not in (".", None)), None)
        if row is None:
            raise ProviderError(f"FRED: no observations for {series}")
        value = float(row["value"]) * (1e9 if key == "gdp" else 1)  # GDP is in billions
        source = Source.make(
            "FRED",
            "series/observations",
            source_url=f"https://fred.stlouisfed.org/series/{series}",
            published_at=date.fromisoformat(row["date"]),
            data_period=row["date"],
            data_type="macroeconomic series",
        )
        metric = Metric(
            key=key,
            name=name,
            value=value,
            unit=unit,
            period=row["date"],
            source_ids=[source.id],
            kind="retrieved",
        )
        return metric, source

    def snapshot(self) -> tuple[list[Metric], list[Source], list[str]]:
        metrics, sources, problems = [], [], []
        for key in SERIES:
            try:
                metric, source = self.latest(key)
            except (NotConfigured, ProviderError) as exc:
                problems.append(str(exc))
                if isinstance(exc, NotConfigured):
                    break
                continue
            metrics.append(metric)
            sources.append(source)
        return metrics, sources, problems
