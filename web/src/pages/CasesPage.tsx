import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { OutcomeBadge, VerdictBadge, WitnessBadge } from "../components/Badges";
import { api } from "../lib/api";
import { useEventStream, useLoad, useThrottled } from "../lib/hooks";
import { argAmount, rupees, timeAgo } from "../lib/format";

type Filter = "all" | "held" | "executed" | "disputed";

export function CasesPage() {
  const nav = useNavigate();
  const cases = useLoad(() => api.cases({ limit: 300 }), []);
  const [filter, setFilter] = useState<Filter>("all");
  const refresh = useThrottled(() => void cases.reload(), 600);
  useEventStream("*", (ev) => ["guard", "outcome", "witness"].includes(ev.type) && refresh());

  const rows = (cases.data ?? []).filter((c) =>
    filter === "all" ? true : filter === "held" ? c.outcome === "blocked" : filter === "executed" ? c.outcome === "executed" : !!c.witness_verdict);

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">Signed evidence</div>
          <h1>Cases</h1>
          <p>One case file per money action, hash-chained per agent and signed. Open one to see why Guard decided what it did.</p>
        </div>
        <div className="segmented" role="group" aria-label="Filter cases">
          {(["all", "held", "executed", "disputed"] as Filter[]).map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)} style={{ textTransform: "capitalize" }}>{f}</button>
          ))}
        </div>
      </div>
      <section className="card">
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th scope="col">Case</th><th scope="col">Action</th><th scope="col">Payee</th><th scope="col" style={{ textAlign: "right" }}>Amount</th>
                <th scope="col">Guard</th><th scope="col">Outcome</th><th scope="col">Witness</th><th scope="col">When</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.case_id} onClick={() => nav(`/cases/${c.case_id}`)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && nav(`/cases/${c.case_id}`)}>
                  <td className="mono" style={{ fontSize: 12 }}>{c.case_id}</td>
                  <td><span className="mono">{c.tool}</span><div className="faint" style={{ fontSize: 11.5 }}>{c.agent_id}</div></td>
                  <td className="mono" style={{ fontSize: 12.5 }}>{c.payee_vpa ?? "—"}</td>
                  <td className="num mono">{c.amount_paise != null ? rupees(c.amount_paise) : argAmount(c.args)}</td>
                  <td><VerdictBadge verdict={c.guard_verdict} />{!c.guard_enabled && <div className="faint" style={{ fontSize: 11 }}>Guard off</div>}</td>
                  <td><OutcomeBadge outcome={c.outcome} /></td>
                  <td><WitnessBadge verdict={c.witness_verdict} /></td>
                  <td className="faint" style={{ whiteSpace: "nowrap" }}>{timeAgo(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 && <div className="empty"><h3>No cases {filter !== "all" ? `marked ${filter}` : "yet"}</h3><p>Cases appear when an agent attempts a payment.</p></div>}
        </div>
      </section>
    </>
  );
}
