"""Report -> Markdown and PDF."""

import re
from datetime import datetime

from fpdf import FPDF
from fpdf.enums import WrapMode

from backend.core.security import escape_markdown as escape
from backend.schemas.common import Metric, Statement, display
from backend.schemas.report import SECTIONS, TITLES, Report

KIND = {"retrieved": "Reported", "calculated": "Calculated", "ai_interpretation": "Model interpretation"}


def _url(url: str) -> str:
    safe = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"<{safe}>" if safe.startswith(("https://", "http://")) and ">" not in safe else ""


def markdown(report: Report) -> str:
    refs = {s.id: i for i, s in enumerate(report.sources, 1)}

    def cite(ids):
        return "".join(f"\\[{refs[i]}\\]" for i in ids if i in refs)

    def statements(items: list[Statement]):
        lines = []
        for s in items:
            lines.append(f"- **{KIND[s.kind]}:** {escape(s.text)} {cite(s.source_ids)}")
            lines += [f"    - based on: {escape(fact)}" for fact in s.support]
        return ["\n".join(lines)] if lines else []

    def table(metrics: list[Metric]):
        rows = ["| Metric | Period | Value | Formula / note | Source |", "|---|---|---|---|---|"]
        for m in metrics:
            inputs = ", ".join(f"{k}={v:,.6g}" for k, v in m.inputs.items() if v is not None)
            note = f"{m.formula}: {inputs}" if m.formula and inputs else m.formula or "as reported"
            if m.reason:
                note += f" ({m.reason})"
            rows.append(
                f"| {escape(m.name)} | {escape(m.period)} | {escape(display(m))} | "
                f"{escape(note)} | {cite(m.source_ids)} |"
            )
        return rows

    out = [
        f"# {escape(report.company_name)} ({report.ticker}) research report",
        f"**Analysis date:** {report.analysis_date} · **Depth:** {report.depth} · "
        f"**Model:** {escape(report.llm)}",
        f"**Analysis period:** {escape(report.analysis_period)}",
        f"**Data retrieved:** {escape(report.data_retrieved) or 'nothing retrieved'}",
        f"> {report.disclaimer}",
        "Labels: **Reported** = taken from a source; **Calculated** = computed by code from sourced "
        "data; **Model interpretation** = written by an AI model, checked by rules but not proven.",
    ]
    if report.question:
        out.append(f"**Question:** {escape(report.question)}")
    for number, name in enumerate(SECTIONS, 1):
        out.append(f"## {number}. {TITLES[name]}")
        if name in report.warnings:
            out.append(f"> ⚠ {escape(report.warnings[name])}")
        if name in report.notes:
            out.append(f"_{escape(report.notes[name])}_")
        out += statements(report.sections.get(name, []))
        if name == "risk_assessment":
            for r in report.risk.risks:
                out += [
                    f"### {escape(r.title)} ({r.severity}, {r.basis})",
                    f"{escape(r.description)} {cite(r.source_ids)}",
                    f"- Category: {escape(r.category)}",
                    f"- Evidence: {escape(r.evidence)}",
                    f"- Potential impact: {escape(r.impact)}",
                ]

    out.append("## 10. Data limitations")
    out += [f"- {escape(m)}" for m in report.missing_data] or ["- None recorded."]
    out += [
        "### Verification",
        f"{report.critique.checked} synthesis claims checked, {len(report.critique.removed)} AI "
        f"statements removed, {report.critique.revisions} revision(s). Model review: "
        f"{escape(report.critique.model_review)}. Checks catch specific errors; they do not prove "
        "a statement true.",
    ]
    out += [f"- {escape(r)}" for r in report.critique.removed]

    out.append("## Appendix: figures")
    periods = list(dict.fromkeys(m.period for m in report.financial.annual))[-3:]
    shown = [m for m in report.financial.annual if m.period in periods] + report.financial.valuation
    out += ["### Financial metrics", *(table(shown) if shown else ["_Not available._"])]
    for peer, metrics in report.financial.peers.items():
        out += [f"### Comparison company: {peer}", *table(metrics)]
    out.append("### Market metrics")
    if report.market.metrics:
        adjusted = "adjusted" if report.market.adjusted else "unadjusted"
        out.append(
            escape(
                f"{report.market.provider} · {report.market.data_type} ({adjusted}) · "
                f"as of {report.market.as_of} · {report.market.currency}. Indicators are "
                "calculated by this application from closing prices."
            )
        )
        out += table(report.market.metrics)
    else:
        out.append("_Not available._")
    if report.risk.macro:
        out += ["### Macro context", *table(report.risk.macro)]
    if report.research.news:
        out += [
            "### Recent news",
            "\n".join(
                f"- {n['published']} {escape(n['publisher'])}: {escape(n['headline'])} "
                f"{cite([n['source_id']])}"
                for n in report.research.news
            ),
        ]
    out.append("## Sources and citations")
    for source in report.sources:
        parts = [source.provider, source.data_type, source.data_period]
        if source.published_at:
            parts.append(f"published {source.published_at}")
        parts.append(f"retrieved {source.retrieved_at:%Y-%m-%d %H:%M} UTC")
        label = escape(" · ".join(p for p in parts if p))
        out.append(f"{refs[source.id]}. {label} {_url(source.source_url)}")
    return "\n\n".join(out).replace("|\n\n|", "|\n|") + "\n"


def _latin(text: str) -> str:
    for old, new in (
        ("’", "'"),
        ("‘", "'"),
        ("“", '"'),
        ("”", '"'),
        ("—", "-"),
        ("–", "-"),
        ("−", "-"),
        ("…", "..."),
        ("•", "-"),
    ):
        text = text.replace(old, new)
    return text.encode("latin-1", "replace").decode("latin-1")


def pdf(report: Report) -> bytes:
    """Plain-text layout of the Markdown report (core fonts, so non-Latin characters become '?')."""
    doc = FPDF()
    doc.set_creation_date(datetime.fromisoformat(report.analysis_date))
    doc.set_auto_page_break(True, margin=15)
    doc.add_page()
    for line in markdown(report).split("\n"):
        level = len(line) - len(line.lstrip("#"))
        if line.startswith("|---"):
            continue
        text = re.sub(r"\\(.)", r"\1", line.lstrip("#> ")).replace("_(", "(").replace(")_", ")")
        if line.startswith("|"):
            text = " | ".join(c.strip() for c in text.strip("|").split(" | "))
        if not text.strip():
            doc.ln(1.5)
            continue
        size = {1: 16, 2: 13, 3: 11}.get(level, 7.5 if line.startswith("|") else 9.5)
        doc.set_font("Helvetica", "B" if level else "", size)
        doc.multi_cell(
            0,
            size * 0.48,
            _latin(text.replace("**", "")),
            new_x="LMARGIN",
            new_y="NEXT",
            wrapmode=WrapMode.CHAR if " " not in text else WrapMode.WORD,
        )
    return bytes(doc.output())
