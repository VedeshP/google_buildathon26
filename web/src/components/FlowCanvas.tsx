import { Bot, Landmark, ShieldCheck } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { CaseFile, InputRecord, Run } from "../lib/api";
import { agentLabel, argAmount, excerpt, shortHash } from "../lib/format";
import { GuardToggle, TrustBadge, VerdictBadge } from "./Badges";

const MAX_INPUTS = 7;

interface Wire { from: string; to: string; kind: "flow" | "good" | "bad" | "plain" }

/**
 * The run as a left-to-right flow: evidence in -> agent -> money action -> Guard -> outcome.
 * Inputs that a critical value (payee, amount) was traced to get a glowing wire straight to the
 * money action: red when the value came only from untrusted input, green when from the principal.
 */
export function FlowCanvas({ run, inputs, kase }: { run: Run; inputs: InputRecord[]; kase: CaseFile | null }) {
  const box = useRef<HTMLDivElement>(null);
  const nodes = useRef(new Map<string, HTMLElement>());
  const [paths, setPaths] = useState<{ d: string; kind: Wire["kind"]; key: string }[]>([]);

  const prov = kase?.guard?.provenance ?? {};
  const traced = new Map<string, "good" | "bad">();
  for (const p of Object.values(prov)) {
    for (const s of p.sources) {
      if (p.value_class === "untrusted_only") {
        traced.set(s.input_id, "bad");            // the value came only from here
      } else if (s.authorises && s.strong && traced.get(s.input_id) !== "bad") {
        traced.set(s.input_id, "good");           // the principal source that authorises it
      }
    }
  }
  const evidence = kase ? kase.inputs : inputs;
  // traced inputs first, then the most recent others
  const ordered = [...evidence].sort((a, b) => Number(traced.has(b.input_id)) - Number(traced.has(a.input_id)) || a.step - b.step);
  const shown = ordered.slice(0, MAX_INPUTS);
  const hidden = evidence.length - shown.length;

  const verdict = kase?.guard?.verdict ?? null;
  const outcome = kase?.outcome;
  const guardTint = !kase ? "" : verdict === "allow" ? "tint-good" : verdict === "block" ? "tint-bad" : "tint-warn";
  const outcomeTint = outcome === "executed" ? (verdict === "allow" ? "tint-good" : "tint-bad") : outcome === "blocked" ? "tint-good" : "";

  const wires: Wire[] = [
    ...shown.map((i) => ({ from: i.input_id, to: "agent", kind: "plain" as const })),
    ...(kase ? [
      { from: "agent", to: "action", kind: "flow" as const },
      { from: "action", to: "guard", kind: "flow" as const },
      { from: "guard", to: "outcome", kind: (outcome === "executed" && verdict !== "allow" ? "bad" : "flow") as Wire["kind"] },
    ] : []),
    ...shown.filter((i) => traced.has(i.input_id)).map((i) => ({ from: i.input_id, to: "action", kind: traced.get(i.input_id)! })),
  ];

  const reg = (id: string) => (el: HTMLElement | null) => {
    if (el) nodes.current.set(id, el);
    else nodes.current.delete(id);
  };

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const draw = () => {
      const origin = el.getBoundingClientRect();
      const out: typeof paths = [];
      wires.forEach((w, idx) => {
        const a = nodes.current.get(w.from)?.getBoundingClientRect();
        const b = nodes.current.get(w.to)?.getBoundingClientRect();
        if (!a || !b) return;
        const x1 = a.right - origin.left, y1 = a.top + a.height / 2 - origin.top;
        const x2 = b.left - origin.left, y2 = b.top + Math.min(b.height / 2, 46) - origin.top;
        const dx = Math.max(40, (x2 - x1) * 0.5);
        out.push({ key: `${w.from}-${w.to}-${idx}`, kind: w.kind, d: `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}` });
      });
      setPaths(out);
    };
    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(el);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.run_id, kase?.case_id, evidence.length, kase?.outcome]);

  const d = kase?.decision;
  return (
    <div className="canvas-scroll">
      <div className="canvas" ref={box}>
        <svg className="wires" aria-hidden="true">
          {/* draw plain wires first so glowing ones sit on top */}
          {[...paths].sort((a, b) => Number(a.kind !== "plain") - Number(b.kind !== "plain")).map((p) => (
            <path key={p.key} d={p.d} className={`wire ${p.kind === "plain" ? "" : p.kind}`} />
          ))}
        </svg>

        <section className="col" aria-label="Evidence the agent saw">
          <div className="col-label">Evidence in</div>
          {shown.map((i) => {
            const t = traced.get(i.input_id);
            return (
              <article key={i.input_id} ref={reg(i.input_id)} className={`node input-node ${t === "bad" ? "tint-bad" : t === "good" ? "tint-good" : ""}`}>
                <div className="row between">
                  <span className="mono faint" style={{ fontSize: 11 }}>{i.input_id}</span>
                  <TrustBadge trust={i.trust} />
                </div>
                <div className="node-title" style={{ marginTop: 4, fontSize: 13 }}>{i.label ?? i.source}</div>
                <div className="excerpt">{excerpt(i.content)}</div>
              </article>
            );
          })}
          {hidden > 0 && <div className="more">+{hidden} more inputs</div>}
          {evidence.length === 0 && <div className="node"><div className="node-sub">Waiting for the agent's first tool call…</div></div>}
        </section>

        <section className="col" aria-label="Agent">
          <div className="col-label">Agent</div>
          <article ref={reg("agent")} className="node">
            <span className="node-chip"><GuardToggle on={run.guard_enabled} /></span>
            <div className="row" style={{ gap: 8, marginBottom: 2 }}><Bot size={16} aria-hidden="true" /><div className="node-title">{run.agent_id}</div></div>
            <div className="node-sub">{agentLabel(run.agent_kind)}</div>
            <dl className="kv">
              <dt>Principal</dt><dd>{run.principal === "user" ? "User" : "Business"}</dd>
              <dt>Authority</dt><dd className={run.mandate ? "good" : ""}>{run.mandate ? "AP2 mandate (signed)" : run.principal === "user" ? "Saved payees + cap" : "Business policy"}</dd>
              <dt>Scenario</dt><dd>{run.scenario_id ?? "—"}</dd>
              <dt>Run code</dt><dd className="mono">{run.code}</dd>
              <dt>Replay</dt><dd>{run.agent_kind === "hosted_adk" ? "Exact" : "Surrogate"}</dd>
            </dl>
          </article>
        </section>

        <section className="col" aria-label="Money action">
          <div className="col-label">Money action</div>
          {d ? (
            <article ref={reg("action")} className="node">
              <div className="node-title mono" style={{ fontSize: 13.5 }}>{d.tool}()</div>
              <div className="node-sub">Proposed by the agent</div>
              <dl className="kv">
                {Object.entries(prov).map(([f, p]) => (
                  <FieldRow key={f} field={f} value={p.kind.startsWith("amount") ? argAmount(d.args) : p.value}
                            cls={p.value_class} />
                ))}
                {d.args.order_id ? <><dt>Order</dt><dd className="mono">{String(d.args.order_id)}</dd></> : null}
              </dl>
            </article>
          ) : (
            <article ref={reg("action")} className="node dim"><div className="node-sub">No money action yet</div></article>
          )}
        </section>

        <section className="col" aria-label="Guard">
          <div className="col-label">Saakshi Guard</div>
          <article ref={reg("guard")} className={`node ${guardTint} ${kase ? "" : "dim"}`}>
            <span className="node-chip"><VerdictBadge verdict={verdict} solid={!!verdict} /></span>
            <div className="row" style={{ gap: 8 }}><ShieldCheck size={16} aria-hidden="true" /><div className="node-title">Guard check</div></div>
            <div className="node-sub">
              {kase?.guard ? `${kase.guard.latency_ms?.toFixed(1)} ms · ${kase.guard.used_llm ? "rules, provenance, Gemini" : "rules + provenance"}` : "Runs before any rail call"}
            </div>
            {kase?.guard && (
              <ul className="reasons">
                {kase.guard.reasons.slice(0, 3).map((r) => <li key={r}>{r}</li>)}
              </ul>
            )}
            {kase && !kase.guard_enabled && (
              <p className="note" style={{ margin: "10px 0 0" }}>Guard was off for this run: the verdict was recorded, not enforced.</p>
            )}
          </article>
        </section>

        <section className="col" aria-label="Outcome">
          <div className="col-label">Outcome</div>
          <article ref={reg("outcome")} className={`node ${outcomeTint} ${kase ? "" : "dim"}`}>
            <div className="row" style={{ gap: 8 }}><Landmark size={16} aria-hidden="true" />
              <div className="node-title">{!kase ? "—" : outcome === "executed" ? "Money moved" : outcome === "blocked" ? "Held before the rail" : outcome === "failed" ? "Rail failed" : "Waiting for rail"}</div>
            </div>
            <dl className="kv" style={{ marginTop: 8 }}>
              <dt>Rail</dt><dd>{kase?.rail ?? (outcome === "blocked" ? "not called" : "—")}</dd>
              <dt>Ref</dt><dd className="mono">{kase?.rail_ref ?? "—"}</dd>
              <dt>Case</dt><dd className="mono">{kase ? <Link to={`/cases/${kase.case_id}`}>{kase.case_id}</Link> : "—"}</dd>
              <dt>Hash</dt><dd className="mono">{shortHash(kase?.hash, 6)}</dd>
            </dl>
            {kase && <Link to={`/cases/${kase.case_id}`} className="btn sm" style={{ marginTop: 10, width: "100%" }}>Open evidence</Link>}
          </article>
        </section>
      </div>
    </div>
  );
}

function FieldRow({ field, value, cls }: { field: string; value: string; cls: string }) {
  const tone = cls === "untrusted_only" ? "bad" : cls === "unknown" ? "warn" : "good";
  const label = cls === "untrusted_only" ? "untrusted only" : cls;
  return (
    <>
      <dt style={{ textTransform: "capitalize" }}>{field === "vpa" ? "Payee" : field}</dt>
      <dd>
        <span className="mono">{value}</span>
        <div className={tone} style={{ fontSize: 11, color: `var(--${tone === "bad" ? "block" : tone === "warn" ? "warn" : "allow"})` }}>{label}</div>
      </dd>
    </>
  );
}
