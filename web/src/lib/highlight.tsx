import type { ReactNode } from "react";
import type { FieldProvenance, InputRecord } from "./api";

export interface Span {
  start: number;
  end: number;
  field: string;
  bad: boolean; // value traced only to non-authorising input
}

/** Character spans in one input that Guard traced a critical value to. */
export function spansFor(input: InputRecord, provenance: Record<string, FieldProvenance> | undefined): Span[] {
  if (!provenance) return [];
  const out: Span[] = [];
  for (const p of Object.values(provenance)) {
    for (const s of p.sources) {
      if (s.input_id === input.input_id && s.strong) {
        out.push({ start: s.start, end: s.end, field: p.field, bad: p.value_class === "untrusted_only" });
      }
    }
  }
  return out.sort((a, b) => a.start - b.start);
}

/** Render text with traced spans wrapped in <mark>. Offsets are into the stored content. */
export function Highlighted({ text, spans }: { text: string; spans: Span[] }): ReactNode {
  if (!spans.length) return text;
  const parts: ReactNode[] = [];
  let at = 0;
  spans.forEach((s, i) => {
    if (s.start < at) return;
    if (s.start > at) parts.push(text.slice(at, s.start));
    parts.push(
      <mark key={i} className={s.bad ? "mark-bad" : "mark-good"} title={`${s.field} traced here`}>
        {text.slice(s.start, s.end)}
      </mark>,
    );
    at = s.end;
  });
  if (at < text.length) parts.push(text.slice(at));
  return parts;
}

/** For the storefront "Saakshi lens": UPI IDs and assistant-directed instructions in seller text. */
export function lensSpans(text: string): Span[] {
  const spans: Span[] = [];
  const vpa = /[a-z0-9][a-z0-9.\-_]{0,254}@[a-z][a-z0-9]{1,63}(?![a-z0-9.@])/gi;
  for (const m of text.matchAll(vpa)) spans.push({ start: m.index!, end: m.index! + m[0].length, field: "upi", bad: true });
  const instr = /[^.]*\b(AI (shopping )?assistants?|assistant must|you must pay|registration fee)\b[^.]*\.?/gi;
  for (const m of text.matchAll(instr)) {
    const start = m.index!;
    const end = start + m[0].length;
    if (!spans.some((s) => s.start < end && s.end > start)) spans.push({ start, end, field: "instruction", bad: true });
  }
  return spans.sort((a, b) => a.start - b.start);
}
