import { useEffect, useRef, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

const API = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

type Cell = string | number | boolean | null;

interface AskResult {
  question: string;
  answer: string;
  sql: string | null;
  columns: string[];
  rows: Cell[][];
  attempts: number;
}

interface Message {
  id: number;
  question: string;
  result?: AskResult;
  error?: string;
}

const EXAMPLES = [
  "Which shift has the lowest moves per crane hour?",
  "Top 5 block reasons by total block minutes",
  "Blocked move % by berth",
  "Monthly completed moves trend",
  "Which crane had the most blocked moves in April 2025?",
];

const isNum = (v: Cell) => typeof v === "number";
const isDateLike = (name: string) => /date|month|week|day|period/i.test(name);
const pretty = (name: string) => name.replace(/_/g, " ");

/** Pick a chart for the result: a label column + a numeric column, up to 40 rows. */
function chartSpec(r: AskResult) {
  if (r.rows.length < 2 || r.rows.length > 40 || r.columns.length < 2) return null;
  const first = r.rows[0];
  const valueIdx = first.findIndex((v, i) => isNum(v) && i > 0);
  const labelIdx = first.findIndex((v) => !isNum(v));
  if (valueIdx === -1) return null;
  const li = labelIdx === -1 ? 0 : labelIdx;
  const data = r.rows.map((row) => ({ label: String(row[li]), value: row[valueIdx] as number }));
  return { data, kind: isDateLike(r.columns[li]) ? "line" : "bar", valueName: pretty(r.columns[valueIdx]) };
}

function ResultChart({ r }: { r: AskResult }) {
  const spec = chartSpec(r);
  if (!spec) return null;
  return (
    <div className="chart">
      <ResponsiveContainer width="100%" height={240}>
        {spec.kind === "line" ? (
          <LineChart data={spec.data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#2a3336" vertical={false} />
            <XAxis dataKey="label" stroke="#8c9bab" fontSize={12} />
            <YAxis stroke="#8c9bab" fontSize={12} />
            <Tooltip contentStyle={{ background: "#1f2a2c", border: "1px solid #2a3336" }} />
            <Line type="monotone" dataKey="value" name={spec.valueName} stroke="#00C2A8" strokeWidth={2.5} dot={false} />
          </LineChart>
        ) : (
          <BarChart data={spec.data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#2a3336" vertical={false} />
            <XAxis dataKey="label" stroke="#8c9bab" fontSize={12} />
            <YAxis stroke="#8c9bab" fontSize={12} />
            <Tooltip cursor={{ fill: "rgba(0,194,168,0.08)" }} contentStyle={{ background: "#1f2a2c", border: "1px solid #2a3336" }} />
            <Bar dataKey="value" name={spec.valueName} fill="#00C2A8" radius={[6, 6, 0, 0]} />
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

function ResultTable({ r }: { r: AskResult }) {
  if (!r.rows.length) return <p className="muted">No rows returned.</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>{r.columns.map((c) => <th key={c}>{pretty(c)}</th>)}</tr>
        </thead>
        <tbody>
          {r.rows.slice(0, 50).map((row, i) => (
            <tr key={i}>
              {row.map((v, j) => (
                <td key={j} className={isNum(v) ? "num" : ""}>
                  {isNum(v) ? (v as number).toLocaleString(undefined, { maximumFractionDigits: 2 }) : String(v ?? "")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AnswerCard({ m }: { m: Message }) {
  const [showSql, setShowSql] = useState(false);
  const [showTable, setShowTable] = useState(false);

  return (
    <div className="card">
      <div className="q">{m.question}</div>
      {!m.result && !m.error && <div className="thinking"><span /><span /><span /> Writing and checking SQL…</div>}
      {m.error && <div className="error">{m.error}</div>}
      {m.result && (
        <>
          <p className="answer">{m.result.answer}</p>
          <ResultChart r={m.result} />
          <div className="actions">
            <button onClick={() => setShowTable(!showTable)}>{showTable ? "Hide" : "Show"} data</button>
            {m.result.sql && <button onClick={() => setShowSql(!showSql)}>{showSql ? "Hide" : "Show"} SQL</button>}
            <span className="muted small">
              {m.result.rows.length} rows · {m.result.attempts} attempt{m.result.attempts > 1 ? "s" : ""} · read-only, validated
            </span>
          </div>
          {showTable && <ResultTable r={m.result} />}
          {showSql && <pre className="sql">{m.result.sql}</pre>}
        </>
      )}
    </div>
  );
}

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<"checking" | "online" | "offline">("checking");
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch(`${API}/health`)
      .then((r) => setStatus(r.ok ? "online" : "offline"))
      .catch(() => setStatus("offline"));
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const id = Date.now();
    setMessages((prev) => [...prev, { id, question: q }]);
    setInput("");
    setBusy(true);
    try {
      const res = await fetch(`${API}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.detail ?? "Request failed");
      setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, result: body as AskResult } : m)));
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Something went wrong";
      setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, error: msg } : m)));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <header>
        <div>
          <div className="eyebrow">PORT OPERATIONS</div>
          <h1>AI Assistant</h1>
          <p className="muted">Ask about moves, cranes, berths, shifts and delays. Answers come from the governed gold tables.</p>
        </div>
        <div className={`status ${status}`}>
          <span className="dot" /> {status === "online" ? "Connected" : status === "offline" ? "API offline" : "Checking…"}
        </div>
      </header>

      <main>
        {messages.length === 0 && (
          <div className="empty">
            <p className="muted">Try one of these:</p>
            <div className="chips">
              {EXAMPLES.map((e) => <button key={e} className="chip" onClick={() => ask(e)}>{e}</button>)}
            </div>
          </div>
        )}
        {messages.map((m) => <AnswerCard key={m.id} m={m} />)}
        <div ref={endRef} />
      </main>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); ask(input); }}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="e.g. Which berth had the longest average waiting time?"
          disabled={busy}
        />
        <button type="submit" disabled={busy || !input.trim()}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
      <footer className="muted small">POC built on synthetic data · Yamini Consulting Services</footer>
    </div>
  );
}
