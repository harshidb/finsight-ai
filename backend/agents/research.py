from backend.agents.base import Context, Evidence, interpret, text_fact
from backend.core.errors import FinSightError
from backend.rag.filing_parser import html_to_text, split_sections
from backend.rag.retrieval import Chunk, Retriever, chunk_text
from backend.schemas.agents import ResearchFindings
from backend.schemas.common import Source, Statement
from backend.tools.financials import Statements
from backend.tools.segments import segment_revenue

QUERIES = {
    "business": ("business products services segments customers revenue model", ["business"]),
    "competition": ("competition competitors compete market position", ["business", "risk_factors"]),
    "developments": ("results demand growth investment during the year", ["mdna"]),
    "risks": (
        "risk adversely affect suppliers customers regulation competition concentration",
        ["risk_factors"],
    ),
}
TASK = (
    "Explain how this company makes money and how it describes its competitive position: what it "
    "sells, to whom, and what the business depends on. Every claim needs a `quote` copied word for "
    "word from a cited filing or news fact."
)


def load_filings(ctx: Context, ticker: str, profile: dict, limit: int):
    """Download, section and index the latest 10-K (and 10-Q when limit > 1)."""
    retriever, sources, problems = Retriever(ctx.embed), {}, []
    documents: list[tuple[dict, str, str]] = []  # filing, html, source id
    wanted = [next((f for f in profile["filings"] if f["form"] == form), None) for form in ("10-K", "10-Q")]
    for filing in [f for f in wanted if f][:limit]:
        try:
            html = ctx.sec.document(filing["url"])
        except FinSightError as exc:
            problems.append(f"Could not read {filing['form']} filed {filing['filed']}: {exc}")
            continue
        sections = split_sections(html_to_text(html))
        if not sections:
            problems.append(f"No sections recognised in {filing['form']} filed {filing['filed']}")
        source = Source.make(
            "SEC EDGAR",
            "filing document",
            source_url=filing["url"],
            ticker=ticker,
            published_at=filing["filed"],
            data_period=filing["report_date"],
            data_type=filing["form"],
        )
        sources[source.id] = source
        documents.append((filing, html, source.id))
        for name, body in sections.items():
            retriever.add(
                Chunk(
                    text,
                    ticker,
                    filing["form"],
                    int(filing["report_date"][:4] or 0),
                    name,
                    filing["accession"],
                    filing["url"],
                    filing["filed"],
                    i,
                )
                for i, text in enumerate(chunk_text(body))
            )
    return retriever, sources, documents, problems


def add_segments(ctx: Context, findings: ResearchFindings, profile: dict, documents) -> None:
    annual = next(((f, html, sid) for f, html, sid in documents if f["form"] == "10-K"), None)
    if annual is None:
        findings.limitations.append("Revenue by segment: no annual filing document was read")
        return
    filing, html, source_id = annual
    end = filing["report_date"]
    try:
        total = Statements("", profile["cik"], ctx.sec.statements(profile["cik"])).amount("revenue", end)
    except FinSightError:
        total = None
    findings.segments = segment_revenue(html, end, total.value) if total else {}
    findings.segment_source_id = source_id
    if not findings.segments:
        findings.limitations.append(
            "Revenue by segment: the filing's XBRL had no breakdown that adds up to total revenue"
        )


def run(ctx: Context, state: dict) -> dict:
    ticker, depth = state["ticker"], state["request"].depth
    profile = state.get("company_data") or {}
    findings = ResearchFindings()
    sources: dict[str, Source] = {}
    evidence = Evidence()
    risk_excerpts: list[tuple[str, str]] = []

    if source := profile.get("source"):
        sources[source.id] = source
        findings.overview = {k: profile[k] for k in ("name", "industry", "exchanges", "cik")}
        findings.filings = profile["filings"]
        findings.events = [e | {"source_id": source.id} for e in profile.get("events", [])]

    def fetch(name: str, call):
        try:
            return call(ticker)
        except FinSightError as exc:
            findings.limitations.append(f"{name} unavailable: {exc}")
            return None

    if extra := fetch("Company profile", ctx.finnhub.profile):
        sources[extra["source"].id] = extra["source"]
        findings.overview.update({k: extra[k] for k in ("industry", "exchange", "website") if extra[k]})
    for item in (fetch("News", ctx.finnhub.news) or [])[: 8 if depth == "deep" else 5]:
        source = item.pop("source")
        sources[source.id] = source
        item["source_id"] = source.id
        findings.news.append(item)
        evidence.add(text_fact(f"{item['headline']}. {item['summary']}"[:500], source.id))
    findings.peers = fetch("Peers", ctx.finnhub.peers) or []

    filing_text = False
    if profile.get("filings") and depth != "quick":
        limit = 2 if depth == "deep" else 1
        retriever, filing_sources, documents, problems = load_filings(ctx, ticker, profile, limit)
        sources.update(filing_sources)
        findings.limitations += problems
        add_segments(ctx, findings, profile, documents)
        by_url = {s.source_url: s.id for s in filing_sources.values()}
        seen = set()
        for topic, (query, sections) in QUERIES.items():
            if topic == "risks":
                continue
            for chunk in retriever.search(query, 2, sections=sections):
                if chunk.text in seen:
                    continue
                seen.add(chunk.text)
                filing_text = True
                sid = by_url[chunk.url]
                evidence.add(text_fact(chunk.text, sid))
                findings.excerpts.append(Statement(text=chunk.text[:600], source_ids=[sid], kind="retrieved"))
        chunks = retriever.search(QUERIES["risks"][0], 6 if depth == "deep" else 4, sections=["risk_factors"])
        risk_excerpts = [(c.text, by_url[c.url]) for c in chunks]
    if not findings.overview:
        findings.limitations.append("No SEC company profile available")

    # without filing text a model would describe the business from memory, so do not ask
    if depth != "quick" and filing_text:
        findings.summary, notes = interpret(ctx, "research analyst", TASK, evidence)
        findings.limitations += notes
    return {"research_findings": findings, "risk_excerpts": risk_excerpts, "sources": sources}
