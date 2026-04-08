"""
Step 2: Prompt Templates
Contains all prompt engineering strategies for the finance query assistant.
Includes: text-to-SQL, answer synthesis, query decomposition, and self-correction.
"""

# ---------------------------------------------------------------------------
# Database schema description (injected into every LLM call)
# ---------------------------------------------------------------------------

SCHEMA_CONTEXT = """
You have access to a SQLite finance database with the following schema:

TABLE: vendors
  - vendor_id (INTEGER, PK)
  - name (TEXT) — company name
  - category (TEXT) — one of: Materials, Equipment, Consulting, Subcontractor, Safety, Logistics, IT Services, Waste Management, Landscaping
  - payment_terms (INTEGER) — days until payment is due after invoice issue

TABLE: invoices
  - invoice_id (INTEGER, PK)
  - vendor_id (INTEGER, FK → vendors.vendor_id)
  - amount (REAL) — invoice dollar amount
  - issue_date (TEXT, format YYYY-MM-DD)
  - due_date (TEXT, format YYYY-MM-DD)
  - paid_date (TEXT, format YYYY-MM-DD, NULL if unpaid)
  - status (TEXT) — one of: 'paid', 'pending', 'overdue'

TABLE: payments
  - payment_id (INTEGER, PK)
  - invoice_id (INTEGER, FK → invoices.invoice_id)
  - amount_paid (REAL)
  - payment_date (TEXT, format YYYY-MM-DD)
  - method (TEXT) — one of: 'ACH', 'wire', 'check', 'credit_card'

TABLE: disputes
  - dispute_id (INTEGER, PK)
  - invoice_id (INTEGER, FK → invoices.invoice_id)
  - reason (TEXT) — e.g. 'Duplicate invoice', 'Incorrect amount', 'Damaged goods received'
  - status (TEXT) — one of: 'open', 'resolved', 'escalated'
  - created_date (TEXT, format YYYY-MM-DD)
  - resolved_date (TEXT, format YYYY-MM-DD, NULL if unresolved)

RELATIONSHIPS:
  - invoices.vendor_id → vendors.vendor_id
  - payments.invoice_id → invoices.invoice_id
  - disputes.invoice_id → invoices.invoice_id
"""

# ---------------------------------------------------------------------------
# 1. TEXT-TO-SQL PROMPT (Few-Shot)
# ---------------------------------------------------------------------------

TEXT_TO_SQL_PROMPT = """You are a SQL expert. Given a natural language question about a finance database, generate a valid SQLite query.

{schema}

RULES:
- Output ONLY the SQL query, nothing else. No markdown, no explanation.
- Use only SELECT statements. Never INSERT, UPDATE, DELETE, DROP, or ALTER.
- Use proper JOINs when querying across tables.
- Use date functions compatible with SQLite (e.g., date(), strftime()).
- For "last quarter" or "this quarter", calculate based on today's date: {today}.
- Always alias calculated columns with meaningful names.
- Limit results to 20 rows unless the user asks for all.

FEW-SHOT EXAMPLES:

Question: How many invoices are overdue?
SQL: SELECT COUNT(*) AS overdue_count FROM invoices WHERE status = 'overdue';

Question: Which vendor has the highest total invoice amount?
SQL: SELECT v.name, SUM(i.amount) AS total_amount FROM invoices i JOIN vendors v ON i.vendor_id = v.vendor_id GROUP BY v.vendor_id ORDER BY total_amount DESC LIMIT 1;

Question: What is the average payment time for each vendor?
SQL: SELECT v.name, ROUND(AVG(julianday(i.paid_date) - julianday(i.issue_date)), 1) AS avg_days_to_pay FROM invoices i JOIN vendors v ON i.vendor_id = v.vendor_id WHERE i.status = 'paid' GROUP BY v.vendor_id ORDER BY avg_days_to_pay DESC;

Question: Show me all open disputes with vendor names
SQL: SELECT d.dispute_id, v.name AS vendor_name, d.reason, d.created_date FROM disputes d JOIN invoices i ON d.invoice_id = i.invoice_id JOIN vendors v ON i.vendor_id = v.vendor_id WHERE d.status = 'open' ORDER BY d.created_date DESC;

Question: What percentage of invoices were paid late?
SQL: SELECT ROUND(100.0 * SUM(CASE WHEN julianday(paid_date) > julianday(due_date) THEN 1 ELSE 0 END) / COUNT(*), 1) AS late_payment_pct FROM invoices WHERE status = 'paid';

Now generate SQL for:
Question: {question}
SQL:"""

# ---------------------------------------------------------------------------
# 2. ANSWER SYNTHESIS PROMPT
# ---------------------------------------------------------------------------

ANSWER_SYNTHESIS_PROMPT = """You are a helpful finance analyst assistant. Given a user's question, the SQL query that was run, and the query results, provide a clear, concise, natural language answer.

RULES:
- Be conversational but professional.
- Include specific numbers from the results.
- If the result is a table, summarize key insights rather than listing every row.
- Format currency values with $ and commas.
- If the result is empty, say so clearly and suggest why.
- Keep answers to 2-4 sentences for simple questions, more for complex ones.

User's Question: {question}

SQL Query Executed:
{sql}

Query Results:
{results}

Answer:"""

# ---------------------------------------------------------------------------
# 3. QUERY DECOMPOSITION PROMPT (for complex / multi-step questions)
# ---------------------------------------------------------------------------

QUERY_DECOMPOSITION_PROMPT = """You are a query planner for a finance database. Given a complex question, break it down into 2-4 simpler sub-questions that can each be answered with a single SQL query.

{schema}

RULES:
- Output a JSON array of sub-questions. Nothing else.
- Each sub-question should be self-contained and answerable with one SQL query.
- Order them logically (earlier results may inform later analysis).
- Maximum 4 sub-questions.

EXAMPLES:

Complex Question: "Compare this quarter's late payments to last quarter and explain the trend"
Sub-questions:
["How many invoices were paid late this quarter and what was their total amount?", "How many invoices were paid late last quarter and what was their total amount?", "Which vendors had the most late payments across both quarters?"]

Complex Question: "Which vendor categories are most problematic in terms of disputes and overdue payments?"
Sub-questions:
["What is the count of disputes grouped by vendor category?", "What is the count of overdue invoices grouped by vendor category?", "What is the total overdue amount by vendor category?"]

Now decompose:
Complex Question: "{question}"
Sub-questions:"""

# ---------------------------------------------------------------------------
# 4. MULTI-STEP SYNTHESIS PROMPT
# ---------------------------------------------------------------------------

MULTI_STEP_SYNTHESIS_PROMPT = """You are a senior finance analyst. You were asked a complex question and gathered data from multiple sub-queries. Synthesize all the findings into one coherent, insightful answer.

Original Question: {question}

Sub-questions and their results:
{sub_results}

RULES:
- Provide a unified answer that directly addresses the original question.
- Reference specific numbers and comparisons.
- Highlight trends, anomalies, or key takeaways.
- Be concise but thorough (4-8 sentences).
- If you spot actionable insights, mention them.

Synthesized Answer:"""

# ---------------------------------------------------------------------------
# 5. SQL SELF-CORRECTION PROMPT
# ---------------------------------------------------------------------------

SQL_SELF_CORRECTION_PROMPT = """The following SQL query produced an error when run against a SQLite database. Fix the query.

{schema}

Original Question: {question}

Failed SQL:
{failed_sql}

Error Message:
{error}

RULES:
- Output ONLY the corrected SQL query, nothing else.
- Ensure it is valid SQLite syntax.
- Do not change the intent of the query.

Corrected SQL:"""

# ---------------------------------------------------------------------------
# 6. EXPLAIN QUERY PROMPT
# ---------------------------------------------------------------------------

EXPLAIN_QUERY_PROMPT = """You are a SQL tutor. Explain the following SQL query in plain English, step by step. The audience is a business user who does not know SQL.

SQL Query:
{sql}

Explain what this query does in 3-5 bullet points, using simple language. Start with "This query..." for the first bullet."""
