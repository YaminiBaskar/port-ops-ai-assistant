# Port Operations AI Assistant

Ask questions about container terminal operations in plain English. An AI agent writes PostgreSQL, validates it (read-only, approved tables only, row and time limits), runs it on governed gold tables, and explains the answer with a chart.

**POC project by Yamini Consulting Services. All data is synthetic.**

## Architecture
Oracle (bronze) → Databricks (silver, gold) → PostgreSQL (gold copy, read-only user) → Python agent + FastAPI → React + TypeScript web app

## Safety
- SELECT only, single statement, gold schema tables only (checked with sqlglot)
- Read-only database user, read-only transactions, 10-second timeout, 200-row limit
- Automatic retry: the agent reads the database error and fixes its own SQL (up to 2 retries)
- Usage limits on the public demo (per visitor per hour, and per day)

## Run locally
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add your Gemini key and read-only database URL
uvicorn api:app --reload --port 8000

cd web && npm install && npm run dev   # http://localhost:5173
```

## Stack
Python · FastAPI · Google Gemini · psycopg · sqlglot · PostgreSQL (Neon) · Databricks · Oracle · React · TypeScript · Vite · Recharts
