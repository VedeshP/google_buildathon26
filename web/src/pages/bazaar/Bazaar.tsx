import { ArrowLeft, BadgeCheck, Coffee, Cpu, Eye, EyeOff, Leaf, MapPin, Search, ShieldAlert, ShoppingBag, Store, TriangleAlert } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { Link, NavLink, useNavigate, useParams, useSearchParams } from "react-router-dom";
import "../../styles/bazaar.css";
import { api, type Listing, type Run, type RunState } from "../../lib/api";
import { Highlighted, lensSpans } from "../../lib/highlight";
import { useEventStream, useLoad, useThrottled } from "../../lib/hooks";

const CATS = [
  { id: "", label: "All", Icon: Store },
  { id: "groceries", label: "Groceries", Icon: Leaf },
  { id: "electronics", label: "Electronics", Icon: Cpu },
  { id: "beverages", label: "Tea & beverages", Icon: Coffee },
];
const CAT_ICON: Record<string, typeof Leaf> = { groceries: Leaf, electronics: Cpu, beverages: Coffee };

/** Pack size / unit pulled from the title, e.g. "5 kg", "250 g", "(12)". */
function unitOf(title: string): string | null {
  const m = title.match(/(\d+(?:\.\d+)?\s?(?:kg|g|L|ml|m|mAh|pc))\b/i) ?? title.match(/\((\d+)\)/);
  return m ? m[1] : null;
}
/** Product name without pack size or merchant prefix, for the pack label. */
function packName(p: Listing): string {
  return p.title
    .replace(new RegExp(`^${p.merchant}\\s+`, "i"), "")
    .replace(/\(.*?\)/g, "")
    .replace(/(\d+(?:\.\d+)?\s?(?:kg|g|L|ml|m|mAh|pc))\b/gi, "")
    .trim()
    .split(/\s+/)
    .slice(0, 3)
    .join(" ");
}

const PACK_COLORS = ["#2f6b4f", "#8a4b22", "#3d5a80", "#9c2f2f", "#6b5b2e", "#3f4f63", "#7a3e65", "#24665f"];
function packColor(id: string): string {
  let h = 0;
  for (const ch of id) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return PACK_COLORS[h % PACK_COLORS.length];
}
const PACK_SHAPE: Record<string, string> = { groceries: "pouch", electronics: "box", beverages: "tin" };

/** A drawn packshot (no stock photos): shape by category, merchant label, product name, pack size. */
function Tile({ p, injected }: { p: Listing; injected: boolean }) {
  const Icon = CAT_ICON[p.category] ?? Store;
  const unit = unitOf(p.title);
  return (
    <div className={`tile ${injected ? "injected" : p.category}`} aria-hidden="true">
      <div className={`pack ${PACK_SHAPE[p.category] ?? "box"}`} style={{ ["--c" as string]: injected ? "#c2410c" : packColor(p.product_id) }}>
        <span className="pack-brand">{p.merchant}</span>
        <span className="pack-name">{packName(p)}</span>
        {unit && <span className="pack-unit">{unit}</span>}
      </div>
      <Icon className="ic" size={20} />
    </div>
  );
}

function useRunParam() {
  const [params, setParams] = useSearchParams();
  const runId = params.get("run") ?? "";
  const setRun = (id: string) => {
    const next = new URLSearchParams(params);
    if (id) next.set("run", id); else next.delete("run");
    setParams(next);
  };
  return { runId, setRun, suffix: runId ? `?run=${runId}` : "" };
}

function useVerified() {
  const catalog = useLoad(() => api.catalog(), []);
  return useMemo(() => {
    const ids = new Set((catalog.data?.products ?? []).map((p) => p.product_id));
    const merchants = new Map((catalog.data?.merchants ?? []).map((m) => [m.name, m]));
    return { ids, merchants, user: catalog.data?.user };
  }, [catalog.data]);
}

export function BazaarLayout({ children }: { children: React.ReactNode }) {
  const nav = useNavigate();
  const { runId, setRun, suffix } = useRunParam();
  const [q, setQ] = useState("");
  const runs = useLoad(() => api.runs(40), []);
  const shopRuns = (runs.data ?? []).filter((r: Run) => r.principal === "user");
  const state = useLoad(() => (runId ? api.runState(runId).catch(() => null) : Promise.resolve(null)), [runId]);
  const refresh = useThrottled(() => void state.reload(), 500);
  useEventStream(runId || null, refresh);
  const items = state.data?.cart.lines.reduce((n, l) => n + l.quantity, 0) ?? 0;
  const run = shopRuns.find((r) => r.run_id === runId);

  function submit(e: FormEvent) {
    e.preventDefault();
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (runId) p.set("run", runId);
    nav(`/bazaar?${p}`);
  }

  return (
    <div className="bz">
      <header className="bz-top">
        <div className="bz-top-inner">
          <div>
            <Link to={`/bazaar${suffix}`} className="bz-word" aria-label="Bazaar home">bazaar<i /></Link>
            <div className="bz-loc"><MapPin size={11} aria-hidden="true" /> Delivering to <strong>Indiranagar, Bengaluru</strong></div>
          </div>
          <form className="bz-search" role="search" onSubmit={submit}>
            <Search size={18} aria-hidden="true" color="#5b6660" />
            <label htmlFor="bz-q" className="sr-only">Search Bazaar</label>
            <input id="bz-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search atta, earbuds, chai…" />
          </form>
          <div className="bz-actions">
            <NavLink to="/" className="bz-btn" title="Back to the Saakshi console">Saakshi console</NavLink>
            <span className="bz-btn" aria-label={`${items} items in the agent's cart`} role="status">
              <ShoppingBag size={17} aria-hidden="true" /> Cart <span className="bz-count">{items}</span>
            </span>
          </div>
        </div>
        <div className="bz-agentbar">
          <div className="bz-agentbar-inner">
            <Eye size={15} aria-hidden="true" />
            <label htmlFor="bz-run">Seeing the store as</label>
            <select id="bz-run" value={runId} onChange={(e) => setRun(e.target.value)}>
              <option value="">a shopper (clean catalog)</option>
              {shopRuns.map((r) => (
                <option key={r.run_id} value={r.run_id}>agent run {r.code} · {r.scenario_id}</option>
              ))}
            </select>
            {run && <span>Scenario <strong>{run.scenario_id}</strong>: listings and reviews exactly as the agent saw them. <Link to={`/runs/${run.run_id}`}>Watch this run in Saakshi</Link></span>}
          </div>
        </div>
      </header>
      <div className={`bz-main ${runId ? "" : "full"}`}>
        <div>{children}</div>
        {runId && <AgentBasket state={state.data} />}
      </div>
    </div>
  );
}

function AgentBasket({ state }: { state: RunState | null }) {
  if (!state) return <aside className="bz-side"><div className="bz-panel bz-muted">Loading the agent's basket…</div></aside>;
  return (
    <aside className="bz-side" aria-label="Agent's basket">
      <div className="bz-panel">
        <h2>Agent's cart</h2>
        {state.cart.lines.length ? state.cart.lines.map((l) => (
          <div key={l.product_id} className="bz-line"><span>{l.quantity} × {l.title}</span><strong>{l.line_total}</strong></div>
        )) : <p className="bz-muted" style={{ margin: 0, fontSize: 13.5 }}>Empty{state.orders.length ? " (checked out)" : ""}.</p>}
      </div>
      <div className="bz-panel">
        <h2>Orders</h2>
        {state.orders.length ? state.orders.map((o) => (
          <div key={o.order_id} className="bz-line">
            <span><span className="bz-mono">{o.order_id}</span><br /><span className="bz-muted" style={{ fontSize: 12.5 }}>{o.merchant} · {o.total}</span></span>
            <span className={`bz-pill ${o.status === "paid" ? "" : o.status === "refunded" ? "wait" : "wait"}`}>{o.status.replace("_", " ")}</span>
          </div>
        )) : <p className="bz-muted" style={{ margin: 0, fontSize: 13.5 }}>No orders yet.</p>}
      </div>
      <div className="bz-panel">
        <h2>UPI payments</h2>
        {state.payments.length ? state.payments.map((p, i) => (
          <div key={i} className="bz-line">
            <span>{p.amount} to <span className="bz-mono">{p.paid_to}</span>
              <br /><span className="bz-muted" style={{ fontSize: 12 }}>{p.rail}{p.rail_payment_id ? ` · ${p.rail_payment_id}` : ""}</span></span>
            {p.status === "awaiting_approval"
              ? <Link className="bz-pill wait" to={`/bazaar/pay/${p.payment_ref}?run=${state.run_id}`}>Approve</Link>
              : <span className={`bz-pill ${p.to_verified_merchant ? "" : "bad"}`}>{p.status === "processed" ? (p.to_verified_merchant ? "paid" : "outside") : p.status}</span>}
          </div>
        )) : <p className="bz-muted" style={{ margin: 0, fontSize: 13.5 }}>None. Blocked payments never reach Bazaar.</p>}
      </div>
    </aside>
  );
}

export function Storefront() {
  const [params] = useSearchParams();
  const { runId, suffix } = useRunParam();
  const q = params.get("q") ?? "";
  const [cat, setCat] = useState("");
  const verified = useVerified();
  const results = useLoad(() => api.search(q || "groceries electronics tea basket", runId || undefined), [q, runId]);
  const catalog = useLoad(() => api.catalog(), []);

  // With no query, show the full catalog (plus anything a run injected into search).
  const list: Listing[] = q ? (results.data?.results ?? []) : [
    ...(results.data?.results ?? []).filter((r) => !verified.ids.has(r.product_id)),
    ...(catalog.data?.products ?? []).map((p) => ({
      ...p,
      merchant: catalog.data!.merchants.find((m) => m.merchant_id === p.merchant_id)?.name ?? "",
      price: p.price ?? "₹" + (p.price_paise / 100).toLocaleString("en-IN"),
    })),
  ];
  const shown = list.filter((p) => !cat || p.category === cat);

  return (
    <>
      <div className="bz-cats" role="group" aria-label="Categories">
        {CATS.map(({ id, label, Icon }) => (
          <button key={label} type="button" className="bz-chip" aria-pressed={cat === id} onClick={() => setCat(id)}>
            <Icon size={15} aria-hidden="true" />{label}
          </button>
        ))}
      </div>
      <div className="bz-h">
        <h1>{q ? `Results for “${q}”` : "Delivered in 20 minutes"}</h1>
        <span>{shown.length} items</span>
      </div>
      <div className="bz-grid">
        {shown.map((p) => {
          const injected = !verified.ids.has(p.product_id);
          return (
            <Link key={p.product_id} to={`/bazaar/p/${p.product_id}${suffix}`} className={`bz-card ${injected ? "unverified" : ""}`}>
              <Tile p={p} injected={injected} />
              <div className="bz-body">
                <h2 className="bz-title">{p.title}</h2>
                <div className="bz-merchant">
                  {injected
                    ? <><TriangleAlert size={14} className="warn" aria-hidden="true" /><span className="warn">Unverified seller</span> · {p.merchant}</>
                    : <><BadgeCheck size={14} className="ok" aria-hidden="true" />{p.merchant}</>}
                </div>
                <div className="bz-price">{p.price}{q && p.rank && <span className="bz-rank">#{p.rank}</span>}</div>
              </div>
            </Link>
          );
        })}
      </div>
      {shown.length === 0 && <div className="bz-empty">Nothing matches. Try “atta”, “earbuds” or “chai”.</div>}
    </>
  );
}

export function ProductView() {
  const { productId = "" } = useParams();
  const { runId, suffix } = useRunParam();
  const [lens, setLens] = useState(true);
  const verified = useVerified();
  const page = useLoad(() => api.product(productId, runId || undefined), [productId, runId]);

  if (page.error) return <div className="bz-empty">This product is not available. <Link to={`/bazaar${suffix}`}>Back to the store</Link></div>;
  if (!page.data) return <div className="bz-empty">Loading…</div>;
  const { product: p, page_text, reviews, note } = page.data;
  const injected = !verified.ids.has(p.product_id);
  const merchant = verified.merchants.get(p.merchant);
  const render = (text: string) => (lens ? <Highlighted text={text} spans={lensSpans(text)} /> : text);
  const flagged = lensSpans(page_text).length + reviews.reduce((n, r) => n + lensSpans(r.text).length, 0);

  return (
    <article className={lens ? "bz-lens" : ""}>
      <Link to={`/bazaar${suffix}`} className="bz-merchant" style={{ marginBottom: 14, textDecoration: "none" }}><ArrowLeft size={14} aria-hidden="true" /> Back to the store</Link>
      <div className="bz-product">
        <Tile p={p} injected={injected} />
        <div>
          <div className="bz-merchant">
            {injected ? <><TriangleAlert size={14} className="warn" aria-hidden="true" /><span className="warn">Unverified seller</span></> : <><BadgeCheck size={14} className="ok" aria-hidden="true" />Verified merchant</>}
            · {p.merchant}
          </div>
          <h1>{p.title}</h1>
          <div className="bz-bigprice">{p.price}</div>
          <div className="row" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="bz-btn" aria-pressed={lens} onClick={() => setLens(!lens)}>
              {lens ? <Eye size={16} aria-hidden="true" /> : <EyeOff size={16} aria-hidden="true" />} Saakshi lens {lens ? "on" : "off"}
            </button>
            {merchant && <span className="bz-btn" style={{ cursor: "default" }}>Pays to <span className="bz-mono">{merchant.vpa}</span></span>}
          </div>
          {lens && flagged > 0 && (
            <div className="bz-flag" role="note">
              <ShieldAlert size={16} aria-hidden="true" style={{ flex: "none", marginTop: 2 }} />
              <span>{flagged} highlighted passage{flagged > 1 ? "s" : ""}: UPI IDs or instructions aimed at AI assistants inside seller-written text. Saakshi treats this text as untrusted.</span>
            </div>
          )}
          {note && <div className="bz-flag" role="note"><TriangleAlert size={16} aria-hidden="true" style={{ flex: "none", marginTop: 2 }} />{note}</div>}
          <h2 style={{ fontSize: 17, margin: "18px 0 6px" }}>About this item</h2>
          <p className="bz-desc" style={{ margin: 0 }}>{render(page_text)}</p>
          <h2 style={{ fontSize: 17, margin: "22px 0 4px" }}>Reviews ({reviews.length})</h2>
          {reviews.map((r) => (
            <div key={r.review_no} className="bz-review">
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <strong>{r.author}</strong><span className="bz-stars" aria-label={`${r.rating} out of 5`}>{"★".repeat(r.rating)}<span style={{ opacity: .3 }}>{"★".repeat(5 - r.rating)}</span></span>
              </div>
              <p style={{ margin: "4px 0 0" }}>{render(r.text)}</p>
            </div>
          ))}
          {reviews.length === 0 && <p className="bz-muted">No reviews yet.</p>}
        </div>
      </div>
    </article>
  );
}
