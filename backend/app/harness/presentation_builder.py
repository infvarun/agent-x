"""Optimus GSAP 3 Animated Executive Presentation Builder (Pfizer Digital Light & Dark Mode).

Produces a 100% self-contained single-file 16:9 interactive presentation deck powered by
offline vendored GreenSock GSAP 3.12.7. Supports:
- Direct structured slide definitions (`slides=[...]`) including conceptual SVG dataflow diagrams
  (`pipeline`, `hub`, `cause_effect`, `layered`, `loop`) with traveling light-packet choreography
- Automatic multi-slide deck synthesis from uploaded PDF, CSV, Excel (.xlsx), or JSON files
- Native Optimus Pfizer Digital Light Mode & Dark Mode with instant runtime toggle (`D` or button)
- Fullscreen Escape bridge (`Esc` notifies parent preview wrapper to exit fullscreen cleanly)
- Keyboard navigation (`ArrowRight`, `Space`, `PageDown`, `ArrowLeft`, `PageUp`, `R` replay)
- Animated count-up KPIs, GSAP `scaleX` horizontal bars, SVG dataflow paths, and slide dots
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from .dashboard_builder import _classify_columns, _load_tabular_rows, _try_float
from .gsap_vendor import gsap_inline_tag

_VALID_LAYOUTS = (
    "cover",
    "dataflow",
    "diagram",
    "architecture",
    "cause_effect",
    "loop",
    "metrics",
    "chart",
    "bullets",
    "workflow",
    "comparison",
    "takeaway",
)
_VALID_DIAGRAM_TYPES = ("pipeline", "hub", "cause_effect", "layered", "loop")
_VALID_TONES = ("pfizer", "electric", "cyan", "teal", "iris", "emerald", "warn", "coral")


def _normalize_diagram(raw_diag: Any, fallback_layout: str) -> dict[str, Any] | None:
    if not isinstance(raw_diag, dict):
        return None
    raw_nodes = raw_diag.get("nodes") or []
    if not isinstance(raw_nodes, list) or not raw_nodes:
        return None

    dtype = str(raw_diag.get("type") or "").strip().lower()
    if dtype not in _VALID_DIAGRAM_TYPES:
        if fallback_layout == "cause_effect":
            dtype = "cause_effect"
        elif fallback_layout == "loop":
            dtype = "loop"
        elif fallback_layout == "architecture":
            dtype = "layered"
        else:
            dtype = "pipeline"

    nodes: list[dict[str, str]] = []
    default_tones = ["pfizer", "electric", "cyan", "teal", "iris", "emerald"]
    for ni, n in enumerate(raw_nodes[:6]):
        if isinstance(n, dict):
            nid = str(n.get("id") or f"n{ni + 1}").strip() or f"n{ni + 1}"
            label = str(n.get("label") or n.get("title") or nid).strip()
            sub = str(n.get("sub") or n.get("subtitle") or n.get("detail") or "").strip()
            badge = str(n.get("badge") or n.get("step") or "").strip()
            tone = str(n.get("tone") or "").strip().lower()
            if tone not in _VALID_TONES:
                tone = default_tones[ni % len(default_tones)]
            nodes.append({"id": nid, "label": label, "sub": sub, "badge": badge, "tone": tone})
        elif str(n).strip():
            nodes.append({
                "id": f"n{ni + 1}",
                "label": str(n).strip(),
                "sub": "",
                "badge": "",
                "tone": default_tones[ni % len(default_tones)],
            })

    if not nodes:
        return None

    node_ids = {n["id"] for n in nodes}
    edges: list[dict[str, str]] = []
    for e in (raw_diag.get("edges") or [])[:8]:
        if not isinstance(e, dict):
            continue
        frm = str(e.get("from") or e.get("source") or "").strip()
        to = str(e.get("to") or e.get("target") or "").strip()
        if frm in node_ids and to in node_ids and frm != to:
            edges.append({"from": frm, "to": to, "label": str(e.get("label") or "").strip()})

    if not edges and len(nodes) > 1:
        if dtype == "hub":
            hub_id = nodes[0]["id"]
            for sat in nodes[1:]:
                edges.append({"from": hub_id, "to": sat["id"], "label": ""})
        elif dtype == "loop":
            for i in range(len(nodes)):
                edges.append({"from": nodes[i]["id"], "to": nodes[(i + 1) % len(nodes)]["id"], "label": ""})
        else:
            for i in range(len(nodes) - 1):
                edges.append({"from": nodes[i]["id"], "to": nodes[i + 1]["id"], "label": ""})

    return {
        "type": dtype,
        "caption": str(raw_diag.get("caption") or "").strip(),
        "nodes": nodes,
        "edges": edges,
    }


def _synthesize_slides_from_source(
    source_path: Path,
    title: str = "",
    subtitle: str = "",
) -> tuple[str, str, list[dict[str, Any]]]:
    headers, rows, pdf_context = _load_tabular_rows(source_path)
    cat_cols, num_cols = _classify_columns(headers, rows)
    deck_title = (
        title.strip()
        or (pdf_context or {}).get("detected_title")
        or f"{source_path.stem.replace('_', ' ').replace('-', ' ').title()} Briefing"
    )
    deck_sub = (
        subtitle.strip()
        or (
            f"Executive Presentation · Extracted from {source_path.name} ({pdf_context['pages']} page(s), {len(rows)} items)"
            if pdf_context is not None
            else f"Executive Data Briefing · {len(rows)} records across {len(headers)} fields"
        )
    )

    slides: list[dict[str, Any]] = []

    # Slide 1: Cover with Hero Concept Flow
    meta_chips: list[dict[str, str]] = []
    if pdf_context and pdf_context.get("meta"):
        for m in pdf_context["meta"][:4]:
            meta_chips.append({"label": str(m.get("label") or ""), "value": str(m.get("value") or "")})
    else:
        meta_chips = [
            {"label": "Source File", "value": source_path.name},
            {"label": "Records", "value": str(len(rows))},
            {"label": "Dimensions", "value": ", ".join(cat_cols[:3]) or "General"},
            {"label": "Metrics", "value": ", ".join(num_cols[:3]) or "Summary"},
        ]

    slides.append({
        "eyebrow": "OPTIMUS EXECUTIVE PRESENTATION · PFIZER DIGITAL",
        "title": deck_title,
        "subtitle": deck_sub,
        "layout": "cover",
        "meta": meta_chips,
    })

    # Slide 2: Executive KPIs
    metrics: list[dict[str, Any]] = []
    if pdf_context and pdf_context.get("sections"):
        for sec in pdf_context["sections"]:
            for it in (sec.get("items") or []):
                v = _try_float(it.get("value"))
                if v is not None and len(metrics) < 4:
                    metrics.append({
                        "label": str(it.get("label") or "Metric"),
                        "value": v,
                        "suffix": "%" if "%" in str(it.get("value")) else "",
                        "detail": str(sec.get("title") or "Report KPI"),
                    })
    if len(metrics) < 4:
        for col_name in num_cols[:4]:
            vals = [_try_float(r.get(col_name)) for r in rows]
            clean_vals = [v for v in vals if v is not None]
            if not clean_vals:
                continue
            low = col_name.lower()
            is_avg = any(k in low for k in ("pct", "rate", "avail", "avg", "mean", "score", "mttr", "latency"))
            agg = (sum(clean_vals) / len(clean_vals)) if is_avg else sum(clean_vals)
            suffix = "%" if ("pct" in low or "avail" in low or "rate" in low) else (" min" if "min" in low else "")
            metrics.append({
                "label": col_name.replace("_", " "),
                "value": round(agg, 2),
                "suffix": suffix,
                "detail": f"{'Average' if is_avg else 'Total'} across {len(clean_vals)} records",
            })
            if len(metrics) >= 4:
                break
    if metrics:
        slides.append({
            "eyebrow": "EXECUTIVE SCORECARD",
            "title": "Headline Performance Metrics",
            "subtitle": f"Grounded figures extracted directly from {source_path.name}.",
            "layout": "metrics",
            "metrics": metrics[:4],
        })

    # Slide 3: Category / Line-Item Animated Bar Breakdown
    bars: list[dict[str, Any]] = []
    if cat_cols and num_cols:
        grp_col = cat_cols[0]
        val_col = num_cols[0]
        totals: dict[str, list[float]] = {}
        for r in rows:
            k = str(r.get(grp_col) or "Other").strip() or "Other"
            v = _try_float(r.get(val_col))
            if v is not None:
                totals.setdefault(k, []).append(v)
        is_avg = any(k in val_col.lower() for k in ("pct", "rate", "avail", "avg", "score", "mttr"))
        ranked = sorted(
            (
                (k, round((sum(vs) / len(vs)) if is_avg else sum(vs), 2))
                for k, vs in totals.items()
            ),
            key=lambda kv: kv[1],
            reverse=True,
        )[:6]
        suffix = "%" if ("pct" in val_col.lower() or "avail" in val_col.lower()) else ""
        bars = [{"label": k, "value": v, "suffix": suffix} for k, v in ranked]
        if bars:
            slides.append({
                "eyebrow": "VISUAL BREAKDOWN",
                "title": f"{val_col.replace('_', ' ')} by {grp_col.replace('_', ' ')}",
                "subtitle": f"Top {len(bars)} ranked segments computed from live source data.",
                "layout": "chart",
                "bars": bars,
            })

    # Slide 4: Structured Highlights / Sections
    bullets: list[dict[str, str]] = []
    if pdf_context and pdf_context.get("sections"):
        for sec in pdf_context["sections"][:4]:
            summary_bits = [f"{it.get('label')}: {it.get('value')}" for it in (sec.get("items") or [])[:4]]
            bullets.append({
                "title": str(sec.get("title") or "Section"),
                "detail": " · ".join(summary_bits) or "Reviewed in source document.",
            })
    else:
        for idx, r in enumerate(rows[:4], start=1):
            label = str(r.get(cat_cols[0]) if cat_cols else f"Item {idx}")
            detail_parts = [f"{c.replace('_', ' ')}: {r.get(c)}" for c in num_cols[:3] if r.get(c) not in (None, "")]
            bullets.append({"title": label, "detail": " · ".join(detail_parts) or "Verified dataset record"})
    if bullets:
        slides.append({
            "eyebrow": "KEY FINDINGS",
            "title": "Operational Breakdown & Highlights",
            "subtitle": "Structured breakdown across primary report dimensions.",
            "layout": "bullets",
            "bullets": bullets[:4],
        })

    # Slide 5: Animated Conceptual Dataflow & Action Pipeline
    slides.append({
        "eyebrow": "CONCEPTUAL DATAFLOW · ACTION PLAN",
        "title": "From Signal to Business Action",
        "subtitle": f"How {source_path.name} telemetry flows through Optimus checks into concrete safeguards.",
        "layout": "dataflow",
        "diagram": {
            "type": "pipeline",
            "caption": "Continuous feedback loop turning raw operational metrics into verified stability.",
            "nodes": [
                {"id": "ingest", "badge": "STEP 01", "label": "Ingest & Ground", "sub": source_path.name, "tone": "pfizer"},
                {"id": "analyze", "badge": "STEP 02", "label": "Isolate Outliers", "sub": "Pinpoint SLA & variance drivers", "tone": "electric"},
                {"id": "safeguard", "badge": "STEP 03", "label": "Apply Safeguards", "sub": "Align owners & release gates", "tone": "cyan"},
                {"id": "verify", "badge": "STEP 04", "label": "Track SLA Lift", "sub": "Automated Optimus cadence", "tone": "teal"},
            ],
            "edges": [
                {"from": "ingest", "to": "analyze", "label": "normalize"},
                {"from": "analyze", "to": "safeguard", "label": "prioritize"},
                {"from": "safeguard", "to": "verify", "label": "validate"},
            ],
        },
        "callout": f"Generated automatically from {source_path.name} with zero fabricated figures.",
    })

    return deck_title, deck_sub, slides


def _normalize_slides(
    title: str,
    subtitle: str,
    raw_slides: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if not raw_slides:
        return [
            {
                "eyebrow": "OPTIMUS EXECUTIVE PRESENTATION · PFIZER DIGITAL",
                "title": title or "Executive Briefing",
                "subtitle": subtitle or "Interactive animated concept & architecture presentation.",
                "layout": "cover",
                "metrics": [],
                "bars": [],
                "bullets": [],
                "steps": [],
                "meta": [],
                "diagram": None,
                "callout": "",
            },
            {
                "eyebrow": "CONCEPTUAL ARCHITECTURE",
                "title": "How End-to-End Reliability Works",
                "subtitle": "Clear flow connecting detection, decisioning, and safeguarded execution.",
                "layout": "dataflow",
                "metrics": [],
                "bars": [],
                "bullets": [],
                "steps": [],
                "meta": [],
                "diagram": {
                    "type": "pipeline",
                    "caption": "Each stage passes validated context downstream so business teams see cause and impact.",
                    "nodes": [
                        {"id": "s1", "badge": "INPUT", "label": "Live Signals", "sub": "Dynatrace & CMDB", "tone": "pfizer"},
                        {"id": "s2", "badge": "ANALYZE", "label": "Root-Cause Graph", "sub": "Isolate failing dependency", "tone": "electric"},
                        {"id": "s3", "badge": "ACT", "label": "Guided Safeguards", "sub": "Approval-gated remediation", "tone": "cyan"},
                        {"id": "s4", "badge": "VALUE", "label": "Protected SLAs", "sub": "Measurable uptime gain", "tone": "teal"},
                    ],
                    "edges": [
                        {"from": "s1", "to": "s2", "label": "telemetry"},
                        {"from": "s2", "to": "s3", "label": "remediate"},
                        {"from": "s3", "to": "s4", "label": "verify"},
                    ],
                },
                "callout": "Use arrow keys or bottom controls to step through the concept flow.",
            },
        ]

    out: list[dict[str, Any]] = []
    for idx, sl in enumerate(raw_slides[:12]):
        if not isinstance(sl, dict):
            continue
        layout = str(sl.get("layout") or "").strip().lower()
        if layout not in _VALID_LAYOUTS:
            if sl.get("diagram"):
                layout = "dataflow"
            elif idx == 0 and not sl.get("metrics") and not sl.get("bars") and not sl.get("steps") and not sl.get("bullets"):
                layout = "cover"
            elif sl.get("metrics"):
                layout = "metrics"
            elif sl.get("bars"):
                layout = "chart"
            elif sl.get("steps"):
                layout = "workflow"
            else:
                layout = "bullets"

        norm_bullets: list[dict[str, str]] = []
        for b in (sl.get("bullets") or [])[:6]:
            if isinstance(b, dict):
                norm_bullets.append({
                    "title": str(b.get("title") or b.get("label") or "").strip(),
                    "detail": str(b.get("detail") or b.get("text") or b.get("description") or "").strip(),
                })
            elif str(b).strip():
                parts = str(b).split(":", 1)
                if len(parts) == 2 and len(parts[0]) <= 42:
                    norm_bullets.append({"title": parts[0].strip(), "detail": parts[1].strip()})
                else:
                    norm_bullets.append({"title": str(b).strip(), "detail": ""})

        norm_steps: list[dict[str, str]] = []
        for st in (sl.get("steps") or [])[:5]:
            if isinstance(st, dict):
                norm_steps.append({
                    "title": str(st.get("title") or st.get("label") or "").strip(),
                    "detail": str(st.get("detail") or st.get("text") or st.get("description") or "").strip(),
                })
            elif str(st).strip():
                norm_steps.append({"title": str(st).strip(), "detail": ""})

        norm_metrics: list[dict[str, Any]] = []
        for m in (sl.get("metrics") or [])[:4]:
            if isinstance(m, dict):
                raw_v = m.get("value")
                num_v = _try_float(raw_v)
                clean_prefix = str(m.get("prefix") or "").strip()
                clean_suffix = str(m.get("suffix") or "").strip()
                if num_v is not None:
                    # Drop digits/echoed numbers if an LLM put the full formatted number into `prefix` or `suffix`
                    if any(ch.isdigit() for ch in clean_prefix):
                        clean_prefix = ""
                    if clean_prefix in ("%", "ms", "min", "mins", "s"):
                        if not clean_suffix:
                            clean_suffix = clean_prefix
                        clean_prefix = ""
                    if clean_suffix and any(ch.isdigit() for ch in clean_suffix):
                        clean_suffix = re.sub(r"^[\d,.\s+-]+", "", clean_suffix).strip()
                    if clean_suffix and clean_suffix[0].isalpha() and not clean_suffix.startswith(" "):
                        clean_suffix = " " + clean_suffix
                    if float(num_v).is_integer():
                        num_v = int(num_v)
                norm_metrics.append({
                    "label": str(m.get("label") or "KPI").strip(),
                    "value": num_v if num_v is not None else str(raw_v or "—"),
                    "numeric": num_v is not None,
                    "prefix": clean_prefix,
                    "suffix": clean_suffix,
                    "detail": str(m.get("detail") or m.get("delta") or "").strip(),
                })

        norm_bars: list[dict[str, Any]] = []
        for bar in (sl.get("bars") or [])[:7]:
            if isinstance(bar, dict):
                num_v = _try_float(bar.get("value"))
                if num_v is not None:
                    norm_bars.append({
                        "label": str(bar.get("label") or "Item").strip(),
                        "value": num_v,
                        "suffix": str(bar.get("suffix") or ""),
                    })

        norm_meta: list[dict[str, str]] = []
        for mc in (sl.get("meta") or [])[:4]:
            if isinstance(mc, dict):
                norm_meta.append({
                    "label": str(mc.get("label") or "").strip(),
                    "value": str(mc.get("value") or "").strip(),
                })

        norm_diagram = _normalize_diagram(sl.get("diagram"), layout)
        # Auto-promote `workflow` steps without an explicit diagram into an animated pipeline dataflow
        if norm_diagram is None and layout == "workflow" and norm_steps:
            tones = ["pfizer", "electric", "cyan", "teal", "iris"]
            synth_nodes = [
                {
                    "id": f"st{si + 1}",
                    "badge": f"STEP 0{si + 1}",
                    "label": st["title"],
                    "sub": st["detail"],
                    "tone": tones[si % len(tones)],
                }
                for si, st in enumerate(norm_steps)
            ]
            synth_edges = [
                {"from": synth_nodes[i]["id"], "to": synth_nodes[i + 1]["id"], "label": ""}
                for i in range(len(synth_nodes) - 1)
            ]
            norm_diagram = {"type": "pipeline", "caption": "", "nodes": synth_nodes, "edges": synth_edges}

        out.append({
            "eyebrow": str(sl.get("eyebrow") or f"SLIDE {idx + 1:02d}").strip(),
            "title": str(sl.get("title") or title or f"Slide {idx + 1}").strip(),
            "subtitle": str(sl.get("subtitle") or "").strip(),
            "layout": layout,
            "cover_style": str(sl.get("cover_style") or "auto").strip().lower(),
            "metrics": norm_metrics,
            "bars": norm_bars,
            "bullets": norm_bullets,
            "steps": norm_steps,
            "meta": norm_meta,
            "diagram": norm_diagram,
            "callout": str(sl.get("callout") or "").strip(),
        })
    return out


def build_animated_html_presentation(
    *,
    title: str = "",
    subtitle: str = "",
    slides: list[dict[str, Any]] | None = None,
    source_path: Path | None = None,
    theme: str = "light",
    accent_color: str = "#0000c9",
) -> tuple[str, dict[str, Any]]:
    """Build a 100% self-contained Optimus GSAP 3.12.7 16:9 presentation HTML deck (Light & Dark Mode)."""
    if source_path is not None and not slides:
        synth_title, synth_sub, synth_slides = _synthesize_slides_from_source(source_path, title=title, subtitle=subtitle)
        deck_title = title.strip() or synth_title
        deck_sub = subtitle.strip() or synth_sub
        norm_slides = _normalize_slides(deck_title, deck_sub, synth_slides)
    else:
        deck_title = title.strip() or "Optimus Executive Presentation"
        deck_sub = subtitle.strip() or "Interactive animated concept briefing"
        norm_slides = _normalize_slides(deck_title, deck_sub, slides)

    clean_theme = (theme or "light").strip().lower()
    if clean_theme not in ("light", "dark"):
        clean_theme = "dark" if clean_theme == "midnight" else "light"

    acc = (accent_color or "#0000c9").strip()
    if not re.match(r"^#[0-9a-fA-F]{3,8}$", acc):
        acc = "#0000c9"
    dark_acc = acc if acc.lower() != "#0000c9" else "#4f6dff"

    payload_json = json.dumps(
        {"title": deck_title, "subtitle": deck_sub, "theme": clean_theme, "slides": norm_slides},
        ensure_ascii=False,
    ).replace("</", "<\\/")
    title_esc = html.escape(deck_title)
    gsap_tags = gsap_inline_tag(include_scrolltrigger=False)

    doc = f"""<!doctype html>
<html lang="en" data-theme="{clean_theme}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title_esc}</title>
<style>
  :root,
  [data-theme="light"] {{
    --bg: #ecf2fc;
    --stage-bg: #ffffff;
    --stage-glass: rgba(255, 255, 255, 0.86);
    --surface: rgba(246, 249, 255, 0.92);
    --surface-soft: rgba(0, 0, 201, 0.06);
    --line: rgba(15, 23, 42, 0.1);
    --line-strong: rgba(0, 0, 201, 0.22);
    --grid-dot: rgba(0, 0, 201, 0.09);
    --ink-deep: #050038;
    --ink: #141933;
    --slate: #434d69;
    --muted: #64708c;
    --pfizer: {acc};
    --electric: #0052ff;
    --pfizer-bright: #0068d1;
    --pfizer-tint: rgba(0, 0, 201, 0.09);
    --cyan: #00a8e1;
    --teal: #0fbcb0;
    --iris: #5b4bff;
    --success: #00a86b;
    --warn: #d97706;
    --coral: #d63636;
    --tone-pfizer: #0000c9;
    --tone-electric: #0052ff;
    --tone-cyan: #0077b6;
    --tone-teal: #0b8f84;
    --tone-iris: #4d3df5;
    --tone-emerald: #058c5b;
    --tone-warn: #b45309;
    --tone-coral: #b91c1c;
    --shadow: 0 28px 68px -20px rgba(5, 0, 56, 0.24);
    --card-shadow: 0 10px 26px -12px rgba(0, 0, 201, 0.18);
    --dock-bg: rgba(255, 255, 255, 0.94);
    --font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
  }}
  [data-theme="dark"] {{
    --bg: #040714;
    --stage-bg: #0b1329;
    --stage-glass: rgba(14, 22, 48, 0.88);
    --surface: rgba(21, 33, 66, 0.88);
    --surface-soft: rgba(79, 109, 255, 0.15);
    --line: rgba(148, 163, 184, 0.2);
    --line-strong: rgba(56, 189, 248, 0.34);
    --grid-dot: rgba(56, 189, 248, 0.12);
    --ink-deep: #f8fafc;
    --ink: #e2e8f0;
    --slate: #a8b5d1;
    --muted: #8292b5;
    --pfizer: {dark_acc};
    --electric: #60a5fa;
    --pfizer-bright: #38bdf8;
    --pfizer-tint: rgba(79, 109, 255, 0.2);
    --cyan: #38bdf8;
    --teal: #2dd4bf;
    --iris: #818cf8;
    --success: #34d399;
    --warn: #fbbf24;
    --coral: #fb7185;
    --tone-pfizer: #818cf8;
    --tone-electric: #60a5fa;
    --tone-cyan: #38bdf8;
    --tone-teal: #2dd4bf;
    --tone-iris: #a78bfa;
    --tone-emerald: #34d399;
    --tone-warn: #fbbf24;
    --tone-coral: #fb7185;
    --shadow: 0 28px 68px -14px rgba(0, 0, 0, 0.78);
    --card-shadow: 0 12px 30px -12px rgba(0, 0, 0, 0.65);
    --dock-bg: rgba(14, 22, 44, 0.94);
  }}
  * {{ box-sizing: border-box; margin: 0; }}
  body {{
    min-height: 100vh;
    background:
      radial-gradient(960px 560px at 88% 6%, var(--pfizer-tint), transparent 58%),
      radial-gradient(680px 440px at 8% 92%, rgba(0, 168, 225, 0.14), transparent 54%),
      radial-gradient(520px 340px at 50% 50%, rgba(15, 188, 176, 0.08), transparent 60%),
      var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 18px 18px 78px;
    -webkit-font-smoothing: antialiased;
    transition: background-color 260ms ease, color 260ms ease;
  }}
  .deck-stage {{
    width: min(1100px, 100%);
    max-height: calc(100vh - 102px);
    min-height: 490px;
    aspect-ratio: 16 / 9;
    background: var(--stage-bg);
    border: 1px solid var(--line);
    border-radius: 22px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
  }}
  .deck-stage::before {{
    content: "";
    position: absolute;
    inset: 0;
    background-image: radial-gradient(var(--grid-dot) 1.15px, transparent 1.15px);
    background-size: 22px 22px;
    opacity: 0.75;
    pointer-events: none;
    z-index: 0;
  }}
  .deck-aura {{
    position: absolute;
    border-radius: 50%;
    filter: blur(56px);
    pointer-events: none;
    z-index: 0;
    opacity: 0.55;
  }}
  .deck-aura.a1 {{
    width: 440px;
    height: 440px;
    top: -160px;
    right: -120px;
    background: radial-gradient(circle, rgba(0, 0, 201, 0.22), rgba(0, 168, 225, 0.1), transparent 70%);
  }}
  .deck-aura.a2 {{
    width: 380px;
    height: 380px;
    bottom: -150px;
    left: -100px;
    background: radial-gradient(circle, rgba(15, 188, 176, 0.2), rgba(91, 75, 255, 0.08), transparent 70%);
  }}
  .deck-progress {{ position: absolute; inset: 0 0 auto 0; height: 4px; background: var(--line); z-index: 20; }}
  .deck-progress-fill {{
    height: 100%;
    width: 100%;
    background: linear-gradient(90deg, var(--pfizer), var(--electric), var(--cyan), var(--teal));
    transform-origin: 0% 50%;
    transform: scaleX(0.2);
  }}
  .deck-brand {{
    position: absolute;
    top: 16px;
    right: 22px;
    z-index: 15;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 5px 11px;
    border-radius: 999px;
    background: var(--surface);
    border: 1px solid var(--line);
    backdrop-filter: blur(8px);
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--muted);
  }}
  .brand-dot {{ width: 8px; height: 8px; border-radius: 50%; background: linear-gradient(135deg, var(--pfizer), var(--cyan), var(--teal)); }}
  .slide {{
    position: absolute;
    inset: 0;
    z-index: 5;
    padding: 38px 46px 32px;
    display: none;
    flex-direction: column;
    justify-content: center;
    gap: 14px;
    overflow-y: auto;
  }}
  .slide.is-active,
  .slide.is-exiting {{
    display: flex;
  }}
  .slide.is-cover {{
    padding: 40px 46px;
  }}
  .cover-split {{
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(260px, 0.85fr);
    gap: 28px;
    align-items: center;
    width: 100%;
  }}
  .cover-copy {{
    display: flex;
    flex-direction: column;
    gap: 14px;
    min-width: 0;
  }}
  .cover-visual {{
    background: var(--stage-glass);
    border: 1px solid var(--line-strong);
    border-radius: 20px;
    padding: 14px;
    box-shadow: var(--card-shadow);
    backdrop-filter: blur(10px);
    position: relative;
    overflow: hidden;
  }}
  .cover-visual::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3px;
    background: linear-gradient(90deg, var(--pfizer), var(--cyan), var(--teal));
  }}
  .cover-visual-caption {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--muted);
    margin-bottom: 6px;
  }}
  .s-eyebrow {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: var(--pfizer);
  }}
  .s-eyebrow::before {{
    content: "";
    width: 18px;
    height: 2.5px;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--pfizer), var(--cyan), var(--teal));
  }}
  .s-title {{
    font-family: var(--font-display);
    font-size: clamp(24px, 3vw, 38px);
    font-weight: 800;
    color: var(--ink-deep);
    letter-spacing: -0.025em;
    line-height: 1.12;
  }}
  .slide.is-cover .s-title {{ font-size: clamp(28px, 3.6vw, 44px); }}
  .s-sub {{ font-size: 14.5px; color: var(--slate); max-width: 780px; line-height: 1.48; }}

  .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-top: 4px; }}
  .meta-pill {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--pfizer);
    border-radius: 12px;
    padding: 10px 12px;
    backdrop-filter: blur(8px);
  }}
  .meta-pill small {{ display: block; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .meta-pill strong {{ display: block; font-size: 13px; font-weight: 700; color: var(--ink-deep); margin-top: 3px; }}

  /* Conceptual Animated Dataflow Canvas */
  .diagram-panel {{
    background: var(--stage-glass);
    border: 1px solid var(--line-strong);
    border-radius: 18px;
    padding: 12px 14px 10px;
    box-shadow: var(--card-shadow);
    backdrop-filter: blur(10px);
    position: relative;
    overflow: hidden;
  }}
  .diagram-panel::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3px;
    background: linear-gradient(90deg, var(--pfizer), var(--electric), var(--cyan), var(--teal));
  }}
  .diagram-svg {{
    width: 100%;
    height: auto;
    max-height: 300px;
    display: block;
    overflow: visible;
  }}
  .diagram-cap {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    font-size: 12px;
    color: var(--slate);
    border-top: 1px solid var(--line);
    padding-top: 8px;
    margin-top: 6px;
  }}
  .diagram-legend {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 10.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--pfizer);
    white-space: nowrap;
  }}
  .diagram-legend i {{
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--pfizer), var(--cyan));
    display: inline-block;
  }}

  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 14px; margin-top: 4px; }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 18px 18px 16px;
    position: relative;
    overflow: hidden;
    backdrop-filter: blur(8px);
    box-shadow: var(--card-shadow);
  }}
  .kpi-card::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3.5px;
    background: var(--accent, linear-gradient(90deg, var(--pfizer), var(--cyan)));
  }}
  .kpi-lbl {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .kpi-num {{
    font-family: var(--font-display);
    font-size: 34px;
    font-weight: 800;
    color: var(--ink-deep);
    font-variant-numeric: tabular-nums;
    margin-top: 7px;
    letter-spacing: -0.02em;
  }}
  .kpi-det {{ font-size: 12px; color: var(--slate); margin-top: 5px; line-height: 1.4; }}

  .bars-list {{ display: flex; flex-direction: column; gap: 11px; margin-top: 4px; }}
  .bar-item {{
    display: grid;
    grid-template-columns: 185px 1fr 90px;
    align-items: center;
    gap: 14px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 9px 14px;
  }}
  .bar-lbl {{ font-size: 13px; font-weight: 600; color: var(--ink-deep); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .bar-track {{ height: 12px; border-radius: 999px; background: var(--surface-soft); border: 1px solid var(--line); overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; transform-origin: 0% 50%; }}
  .bar-val {{ text-align: right; font-family: var(--font-mono); font-size: 12.5px; font-weight: 700; color: var(--ink-deep); font-variant-numeric: tabular-nums; }}

  .bullet-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 12px; margin-top: 2px; }}
  .bullet-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 15px 16px;
    display: flex;
    flex-direction: column;
    gap: 5px;
    position: relative;
    overflow: hidden;
    backdrop-filter: blur(8px);
  }}
  .bullet-card::before {{
    content: "";
    position: absolute;
    inset: 0 auto 0 0;
    width: 3.5px;
    background: linear-gradient(180deg, var(--pfizer), var(--cyan), var(--teal));
  }}
  .bullet-card strong {{ font-size: 14px; color: var(--ink-deep); }}
  .bullet-card p {{ font-size: 12.5px; color: var(--slate); line-height: 1.46; }}

  .callout {{
    margin-top: 2px;
    padding: 10px 15px;
    border-radius: 12px;
    background: linear-gradient(135deg, var(--surface-soft), rgba(0, 168, 225, 0.08));
    border: 1px solid var(--line-strong);
    color: var(--pfizer);
    font-size: 12.5px;
    font-weight: 600;
  }}

  .deck-nav {{
    position: fixed;
    bottom: 14px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 30;
    display: flex;
    align-items: center;
    gap: 7px;
    background: var(--dock-bg);
    backdrop-filter: blur(12px);
    border: 1px solid var(--line-strong);
    border-radius: 999px;
    padding: 5px 10px;
    box-shadow: var(--shadow);
    flex-wrap: nowrap;
    white-space: nowrap;
    max-width: calc(100vw - 24px);
    overflow-x: auto;
    justify-content: center;
  }}
  .deck-nav button, .deck-nav select {{
    height: 28px;
    padding: 0 11px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    flex-shrink: 0;
  }}
  .deck-nav button:hover, .deck-nav select:hover {{ border-color: var(--pfizer); color: var(--pfizer); }}
  .deck-nav button.is-primary {{
    background: linear-gradient(135deg, var(--pfizer), var(--electric));
    border-color: var(--pfizer);
    color: #fff;
  }}
  .deck-dots {{ display: inline-flex; align-items: center; gap: 5px; padding: 0 5px; flex-shrink: 0; }}
  .deck-nav button.deck-dot {{
    width: 8px;
    height: 8px;
    min-width: 8px;
    border-radius: 999px;
    border: 0;
    padding: 0;
    background: var(--line-strong);
    cursor: pointer;
    transition: width 220ms ease, background 220ms ease;
  }}
  .deck-nav button.deck-dot.is-active {{
    width: 22px;
    background: linear-gradient(90deg, var(--pfizer), var(--cyan));
  }}
  .deck-counter {{ font-family: var(--font-mono); font-size: 11.5px; font-weight: 700; color: var(--muted); padding: 0 4px; }}

  @media (max-width: 820px) {{
    .cover-split {{ grid-template-columns: minmax(0, 1fr); }}
    .slide {{ padding: 28px 24px; }}
  }}
</style>
</head>
<body>
<div class="deck-stage" id="deckStage" role="region" aria-label="Interactive Executive Presentation">
  <div class="deck-aura a1"></div>
  <div class="deck-aura a2"></div>
  <div class="deck-progress"><div class="deck-progress-fill" id="progressFill"></div></div>
  <div class="deck-brand"><span class="brand-dot"></span> OPTIMUS · PFIZER DIGITAL</div>
  <div id="slidesHost"></div>
</div>

<nav class="deck-nav" aria-label="Presentation controls">
  <button type="button" id="prevBtn">Prev</button>
  <div class="deck-dots" id="dotsHost"></div>
  <span class="deck-counter" id="slideCounter">01 / 01</span>
  <button type="button" id="nextBtn" class="is-primary">Next</button>
  <button type="button" id="replayBtn">Replay</button>
  <select id="speedSel" aria-label="Animation speed">
    <option value="0.75">0.75x</option>
    <option value="1" selected>1x</option>
    <option value="1.5">1.5x</option>
  </select>
  <button type="button" id="themeBtn" aria-label="Toggle Light and Dark mode">Dark Mode</button>
</nav>

{gsap_tags}
<script>
const DECK = {payload_json};
const ACCENTS = [
  "linear-gradient(90deg, #0000c9, #0052ff)",
  "linear-gradient(90deg, #0052ff, #00a8e1)",
  "linear-gradient(90deg, #00a8e1, #0fbcb0)",
  "linear-gradient(90deg, #5b4bff, #0052ff)",
  "linear-gradient(90deg, #0fbcb0, #00a86b)",
  "linear-gradient(90deg, #d97706, #d63636)"
];
const TONE_MAP = {{
  pfizer:   {{ grad: ["#0000c9", "#0052ff"], ring: "#0052ff", badge: "var(--tone-pfizer)" }},
  electric: {{ grad: ["#0052ff", "#00a8e1"], ring: "#00a8e1", badge: "var(--tone-electric)" }},
  cyan:     {{ grad: ["#00a8e1", "#0fbcb0"], ring: "#00a8e1", badge: "var(--tone-cyan)" }},
  teal:     {{ grad: ["#0fbcb0", "#00a86b"], ring: "#0fbcb0", badge: "var(--tone-teal)" }},
  iris:     {{ grad: ["#5b4bff", "#0052ff"], ring: "#5b4bff", badge: "var(--tone-iris)" }},
  emerald:  {{ grad: ["#00a86b", "#0fbcb0"], ring: "#00a86b", badge: "var(--tone-emerald)" }},
  warn:     {{ grad: ["#d97706", "#f59e0b"], ring: "#d97706", badge: "var(--tone-warn)" }},
  coral:    {{ grad: ["#d63636", "#f97316"], ring: "#d63636", badge: "var(--tone-coral)" }}
}};
let current = 0;
let activeTl = null;
let activeLoops = [];
let speedScale = 1;

function esc(s) {{
  return String(s || "").replace(/[&<>"]/g, (ch) => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }}[ch]));
}}

function trunc(s, maxLen) {{
  const str = String(s || "").trim();
  return str.length > maxLen ? str.slice(0, maxLen - 1) + "…" : str;
}}

function wrapSvgLines(rawText, maxChars, maxLines) {{
  const words = String(rawText || "").trim().split(/\\s+/).filter(Boolean);
  if (!words.length) return [];
  const lines = [];
  let line = "";
  for (let wi = 0; wi < words.length; wi++) {{
    let w = words[wi];
    if (w.length > maxChars) {{
      w = w.slice(0, Math.max(3, maxChars - 1)) + "…";
    }}
    const cand = line ? line + " " + w : w;
    if (cand.length <= maxChars) {{
      line = cand;
    }} else {{
      if (line) lines.push(line);
      line = w;
      if (lines.length === maxLines - 1) {{
        const rest = [w, ...words.slice(wi + 1)].join(" ");
        lines.push(trunc(rest, maxChars));
        line = "";
        break;
      }}
    }}
  }}
  if (line && lines.length < maxLines) lines.push(line);
  return lines.slice(0, maxLines);
}}

function syncTheme() {{
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  document.getElementById("themeBtn").textContent = dark ? "Light Mode" : "Dark Mode";
}}
function toggleTheme() {{
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  syncTheme();
}}
document.getElementById("themeBtn").addEventListener("click", toggleTheme);
syncTheme();

function buildTopicCoverVisual(sl, allSlides, uid) {{
  const gid = `covG-${{uid}}`;
  const pid = `covP-${{uid}}`;
  const others = (allSlides || []).filter((s) => s !== sl);

  // Extract real grounded data from the presentation's own slides
  const deckMetrics = [];
  let deckBars = [];
  let deckNodes = [];
  let deckBullets = [];
  others.forEach((s) => {{
    if (s.metrics && s.metrics.length) s.metrics.forEach((m) => deckMetrics.push(m));
    if (!deckBars.length && s.bars && s.bars.length) deckBars = s.bars;
    if (!deckNodes.length && s.diagram && s.diagram.nodes && s.diagram.nodes.length) deckNodes = s.diagram.nodes;
    if (!deckNodes.length && s.steps && s.steps.length) {{
      deckNodes = s.steps.map((st, si) => ({{ id: `cs${{si}}`, badge: `0${{si + 1}}`, label: st.title, sub: st.detail }}));
    }}
    if (!deckBullets.length && s.bullets && s.bullets.length) deckBullets = s.bullets;
  }});

  let style = String(sl.cover_style || "auto").toLowerCase();
  if (!["kpi_pulse", "story_arc", "concept_hub"].includes(style)) {{
    if (deckMetrics.length > 0 || deckBars.length >= 2) style = "kpi_pulse";
    else if (deckNodes.length >= 2 || others.length >= 3) style = "story_arc";
    else style = "concept_hub";
  }}

  const commonDefs = `
    <linearGradient id="${{gid}}-a" gradientUnits="userSpaceOnUse" x1="14" y1="16" x2="426" y2="264">
      <stop offset="0%" stop-color="#0000c9" />
      <stop offset="55%" stop-color="#00a8e1" />
      <stop offset="100%" stop-color="#0fbcb0" />
    </linearGradient>
    <linearGradient id="${{gid}}-b" gradientUnits="userSpaceOnUse" x1="14" y1="140" x2="426" y2="140">
      <stop offset="0%" stop-color="#5b4bff" />
      <stop offset="100%" stop-color="#00a8e1" />
    </linearGradient>
    <linearGradient id="${{gid}}-area" gradientUnits="userSpaceOnUse" x1="0" y1="185" x2="0" y2="255">
      <stop offset="0%" stop-color="#00a8e1" stop-opacity="0.28" />
      <stop offset="100%" stop-color="#00a8e1" stop-opacity="0.02" />
    </linearGradient>
    <filter id="${{pid}}" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="2.4" result="b" />
      <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
    </filter>
    <marker id="${{gid}}-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#00a8e1" />
    </marker>
  `;

  // Archetype 1: Live KPI Pulse + Trend Sparkline (for SLA / metrics / financial / data decks)
  if (style === "kpi_pulse") {{
    const m0 = deckMetrics[0] || (deckBars[0] ? {{ label: deckBars[0].label, value: deckBars[0].value, prefix: "", suffix: deckBars[0].suffix || "", numeric: true }} : {{ label: trunc(sl.title, 18), value: allSlides.length, prefix: "", suffix: " slides", numeric: true }});
    const m1 = deckMetrics[1] || (deckBars[1] ? {{ label: deckBars[1].label, value: deckBars[1].value, prefix: "", suffix: deckBars[1].suffix || "" }} : {{ label: "Coverage", value: `${{allSlides.length}} slides`, prefix: "", suffix: "" }});
    const m2 = deckMetrics[2] || (deckBars[2] ? {{ label: deckBars[2].label, value: deckBars[2].value, prefix: "", suffix: deckBars[2].suffix || "" }} : {{ label: "Primary Focus", value: trunc(others[0]?.title || sl.eyebrow, 20), prefix: "", suffix: "" }});
    const fmtVal = (m) => `${{m.prefix || ""}}${{typeof m.value === "number" ? m.value.toLocaleString() : m.value}}${{m.suffix || ""}}`;

    const ptsSrc = deckBars.length >= 2
      ? deckBars.slice(0, 6).map((b) => ({{ lbl: trunc(b.label.split("·")[0].trim(), 10), val: Math.abs(Number(b.value) || 0) }}))
      : deckMetrics.filter((m) => m.numeric).slice(0, 4).map((m) => ({{ lbl: trunc(m.label, 10), val: Math.abs(Number(m.value) || 1) }}));
    const series = ptsSrc.length >= 2 ? ptsSrc : [{{ lbl: "Baseline", val: 45 }}, {{ lbl: "Mid", val: 72 }}, {{ lbl: "Target", val: 94 }}];
    const maxS = Math.max(...series.map((p) => p.val), 1);
    const minS = Math.min(...series.map((p) => p.val), 0);
    const spanS = Math.max(maxS - minS, 1);
    const sx0 = 48, sx1 = 392, syTop = 202, syBot = 242;
    const coords = series.map((pt, i) => ({{
      x: sx0 + (i * (sx1 - sx0)) / Math.max(1, series.length - 1),
      y: syBot - ((pt.val - minS) / spanS) * (syBot - syTop),
      lbl: pt.lbl
    }}));
    let lineD = `M ${{coords[0].x.toFixed(1)}} ${{coords[0].y.toFixed(1)}}`;
    for (let i = 1; i < coords.length; i++) {{
      const mx = ((coords[i - 1].x + coords[i].x) / 2).toFixed(1);
      lineD += ` C ${{mx}} ${{coords[i - 1].y.toFixed(1)}}, ${{mx}} ${{coords[i].y.toFixed(1)}}, ${{coords[i].x.toFixed(1)}} ${{coords[i].y.toFixed(1)}}`;
    }}
    const areaD = `${{lineD}} L ${{coords[coords.length - 1].x.toFixed(1)}} 248 L ${{coords[0].x.toFixed(1)}} 248 Z`;
    const dotsSvg = coords.map((c) => `
      <circle cx="${{c.x.toFixed(1)}}" cy="${{c.y.toFixed(1)}}" r="3.6" fill="var(--stage-bg)" stroke="#00a8e1" stroke-width="2" />
      <text x="${{c.x.toFixed(1)}}" y="261" text-anchor="middle" font-size="9" font-weight="600" fill="var(--muted)">${{esc(c.lbl)}}</text>
    `).join("");

    const m0Lines = wrapSvgLines(m0.label, 18, 2);
    const m0LblSvg = m0Lines.map((ln, li) => `<tspan x="88" dy="${{li === 0 ? 0 : 12}}">${{esc(ln)}}</tspan>`).join("");

    return `
      <div class="cover-visual s-item">
        <div class="cover-visual-caption"><span>${{esc(trunc(sl.eyebrow || DECK.title, 28))}}</span><span>Live Metrics</span></div>
        <svg class="diagram-svg" viewBox="0 0 440 278" role="img" aria-label="Topic KPI pulse and live trend">
          <defs>
            ${{commonDefs}}
            <clipPath id="${{gid}}-c0"><rect x="14" y="12" width="148" height="148" rx="16" /></clipPath>
            <clipPath id="${{gid}}-c1"><rect x="176" y="12" width="250" height="68" rx="14" /></clipPath>
            <clipPath id="${{gid}}-c2"><rect x="176" y="92" width="250" height="68" rx="14" /></clipPath>
            <clipPath id="${{gid}}-c3"><rect x="14" y="172" width="412" height="98" rx="14" /></clipPath>
          </defs>
          <!-- Primary Radial Gauge Card -->
          <g class="flow-node">
            <g clip-path="url(#${{gid}}-c0)">
              <rect x="14" y="12" width="148" height="148" rx="16" fill="var(--stage-bg)" />
              <rect x="14" y="12" width="148" height="4.5" fill="url(#${{gid}}-a)" />
              <circle cx="88" cy="76" r="40" fill="none" stroke="var(--line)" stroke-width="6.5" />
              <path class="flow-edge-path" id="${{gid}}-ring" d="M 88 36 A 40 40 0 1 1 54 96" fill="none" stroke="url(#${{gid}}-a)" stroke-width="6.5" stroke-linecap="round" />
              <circle class="flow-packet" data-path="${{gid}}-ring" data-delay="0.1" cx="88" cy="36" opacity="0" r="4" fill="#00a8e1" filter="url(#${{pid}})" />
              <text x="88" y="81" text-anchor="middle" font-size="15.5" font-weight="800" fill="var(--ink-deep)">${{esc(trunc(fmtVal(m0), 11))}}</text>
              <text x="88" y="135" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--tone-pfizer)">${{m0LblSvg}}</text>
            </g>
            <rect x="14" y="12" width="148" height="148" rx="16" fill="none" stroke="var(--line-strong)" stroke-width="1.4" />
          </g>
          <!-- Secondary KPI Tile 1 -->
          <g class="flow-node">
            <g clip-path="url(#${{gid}}-c1)">
              <rect x="176" y="12" width="250" height="68" rx="14" fill="var(--stage-bg)" />
              <rect x="176" y="12" width="250" height="4" fill="url(#${{gid}}-b)" />
              <text x="190" y="34" font-size="9.5" font-weight="800" letter-spacing="0.06em" fill="var(--tone-electric)">${{esc(trunc(String(m1.label || "").toUpperCase(), 28))}}</text>
              <text x="190" y="61" font-size="18" font-weight="800" fill="var(--ink-deep)">${{esc(trunc(fmtVal(m1), 22))}}</text>
            </g>
            <rect x="176" y="12" width="250" height="68" rx="14" fill="none" stroke="var(--line-strong)" stroke-width="1.4" />
          </g>
          <!-- Secondary KPI Tile 2 -->
          <g class="flow-node">
            <g clip-path="url(#${{gid}}-c2)">
              <rect x="176" y="92" width="250" height="68" rx="14" fill="var(--stage-bg)" />
              <rect x="176" y="92" width="250" height="4" fill="url(#${{gid}}-a)" />
              <text x="190" y="114" font-size="9.5" font-weight="800" letter-spacing="0.06em" fill="var(--tone-teal)">${{esc(trunc(String(m2.label || "").toUpperCase(), 28))}}</text>
              <text x="190" y="141" font-size="17" font-weight="800" fill="var(--ink-deep)">${{esc(trunc(fmtVal(m2), 22))}}</text>
            </g>
            <rect x="176" y="92" width="250" height="68" rx="14" fill="none" stroke="var(--line-strong)" stroke-width="1.4" />
          </g>
          <!-- Bottom Animated Trend Sparkline -->
          <g class="flow-node">
            <g clip-path="url(#${{gid}}-c3)">
              <rect x="14" y="172" width="412" height="98" rx="14" fill="var(--stage-bg)" />
              <text x="28" y="191" font-size="9.5" font-weight="800" letter-spacing="0.06em" fill="var(--tone-cyan)">TREND SNAPSHOT</text>
              <path d="${{areaD}}" fill="url(#${{gid}}-area)" />
              <path class="flow-edge-path" id="${{gid}}-spark" d="${{lineD}}" fill="none" stroke="url(#${{gid}}-a)" stroke-width="2.8" stroke-linecap="round" />
              <circle class="flow-packet" data-path="${{gid}}-spark" data-delay="0.25" cx="${{coords[0].x.toFixed(1)}}" cy="${{coords[0].y.toFixed(1)}}" opacity="0" r="4.5" fill="#0fbcb0" filter="url(#${{pid}})" />
              ${{dotsSvg}}
            </g>
            <rect x="14" y="172" width="412" height="98" rx="14" fill="none" stroke="var(--line-strong)" stroke-width="1.4" />
          </g>
        </svg>
      </div>
    `;
  }}

  // Archetype 2: Narrative Story Arc (extracted from the deck's real stages / slides)
  if (style === "story_arc") {{
    const rawStages = deckNodes.length >= 3
      ? deckNodes.slice(0, 4).map((n, i) => ({{ badge: n.badge || `0${{i + 1}}`, title: n.label, sub: n.sub }}))
      : others.slice(0, 4).map((s, i) => ({{ badge: `0${{i + 1}}`, title: s.title, sub: s.eyebrow }}));
    const stages = rawStages.length >= 3 ? rawStages : [
      {{ badge: "01", title: trunc(sl.title, 22), sub: "Context" }},
      {{ badge: "02", title: trunc(others[0]?.title || "Analysis", 22), sub: "Deep Dive" }},
      {{ badge: "03", title: trunc(others[1]?.title || "Action Plan", 22), sub: "Outcome" }}
    ];
    const tones = ["pfizer", "electric", "cyan", "teal"];

    if (stages.length >= 4) {{
      const boxes = [
        {{ x: 14, y: 22, w: 186, h: 86 }},
        {{ x: 240, y: 22, w: 186, h: 86 }},
        {{ x: 14, y: 170, w: 186, h: 86 }},
        {{ x: 240, y: 170, w: 186, h: 86 }},
      ];
      const paths = [
        {{ id: `${{gid}}-p1`, d: "M 202 65 L 234 65", sx: 202, sy: 65, col: "#00a8e1" }},
        {{ id: `${{gid}}-p2`, d: "M 333 110 C 333 142, 107 138, 107 164", sx: 333, sy: 110, col: "#5b4bff" }},
        {{ id: `${{gid}}-p3`, d: "M 202 213 L 234 213", sx: 202, sy: 213, col: "#0fbcb0" }},
      ];
      const pSvg = paths.map((p, pi) => `
        <path class="flow-edge-path" id="${{p.id}}" d="${{p.d}}" fill="none" stroke="url(#${{gid}}-a)" stroke-width="2.6" stroke-linecap="round" marker-end="url(#${{gid}}-arr)" />
        <circle class="flow-packet" data-path="${{p.id}}" data-delay="${{(pi * 0.3).toFixed(2)}}" cx="${{p.sx}}" cy="${{p.sy}}" opacity="0" r="4.2" fill="${{p.col}}" filter="url(#${{pid}})" />
      `).join("");
      const nSvg = stages.slice(0, 4).map((st, i) => {{
        const b = boxes[i];
        const t = TONE_MAP[tones[i % tones.length]];
        const cid = `${{gid}}-sc${{i}}`;
        const tLines = wrapSvgLines(st.title, 20, 2);
        const sLines = wrapSvgLines(st.sub, 25, 1);
        const tTspans = tLines.map((ln, li) => `<tspan x="${{b.x + 12}}" dy="${{li === 0 ? 0 : 14}}">${{esc(ln)}}</tspan>`).join("");
        return `
          <g class="flow-node">
            <defs><clipPath id="${{cid}}"><rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" /></clipPath></defs>
            <g clip-path="url(#${{cid}})">
              <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" fill="var(--stage-bg)" />
              <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="4.5" fill="url(#${{gid}}-a)" />
              <text x="${{b.x + 12}}" y="${{b.y + 20}}" font-size="9" font-weight="800" fill="${{t.badge}}">${{esc(trunc(st.badge.toUpperCase(), 14))}}</text>
              <text x="${{b.x + 12}}" y="${{b.y + 38}}" font-size="11.5" font-weight="700" fill="var(--ink-deep)">${{tTspans}}</text>
              ${{sLines.length ? `<text x="${{b.x + 12}}" y="${{b.y + (tLines.length > 1 ? 69 : 57)}}" font-size="9.5" fill="var(--slate)">${{esc(sLines[0])}}</text>` : ""}}
            </g>
            <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" fill="none" stroke="${{t.ring}}" stroke-width="1.5" />
          </g>
        `;
      }}).join("");
      return `
        <div class="cover-visual s-item">
          <div class="cover-visual-caption"><span>Story Flow</span><span>${{allSlides.length}} Slides</span></div>
          <svg class="diagram-svg" viewBox="0 0 440 278" role="img" aria-label="Animated presentation story flow">
            <defs>${{commonDefs}}</defs>
            ${{pSvg}}
            ${{nSvg}}
          </svg>
        </div>
      `;
    }}

    // 3-stage cascading diagonal journey
    const boxes3 = [
      {{ x: 16, y: 18, w: 224, h: 66 }},
      {{ x: 108, y: 106, w: 224, h: 66 }},
      {{ x: 200, y: 194, w: 224, h: 66 }},
    ];
    const paths3 = [
      {{ id: `${{gid}}-p1`, d: "M 242 51 C 282 51, 220 82, 220 100", sx: 242, sy: 51, col: "#00a8e1" }},
      {{ id: `${{gid}}-p2`, d: "M 334 139 C 374 139, 312 170, 312 188", sx: 334, sy: 139, col: "#0fbcb0" }},
    ];
    const p3Svg = paths3.map((p, pi) => `
      <path class="flow-edge-path" id="${{p.id}}" d="${{p.d}}" fill="none" stroke="url(#${{gid}}-a)" stroke-width="2.6" stroke-linecap="round" marker-end="url(#${{gid}}-arr)" />
      <circle class="flow-packet" data-path="${{p.id}}" data-delay="${{(pi * 0.35).toFixed(2)}}" cx="${{p.sx}}" cy="${{p.sy}}" opacity="0" r="4.2" fill="${{p.col}}" filter="url(#${{pid}})" />
    `).join("");
    const n3Svg = stages.slice(0, 3).map((st, i) => {{
      const b = boxes3[i];
      const t = TONE_MAP[tones[i % tones.length]];
      const cid = `${{gid}}-s3c${{i}}`;
      return `
        <g class="flow-node">
          <defs><clipPath id="${{cid}}"><rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" /></clipPath></defs>
          <g clip-path="url(#${{cid}})">
            <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" fill="var(--stage-bg)" />
            <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="4.5" fill="url(#${{gid}}-a)" />
            <text x="${{b.x + 12}}" y="${{b.y + 20}}" font-size="9" font-weight="800" fill="${{t.badge}}">${{esc(trunc(st.badge.toUpperCase(), 14))}}</text>
            <text x="${{b.x + 12}}" y="${{b.y + 39}}" font-size="12" font-weight="700" fill="var(--ink-deep)">${{esc(trunc(st.title, 26))}}</text>
            <text x="${{b.x + 12}}" y="${{b.y + 55}}" font-size="9.5" fill="var(--slate)">${{esc(trunc(st.sub, 32))}}</text>
          </g>
          <rect x="${{b.x}}" y="${{b.y}}" width="${{b.w}}" height="${{b.h}}" rx="13" fill="none" stroke="${{t.ring}}" stroke-width="1.5" />
        </g>
      `;
    }}).join("");
    return `
      <div class="cover-visual s-item">
        <div class="cover-visual-caption"><span>Story Flow</span><span>${{allSlides.length}} Slides</span></div>
        <svg class="diagram-svg" viewBox="0 0 440 278" role="img" aria-label="Animated presentation story flow">
          <defs>${{commonDefs}}</defs>
          ${{p3Svg}}
          ${{n3Svg}}
        </svg>
      </div>
    `;
  }}

  // Archetype 3: Topic-Specific Concept Hub (derived from actual deck title & pillars)
  const hubTitleLines = wrapSvgLines(DECK.title || sl.title, 15, 2);
  const hubTspans = hubTitleLines.map((ln, li) => `<tspan x="220" dy="${{li === 0 ? 0 : 15}}">${{esc(ln)}}</tspan>`).join("");
  const rawPillars = deckBullets.length >= 2
    ? deckBullets.slice(0, 4).map((b) => ({{ title: b.title, sub: b.detail }}))
    : (sl.meta && sl.meta.length >= 2)
      ? sl.meta.slice(0, 4).map((m) => ({{ title: m.value || m.label, sub: m.label }}))
      : others.slice(0, 4).map((s) => ({{ title: s.title, sub: s.eyebrow }}));
  const pillars = rawPillars.slice(0, 4);
  while (pillars.length < 4) {{
    pillars.push({{ title: `Pillar 0${{pillars.length + 1}}`, sub: trunc(sl.eyebrow, 16) }});
  }}
  const satPos = [
    {{ x: 14, y: 18, w: 146, h: 56, px: 160, py: 46, tx: 182, ty: 104, tone: "pfizer" }},
    {{ x: 280, y: 18, w: 146, h: 56, px: 280, py: 46, tx: 258, ty: 104, tone: "electric" }},
    {{ x: 14, y: 204, w: 146, h: 56, px: 160, py: 232, tx: 182, ty: 174, tone: "cyan" }},
    {{ x: 280, y: 204, w: 146, h: 56, px: 280, py: 232, tx: 258, ty: 174, tone: "teal" }},
  ];
  const hubEdges = satPos.map((sp, i) => {{
    const eid = `${{gid}}-he${{i}}`;
    const d = `M ${{sp.px}} ${{sp.py}} C ${{sp.tx}} ${{sp.py}}, ${{sp.px}} ${{sp.ty}}, ${{sp.tx}} ${{sp.ty}}`;
    return `
      <path class="flow-edge-path" id="${{eid}}" d="${{d}}" fill="none" stroke="url(#${{gid}}-a)" stroke-width="2.4" stroke-linecap="round" />
      <circle class="flow-packet" data-path="${{eid}}" data-delay="${{(i * 0.25).toFixed(2)}}" cx="${{sp.px}}" cy="${{sp.py}}" opacity="0" r="4" fill="#00a8e1" filter="url(#${{pid}})" />
    `;
  }}).join("");
  const satSvg = pillars.map((pl, i) => {{
    const sp = satPos[i];
    const t = TONE_MAP[sp.tone];
    const cid = `${{gid}}-hc${{i}}`;
    return `
      <g class="flow-node">
        <defs><clipPath id="${{cid}}"><rect x="${{sp.x}}" y="${{sp.y}}" width="${{sp.w}}" height="${{sp.h}}" rx="12" /></clipPath></defs>
        <g clip-path="url(#${{cid}})">
          <rect x="${{sp.x}}" y="${{sp.y}}" width="${{sp.w}}" height="${{sp.h}}" rx="12" fill="var(--stage-bg)" />
          <rect x="${{sp.x}}" y="${{sp.y}}" width="${{sp.w}}" height="4" fill="url(#${{gid}}-a)" />
          <text x="${{sp.x + 10}}" y="${{sp.y + 26}}" font-size="11" font-weight="700" fill="var(--ink-deep)">${{esc(trunc(pl.title, 18))}}</text>
          <text x="${{sp.x + 10}}" y="${{sp.y + 43}}" font-size="9" fill="var(--slate)">${{esc(trunc(pl.sub, 22))}}</text>
        </g>
        <rect x="${{sp.x}}" y="${{sp.y}}" width="${{sp.w}}" height="${{sp.h}}" rx="12" fill="none" stroke="${{t.ring}}" stroke-width="1.4" />
      </g>
    `;
  }}).join("");

  return `
    <div class="cover-visual s-item">
      <div class="cover-visual-caption"><span>Topic Map</span><span>${{allSlides.length}} Slides</span></div>
      <svg class="diagram-svg" viewBox="0 0 440 278" role="img" aria-label="Topic concept hub diagram">
        <defs>
          ${{commonDefs}}
          <clipPath id="${{gid}}-hubc"><rect x="148" y="106" width="144" height="66" rx="15" /></clipPath>
        </defs>
        ${{hubEdges}}
        <g class="flow-node">
          <g clip-path="url(#${{gid}}-hubc)">
            <rect x="148" y="106" width="144" height="66" rx="15" fill="url(#${{gid}}-a)" />
            <text x="220" y="${{hubTitleLines.length > 1 ? 136 : 144}}" text-anchor="middle" font-size="12" font-weight="800" fill="#ffffff">${{hubTspans}}</text>
          </g>
        </g>
        ${{satSvg}}
      </svg>
    </div>
  `;
}}

function renderDiagramSvg(diag, uid) {{
  const nodes = diag.nodes || [];
  const edges = diag.edges || [];
  const type = diag.type || "pipeline";
  const W = 960;
  const H = 310;
  const pos = {{}};

  if (type === "hub") {{
    const cx = W / 2;
    const cy = H / 2;
    pos[nodes[0].id] = {{ x: cx, y: cy, w: 196, h: 98, isHub: true }};
    const sats = nodes.slice(1);
    const angles = sats.length === 1 ? [0]
      : sats.length === 2 ? [-Math.PI, 0]
      : sats.length === 3 ? [-Math.PI * 0.82, -Math.PI * 0.18, Math.PI * 0.5]
      : sats.length === 4 ? [-Math.PI * 0.78, -Math.PI * 0.22, Math.PI * 0.78, Math.PI * 0.22]
      : [-Math.PI * 0.85, -Math.PI * 0.5, -Math.PI * 0.15, Math.PI * 0.72, Math.PI * 0.28];
    sats.forEach((n, i) => {{
      const a = angles[i % angles.length];
      pos[n.id] = {{
        x: cx + Math.cos(a) * 308,
        y: cy + Math.sin(a) * 100,
        w: 192,
        h: 88,
      }};
    }});
  }} else if (type === "cause_effect") {{
    const count = nodes.length;
    if (count >= 4) {{
      const leftCount = Math.max(2, Math.floor((count - 1) / 2));
      const midIdx = leftCount;
      const rightStart = midIdx + 1;
      const leftNodes = nodes.slice(0, midIdx);
      const midNode = nodes[midIdx];
      const rightNodes = nodes.slice(rightStart);
      leftNodes.forEach((n, i) => {{
        const gap = H / (leftNodes.length + 1);
        pos[n.id] = {{ x: 140, y: gap * (i + 1), w: 220, h: 88 }};
      }});
      pos[midNode.id] = {{ x: 480, y: H / 2, w: 204, h: 96, isHub: true }};
      rightNodes.forEach((n, i) => {{
        const gap = H / (rightNodes.length + 1);
        pos[n.id] = {{ x: 820, y: gap * (i + 1), w: 220, h: 88 }};
      }});
    }} else {{
      const stepX = W / (count + 1);
      nodes.forEach((n, i) => {{
        pos[n.id] = {{ x: stepX * (i + 1), y: H / 2, w: 220, h: 96, isHub: i === 1 }};
      }});
    }}
  }} else if (type === "layered") {{
    const tiers = nodes.length <= 3
      ? nodes.map((n) => [n])
      : [nodes.slice(0, Math.ceil(nodes.length / 3)), nodes.slice(Math.ceil(nodes.length / 3), Math.ceil((nodes.length * 2) / 3)), nodes.slice(Math.ceil((nodes.length * 2) / 3))].filter((t) => t.length);
    tiers.forEach((tier, ti) => {{
      const y = 52 + ti * ((H - 104) / Math.max(1, tiers.length - 1));
      const cardW = tier.length === 1 ? 440 : Math.min(256, Math.floor((W - 100) / tier.length));
      const span = (W - 120) / Math.max(1, tier.length);
      tier.forEach((n, ni) => {{
        const x = tier.length === 1 ? W / 2 : 60 + span * (ni + 0.5);
        pos[n.id] = {{ x, y, w: cardW, h: 78 }};
      }});
    }});
  }} else if (type === "loop") {{
    const cx = W / 2;
    const cy = H / 2;
    nodes.forEach((n, i) => {{
      const angle = -Math.PI / 2 + (i * 2 * Math.PI) / nodes.length;
      pos[n.id] = {{
        x: cx + Math.cos(angle) * 292,
        y: cy + Math.sin(angle) * 96,
        w: 204,
        h: 88,
      }};
    }});
  }} else {{
    // pipeline: spacious wrapped boxes with unmistakable gaps for connectors + packets
    const nCount = Math.max(1, nodes.length);
    const cardW = nCount <= 3 ? 228 : (nCount === 4 ? 172 : (nCount === 5 ? 152 : 134));
    const cardH = nCount <= 4 ? 122 : 112;
    const padX = nCount <= 3 ? 138 : (nCount === 4 ? 104 : (nCount === 5 ? 92 : 82));
    const usableW = W - padX * 2;
    nodes.forEach((n, i) => {{
      const x = nCount === 1 ? W / 2 : padX + (i * usableW) / (nCount - 1);
      const yWave = nCount >= 4 ? (i % 2 === 0 ? -18 : 18) : 0;
      pos[n.id] = {{ x, y: H / 2 + yWave, w: cardW, h: cardH }};
    }});
  }}

  const defs = `
    <defs>
      <linearGradient id="dg-${{uid}}-edge" gradientUnits="userSpaceOnUse" x1="20" y1="0" x2="940" y2="0">
        <stop offset="0%" stop-color="#0000c9" />
        <stop offset="50%" stop-color="#00a8e1" />
        <stop offset="100%" stop-color="#0fbcb0" />
      </linearGradient>
      <linearGradient id="dg-${{uid}}-edge2" gradientUnits="userSpaceOnUse" x1="20" y1="0" x2="940" y2="310">
        <stop offset="0%" stop-color="#5b4bff" />
        <stop offset="100%" stop-color="#00a8e1" />
      </linearGradient>
      <filter id="dg-${{uid}}-glow" x="-60%" y="-60%" width="220%" height="220%">
        <feGaussianBlur stdDeviation="2.6" result="blur" />
        <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
      </filter>
      <marker id="dg-${{uid}}-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#00a8e1" />
      </marker>
    </defs>
  `;

  const edgesSvg = edges.map((ed, ei) => {{
    const p1 = pos[ed.from];
    const p2 = pos[ed.to];
    if (!p1 || !p2) return "";
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    let x1 = p1.x;
    let y1 = p1.y;
    let x2 = p2.x;
    let y2 = p2.y;
    const horizontal = Math.abs(dx) >= Math.abs(dy) * 0.85;
    if (horizontal) {{
      x1 = p1.x + (dx >= 0 ? p1.w / 2 + 2 : -p1.w / 2 - 2);
      x2 = p2.x + (dx >= 0 ? -p2.w / 2 - 6 : p2.w / 2 + 6);
    }} else {{
      y1 = p1.y + (dy >= 0 ? p1.h / 2 + 2 : -p1.h / 2 - 2);
      y2 = p2.y + (dy >= 0 ? -p2.h / 2 - 6 : p2.h / 2 + 6);
    }}
    let d;
    if (type === "loop") {{
      const cx1 = (x1 + x2) / 2 + (y1 - y2) * 0.16;
      const cy1 = (y1 + y2) / 2 + (x2 - x1) * 0.16;
      d = `M ${{x1.toFixed(1)}} ${{y1.toFixed(1)}} Q ${{cx1.toFixed(1)}} ${{cy1.toFixed(1)}}, ${{x2.toFixed(1)}} ${{y2.toFixed(1)}}`;
    }} else if (horizontal) {{
      const mx = (x1 + x2) / 2;
      d = `M ${{x1.toFixed(1)}} ${{y1.toFixed(1)}} C ${{mx.toFixed(1)}} ${{y1.toFixed(1)}}, ${{mx.toFixed(1)}} ${{y2.toFixed(1)}}, ${{x2.toFixed(1)}} ${{y2.toFixed(1)}}`;
    }} else {{
      const my = (y1 + y2) / 2;
      d = `M ${{x1.toFixed(1)}} ${{y1.toFixed(1)}} C ${{x1.toFixed(1)}} ${{my.toFixed(1)}}, ${{x2.toFixed(1)}} ${{my.toFixed(1)}}, ${{x2.toFixed(1)}} ${{y2.toFixed(1)}}`;
    }}
    const eid = `dg-${{uid}}-e${{ei}}`;
    const gradRef = ei % 2 === 0 ? `dg-${{uid}}-edge` : `dg-${{uid}}-edge2`;
    const pktCol = ei % 2 === 0 ? "#00a8e1" : "#0fbcb0";
    const lx = (x1 + x2) / 2;
    const ly = horizontal ? ((y1 + y2) / 2 - 18) : (y1 + y2) / 2;
    const lblText = trunc(ed.label, 12);
    const pillW = Math.min(76, lblText.length * 6.0 + 14);
    const labelSvg = lblText
      ? `<g class="flow-edge-label">
           <rect x="${{(lx - pillW / 2).toFixed(1)}}" y="${{(ly - 9).toFixed(1)}}" width="${{pillW.toFixed(1)}}" height="18" rx="9" fill="var(--stage-bg)" stroke="var(--line-strong)" stroke-width="1" />
           <text x="${{lx.toFixed(1)}}" y="${{(ly + 3.5).toFixed(1)}}" text-anchor="middle" font-size="9.5" font-weight="700" fill="var(--tone-pfizer)">${{esc(lblText)}}</text>
         </g>`
      : "";
    return `
      <path d="${{d}}" fill="none" stroke="url(#${{gradRef}})" stroke-width="7" opacity="0.18" stroke-linecap="round" />
      <path class="flow-edge-path" id="${{eid}}" d="${{d}}" fill="none" stroke="url(#${{gradRef}})" stroke-width="3" stroke-linecap="round" marker-end="url(#dg-${{uid}}-arr)" />
      <circle class="flow-packet" data-path="${{eid}}" data-delay="${{(ei * 0.28).toFixed(2)}}" cx="${{x1.toFixed(1)}}" cy="${{y1.toFixed(1)}}" opacity="0" r="5" fill="${{pktCol}}" filter="url(#dg-${{uid}}-glow)" />
      ${{labelSvg}}
    `;
  }}).join("");

  const nodesSvg = nodes.map((n, ni) => {{
    const p = pos[n.id];
    const t = TONE_MAP[n.tone] || TONE_MAP.pfizer;
    const x = p.x - p.w / 2;
    const y = p.y - p.h / 2;
    const badgeText = n.badge || `0${{ni + 1}}`;
    const isHub = Boolean(p.isHub);
    const ngid = `dg-${{uid}}-n${{ni}}`;
    const clipId = `clip-${{uid}}-n${{ni}}`;
    const titleMaxChars = Math.max(12, Math.floor((p.w - 28) / 7.8));
    const subMaxChars = Math.max(15, Math.floor((p.w - 28) / 6.1));
    const titleLines = wrapSvgLines(n.label, titleMaxChars, p.h >= 100 ? 2 : 1);
    const maxSubLines = p.h >= 110 ? 3 : 2;
    const subLines = wrapSvgLines(n.sub, subMaxChars, titleLines.length > 1 ? Math.max(1, maxSubLines - 1) : maxSubLines);

    if (isHub) {{
      const hubTitleY = y + 43;
      const hubTitleSvg = titleLines.map((ln, li) => `<tspan x="${{p.x.toFixed(1)}}" dy="${{li === 0 ? 0 : 15}}">${{esc(ln)}}</tspan>`).join("");
      const hubSubY = hubTitleY + (titleLines.length > 1 ? 30 : 19);
      const hubSubSvg = subLines.map((ln, li) => `<tspan x="${{p.x.toFixed(1)}}" dy="${{li === 0 ? 0 : 13}}">${{esc(ln)}}</tspan>`).join("");
      return `
        <g class="flow-node">
          <defs>
            <linearGradient id="${{ngid}}" gradientUnits="userSpaceOnUse" x1="${{x.toFixed(1)}}" y1="${{y.toFixed(1)}}" x2="${{(x + p.w).toFixed(1)}}" y2="${{(y + p.h).toFixed(1)}}">
              <stop offset="0%" stop-color="${{t.grad[0]}}" />
              <stop offset="100%" stop-color="${{t.grad[1]}}" />
            </linearGradient>
            <clipPath id="${{clipId}}"><rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="${{p.h}}" rx="16" /></clipPath>
          </defs>
          <rect x="${{(x - 4).toFixed(1)}}" y="${{(y - 4).toFixed(1)}}" width="${{(p.w + 8).toFixed(1)}}" height="${{(p.h + 8).toFixed(1)}}" rx="19" fill="none" stroke="${{t.ring}}" stroke-width="1.5" opacity="0.28" />
          <g clip-path="url(#${{clipId}})">
            <rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="${{p.h}}" rx="16" fill="url(#${{ngid}})" />
            <text x="${{p.x.toFixed(1)}}" y="${{(y + 22).toFixed(1)}}" text-anchor="middle" font-size="9.5" font-weight="800" letter-spacing="0.08em" fill="rgba(255,255,255,0.86)">${{esc(badgeText.toUpperCase())}}</text>
            <text x="${{p.x.toFixed(1)}}" y="${{hubTitleY.toFixed(1)}}" text-anchor="middle" font-size="13.5" font-weight="800" fill="#ffffff">${{hubTitleSvg}}</text>
            ${{subLines.length ? `<text x="${{p.x.toFixed(1)}}" y="${{hubSubY.toFixed(1)}}" text-anchor="middle" font-size="10.5" fill="rgba(255,255,255,0.92)">${{hubSubSvg}}</text>` : ""}}
          </g>
        </g>
      `;
    }}

    const tx = x + 14;
    const titleY = y + (subLines.length ? 41 : 49);
    const titleSvg = titleLines.map((ln, li) => `<tspan x="${{tx.toFixed(1)}}" dy="${{li === 0 ? 0 : 15}}">${{esc(ln)}}</tspan>`).join("");
    const subY = titleY + (titleLines.length * 15) + 3;
    const subSvg = subLines.map((ln, li) => `<tspan x="${{tx.toFixed(1)}}" dy="${{li === 0 ? 0 : 13}}">${{esc(ln)}}</tspan>`).join("");

    return `
      <g class="flow-node">
        <defs>
          <linearGradient id="${{ngid}}" gradientUnits="userSpaceOnUse" x1="${{x.toFixed(1)}}" y1="${{y.toFixed(1)}}" x2="${{(x + p.w).toFixed(1)}}" y2="${{y.toFixed(1)}}">
            <stop offset="0%" stop-color="${{t.grad[0]}}" />
            <stop offset="100%" stop-color="${{t.grad[1]}}" />
          </linearGradient>
          <clipPath id="${{clipId}}"><rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="${{p.h}}" rx="14" /></clipPath>
        </defs>
        <g clip-path="url(#${{clipId}})">
          <rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="${{p.h}}" rx="14" fill="var(--stage-bg)" />
          <rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="5" fill="url(#${{ngid}})" />
          <text x="${{tx.toFixed(1)}}" y="${{(y + 22).toFixed(1)}}" font-size="9.5" font-weight="800" letter-spacing="0.06em" fill="${{t.badge}}">${{esc(badgeText.toUpperCase())}}</text>
          <text x="${{tx.toFixed(1)}}" y="${{titleY.toFixed(1)}}" font-size="12.5" font-weight="700" fill="var(--ink-deep)">${{titleSvg}}</text>
          ${{subLines.length ? `<text x="${{tx.toFixed(1)}}" y="${{subY.toFixed(1)}}" font-size="10.2" fill="var(--slate)">${{subSvg}}</text>` : ""}}
        </g>
        <rect x="${{x.toFixed(1)}}" y="${{y.toFixed(1)}}" width="${{p.w}}" height="${{p.h}}" rx="14" fill="none" stroke="${{t.ring}}" stroke-width="1.6" />
      </g>
    `;
  }}).join("");

  return `
    <div class="diagram-panel s-item">
      <svg class="diagram-svg" viewBox="0 0 ${{W}} ${{H}}" role="img" aria-label="Animated conceptual dataflow diagram">
        ${{defs}}
        ${{edgesSvg}}
        ${{nodesSvg}}
      </svg>
      ${{diag.caption ? `<div class="diagram-cap"><span>${{esc(diag.caption)}}</span><span class="diagram-legend"><i></i> Live Flow · ${{esc(type.replace("_", " "))}}</span></div>` : ""}}
    </div>
  `;
}}

// Render all slides statically first (GSAP progressive enhancement standard)
const host = document.getElementById("slidesHost");
const dotsHost = document.getElementById("dotsHost");
DECK.slides.forEach((sl, idx) => {{
  const sec = document.createElement("section");
  const isCover = sl.layout === "cover";
  sec.className = "slide" + (isCover ? " is-cover" : "");
  let bodyHtml = "";

  if (sl.metrics && sl.metrics.length) {{
    bodyHtml += '<div class="kpi-grid">' + sl.metrics.map((m, mi) => {{
      const acc = ACCENTS[mi % ACCENTS.length];
      const numAttr = m.numeric ? ` data-value="${{esc(m.value)}}" data-prefix="${{esc(m.prefix)}}" data-suffix="${{esc(m.suffix)}}"` : "";
      const initText = m.numeric ? "0" : esc(m.value);
      return `<div class="kpi-card s-item" style="--accent:${{acc}}"><div class="kpi-lbl">${{esc(m.label)}}</div><div class="kpi-num${{m.numeric ? " stat-num" : ""}}"${{numAttr}}>${{initText}}</div>${{m.detail ? `<div class="kpi-det">${{esc(m.detail)}}</div>` : ""}}</div>`;
    }}).join("") + "</div>";
  }}
  if (sl.bars && sl.bars.length) {{
    const maxV = Math.max(...sl.bars.map((b) => Math.abs(b.value)), 1);
    bodyHtml += '<div class="bars-list">' + sl.bars.map((b, bi) => {{
      const pct = Math.max(4, Math.round((Math.abs(b.value) / maxV) * 100));
      const col = ACCENTS[bi % ACCENTS.length];
      return `<div class="bar-item s-item"><div class="bar-lbl">${{esc(b.label)}}</div><div class="bar-track"><div class="bar-fill" style="width:${{pct}}%;background:${{col}}"></div></div><div class="bar-val">${{Number(b.value).toLocaleString()}}${{esc(b.suffix)}}</div></div>`;
    }}).join("") + "</div>";
  }}
  if (sl.diagram && !isCover) {{
    bodyHtml += renderDiagramSvg(sl.diagram, `s${{idx}}`);
  }}
  if (sl.bullets && sl.bullets.length) {{
    bodyHtml += '<div class="bullet-grid">' + sl.bullets.map((b) =>
      `<div class="bullet-card s-item"><strong>${{esc(b.title)}}</strong>${{b.detail ? `<p>${{esc(b.detail)}}</p>` : ""}}</div>`
    ).join("") + "</div>";
  }}
  if (sl.callout && !isCover) {{
    bodyHtml += `<div class="callout s-item">${{esc(sl.callout)}}</div>`;
  }}

  if (isCover) {{
    const metaHtml = (sl.meta && sl.meta.length)
      ? '<div class="meta-grid">' + sl.meta.map((m) =>
          `<div class="meta-pill s-item"><small>${{esc(m.label)}}</small><strong>${{esc(m.value)}}</strong></div>`
        ).join("") + "</div>"
      : "";
    const coverVisual = sl.diagram
      ? renderDiagramSvg(sl.diagram, `cov${{idx}}`)
      : buildTopicCoverVisual(sl, DECK.slides, `cov${{idx}}`);
    sec.innerHTML = `
      <div class="cover-split">
        <div class="cover-copy">
          <div class="s-eyebrow">${{esc(sl.eyebrow)}}</div>
          <h1 class="s-title">${{esc(sl.title)}}</h1>
          ${{sl.subtitle ? `<p class="s-sub">${{esc(sl.subtitle)}}</p>` : ""}}
          ${{metaHtml}}
          ${{sl.callout ? `<div class="callout s-item">${{esc(sl.callout)}}</div>` : ""}}
        </div>
        ${{coverVisual}}
      </div>
      ${{bodyHtml}}
    `;
  }} else {{
    sec.innerHTML = `
      <div class="s-eyebrow">${{esc(sl.eyebrow)}}</div>
      <h1 class="s-title">${{esc(sl.title)}}</h1>
      ${{sl.subtitle ? `<p class="s-sub">${{esc(sl.subtitle)}}</p>` : ""}}
      ${{bodyHtml}}
    `;
  }}
  host.appendChild(sec);

  const dot = document.createElement("button");
  dot.type = "button";
  dot.className = "deck-dot";
  dot.setAttribute("aria-label", `Go to slide ${{idx + 1}}`);
  dot.addEventListener("click", () => go(idx, idx >= current ? 1 : -1));
  dotsHost.appendChild(dot);
}});

const slideEls = Array.from(host.querySelectorAll(".slide"));
const dotEls = Array.from(dotsHost.querySelectorAll(".deck-dot"));
const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function killActiveAnimations() {{
  if (activeTl) {{ activeTl.kill(); activeTl = null; }}
  activeLoops.forEach((tw) => {{ try {{ tw.kill(); }} catch (_e) {{}} }});
  activeLoops = [];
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
    duration: 1.05,
    ease: "power2.out",
    onUpdate: () => {{
      el.textContent = prefix + obj.v.toFixed(dec).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g, ",") + suffix;
    }}
  }});
}}

function animateSvgFlows(container, tl) {{
  const edges = container.querySelectorAll(".flow-edge-path");
  const nodes = container.querySelectorAll(".flow-node");
  const edgeLabels = container.querySelectorAll(".flow-edge-label");
  const packets = container.querySelectorAll(".flow-packet");
  const rings = container.querySelectorAll(".hero-ring");

  if (nodes.length) {{
    tl.fromTo(nodes, {{ autoAlpha: 0, scale: 0.94, transformOrigin: "50% 50%" }}, {{ autoAlpha: 1, scale: 1, duration: 0.3, stagger: 0.04, ease: "back.out(1.2)" }}, 0.16);
  }}
  if (edges.length) {{
    edges.forEach((pathEl) => {{
      const len = typeof pathEl.getTotalLength === "function" ? pathEl.getTotalLength() : 160;
      window.gsap.set(pathEl, {{ strokeDasharray: len, strokeDashoffset: len }});
    }});
    tl.to(edges, {{ strokeDashoffset: 0, duration: 0.36, stagger: 0.04, ease: "power2.inOut" }}, 0.2);
  }}
  if (edgeLabels.length) {{
    tl.fromTo(edgeLabels, {{ autoAlpha: 0, scale: 0.9 }}, {{ autoAlpha: 1, scale: 1, duration: 0.24, stagger: 0.04 }}, 0.38);
  }}
  if (packets.length) {{
    if (reducedMotion) {{
      packets.forEach((pkt) => {{
        const pid = pkt.getAttribute("data-path");
        const p = pid ? document.getElementById(pid) : null;
        if (p && typeof p.getTotalLength === "function") {{
          const pt = p.getPointAtLength(p.getTotalLength() * 0.5);
          pkt.setAttribute("cx", pt.x.toFixed(1));
          pkt.setAttribute("cy", pt.y.toFixed(1));
          pkt.setAttribute("opacity", "1");
        }}
      }});
    }} else {{
      packets.forEach((pkt) => {{
        const pid = pkt.getAttribute("data-path");
        const p = pid ? document.getElementById(pid) : null;
        if (!p || typeof p.getTotalLength !== "function") return;
        const len = p.getTotalLength();
        const delay = parseFloat(pkt.getAttribute("data-delay") || "0") || 0;
        const runner = {{ t: 0 }};
        const pt0 = p.getPointAtLength(0);
        pkt.setAttribute("cx", pt0.x.toFixed(1));
        pkt.setAttribute("cy", pt0.y.toFixed(1));
        window.gsap.set(pkt, {{ opacity: 0 }});
        const fadeTw = window.gsap.to(pkt, {{ opacity: 1, duration: 0.28, delay: 0.35 + delay }});
        activeLoops.push(fadeTw);
        const loopTw = window.gsap.to(runner, {{
          t: 1,
          duration: 1.85,
          delay: 0.35 + delay,
          repeat: -1,
          ease: "power1.inOut",
          onUpdate: () => {{
            const pt = p.getPointAtLength(runner.t * len);
            pkt.setAttribute("cx", pt.x.toFixed(1));
            pkt.setAttribute("cy", pt.y.toFixed(1));
          }}
        }});
        loopTw.timeScale(speedScale);
        activeLoops.push(loopTw);
      }});
    }}
  }}
  if (rings.length && !reducedMotion) {{
    rings.forEach((ring, ri) => {{
      const tw = window.gsap.to(ring, {{
        rotation: ri % 2 === 0 ? 360 : -360,
        transformOrigin: "210px 135px",
        duration: 28 + ri * 10,
        repeat: -1,
        ease: "none"
      }});
      activeLoops.push(tw);
    }});
  }}
}}

function go(idx, dir = 1) {{
  if (!slideEls.length) return;
  const target = Math.max(0, Math.min(slideEls.length - 1, idx));
  const prev = slideEls[current];
  const next = slideEls[target];
  killActiveAnimations();
  slideEls.forEach((el) => {{
    if (el !== prev && el !== next) {{
      el.classList.remove("is-active", "is-exiting");
    }}
  }});
  if (prev && prev !== next) {{
    prev.classList.remove("is-active");
    prev.classList.add("is-exiting");
    window.gsap.to(prev, {{
      autoAlpha: 0,
      x: dir > 0 ? -36 : 36,
      scale: 0.985,
      duration: 0.32,
      ease: "power2.inOut",
      onComplete: () => {{
        prev.classList.remove("is-exiting");
        window.gsap.set(prev, {{ x: 0, scale: 1 }});
      }}
    }});
  }}
  next.classList.remove("is-exiting");
  next.classList.add("is-active");
  current = target;
  document.getElementById("slideCounter").textContent = `${{String(current + 1).padStart(2, "0")}} / ${{String(slideEls.length).padStart(2, "0")}}`;
  dotEls.forEach((d, di) => d.classList.toggle("is-active", di === current));
  window.gsap.to("#progressFill", {{ scaleX: (current + 1) / slideEls.length, duration: 0.38, ease: "power2.out" }});

  const tl = window.gsap.timeline({{ defaults: {{ ease: "power3.out", duration: 0.34 }} }});
  tl.set(next, {{ autoAlpha: 0, x: dir > 0 ? 28 : -28, scale: 0.99 }})
    .to(next, {{ autoAlpha: 1, x: 0, scale: 1, duration: 0.24 }}, 0)
    .fromTo(next.querySelectorAll(".s-eyebrow, .s-title, .s-sub"), {{ autoAlpha: 0, y: 12 }}, {{ autoAlpha: 1, y: 0, stagger: 0.03 }}, 0.08)
    .fromTo(next.querySelectorAll(".s-item"), {{ autoAlpha: 0, y: 12, scale: 0.985 }}, {{ autoAlpha: 1, y: 0, scale: 1, stagger: 0.04 }}, 0.12);

  const bars = next.querySelectorAll(".bar-fill");
  if (bars.length) {{
    tl.fromTo(bars, {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.54, stagger: 0.05, ease: "power3.out" }}, 0.18);
  }}
  animateSvgFlows(next, tl);
  next.querySelectorAll(".stat-num").forEach((el) => tl.add(countUp(el), 0.2));

  tl.timeScale(speedScale);
  if (reducedMotion) tl.progress(1);
  activeTl = tl;
}}

document.getElementById("prevBtn").addEventListener("click", () => go(current - 1, -1));
document.getElementById("nextBtn").addEventListener("click", () => go(current + 1, 1));
document.getElementById("replayBtn").addEventListener("click", () => go(current, 1));
document.getElementById("speedSel").addEventListener("change", (e) => {{
  speedScale = parseFloat(e.target.value) || 1;
  if (activeTl) activeTl.timeScale(speedScale);
  activeLoops.forEach((tw) => tw.timeScale(speedScale));
}});
window.addEventListener("keydown", (e) => {{
  if (e.key === "Escape") {{
    if (window.parent && window.parent !== window) {{
      window.parent.postMessage({{ type: "optimus-exit-fullscreen" }}, "*");
    }}
    return;
  }}
  if (["ArrowRight", " ", "PageDown"].includes(e.key)) {{ e.preventDefault(); go(current + 1, 1); }}
  else if (["ArrowLeft", "PageUp"].includes(e.key)) {{ e.preventDefault(); go(current - 1, -1); }}
  else if (e.key === "Home") go(0, -1);
  else if (e.key === "End") go(slideEls.length - 1, 1);
  else if (e.key.toLowerCase() === "r") go(current, 1);
  else if (e.key.toLowerCase() === "d") toggleTheme();
}});
go(0, 1);
</script>
</body>
</html>
"""
    return doc, {
        "title": deck_title,
        "slide_count": len(norm_slides),
        "theme": clean_theme,
        "source_file": source_path.name if source_path else "",
    }
