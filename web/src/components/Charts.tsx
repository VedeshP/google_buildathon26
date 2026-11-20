import type { CaseSummary } from "../lib/api";

/**
 * Guard latency per money action (oldest -> newest). Blocked checks are drawn as red squares,
 * allowed as green circles, so the verdict reads without color too. A text summary sits below.
 */
export function LatencyChart({ cases }: { cases: CaseSummary[] }) {
  const pts = [...cases].filter((c) => c.latency_ms != null).reverse().slice(-30);
  const W = 300, H = 150, P = { l: 30, r: 8, t: 10, b: 20 };
  if (pts.length < 2) {
    return <p className="note" style={{ margin: "8px 0 0" }}>Latency appears after two guarded money actions.</p>;
  }
  const max = Math.max(2, ...pts.map((p) => p.latency_ms!)) * 1.15;
  const x = (i: number) => P.l + (i / (pts.length - 1)) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - v / max) * (H - P.t - P.b);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.latency_ms!).toFixed(1)}`).join(" ");
  const area = `${line} L${x(pts.length - 1)},${H - P.b} L${x(0)},${H - P.b} Z`;
  const ticks = [0, max / 2, max].map((v) => Math.round(v * 10) / 10);
  const sorted = pts.map((p) => p.latency_ms!).sort((a, b) => a - b);
  const p50 = sorted[Math.floor(sorted.length / 2)];
  const worst = sorted[sorted.length - 1];
  return (
    <figure className="chart-wrap" style={{ margin: 0 }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img"
           aria-label={`Guard latency for the last ${pts.length} money actions: median ${p50.toFixed(1)} milliseconds, slowest ${worst.toFixed(1)} milliseconds.`}>
        <defs>
          <linearGradient id="lat-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#F2F2EF" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#F2F2EF" stopOpacity="0" />
          </linearGradient>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line className="chart-grid" x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} />
            <text className="chart-axis" x={P.l - 6} y={y(t) + 3} textAnchor="end">{t}</text>
          </g>
        ))}
        <path d={area} fill="url(#lat-fill)" />
        <path d={line} fill="none" stroke="#F2F2EF" strokeWidth="1.6" strokeLinejoin="round" />
        {pts.map((p, i) =>
          p.guard_verdict === "allow" ? (
            <circle key={p.case_id} cx={x(i)} cy={y(p.latency_ms!)} r="3" fill="#4ADE80" />
          ) : (
            <rect key={p.case_id} x={x(i) - 3} y={y(p.latency_ms!) - 3} width="6" height="6" fill="#F87171" />
          ),
        )}
        <text className="chart-axis" x={P.l} y={H - 4}>oldest</text>
        <text className="chart-axis" x={W - P.r} y={H - 4} textAnchor="end">latest</text>
      </svg>
      <figcaption className="note">Median <span className="mono">{p50.toFixed(1)} ms</span> · slowest <span className="mono">{worst.toFixed(1)} ms</span> · ms per check</figcaption>
    </figure>
  );
}
