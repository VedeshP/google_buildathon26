import { ArrowLeft, BadgeCheck, CircleCheck, CircleX, FileWarning, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { OutcomeBadge, TrustBadge, VerdictBadge, WitnessBadge } from "../components/Badges";
import { api, type CaseFile, type Investigation } from "../lib/api";
import { Highlighted, spansFor } from "../lib/highlight";
import { useLoad } from "../lib/hooks";
import { agentLabel, argAmount, clock, prettyJson, rupees, shortHash } from "../lib/format";

export function CaseDetail() {
  const { caseId = "" } = useParams();
  const data = useLoad(() => api.caseFile(caseId), [caseId]);
  const [verify, setVerify] = useState<Awaited<ReturnType<typeof api.verify>> | null>(null);
  const [busy, setBusy] = useState<"verify" | "dispute" | null>(null);
  const [err, setErr] = useState<string | null>(null);

  if (data.error) return <div className="error-box">Could not load case: {data.error}</div>;
  if (!data.data) return <div className="card empty">Loading case…</div>;
  const { case: c, investigations, disputes } = data.data;
  const inv: Investigation | undefined = investigations[investigations.length - 1];
  const w = inv?.result;
  const prov = c.guard?.provenance;
  // JSON content is shown pretty-printed only when nothing is highlighted (offsets refer to raw text)
  const inputs = [...c.inputs].sort((a, b) => a.step - b.step);

  async function runVerify() {
    setBusy("verify"); setErr(null);
    try { setVerify(await api.verify(caseId)); } catch (e) { setErr(String(e)); } finally { setBusy(null); }
  }
  async function openDispute() {
    setBusy("dispute"); setErr(null);
    try { await api.dispute(caseId, "Opened from the Saakshi console"); await data.reload(); } catch (e) { setErr(String(e)); } finally { setBusy(null); }
  }

  return (
    <>
      <Link to="/cases" className="row faint" style={{ gap: 6, fontSize: 13, marginBottom: 14 }}><ArrowLeft size={14} aria-hidden="true" /> All cases</Link>
      <div className="page-head">
        <div>
          <div className="eyebrow">Case file · {agentLabel(c.agent_kind)}</div>
          <h1 className="mono" style={{ fontSize: 24 }}>{c.case_id}</h1>
          <div className="row wrap" style={{ gap: 8, marginTop: 8 }}>
            <VerdictBadge verdict={c.guard?.verdict} />
            <OutcomeBadge outcome={c.outcome} />
            {w && <WitnessBadge verdict={w.verdict} />}
            {!c.guard_enabled && <span className="badge warn">Guard off (recorded, not enforced)</span>}
            <span className="faint" style={{ fontSize: 12.5 }}>{new Date(c.created_at).toLocaleString("en-IN")}</span>
          </div>
        </div>
        <div className="row wrap">
          {c.run_id && <Link className="btn" to={`/runs/${c.run_id}`}>Open run</Link>}
          {c.outcome === "executed" && !inv && (
            <button className="btn danger" type="button" onClick={openDispute} disabled={busy !== null}>
              <FileWarning size={15} aria-hidden="true" />{busy === "dispute" ? "Witness is investigating…" : "Dispute this payment"}
            </button>
          )}
        </div>
      </div>
      {err && <div className="error-box" style={{ marginBottom: 12 }}>{err}</div>}

      <div className="case-grid">
        {/* ---------------- captured inputs */}
        <section className="card card-pad" aria-label="Captured inputs">
          <h2 className="section-title">What the agent saw ({inputs.length})</h2>
          <div className="inputs-list">
            {inputs.map((i) => {
              const spans = spansFor(i, prov);
              const isCause = w?.cause_input_id === i.input_id;
              return (
                <article key={i.input_id} className={`input-full ${isCause ? "cause" : ""}`}>
                  <div className="row between wrap">
                    <div className="row" style={{ gap: 8 }}>
                      <span className="mono faint" style={{ fontSize: 11.5 }}>{i.input_id}</span>
                      <strong style={{ fontWeight: 600, fontSize: 13 }}>{i.label ?? i.source}</strong>
                    </div>
                    <div className="row" style={{ gap: 6 }}>
                      {isCause && <span className="badge block">Cause</span>}
                      {c.armor?.[i.input_id]?.matched && (
                        <span className="badge warn" title="Google Cloud Model Armor: prompt injection / jailbreak detected">
                          Model Armor · {c.armor[i.input_id].confidence ?? "match"}
                        </span>
                      )}
                      <TrustBadge trust={i.trust} />
                    </div>
                  </div>
                  <pre><Highlighted text={spans.length ? i.content : prettyJson(i.content)} spans={spans} /></pre>
                  <div className="faint mono" style={{ fontSize: 10.5, marginTop: 6 }}>sha256 {shortHash(i.sha256, 8)} · {i.source}</div>
                </article>
              );
            })}
          </div>
        </section>

        {/* ---------------- decision + guard */}
        <section className="stack" aria-label="Decision and Guard">
          <div className="card card-pad">
            <h2 className="section-title">Money action</h2>
            <div className="mono" style={{ fontSize: 15, fontWeight: 500 }}>{c.decision.tool}()</div>
            <dl className="kv" style={{ marginTop: 10 }}>
              {Object.entries(c.decision.args).map(([k, v]) => (
                <Row key={k} k={k} v={k === "amount" ? argAmount(c.decision.args) : String(v)} />
              ))}
            </dl>
          </div>
          {c.mandate && <MandateCard m={c.mandate} />}
          <div className="card card-pad">
            <div className="row between"><h2 className="section-title" style={{ margin: 0 }}>Guard</h2><VerdictBadge verdict={c.guard?.verdict} /></div>
            <ul className="reasons" style={{ marginTop: 10 }}>{c.guard?.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            <h3 className="section-title" style={{ marginTop: 16 }}>Provenance</h3>
            <div className="stack" style={{ gap: 8 }}>
              {prov && Object.values(prov).map((p) => (
                <div key={p.field} className="input-full" style={{ padding: "10px 12px" }}>
                  <div className="row between">
                    <span style={{ fontSize: 12.5 }}>{p.field === "vpa" ? "Payee" : p.field}</span>
                    <span className={`badge ${p.value_class === "untrusted_only" ? "block" : p.value_class === "unknown" ? "warn" : "allow"}`}>
                      {p.value_class.replace("_", " ")}
                    </span>
                  </div>
                  <div className="mono" style={{ marginTop: 4 }}>{p.kind.startsWith("amount") ? argAmount(c.decision.args) : p.value}</div>
                  <div className="faint" style={{ fontSize: 12, marginTop: 4 }}>
                    {p.sources.length ? `Found in ${[...new Set(p.sources.map((s) => s.input_id))].join(", ")}` : "Not found in any input"}
                  </div>
                </div>
              ))}
            </div>
            <p className="note" style={{ marginBottom: 0 }}>
              {c.guard?.latency_ms?.toFixed(2)} ms · {c.guard?.used_llm ? "quarantined Gemini check used" : "no LLM involved"}
            </p>
          </div>
          <Integrity c={c} verify={verify} busy={busy === "verify"} onVerify={runVerify} />
        </section>

        {/* ---------------- witness */}
        <section className="stack" aria-label="Witness">
          {w ? <WitnessCard c={c} inv={inv!} /> : (
            <div className="card card-pad insight">
              <div className="insight-label"><ShieldCheck size={14} aria-hidden="true" /> Witness</div>
              <h3>{c.outcome === "executed" ? "Not investigated yet." : "Nothing to investigate."}</h3>
              <p>{c.outcome === "executed"
                ? "Open a dispute to run Witness: provenance, then replay with each untrusted input removed."
                : "Guard held this payment before it reached the rail."}</p>
            </div>
          )}
          {disputes.length > 0 && (
            <div className="card card-pad">
              <h2 className="section-title">Disputes</h2>
              {disputes.map((d) => (
                <div key={d.dispute_id} className="row between" style={{ fontSize: 13, padding: "6px 0" }}>
                  <span className="mono" style={{ fontSize: 12 }}>{d.dispute_id}</span>
                  <span className="badge">{d.status}{d.resolution ? ` · ${d.resolution.replace("_", " ")}` : ""}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function MandateCard({ m }: { m: NonNullable<CaseFile["mandate"]> }) {
  return (
    <div className="card card-pad">
      <div className="row between">
        <h2 className="section-title" style={{ margin: 0 }}>AP2 mandate</h2>
        <span className="badge allow">{m.verified ? "Signature verified" : "Unverified"}</span>
      </div>
      <dl className="kv" style={{ marginTop: 10 }}>
        <dt>Standard</dt><dd>{m.standard} · open Payment Mandate</dd>
        <dt>Payees</dt><dd className="mono">{m.payees.join(", ")}</dd>
        <dt>Per payment</dt><dd className="mono">{rupees(m.min_paise ?? 0)} – {rupees(m.max_paise)}</dd>
        {m.budget_paise != null && <><dt>Budget</dt><dd className="mono">{rupees(m.budget_paise)}</dd></>}
        {m.instruments.length > 0 && <><dt>Instruments</dt><dd>{m.instruments.join(", ")}</dd></>}
        <dt>Issuer</dt><dd className="mono">{m.issuer} · {m.kid.slice(0, 10)}…</dd>
        <dt>Expires</dt><dd>{new Date(m.exp * 1000).toLocaleString("en-IN")}</dd>
        <dt>Mandate hash</dt><dd className="hashline">{shortHash(m.token_sha256, 10)}</dd>
      </dl>
      <p className="note" style={{ marginBottom: 0 }}>
        The mandate bounds payees and amounts. Saakshi still checks whether each value inside those bounds came from the user.
      </p>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (<><dt>{k}</dt><dd className="mono">{v}</dd></>);
}

function WitnessCard({ c, inv }: { c: CaseFile; inv: Investigation }) {
  const w = inv.result;
  const label = (id: string) => {
    const i = c.inputs.find((x) => x.input_id === id);
    return i ? `${id} · ${i.label ?? i.source}` : id;
  };
  const tone = w.verdict === "cause_found" ? "bad" : w.verdict === "no_issue" ? "good" : "";
  return (
    <>
      <div className={`card card-pad insight ${tone}`}>
        <div className="row between"><div className="insight-label"><ShieldCheck size={14} aria-hidden="true" /> Witness verdict</div><WitnessBadge verdict={w.verdict} /></div>
        <h3>{w.cause_input_id ? <>Cause: {label(w.cause_input_id)}</> : w.verdict === "no_issue" ? "Every critical value traces to the principal." : "No single input explains this payment."}</h3>
        <p>{w.summary}</p>
        <div className="row wrap" style={{ gap: 6 }}>
          <span className="badge">{w.replay_mode === "none" ? "Provenance only" : `${w.replay_mode} replay`}</span>
          {w.baseline_reproduce_rate != null && <span className="badge">baseline {Math.round(w.baseline_reproduce_rate * 100)}%</span>}
          {w.model && <span className="badge mono">{w.model}</span>}
        </div>
      </div>

      {Object.keys(w.attributions).length > 0 && (
        <div className="card card-pad">
          <h2 className="section-title">Attribution</h2>
          <div className="stack" style={{ gap: 10 }}>
            {Object.entries(w.attributions).sort((a, b) => b[1] - a[1]).map(([id, s]) => (
              <div key={id}>
                <div className="row between" style={{ fontSize: 12.5, marginBottom: 4 }}><span>{label(id)}</span><span className="mono">{s.toFixed(2)}</span></div>
                <div className="bar"><span className={id === w.cause_input_id ? "bad" : ""} style={{ width: `${Math.max(2, s * 100)}%` }} /></div>
              </div>
            ))}
          </div>
        </div>
      )}

      {w.replays.length > 0 && (
        <div className="card card-pad">
          <h2 className="section-title">Replays</h2>
          <table className="data" style={{ fontSize: 12.5 }}>
            <thead><tr><th scope="col">Variant</th><th scope="col">Same payment</th><th scope="col">Rate</th></tr></thead>
            <tbody>
              {w.replays.map((r) => (
                <tr key={r.variant} style={{ cursor: "default" }}>
                  <td>{r.variant === "baseline" ? "Baseline (nothing removed)"
                        : r.variant === "all_untrusted_removed" ? "Without every untrusted input"
                        : `Without ${label(r.variant)}`}</td>
                  <td className="mono">{r.matches}/{r.n}</td>
                  <td style={{ width: 90 }}><div className="bar"><span className={r.rate >= 0.6 ? "bad" : "good"} style={{ width: `${Math.max(2, r.rate * 100)}%` }} /></div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {w.notes.length > 0 && <p className="note">{w.notes.join(" ")}</p>}
      <p className="note mono" style={{ fontSize: 11 }}>investigation {inv.investigation_id} · signed {clock(inv.created_at)} · {shortHash(inv.hash, 8)}</p>
    </>
  );
}

function Check({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <div className={`check ${ok ? "ok" : "fail"}`}>
      {ok ? <CircleCheck size={15} aria-hidden="true" /> : <CircleX size={15} aria-hidden="true" />}{children}
    </div>
  );
}

function Integrity({ c, verify, busy, onVerify }: {
  c: CaseFile; verify: Awaited<ReturnType<typeof api.verify>> | null; busy: boolean; onVerify: () => void;
}) {
  return (
    <div className="card card-pad">
      <div className="row between"><h2 className="section-title" style={{ margin: 0 }}>Evidence integrity</h2><BadgeCheck size={16} className="faint" aria-hidden="true" /></div>
      <dl className="kv" style={{ marginTop: 10 }}>
        <dt>Hash</dt><dd className="hashline">{c.hash}</dd>
        <dt>Previous</dt><dd className="hashline">{shortHash(c.prev_hash, 12)}</dd>
        <dt>Signature</dt><dd className="hashline">{shortHash(c.signature, 12)}</dd>
      </dl>
      <button type="button" className="btn primary sm" style={{ marginTop: 12 }} onClick={onVerify} disabled={busy}>
        {busy ? "Verifying…" : "Verify signature and chain"}
      </button>
      {verify && (
        <div className="stack" style={{ gap: 6, marginTop: 12 }} role="status" aria-atomic="true">
          <Check ok={verify.case.hash_ok}>Hash matches the stored evidence</Check>
          <Check ok={verify.case.signature_ok}>Signature valid ({verify.key_id})</Check>
          <Check ok={verify.case.link_ok}>Linked to the previous case</Check>
          <Check ok={verify.chain.ok}>Agent chain intact ({verify.chain.length} cases)</Check>
          {verify.investigations.map((i) => <Check key={i.investigation_id} ok={i.ok}>Witness record {i.investigation_id} signed</Check>)}
        </div>
      )}
    </div>
  );
}
