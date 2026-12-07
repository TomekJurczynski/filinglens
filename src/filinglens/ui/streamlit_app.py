"""Streamlit UI: a thin client of the API (docs/03, chapter 9). Run with `make ui`."""

import time
from pathlib import Path
from typing import Any

import streamlit as st

from filinglens.config import get_settings
from filinglens.evals.compare import (
    ComparisonError,
    compare,
    list_results,
    load_result,
)
from filinglens.evals.compare import markdown as comparison_markdown
from filinglens.ui.api_client import ApiClient, ApiProblem, wait_for_job
from filinglens.ui.view import (
    DISCLAIMER,
    INSUFFICIENT_TITLE,
    MODES,
    by_severity,
    periods_line,
    problem_text,
    report_line,
    run_line,
)


def get_client() -> ApiClient:
    """One client per session; tests put their own into `st.session_state["api_client"]`."""
    if "api_client" not in st.session_state:
        settings = get_settings()
        st.session_state["api_client"] = ApiClient(settings.api_base_url, settings.api_key)
    client: ApiClient = st.session_state["api_client"]
    return client


def show_problem(problem: ApiProblem) -> None:
    st.error(problem_text(problem.message, problem.request_id))


def companies_tab(client: ApiClient) -> None:
    st.subheader("Companies")
    try:
        companies = client.companies()
    except ApiProblem as problem:
        if problem.code == "not_ready" and problem.status == 503:
            st.info(f"{problem.message} You can upload the first filing below.")
        else:
            show_problem(problem)
        companies = []
    if companies:
        st.dataframe(
            [
                {
                    "Ticker": c["ticker"],
                    "Company": c["name"].title(),
                    "Documents": ", ".join(c["documents"]),
                    "Chunks": c["chunks"],
                    "Index version": c["index_version"],
                }
                for c in companies
            ],
            hide_index=True,
            width="stretch",
        )
    st.subheader("Upload a filing")
    with st.form("upload", clear_on_submit=False):
        file = st.file_uploader("HTML filing from EDGAR or a PDF", type=["html", "htm", "pdf"])
        columns = st.columns(3)
        ticker = columns[0].text_input("Ticker", placeholder="AAPL", max_chars=6)
        form = columns[1].selectbox("Form", ["10-K", "10-Q"])
        year = columns[2].number_input("Fiscal year", 1990, 2100, 2025, step=1)
        submitted = st.form_submit_button("Upload and index")
    if submitted:
        upload(client, file, ticker.strip(), form, int(year))


def upload(client: ApiClient, file: Any, ticker: str, form: str, year: int) -> None:
    if file is None or not ticker:
        st.warning("Choose a file and enter the ticker.")
        return
    media = "application/pdf" if file.name.lower().endswith(".pdf") else "text/html"
    try:
        job_id = client.upload(file.getvalue(), file.name, media, ticker, form, year)
        with st.status(f"Indexing {file.name}...", expanded=True) as status:
            job = wait_for_job(
                client,
                job_id,
                sleep=time.sleep,
                on_status=lambda j: status.update(label=f"{file.name}: {j['status']}"),
            )
            if job["status"] == "done":
                status.update(label=f"{job['doc_id']}: {job['chunks']} chunks", state="complete")
            else:
                status.update(label=f"{file.name}: failed", state="error")
    except ApiProblem as problem:
        show_problem(problem)
        return
    if job["status"] == "done":
        st.success(f"Indexed {job['doc_id']} ({job['chunks']} chunks). You can ask questions now.")
    else:
        st.error(f"Indexing failed: {job['error']}")


def questions_tab(client: ApiClient) -> None:
    st.subheader("Ask a question")
    try:
        companies = client.companies()
    except ApiProblem as problem:
        show_problem(problem)
        return
    if not companies:
        st.info("No filings yet. Upload one on the Companies tab.")
        return
    columns = st.columns([1, 2])
    ticker = columns[0].selectbox("Company", [c["ticker"] for c in companies])
    mode = columns[1].selectbox("Retrieval", list(MODES), format_func=MODES.__getitem__)
    question = st.text_area("Question", placeholder="What are the main supply chain risks?")
    if st.button("Ask", type="primary"):
        if len(question.strip()) < 5:
            st.warning("Write a question of at least 5 characters.")
            return
        try:
            with st.spinner("Searching the filings..."):
                result = client.ask(ticker, question.strip(), mode)
        except ApiProblem as problem:
            show_problem(problem)
            return
        st.session_state["last_answer"] = result
    if "last_answer" in st.session_state:
        show_answer(client, st.session_state["last_answer"])


def full_excerpt(client: ApiClient, chunk_id: str, scope: str = "") -> None:
    """A button inside the citation that loads the whole chunk (GET /chunks/{id}).

    `scope` keeps the widget keys apart when one chunk is cited in several places."""
    key = f"chunk_{scope}{chunk_id}"
    if st.button("Show full excerpt", key=f"btn_{scope}{chunk_id}"):
        try:
            st.session_state[key] = client.chunk(chunk_id)["text"]
        except ApiProblem as problem:
            show_problem(problem)
    if key in st.session_state:
        st.text(st.session_state[key])


def show_answer(client: ApiClient, result: Any) -> None:
    answer, meta = result.body["answer"], result.body["meta"]
    if answer["insufficient_evidence"]:
        st.warning(f"**{INSUFFICIENT_TITLE}.** {answer['answer']}")
    else:
        st.markdown(answer["answer"])
    line = periods_line(answer.get("periods", []))
    if line:
        st.caption(line)
    for i, citation in enumerate(answer["citations"], start=1):
        with st.expander(f"[{i}] {citation['source_label']}"):
            st.markdown(f"> {citation['quote']}")
            st.caption(f"chunk {citation['chunk_id']}")
            full_excerpt(client, citation["chunk_id"])
    st.caption(run_line(meta, result.cost_usd))


def show_findings(client: ApiClient, title: str, findings: list[Any], prefix: str) -> None:
    st.subheader(title)
    if not findings:
        st.caption("No findings with valid citations.")
    for level, group in by_severity(findings):
        st.markdown(f"**{level}**")
        for n, finding in enumerate(group):
            with st.expander(finding["title"]):
                st.markdown(finding["explanation"])
                for i, citation in enumerate(finding["citations"], start=1):
                    st.markdown(f"> {citation['quote']}")
                    st.caption(f"[{i}] {citation['source_label']} (chunk {citation['chunk_id']})")
                    full_excerpt(client, citation["chunk_id"], scope=f"{prefix}{level}{n}.{i}.")


def report_tab(client: ApiClient) -> None:
    st.subheader("Due diligence report")
    st.caption("Eight fixed areas, one search each; every finding carries a checked citation.")
    try:
        companies = client.companies()
    except ApiProblem as problem:
        show_problem(problem)
        return
    if not companies:
        st.info("No filings yet. Upload one on the Companies tab.")
        return
    ticker = st.selectbox("Company", [c["ticker"] for c in companies], key="report_ticker")
    if st.button("Generate report", type="primary"):
        try:
            with st.spinner("Reading the filings area by area..."):
                st.session_state["last_report"] = client.report(ticker)
        except ApiProblem as problem:
            show_problem(problem)
            return
    if "last_report" in st.session_state:
        result = st.session_state["last_report"]
        report, meta = result.body["report"], result.body["meta"]
        st.markdown(report["executive_summary"])
        line = periods_line(report.get("periods", []))
        if line:
            st.caption(line)
        show_findings(client, "Risks", report["risks"], "r")
        show_findings(client, "Growth opportunities", report["growth_opportunities"], "g")
        st.caption(report_line(report, meta, result.cost_usd))


def compare_tab(client: ApiClient) -> None:
    st.subheader("Compare two companies")
    st.caption("One aspect, evidence searched per company; every finding cites its own company.")
    try:
        tickers = [c["ticker"] for c in client.companies()]
    except ApiProblem as problem:
        show_problem(problem)
        return
    if len(tickers) < 2:
        st.info("Need two companies. Upload filings on the Companies tab.")
        return
    columns = st.columns(2)
    first = columns[0].selectbox("First company", tickers, index=0, key="cmp_a")
    second = columns[1].selectbox("Second company", tickers, index=1, key="cmp_b")
    aspect = st.text_input(
        "Aspect", placeholder="geographic concentration of sales", key="cmp_aspect"
    )
    if st.button("Compare", type="primary"):
        try:
            with st.spinner("Comparing..."):
                st.session_state["last_compare"] = client.compare([first, second], aspect)
        except ApiProblem as problem:
            show_problem(problem)
            return
    if "last_compare" in st.session_state:
        result = st.session_state["last_compare"]
        body = result.body
        st.markdown(body["summary"])
        line = periods_line(body.get("periods", []))
        if line:
            st.caption(line)
        for company, findings in body["per_company"].items():
            show_findings(client, company.title(), findings, f"c{company}")
        st.caption(run_line(body["meta"], result.cost_usd))


def evaluation_tab() -> None:
    """Compare two evaluation runs from evals/results/ (files, no API call)."""
    st.subheader("Evaluation runs")
    folder = Path(st.session_state.get("results_dir", "evals/results"))
    files = list_results(folder)
    if len(files) < 2:
        st.info(f"Need at least two result files in {folder}. Run `make eval` first.")
        return
    columns = st.columns(2)
    base = columns[0].selectbox("Base run", files, index=1, format_func=lambda p: p.name)
    new = columns[1].selectbox("New run", files, index=0, format_func=lambda p: p.name)
    try:
        comparison = compare(load_result(base), load_result(new))
    except ComparisonError as error:
        st.warning(str(error))
        return
    st.markdown(comparison_markdown(comparison))


def main() -> None:
    st.set_page_config(page_title="FilingLens", page_icon=None, layout="wide")
    st.title("FilingLens")
    st.caption("Due diligence questions over 10-K filings, with citations checked by code.")
    client = get_client()
    companies, questions, reports, comparison, evaluation = st.tabs(
        ["Companies", "Questions", "Report", "Compare", "Evaluation"]
    )
    with companies:
        companies_tab(client)
    with questions:
        questions_tab(client)
    with reports:
        report_tab(client)
    with comparison:
        compare_tab(client)
    with evaluation:
        evaluation_tab()
    st.divider()
    st.caption(DISCLAIMER)


main()
