"""Background analysis jobs with persisted status."""

import logging
from concurrent.futures import Future, ThreadPoolExecutor

from backend.core.errors import FinSightError
from backend.database.repository import Repository
from backend.graph.workflow import AGENTS, run_analysis
from backend.schemas.agents import AnalysisRequest
from backend.services.container import Container

log = logging.getLogger(__name__)


class AnalysisService:
    def __init__(self, container: Container, repository: Repository):
        self.container = container
        self.repository = repository
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="analysis")
        self.jobs: dict[str, Future] = {}

    def submit(self, request: AnalysisRequest) -> str:
        analysis_id = self.repository.create(request, AGENTS)
        self.jobs[analysis_id] = self.pool.submit(self._run, analysis_id, request)
        return analysis_id

    def wait(self, analysis_id: str, timeout: float | None = None) -> None:
        if job := self.jobs.get(analysis_id):
            job.result(timeout)

    def _run(self, analysis_id: str, request: AnalysisRequest) -> None:
        repo = self.repository
        try:
            repo.set_status(analysis_id, "running")
            state = run_analysis(
                self.container.context(),
                request,
                lambda agent, status, detail: repo.set_agent(analysis_id, agent, status, detail),
            )
            if fatal := state.get("fatal"):
                repo.skip_pending(analysis_id)
                repo.set_status(analysis_id, "failed", fatal)
                return
            report = state["final_report"]
            if not repo.save_report(analysis_id, report, state.get("company_data", {}).get("cik", "")):
                return
            clean = set(report.agent_status.values()) <= {"completed"}
            repo.set_status(analysis_id, "completed" if clean else "completed_with_errors")
        except Exception as exc:
            log.exception("analysis %s failed", analysis_id)
            message = str(exc) if isinstance(exc, FinSightError) else f"Internal error ({type(exc).__name__})"
            repo.skip_pending(analysis_id)
            repo.set_status(analysis_id, "failed", message)
        finally:
            self.jobs.pop(analysis_id, None)
