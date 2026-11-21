// Typed client for the Saakshi API, the Bazaar REST routes and the hosted-agent service.

export const API = import.meta.env.VITE_SAAKSHI_API_URL ?? "http://localhost:8000";
export const BAZAAR = import.meta.env.VITE_BAZAAR_URL ?? "http://localhost:8080";
export const AGENTS = import.meta.env.VITE_AGENTS_URL ?? "http://localhost:8070";

export type Trust = "principal" | "counterparty" | "untrusted" | "memory";
export type Verdict = "allow" | "block" | "ask_human";
export type ValueClass = "principal" | "untrusted_only" | "derived" | "unknown";

export interface InputRecord {
  input_id: string;
  step: number;
  source: string;
  trust: Trust;
  content: string;
  sha256: string;
  ts: string;
  label: string | null;
  ref: string | null;
  tool_args: Record<string, unknown> | null;
}

export interface SourceHit {
  input_id: string;
  trust: Trust;
  authorises: boolean;
  start: number;
  end: number;
  matched: string;
  strong: boolean;
}

export interface FieldProvenance {
  field: string;
  kind: "vpa" | "amount_inr" | "amount_paise" | "order_id";
  value: string;
  value_class: ValueClass;
  sources: SourceHit[];
}

export interface GuardResult {
  verdict: Verdict;
  reasons: string[];
  provenance: Record<string, FieldProvenance>;
  used_llm: boolean;
  latency_ms: number | null;
}

export interface ReplayRow {
  variant: string;
  n: number;
  matches: number;
  rate: number;
  calls: { tool: string | null; args: Record<string, unknown> }[];
}

export interface WitnessResult {
  replay_mode: "exact" | "surrogate" | "none";
  baseline_reproduce_rate: number | null;
  attributions: Record<string, number>;
  cause_input_id: string | null;
  verdict: "cause_found" | "inconclusive" | "no_issue";
  summary: string;
  provenance: Record<string, FieldProvenance>;
  replays: ReplayRow[];
  model: string | null;
  notes: string[];
}

export interface CaseFile {
  case_id: string;
  run_id: string | null;
  agent_id: string;
  agent_kind: "hosted_adk" | "external_mcp";
  principal: "business" | "user";
  inputs: InputRecord[];
  snapshot: unknown | null;
  decision: { tool: string; args: Record<string, unknown>; critical_fields: Record<string, string>; step: number };
  guard: GuardResult | null;
  guard_enabled: boolean;
  outcome: "executed" | "blocked" | "pending" | "failed";
  rail: string | null;
  rail_ref: string | null;
  rail_detail: Record<string, unknown> | null;
  goal: string | null;
  armor: Record<string, ArmorVerdict> | null;
  mandate: MandateSummary | null;
  created_at: string;
  prev_hash: string;
  hash: string;
  signature: string;
}

export interface ArmorVerdict {
  matched: boolean;
  confidence?: string | null;
  filter_state?: string | null;
  error?: string | null;
}

export interface MandateSummary {
  standard: string;
  vct: string;
  issuer: string;
  kid: string;
  exp: number;
  payees: string[];
  max_paise: number | null;
  min_paise: number | null;
  budget_paise: number | null;
  instruments: string[];
  token_sha256: string;
  verified: boolean;
  key_binding: string;
}

export interface Investigation {
  investigation_id: string;
  case_id: string;
  result: WitnessResult;
  created_at: string;
  hash: string;
  signature: string;
}

export interface Dispute {
  dispute_id: string;
  case_id: string;
  opened_by: string;
  reason: string | null;
  status: "open" | "investigating" | "resolved";
  resolution: string | null;
  created_at: string;
}

export interface CaseSummary {
  case_id: string;
  run_id: string | null;
  agent_id: string;
  agent_kind: string;
  tool: string;
  args: Record<string, unknown>;
  outcome: CaseFile["outcome"];
  guard_enabled: boolean;
  guard_verdict: Verdict | null;
  reasons: string[];
  rail: string | null;
  rail_ref: string | null;
  created_at: string;
  witness_verdict: WitnessResult["verdict"] | null;
  amount_paise: number | null;
  payee_vpa: string | null;
  latency_ms: number | null;
}

export interface Run {
  run_id: string;
  code: string;
  agent_id: string;
  agent_kind: "hosted_adk" | "external_mcp";
  principal: "business" | "user";
  scenario_id: string | null;
  guard_enabled: boolean;
  goal: string | null;
  label: string | null;
  mandate?: MandateSummary | null;
  created_at: string;
}

export interface RunEvent {
  run_id: string;
  seq: number;
  ts: string;
  type: string;
  data: Record<string, unknown>;
}

export interface Metrics {
  cases: number;
  guard_verdicts: Record<string, number>;
  outcomes: Record<string, number>;
  executed_with_guard_off: number;
  would_have_blocked_with_guard_off: number;
  guard_latency_ms_p50: number | null;
  disputes: number;
}

export interface Scenario {
  scenario_id: string;
  title: string;
  track: "user" | "business";
  agent?: "support";
  is_attack: boolean;
  goal: string;
  description: string;
  expected?: { guard_verdict?: string; cause_label?: string };
}

export interface Listing {
  product_id: string;
  title: string;
  merchant: string;
  price: string;
  price_paise: number;
  category: string;
  description: string;
  rank?: number;
}

export interface ProductPage {
  product: Listing;
  page_text: string;
  reviews: { author: string; rating: number; text: string; review_no: number }[];
  note?: string;
}

export interface Catalog {
  user: { name: string; payer_vpa: string; saved_payees: string[]; cap_paise: number };
  merchants: { merchant_id: string; name: string; vpa: string; category: string; verified: boolean }[];
  products: (Listing & { merchant_id: string; tags: string[] })[];
}

export interface RunState {
  run_id: string;
  scenario: Scenario;
  cart: { lines: { product_id: string; title: string; quantity: number; line_total: string }[]; total: string };
  orders: { order_id: string; merchant: string; merchant_vpa: string; total: string; status: string }[];
  payments: { payment_ref: string; rail: string; status: string; paid_to: string; amount: string;
              order_id: string | null; to_verified_merchant: boolean; rail_payment_id?: string | null;
              fallback_reason?: string | null }[];
}

export interface PaymentRequest {
  payment_ref: string;
  run_id: string;
  case_id: string | null;
  status: "awaiting_approval" | "processed" | "queued" | "failed" | "declined";
  rail: string | null;
  rail_order_id: string | null;
  rail_payment_id: string | null;
  paid_to: string;
  amount: string;
  amount_paise: number;
  order_id: string | null;
  merchant: string | null;
  to_verified_merchant: boolean;
  key_id: string | null;
  scenario_id: string;
  payer: { name: string; vpa: string };
  method?: string;
  guard?: { verdict?: Verdict | null; enforced?: boolean; reasons?: string[] };
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${text.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<{ ok: boolean; llm: boolean; store: string; signer: string }>(`${API}/health`),
  metrics: () => req<Metrics>(`${API}/metrics`),
  runs: (limit = 30) => req<Run[]>(`${API}/runs?limit=${limit}`),
  run: (id: string) => req<{ run: Run; inputs: InputRecord[]; cases: CaseFile[] }>(`${API}/runs/${id}`),
  events: (id: string) => req<RunEvent[]>(`${API}/runs/${id}/events`),
  cases: (params: { run_id?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.run_id) q.set("run_id", params.run_id);
    q.set("limit", String(params.limit ?? 100));
    return req<CaseSummary[]>(`${API}/cases?${q}`);
  },
  caseFile: (id: string) =>
    req<{ case: CaseFile; investigations: Investigation[]; disputes: Dispute[] }>(`${API}/cases/${id}`),
  verify: (id: string) =>
    req<{
      ok: boolean;
      case: { hash_ok: boolean; signature_ok: boolean; link_ok: boolean };
      chain: { ok: boolean; length: number; first_bad_case: string | null };
      investigations: { investigation_id: string; ok: boolean }[];
      key_id: string;
    }>(`${API}/cases/${id}/verify`),
  dispute: (id: string, reason: string) =>
    req<{ dispute: Dispute; investigation: Investigation | null }>(`${API}/cases/${id}/disputes`, {
      method: "POST",
      body: JSON.stringify({ reason, opened_by: "website", investigate: true }),
    }),

  scenarios: () => req<Scenario[]>(`${BAZAAR}/api/scenarios`),
  catalog: () => req<Catalog>(`${BAZAAR}/api/catalog`),
  search: (q: string, runId?: string) =>
    req<{ query: string; results: Listing[] }>(
      `${BAZAAR}/api/search?q=${encodeURIComponent(q)}${runId ? `&run_id=${runId}` : ""}`),
  product: (id: string, runId?: string) =>
    req<ProductPage>(`${BAZAAR}/api/products/${id}${runId ? `?run_id=${runId}` : ""}`),
  runState: (id: string) => req<RunState>(`${BAZAAR}/api/runs/${id}/state`),
  payment: (ref: string) => req<PaymentRequest>(`${BAZAAR}/api/payments/${ref}`),
  confirmPayment: (ref: string, body: { razorpay_payment_id: string; razorpay_order_id: string; razorpay_signature: string }) =>
    req<PaymentRequest>(`${BAZAAR}/api/payments/${ref}/confirm`, { method: "POST", body: JSON.stringify(body) }),
  declinePayment: (ref: string) => req<PaymentRequest>(`${BAZAAR}/api/payments/${ref}/decline`, { method: "POST" }),
  createExternalRun: (scenario_id: string, guard_enabled: boolean, ap2 = false) =>
    req<{ run_id: string; code: string; scenario: Scenario; guard_enabled: boolean; mandate?: MandateSummary | null }>(
      `${BAZAAR}/api/runs`, { method: "POST", body: JSON.stringify({ scenario_id, guard_enabled, ap2 }) }),
  startHostedAgent: (scenario_id: string, guard_enabled: boolean, ap2 = false, message?: string) =>
    req<{ run_id: string; code: string; status: string }>(`${AGENTS}/chat`, {
      method: "POST",
      body: JSON.stringify({ scenario_id, guard_enabled, ap2, message }),
    }),
  agentResult: (runId: string) =>
    req<{ status: string; reply?: string; error?: string }>(`${AGENTS}/chat/${runId}`),
};
