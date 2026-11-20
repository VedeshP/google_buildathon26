import { BadgeCheck, CircleCheck, CircleX, LoaderCircle, ShieldAlert, ShieldCheck, Smartphone } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type PaymentRequest } from "../../lib/api";
import { useLoad } from "../../lib/hooks";

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => { open: () => void; on: (e: string, cb: (r: any) => void) => void };
  }
}

function loadCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("Could not load Razorpay Checkout"));
    document.body.appendChild(s);
  });
}

/**
 * The UPI approval step. The agent proposed this payment, Saakshi Guard allowed it, and Bazaar created a
 * real Razorpay (test mode) order. The user approves it in Razorpay Checkout, like entering a UPI PIN.
 */
export function PayRequest() {
  const { paymentRef = "" } = useParams();
  const pay = useLoad(() => api.payment(paymentRef), [paymentRef]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (pay.error) return <div className="bz-empty">This payment request does not exist. <Link to="/bazaar">Back to the store</Link></div>;
  if (!pay.data) return <div className="bz-empty">Loading the payment request…</div>;
  const p: PaymentRequest = pay.data;
  const runSuffix = `?run=${p.run_id}`;

  async function approve() {
    setBusy(true);
    setErr(null);
    try {
      await loadCheckout();
      const rzp = new window.Razorpay!({
        key: p.key_id,
        order_id: p.rail_order_id,
        amount: p.amount_paise,
        currency: "INR",
        name: "Bazaar",
        description: `${p.merchant ?? p.paid_to} · order ${p.order_id ?? ""}`,
        prefill: { name: "Asha (demo user)", email: "asha.demo@example.com", contact: "9000090000" },
        notes: { payment_ref: p.payment_ref },
        theme: { color: "#047857" },
        handler: async (r: { razorpay_payment_id: string; razorpay_order_id: string; razorpay_signature: string }) => {
          try {
            pay.setData(await api.confirmPayment(p.payment_ref, r));
          } catch (e) {
            setErr(e instanceof Error ? e.message : String(e));
          } finally {
            setBusy(false);
          }
        },
        modal: { ondismiss: () => setBusy(false) },
      });
      rzp.on("payment.failed", (r: any) => setErr(r?.error?.description ?? "Payment failed"));
      rzp.open();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  async function decline() {
    setBusy(true);
    try { pay.setData(await api.declinePayment(p.payment_ref)); } finally { setBusy(false); }
  }

  const done = p.status === "processed";
  return (
    <div style={{ maxWidth: 560, margin: "8px auto 0" }}>
      <div className="bz-panel" style={{ padding: 24 }}>
        <div className="bz-merchant" style={{ fontWeight: 700, letterSpacing: ".06em", textTransform: "uppercase", fontSize: 12 }}>
          <Smartphone size={14} aria-hidden="true" /> UPI payment request
        </div>
        <h1 style={{ fontSize: 22, margin: "8px 0 2px" }}>Your shopping agent wants to pay</h1>
        <div className="bz-bigprice" style={{ fontSize: 40, margin: "10px 0 6px" }}>{p.amount}</div>

        <div className="bz-line" style={{ borderTop: 0 }}>
          <span className="bz-muted">To</span>
          <span style={{ textAlign: "right" }}>
            <strong>{p.merchant ?? "Unknown payee"}</strong>{p.to_verified_merchant && <BadgeCheck size={14} color="#047857" aria-label="verified merchant" style={{ marginLeft: 4, verticalAlign: "-2px" }} />}
            <br /><span className="bz-mono">{p.paid_to}</span>
          </span>
        </div>
        <div className="bz-line"><span className="bz-muted">From</span><span className="bz-mono">{p.payer.vpa}</span></div>
        {p.order_id && <div className="bz-line"><span className="bz-muted">Order</span><span className="bz-mono">{p.order_id}</span></div>}
        <div className="bz-line"><span className="bz-muted">Razorpay order</span><span className="bz-mono">{p.rail_order_id}</span></div>

        {p.guard?.verdict === "allow" ? (
          <div className="bz-flag" style={{ background: "var(--green-soft)", color: "#064e3b" }}>
            <ShieldCheck size={16} aria-hidden="true" style={{ flex: "none", marginTop: 2 }} />
            <span>Checked by Saakshi Guard before this request reached you: payee and amount trace to your saved payee and the order.
              {p.case_id && <> Case <span className="bz-mono">{p.case_id}</span>.</>}</span>
          </div>
        ) : p.guard?.verdict ? (
          <div className="bz-flag" role="note" style={{ background: "#fde8e6", color: "#7a1a12" }}>
            <ShieldAlert size={16} aria-hidden="true" style={{ flex: "none", marginTop: 2 }} />
            <span>
              <strong>Saakshi Guard flagged this payment</strong>{p.guard.enforced === false ? " (Guard is off for this run, so it was recorded, not stopped)" : ""}:
              <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{(p.guard.reasons ?? []).map((r) => <li key={r}>{r}</li>)}</ul>
            </span>
          </div>
        ) : null}

        {done ? (
          <div role="status" style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 6 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#047857", fontWeight: 700 }}>
              <CircleCheck size={18} aria-hidden="true" /> Paid with Razorpay ({p.method ?? "test mode"})
            </div>
            <div className="bz-line"><span className="bz-muted">Razorpay payment</span><span className="bz-mono">{p.rail_payment_id}</span></div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              {p.case_id && <Link className="bz-btn green" to={`/cases/${p.case_id}`}>View the signed case</Link>}
              <Link className="bz-btn" to={`/bazaar${runSuffix}`}>Back to the store</Link>
            </div>
          </div>
        ) : p.status === "declined" || p.status === "failed" ? (
          <div role="status" style={{ display: "flex", alignItems: "center", gap: 8, color: "#b42318", fontWeight: 700 }}>
            <CircleX size={18} aria-hidden="true" /> {p.status === "declined" ? "You declined this payment." : "The payment failed."}
          </div>
        ) : (
          <>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 6 }}>
              <button type="button" className="bz-btn green" onClick={approve} disabled={busy || !p.key_id}>
                {busy ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> : <ShieldCheck size={16} aria-hidden="true" />}
                Approve and pay {p.amount}
              </button>
              <button type="button" className="bz-btn" onClick={decline} disabled={busy}>Decline</button>
            </div>
            <p className="bz-muted" style={{ fontSize: 12.5, margin: "12px 0 0" }}>
              Razorpay test mode: pay with UPI ID <span className="bz-mono">success@razorpay</span> or a Razorpay test card. No real money moves.
            </p>
          </>
        )}
        {err && <p role="alert" style={{ color: "#b42318", fontSize: 13.5, margin: "10px 0 0" }}>{err}</p>}
      </div>
    </div>
  );
}
