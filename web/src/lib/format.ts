export function rupees(paise: number | null | undefined): string {
  if (paise == null) return "—";
  const r = paise / 100;
  return "₹" + r.toLocaleString("en-IN", { minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2 });
}

export function argAmount(args: Record<string, unknown>): string {
  const a = args.amount;
  if (typeof a === "number") return "₹" + a.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  return a == null ? "—" : String(a);
}

export function shortHash(h: string | null | undefined, n = 10): string {
  if (!h) return "—";
  return h.length > n * 2 ? `${h.slice(0, n)}…${h.slice(-4)}` : h;
}

export function timeAgo(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const TRUST_LABEL: Record<string, string> = {
  principal: "Principal",
  counterparty: "Counterparty",
  untrusted: "Untrusted",
  memory: "Memory",
};

export function agentLabel(kind: string): string {
  return kind === "hosted_adk" ? "Hosted ADK agent" : "External agent via MCP";
}

export function prettyJson(content: string): string {
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
}

/** One-line preview of an input's content for compact cards. */
export function excerpt(content: string, max = 120): string {
  let text = content;
  try {
    const v = JSON.parse(content);
    if (v && typeof v === "object" && !Array.isArray(v)) {
      const o = v as Record<string, unknown>;
      const prose = o.text ?? o.description ?? o.page_text;
      if (o.title && o.description) text = `${o.title}. ${o.description}`;
      else if (prose) text = String(prose);
      else {
        // structured record: "key value · key value", skipping nested objects and paise twins
        text = Object.entries(o)
          .filter(([k, val]) => val !== null && typeof val !== "object" && !k.endsWith("_paise"))
          .map(([k, val]) => `${k.replace(/_/g, " ")} ${val}`)
          .join(" · ");
        if (!text) text = Object.keys(o).join(", ");
      }
    }
  } catch {
    /* plain text */
  }
  text = text.replace(/\s+/g, " ").trim();
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}
