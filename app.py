"""
Step 4: Streamlit Chatbot UI
A clean, interactive chatbot interface for querying the finance database
using natural language.
"""

import streamlit as st
import os
from engine import FinanceQueryEngine

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Finance Query Assistant",
    page_icon="💰",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Custom CSS
# ---------------------------------------------------------------------------
st.markdown("""
<style>
    .main-header {
        font-size: 2rem;
        font-weight: 700;
        color: #1a1a2e;
        margin-bottom: 0.2rem;
    }
    .sub-header {
        font-size: 1rem;
        color: #6c757d;
        margin-bottom: 1.5rem;
    }
    .sql-box {
        background-color: #1e1e2e;
        color: #cdd6f4;
        padding: 12px 16px;
        border-radius: 8px;
        font-family: 'Courier New', monospace;
        font-size: 0.85rem;
        margin: 8px 0;
        white-space: pre-wrap;
        word-wrap: break-word;
    }
    .step-badge {
        background-color: #e8f4f8;
        color: #0077b6;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 0.75rem;
        font-weight: 600;
        display: inline-block;
        margin-bottom: 4px;
    }
    .insight-box {
        background-color: #f0fdf4;
        border-left: 4px solid #22c55e;
        padding: 12px 16px;
        border-radius: 0 8px 8px 0;
        margin: 8px 0;
    }
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### ⚙️ Settings")
    api_key = st.text_input(
        "Anthropic API Key",
        type="password",
        value=os.getenv("ANTHROPIC_API_KEY", ""),
        help="Your Claude API key. Set ANTHROPIC_API_KEY env var to auto-fill.",
    )
    show_sql = st.toggle("Show SQL queries", value=True)
    explain_mode = st.toggle("Explain SQL queries", value=False)

    st.markdown("---")
    st.markdown("### 📋 Example Questions")
    examples = [
        "How many invoices are overdue?",
        "Which vendor has the most disputes?",
        "What's the total pending amount?",
        "Show me the top 5 vendors by total invoice amount",
        "What percentage of invoices were paid late?",
        "Compare overdue amounts by vendor category",
        "Which payment method is used most?",
        "What's the trend of disputes over the last 6 months?",
    ]
    for ex in examples:
        if st.button(ex, use_container_width=True):
            st.session_state["prefill"] = ex

    st.markdown("---")
    st.markdown("### 📊 Database Info")
    st.markdown("""
    **Tables:** vendors, invoices, payments, disputes

    **Statuses:**
    - Invoices: paid, pending, overdue
    - Disputes: open, resolved, escalated
    - Payments: ACH, wire, check, credit_card
    """)

# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------
st.markdown('<div class="main-header">💰 Finance Query Assistant</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="sub-header">Ask questions about invoices, vendors, payments & disputes in plain English.</div>',
    unsafe_allow_html=True,
)

# Session state for chat history
if "messages" not in st.session_state:
    st.session_state.messages = []

# Display chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"], unsafe_allow_html=True)

# Check for prefilled question from sidebar
prefill = st.session_state.pop("prefill", None)

# Chat input
question = st.chat_input("Ask a question about your finance data...") or prefill

if question:
    # Show user message
    with st.chat_message("user"):
        st.markdown(question)
    st.session_state.messages.append({"role": "user", "content": question})

    if not api_key:
        with st.chat_message("assistant"):
            st.error("Please enter your Anthropic API key in the sidebar.")
        st.stop()

    # Process query
    engine = FinanceQueryEngine(api_key=api_key)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                result = engine.ask(question, explain=explain_mode)
            except Exception as e:
                st.error(f"Error: {e}")
                st.stop()

        # ---- Render response based on type ----
        if result["type"] == "simple":
            # Answer
            st.markdown(f'<div class="insight-box">{result["answer"]}</div>', unsafe_allow_html=True)

            # SQL
            if show_sql:
                with st.expander("🔍 SQL Query", expanded=False):
                    st.markdown(f'<div class="sql-box">{result["sql"]}</div>', unsafe_allow_html=True)

            # Raw results
            if result.get("columns") and result["columns"] != ["error"]:
                with st.expander("📊 Raw Results", expanded=False):
                    import pandas as pd
                    df = pd.DataFrame(result["rows"], columns=result["columns"])
                    st.dataframe(df, use_container_width=True)

            # Explanation
            if result.get("explanation"):
                with st.expander("📖 Query Explanation", expanded=False):
                    st.markdown(result["explanation"])

            response_content = result["answer"]

        elif result["type"] == "multi_step":
            st.markdown(f'<div class="step-badge">Multi-step analysis</div>', unsafe_allow_html=True)

            # Final answer
            st.markdown(f'<div class="insight-box">{result["answer"]}</div>', unsafe_allow_html=True)

            # Individual steps
            if show_sql:
                for i, step in enumerate(result["steps"], 1):
                    with st.expander(f"Step {i}: {step['sub_question']}", expanded=False):
                        st.markdown(f'<div class="sql-box">{step["sql"]}</div>', unsafe_allow_html=True)
                        if step["columns"] and step["columns"] != ["error"]:
                            import pandas as pd
                            df = pd.DataFrame(step["rows"], columns=step["columns"])
                            st.dataframe(df, use_container_width=True)

            response_content = result["answer"]

        st.session_state.messages.append({"role": "assistant", "content": response_content})
