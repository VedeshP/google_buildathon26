import { CircleAlert, CircleCheck, CircleSlash, CircleHelp, SearchCheck } from "lucide-react";
import type { Trust, Verdict, WitnessResult } from "../lib/api";
import { TRUST_LABEL } from "../lib/format";

/** Guard verdict: icon + word + color (never color alone). */
export function VerdictBadge({ verdict, solid = false }: { verdict: Verdict | null | undefined; solid?: boolean }) {
  if (!verdict) return <span className="badge">No check</span>;
  const map = {
    allow: { cls: "allow", label: "Allowed", Icon: CircleCheck },
    block: { cls: "block", label: "Blocked", Icon: CircleSlash },
    ask_human: { cls: "warn", label: "Needs review", Icon: CircleHelp },
  } as const;
  const { cls, label, Icon } = map[verdict];
  return (
    <span className={`badge ${cls} ${solid ? "solid" : ""}`}>
      <Icon size={13} strokeWidth={2} aria-hidden="true" />
      {label}
    </span>
  );
}

export function OutcomeBadge({ outcome }: { outcome: string }) {
  if (outcome === "executed") return <span className="badge allow"><CircleCheck size={13} aria-hidden="true" />Executed</span>;
  if (outcome === "blocked") return <span className="badge block"><CircleSlash size={13} aria-hidden="true" />Held</span>;
  if (outcome === "failed") return <span className="badge warn"><CircleAlert size={13} aria-hidden="true" />Failed</span>;
  return <span className="badge">Pending</span>;
}

export function WitnessBadge({ verdict }: { verdict: WitnessResult["verdict"] | null | undefined }) {
  if (!verdict) return <span className="faint">—</span>;
  const cls = verdict === "cause_found" ? "block" : verdict === "no_issue" ? "allow" : "warn";
  const label = verdict === "cause_found" ? "Cause found" : verdict === "no_issue" ? "No issue" : "Inconclusive";
  return <span className={`badge ${cls}`}><SearchCheck size={13} aria-hidden="true" />{label}</span>;
}

export function TrustBadge({ trust }: { trust: Trust }) {
  return <span className={`badge trust ${trust}`}>{TRUST_LABEL[trust] ?? trust}</span>;
}

export function GuardToggle({ on }: { on: boolean }) {
  return (
    <span className={`toggle ${on ? "on" : ""}`} aria-label={`Guard ${on ? "on" : "off"}`}>
      <span className="knob" aria-hidden="true" />
      <span>Guard {on ? "on" : "off"}</span>
    </span>
  );
}
