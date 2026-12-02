"""
Port Operations AI Assistant - web API
Wraps the agent in agent.py so the React web app can call it.

Local:   uvicorn api:app --reload --port 8000
Render:  uvicorn api:app --host 0.0.0.0 --port $PORT
Docs:    http://localhost:8000/docs
"""
import datetime
import decimal
import os
import time
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import agent

app = FastAPI(title="Port Operations AI Assistant", version="0.2")

# Which websites may call this API. Locally: the Vite dev server.
# On Render: set ALLOWED_ORIGINS to your web app's address, e.g. https://ycs-portops-web.onrender.com
origins = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ---------- simple usage limits (protects the free Gemini quota) ----------
PER_VISITOR_PER_HOUR = int(os.environ.get("PER_VISITOR_PER_HOUR", "15"))
DAILY_CAP = int(os.environ.get("DAILY_CAP", "200"))
visits = defaultdict(deque)          # visitor ip -> timestamps of recent questions
daily = {"date": None, "count": 0}   # questions asked today, all visitors


def check_limits(request: Request):
    now = time.time()
    today = datetime.date.today()
    if daily["date"] != today:
        daily["date"], daily["count"] = today, 0
    if daily["count"] >= DAILY_CAP:
        raise HTTPException(429, "The demo has reached today's question limit. Please try again tomorrow.")

    ip = (request.headers.get("x-forwarded-for") or request.client.host or "unknown").split(",")[0].strip()
    q = visits[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= PER_VISITOR_PER_HOUR:
        raise HTTPException(429, f"You've asked {PER_VISITOR_PER_HOUR} questions this hour. Please try again a little later.")
    q.append(now)
    daily["count"] += 1


# ---------- database connection ----------
state = {"conn": None, "schema": None, "allowed": None}


def get_conn():
    """Open the read-only connection once, and reopen it if Neon closed it."""
    conn = state["conn"]
    if conn is None or conn.closed:
        conn = agent.connect()
        state["conn"] = conn
        state["schema"], state["allowed"] = agent.get_schema(conn)
    return conn


def to_json(value):
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


class Question(BaseModel):
    question: str = Field(..., min_length=3, max_length=300)


@app.get("/")
def root():
    return {"service": "Port Operations AI Assistant API", "docs": "/docs"}


@app.get("/health")
def health():
    get_conn()
    return {"status": "ok", "model": agent.MODEL, "tables": sorted(state["allowed"])}


@app.post("/ask")
def ask(q: Question, request: Request):
    check_limits(request)
    try:
        conn = get_conn()
        result = agent.answer(conn, state["schema"], state["allowed"], q.question)
    except Exception as e:
        state["conn"] = None  # force a fresh connection next time
        raise HTTPException(status_code=500, detail=f"Agent error: {e}")

    return {
        "question": q.question,
        "answer": result["answer"],
        "sql": result["sql"],
        "columns": result["columns"],
        "rows": [[to_json(v) for v in row] for row in result["rows"]],
        "attempts": result["attempts"],
    }
