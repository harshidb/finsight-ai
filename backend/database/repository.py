import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, selectinload

from backend.database.models import (
    AgentExecution,
    Analysis,
    Base,
    Company,
    FinancialMetric,
    ResearchReport,
    SourceReference,
)
from backend.schemas.agents import AnalysisRequest
from backend.schemas.common import now
from backend.schemas.report import Report

ACTIVE = ("queued", "running")


class Repository:
    def __init__(self, url: str):
        args = {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=args)
        # ponytail: create_all, no migrations; add Alembic before changing a deployed schema
        Base.metadata.create_all(self.engine)

    def create(self, request: AnalysisRequest, agents: tuple[str, ...]) -> str:
        analysis_id = uuid.uuid4().hex
        with Session(self.engine) as db, db.begin():
            db.add(
                Analysis(
                    id=analysis_id,
                    ticker=request.ticker,
                    request=request.model_dump(),
                    agents=[AgentExecution(agent=a) for a in agents],
                )
            )
        return analysis_id

    def set_status(self, analysis_id: str, status: str, error: str = "") -> None:
        with Session(self.engine) as db, db.begin():
            if row := db.get(Analysis, analysis_id):
                row.status, row.error = status, error
                if status not in ACTIVE:
                    row.finished_at = now()

    def set_agent(self, analysis_id: str, agent: str, status: str, detail: str) -> None:
        with Session(self.engine) as db, db.begin():
            if row := db.get(AgentExecution, (analysis_id, agent)):
                row.status, row.detail = status, detail
                if status == "running":
                    row.started_at, row.finished_at = now(), None
                else:
                    row.finished_at = now()

    def skip_pending(self, analysis_id: str) -> None:
        with Session(self.engine) as db, db.begin():
            for row in db.scalars(select(AgentExecution).filter_by(analysis_id=analysis_id)):
                if row.status in ("pending", "running"):
                    row.status = "skipped"

    def save_report(self, analysis_id: str, report: Report, cik: str) -> bool:
        with Session(self.engine) as db, db.begin():
            row = db.get(Analysis, analysis_id)
            if row is None:  # deleted while running
                return False
            row.report = ResearchReport(content=report.model_dump(mode="json"))
            row.sources = [
                SourceReference(source_id=s.id, data=s.model_dump(mode="json")) for s in report.sources
            ]
            row.metrics = [
                FinancialMetric(key=m.key, period=m.period[:64], value=m.value, unit=m.unit)
                for m in report.financial.annual + report.financial.valuation + report.market.metrics
            ]
            db.merge(Company(ticker=report.ticker, name=report.company_name, cik=cik))
        return True

    def fail_interrupted(self) -> None:
        """Jobs live in this process, so anything still active at startup was lost."""
        with Session(self.engine) as db:
            ids = list(db.scalars(select(Analysis.id).where(Analysis.status.in_(ACTIVE))))
        for analysis_id in ids:
            self.skip_pending(analysis_id)
            self.set_status(analysis_id, "failed", "Interrupted by a server restart")

    @staticmethod
    def _summary(row: Analysis, names: dict[str, str]) -> dict:
        return {
            "id": row.id,
            "ticker": row.ticker,
            "company_name": names.get(row.ticker, ""),
            "status": row.status,
            "error": row.error,
            "request": row.request,
            "created_at": row.created_at.isoformat(),
            "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        }

    def list(self, ticker: str | None = None, limit: int = 50) -> list[dict]:
        query = select(Analysis).order_by(Analysis.created_at.desc()).limit(limit)
        if ticker:
            query = query.where(Analysis.ticker == ticker)
        with Session(self.engine) as db:
            names = dict(db.execute(select(Company.ticker, Company.name)).all())
            return [self._summary(r, names) for r in db.scalars(query)]

    def get(self, analysis_id: str) -> dict | None:
        with Session(self.engine) as db:
            row = db.get(
                Analysis, analysis_id, options=[selectinload(Analysis.agents), selectinload(Analysis.report)]
            )
            if row is None:
                return None
            names = dict(db.execute(select(Company.ticker, Company.name)).all())
            return self._summary(row, names) | {
                "agents": [{"agent": a.agent, "status": a.status, "detail": a.detail} for a in row.agents],
                "report": row.report.content if row.report else None,
            }

    def delete(self, analysis_id: str) -> bool:
        with Session(self.engine) as db, db.begin():
            row = db.get(Analysis, analysis_id)
            if row is None:
                return False
            db.delete(row)
        return True
