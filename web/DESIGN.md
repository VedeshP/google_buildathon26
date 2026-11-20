# Saakshi web: design system

Built with the **ui-ux-pro-max** skill (`skills/ui-ux-pro-max`). Queries and what was kept:

| Query | Skill result | Decision |
| --- | --- | --- |
| `fintech security compliance dashboard dark --design-system --density 8 --variance 6` | Style **Minimalism & Swiss**; dense spacing 8–32px; avoid "AI purple/pink gradients"; Orbitron + gold/purple palette | Kept the style, density and avoid-list. Rejected Orbitron and gold/purple: cyberpunk mood does not fit an evidence product or the reference shot. |
| `neutral grotesk dashboard data dense --domain typography` | **Dashboard Data**: Fira Code + Fira Sans ("Code for data, Sans for labels") | Used. Fira Code for every piece of evidence (amounts, UPI IDs, hashes, ids). |
| `grocery marketplace e-commerce warm --design-system` | Rubik + Nunito Sans; green primary, orange accent | Used fonts. Primary darkened #059669 → #047857 and accent #EA580C → #C2410C for 4.5:1 text contrast; mint background replaced by warm paper. |
| `real-time time series monitoring --domain chart` | Line with highlighted anomalies; never color alone; table fallback | Guard verdicts shown as shape + label + color; every chart has a text summary. |
| `live status update announce --domain ux` | One atomic `role="status"` per region; reserve space | Live run feed uses a single status region; fixed slots for counters. |
| `dashboard state effects list --stack react` | No effects for derived data; clean up subscriptions | SSE subscriptions are cleaned up; derived data computed in render. |

Visual reference: dark "AI Command Center" shot (pill nav, KPI row, node canvas with tinted
cards and glowing connectors, right insight column).

## Command Center tokens (dark)

| Token | Value | Use |
| --- | --- | --- |
| `--bg` | `#0B0B0C` | page |
| `--surface` | `#141416` | cards |
| `--surface-2` | `#1C1C1F` | inner panels, inputs |
| `--line` | `#27272B` | hairlines |
| `--text` | `#F2F2EF` | primary text (17:1 on bg) |
| `--text-2` | `#A1A1A6` | secondary text (7.6:1) |
| `--text-3` | `#76767C` | labels only, ≥12px (4.6:1) |
| `--allow` | `#4ADE80` | allowed / principal |
| `--warn` | `#F5B544` | ask_human |
| `--block` | `#F87171` | blocked / untrusted |
| `--ink` | `#FFFFFF` on `#0B0B0C` | active pill, primary button |

Type: Fira Sans 13/14/16/20/28/36; Fira Code for data. Radius 12 (cards), 999 (pills).
Motion 150–250 ms ease-out; connectors animate only when `prefers-reduced-motion: no-preference`.

## Bazaar tokens (light)

`--paper #FBF8F2`, `--card #FFFFFF`, `--ink #1F2A24`, `--muted #5B6660`, `--green #047857`,
`--saffron #C2410C`, `--line #E7E1D6`. Rubik headings, Nunito Sans body.

## Rules

- No emoji icons (Lucide SVG only). Every icon-only button has `aria-label`.
- Verdicts never by color alone: icon + word + color.
- Visible focus rings; 44px minimum hit targets on touch.
- Responsive at 375 / 768 / 1024 / 1440.
