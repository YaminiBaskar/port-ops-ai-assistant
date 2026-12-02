"""
Port Operations AI Assistant - Phase 3a: terminal agent
Ask a question in plain English -> the LLM writes PostgreSQL -> the query is
validated (read-only, gold tables only) -> run on Neon -> the LLM explains the result.

Run:   python agent.py            (ask questions)
       python agent.py --models   (list the Gemini models your key can use)
"""
import os
import sys
import json

import psycopg
import sqlglot
from sqlglot import exp
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
DB_URL = os.environ.get("READER_DB_URL", "")

MAX_ROWS = 200
MAX_RETRIES = 2

BUSINESS_RULES = """
Business rules for the port terminal data (synthetic data, Jan to Jun 2025):
- Shifts: A = Morning 06:00-14:00, B = Afternoon 14:00-22:00, C = Night 22:00-06:00.
- Moves per crane hour = SUM(moves_completed) / SUM(crane_hours) from gold.crane_shift_daily.
- Blocked move % = SUM(is_blocked) / COUNT(*) from gold.fact_moves, shown as a percentage.
- For counts of blocked moves, always use gold.fact_moves (it includes cancelled moves); crane_shift_daily counts completed moves only.
- Completed moves: gold.fact_moves where status = 'Completed'.
- Block reasons and block minutes: gold.block_reasons_daily (blocks, block_minutes, block_reason).
- Vessel visits: gold.berth_calls (waiting_hrs, berth_hrs, planned_moves, moves_completed,
  completion_pct, berth_productivity).
- Equipment QC01-QC10 are quay cranes. Berths are B01-B05.
- "Last month", "recent" and similar phrases are relative to the latest move_date in the data,
  not today's date.
- Always schema-qualify tables as gold.<table>. Round decimals to 1 or 2 places.
"""


# ---------- database ----------
def connect():
    conn = psycopg.connect(DB_URL, autocommit=True)
    conn.execute("SET default_transaction_read_only = on")
    conn.execute("SET statement_timeout = '10s'")
    return conn


def get_schema(conn):
    rows = conn.execute(
        """SELECT table_name, column_name, data_type
           FROM information_schema.columns
           WHERE table_schema = 'gold'
           ORDER BY table_name, ordinal_position"""
    ).fetchall()
    tables = {}
    for t, c, d in rows:
        tables.setdefault(t, []).append(f"{c} {d}")
    allowed = set(tables)
    text = "\n".join(f"gold.{t}({', '.join(cols)})" for t, cols in tables.items())
    return text, allowed


def run_sql(conn, sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        cols = [d.name for d in cur.description]
        rows = cur.fetchmany(MAX_ROWS)
    return cols, rows


# ---------- safety checks ----------
FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create,
             exp.Alter, exp.Command, exp.Merge, exp.TruncateTable)


def validate(sql, allowed_tables):
    parsed = sqlglot.parse(sql, read="postgres")
    if len(parsed) != 1 or parsed[0] is None:
        raise ValueError("Exactly one SQL statement is allowed.")
    tree = parsed[0]
    if not isinstance(tree, exp.Query):
        raise ValueError("Only SELECT queries are allowed.")
    if any(tree.find_all(*FORBIDDEN)):
        raise ValueError("The query contains a write or DDL operation.")

    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if table.name in cte_names:
            continue
        if table.db != "gold" or table.name not in allowed_tables:
            raise ValueError(f"Unknown or disallowed table: {table.sql()}. Use gold.<table> only.")

    if tree.args.get("limit") is None:
        tree = tree.limit(MAX_ROWS)
    return tree.sql(dialect="postgres")


# ---------- LLM ----------
def ask_for_sql(question, schema, previous_sql=None, error=None):
    prompt = f"""You are a careful data analyst writing PostgreSQL for a port operations database.

Tables and columns:
{schema}
{BUSINESS_RULES}
Write ONE read-only SELECT query that answers the question.
Return JSON only: {{"sql": "...", "reasoning": "one short sentence"}}

Question: {question}
"""
    if error:
        prompt += f"\nYour previous query failed.\nPrevious SQL: {previous_sql}\nError: {error}\nFix it."

    resp = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json", temperature=0,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        ),
    )
    return json.loads(resp.text)["sql"]


def explain(question, sql, cols, rows):
    sample = [dict(zip(cols, r)) for r in rows[:50]]
    prompt = f"""Answer the question in 2 to 4 short sentences for a terminal manager.
Use ONLY the query result below. Give the key numbers. If the result is empty, say so.

Question: {question}
SQL used: {sql}
Result ({len(rows)} rows, first 50 shown): {json.dumps(sample, default=str)}
"""
    resp = client.models.generate_content(
        model=MODEL, contents=prompt, config=types.GenerateContentConfig(
            temperature=0.2, thinking_config=types.ThinkingConfig(thinking_budget=0))
    )
    return resp.text.strip()


# ---------- agent loop ----------
def answer(conn, schema, allowed, question):
    sql, error = None, None
    for attempt in range(MAX_RETRIES + 1):
        try:
            sql = ask_for_sql(question, schema, sql, error)
            safe_sql = validate(sql, allowed)
            cols, rows = run_sql(conn, safe_sql)
            return {"answer": explain(question, safe_sql, cols, rows),
                    "sql": safe_sql, "columns": cols, "rows": rows, "attempts": attempt + 1}
        except Exception as e:
            error = str(e)
    return {"answer": f"Sorry, I couldn't answer that safely. Last error: {error}",
            "sql": sql, "columns": [], "rows": [], "attempts": MAX_RETRIES + 1}


def list_models():
    for m in client.models.list():
        if "generateContent" in (m.supported_actions or []):
            print(m.name)


def main():
    if "--models" in sys.argv:
        list_models()
        return
    conn = connect()
    schema, allowed = get_schema(conn)
    print(f"Connected. {len(allowed)} gold tables loaded. Model: {MODEL}")
    print("Ask a question about port operations (type 'exit' to quit).\n")
    while True:
        q = input("Ask> ").strip()
        if q.lower() in ("exit", "quit", ""):
            break
        result = answer(conn, schema, allowed, q)
        print(f"\n{result['answer']}\n")
        print(f"SQL ({result['attempts']} attempt(s)):\n{result['sql']}\n")
    conn.close()


if __name__ == "__main__":
    main()
