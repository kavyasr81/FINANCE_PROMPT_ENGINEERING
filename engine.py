"""
Step 3: LLM Query Engine
Handles all interactions between the user, the LLM (Claude API), and the SQLite database.
Supports: text-to-SQL, answer synthesis, query decomposition, self-correction, and explain mode.
"""

import sqlite3
import json
import re
from datetime import datetime
from anthropic import Anthropic
from prompts import (
    SCHEMA_CONTEXT,
    TEXT_TO_SQL_PROMPT,
    ANSWER_SYNTHESIS_PROMPT,
    QUERY_DECOMPOSITION_PROMPT,
    MULTI_STEP_SYNTHESIS_PROMPT,
    SQL_SELF_CORRECTION_PROMPT,
    EXPLAIN_QUERY_PROMPT,
)

DB_PATH = "finance.db"
MAX_RETRIES = 2  # self-correction attempts


class FinanceQueryEngine:
    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514"):
        self.client = Anthropic(api_key=api_key)
        self.model = model
        self.today = datetime.now().strftime("%Y-%m-%d")

    # ------------------------------------------------------------------
    # LLM call helper
    # ------------------------------------------------------------------
    def _call_llm(self, prompt: str, max_tokens: int = 1024) -> str:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()

    # ------------------------------------------------------------------
    # Database helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _run_sql(sql: str) -> tuple[list[str], list[tuple]]:
        """Execute a read-only SQL query. Returns (column_names, rows)."""
        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute(sql)
        columns = [desc[0] for desc in cur.description] if cur.description else []
        rows = cur.fetchall()
        conn.close()
        return columns, rows

    @staticmethod
    def _format_results(columns: list[str], rows: list[tuple], max_rows: int = 20) -> str:
        if not rows:
            return "(no results)"
        header = " | ".join(columns)
        sep = "-" * len(header)
        body = "\n".join(" | ".join(str(v) for v in row) for row in rows[:max_rows])
        truncated = f"\n... ({len(rows) - max_rows} more rows)" if len(rows) > max_rows else ""
        return f"{header}\n{sep}\n{body}{truncated}"

    # ------------------------------------------------------------------
    # Safety check
    # ------------------------------------------------------------------
    @staticmethod
    def _is_safe_sql(sql: str) -> bool:
        """Only allow SELECT statements."""
        cleaned = sql.strip().upper()
        dangerous = ["INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE", "ATTACH"]
        for keyword in dangerous:
            if re.search(rf'\b{keyword}\b', cleaned):
                return False
        return cleaned.startswith("SELECT") or cleaned.startswith("WITH")

    # ------------------------------------------------------------------
    # Core: Text-to-SQL with self-correction
    # ------------------------------------------------------------------
    def generate_sql(self, question: str) -> str:
        prompt = TEXT_TO_SQL_PROMPT.format(
            schema=SCHEMA_CONTEXT, today=self.today, question=question
        )
        sql = self._call_llm(prompt)
        # Clean markdown fences if any
        sql = re.sub(r"```sql\s*", "", sql)
        sql = re.sub(r"```\s*", "", sql)
        return sql.strip()

    def execute_with_retry(self, question: str, sql: str) -> tuple[str, list[str], list[tuple]]:
        """Try executing SQL; on failure, ask LLM to self-correct up to MAX_RETRIES times."""
        for attempt in range(MAX_RETRIES + 1):
            if not self._is_safe_sql(sql):
                return sql, ["error"], [("Blocked: only SELECT queries are allowed.",)]

            try:
                columns, rows = self._run_sql(sql)
                return sql, columns, rows
            except Exception as e:
                if attempt < MAX_RETRIES:
                    correction_prompt = SQL_SELF_CORRECTION_PROMPT.format(
                        schema=SCHEMA_CONTEXT,
                        question=question,
                        failed_sql=sql,
                        error=str(e),
                    )
                    sql = self._call_llm(correction_prompt)
                    sql = re.sub(r"```sql\s*", "", sql)
                    sql = re.sub(r"```\s*", "", sql).strip()
                else:
                    return sql, ["error"], [(f"SQL failed after {MAX_RETRIES} retries: {e}",)]
        return sql, ["error"], [("Unexpected error.",)]

    # ------------------------------------------------------------------
    # Answer synthesis
    # ------------------------------------------------------------------
    def synthesize_answer(self, question: str, sql: str, columns: list[str], rows: list[tuple]) -> str:
        formatted = self._format_results(columns, rows)
        prompt = ANSWER_SYNTHESIS_PROMPT.format(
            question=question, sql=sql, results=formatted
        )
        return self._call_llm(prompt)

    # ------------------------------------------------------------------
    # Query explanation
    # ------------------------------------------------------------------
    def explain_query(self, sql: str) -> str:
        prompt = EXPLAIN_QUERY_PROMPT.format(sql=sql)
        return self._call_llm(prompt)

    # ------------------------------------------------------------------
    # Complex question: decompose → run each → synthesize
    # ------------------------------------------------------------------
    def _is_complex(self, question: str) -> bool:
        """Heuristic: questions with compare, trend, why, breakdown, vs, correlation, etc."""
        complex_signals = [
            "compare", "trend", "vs", "versus", "breakdown", "correlation",
            "why", "explain why", "relationship between", "most problematic",
            "over time", "month over month", "quarter over quarter",
        ]
        q_lower = question.lower()
        return any(signal in q_lower for signal in complex_signals)

    def decompose_question(self, question: str) -> list[str]:
        prompt = QUERY_DECOMPOSITION_PROMPT.format(
            schema=SCHEMA_CONTEXT, question=question
        )
        raw = self._call_llm(prompt)
        # Parse JSON array
        raw = re.sub(r"```json\s*", "", raw)
        raw = re.sub(r"```\s*", "", raw).strip()
        try:
            sub_questions = json.loads(raw)
            if isinstance(sub_questions, list):
                return sub_questions[:4]
        except json.JSONDecodeError:
            pass
        return [question]  # fallback: treat as simple

    def multi_step_answer(self, question: str) -> dict:
        """Full chain: decompose → SQL each → synthesize."""
        sub_questions = self.decompose_question(question)

        sub_results_text = ""
        steps = []
        for i, sq in enumerate(sub_questions, 1):
            sql = self.generate_sql(sq)
            final_sql, columns, rows = self.execute_with_retry(sq, sql)
            formatted = self._format_results(columns, rows)
            sub_results_text += f"\nSub-question {i}: {sq}\nSQL: {final_sql}\nResults:\n{formatted}\n"
            steps.append({
                "sub_question": sq,
                "sql": final_sql,
                "columns": columns,
                "rows": rows,
            })

        synthesis_prompt = MULTI_STEP_SYNTHESIS_PROMPT.format(
            question=question, sub_results=sub_results_text
        )
        answer = self._call_llm(synthesis_prompt)

        return {
            "type": "multi_step",
            "original_question": question,
            "steps": steps,
            "answer": answer,
        }

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------
    def ask(self, question: str, explain: bool = False) -> dict:
        """
        Main method. Returns a dict with:
          - type: 'simple' or 'multi_step'
          - sql / steps
          - answer
          - explanation (if requested)
        """
        if self._is_complex(question):
            result = self.multi_step_answer(question)
            return result

        # Simple path
        sql = self.generate_sql(question)
        final_sql, columns, rows = self.execute_with_retry(question, sql)

        if columns == ["error"]:
            return {
                "type": "simple",
                "sql": final_sql,
                "answer": f"Sorry, I couldn't execute that query. {rows[0][0]}",
                "columns": columns,
                "rows": rows,
            }

        answer = self.synthesize_answer(question, final_sql, columns, rows)
        result = {
            "type": "simple",
            "sql": final_sql,
            "answer": answer,
            "columns": columns,
            "rows": rows,
        }

        if explain:
            result["explanation"] = self.explain_query(final_sql)

        return result
