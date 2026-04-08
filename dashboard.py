"""
Step 6: Metrics Dashboard
Visualizes evaluation results from eval_report.json.
Run: streamlit run dashboard.py
"""

import streamlit as st
import json
import os
import pandas as pd

st.set_page_config(page_title="Eval Dashboard", page_icon="📊", layout="wide")

st.markdown("""
<style>
    .metric-card {
        background: linear-gradient(135deg, #f8f9fa, #e9ecef);
        border-radius: 12px;
        padding: 20px;
        text-align: center;
        border: 1px solid #dee2e6;
    }
    .metric-value {
        font-size: 2.5rem;
        font-weight: 800;
        color: #1a1a2e;
    }
    .metric-label {
        font-size: 0.85rem;
        color: #6c757d;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    .pass { color: #22c55e; }
    .warn { color: #f59e0b; }
    .fail { color: #ef4444; }
</style>
""", unsafe_allow_html=True)

st.title("📊 Prompt Engineering — Evaluation Dashboard")

REPORT_PATH = "eval_report.json"

if not os.path.exists(REPORT_PATH):
    st.warning("No evaluation report found. Run `python evaluate.py` first to generate results.")
    st.stop()

with open(REPORT_PATH) as f:
    report = json.load(f)

st.caption(f"Report generated: {report['timestamp']}")

# ---------------------------------------------------------------------------
# Top-level metrics
# ---------------------------------------------------------------------------
st.markdown("### Key Metrics")

def color_class(val, good=80, warn=60):
    if val >= good: return "pass"
    if val >= warn: return "warn"
    return "fail"

col1, col2, col3, col4, col5 = st.columns(5)

with col1:
    c = color_class(report["sql_execution_rate"])
    st.markdown(f"""<div class="metric-card">
        <div class="metric-value {c}">{report['sql_execution_rate']}%</div>
        <div class="metric-label">SQL Execution Rate</div>
    </div>""", unsafe_allow_html=True)

with col2:
    c = color_class(report["sql_correctness_rate"])
    st.markdown(f"""<div class="metric-card">
        <div class="metric-value {c}">{report['sql_correctness_rate']}%</div>
        <div class="metric-label">Result Correctness</div>
    </div>""", unsafe_allow_html=True)

with col3:
    c = color_class(report["faithfulness_rate"])
    st.markdown(f"""<div class="metric-card">
        <div class="metric-value {c}">{report['faithfulness_rate']}%</div>
        <div class="metric-label">Answer Faithfulness</div>
    </div>""", unsafe_allow_html=True)

with col4:
    c = color_class(report["self_correction_rate"])
    st.markdown(f"""<div class="metric-card">
        <div class="metric-value {c}">{report['self_correction_rate']}%</div>
        <div class="metric-label">Self-Correction Rate</div>
    </div>""", unsafe_allow_html=True)

with col5:
    st.markdown(f"""<div class="metric-card">
        <div class="metric-value">{report['avg_latency']}s</div>
        <div class="metric-label">Avg Latency</div>
    </div>""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Strategy comparison
# ---------------------------------------------------------------------------
if len(report.get("strategy_scores", {})) > 1:
    st.markdown("---")
    st.markdown("### Strategy Comparison")

    strategies = report["strategy_scores"]
    comparison_data = []
    for name, scores in strategies.items():
        comparison_data.append({
            "Strategy": name.replace("_", " ").title(),
            "Execution %": scores["execution_rate"],
            "Correctness %": scores["correctness_rate"],
            "Faithfulness %": scores["faithfulness_rate"],
            "Avg Latency (s)": scores["avg_latency"],
        })

    df_compare = pd.DataFrame(comparison_data)
    st.dataframe(df_compare, use_container_width=True, hide_index=True)

    # Bar charts
    col_a, col_b = st.columns(2)
    with col_a:
        chart_data = df_compare.set_index("Strategy")[["Execution %", "Correctness %", "Faithfulness %"]]
        st.bar_chart(chart_data)
        st.caption("Accuracy metrics by strategy")

    with col_b:
        latency_data = df_compare.set_index("Strategy")[["Avg Latency (s)"]]
        st.bar_chart(latency_data)
        st.caption("Latency by strategy")

# ---------------------------------------------------------------------------
# Individual test results
# ---------------------------------------------------------------------------
st.markdown("---")
st.markdown("### Individual Test Results")

results = report.get("results", [])
if results:
    df_results = pd.DataFrame(results)
    display_cols = ["question", "category", "strategy", "sql_executed", "result_correct",
                    "answer_faithful", "latency_seconds", "sql_error"]
    available_cols = [c for c in display_cols if c in df_results.columns]
    df_display = df_results[available_cols].copy()

    # Rename for readability
    df_display.columns = [c.replace("_", " ").title() for c in df_display.columns]

    st.dataframe(df_display, use_container_width=True, hide_index=True)

    # Failures breakdown
    failed = df_results[~df_results["result_correct"]]
    if len(failed) > 0:
        st.markdown(f"### ❌ Failed Tests ({len(failed)})")
        for _, row in failed.iterrows():
            with st.expander(f"[{row['strategy']}] {row['question'][:70]}..."):
                st.markdown(f"**SQL Generated:** `{row['sql_generated']}`")
                st.markdown(f"**Error:** {row.get('sql_error', 'N/A')}")
                st.markdown(f"**Answer:** {row.get('answer', 'N/A')}")

# ---------------------------------------------------------------------------
# Interpretation guide
# ---------------------------------------------------------------------------
st.markdown("---")
st.markdown("### 📖 Metrics Interpretation Guide")

st.markdown("""
| Metric | What It Measures | Target | Why It Matters |
|--------|-----------------|--------|----------------|
| **SQL Execution Rate** | % of generated SQL that runs without errors | >90% | Basic prompt reliability |
| **Result Correctness** | % of queries returning the right answer | >80% | Prompt accuracy |
| **Answer Faithfulness** | % of synthesized answers matching SQL results | >85% | No hallucinated numbers |
| **Self-Correction Rate** | % of failed SQL fixed by retry prompt | >50% | Error recovery capability |
| **Avg Latency** | Seconds per end-to-end query | <5s | User experience |
""")

st.markdown("""
**Strategy Comparison Insights:**
- **Few-shot vs Zero-shot gap** — shows the value of example pairs in prompts
- **Chain-of-thought** — should score higher on complex queries but with more latency
- A large gap between few-shot and zero-shot proves prompt engineering impact
""")
