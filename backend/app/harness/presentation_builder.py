"""Optimus GSAP 3 Animated Executive Presentation Builder (Pfizer Digital Light & Dark Mode).

Produces a 100% self-contained single-file 16:9 interactive presentation deck powered by
offline vendored GreenSock GSAP 3.12.7. Supports:
- Direct structured slide definitions (`slides=[...]`)
- Automatic multi-slide deck synthesis from uploaded PDF, CSV, Excel (.xlsx), or JSON files
- Native Optimus Pfizer Digital Light Mode & Dark Mode with instant runtime toggle (`D` or button)
- Keyboard navigation (`ArrowRight`, `Space`, `PageDown`, `ArrowLeft`, `PageUp`, `R` replay)
- Animated count-up KPIs, GSAP `scaleX` horizontal bars, workflow step pulses, and slide dots
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from .dashboard_builder import _classify_columns, _load_tabular_rows, _try_float
from .gsap_vendor import gsap_inline_tag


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

    # Slide 1: Cover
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

    # Slide 5: Recommended Next Steps
    slides.append({
        "eyebrow": "ACTION PLAN",
        "title": "Recommended Next Steps",
        "subtitle": "Immediate operational priorities based on the verified dataset.",
        "layout": "workflow",
        "steps": [
            {"title": "Validate Outliers", "detail": "Review the highest-variance records flagged in the breakdown."},
            {"title": "Align Owners", "detail": "Confirm SLA targets and team accountability per segment."},
            {"title": "Automate Tracking", "detail": "Refresh this briefing inside Optimus on each reporting cycle."},
        ],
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
                "subtitle": subtitle or "Interactive animated presentation powered by Optimus Motion Studio.",
                "layout": "cover",
                "meta": [],
            },
            {
                "eyebrow": "KEY HIGHLIGHTS",
                "title": "Core Objectives & Priorities",
                "subtitle": "Structured executive summary.",
                "layout": "workflow",
                "steps": [
                    {"title": "Assess", "detail": "Establish baseline metrics and operational scope."},
                    {"title": "Execute", "detail": "Deliver prioritized milestones with clear ownership."},
                    {"title": "Verify", "detail": "Track measurable outcomes and continuous improvement."},
                ],
                "callout": "Use arrow keys or bottom controls to step through slides.",
            },
        ]

    out: list[dict[str, Any]] = []
    for idx, sl in enumerate(raw_slides[:12]):
        if not isinstance(sl, dict):
            continue
        layout = str(sl.get("layout") or "").strip().lower()
        if layout not in ("cover", "metrics", "chart", "bullets", "workflow", "comparison", "takeaway"):
            if idx == 0 and not sl.get("metrics") and not sl.get("bars") and not sl.get("steps") and not sl.get("bullets"):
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

        out.append({
            "eyebrow": str(sl.get("eyebrow") or f"SLIDE {idx + 1:02d}").strip(),
            "title": str(sl.get("title") or title or f"Slide {idx + 1}").strip(),
            "subtitle": str(sl.get("subtitle") or "").strip(),
            "layout": layout,
            "metrics": norm_metrics,
            "bars": norm_bars,
            "bullets": norm_bullets,
            "steps": norm_steps,
            "meta": norm_meta,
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
        deck_sub = subtitle.strip() or "Interactive animated briefing"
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
    --bg: #eef2f9;
    --stage-bg: #ffffff;
    --surface: #f7f8fa;
    --surface-soft: #eef2ff;
    --line: #e0e2e8;
    --line-strong: #c7cad5;
    --ink-deep: #050038;
    --ink: #141933;
    --slate: #4c5570;
    --muted: #66708a;
    --pfizer: {acc};
    --pfizer-bright: #0068d1;
    --pfizer-tint: #eef2ff;
    --teal: #0fbcb0;
    --success: #00a86b;
    --warn: #d97706;
    --coral: #d63636;
    --shadow: 0 24px 60px -18px rgba(5, 0, 56, 0.22);
    --dock-bg: rgba(255, 255, 255, 0.94);
    --font-display: "Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-body: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
  }}
  [data-theme="dark"] {{
    --bg: #050814;
    --stage-bg: #0e162c;
    --surface: #15203d;
    --surface-soft: rgba(79, 109, 255, 0.16);
    --line: rgba(148, 163, 184, 0.2);
    --line-strong: rgba(148, 163, 184, 0.34);
    --ink-deep: #f8fafc;
    --ink: #e2e8f0;
    --slate: #a8b5d1;
    --muted: #8292b5;
    --pfizer: {dark_acc};
    --pfizer-bright: #38bdf8;
    --pfizer-tint: rgba(79, 109, 255, 0.18);
    --teal: #2dd4bf;
    --success: #34d399;
    --warn: #fbbf24;
    --coral: #fb7185;
    --shadow: 0 28px 68px -14px rgba(0, 0, 0, 0.72);
    --dock-bg: rgba(14, 22, 44, 0.94);
  }}
  * {{ box-sizing: border-box; margin: 0; }}
  body {{
    min-height: 100vh;
    background:
      radial-gradient(900px 520px at 88% 4%, var(--pfizer-tint), transparent 56%),
      radial-gradient(640px 400px at 10% 90%, rgba(15, 188, 176, 0.12), transparent 52%),
      var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 18px 18px 78px;
    -webkit-font-smoothing: antialiased;
    transition: background-color 220ms ease, color 220ms ease;
  }}
  .deck-stage {{
    width: min(1080px, 100%);
    min-height: 540px;
    aspect-ratio: 16 / 9;
    background: var(--stage-bg);
    border: 1px solid var(--line);
    border-radius: 22px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
  }}
  .deck-progress {{ position: absolute; inset: 0 0 auto 0; height: 4px; background: var(--line); z-index: 20; }}
  .deck-progress-fill {{
    height: 100%;
    width: 100%;
    background: linear-gradient(90deg, var(--pfizer), var(--pfizer-bright), var(--teal));
    transform-origin: 0% 50%;
    transform: scaleX(0.2);
  }}
  .deck-brand {{
    position: absolute;
    top: 18px;
    right: 24px;
    z-index: 15;
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--muted);
  }}
  .brand-dot {{ width: 8px; height: 8px; border-radius: 50%; background: linear-gradient(135deg, var(--pfizer), var(--teal)); }}
  .slide {{
    position: absolute;
    inset: 0;
    padding: 44px 52px 40px;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 18px;
    visibility: hidden;
    overflow-y: auto;
  }}
  .slide.is-cover {{
    background:
      radial-gradient(520px 380px at 94% 12%, var(--pfizer-tint), transparent 65%),
      radial-gradient(420px 320px at 8% 92%, rgba(15, 188, 176, 0.1), transparent 62%);
  }}
  .s-eyebrow {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 11.5px;
    font-weight: 700;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: var(--pfizer);
  }}
  .s-title {{
    font-family: var(--font-display);
    font-size: clamp(26px, 3.4vw, 42px);
    font-weight: 800;
    color: var(--ink-deep);
    letter-spacing: -0.025em;
    line-height: 1.12;
  }}
  .slide.is-cover .s-title {{ font-size: clamp(32px, 4.2vw, 50px); }}
  .s-sub {{ font-size: 15.5px; color: var(--slate); max-width: 760px; line-height: 1.5; }}

  .meta-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-top: 10px; }}
  .meta-pill {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-left: 3px solid var(--pfizer);
    border-radius: 12px;
    padding: 11px 14px;
  }}
  .meta-pill small {{ display: block; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .meta-pill strong {{ display: block; font-size: 14px; font-weight: 700; color: var(--ink-deep); margin-top: 3px; }}

  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-top: 6px; }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 20px;
    position: relative;
    overflow: hidden;
  }}
  .kpi-card::before {{
    content: "";
    position: absolute;
    inset: 0 0 auto 0;
    height: 3.5px;
    background: var(--accent, var(--pfizer));
  }}
  .kpi-lbl {{ font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
  .kpi-num {{
    font-family: var(--font-display);
    font-size: 36px;
    font-weight: 800;
    color: var(--ink-deep);
    font-variant-numeric: tabular-nums;
    margin-top: 8px;
    letter-spacing: -0.02em;
  }}
  .kpi-det {{ font-size: 12.5px; color: var(--slate); margin-top: 6px; line-height: 1.4; }}

  .bars-list {{ display: flex; flex-direction: column; gap: 12px; margin-top: 6px; }}
  .bar-item {{ display: grid; grid-template-columns: 180px 1fr 90px; align-items: center; gap: 14px; }}
  .bar-lbl {{ font-size: 13.5px; font-weight: 600; color: var(--ink-deep); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .bar-track {{ height: 14px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line); overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; transform-origin: 0% 50%; }}
  .bar-val {{ text-align: right; font-family: var(--font-mono); font-size: 13px; font-weight: 700; color: var(--ink-deep); font-variant-numeric: tabular-nums; }}

  .bullet-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; margin-top: 4px; }}
  .bullet-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .bullet-card strong {{ font-size: 14.5px; color: var(--ink-deep); }}
  .bullet-card p {{ font-size: 13px; color: var(--slate); line-height: 1.48; }}

  .flow-row {{ display: flex; align-items: center; gap: 0; flex-wrap: wrap; margin-top: 6px; }}
  .flow-card {{
    flex: 1 1 180px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 18px 16px;
    text-align: center;
  }}
  .flow-num {{
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--pfizer), var(--teal));
    color: #fff;
    font-weight: 800;
    font-size: 13.5px;
    display: grid;
    place-items: center;
    margin: 0 auto 10px;
  }}
  .flow-card strong {{ display: block; font-size: 14px; color: var(--ink-deep); }}
  .flow-card p {{ font-size: 12.5px; color: var(--slate); margin-top: 5px; line-height: 1.4; }}
  .flow-conn {{ flex: 0 0 28px; height: 2.5px; background: linear-gradient(90deg, var(--pfizer), var(--teal)); }}

  .callout {{
    margin-top: 8px;
    padding: 11px 15px;
    border-radius: 12px;
    background: var(--surface-soft);
    border: 1px solid var(--line);
    color: var(--pfizer);
    font-size: 13px;
    font-weight: 600;
  }}

  .deck-nav {{
    position: fixed;
    bottom: 16px;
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
  .deck-nav button.is-primary {{ background: var(--pfizer); border-color: var(--pfizer); color: #fff; }}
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
    transition: width 180ms ease, background 180ms ease;
  }}
  .deck-nav button.deck-dot.is-active {{ width: 22px; background: var(--pfizer); }}
  .deck-counter {{ font-family: var(--font-mono); font-size: 11.5px; font-weight: 700; color: var(--muted); padding: 0 4px; }}
</style>
</head>
<body>
<div class="deck-stage" id="deckStage" role="region" aria-label="Interactive Executive Presentation">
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
const ACCENTS = ["var(--pfizer)", "var(--teal)", "var(--success)", "var(--warn)", "var(--pfizer-bright)", "var(--coral)"];
let current = 0;
let activeTl = null;
let speedScale = 1;

function esc(s) {{
  return String(s || "").replace(/[&<>"]/g, (ch) => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }}[ch]));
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

// Render all slides statically first (GSAP progressive enhancement standard)
const host = document.getElementById("slidesHost");
const dotsHost = document.getElementById("dotsHost");
DECK.slides.forEach((sl, idx) => {{
  const sec = document.createElement("section");
  sec.className = "slide" + (sl.layout === "cover" ? " is-cover" : "");
  let bodyHtml = "";

  if (sl.layout === "cover" && sl.meta && sl.meta.length) {{
    bodyHtml += '<div class="meta-grid">' + sl.meta.map((m) =>
      `<div class="meta-pill s-item"><small>${{esc(m.label)}}</small><strong>${{esc(m.value)}}</strong></div>`
    ).join("") + "</div>";
  }}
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
  if (sl.bullets && sl.bullets.length) {{
    bodyHtml += '<div class="bullet-grid">' + sl.bullets.map((b) =>
      `<div class="bullet-card s-item"><strong>${{esc(b.title)}}</strong>${{b.detail ? `<p>${{esc(b.detail)}}</p>` : ""}}</div>`
    ).join("") + "</div>";
  }}
  if (sl.steps && sl.steps.length) {{
    bodyHtml += '<div class="flow-row">' + sl.steps.map((st, si) =>
      `<div class="flow-card s-item"><div class="flow-num">${{si + 1}}</div><strong>${{esc(st.title)}}</strong>${{st.detail ? `<p>${{esc(st.detail)}}</p>` : ""}}</div>` +
      (si < sl.steps.length - 1 ? '<div class="flow-conn"></div>' : "")
    ).join("") + "</div>";
  }}
  if (sl.callout) {{
    bodyHtml += `<div class="callout s-item">${{esc(sl.callout)}}</div>`;
  }}

  sec.innerHTML = `
    <div class="s-eyebrow">${{esc(sl.eyebrow)}}</div>
    <h1 class="s-title">${{esc(sl.title)}}</h1>
    ${{sl.subtitle ? `<p class="s-sub">${{esc(sl.subtitle)}}</p>` : ""}}
    ${{bodyHtml}}
  `;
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

function go(idx, dir = 1) {{
  if (!slideEls.length) return;
  const target = Math.max(0, Math.min(slideEls.length - 1, idx));
  const prev = slideEls[current];
  const next = slideEls[target];
  if (activeTl) activeTl.kill();
  if (prev && prev !== next) {{
    window.gsap.to(prev, {{ autoAlpha: 0, x: dir > 0 ? -44 : 44, duration: 0.3, ease: "power2.in", onComplete: () => window.gsap.set(prev, {{ x: 0 }}) }});
  }}
  current = target;
  document.getElementById("slideCounter").textContent = `${{String(current + 1).padStart(2, "0")}} / ${{String(slideEls.length).padStart(2, "0")}}`;
  dotEls.forEach((d, di) => d.classList.toggle("is-active", di === current));
  window.gsap.to("#progressFill", {{ scaleX: (current + 1) / slideEls.length, duration: 0.36, ease: "power2.out" }});

  const tl = window.gsap.timeline({{ defaults: {{ ease: "power3.out", duration: 0.54 }} }});
  tl.set(next, {{ autoAlpha: 0, x: dir > 0 ? 34 : -34 }})
    .to(next, {{ autoAlpha: 1, x: 0, duration: 0.36 }})
    .fromTo(next.querySelectorAll(".s-eyebrow, .s-title, .s-sub"), {{ autoAlpha: 0, y: 18 }}, {{ autoAlpha: 1, y: 0, stagger: 0.07 }}, "-=0.2")
    .fromTo(next.querySelectorAll(".s-item"), {{ autoAlpha: 0, y: 20, scale: 0.97 }}, {{ autoAlpha: 1, y: 0, scale: 1, stagger: 0.08 }}, "-=0.22");

  const bars = next.querySelectorAll(".bar-fill");
  if (bars.length) {{
    tl.fromTo(bars, {{ scaleX: 0 }}, {{ scaleX: 1, duration: 0.72, stagger: 0.07, ease: "power3.out" }}, "-=0.35");
  }}
  const conns = next.querySelectorAll(".flow-conn");
  if (conns.length) {{
    tl.fromTo(conns, {{ scaleX: 0, transformOrigin: "0% 50%" }}, {{ scaleX: 1, duration: 0.32, stagger: 0.12 }}, "-=0.3");
  }}
  next.querySelectorAll(".stat-num").forEach((el) => tl.add(countUp(el), "-=0.4"));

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
}});
window.addEventListener("keydown", (e) => {{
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
