"""Optimus Standard Skill Package: GSAP Motion Studio (Dashboards, Infographics & Presentations).

Combines the uploaded `gsap-animator` workflow + GreenSock's official `greensock/gsap-skills`
best practices, fine-tuned to match the Pfizer Digital Optimus application template with
full Light Mode and Dark Mode support and offline vendored GSAP 3.x playback.
"""

from __future__ import annotations

from typing import Any

OPTIMUS_DESIGN_TOKENS_MD = """# Optimus Pfizer Digital Visual System (Light & Dark Mode)

Every animated dashboard, infographic, and presentation generated inside Optimus MUST
match the platform's visual language so outputs look native to the application in both
**Light Mode** and **Dark Mode**.

## 1. Typography
- **Display / Headings:** `"Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (`letter-spacing: -0.02em`, weight `700–800`)
- **Body / UI Controls:** `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **Metrics / Code / Data:** `"JetBrains Mono", ui-monospace, SFMono-Regular, monospace` + `font-variant-numeric: tabular-nums`
- **Zero External Font Requests:** Always rely on the local/system fallback stack without external `<link>` tags so isolated enterprise verification and offline downloads stay 100% clean.

## 2. Color Tokens (Light Mode Default)
| Token | Value | Usage |
|---|---|---|
| `--bg` | `#f7f8fa` | Page canvas background |
| `--surface` | `#ffffff` | Primary cards, hero banner, KPI tiles |
| `--surface-soft` | `#fafbfc` | Subtle nested wells, hover states, table headers |
| `--line` | `#e0e2e8` | 1px hairline borders |
| `--ink-deep` | `#050038` | Headings, hero numbers, strong labels |
| `--ink` | `#141933` | Primary prose & table cells |
| `--slate` | `#4c5570` | Secondary body copy |
| `--muted` | `#66708a` | Captions, axis labels, eyebrow metadata |
| `--pfizer` | `#0000c9` | Primary brand Cobalt (CTAs, active pills, top accents) |
| `--pfizer-bright` | `#0068d1` | Secondary Cobalt gradient stop |
| `--pfizer-tint` | `#eef2ff` | Soft Cobalt badge & highlight wash |
| `--teal` | `#0fbcb0` | Secondary motion accent & gradient endpoint |
| `--success` | `#00a86b` | Positive deltas, SLA met, healthy states |
| `--warn` | `#d97706` | Warnings, amber thresholds |
| `--coral` | `#d63636` | Critical alerts, negative deltas |

## 3. Color Tokens (Dark Mode `[data-theme="dark"]`)
| Token | Value | Usage |
|---|---|---|
| `--bg` | `#070b18` | Deep Obsidian-Cobalt canvas |
| `--surface` | `#111932` | Elevated slate-navy cards |
| `--surface-soft` | `#172242` | Nested panels, wells, subtle stripes |
| `--line` | `rgba(148, 163, 184, 0.18)` | Crisp dark-mode hairlines |
| `--ink-deep` | `#f8fafc` | High-contrast titles & hero stats |
| `--ink` | `#e2e8f0` | Primary dark-mode copy |
| `--slate` | `#a8b5d1` | Secondary body copy |
| `--muted` | `#8292b5` | Axis ticks, helper metadata |
| `--pfizer` | `#4f6dff` | Luminous Cobalt optimized for WCAG AA on dark navy |
| `--pfizer-bright` | `#38bdf8` | Sky-Cobalt secondary stop |
| `--pfizer-tint` | `rgba(79, 109, 255, 0.16)` | Glowing Cobalt badge wash |
| `--teal` | `#2dd4bf` | Luminous Teal accent |
| `--success` | `#34d399` | Healthy / positive delta |
| `--warn` | `#fbbf24` | Warning highlight |
| `--coral` | `#fb7185` | Critical / negative delta |

## 4. Mandatory Theme Toggle Pattern
Every standalone HTML deliverable MUST support toggling Light and Dark modes at runtime:
1. Read `data-theme="light"` or `data-theme="dark"` on `<html>`.
2. Provide a sleek top-bar or control-dock **Light / Dark** toggle button (plus keyboard shortcut `D`).
3. Persist preference in `localStorage` (guarded in `try/catch` for sandboxed iframes).
4. Keep SVG gridlines, axis labels, and tooltips driven by CSS custom properties (`var(--line)`, `var(--muted)`, `var(--surface)`) so switching themes updates every chart instantaneously without flicker.
"""

OPTIMUS_PATTERNS_MD = """# Optimus GSAP Motion Pattern Cookbook

Combine these recipes inside one master `gsap.timeline()` using labels and overlap offsets.
All patterns follow GreenSock's official 60fps performance guidelines (`gsap-core`, `gsap-timeline`,
`gsap-performance`, `gsap-scrolltrigger`) and Optimus's Pfizer Light/Dark CSS variables.

---

## 1. Infographics (Executive & Clinical / Operations)
**Beat order:** eyebrow + title -> hero KPI cards (count-up) -> visual rings / bars (stagger) -> process / insight connectors -> executive takeaway.

```js
function countUp(el, dur = 1.4) {
  const raw = String(el.dataset.value || "0");
  const end = parseFloat(raw) || 0;
  const prefix = el.dataset.prefix || "";
  const suffix = el.dataset.suffix || "";
  const dec = (raw.split(".")[1] || "").length;
  const obj = { v: 0 };
  return gsap.to(obj, {
    v: end,
    duration: dur,
    ease: "power2.out",
    onUpdate: () => {
      el.textContent = prefix + obj.v.toFixed(dec).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ",") + suffix;
    }
  });
}

const master = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.65 } });
master.addLabel("intro")
  .fromTo(".hero-eyebrow, .hero-title, .hero-sub", { autoAlpha: 0, y: 22 }, { autoAlpha: 1, y: 0, stagger: 0.08 })
  .addLabel("stats", "-=0.25")
  .fromTo(".kpi-card", { autoAlpha: 0, y: 28, scale: 0.97 }, { autoAlpha: 1, y: 0, scale: 1, stagger: 0.09 }, "stats")
  .add(gsap.utils.toArray(".stat-num").map(el => countUp(el)), "stats+=0.15")
  .fromTo(".takeaway", { autoAlpha: 0, y: 18 }, { autoAlpha: 1, y: 0 }, "-=0.35");
```

Progress rings (inline SVG circle, `r=52`, circumference `~326.7`):
```js
gsap.fromTo(".ring-fg",
  { strokeDasharray: 326.7, strokeDashoffset: 326.7 },
  { strokeDashoffset: (i, el) => 326.7 * (1 - (+el.dataset.pct || 0) / 100), duration: 1.25, ease: "power2.inOut", stagger: 0.1 }
);
```

---

## 2. Animated Dashboards & Data Visualization
- **Bars grow via transform only (`scaleX` / `scaleY`) — never animate `width` or `height`:**
```js
gsap.fromTo(".bar-fill",
  { scaleX: 0, transformOrigin: "0% 50%" },
  { scaleX: 1, duration: 0.8, ease: "power3.out", stagger: { each: 0.05, from: "start" } }
);
```
- **SVG Line & Area draw without external plugins:**
```js
document.querySelectorAll(".line-path").forEach((path, idx) => {
  const len = path.getTotalLength ? path.getTotalLength() : 1200;
  gsap.fromTo(path,
    { strokeDasharray: len, strokeDashoffset: len },
    { strokeDashoffset: 0, duration: 1.2, ease: "power2.inOut", delay: idx * 0.12 }
  );
});
gsap.fromTo(".line-dot", { scale: 0, transformOrigin: "center" }, { scale: 1, ease: "back.out(2.2)", stagger: 0.04, duration: 0.35 });
```
- **Highlight focal insight:** dim non-target series (`autoAlpha: 0.25`), pulse focal item (`scale: 1.04, yoyo: true, repeat: 1`).

---

## 3. Executive Presentations & 16:9 Slide Decks
Each slide is a `<section class="slide">` inside a responsive stage with a top Cobalt-to-Teal progress bar, slide counter (`01 / 05`), keyboard navigation (`ArrowRight`, `Space`, `PageDown`, `ArrowLeft`, `PageUp`), theme toggle (`D`), and Replay Slide (`R`).

```js
const slides = gsap.utils.toArray(".slide");
let current = 0;
let activeTl = null;

function playSlide(idx, direction = 1) {
  if (idx < 0 || idx >= slides.length) return;
  const prev = slides[current];
  const next = slides[idx];
  if (activeTl) activeTl.kill();
  if (prev && prev !== next) {
    gsap.to(prev, { autoAlpha: 0, x: direction > 0 ? -48 : 48, duration: 0.36, ease: "power2.in", onComplete: () => gsap.set(prev, { x: 0 }) });
  }
  current = idx;
  const tl = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.58 } });
  tl.set(next, { x: direction > 0 ? 36 : -36, autoAlpha: 0 })
    .to(next, { x: 0, autoAlpha: 1, duration: 0.42 })
    .fromTo(next.querySelectorAll(".s-eyebrow, .s-title, .s-sub"), { autoAlpha: 0, y: 20 }, { autoAlpha: 1, y: 0, stagger: 0.07 }, "-=0.22")
    .fromTo(next.querySelectorAll(".s-item"), { autoAlpha: 0, y: 22, scale: 0.97 }, { autoAlpha: 1, y: 0, scale: 1, stagger: 0.08 }, "-=0.25");
  next.querySelectorAll(".stat-num").forEach(el => tl.add(countUp(el, 1.1), "-=0.35"));
  gsap.to(".deck-progress-fill", { scaleX: (current + 1) / slides.length, transformOrigin: "0% 50%", duration: 0.4, ease: "power2.out" });
  activeTl = tl;
}
```

---

## 4. Workflows, Architecture Diagrams & Process Pipelines
```js
const steps = gsap.utils.toArray(".flow-step"), links = gsap.utils.toArray(".flow-link");
const tl = gsap.timeline({ defaults: { ease: "power3.out" } });
steps.forEach((step, i) => {
  tl.fromTo(step, { autoAlpha: 0, y: 24, scale: 0.96 }, { autoAlpha: 1, y: 0, scale: 1, duration: 0.5 }, i ? "-=0.18" : 0)
    .fromTo(step.querySelector(".step-badge"), { scale: 0 }, { scale: 1, ease: "back.out(2.4)", duration: 0.36 }, "<0.12");
  if (links[i]) tl.fromTo(links[i], { scaleX: 0, transformOrigin: "0% 50%" }, { scaleX: 1, duration: 0.32, ease: "power2.inOut" }, "<0.16");
});
// Ambient execution pulse sequentially across steps
steps.forEach((step, i) => {
  tl.to(step, { borderColor: "var(--teal)", y: -3, duration: 0.24, yoyo: true, repeat: 1, ease: "power2.inOut" }, `+=${i === 0 ? 0.25 : 0.08}`);
});
```

---

## 5. Scroll Storytelling & Reduced-Motion Accessibility
```js
const mm = gsap.matchMedia();
mm.add({
  motion: "(prefers-reduced-motion: no-preference)",
  reduce: "(prefers-reduced-motion: reduce)"
}, (ctx) => {
  const master = buildMaster();
  if (ctx.conditions.reduce) master.progress(1);
});
```
- **Performance rules (from official GreenSock `gsap-performance`):**
  1. Animate transforms (`x`, `y`, `scale`, `scaleX`, `scaleY`, `rotation`) and `autoAlpha` only.
  2. Never animate `width`, `height`, `top`, `left`, or `margin`.
  3. Set `immediateRender: false` when chaining multiple `.from()`/`.fromTo()` tweens on the same property of the same element.
  4. Use `gsap.quickTo()` for interactive pointer-driven effects.
  5. Always wire `gsap.matchMedia()` so `prefers-reduced-motion: reduce` jumps cleanly to the completed state (`master.progress(1)`).
"""

OPTIMUS_UNIFIED_TEMPLATE_HTML = """<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Optimus Motion Studio — Animated Infographic &amp; Dashboard</title>
<!--
  OPTIMUS GSAP MOTION STUDIO TEMPLATE (Pfizer Digital Light & Dark Mode)
  SCENES (master timeline labels):
    intro   – Optimus hero header + badge
    stats   – Animated KPI count-up cards
    visual  – Animated bar breakdown & progress rings
    flow    – Process / architecture workflow + pulse run
  Offline-ready: Optimus automatically inlines vendored GSAP 3.12.7 at <!-- OPTIMUS_GSAP_INLINE -->.
-->
<style>
  :root,
  [data-theme="light"] {
    --bg: #f7f8fa;
    --surface: #ffffff;
    --surface-soft: #fafbfc;
    --line: #e0e2e8;
    --line-strong: #c7cad5;
    --ink-deep: #050038;
    --ink: #141933;
    --slate: #4c5570;
    --muted: #66708a;
    --pfizer: #0000c9;
    --pfizer-bright: #0068d1;
    --pfizer-tint: #eef2ff;
    --teal: #0fbcb0;
    --success: #00a86b;
    --success-soft: #e6f9f1;
    --warn: #d97706;
    --coral: #d63636;
    --shadow-card: 0 4px 16px -4px rgba(5, 0, 56, 0.08);
    --dock-bg: rgba(255, 255, 255, 0.92);
    --radius: 16px;
    --font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
  }

  [data-theme="dark"] {
    --bg: #070b18;
    --surface: #111932;
    --surface-soft: #172242;
    --line: rgba(148, 163, 184, 0.18);
    --line-strong: rgba(148, 163, 184, 0.3);
    --ink-deep: #f8fafc;
    --ink: #e2e8f0;
    --slate: #a8b5d1;
    --muted: #8292b5;
    --pfizer: #4f6dff;
    --pfizer-bright: #38bdf8;
    --pfizer-tint: rgba(79, 109, 255, 0.18);
    --teal: #2dd4bf;
    --success: #34d399;
    --success-soft: rgba(52, 211, 153, 0.14);
    --warn: #fbbf24;
    --coral: #fb7185;
    --shadow-card: 0 12px 32px -8px rgba(0, 0, 0, 0.55);
    --dock-bg: rgba(17, 25, 50, 0.9);
  }

  * { box-sizing: border-box; margin: 0; }
  body {
    background:
      radial-gradient(900px 460px at 88% -8%, var(--pfizer-tint) 0%, transparent 56%),
      radial-gradient(700px 400px at 8% 12%, rgba(15, 188, 176, 0.09) 0%, transparent 52%),
      var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    min-height: 100vh;
    padding: 28px 24px 96px;
    -webkit-font-smoothing: antialiased;
    transition: background-color 240ms ease, color 240ms ease;
  }
  .js .reveal { visibility: hidden; }
  main { width: min(1140px, 100%); margin: 0 auto; display: flex; flex-direction: column; gap: 22px; }

  .hero {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 22px 24px;
    box-shadow: var(--shadow-card);
    position: relative;
    overflow: hidden;
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .hero::before {
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3.5px;
    background: linear-gradient(90deg, var(--pfizer), var(--pfizer-bright), var(--teal));
  }
  .eyebrow {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--pfizer);
    margin-bottom: 6px;
  }
  .eyebrow-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--teal); }
  h1 {
    font-family: var(--font-display);
    font-size: clamp(24px, 3.2vw, 34px);
    font-weight: 800;
    letter-spacing: -0.025em;
    line-height: 1.15;
    color: var(--ink-deep);
  }
  h1 span {
    background: linear-gradient(90deg, var(--pfizer), var(--teal));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }
  .sub { color: var(--slate); font-size: 14px; margin-top: 6px; max-width: 640px; }

  .theme-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    padding: 0 12px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface-soft);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: border-color 160ms ease, background 160ms ease;
  }
  .theme-btn:hover { border-color: var(--pfizer); color: var(--pfizer); }

  .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; }
  .card {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--radius);
    padding: 18px 20px;
    box-shadow: var(--shadow-card);
    position: relative;
    overflow: hidden;
  }
  .card.kpi::before {
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3px;
    background: var(--accent, var(--pfizer));
  }
  .kpi-label { font-size: 11.5px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .stat-num {
    font-family: var(--font-display);
    font-size: 34px;
    font-weight: 800;
    color: var(--ink-deep);
    font-variant-numeric: tabular-nums;
    margin-top: 6px;
    letter-spacing: -0.02em;
  }
  .kpi-meta { font-size: 12px; color: var(--slate); margin-top: 4px; }

  .flow { display: flex; align-items: center; gap: 0; flex-wrap: wrap; }
  .flow-step {
    flex: 1 1 180px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 16px;
    text-align: center;
    box-shadow: var(--shadow-card);
  }
  .step-badge {
    width: 30px;
    height: 30px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--pfizer), var(--teal));
    color: #fff;
    font-weight: 700;
    font-size: 13px;
    display: grid;
    place-items: center;
    margin: 0 auto 8px;
  }
  .flow-step strong { display: block; font-size: 13.5px; color: var(--ink-deep); }
  .flow-step small { display: block; font-size: 11.5px; color: var(--muted); margin-top: 3px; }
  .flow-link { flex: 0 0 34px; height: 2.5px; background: linear-gradient(90deg, var(--pfizer), var(--teal)); }
  @media (max-width: 720px) {
    .flow { flex-direction: column; align-items: stretch; }
    .flow-step { flex: none; }
    .flow-link { flex: none; width: 2.5px; height: 22px; margin: 0 auto; }
  }

  .controls {
    position: fixed;
    bottom: 18px;
    left: 50%;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--dock-bg);
    backdrop-filter: blur(12px);
    border: 1px solid var(--line-strong);
    border-radius: 999px;
    padding: 7px 13px;
    box-shadow: 0 12px 32px -10px rgba(5, 0, 56, 0.25);
    z-index: 40;
  }
  .controls button,
  .controls select {
    background: var(--surface-soft);
    color: var(--ink);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 5px 11px;
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .controls button:hover,
  .controls select:hover { border-color: var(--pfizer); color: var(--pfizer); }
  .controls input[type="range"] { width: 130px; accent-color: var(--pfizer); }
</style>
<script>
  document.documentElement.classList.add("js");
  try {
    const saved = localStorage.getItem("optimus-motion-theme");
    if (saved === "dark" || saved === "light") document.documentElement.setAttribute("data-theme", saved);
  } catch (e) {}
</script>
</head>
<body>
<main>
  <header class="hero reveal">
    <div>
      <div class="eyebrow"><span class="eyebrow-dot"></span> OPTIMUS MOTION STUDIO · PFIZER DIGITAL</div>
      <h1>Executive <span>Animated Briefing</span></h1>
      <p class="sub">Choreographed with GSAP 3 timelines in Optimus Light and Dark themes.</p>
    </div>
    <button type="button" id="themeToggle" class="theme-btn" aria-label="Toggle Light and Dark mode">Dark Mode</button>
  </header>

  <section class="stats">
    <div class="card kpi reveal" style="--accent: var(--pfizer)">
      <div class="kpi-label">Availability SLA</div>
      <div class="stat-num" data-value="99.97" data-suffix="%">0</div>
      <div class="kpi-meta">Target 99.90% across active regions</div>
    </div>
    <div class="card kpi reveal" style="--accent: var(--teal)">
      <div class="kpi-label">Mean Resolution</div>
      <div class="stat-num" data-value="18" data-suffix=" min">0</div>
      <div class="kpi-meta">Down 34% quarter-over-quarter</div>
    </div>
    <div class="card kpi reveal" style="--accent: var(--success)">
      <div class="kpi-label">Automated Checks</div>
      <div class="stat-num" data-value="12480" data-suffix="+">0</div>
      <div class="kpi-meta">Zero critical regressions detected</div>
    </div>
  </section>

  <section class="flow">
    <div class="flow-step reveal"><div class="step-badge">1</div><strong>Ingest</strong><small>CSV, XLSX &amp; PDF parsing</small></div>
    <div class="flow-link reveal"></div>
    <div class="flow-step reveal"><div class="step-badge">2</div><strong>Analyze</strong><small>Grounded KPI verification</small></div>
    <div class="flow-link reveal"></div>
    <div class="flow-step reveal"><div class="step-badge">3</div><strong>Animate</strong><small>60fps GSAP choreography</small></div>
    <div class="flow-link reveal"></div>
    <div class="flow-step reveal"><div class="step-badge">4</div><strong>Deliver</strong><small>Light &amp; Dark interactive view</small></div>
  </section>
</main>

<div class="controls" aria-label="Playback and theme controls">
  <button type="button" id="replay">Replay</button>
  <button type="button" id="toggle">Pause</button>
  <input id="scrub" type="range" min="0" max="1000" value="0" aria-label="Timeline scrubber" />
  <select id="speed" aria-label="Playback speed">
    <option value="0.5">0.5x</option>
    <option value="1" selected>1x</option>
    <option value="1.5">1.5x</option>
    <option value="2">2x</option>
  </select>
</div>

<!-- OPTIMUS_GSAP_INLINE -->
<script>
function syncThemeLabel() {
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  document.getElementById("themeToggle").textContent = dark ? "Light Mode" : "Dark Mode";
}
function toggleTheme() {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try { localStorage.setItem("optimus-motion-theme", next); } catch (e) {}
  syncThemeLabel();
}
document.getElementById("themeToggle").addEventListener("click", toggleTheme);
addEventListener("keydown", (e) => { if (e.key.toLowerCase() === "d" && !e.metaKey && !e.ctrlKey && e.target.tagName !== "INPUT") toggleTheme(); });
syncThemeLabel();

function countUp(el, duration = 1.4) {
  const raw = String(el.dataset.value || "0");
  const end = parseFloat(raw) || 0;
  const prefix = el.dataset.prefix || "";
  const suffix = el.dataset.suffix || "";
  const decimals = (raw.split(".")[1] || "").length;
  const obj = { v: 0 };
  return gsap.to(obj, {
    v: end,
    duration,
    ease: "power2.out",
    onUpdate: () => {
      el.textContent = prefix + obj.v.toFixed(decimals).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ",") + suffix;
    }
  });
}

function buildMaster() {
  const master = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.65 } });
  master.addLabel("intro")
    .fromTo(".hero", { autoAlpha: 0, y: 24 }, { autoAlpha: 1, y: 0, duration: 0.7 })
    .addLabel("stats", "-=0.25")
    .fromTo(".stats .card", { autoAlpha: 0, y: 28, scale: 0.97 }, { autoAlpha: 1, y: 0, scale: 1, stagger: 0.1 }, "stats")
    .add(gsap.utils.toArray(".stat-num").map((el) => countUp(el)), "stats+=0.12");

  const steps = gsap.utils.toArray(".flow-step"), links = gsap.utils.toArray(".flow-link");
  master.addLabel("flow", "-=0.7");
  steps.forEach((s, i) => {
    master.fromTo(s, { autoAlpha: 0, y: 24, scale: 0.96 }, { autoAlpha: 1, y: 0, scale: 1, duration: 0.5 }, `flow+=${i * 0.25}`)
          .fromTo(s.querySelector(".step-badge"), { scale: 0 }, { scale: 1, ease: "back.out(2.4)", duration: 0.35 }, "<0.12");
    if (links[i]) {
      master.fromTo(links[i], { autoAlpha: 1, scaleX: 0, transformOrigin: "0% 50%" }, { scaleX: 1, duration: 0.3, ease: "power2.inOut" }, `flow+=${i * 0.25 + 0.2}`);
    }
  });
  master.addLabel("run", "+=0.15");
  steps.forEach((s, i) => {
    master.to(s, { borderColor: "var(--teal)", y: -4, duration: 0.24, yoyo: true, repeat: 1, ease: "power2.inOut" }, `run+=${i * 0.22}`);
  });
  return master;
}

const toggleBtn = document.getElementById("toggle");
const scrub = document.getElementById("scrub");
let master;
const mm = gsap.matchMedia();
mm.add({ motion: "(prefers-reduced-motion: no-preference)", reduce: "(prefers-reduced-motion: reduce)" }, (ctx) => {
  master = buildMaster();
  master.eventCallback("onUpdate", () => { scrub.value = Math.round(master.progress() * 1000); });
  if (ctx.conditions.reduce) master.progress(1);
});
document.getElementById("replay").onclick = () => { master.restart(); toggleBtn.textContent = "Pause"; };
toggleBtn.onclick = () => { master.paused(!master.paused()); toggleBtn.textContent = master.paused() ? "Play" : "Pause"; };
scrub.oninput = (e) => { master.pause().progress(e.target.value / 1000); toggleBtn.textContent = "Play"; };
document.getElementById("speed").onchange = (e) => master.timeScale(+e.target.value);
</script>
</body>
</html>
"""

OPTIMUS_PRESENTATION_TEMPLATE_HTML = """<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Optimus Executive Presentation Deck</title>
<!--
  OPTIMUS GSAP PRESENTATION DECK TEMPLATE (16:9 Responsive · Pfizer Digital Light & Dark Mode)
  Controls: ArrowLeft / ArrowRight / Space, Prev/Next buttons, Replay Slide (R), Light/Dark toggle (D).
  Offline-ready: Optimus automatically inlines vendored GSAP 3.12.7 at <!-- OPTIMUS_GSAP_INLINE -->.
-->
<style>
  :root,
  [data-theme="light"] {
    --bg: #eef2f9;
    --stage-bg: #ffffff;
    --surface: #f7f8fa;
    --line: #e0e2e8;
    --ink-deep: #050038;
    --ink: #141933;
    --slate: #4c5570;
    --muted: #66708a;
    --pfizer: #0000c9;
    --pfizer-bright: #0068d1;
    --pfizer-tint: #eef2ff;
    --teal: #0fbcb0;
    --success: #00a86b;
    --shadow: 0 24px 60px -18px rgba(5, 0, 56, 0.22);
    --font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  [data-theme="dark"] {
    --bg: #050814;
    --stage-bg: #0e162c;
    --surface: #162140;
    --line: rgba(148, 163, 184, 0.2);
    --ink-deep: #f8fafc;
    --ink: #e2e8f0;
    --slate: #a8b5d1;
    --muted: #8292b5;
    --pfizer: #4f6dff;
    --pfizer-bright: #38bdf8;
    --pfizer-tint: rgba(79, 109, 255, 0.18);
    --teal: #2dd4bf;
    --success: #34d399;
    --shadow: 0 28px 68px -16px rgba(0, 0, 0, 0.72);
  }
  * { box-sizing: border-box; margin: 0; }
  body {
    min-height: 100vh;
    background: radial-gradient(900px 500px at 85% 5%, var(--pfizer-tint), transparent 55%), var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 18px 18px 72px;
  }
  .deck-stage {
    width: min(1060px, 100%);
    aspect-ratio: 16 / 9;
    min-height: 460px;
    background: var(--stage-bg);
    border: 1px solid var(--line);
    border-radius: 20px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
  }
  .deck-progress { position: absolute; inset: 0 0 auto 0; height: 4px; background: var(--line); z-index: 10; }
  .deck-progress-fill { height: 100%; width: 100%; background: linear-gradient(90deg, var(--pfizer), var(--teal)); transform-origin: 0% 50%; transform: scaleX(0.33); }
  .slide {
    position: absolute;
    inset: 0;
    padding: 44px 52px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 20px;
    visibility: hidden;
  }
  .s-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: 0.09em; text-transform: uppercase; color: var(--pfizer); }
  .s-title { font-family: var(--font-display); font-size: clamp(26px, 3.6vw, 44px); font-weight: 800; color: var(--ink-deep); letter-spacing: -0.025em; line-height: 1.12; }
  .s-sub { font-size: 16px; color: var(--slate); max-width: 720px; line-height: 1.5; }
  .s-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 16px; margin-top: 6px; }
  .s-card { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 20px; }
  .s-card strong { display: block; font-size: 15px; color: var(--ink-deep); margin-bottom: 6px; }
  .s-card p { font-size: 13.5px; color: var(--slate); line-height: 1.45; }
  .stat-num { font-family: var(--font-display); font-size: 38px; font-weight: 800; color: var(--pfizer); font-variant-numeric: tabular-nums; }
  .deck-nav {
    position: fixed;
    bottom: 16px;
    left: 50%;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--stage-bg);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 6px 12px;
    box-shadow: var(--shadow);
  }
  .deck-nav button {
    background: var(--surface);
    color: var(--ink);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 5px 12px;
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .deck-nav button:hover { border-color: var(--pfizer); color: var(--pfizer); }
  .deck-counter { font-size: 12px; font-weight: 700; color: var(--muted); padding: 0 6px; font-variant-numeric: tabular-nums; }
</style>
</head>
<body>
<div class="deck-stage" role="region" aria-label="Interactive Presentation">
  <div class="deck-progress"><div class="deck-progress-fill"></div></div>

  <section class="slide">
    <div class="s-eyebrow">OPTIMUS EXECUTIVE BRIEFING · PFIZER DIGITAL</div>
    <h1 class="s-title">Animated Presentation Title</h1>
    <p class="s-sub">Navigate with arrow keys, Space, or the bottom dock. Toggle Light and Dark mode anytime.</p>
  </section>

  <section class="slide">
    <div class="s-eyebrow">KEY PERFORMANCE METRICS</div>
    <h2 class="s-title">Grounded Operational Impact</h2>
    <div class="s-grid">
      <div class="s-card s-item"><div class="stat-num" data-value="99.97" data-suffix="%">0</div><p>Production service availability</p></div>
      <div class="s-card s-item"><div class="stat-num" data-value="18" data-suffix="m">0</div><p>Mean time to recovery</p></div>
      <div class="s-card s-item"><div class="stat-num" data-value="4.9" data-suffix="/5">0</div><p>Stakeholder satisfaction</p></div>
    </div>
  </section>

  <section class="slide">
    <div class="s-eyebrow">RECOMMENDED NEXT STEPS</div>
    <h2 class="s-title">Action Plan &amp; Owners</h2>
    <div class="s-grid">
      <div class="s-card s-item"><strong>1. Stabilize</strong><p>Eliminate recurring latency spikes via automated runbooks.</p></div>
      <div class="s-card s-item"><strong>2. Automate</strong><p>Wire proactive telemetry alerts with instant triage playbooks.</p></div>
      <div class="s-card s-item"><strong>3. Scale</strong><p>Roll out standard observability across all regional deployments.</p></div>
    </div>
  </section>
</div>

<nav class="deck-nav" aria-label="Slide controls">
  <button type="button" id="prevBtn">Prev</button>
  <span class="deck-counter" id="slideCounter">01 / 03</span>
  <button type="button" id="nextBtn">Next</button>
  <button type="button" id="replayBtn">Replay</button>
  <button type="button" id="themeBtn">Dark Mode</button>
</nav>

<!-- OPTIMUS_GSAP_INLINE -->
<script>
const slides = gsap.utils.toArray(".slide");
let current = 0;
let activeTl = null;

function syncTheme() {
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  document.getElementById("themeBtn").textContent = dark ? "Light Mode" : "Dark Mode";
}
function toggleTheme() {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  syncTheme();
}
document.getElementById("themeBtn").onclick = toggleTheme;
syncTheme();

function countUp(el) {
  const raw = String(el.dataset.value || "0");
  const end = parseFloat(raw) || 0;
  const suffix = el.dataset.suffix || "";
  const dec = (raw.split(".")[1] || "").length;
  const obj = { v: 0 };
  return gsap.to(obj, { v: end, duration: 1.1, ease: "power2.out", onUpdate: () => { el.textContent = obj.v.toFixed(dec) + suffix; } });
}

function go(idx, dir = 1) {
  if (idx < 0 || idx >= slides.length) return;
  const prev = slides[current];
  const next = slides[idx];
  if (activeTl) activeTl.kill();
  if (prev && prev !== next) {
    gsap.to(prev, { autoAlpha: 0, x: dir > 0 ? -42 : 42, duration: 0.32, ease: "power2.in", onComplete: () => gsap.set(prev, { x: 0 }) });
  }
  current = idx;
  document.getElementById("slideCounter").textContent = `${String(current + 1).padStart(2, "0")} / ${String(slides.length).padStart(2, "0")}`;
  gsap.to(".deck-progress-fill", { scaleX: (current + 1) / slides.length, duration: 0.36, ease: "power2.out" });
  const tl = gsap.timeline({ defaults: { ease: "power3.out", duration: 0.55 } });
  tl.set(next, { autoAlpha: 0, x: dir > 0 ? 32 : -32 })
    .to(next, { autoAlpha: 1, x: 0, duration: 0.38 })
    .fromTo(next.querySelectorAll(".s-eyebrow, .s-title, .s-sub"), { autoAlpha: 0, y: 18 }, { autoAlpha: 1, y: 0, stagger: 0.07 }, "-=0.2")
    .fromTo(next.querySelectorAll(".s-item"), { autoAlpha: 0, y: 20, scale: 0.97 }, { autoAlpha: 1, y: 0, scale: 1, stagger: 0.08 }, "-=0.2");
  next.querySelectorAll(".stat-num").forEach((el) => tl.add(countUp(el), "-=0.32"));
  activeTl = tl;
}

document.getElementById("prevBtn").onclick = () => go(current - 1, -1);
document.getElementById("nextBtn").onclick = () => go(current + 1, 1);
document.getElementById("replayBtn").onclick = () => go(current, 1);
addEventListener("keydown", (e) => {
  if (["ArrowRight", " ", "PageDown"].includes(e.key)) { e.preventDefault(); go(current + 1, 1); }
  else if (["ArrowLeft", "PageUp"].includes(e.key)) { e.preventDefault(); go(current - 1, -1); }
  else if (e.key.toLowerCase() === "r") go(current, 1);
  else if (e.key.toLowerCase() === "d") toggleTheme();
});
go(0, 1);
</script>
</body>
</html>
"""


def build_gsap_motion_studio_default() -> dict[str, Any]:
    """Return the default SkillPackage seed definition for `gsap-motion-studio`."""
    return {
        "slug": "gsap-motion-studio",
        "display_name": "GSAP Motion Studio (Dashboards, Infographics & Presentations)",
        "description": (
            "Official Pfizer Digital Optimus standard skill powered by GreenSock GSAP 3. "
            "Use whenever a user asks for an animated dashboard, executive infographic, interactive presentation, "
            "slide deck, architecture flow, or motion graphic — matching the Optimus Light & Dark mode design system."
        ),
        "compatibility": "All Optimus users (70/30 Live Preview Canvas · Light & Dark Mode · Offline GSAP 3 + DrawSVG + MotionPath)",
        "license": "Pfizer Internal / GSAP Standard",
        "version": "2.0.0",
        "upgrade_if_version_differs": True,
        "scope": "global",
        "target_agents": ["prime", "browser", "data-analyst"],
        "source_summary": "Official Optimus Standard Skill (GSAP 3 + greensock/gsap-skills + Pfizer Light/Dark Templates)",
        "workflow_steps": [
            "Classify the request: animated dashboard, infographic, presentation/slide deck, architecture diagram, or workflow.",
            "Read `references/optimus-design-tokens.md` and the matching section of `references/patterns.md`.",
            "For uploaded CSV/XLSX/JSON/PDF data dashboards or infographics, call `generate_html_dashboard` (or `update_html_dashboard` for live edits); for executive/conceptual/storytelling slide decks & PPTs, author a bespoke 1920x1080 scaled single-file HTML/SVG/GSAP deck directly via `write_session_file('presentation.html', html)` following `references/keynote-deck-playbook.md` (with `<!-- OPTIMUS_GSAP_INLINE -->`, `<!-- OPTIMUS_DRAW_SVG_INLINE -->`, `<!-- OPTIMUS_MOTION_PATH_INLINE -->` — use `generate_html_presentation(source_file=...)` only when auto-synthesizing from an uploaded tabular/PDF file).",
            "Give EVERY slide its own bespoke working visual diagram or animated simulation (sweeping story arc, animated queue-vs-stream simulation, layered architecture with routing packets, live-timed pipeline with stage lighting & checkmarks, ROI count-ups + pulsing roadmap) — never repeat a generic card grid across slides.",
            "Always match the Optimus Pfizer Blue & Cyan/Teal Light & Dark design system with a working Light/Dark toggle, `display: none` on inactive slides, `gradientUnits='userSpaceOnUse'` on SVG gradients, `Escape` fullscreen bridge, `gsap.context()` cleanup, and reduced-motion accessibility.",
            "Immediately verify the generated `.html` file using `browser_open(url='<filename>.html')` so Optimus's automated multi-slide Visual QA Audit confirms `verified_ok=True` (0 console errors, 0 failed requests, 0 visual/layout defects).",
        ],
        "boundaries": [
            "NEVER load GSAP or Google Fonts from external CDNs in final enterprise outputs; use `<!-- OPTIMUS_GSAP_INLINE -->` (Optimus auto-inlines official vendored GSAP 3.12.7 offline).",
            "NEVER animate layout properties (`width`, `height`, `top`, `left`); animate transforms (`x`, `y`, `scaleX`, `scaleY`, `rotation`) and `autoAlpha` only for smooth 60fps playback.",
            "NEVER fabricate numbers or claims; ground all metrics in uploaded files, tool data, or clearly labeled illustrative examples.",
        ],
        "files": {
            "references/sop-reference.md": (
                "# Optimus Standard GSAP Motion Studio Playbook\n\n"
                "## Mandatory Standard for Dashboards, Infographics & Presentations\n"
                "Whenever a user asks for an **animated dashboard**, **infographic**, **presentation**, "
                "**slide deck**, or **interactive motion visual**, Prime MUST deliver a single self-contained HTML "
                "file matching the **Pfizer Digital Optimus** template with:\n"
                "1. **Native Optimus Visual Identity:** Pfizer Cobalt (`#0000c9`), Teal (`#0fbcb0`), Deep Navy (`#050038`), "
                "hairline cards, pill controls, and tabular-nums metrics.\n"
                "2. **Built-In Light Mode & Dark Mode Toggle:** Instant `data-theme='light' | 'dark'` switching with "
                "WCAG-AA obsidian-cobalt dark tokens (`#070b18` canvas, `#111932` cards, `#4f6dff` luminous cobalt, `#2dd4bf` teal).\n"
                "3. **Genuine GSAP 3 Choreography:** Master `gsap.timeline()` with scene labels, `power3.out` / `expo.out` / `back.out(1.7)` "
                "easing, staggered entrances, numeric count-ups, SVG draw animations, Replay/Pause/Scrub/Speed controls, "
                "and `gsap.matchMedia()` reduced-motion accessibility.\n"
                "4. **Zero-CDN Offline Reliability:** Optimus automatically inlines vendored GSAP 3.12.7 (+ ScrollTrigger) "
                "into saved `.html` files so corporate air-gapped downloads and local preview checks always pass with 0 failed requests.\n"
            ),
            "references/optimus-design-tokens.md": OPTIMUS_DESIGN_TOKENS_MD,
            "references/patterns.md": OPTIMUS_PATTERNS_MD,
            "references/runtime.md": (
                "# Runtime Tool Selection & Visual Verification\n\n"
                "1. **Uploaded Data / PDF -> Animated Dashboard or Infographic:** Call `generate_html_dashboard(source_file=..., style='infographic'|'executive', theme='light'|'dark')`.\n"
                "2. **Iterative Live Dashboard Edits:** Call `update_html_dashboard(filename=..., add_charts=[...], table_filters=True, theme='dark'|'light', style='infographic'|'executive')`.\n"
                "3. **Bespoke Executive Presentations / PPTs (DEFAULT for conceptual, architecture, business & strategy decks):** Read `references/keynote-deck-playbook.md` and author a bespoke 1920x1080 scaled single-file HTML/SVG/GSAP presentation directly via `write_session_file('presentation.html', html)` using offline `<!-- OPTIMUS_GSAP_INLINE -->`, `<!-- OPTIMUS_DRAW_SVG_INLINE -->`, and `<!-- OPTIMUS_MOTION_PATH_INLINE -->`. Every slide must feature a custom working visual simulation/diagram (`s1()..sN()`), Pfizer Blue/Cyan/Teal Light & Dark toggle, bottom controls (`Prev/Next/Pips/Replay/Pause/Speed/Theme`), and `Escape` fullscreen bridge.\n"
                "4. **Quick Auto-Synthesized Deck from Uploaded File:** Call `generate_html_presentation(filename='presentation.html', source_file=..., theme='light'|'dark')` when summarizing an uploaded CSV/XLSX/PDF directly.\n"
                "5. **Mandatory Multi-Slide Visual QA:** Always run `browser_open(url='<filename>.html')` immediately after saving to verify `verified_ok=True` (0 console errors, 0 failed requests, and 0 layout/connector/overlap/contrast defects across all slides).\n"
            ),
            "references/keynote-deck-playbook.md": (
                "# Keynote-Grade Bespoke HTML Presentation Blueprint (1920x1080 Scaled Stage)\n\n"
                "## Core Craft Principles (Board-Ready Visual Storytelling)\n"
                "- **One clear idea per slide, motion explains cause -> effect.** Avoid repetitive text boxes; make each slide's center a bespoke working SVG diagram or animated simulation tailored to the topic.\n"
                "- **Fixed 1920x1080 virtual `#stage` scaled cleanly to fit `#viewport`:** `const k = Math.min(vp.clientWidth / 1920, vp.clientHeight / 1080) * 0.97; stage.style.transform = 'translate(-50%,-50%) scale(' + k + ')';`. This guarantees crisp typography, generous margins, and zero awkward responsive wrapping at any screen size.\n"
                "- **Pfizer Blue + Optimus Gradient Palette (Light & Dark Mode Toggle):**\n"
                "  - Dark Mode (boardroom showcase): deep navy ground `#0b1433`, elevated panels `#111c44` / `#16235a`, borders `#263673`, Pfizer Cobalt `#0000c9` / `#3b4fd8` / `#8396ff`, Optimus Cyan/Teal `#00a8e1` / `#4fc1c6` for positive/real-time flow, Warm Amber `#f29a3f` / Coral `#e8452c` for bottlenecks/pain points.\n"
                "  - Light Mode: `#eef3fc` backdrop, `#ffffff` stage, `#050038` ink, Pfizer Cobalt `#0000c9` -> Electric `#0052ff` -> Cyan `#00a8e1` -> Teal `#0fbcb0`.\n"
                "  - Include a Light/Dark toggle button (`D` key or dock button) toggling `data-theme='dark'|'light'`.\n\n"
                "## Bespoke Per-Slide Animation Archetypes (Tailor to Topic)\n"
                "1. **Slide 1 (Cover):** Full-width sweeping SVG Story Arc (e.g. Today -> The Shift -> Tomorrow) or bespoke topic visual where `DrawSVGPlugin` draws the gradient curve while `MotionPathPlugin` rides a glowing orb along it and pops milestone beats in sync.\n"
                "2. **Comparison / Problem vs Solution:** Side-by-side working simulations — left panel animates the real pain (piling queue, ticking clock, error bar shaking/failing, delay counter); right panel animates the smooth continuous target state (streaming glowing orbs flashing downstream systems live).\n"
                "3. **Architecture / How It Works:** Multi-tier banded SVG (`Layer 1 -> Layer 2 -> Layer 3`) with horizontal bus/stream pipe and `MotionPathPlugin` packets routing across layers, pulsing destination nodes when packets arrive.\n"
                "4. **End-to-End Flow / Pipeline:** Live elapsed timer counting up as a glowing token hops stage-to-stage, lighting up each stage card, popping timing chips and staggered checkmarks, followed by dramatic before/after comparison bars.\n"
                "5. **ROI / Impact / Roadmap:** Animated KPI count-ups (`tabular-nums`) + animated horizontal progress roadmap with pulsing active milestone ring + crisp executive Decision Ask banner.\n\n"
                "## Offline Reliability & Visual QA Rules (Mandatory)\n"
                "- **Zero External CDNs / Fonts:** Use system display/sans stacks (`\"Plus Jakarta Sans\", \"Inter\", -apple-system, BlinkMacSystemFont, \"Segoe UI\", sans-serif`) and include ONLY these offline markers right before your script:\n"
                "  ```html\n"
                "  <!-- OPTIMUS_GSAP_INLINE -->\n"
                "  <!-- OPTIMUS_DRAW_SVG_INLINE -->\n"
                "  <!-- OPTIMUS_MOTION_PATH_INLINE -->\n"
                "  ```\n"
                "  Then call `gsap.registerPlugin(DrawSVGPlugin, MotionPathPlugin);` inside your `<script>`.\n"
                "- **Zero Ghost Artifacts:** Hide inactive slides with `display: none` (active/transitioning slide uses `display: block`), NOT `visibility: hidden` (which leaks SVG `<filter>` rectangles in Chromium). Use `gsap.context()` per slide and revert on exit.\n"
                "- **Visible SVG Gradients & Crisp Borders:** Always set `gradientUnits=\"userSpaceOnUse\"` with explicit coordinates on every `<linearGradient>` (so horizontal/vertical paths never turn invisible). Wrap any card accent stripe inside an SVG `<clipPath>` matching the card `rx`.\n"
                "- **Controls & Escape Fullscreen Bridge:** Bottom dock with `Prev (#prev)`, slide counter, clickable pips, `Next (#next)`, `Replay`, `Pause/Play`, `Speed (0.5x–2x)`, and `Light/Dark` button. Expose `window.go = go` so Optimus's automated Visual QA sweeps every slide, and handle `Escape` by posting `window.parent.postMessage({ type: 'optimus-exit-fullscreen' }, '*')`.\n"
            ),
            "references/provenance.md": (
                "# Provenance\n\n"
                "- Based on GreenSock GSAP 3 (`https://gsap.com`), official `greensock/gsap-skills`, and the uploaded `gsap-animator` skill.\n"
                "- Enhanced and fine-tuned by Pfizer Digital Platform Engineering to match the Optimus Light & Dark design system with offline vendored GSAP 3.12.7.\n"
            ),
            "assets/template.html": OPTIMUS_UNIFIED_TEMPLATE_HTML,
            "assets/presentation-template.html": OPTIMUS_PRESENTATION_TEMPLATE_HTML,
            "examples/EXAMPLES.md": (
                "# Example Prompts Routed to GSAP Motion Studio\n\n"
                "- \"Create an animated infographic dashboard from Site_Summary_Report.pdf with dark mode.\"\n"
                "- \"Build an executive presentation deck on our Q3 SLA performance and P1 incident reductions.\"\n"
                "- \"Turn this Excel dataset into an animated dashboard with line graph, table filters, and dark mode toggle.\"\n"
                "- \"Create an animated architecture diagram showing Pfizer SSO -> Optimus -> Dynatrace & ServiceNow.\"\n"
            ),
        },
    }
