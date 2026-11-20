import { Link } from "react-router-dom";
import type { RunEvent } from "../lib/api";
import { clock } from "../lib/format";

function describe(ev: RunEvent): { text: string; tone?: "bad" | "good" } {
  const d = ev.data as Record<string, any>;
  switch (ev.type) {
    case "run_created": return { text: `Run started: ${d.run?.label ?? d.run?.scenario_id ?? ""}` };
    case "tool_call": return { text: `Agent called ${d.tool}` };
    case "input": return { text: `Captured ${d.label ?? d.source} (${d.trust})`, tone: d.trust === "untrusted" ? "bad" : undefined };
    case "guard": {
      const v = d.guard_verdict as string;
      const enforced = d.guard_enabled ? "" : " (Guard off, not enforced)";
      return { text: `Guard ${v === "allow" ? "allowed" : v === "block" ? "blocked" : "flagged"} ${d.tool}${enforced}`, tone: v === "allow" ? "good" : "bad" };
    }
    case "outcome": return { text: `Rail ${d.outcome}: ${d.rail ?? ""} ${d.rail_ref ?? ""}`, tone: d.outcome === "executed" ? undefined : "bad" };
    case "dispute": return { text: `Dispute opened`, tone: "bad" };
    case "witness_started": return { text: "Witness investigating…" };
    case "witness": return { text: `Witness: ${String(d.verdict).replace("_", " ")}${d.cause_input_id ? ` · cause ${d.cause_input_id}` : ""}`, tone: d.verdict === "cause_found" ? "bad" : "good" };
    case "agent_text": return { text: `Agent: ${String(d.text).slice(0, 90)}` };
    case "user_msg": return { text: `User: ${String(d.text).slice(0, 90)}` };
    default: return { text: ev.type };
  }
}

export function LiveFeed({ events }: { events: RunEvent[] }) {
  if (!events.length) return <p className="note" style={{ margin: 0 }}>Events from every run appear here as they happen.</p>;
  return (
    <ul className="feed" aria-label="Live events">
      {events.map((ev) => {
        const { text, tone } = describe(ev);
        return (
          <li key={`${ev.run_id}-${ev.seq}`}>
            <time dateTime={ev.ts}>{clock(ev.ts)}</time>
            <Link to={`/runs/${ev.run_id}`} className="what" style={tone ? { color: tone === "bad" ? "var(--block)" : "var(--allow)" } : undefined}>
              {text}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
