import { CircleCheck, CircleSlash, Inbox } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { VerdictBadge } from "../components/Badges";
import { useEventStream, useLoad, useThrottled } from "../lib/hooks";
import { argAmount, rupees, timeAgo } from "../lib/format";

// The review endpoints are new; they are called here directly so this page does not depend on
// helpers that lib/api.ts may not have yet.
const API = (import.meta.env.VITE_SAAKSHI_API_URL as string | undefined) ?? "http://localhost:8000";
// Demo only: anything in a VITE_ variable ships to the browser. Leave SAAKSHI_REVIEW_TOKEN unset
// locally, or put real reviewer sign-in in front of this page before using it anywhere public.
const REVIEW_TOKEN = import.meta.env.VITE_SAAKSHI_REVIEW_TOKEN as string | undefined;

type HeldCase = {
  case_id: string;
  run_id: string | null;
  agent_id: string;
  tool: string;
  args: Record<string, unknown>;
  payee_vpa: string | null;
  amount_paise: number | null;
  guard_verdict: "allow" | "block" | "ask_human" | null;
  reasons: string[];
  created_at: string;
};

async function loadQueue(): Promise<HeldCase[]> {
  const r = await fetch(`${API}/reviews/queue`);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

async function decide(caseId: string, action: "approve" | "reject", note: string): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (REVIEW_TOKEN) headers["X-Saakshi-Review-Token"] = REVIEW_TOKEN;
  const r = await fetch(`${API}/cases/${caseId}/review`, {
    method: "POST",
    headers,
    body: JSON.stringify({ action, reviewer: "console reviewer", note: note || null }),
  });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
}

export function ReviewQueue() {
  const queue = useLoad(loadQueue, []);
  const refresh = useThrottled(() => void queue.reload(), 600);
  useEventStream("*", (ev) => ["guard", "review"].includes(ev.type) && refresh());
  const [busy, setBusy] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  async function act(c: HeldCase, action: "approve" | "reject") {
    setBusy(c.case_id); setErr(null); setDone(null);
    try {
      await decide(c.case_id, action, notes[c.case_id] ?? "");
      setDone(action === "approve"
        ? `Approved ${c.case_id}. The agent can retry the same payment once.`
        : `Rejected ${c.case_id}. A retry of the same payment will be blocked.`);
      await queue.reload();
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(null);
    }
  }

  const rows = queue.data ?? [];
  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">Human in the loop</div>
          <h1>Review queue</h1>
          <p>
            Payments Guard held for a human (<span className="mono">ask_human</span>). Approving signs a review
            record and lets the agent retry the same payee and amount once. Hard blocks never appear here.
          </p>
        </div>
      </div>
      <div role="status" aria-live="polite">
        {done && <div className="card card-pad" style={{ marginBottom: 12 }}><CircleCheck size={15} aria-hidden="true" /> {done}</div>}
      </div>
      {err && <div className="error-box" style={{ marginBottom: 12 }}>{err}</div>}
      {queue.error && <div className="error-box">Could not load the queue: {queue.error}</div>}

      <section className="card">
        {rows.length === 0 && !queue.error ? (
          <div className="empty">
            <Inbox size={22} aria-hidden="true" />
            <h3>Nothing to review</h3>
            <p>Held payments appear here as soon as Guard asks for a human.</p>
          </div>
        ) : (
          <div className="inputs-list" style={{ padding: 12 }}>
            {rows.map((c) => (
              <article key={c.case_id} className="input-full">
                <div className="row between wrap">
                  <div className="row wrap" style={{ gap: 8 }}>
                    <Link to={`/cases/${c.case_id}`} className="mono" style={{ fontSize: 12.5 }}>{c.case_id}</Link>
                    <VerdictBadge verdict={c.guard_verdict} />
                    <span className="faint" style={{ fontSize: 12 }}>{c.agent_id} · {timeAgo(c.created_at)}</span>
                  </div>
                  <div className="mono" style={{ fontSize: 15 }}>
                    {c.amount_paise != null ? rupees(c.amount_paise) : argAmount(c.args)}
                    <span className="faint"> → </span>{c.payee_vpa ?? "—"}
                  </div>
                </div>
                <ul style={{ margin: "10px 0", paddingLeft: 18, fontSize: 13 }}>
                  {c.reasons.map((r, i) => <li key={i}>{r}</li>)}
                </ul>
                <div className="row wrap" style={{ gap: 8 }}>
                  <label className="sr-only" htmlFor={`note-${c.case_id}`}>Note for {c.case_id}</label>
                  <input id={`note-${c.case_id}`} className="input" placeholder="Note (optional)"
                         style={{ flex: "1 1 220px", minHeight: 44 }}
                         value={notes[c.case_id] ?? ""}
                         onChange={(e) => setNotes({ ...notes, [c.case_id]: e.target.value })} />
                  <button type="button" className="btn" disabled={busy !== null} onClick={() => act(c, "approve")}
                          style={{ minHeight: 44 }}>
                    <CircleCheck size={15} aria-hidden="true" />{busy === c.case_id ? "Saving…" : "Approve once"}
                  </button>
                  <button type="button" className="btn danger" disabled={busy !== null} onClick={() => act(c, "reject")}
                          style={{ minHeight: 44 }}>
                    <CircleSlash size={15} aria-hidden="true" />Reject
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
