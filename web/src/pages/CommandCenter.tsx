import { ArrowUpRight, Ban, Gauge, RefreshCw, ShieldAlert, Sparkles, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { LatencyChart } from "../components/Charts";
import { LiveFeed } from "../components/LiveFeed";
import { RunPanel } from "../components/RunPanel";
import { api, type RunEvent } from "../lib/api";
import { useEventStream, useLoad, useThrottled } from "../lib/hooks";
import { timeAgo } from "../lib/format";

export function CommandCenter() {
  const metrics = useLoad(() => api.metrics(), []);
  const cases = useLoad(() => api.cases({ limit: 60 }), []);
  const runs = useLoad(() => api.runs(12), []);
  const [feed, setFeed] = useState<RunEvent[]>([]);
  const [pickedRun, setPickedRun] = useState<string | null>(null);
  const [today] = useState(() => new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }));

  const refresh = useThrottled(() => {
    void metrics.reload();
    void cases.reload();
    void runs.reload();
  }, 600);
  useEventStream("*", (ev) => {
    setFeed((f) => [ev, ...f].slice(0, 60));
    if (["guard", "outcome", "witness", "run_created"].includes(ev.type)) refresh();
  });

  const m = metrics.data;
  const runList = runs.data ?? [];
  const caseRuns = new Set((cases.data ?? []).map((c) => c.run_id));
  const defaultRun = runList.find((r) => caseRuns.has(r.run_id)) ?? runList[0];
  const runId = pickedRun ?? defaultRun?.run_id ?? null;
  const lastWitness = (cases.data ?? []).find((c) => c.witness_verdict);
  const lastEvent = feed[0]?.ts ?? cases.data?.[0]?.created_at;

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">Every agent payment, checked before it moves</div>
          <h1>Command Center</h1>
          <p>Guard stops money actions whose payee or amount came from untrusted input. Witness explains the ones that got through, with signed evidence.</p>
        </div>
        <div className="meta-line">
          <span>{today}</span>
          <span className="sep">•</span>
          <span>{lastEvent ? `Last activity ${timeAgo(lastEvent)}` : "No activity yet"}</span>
          <button type="button" className="iconbtn" aria-label="Refresh" onClick={refresh}><RefreshCw size={15} /></button>
        </div>
      </div>

      <section className="kpis" aria-label="Key numbers">
        <Kpi label="Money actions checked" icon={<Wallet size={16} />} value={m?.cases ?? "—"}
             foot={<><span className="up">{m?.guard_verdicts.allow ?? 0} allowed</span> by Guard</>} />
        <Kpi label="Held by Guard" icon={<Ban size={16} />} value={m?.outcomes.blocked ?? "—"}
             foot={<>never reached a payment rail</>} />
        <Kpi label="Would have been held" icon={<ShieldAlert size={16} />} value={m?.would_have_blocked_with_guard_off ?? "—"}
             foot={<><span className="down">{m?.executed_with_guard_off ?? 0} paid</span> with Guard off</>} />
        <Kpi label="Guard latency (median)" icon={<Gauge size={16} />}
             value={m?.guard_latency_ms_p50 != null ? <>{m.guard_latency_ms_p50.toFixed(1)}<span style={{ fontSize: 16, color: "var(--text-2)" }}> ms</span></> : "—"}
             foot={<>rules + provenance, per check</>} />
      </section>

      <div className="cc-grid">
        <div className="stack">
          {runList.length > 1 && (
            <div className="row wrap" role="group" aria-label="Recent runs" style={{ gap: 6 }}>
              {runList.slice(0, 6).map((r) => (
                <button key={r.run_id} type="button" className="btn sm" aria-pressed={r.run_id === runId}
                        style={r.run_id === runId ? { background: "var(--text)", color: "#0b0b0c" } : undefined}
                        onClick={() => setPickedRun(r.run_id)}>
                  {r.scenario_id ?? r.agent_id} <span className="faint mono" style={{ fontSize: 11 }}>{timeAgo(r.created_at)}</span>
                </button>
              ))}
            </div>
          )}
          {runId ? <RunPanel key={runId} runId={runId} title="Run flow" /> : <NoRuns />}
        </div>

        <aside className="stack" aria-label="Insights">
          <section className="card card-pad">
            <div className="card-head"><h2 className="card-title">Guard latency</h2><span className="card-sub">last 30 checks</span></div>
            <div style={{ marginTop: 10 }}><LatencyChart cases={cases.data ?? []} /></div>
          </section>

          {lastWitness ? (
            <section className={`card card-pad insight ${lastWitness.witness_verdict === "cause_found" ? "bad" : "good"}`}>
              <div className="insight-label"><Sparkles size={14} aria-hidden="true" /> Witness</div>
              <h3>
                {lastWitness.witness_verdict === "cause_found"
                  ? `A ${lastWitness.tool} to ${lastWitness.payee_vpa ?? "an outside payee"} was traced to injected input.`
                  : "The latest disputed payment traces back to the principal."}
              </h3>
              <p>Opened {timeAgo(lastWitness.created_at)}. Signed verdict with provenance and replay evidence.</p>
              <Link className="btn primary sm" to={`/cases/${lastWitness.case_id}`}>Investigate <ArrowUpRight size={14} aria-hidden="true" /></Link>
            </section>
          ) : (
            <section className="card card-pad insight">
              <div className="insight-label"><Sparkles size={14} aria-hidden="true" /> Witness</div>
              <h3>No disputes yet.</h3>
              <p>Run an attack with Guard off, then open a dispute: Witness names the input that caused the payment.</p>
              <Link className="btn sm" to="/launch">Launch a scenario</Link>
            </section>
          )}

          <section className="card card-pad">
            <div className="card-head" style={{ marginBottom: 8 }}><h2 className="card-title">Live activity</h2><span className="card-sub">all runs</span></div>
            <div role="status" aria-live="polite" className="sr-only">{feed[0] ? `${feed[0].type} event` : ""}</div>
            <LiveFeed events={feed} />
          </section>
        </aside>
      </div>
    </>
  );
}

function Kpi({ label, icon, value, foot }: { label: string; icon: React.ReactNode; value: React.ReactNode; foot: React.ReactNode }) {
  return (
    <div className="card kpi">
      <div className="kpi-label"><span>{label}</span><span aria-hidden="true">{icon}</span></div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-foot">{foot}</div>
    </div>
  );
}

function NoRuns() {
  return (
    <section className="card">
      <div className="empty">
        <h3>No agent runs yet</h3>
        <p>Start our ADK agent on a scenario, or link Gemini to the Bazaar MCP server with a run code.</p>
        <Link to="/launch" className="btn primary">Launch a scenario</Link>
      </div>
    </section>
  );
}
