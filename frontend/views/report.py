import streamlit as st

from backend.core.security import escape_markdown as esc
from backend.schemas.report import TITLES
from frontend.components import report_view, theme
from frontend.utils import api_client

theme.header("AI Research Report", "Evidence-backed synthesis with sources")


def render(analysis_id: str) -> None:
    report = report_view.load(analysis_id)
    if report is None:
        st.info("This analysis has no report.")
        return
    refs = {s.id: i for i, s in enumerate(report.sources, 1)}
    title, md_button, pdf_button = st.columns([4, 1, 1], vertical_alignment="bottom")
    title.subheader(f"{report.company_name} ({report.ticker})")
    name = f"{report.ticker}-{report.analysis_date}"
    md_button.download_button("Markdown", api_client.export(analysis_id, "md"), f"{name}.md", width="stretch")
    pdf_button.download_button("PDF", api_client.export(analysis_id, "pdf"), f"{name}.pdf", width="stretch")
    st.caption(f"{report.analysis_date} · depth {report.depth} · model {report.llm}")
    st.caption(f"Analysis period: {report.analysis_period} · data retrieved {report.data_retrieved}")
    st.caption(report.disclaimer)

    def section(key: str) -> None:
        st.markdown(f"#### {TITLES[key]}")
        if key in report.warnings:
            st.warning(esc(report.warnings[key]), icon=":material/help:")
        if key in report.notes:
            st.caption(report.notes[key])
        report_view.statements(report.sections.get(key, []), refs)

    company, performance, risks, bullbear, gaps, sources = st.tabs(
        ["Company", "Performance", "Risks", "Perspectives", "Limitations", "Sources"]
    )
    with company:
        section("company_overview")
        section("business_model")
        for item in report.research.news:
            st.markdown(
                f"- {item['published']} · {esc(item['publisher'])}: {esc(item['headline'])} "
                f"\\[{refs.get(item['source_id'], '?')}\\]"
            )
    with performance:
        section("revenue_profitability")
        section("financial_health")
        section("market_performance")
    with risks:
        st.markdown(f"#### {TITLES['risk_assessment']}")
        if "risk_assessment" in report.warnings:
            st.warning(esc(report.warnings["risk_assessment"]), icon=":material/help:")
        color = {"High": "red", "Medium": "orange", "Low": "gray"}
        for r in report.risk.risks:
            with st.expander(f":{color[r.severity]}[{r.severity}] · {esc(r.title)} · {r.basis}"):
                st.markdown(esc(r.description))
                st.markdown(f"**Category:** {esc(r.category)}")
                st.markdown(
                    f"**Evidence:** {esc(r.evidence)} "
                    + " ".join(f"\\[{refs[i]}\\]" for i in r.source_ids if i in refs)
                )
                st.markdown(f"**Potential impact:** {esc(r.impact)}")
    with bullbear:
        section("key_findings")
        left, right = st.columns(2)
        with left:
            section("bull_perspective")
        with right:
            section("bear_perspective")
        st.markdown("#### Metrics to monitor")
        for measure in report.metrics_to_monitor:
            st.markdown(f"- {esc(measure)}")
    with gaps:
        st.markdown("#### Data limitations")
        for gap in report.missing_data:
            st.markdown(f"- {esc(gap)}")
        critique = report.critique
        st.markdown("#### Verification")
        st.markdown(
            f"{critique.checked} synthesis claims checked, {len(critique.removed)} AI statements "
            f"removed, {critique.revisions} revision(s). Model review: {esc(critique.model_review)}."
        )
        for dropped in critique.removed:
            st.caption(dropped.replace("$", "\\$"))
    with sources:
        for source in report.sources:
            label = " · ".join(p for p in (source.provider, source.data_type, source.data_period) if p)
            link = (
                f" [open]({source.source_url.replace(' ', '%20').replace(')', '%29')})"
                if source.source_url.startswith(("https://", "http://"))
                else ""
            )
            published = f" · published {source.published_at}" if source.published_at else ""
            st.markdown(
                f"{refs[source.id]}. {esc(label)}{published} · retrieved "
                f"{source.retrieved_at:%Y-%m-%d %H:%M} UTC{link}"
            )


try:
    if selected := report_view.pick_analysis():
        render(selected)
except api_client.ApiError as exc:
    st.error(str(exc))
