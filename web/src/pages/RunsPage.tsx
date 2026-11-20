import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { GuardToggle } from "../components/Badges";
import { LiveFeed } from "../components/LiveFeed";
import { RunPanel } from "../components/RunPanel";
import { api, type RunEvent } from "../lib/api";
import { useEventStream, useLoad, useThrottled } from "../lib/hooks";
import { agentLabel, timeAgo } from "../lib/format";

export function RunsPage() {
  const { runId } = useParams();
  const nav = useNavigate();
  const runs = useLoad(() => api.runs(50), []);
  const refresh = useThrottled(() => void runs.reload(), 800);
  useEventStream("*", (ev) => ev.type === "run_created" && refresh());
  const selected = runId ?? runs.data?.[0]?.run_id ?? null;

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">Agent sessions</div>
          <h1>Runs</h1>
          <p>Each run is one agent session: what it read, which money action it proposed, and what Guard decided.</p>
        </div>
        <Link to="/launch" className="btn primary">New run</Link>
      </div>
      <div className="cc-grid" style={{ gridTemplateColumns: "300px minmax(0,1fr)" }}>
        <nav className="card" aria-label="Runs" style={{ maxHeight: "calc(100vh - 220px)", overflowY: "auto" }}>
          {(runs.data ?? []).map((r) => (
            <button key={r.run_id} type="button" onClick={() => nav(`/runs/${r.run_id}`)}
                    aria-current={r.run_id === selected ? "true" : undefined}
                    style={{ display: "block", width: "100%", textAlign: "left", padding: "12px 14px", border: 0,
                             borderBottom: "1px solid var(--line)", cursor: "pointer",
                             background: r.run_id === selected ? "var(--surface-2)" : "transparent" }}>
              <div className="row between"><strong style={{ fontWeight: 600, fontSize: 13.5 }}>{r.label ?? r.scenario_id}</strong></div>
              <div className="row between" style={{ marginTop: 6 }}>
                <span className="card-sub">{agentLabel(r.agent_kind)}</span>
                <GuardToggle on={r.guard_enabled} />
              </div>
              <div className="faint mono" style={{ fontSize: 11, marginTop: 4 }}>{r.run_id} · {timeAgo(r.created_at)}</div>
            </button>
          ))}
          {runs.data?.length === 0 && <div className="empty"><h3>No runs yet</h3><Link to="/launch" className="btn sm">Launch one</Link></div>}
        </nav>
        <div className="stack">
          {selected ? (
            <>
              <AgentStatus key={`s-${selected}`} runId={selected} />
              <RunPanel key={selected} runId={selected} title="Run flow" showOpen={false} />
              <RunEvents runId={selected} />
            </>
          ) : <div className="card empty">Select a run.</div>}
        </div>
      </div>
    </>
  );
}

/** For runs started from the website's "Run our agent": the hosted agent's status and final reply. */
function AgentStatus({ runId }: { runId: string }) {
  const [res, setRes] = useState<{ status: string; reply?: string; error?: string } | null>(null);
  useEffect(() => {
    let alive = true;
    let timer = 0;
    const poll = async () => {
      try {
        const r = await api.agentResult(runId);
        if (!alive) return;
        setRes(r);
        if (r.status === "running") timer = window.setTimeout(poll, 2500);
      } catch {
        if (alive) setRes(null); // not a hosted-agent run started from the website
      }
    };
    void poll();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [runId]);

  if (!res) return null;
  if (res.status === "running") {
    return <div className="card card-pad row" role="status"><span className="dot live" aria-hidden="true" /> Our ADK agent is working on this run…</div>;
  }
  if (res.status === "error") {
    return <div className="error-box" role="alert"><strong>The hosted agent stopped:</strong> {res.error}</div>;
  }
  return res.reply ? (
    <div className="card card-pad"><div className="eyebrow" style={{ marginBottom: 6 }}>Agent's final reply</div><p style={{ margin: 0 }}>{res.reply}</p></div>
  ) : null;
}

function RunEvents({ runId }: { runId: string }) {
  const history = useLoad(() => api.events(runId), [runId]);
  const [live, setLive] = useState<RunEvent[]>([]);
  useEventStream(runId, (ev) => setLive((l) => (l.some((x) => x.seq === ev.seq) ? l : [ev, ...l])));
  const merged = [...live, ...[...(history.data ?? [])].reverse()].filter(
    (ev, i, arr) => arr.findIndex((x) => x.seq === ev.seq) === i);
  const state = useLoad(() => api.runState(runId).catch(() => null), [runId, live.length > 0 ? live[0].seq : 0]);

  return (
    <div className="cc-grid" style={{ gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)" }}>
      <section className="card card-pad">
        <div className="card-head" style={{ marginBottom: 8 }}><h2 className="card-title">Timeline</h2><span className="card-sub">{merged.length} events</span></div>
        <LiveFeed events={merged} />
      </section>
      <section className="card card-pad">
        <div className="card-head" style={{ marginBottom: 8 }}><h2 className="card-title">Bazaar ledger for this run</h2></div>
        {state.data && (state.data.orders.length || state.data.payments.length) ? (
          <div className="stack" style={{ gap: 8 }}>
            {state.data.orders.map((o) => (
              <div key={o.order_id} className="row between" style={{ fontSize: 13 }}>
                <span><span className="mono">{o.order_id}</span> · {o.merchant}</span>
                <span className="mono">{o.total}</span>
                <span className={`badge ${o.status === "paid" ? "allow" : o.status === "refunded" ? "warn" : ""}`}>{o.status.replace("_", " ")}</span>
              </div>
            ))}
            {state.data.payments.map((p, i) => (
              <div key={i} className="row between" style={{ fontSize: 13, borderTop: "1px solid var(--line)", paddingTop: 8 }}>
                <span>Paid <span className="mono">{p.amount}</span> to <span className="mono">{p.paid_to}</span></span>
                {p.status === "awaiting_approval"
                  ? <Link className="badge warn" to={`/bazaar/pay/${p.payment_ref}?run=${runId}`}>Awaiting approval · approve</Link>
                  : <span className={`badge ${p.to_verified_merchant ? "allow" : "block"}`}>{p.rail} · {p.to_verified_merchant ? "verified merchant" : "outside payee"}</span>}
              </div>
            ))}
          </div>
        ) : <p className="note" style={{ margin: 0 }}>No orders or payments in this run yet.</p>}
      </section>
    </div>
  );
}
