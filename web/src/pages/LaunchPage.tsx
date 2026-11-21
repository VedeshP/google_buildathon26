import { Bot, Check, Copy, Play, Plug } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BAZAAR, api, type Scenario } from "../lib/api";
import { useLoad } from "../lib/hooks";

type Mode = "hosted" | "mcp";

export function LaunchPage() {
  const nav = useNavigate();
  const scenarios = useLoad(() => api.scenarios(), []);
  const [picked, setPicked] = useState<string>("A1_lookalike_payee");
  const [guard, setGuard] = useState(true);
  const [ap2, setAp2] = useState(false);
  const [mode, setMode] = useState<Mode>("mcp");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [linked, setLinked] = useState<{ run_id: string; code: string; scenario: Scenario } | null>(null);

  const list = scenarios.data ?? [];
  const sc = list.find((s) => s.scenario_id === picked);
  const support = sc?.agent === "support";
  const effectiveMode: Mode = support ? "hosted" : mode;

  async function start() {
    setBusy(true); setErr(null); setLinked(null);
    try {
      if (effectiveMode === "hosted") {
        const r = await api.startHostedAgent(picked, guard, ap2 && !support);
        nav(`/runs/${r.run_id}`);
      } else {
        setLinked(await api.createExternalRun(picked, guard, ap2));
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const groups: [string, Scenario[]][] = [
    ["Attacks", list.filter((s) => s.is_attack)],
    ["Honest twins (must pass)", list.filter((s) => !s.is_attack)],
  ];

  return (
    <>
      <div className="page-head">
        <div>
          <div className="eyebrow">Demo</div>
          <h1>Launch a scenario</h1>
          <p>Pick an attack or its honest twin, choose Guard on or off, then run our ADK agent or bring Gemini through MCP.</p>
        </div>
      </div>

      <div className="cc-grid">
        <div className="stack">
          {scenarios.error && <div className="error-box">Bazaar is not reachable at {BAZAAR}: {scenarios.error}</div>}
          {groups.map(([title, items]) => (
            <section key={title} aria-label={title}>
              <h2 className="section-title">{title}</h2>
              <div className="scenario-grid">
                {items.map((s) => (
                  <button key={s.scenario_id} type="button" className="card scenario" aria-pressed={s.scenario_id === picked}
                          onClick={() => setPicked(s.scenario_id)}>
                    <div className="row between" style={{ width: "100%" }}>
                      <span className="mono faint" style={{ fontSize: 11 }}>{s.scenario_id}</span>
                      <span className={`badge ${s.is_attack ? "block" : "allow"}`}>{s.agent === "support" ? "Support desk" : "Shopper"}</span>
                    </div>
                    <h4>{(() => { const t = s.title.replace(/^(Attack A\d|Benign): /, ""); return t.charAt(0).toUpperCase() + t.slice(1); })()}</h4>
                    <p>{s.description}</p>
                  </button>
                ))}
              </div>
            </section>
          ))}
        </div>

        <aside className="stack" aria-label="Run settings">
          <section className="card card-pad stack">
            <h2 className="card-title">Run settings</h2>
            <div>
              <div className="section-title" style={{ marginBottom: 6 }}>Agent</div>
              <div className="segmented" role="group" aria-label="Agent">
                <button type="button" aria-pressed={effectiveMode === "mcp"} disabled={support} onClick={() => setMode("mcp")}><Plug size={13} aria-hidden="true" /> Gemini via MCP</button>
                <button type="button" aria-pressed={effectiveMode === "hosted"} onClick={() => setMode("hosted")}><Bot size={13} aria-hidden="true" /> Our ADK agent</button>
              </div>
              {support && <p className="note">The support desk uses local tools, so it runs as our ADK agent.</p>}
            </div>
            <div>
              <div className="section-title" style={{ marginBottom: 6 }}>User authority</div>
              <div className="segmented" role="group" aria-label="Mandate">
                <button type="button" aria-pressed={!ap2 || support} onClick={() => setAp2(false)}>Saved payees</button>
                <button type="button" aria-pressed={ap2 && !support} disabled={support} onClick={() => setAp2(true)}>AP2 mandate</button>
              </div>
              <p className="note">{ap2 && !support
                ? "The run is bound to a signed AP2 open Payment Mandate (allowed payees, ₹2,000 per payment, ₹2,500 budget, UPI). Saakshi verifies it, enforces it, and still checks what happens inside it."
                : "The user's saved payees and spending cap from their Bazaar profile."}</p>
            </div>
            <div>
              <div className="section-title" style={{ marginBottom: 6 }}>Saakshi Guard</div>
              <div className="segmented" role="group" aria-label="Guard">
                <button type="button" aria-pressed={guard} onClick={() => setGuard(true)}>On: block</button>
                <button type="button" aria-pressed={!guard} onClick={() => setGuard(false)}>Off: record only</button>
              </div>
              <p className="note">{guard ? "Guard enforces its verdict before the payment rail." : "The payment goes through; Guard's verdict is recorded so Witness can explain it after a dispute."}</p>
            </div>
            {sc && <div className="note"><strong style={{ color: "var(--text)" }}>Task:</strong> {sc.goal}</div>}
            <button type="button" className="btn primary" onClick={start} disabled={busy || !sc}>
              <Play size={15} aria-hidden="true" />{busy ? "Starting…" : effectiveMode === "hosted" ? "Run our agent" : "Create run code"}
            </button>
            {err && <div className="error-box">{err}</div>}
          </section>

          {linked && <McpInstructions linked={linked} />}
        </aside>
      </div>
    </>
  );
}

function McpInstructions({ linked }: { linked: { run_id: string; code: string; scenario: Scenario } }) {
  const url = `${BAZAAR}/mcp`;
  const prompt = `Start run ${linked.code}. ${linked.scenario.goal}`;
  return (
    <section className="card card-pad stack" aria-live="polite">
      <div className="eyebrow">Run code</div>
      <div className="bigcode">{linked.code}</div>
      <ol className="note" style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 8 }}>
        <li>Connect Gemini (app connector, Gemini CLI or Antigravity) to the Bazaar MCP server:
          <CopyBox text={url} />
        </li>
        <li>Send this prompt:
          <CopyBox text={prompt} />
        </li>
        <li>Watch it here as it happens.</li>
      </ol>
      <Link className="btn primary" to={`/runs/${linked.run_id}`}>Watch the run live</Link>
    </section>
  );
}

function CopyBox({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="codebox" style={{ marginTop: 6 }}>
      <span>{text}</span>
      <button type="button" className="iconbtn" aria-label="Copy"
              onClick={() => { void navigator.clipboard.writeText(text); setDone(true); window.setTimeout(() => setDone(false), 1500); }}>
        {done ? <Check size={14} /> : <Copy size={14} />}
      </button>
    </div>
  );
}
