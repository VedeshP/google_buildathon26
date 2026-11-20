import { ArrowUpRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { useEventStream, useLoad, useThrottled } from "../lib/hooks";
import { argAmount } from "../lib/format";
import { VerdictBadge } from "./Badges";
import { FlowCanvas } from "./FlowCanvas";

/** One run, live: the flow canvas for the selected money action, refreshed on every run event. */
export function RunPanel({ runId, title = "Run", showOpen = true }: { runId: string; title?: string; showOpen?: boolean }) {
  const { data, error, reload } = useLoad(() => api.run(runId), [runId]);
  const [picked, setPicked] = useState<string | null>(null);
  const refresh = useThrottled(() => void reload(), 350);
  const live = useEventStream(runId, refresh);

  if (error) return <div className="card card-pad error-box">Could not load run: {error}</div>;
  if (!data) return <div className="card"><div className="empty">Loading run…</div></div>;

  const cases = [...data.cases].sort((a, b) => a.created_at.localeCompare(b.created_at));
  const kase = cases.find((c) => c.case_id === picked) ?? cases[cases.length - 1] ?? null;

  return (
    <section className="card canvas-card" aria-label={title}>
      <div className="canvas-toolbar">
        <div className="row wrap" style={{ gap: 12 }}>
          <h2 className="card-title">{title}</h2>
          <span className="badge"><span className={`dot ${live ? "live" : "off"}`} aria-hidden="true" />{live ? "Live" : "Reconnecting"}</span>
          <span className="card-sub">{data.run.label ?? data.run.scenario_id}</span>
        </div>
        <div className="row wrap" style={{ gap: 6 }}>
          {cases.length > 1 && cases.map((c, i) => (
            <button key={c.case_id} type="button" className="btn sm" aria-pressed={c.case_id === kase?.case_id}
                    style={c.case_id === kase?.case_id ? { borderColor: "var(--text)" } : undefined}
                    onClick={() => setPicked(c.case_id)}>
              #{i + 1} <span className="mono">{argAmount(c.decision.args)}</span> <VerdictBadge verdict={c.guard?.verdict} />
            </button>
          ))}
          {showOpen && <Link className="btn sm" to={`/runs/${runId}`}>Open run <ArrowUpRight size={14} aria-hidden="true" /></Link>}
        </div>
      </div>
      <FlowCanvas run={data.run} inputs={data.inputs} kase={kase} />
    </section>
  );
}
