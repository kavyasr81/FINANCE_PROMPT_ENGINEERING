---
title: Finance Query Assistant
emoji: 💰
colorFrom: blue
colorTo: green
sdk: streamlit
sdk_version: 1.38.0
app_file: app.py
pinned: false
license: mit
short_description: Ask finance questions in plain English — powered by prompt engineering
---

# 💰 Finance Query Assistant

A natural language interface for querying a finance database, built with **prompt engineering**, **Claude API**, and **Streamlit**.

Ask questions like:
- "How many invoices are overdue?"
- "Which vendor has the most disputes?"
- "Compare overdue amounts by vendor category"

## How It Works
1. Your question is translated to SQL using few-shot prompting
2. The SQL runs against a SQLite database
3. Results are synthesized into a natural language answer
4. Complex questions are automatically decomposed into sub-queries

Enter your Anthropic API key in the sidebar to get started.
