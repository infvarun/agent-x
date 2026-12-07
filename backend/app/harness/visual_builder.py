"""Visualizer Agent Engine: MermaidJS 11.4 + GSAP 3.12.7 Solution Visualization Builder.

Builds 100% self-contained single-file interactive visualizations of any Command Center
solution in Optimus's Pfizer Digital Light & Dark Mode template:
- Sequence Diagrams (MermaidJS `sequenceDiagram` + GSAP animated actor/message entrances)
- Flowcharts & Decision Workflows (MermaidJS `flowchart` + GSAP staggered node/edge reveals)
- Animated Solution Infographics (GSAP 3 KPI counters, workflow step pulses, root-cause vs action cards)
- Architecture & Impact Maps (MermaidJS layered topology + GSAP choreography)
- Hybrid `"auto"` mode combining MermaidJS diagram + GSAP animated workflow & impact KPIs
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

from .gsap_vendor import gsap_inline_tag, mermaid_inline_tag

VALID_VISUAL_TYPES = ("sequence", "flowchart", "infographic", "architecture", "auto")


def _clean_mermaid(raw: str, visual_type: str, title: str, steps: list[dict[str, str]]) -> str:
    """Sanitize LLM-authored Mermaid syntax and provide a guaranteed valid fallback diagram."""
    txt = (raw or "").strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        txt = "\n".join(lines).strip()

    # Ensure unquoted parentheses/brackets inside [Node (Detail)] labels are safely quoted for Mermaid 11
    def _quote_label(m: re.Match[str]) -> str:
        node_id, inner = m.group(1), m.group(2)
        if inner.startswith('"') and inner.endswith('"'):
            return m.group(0)
        if any(ch in inner for ch in ("(", ")", ":", "/", "&")):
            safe = inner.replace('"', "'")
            return f'{node_id}["{safe}"]'
        return m.group(0)

    if txt:
        header_low = txt.splitlines()[0].strip().lower()
        if any(
            header_low.startswith(k)
            for k in ("sequencediagram", "flowchart", "graph ", "statediagram", "erdiagram", "classdiagram")
        ):
            if header_low.startswith("sequencediagram"):
                # Mermaid 11 treats `;` as a statement delimiter in sequenceDiagram and `#` as entity start
                fixed_lines: list[str] = []
                for ln in txt.splitlines():
                    s_ln = ln.strip()
                    if not s_ln or s_ln.startswith("%%"):
                        fixed_lines.append(ln)
                        continue
                    # Preserve line indentation while replacing `;` inside message/note/block text
                    ln_safe = ln.replace(";", " — ").replace("#", "No. ")
                    fixed_lines.append(ln_safe)
                return "\n".join(fixed_lines)
            if header_low.startswith(("flowchart", "graph ")):
                txt = re.sub(r"([A-Za-z0-9_]+)\[([^\]\n]+)\]", _quote_label, txt)
                return txt
            return txt

    # Build a crisp fallback Mermaid diagram from `steps` and `title` when `mermaid_code` is empty
    safe_steps = steps[:6] or [
        {"title": "Detect & Triage", "detail": "Correlate incident signals"},
        {"title": "Isolate Root Cause", "detail": "Verify telemetry & logs"},
        {"title": "Apply Remediation", "detail": "Execute approved fix"},
        {"title": "Verify Recovery", "detail": "Confirm SLA stability"},
    ]
    if visual_type == "sequence":
        lines = [
            "sequenceDiagram",
            "    autonumber",
            "    participant Ops as Support Engineer",
            "    participant Prime as Optimus Prime",
            "    participant Sys as Target Service",
            "    participant Obs as Telemetry & ITSM",
        ]
        for idx, st in enumerate(safe_steps):
            lbl = (st["title"] or f"Step {idx + 1}").replace(":", " -").replace(";", ",")[:68]
            if idx == 0:
                lines.append(f"    Ops->>Prime: {lbl}")
            elif idx % 2 == 1:
                lines.append(f"    Prime->>Obs: {lbl}")
                lines.append("    Obs-->>Prime: Grounded diagnostics returned")
            else:
                lines.append(f"    Prime->>Sys: {lbl}")
                lines.append("    Sys-->>Ops: Healthy status confirmed")
        return "\n".join(lines)

    # Flowchart / architecture / auto default
    direction = "LR" if len(safe_steps) <= 4 else "TD"
    lines = [f"flowchart {direction}"]
    prev_id = ""
    for idx, st in enumerate(safe_steps, start=1):
        nid = f"S{idx}"
        lbl = f"{idx}. {st['title']}" + (f" - {st['detail'][:44]}" if st.get("detail") else "")
        lbl = lbl.replace('"', "'")
        lines.append(f'    {nid}["{lbl}"]')
        if prev_id:
            lines.append(f"    {prev_id} --> {nid}")
        prev_id = nid
    return "\n".join(lines)


def build_solution_visualization(
    *,
    title: str = "Solution Visualization",
    subtitle: str = "",
    visual_type: str = "auto",
    mermaid_code: str = "",
    metrics: list[dict[str, Any]] | None = None,
    steps: list[dict[str, Any]] | None = None,
    highlights: list[dict[str, Any]] | None = None,
    takeaway: str = "",
    theme: str = "light",
) -> tuple[str, dict[str, Any]]:
    """Build a self-contained single-file MermaidJS 11 + GSAP 3.12.7 solution visualization HTML."""
    vtype = (visual_type or "auto").strip().lower()
    if vtype not in VALID_VISUAL_TYPES:
        vtype = "auto"

    clean_theme = (theme or "light").strip().lower()
    if clean_theme not in ("light", "dark"):
        clean_theme = "dark" if clean_theme == "midnight" else "light"

    norm_steps: list[dict[str, str]] = []
    for st in (steps or [])[:8]:
        if isinstance(st, dict):
            norm_steps.append({
                "title": str(st.get("title") or st.get("label") or "").strip(),
                "detail": str(st.get("detail") or st.get("description") or st.get("text") or "").strip(),
                "owner": str(st.get("owner") or st.get("actor") or "").strip(),
            })
        elif str(st).strip():
            norm_steps.append({"title": str(st).strip(), "detail": "", "owner": ""})

    norm_metrics: list[dict[str, Any]] = []
    for m in (metrics or [])[:4]:
        if isinstance(m, dict):
            raw_v = m.get("value")
            val_str = str(raw_v if raw_v is not None else "—").strip()
            num_match = re.match(
                r"^([\$€£~<>+\-]?)\s*(-?\d[\d,]*(?:\.\d+)?)\s*(%|ms|s|sec|min|mins|hr|hrs|h|d|x|k|K|M|B|GB|MB|KB|req/s|rps|users|errors)?$",
                val_str,
            )
            if num_match:
                prefix = str(m.get("prefix") or num_match.group(1) or "").strip()
                num_val = float(num_match.group(2).replace(",", ""))
                suffix = str(m.get("suffix") or num_match.group(3) or "").strip()
                if any(ch.isdigit() for ch in prefix):
                    prefix = ""
                if suffix and suffix[0].isalpha() and not suffix.startswith(" "):
                    suffix = " " + suffix
                norm_metrics.append({
                    "label": str(m.get("label") or "Metric").strip(),
                    "numeric": True,
                    "value": int(num_val) if num_val.is_integer() else round(num_val, 2),
                    "display": val_str,
                    "prefix": prefix,
                    "suffix": suffix,
                    "detail": str(m.get("detail") or m.get("delta") or "").strip(),
                })
            else:
                norm_metrics.append({
                    "label": str(m.get("label") or "Status").strip(),
                    "numeric": False,
                    "value": val_str,
                    "display": val_str,
                    "prefix": "",
                    "suffix": "",
                    "detail": str(m.get("detail") or m.get("delta") or "").strip(),
                })

    norm_highlights: list[dict[str, str]] = []
    for h in (highlights or [])[:4]:
        if isinstance(h, dict):
            norm_highlights.append({
                "tag": str(h.get("tag") or h.get("kind") or "Insight").strip(),
                "title": str(h.get("title") or "").strip(),
                "detail": str(h.get("detail") or h.get("text") or "").strip(),
            })
        elif str(h).strip():
            norm_highlights.append({"tag": "Insight", "title": str(h).strip(), "detail": ""})

    include_mermaid = vtype != "infographic" or bool((mermaid_code or "").strip())
    final_mermaid = _clean_mermaid(mermaid_code, vtype, title, norm_steps) if include_mermaid else ""

    safe_title = (title or "Solution Visualization").strip()
    safe_sub = (subtitle or "").strip() or {
        "sequence": "Interactive MermaidJS Sequence Diagram & GSAP Choreography",
        "flowchart": "Interactive MermaidJS Decision Flowchart & GSAP Workflow",
        "infographic": "Animated Executive Solution Infographic (GSAP 3)",
        "architecture": "Interactive Architecture & Impact Flow (MermaidJS + GSAP)",
        "auto": "Interactive Solution Visual (MermaidJS + GSAP 3)",
    }[vtype]

    spec = {
        "title": safe_title,
        "subtitle": safe_sub,
        "visualType": vtype,
        "mermaid": final_mermaid,
        "metrics": norm_metrics,
        "steps": norm_steps,
        "highlights": norm_highlights,
        "takeaway": (takeaway or "").strip(),
        "theme": clean_theme,
    }
    spec_json = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    title_esc = html.escape(safe_title)
    sub_esc = html.escape(safe_sub)

    mermaid_tag = mermaid_inline_tag() if include_mermaid else ""
    gsap_tag = gsap_inline_tag(include_scrolltrigger=False)

    doc = f"""<!doctype html>
<html lang="en" data-theme="{clean_theme}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title_esc}</title>
<style>
  :root,
  [data-theme="light"] {{
    --bg: #f7f8fa;
    --surface: #ffffff;
    --surface-soft: #fafbfc;
    --ink-deep: #050038;
    --ink: #141933;
    --slate: #4c5570;
    --muted: #66708a;
    --line: #e0e2e8;
    --line-strong: #c7cad5;
    --pfizer: #0000c9;
    --pfizer-bright: #0068d1;
    --pfizer-tint: #eef2ff;
    --teal: #0fbcb0;
    --success: #00a86b;
    --warn: #d97706;
    --coral: #d63636;
    --shadow: 0 6px 20px -8px rgba(5, 0, 56, 0.09);
    --font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
  }}
  [data-theme="dark"] {{
    --bg: #070b18;
    --surface: #111932;
    --surface-soft: #172242;
    --ink-deep: #f8fafc;
    --ink: #e2e8f0;
    --slate: #a8b5d1;
    --muted: #8292b5;
    --line: rgba(148, 163, 184, 0.2);
    --line-strong: rgba(148, 163, 184, 0.34);
    --pfizer: #4f6dff;
    --pfizer-bright: #38bdf8;
    --pfizer-tint: rgba(79, 109, 255, 0.18);
    --teal: #2dd4bf;
    --success: #34d399;
    --warn: #fbbf24;
    --coral: #fb7185;
    --shadow: 0 14px 36px -10px rgba(0, 0, 0, 0.62);
  }}
  * {{ box-sizing: border-box; margin: 0; }}
  body {{
    background:
      radial-gradient(860px 420px at 90% -5%, var(--pfizer-tint), transparent 55%),
      radial-gradient(640px 360px at 8% 92%, rgba(15, 188, 176, 0.09), transparent 52%),
      var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    padding: 18px 20px 44px;
    -webkit-font-smoothing: antialiased;
    transition: background-color 220ms ease, color 220ms ease;
  }}
  .wrap {{ max-width: 1180px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
  .hero {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 18px 22px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
  }}
  .hero::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3.5px;
    background: linear-gradient(90deg, var(--pfizer), var(--pfizer-bright), var(--teal));
  }}
  .eyebrow {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--pfizer);
    margin-bottom: 4px;
  }}
  .eyebrow-dot {{ width: 7px; height: 7px; border-radius: 50%; background: var(--teal); }}
  h1 {{
    font-family: var(--font-display);
    font-size: clamp(20px, 2.5vw, 27px);
    font-weight: 800;
    letter-spacing: -0.025em;
    color: var(--ink-deep);
    line-height: 1.18;
  }}
  .sub {{ font-size: 13px; color: var(--slate); margin-top: 3px; }}
  .toolbar {{ display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .tool-btn {{
    height: 30px;
    padding: 0 11px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface-soft);
    color: var(--ink);
    font: inherit;
    font-size: 11.5px;
    font-weight: 600;
    cursor: pointer;
    transition: border-color 150ms ease, color 150ms ease;
  }}
  .tool-btn:hover {{ border-color: var(--pfizer); color: var(--pfizer); }}
  .tool-btn.is-primary {{ background: var(--pfizer); border-color: var(--pfizer); color: #fff; }}

  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 12px; }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 15px 17px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
  }}
  .kpi-card::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3px;
    background: var(--accent, var(--pfizer));
  }}
  .kpi-lbl {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .kpi-val {{
    font-family: var(--font-display);
    font-size: 26px;
    font-weight: 800;
    color: var(--ink-deep);
    font-variant-numeric: tabular-nums;
    margin-top: 5px;
    line-height: 1.2;
  }}
  .kpi-val.is-long {{ font-size: 18px; }}
  .kpi-det {{ font-size: 12px; color: var(--slate); margin-top: 3px; }}

  .diagram-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 18px 20px;
    box-shadow: var(--shadow);
    overflow: hidden;
  }}
  .card-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 14px;
    flex-wrap: wrap;
  }}
  .card-title {{ font-family: var(--font-display); font-size: 14px; font-weight: 700; color: var(--ink-deep); }}
  .diagram-stage {{
    width: 100%;
    overflow: auto;
    min-height: 240px;
    display: flex;
    align-items: flex-start;
    justify-content: flex-start;
    padding: 18px 14px;
    border-radius: 12px;
    background: var(--surface-soft);
    border: 1px solid var(--line);
  }}
  .diagram-zoom {{
    transform-origin: center top;
    transition: transform 180ms ease;
    min-width: 100%;
    display: flex;
    justify-content: center;
  }}
  .diagram-zoom svg {{ max-width: 100%; height: auto; display: block; margin: 0 auto; }}

  .flow-wrap {{ display: flex; align-items: stretch; gap: 0; flex-wrap: wrap; }}
  .flow-step {{
    flex: 1 1 175px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 15px 14px;
    box-shadow: var(--shadow);
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .flow-top {{ display: flex; align-items: center; gap: 8px; }}
  .flow-num {{
    width: 26px;
    height: 26px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--pfizer), var(--teal));
    color: #fff;
    font-size: 12px;
    font-weight: 800;
    display: grid;
    place-items: center;
    flex-shrink: 0;
  }}
  .flow-owner {{ font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--pfizer); }}
  .flow-step strong {{ font-size: 13.5px; color: var(--ink-deep); }}
  .flow-step p {{ font-size: 12px; color: var(--slate); line-height: 1.45; }}
  .flow-link {{ flex: 0 0 24px; align-self: center; height: 2.5px; background: linear-gradient(90deg, var(--pfizer), var(--teal)); }}

  .hl-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }}
  .hl-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3.5px solid var(--pfizer);
    border-radius: 12px;
    padding: 13px 15px;
    box-shadow: var(--shadow);
  }}
  .hl-tag {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--pfizer); }}
  .hl-card strong {{ display: block; font-size: 13.5px; color: var(--ink-deep); margin-top: 3px; }}
  .hl-card p {{ font-size: 12px; color: var(--slate); margin-top: 4px; line-height: 1.45; }}

  .takeaway {{
    background: var(--pfizer-tint);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 12px 16px;
    font-size: 13px;
    font-weight: 600;
    color: var(--ink-deep);
  }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero vis-anim">
    <div>
      <div class="eyebrow"><span class="eyebrow-dot"></span> OPTIMUS VISUALIZER · MERMAIDJS + GSAP</div>
      <h1>{title_esc}</h1>
      <p class="sub">{sub_esc}</p>
    </div>
    <div class="toolbar">
      <button type="button" class="tool-btn" id="zoomOutBtn" title="Zoom out">−</button>
      <button type="button" class="tool-btn" id="zoomResetBtn" title="Reset zoom">100%</button>
      <button type="button" class="tool-btn" id="zoomInBtn" title="Zoom in">+</button>
      <button type="button" class="tool-btn" id="replayBtn">Replay</button>
      <button type="button" class="tool-btn" id="svgBtn" style="display:none">Export SVG</button>
      <button type="button" class="tool-btn is-primary" id="themeBtn">Dark Mode</button>
    </div>
  </header>

  <section class="kpi-grid" id="kpiHost" style="display:none"></section>

  <section class="diagram-card vis-anim" id="diagramCard" style="display:none">
    <div class="card-head">
      <span class="card-title" id="diagramTitle">Interactive Solution Diagram</span>
      <span class="sub" id="diagramHint" style="margin:0">MermaidJS + GSAP</span>
    </div>
    <div class="diagram-stage">
      <div class="diagram-zoom" id="mermaidHost"></div>
    </div>
  </section>

  <section class="flow-wrap" id="flowHost" style="display:none"></section>
  <section class="hl-grid" id="hlHost" style="display:none"></section>
  <div class="takeaway vis-anim" id="takeawayBox" style="display:none"></div>
</div>

<script>
const SPEC = {spec_json};
const ACCENTS = ["var(--pfizer)", "var(--teal)", "var(--success)", "var(--warn)"];
let zoomLevel = 1;
let renderedSvg = "";

function esc(s) {{
  return String(s || "").replace(/[&<>"]/g, (ch) => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }}[ch]));
}}

// Render static KPIs, Workflow Steps, Highlights & Takeaway immediately
if (SPEC.metrics && SPEC.metrics.length) {{
  const kh = document.getElementById("kpiHost");
  kh.style.display = "grid";
  kh.innerHTML = SPEC.metrics.map((m, idx) => {{
    const attr = m.numeric ? ` data-value="${{esc(m.value)}}" data-prefix="${{esc(m.prefix)}}" data-suffix="${{esc(m.suffix)}}"` : "";
    const initText = esc(m.display || (m.numeric ? `${{m.prefix || ""}}${{m.value}}${{m.suffix || ""}}` : m.value));
    const longCls = initText.length > 14 ? " is-long" : "";
    return `<div class="kpi-card vis-anim" style="--accent:${{ACCENTS[idx % ACCENTS.length]}}"><div class="kpi-lbl">${{esc(m.label)}}</div><div class="kpi-val${{m.numeric ? " stat-num" : ""}}${{longCls}}"${{attr}}>${{initText}}</div>${{m.detail ? `<div class="kpi-det">${{esc(m.detail)}}</div>` : ""}}</div>`;
  }}).join("");
}}

if (SPEC.steps && SPEC.steps.length) {{
  const fh = document.getElementById("flowHost");
  fh.style.display = "flex";
  fh.innerHTML = SPEC.steps.map((st, idx) =>
    `<div class="flow-step vis-anim"><div class="flow-top"><span class="flow-num">${{idx + 1}}</span>${{st.owner ? `<span class="flow-owner">${{esc(st.owner)}}</span>` : ""}}</div><strong>${{esc(st.title)}}</strong>${{st.detail ? `<p>${{esc(st.detail)}}</p>` : ""}}</div>` +
    (idx < SPEC.steps.length - 1 ? '<div class="flow-link"></div>' : "")
  ).join("");
}}

if (SPEC.highlights && SPEC.highlights.length) {{
  const hh = document.getElementById("hlHost");
  hh.style.display = "grid";
  hh.innerHTML = SPEC.highlights.map((h) =>
    `<div class="hl-card vis-anim"><div class="hl-tag">${{esc(h.tag)}}</div><strong>${{esc(h.title)}}</strong>${{h.detail ? `<p>${{esc(h.detail)}}</p>` : ""}}</div>`
  ).join("");
}}

if (SPEC.takeaway) {{
  const tb = document.getElementById("takeawayBox");
  tb.style.display = "block";
  tb.textContent = SPEC.takeaway;
}}
</script>
{mermaid_tag}
{gsap_tag}
<script>
let masterTl = null;

function isDark() {{
  return document.documentElement.getAttribute("data-theme") === "dark";
}}

function syncThemeBtn() {{
  document.getElementById("themeBtn").textContent = isDark() ? "Light Mode" : "Dark Mode";
}}

async function renderMermaidDiagram() {{
  if (!SPEC.mermaid) return;
  const card = document.getElementById("diagramCard");
  const host = document.getElementById("mermaidHost");
  card.style.display = "block";
  const labels = {{
    sequence: "Sequence Diagram",
    flowchart: "Solution Flowchart",
    architecture: "Architecture & Impact Flow",
    auto: "Interactive Solution Diagram"
  }};
  document.getElementById("diagramTitle").textContent = labels[SPEC.visualType] || "Interactive Solution Diagram";

  if (typeof window.mermaid === "undefined") {{
    host.innerHTML = `<pre style="font-size:12px;color:var(--slate);white-space:pre-wrap">${{esc(SPEC.mermaid)}}</pre>`;
    return;
  }}

  const dark = isDark();
  window.__OPTIMUS_MERMAID_ERROR__ = null;
  host.removeAttribute("data-mermaid-error");
  // Remove any orphan error SVGs Mermaid 11 might have injected into document.body
  document.querySelectorAll('svg[aria-roledescription="error"], [id^="doptmmd_"]').forEach((el) => el.remove());

  window.mermaid.initialize({{
    startOnLoad: false,
    securityLevel: "loose",
    suppressErrorRendering: true,
    theme: "base",
    sequence: {{
      useMaxWidth: true,
      diagramMarginX: 28,
      diagramMarginY: 18,
      actorMargin: 44,
      boxMargin: 12,
      messageMargin: 36,
      wrap: true
    }},
    flowchart: {{
      useMaxWidth: true,
      htmlLabels: true,
      curve: "basis",
      padding: 14
    }},
    themeVariables: dark
      ? {{
          background: "#172242",
          primaryColor: "#1d2c59",
          primaryTextColor: "#f8fafc",
          primaryBorderColor: "#4f6dff",
          lineColor: "#2dd4bf",
          secondaryColor: "#162140",
          tertiaryColor: "#0e162c",
          actorBkg: "#1d2c59",
          actorBorder: "#4f6dff",
          actorTextColor: "#f8fafc",
          signalColor: "#9ceeff",
          signalTextColor: "#e2e8f0",
          noteBkgColor: "#1e293b",
          noteTextColor: "#f8fafc",
          noteBorderColor: "#2dd4bf",
          fontFamily: "Inter, -apple-system, sans-serif"
        }}
      : {{
          background: "#fafbfc",
          primaryColor: "#eef2ff",
          primaryTextColor: "#050038",
          primaryBorderColor: "#0000c9",
          lineColor: "#0068d1",
          secondaryColor: "#e6f9f1",
          tertiaryColor: "#ffffff",
          actorBkg: "#eef2ff",
          actorBorder: "#0000c9",
          actorTextColor: "#050038",
          signalColor: "#0000c9",
          signalTextColor: "#141933",
          noteBkgColor: "#fff8e0",
          noteTextColor: "#050038",
          noteBorderColor: "#d97706",
          fontFamily: "Inter, -apple-system, sans-serif"
        }}
  }});

  try {{
    const id = "optmmd_" + Math.random().toString(36).slice(2, 9);
    const out = await window.mermaid.render(id, SPEC.mermaid);
    renderedSvg = out.svg || "";
    host.innerHTML = renderedSvg;
    document.getElementById("svgBtn").style.display = renderedSvg ? "inline-flex" : "none";
  }} catch (err) {{
    // Clean up any error SVG Mermaid injected into body and surface error transparently for Visual QA
    document.querySelectorAll('svg[aria-roledescription="error"], [id^="doptmmd_"]').forEach((el) => el.remove());
    const errMsg = (err && (err.message || String(err))) || "Mermaid syntax error";
    window.__OPTIMUS_MERMAID_ERROR__ = errMsg;
    host.setAttribute("data-mermaid-error", "true");
    host.innerHTML = `<div style="padding:14px 16px;border-radius:10px;border:1px solid var(--coral);background:rgba(214,54,54,0.08);color:var(--coral);font-size:12.5px;max-width:100%"><strong>Diagram Syntax Error:</strong> ${{esc(errMsg)}}<pre style="margin-top:8px;font-size:11px;color:var(--slate);white-space:pre-wrap">${{esc(SPEC.mermaid)}}</pre></div>`;
  }}
}}

function countUp(el) {{
  const raw = String(el.dataset.value || "0");
  const end = parseFloat(raw) || 0;
  const prefix = el.dataset.prefix || "";
  const suffix = el.dataset.suffix || "";
  const dec = (raw.split(".")[1] || "").length;
  const obj = {{ v: 0 }};
  return window.gsap.to(obj, {{
    v: end,
    duration: 0.72,
    ease: "power2.out",
    onUpdate: () => {{
      el.textContent = prefix + obj.v.toFixed(dec).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g, ",") + suffix;
    }}
  }});
}}

function runGsapMotion() {{
  if (typeof window.gsap === "undefined") return;
  if (masterTl) masterTl.kill();
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const tl = window.gsap.timeline({{ defaults: {{ ease: "power3.out", duration: 0.45 }} }});
  tl.fromTo(".hero", {{ opacity: 0, y: 12 }}, {{ opacity: 1, y: 0, clearProps: "transform,opacity" }})
    .fromTo(".kpi-card", {{ opacity: 0, y: 14, scale: 0.97 }}, {{ opacity: 1, y: 0, scale: 1, stagger: 0.06, clearProps: "transform,opacity" }}, "-=0.26")
    .addLabel("kpiCount", "<");

  document.querySelectorAll(".stat-num").forEach((el) => tl.add(countUp(el), "kpiCount"));

  // IMPORTANT: Never animate `y` or `clearProps: "transform"` on Mermaid SVG `.node` / `.actor` elements
  // because Mermaid positions them via SVG `transform="translate(x,y)"`! Animate opacity & edge strokes safely.
  const mmdNodes = document.querySelectorAll("#mermaidHost svg .node, #mermaidHost svg .actor, #mermaidHost svg .messageText, #mermaidHost svg .note");
  const mmdEdges = document.querySelectorAll("#mermaidHost svg .flowchart-link, #mermaidHost svg .messageLine0, #mermaidHost svg .messageLine1");
  if (mmdNodes.length || mmdEdges.length) {{
    tl.fromTo("#diagramCard", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, clearProps: "transform,opacity" }}, "-=0.22");
    if (mmdNodes.length) {{
      tl.fromTo(mmdNodes, {{ opacity: 0 }}, {{ opacity: 1, stagger: 0.035, duration: 0.34, clearProps: "opacity" }}, "-=0.22");
    }}
    if (mmdEdges.length) {{
      tl.fromTo(mmdEdges, {{ opacity: 0 }}, {{ opacity: 1, stagger: 0.025, duration: 0.28, clearProps: "opacity" }}, "-=0.26");
    }}
  }}
  const flowSteps = document.querySelectorAll(".flow-step");
  if (flowSteps.length) {{
    tl.fromTo(flowSteps, {{ opacity: 0, y: 16, scale: 0.97 }}, {{ opacity: 1, y: 0, scale: 1, stagger: 0.08, clearProps: "transform,opacity" }}, "-=0.22")
      .fromTo(".flow-link", {{ scaleX: 0, transformOrigin: "0% 50%" }}, {{ scaleX: 1, duration: 0.32, stagger: 0.08, clearProps: "transform" }}, "-=0.28");
  }}
  const hls = document.querySelectorAll(".hl-card");
  if (hls.length) {{
    tl.fromTo(hls, {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, stagger: 0.07, clearProps: "transform,opacity" }}, "-=0.2");
  }}
  if (reduced) tl.progress(1);
  masterTl = tl;
}}

function applyZoom() {{
  const host = document.getElementById("mermaidHost");
  host.style.transform = `scale(${{zoomLevel}})`;
  document.getElementById("zoomResetBtn").textContent = `${{Math.round(zoomLevel * 100)}}%`;
}}

document.getElementById("zoomInBtn").onclick = () => {{ zoomLevel = Math.min(2.0, +(zoomLevel + 0.15).toFixed(2)); applyZoom(); }};
document.getElementById("zoomOutBtn").onclick = () => {{ zoomLevel = Math.max(0.55, +(zoomLevel - 0.15).toFixed(2)); applyZoom(); }};
document.getElementById("zoomResetBtn").onclick = () => {{ zoomLevel = 1; applyZoom(); }};
document.getElementById("replayBtn").onclick = () => runGsapMotion();
document.getElementById("svgBtn").onclick = () => {{
  if (!renderedSvg) return;
  const url = URL.createObjectURL(new Blob([renderedSvg], {{ type: "image/svg+xml;charset=utf-8" }}));
  const a = document.createElement("a");
  a.href = url;
  a.download = "solution-diagram.svg";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}};
async function toggleTheme() {{
  const next = isDark() ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  syncThemeBtn();
  await renderMermaidDiagram();
}}
document.getElementById("themeBtn").onclick = () => void toggleTheme();
window.addEventListener("keydown", (e) => {{
  if (e.key && e.key.toLowerCase() === "d" && !e.metaKey && !e.ctrlKey) void toggleTheme();
}});

syncThemeBtn();
renderMermaidDiagram().then(() => runGsapMotion());
</script>
</body>
</html>
"""
    return doc, {
        "title": safe_title,
        "visual_type": vtype,
        "has_mermaid": bool(final_mermaid),
        "step_count": len(norm_steps),
        "metric_count": len(norm_metrics),
        "theme": clean_theme,
    }
