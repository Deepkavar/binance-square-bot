# Design System — Binance Square Spot Automation Hub

Derived from the existing dark trading-terminal palette in `static/styles.css` and `docs/index.html` and standardized for consistency across both the Flask app and the GitHub Pages 1-click website.

## 1. Color Roles
- **Canvas (`--bg`):** `#0B0E11` (primary backdrop, code/post preview wells)
- **Primary Surface (`--surface`):** `#14181F` (cards, top bar, modals)
- **Elevated Surface (`--surface-2`):** `#1C222B` (post cards, idea cards, secondary controls)
- **Border Hairline (`--border`):** `#2B3139` (`1px solid`)
- **Primary Text (`--text`):** `#EAECEF`
- **Muted / Meta Text (`--muted`):** `#8E98A8` *(slightly brightened from `#848E9C` for crisp >=4.5:1 AA contrast on `#14181F`/`#1C222B`)*
- **Primary Action / Brand Accent (`--gold`):** `#F0B90B` (text on gold: `#0B0E11`)
- **Positive / Running / TP (`--green`):** `#0ECB81` (text on green: `#062116`)
- **Danger / Stop / SL (`--red`):** `#F6465D` (soft error text on dark: `#FF8A99`)
- **Info / Target Accent (`--blue`):** `#38BDF8`

## 2. Typography
- **Font Family:** System UI sans (`-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif`) for UI; monospace (`ui-monospace, SFMono-Regular, Consolas, monospace`) for system logs.
- **Scale:**
  - Page Title: `18px–19px` / `700`
  - Section Heading: `15.5px–16px` / `700`
  - KPI Figure: `26px–28px` / `800` with `font-variant-numeric: tabular-nums`
  - Body / Post Preview: `13px–13.5px`, `line-height: 1.5`
  - Badges / Labels: `11px–12px` / `700`
- **Tabular Numerals:** Apply `font-variant-numeric: tabular-nums` on all countdowns, remaining counts, prices, and P&L percentages so live updates do not cause horizontal jitter.

## 3. Spacing, Radii & Borders
- **Spacing scale:** `4px`, `8px`, `12px`, `16px`, `20px`, `24px`.
- **Radii:** `14px` (panels/topbar), `12px` (KPI/post cards), `9px` (inputs/buttons), `6px` (pills/badges).
- **Elevation:** Flat layered dark surfaces separated by `1px solid var(--border)` rather than heavy drop shadows.

## 4. Layout & Responsive Rules
- **Max container width:** `1360px` (Flask) / `1160px` (Pages).
- **Breakpoints:**
  - `<= 960px`: 2-column panels stack to 1 column.
  - `<= 600px`: Controls become full-width/two-up touch rows (`min-height: 44px` tap targets), filter dropdowns expand cleanly, and tables allow horizontal scrolling with clear visual containment.

## 5. Interaction, Accessibility & States
- **Focus Ring:** Explicit `:focus-visible` (`outline: 2px solid var(--gold); outline-offset: 2px`) on all buttons, links, inputs, and interactive thumbnails.
- **Touch Targets:** Minimum `40px` height on desktop buttons/inputs and `44px` on mobile (`<= 600px`).
- **Live Feedback:** `role="status"` + `aria-live="polite"` on toast/progress bars; persistent dismissible banner for backend `last_error`.
- **Motion:** Respect `@media (prefers-reduced-motion: reduce)` by disabling hover transforms and pulse animations.
