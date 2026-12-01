"""Streamlit entry point for the enterprise knowledge application."""

import streamlit as st

from enterprise_rag.agent import Answer
from enterprise_rag.config import Settings
from enterprise_rag.runtime import build_agent
from enterprise_rag.telemetry import configure_logging

SAMPLES = {
    "Runbook": "How do I replay a stalled Atlas ingestion?",
    "Operational metric": "How many Atlas incidents were recorded in January 2026?",
    "Combined evidence": "What was total Atlas downtime and how do I replay stalled Atlas ingestion?",
}


@st.cache_resource
def get_agent(settings: Settings):
    return build_agent(settings)


def render_answer(answer: Answer) -> None:
    if answer.status == "unavailable":
        st.error("The knowledge source is temporarily unavailable.")
    elif answer.status in {"abstained", "blocked"}:
        st.info(answer.text)
    else:
        st.text(answer.text)
    for citation in answer.citations:
        label = f"[{citation.id}] {citation.path} · v{citation.version}"
        with st.expander(label):
            st.caption(citation.locator)
            st.text(citation.text)
    uncited = [source for source in answer.retrieved if source not in answer.citations]
    if uncited:
        with st.expander("Other eligible document excerpts"):
            for source in uncited:
                st.text(f"{source.path} · v{source.version} · {source.locator}")
                st.text(source.text)
    with st.expander("Request diagnostics"):
        st.json(
            {
                "Status": answer.status,
                "Route": answer.intent,
                "Latency (ms)": answer.latency_ms,
                "Tool calls": answer.tool_calls,
                "Model tokens": answer.model_tokens,
                "Composition": answer.composition,
                "Request ID": answer.request_id,
            },
            expanded=True,
        )


def main() -> None:
    st.set_page_config(page_title="Northstar Operations", page_icon="🧭", layout="centered")
    configure_logging()
    st.title("Northstar Operations")
    st.caption("Search runbooks, investigate incidents and query operational metrics.")
    try:
        settings = Settings.from_env()
        if settings.mode == "local" and not settings.state.is_file():
            st.info("Load the demo data to start asking questions.")
            st.code(
                "uv run enterprise-rag generate\nuv run enterprise-rag ingest",
                language="powershell",
            )
            return
        agent = get_agent(settings)
    except Exception:
        st.error("The application could not start. Check the configured data and authentication.")
        return

    selected = None
    with st.sidebar:
        st.header("Knowledge sources")
        st.caption(f"{'Local lakehouse' if settings.mode == 'local' else 'Databricks lakehouse'}")
        st.write("Synthetic runbooks, incidents, telemetry and asset inventory.")
        st.subheader("Try a question")
        for label, question in SAMPLES.items():
            if st.button(label, width="stretch"):
                selected = question
        if st.button("Clear conversation", width="stretch"):
            st.session_state.messages = []
    messages = st.session_state.setdefault("messages", [])
    for question, answer in messages:
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"):
            render_answer(answer)

    question = st.chat_input("Ask about Northstar operations", max_chars=2000) or selected
    if question:
        with st.chat_message("user"):
            st.text(question)
        with st.chat_message("assistant"), st.spinner("Checking the knowledge sources…"):
            answer = agent.ask(question)
            render_answer(answer)
        messages.append((question, answer))
        st.session_state.messages = messages[-12:]


if __name__ == "__main__":
    main()
