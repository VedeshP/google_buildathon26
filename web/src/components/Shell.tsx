import { Activity, FileSearch, Gauge, LifeBuoy, Rocket, ShieldCheck, Store, UserCheck } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../lib/api";

const NAV = [
  { to: "/", label: "Command Center", icon: Gauge, end: true },
  { to: "/runs", label: "Runs", icon: Activity },
  { to: "/cases", label: "Cases", icon: FileSearch },
  { to: "/review", label: "Review", icon: UserCheck },
  { to: "/launch", label: "Launch", icon: Rocket },
];

function Mark() {
  return (
    <svg width="18" height="18" viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="10" fill="none" stroke="currentColor" strokeWidth="2.6" />
      <circle cx="16" cy="16" r="3.6" fill="#4ADE80" />
    </svg>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<null | { ok: boolean; llm: boolean; store: string }>(null);

  useEffect(() => {
    let alive = true;
    const check = () =>
      api.health().then((h) => alive && setHealth(h)).catch(() => alive && setHealth({ ok: false, llm: false, store: "" }));
    check();
    const t = window.setInterval(check, 15000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  const up = health?.ok;
  return (
    <div className="console">
      <header className="topbar">
        <NavLink to="/" className="brand" aria-label="Saakshi home">
          <span className="brand-mark"><Mark /></span>
          <span className="brand-name">Saakshi</span>
        </NavLink>
        <span className="brand-sep" aria-hidden="true">/</span>
        <nav className="pillnav" aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => (isActive ? "active" : "")}>
              {n.label}
            </NavLink>
          ))}
          <NavLink to="/bazaar">Bazaar</NavLink>
        </nav>
        <div className="topbar-right">
          <span className={`status-pill ${up ? "" : "off"}`} role="status" aria-atomic="true">
            <span className={`dot ${up ? "live" : "off"}`} aria-hidden="true" />
            {health == null ? "Connecting" : up ? `Guard online${health.llm ? " · Gemini" : ""}` : "API offline"}
          </span>
        </div>
      </header>
      <aside className="rail" aria-label="Shortcuts">
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.end} aria-label={n.label} title={n.label}
                   className={({ isActive }) => (isActive ? "active" : "")}>
            <n.icon size={18} strokeWidth={1.8} />
          </NavLink>
        ))}
        <NavLink to="/bazaar" aria-label="Bazaar storefront" title="Bazaar storefront"><Store size={18} strokeWidth={1.8} /></NavLink>
        <span className="spacer" />
        <span className="faint" title="Every case file is signed and hash-chained" aria-hidden="true"
              style={{ width: 40, height: 40, display: "grid", placeItems: "center" }}>
          <ShieldCheck size={18} strokeWidth={1.8} />
        </span>
        <NavLink to="/launch" aria-label="Start a demo run" title="Start a demo run"><LifeBuoy size={18} strokeWidth={1.8} /></NavLink>
      </aside>
      <main className="main" id="main">{children}</main>
    </div>
  );
}
