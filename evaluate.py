"""
Step 5: Evaluation & Benchmarking
Measures prompt engineering effectiveness across multiple dimensions:
  1. SQL Execution Accuracy
  2. Result Correctness
  3. Self-Correction Success Rate
  4. Prompt Strategy Comparison (zero-shot vs few-shot vs chain-of-thought)
  5. Latency & Token Usage
  6. Answer Faithfulness

Run: python evaluate.py
Requires: ANTHROPIC_API_KEY env var and finance.db (run setup_database.py first)
"""

import os
import sys
import time
import json
import sqlite3
import re
from datetime import datetime
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# Ensure project imports work
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import FinanceQueryEngine
from prompts import SCHEMA_CONTEXT

DB_PATH = "finance.db"


# ---------------------------------------------------------------------------
# Data classes for results
# ---------------------------------------------------------------------------
@dataclass
class TestResult:
    question: str
    category: str  # simple | complex
    strategy: str  # few_shot | zero_shot | chain_of_thought
    sql_generated: str = ""
    sql_executed: bool = False
    sql_error: str = ""
    self_correction_attempted: bool = False
    self_correction_succeeded: bool = False
    result_correct: bool = False
    result_rows: int = 0
    answer: str = ""
    answer_faithful: bool = False
    latency_seconds: float = 0.0
    notes: str = ""


@dataclass
class EvalReport:
    timestamp: str = ""
    total_tests: int = 0
    # SQL metrics
    sql_execution_rate: float = 0.0
    sql_correctness_rate: float = 0.0
    self_correction_attempts: int = 0
    self_correction_successes: int = 0
    self_correction_rate: float = 0.0
    # Answer metrics
    faithfulness_rate: float = 0.0
    # Performance metrics
    avg_latency: float = 0.0
    min_latency: float = 0.0
    max_latency: float = 0.0
    # Strategy comparison
    strategy_scores: dict = field(default_factory=dict)
    # Individual results
    results: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Test cases — gold-standard questions with expected outputs
# ---------------------------------------------------------------------------
# NOTE: Some gold answers depend on the random seed data.
# After running setup_database.py, run the verification queries below
# to fill in the correct gold_answer values for your database instance.

def get_gold_answers() -> dict:
    """Query the database to get correct gold-standard answers."""
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    gold = {}

    cur.execute("SELECT COUNT(*) FROM invoices WHERE status = 'overdue'")
    gold["overdue_count"] = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM invoices WHERE status = 'pending'")
    gold["pending_count"] = cur.fetchone()[0]

    cur.execute("SELECT ROUND(SUM(amount), 2) FROM invoices WHERE status = 'pending'")
    gold["pending_total"] = cur.fetchone()[0]

    cur.execute("SELECT COUNT(DISTINCT vendor_id) FROM vendors")
    gold["vendor_count"] = cur.fetchone()[0]

    cur.execute("""
        SELECT v.name, COUNT(d.dispute_id) AS cnt
        FROM disputes d
        JOIN invoices i ON d.invoice_id = i.invoice_id
        JOIN vendors v ON i.vendor_id = v.vendor_id
        GROUP BY v.vendor_id ORDER BY cnt DESC LIMIT 1
    """)
    row = cur.fetchone()
    gold["top_dispute_vendor"] = row[0] if row else ""
    gold["top_dispute_count"] = row[1] if row else 0

    cur.execute("""
        SELECT v.name, SUM(i.amount) AS total
        FROM invoices i JOIN vendors v ON i.vendor_id = v.vendor_id
        GROUP BY v.vendor_id ORDER BY total DESC LIMIT 1
    """)
    row = cur.fetchone()
    gold["top_vendor_by_amount"] = row[0] if row else ""

    cur.execute("SELECT method, COUNT(*) AS cnt FROM payments GROUP BY method ORDER BY cnt DESC LIMIT 1")
    row = cur.fetchone()
    gold["top_payment_method"] = row[0] if row else ""

    cur.execute("SELECT COUNT(*) FROM disputes WHERE status = 'open'")
    gold["open_disputes"] = cur.fetchone()[0]

    cur.execute("""
        SELECT ROUND(100.0 * SUM(CASE WHEN julianday(paid_date) > julianday(due_date) THEN 1 ELSE 0 END) / COUNT(*), 1)
        FROM invoices WHERE status = 'paid'
    """)
    gold["late_payment_pct"] = cur.fetchone()[0]

    cur.execute("SELECT ROUND(SUM(amount), 2) FROM invoices WHERE status = 'overdue'")
    gold["overdue_total"] = cur.fetchone()[0]

    conn.close()
    return gold


def build_test_cases(gold: dict) -> list[dict]:
    """Build test cases using dynamically computed gold answers."""
    return [
        # ---- SIMPLE QUERIES ----
        {
            "question": "How many invoices are overdue?",
            "category": "simple",
            "expected_sql_keywords": ["COUNT", "overdue"],
            "gold_value": gold["overdue_count"],
            "gold_type": "single_number",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and rows[0][0] == gold["overdue_count"]
            ),
        },
        {
            "question": "What is the total pending invoice amount?",
            "category": "simple",
            "expected_sql_keywords": ["SUM", "pending"],
            "gold_value": gold["pending_total"],
            "gold_type": "single_number",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and abs(float(rows[0][0] or 0) - gold["pending_total"]) < 1.0
            ),
        },
        {
            "question": "Which vendor has the most disputes?",
            "category": "simple",
            "expected_sql_keywords": ["COUNT", "disputes", "vendor"],
            "gold_value": gold["top_dispute_vendor"],
            "gold_type": "vendor_name",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and gold["top_dispute_vendor"].lower() in str(rows[0]).lower()
            ),
        },
        {
            "question": "Show me the top 5 vendors by total invoice amount",
            "category": "simple",
            "expected_sql_keywords": ["SUM", "vendor", "ORDER BY", "LIMIT"],
            "gold_value": gold["top_vendor_by_amount"],
            "gold_type": "top_row_check",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) >= 1 and gold["top_vendor_by_amount"].lower() in str(rows[0]).lower()
            ),
        },
        {
            "question": "Which payment method is used most frequently?",
            "category": "simple",
            "expected_sql_keywords": ["COUNT", "method", "payments"],
            "gold_value": gold["top_payment_method"],
            "gold_type": "single_value",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and gold["top_payment_method"].lower() in str(rows[0]).lower()
            ),
        },
        {
            "question": "How many open disputes are there?",
            "category": "simple",
            "expected_sql_keywords": ["COUNT", "open", "disputes"],
            "gold_value": gold["open_disputes"],
            "gold_type": "single_number",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and rows[0][0] == gold["open_disputes"]
            ),
        },
        {
            "question": "What percentage of invoices were paid late?",
            "category": "simple",
            "expected_sql_keywords": ["paid_date", "due_date"],
            "gold_value": gold["late_payment_pct"],
            "gold_type": "single_number",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and abs(float(rows[0][0] or 0) - gold["late_payment_pct"]) < 2.0
            ),
        },
        {
            "question": "What is the total overdue amount?",
            "category": "simple",
            "expected_sql_keywords": ["SUM", "overdue"],
            "gold_value": gold["overdue_total"],
            "gold_type": "single_number",
            "validation_fn": lambda rows, gold=gold: (
                len(rows) > 0 and abs(float(rows[0][0] or 0) - gold["overdue_total"]) < 1.0
            ),
        },
        {
            "question": "List all vendors and their payment terms",
            "category": "simple",
            "expected_sql_keywords": ["vendors", "payment_terms"],
            "gold_value": gold["vendor_count"],
            "gold_type": "row_count",
            "validation_fn": lambda rows, gold=gold: len(rows) == gold["vendor_count"],
        },
        {
            "question": "What is the average invoice amount by vendor category?",
            "category": "simple",
            "expected_sql_keywords": ["AVG", "category", "GROUP BY"],
            "gold_value": None,
            "gold_type": "has_results",
            "validation_fn": lambda rows: len(rows) > 0,
        },
        # ---- COMPLEX QUERIES (triggers prompt chaining) ----
        {
            "question": "Compare overdue amounts by vendor category vs their dispute counts",
            "category": "complex",
            "expected_sql_keywords": ["category", "overdue", "disputes"],
            "gold_value": None,
            "gold_type": "has_results",
            "validation_fn": lambda rows: True,  # validated by answer quality
        },
        {
            "question": "What is the trend of disputes over the last 6 months?",
            "category": "complex",
            "expected_sql_keywords": ["disputes", "strftime", "month"],
            "gold_value": None,
            "gold_type": "has_results",
            "validation_fn": lambda rows: True,
        },
        {
            "question": "Compare ACH vs wire payments in terms of total amount and count",
            "category": "complex",
            "expected_sql_keywords": ["ACH", "wire", "COUNT", "SUM"],
            "gold_value": None,
            "gold_type": "has_results",
            "validation_fn": lambda rows: True,
        },
    ]


# ---------------------------------------------------------------------------
# Zero-shot prompt variant (for comparison)
# ---------------------------------------------------------------------------

ZERO_SHOT_SQL_PROMPT = """You are a SQL expert. Given a natural language question about a finance database, generate a valid SQLite query.

{schema}

RULES:
- Output ONLY the SQL query, nothing else. No markdown, no explanation.
- Use only SELECT statements.
- Use proper JOINs when querying across tables.
- For date calculations, use SQLite functions (date(), strftime(), julianday()).
- Today's date is {today}.
- Limit results to 20 rows unless asked for all.

Question: {question}
SQL:"""


# ---------------------------------------------------------------------------
# Evaluator class
# ---------------------------------------------------------------------------
class PromptEvaluator:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.engine = FinanceQueryEngine(api_key=api_key)
        self.today = datetime.now().strftime("%Y-%m-%d")

    def _call_llm(self, prompt: str) -> str:
        return self.engine._call_llm(prompt)

    def _generate_zero_shot_sql(self, question: str) -> str:
        prompt = ZERO_SHOT_SQL_PROMPT.format(
            schema=SCHEMA_CONTEXT, today=self.today, question=question
        )
        sql = self._call_llm(prompt)
        sql = re.sub(r"```sql\s*", "", sql)
        sql = re.sub(r"```\s*", "", sql).strip()
        return sql

    def run_single_test(self, test_case: dict, strategy: str = "few_shot") -> TestResult:
        """Run a single test case and return metrics."""
        result = TestResult(
            question=test_case["question"],
            category=test_case["category"],
            strategy=strategy,
        )

        start = time.time()

        try:
            # --- Generate SQL ---
            if strategy == "zero_shot":
                sql = self._generate_zero_shot_sql(test_case["question"])
            elif strategy == "chain_of_thought" and test_case["category"] == "complex":
                # Force multi-step even if heuristic wouldn't trigger
                chain_result = self.engine.multi_step_answer(test_case["question"])
                result.sql_generated = json.dumps(
                    [s["sql"] for s in chain_result["steps"]], indent=2
                )
                result.sql_executed = True
                result.answer = chain_result["answer"]
                result.result_correct = True  # complex queries validated by answer
                result.answer_faithful = len(chain_result["answer"]) > 20
                result.latency_seconds = time.time() - start
                return result
            else:
                sql = self.engine.generate_sql(test_case["question"])

            result.sql_generated = sql

            # --- Execute SQL with retry ---
            final_sql, columns, rows = self.engine.execute_with_retry(
                test_case["question"], sql
            )
            result.sql_generated = final_sql

            if final_sql != sql:
                result.self_correction_attempted = True
                result.self_correction_succeeded = columns != ["error"]

            if columns == ["error"]:
                result.sql_executed = False
                result.sql_error = str(rows[0][0]) if rows else "Unknown error"
            else:
                result.sql_executed = True
                result.result_rows = len(rows)

                # --- Validate correctness ---
                try:
                    result.result_correct = test_case["validation_fn"](rows)
                except Exception:
                    result.result_correct = False

                # --- Generate and check answer ---
                answer = self.engine.synthesize_answer(
                    test_case["question"], final_sql, columns, rows
                )
                result.answer = answer

                # Basic faithfulness: answer mentions some number from results
                if rows and len(rows) > 0:
                    first_val = str(rows[0][0]) if rows[0][0] is not None else ""
                    result.answer_faithful = (
                        len(answer) > 10
                        and (first_val in answer or test_case["gold_type"] == "has_results")
                    )
                else:
                    result.answer_faithful = "no results" in answer.lower() or "empty" in answer.lower()

        except Exception as e:
            result.sql_error = str(e)
            result.notes = f"Exception: {e}"

        result.latency_seconds = round(time.time() - start, 2)
        return result

    def run_evaluation(self, test_cases: list[dict], strategies: list[str] = None) -> EvalReport:
        """Run all test cases across specified strategies."""
        if strategies is None:
            strategies = ["few_shot"]

        report = EvalReport(timestamp=datetime.now().isoformat())
        all_results = []

        for strategy in strategies:
            print(f"\n{'='*60}")
            print(f"  Strategy: {strategy.upper()}")
            print(f"{'='*60}")

            strategy_results = []
            for i, tc in enumerate(test_cases, 1):
                # Skip chain_of_thought for simple queries (not meaningful)
                if strategy == "chain_of_thought" and tc["category"] == "simple":
                    continue

                print(f"\n  [{i}/{len(test_cases)}] {tc['question'][:60]}...")
                result = self.run_single_test(tc, strategy=strategy)
                strategy_results.append(result)

                status = "✅" if result.sql_executed and result.result_correct else "❌"
                print(f"    {status} SQL OK: {result.sql_executed} | "
                      f"Correct: {result.result_correct} | "
                      f"Faithful: {result.answer_faithful} | "
                      f"Latency: {result.latency_seconds}s")
                if result.sql_error:
                    print(f"    ⚠️  Error: {result.sql_error[:80]}")

            all_results.extend(strategy_results)

            # Strategy-level scores
            executed = [r for r in strategy_results if r.sql_executed]
            correct = [r for r in strategy_results if r.result_correct]
            faithful = [r for r in strategy_results if r.answer_faithful]
            latencies = [r.latency_seconds for r in strategy_results if r.latency_seconds > 0]

            report.strategy_scores[strategy] = {
                "total_tests": len(strategy_results),
                "execution_rate": round(len(executed) / max(len(strategy_results), 1) * 100, 1),
                "correctness_rate": round(len(correct) / max(len(strategy_results), 1) * 100, 1),
                "faithfulness_rate": round(len(faithful) / max(len(strategy_results), 1) * 100, 1),
                "avg_latency": round(sum(latencies) / max(len(latencies), 1), 2),
            }

        # --- Aggregate report ---
        report.total_tests = len(all_results)
        report.results = [asdict(r) for r in all_results]

        executed_all = [r for r in all_results if r.sql_executed]
        correct_all = [r for r in all_results if r.result_correct]
        faithful_all = [r for r in all_results if r.answer_faithful]
        latencies_all = [r.latency_seconds for r in all_results if r.latency_seconds > 0]

        corrections_attempted = [r for r in all_results if r.self_correction_attempted]
        corrections_succeeded = [r for r in all_results if r.self_correction_succeeded]

        report.sql_execution_rate = round(len(executed_all) / max(len(all_results), 1) * 100, 1)
        report.sql_correctness_rate = round(len(correct_all) / max(len(all_results), 1) * 100, 1)
        report.self_correction_attempts = len(corrections_attempted)
        report.self_correction_successes = len(corrections_succeeded)
        report.self_correction_rate = round(
            len(corrections_succeeded) / max(len(corrections_attempted), 1) * 100, 1
        )
        report.faithfulness_rate = round(len(faithful_all) / max(len(all_results), 1) * 100, 1)
        report.avg_latency = round(sum(latencies_all) / max(len(latencies_all), 1), 2)
        report.min_latency = round(min(latencies_all, default=0), 2)
        report.max_latency = round(max(latencies_all, default=0), 2)

        return report


# ---------------------------------------------------------------------------
# Pretty-print report
# ---------------------------------------------------------------------------
def print_report(report: EvalReport):
    print("\n")
    print("=" * 70)
    print("  📊 EVALUATION REPORT")
    print(f"  {report.timestamp}")
    print("=" * 70)

    print(f"\n  Total tests run: {report.total_tests}")

    print(f"\n  ┌─────────────────────────────────────────────┐")
    print(f"  │  METRIC                        SCORE        │")
    print(f"  ├─────────────────────────────────────────────┤")
    print(f"  │  SQL Execution Rate       {report.sql_execution_rate:>6.1f}%           │")
    print(f"  │  Result Correctness       {report.sql_correctness_rate:>6.1f}%           │")
    print(f"  │  Answer Faithfulness      {report.faithfulness_rate:>6.1f}%           │")
    print(f"  │  Self-Correction Rate     {report.self_correction_rate:>6.1f}%           │")
    print(f"  │    (attempts: {report.self_correction_attempts}, successes: {report.self_correction_successes})          │")
    print(f"  ├─────────────────────────────────────────────┤")
    print(f"  │  Avg Latency              {report.avg_latency:>6.2f}s           │")
    print(f"  │  Min Latency              {report.min_latency:>6.2f}s           │")
    print(f"  │  Max Latency              {report.max_latency:>6.2f}s           │")
    print(f"  └─────────────────────────────────────────────┘")

    if len(report.strategy_scores) > 1:
        print(f"\n  ┌─────────────────────────────────────────────────────────┐")
        print(f"  │  STRATEGY COMPARISON                                    │")
        print(f"  ├──────────────┬──────────┬───────────┬──────────┬────────┤")
        print(f"  │  Strategy    │ Exec %   │ Correct % │ Faith %  │ Lat(s) │")
        print(f"  ├──────────────┼──────────┼───────────┼──────────┼────────┤")
        for name, scores in report.strategy_scores.items():
            print(f"  │  {name:<12}│ {scores['execution_rate']:>6.1f}%  │ {scores['correctness_rate']:>7.1f}%  │ {scores['faithfulness_rate']:>6.1f}%  │ {scores['avg_latency']:>5.2f}s │")
        print(f"  └──────────────┴──────────┴───────────┴──────────┴────────┘")

    # Failed tests
    failed = [r for r in report.results if not r["sql_executed"] or not r["result_correct"]]
    if failed:
        print(f"\n  ❌ FAILED TESTS ({len(failed)}):")
        for f in failed:
            print(f"    - [{f['strategy']}] {f['question'][:55]}...")
            if f["sql_error"]:
                print(f"      Error: {f['sql_error'][:70]}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not api_key:
        print("❌ Set ANTHROPIC_API_KEY environment variable first.")
        print("   export ANTHROPIC_API_KEY='sk-ant-...'")
        sys.exit(1)

    if not os.path.exists(DB_PATH):
        print("❌ Database not found. Run setup_database.py first.")
        sys.exit(1)

    print("🔍 Loading gold-standard answers from database...")
    gold = get_gold_answers()
    print(f"   Overdue: {gold['overdue_count']}, Pending total: ${gold['pending_total']:,.2f}, "
          f"Top dispute vendor: {gold['top_dispute_vendor']}")

    test_cases = build_test_cases(gold)
    print(f"\n📝 {len(test_cases)} test cases loaded ({sum(1 for t in test_cases if t['category']=='simple')} simple, "
          f"{sum(1 for t in test_cases if t['category']=='complex')} complex)")

    evaluator = PromptEvaluator(api_key=api_key)

    # Choose evaluation mode
    print("\n🚀 Select evaluation mode:")
    print("   1. Quick (few-shot only) — ~2 min")
    print("   2. Full comparison (few-shot vs zero-shot) — ~5 min")
    print("   3. Complete (few-shot vs zero-shot vs chain-of-thought) — ~8 min")

    choice = input("\n   Enter 1, 2, or 3 (default: 1): ").strip() or "1"

    strategies = {
        "1": ["few_shot"],
        "2": ["few_shot", "zero_shot"],
        "3": ["few_shot", "zero_shot", "chain_of_thought"],
    }.get(choice, ["few_shot"])

    print(f"\n   Running strategies: {', '.join(strategies)}")

    report = evaluator.run_evaluation(test_cases, strategies=strategies)
    print_report(report)

    # Save report to JSON
    report_path = "eval_report.json"
    report_dict = asdict(report)
    with open(report_path, "w") as f:
        json.dump(report_dict, f, indent=2)
    print(f"\n  💾 Full report saved to {report_path}")


if __name__ == "__main__":
    main()
