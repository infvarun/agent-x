"""Stateful single-file Animated Interactive HTML Dashboard builder & live updater.

Parses uploaded CSV, Excel (.xlsx), or JSON files inside a conversation's isolated
sandbox folder and produces a 100% self-contained, zero-CDN animated HTML dashboard.
Persists a lightweight `<filename>.state.json` sidecar alongside the HTML so follow-up
Copilot requests ("add line graph", "add filter in table", "switch to dark mode",
"highlight MTTR > 20", etc.) mutate the live dashboard cleanly and deterministically.
"""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

import openpyxl

VALID_CHARTS = ("bar", "line", "area", "donut")
VALID_THEMES = ("light", "dark", "midnight")


def _try_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("$", "").replace("%", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _load_tabular_rows(path: Path, max_rows: int = 1200) -> tuple[list[str], list[dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext == ".csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        reader = csv.DictReader(text.splitlines())
        headers = [str(h).strip() for h in (reader.fieldnames or []) if str(h or "").strip()]
        rows: list[dict[str, Any]] = []
        for idx, raw in enumerate(reader):
            if idx >= max_rows:
                break
            row: dict[str, Any] = {}
            for h in headers:
                v = raw.get(h, "")
                num = _try_float(v)
                row[h] = num if num is not None else str(v or "").strip()
            if any(str(v) != "" for v in row.values()):
                rows.append(row)
        return headers, rows

    if ext in (".xlsx", ".xlsm"):
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[wb.sheetnames[0]]
            raw_rows = list(ws.iter_rows(values_only=True))
        finally:
            wb.close()
        non_empty = [r for r in raw_rows if any(c is not None and str(c).strip() != "" for c in r)]
        if not non_empty:
            return [], []
        headers = [str(c).strip() if c is not None else f"Column_{i + 1}" for i, c in enumerate(non_empty[0])]
        rows = []
        for r in non_empty[1 : max_rows + 1]:
            row = {}
            for i, h in enumerate(headers):
                v = r[i] if i < len(r) else ""
                num = _try_float(v)
                row[h] = num if num is not None else (str(v).strip() if v is not None else "")
            rows.append(row)
        return headers, rows

    if ext == ".json":
        parsed = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(parsed, dict):
            list_val = next((v for v in parsed.values() if isinstance(v, list) and v and isinstance(v[0], dict)), None)
            records = list_val if list_val is not None else [parsed]
        elif isinstance(parsed, list):
            records = [item for item in parsed if isinstance(item, dict)]
        else:
            records = []
        headers = []
        for rec in records[:50]:
            for k in rec.keys():
                ks = str(k)
                if ks not in headers:
                    headers.append(ks)
        rows = []
        for rec in records[:max_rows]:
            row = {}
            for h in headers:
                v = rec.get(h, "")
                num = _try_float(v)
                row[h] = num if num is not None else (json.dumps(v) if isinstance(v, (dict, list)) else str(v or ""))
            rows.append(row)
        return headers, rows

    raise ValueError(
        f"Unsupported file format '{ext}' for automated dashboard generation. Use .csv, .xlsx, or .json."
    )


def _classify_columns(headers: list[str], rows: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    numeric_cols: list[str] = []
    categorical_cols: list[str] = []
    for h in headers:
        vals = [r.get(h) for r in rows if r.get(h) not in (None, "")]
        if not vals:
            continue
        num_count = sum(1 for v in vals if isinstance(v, (int, float)))
        if num_count >= max(1, int(len(vals) * 0.7)):
            numeric_cols.append(h)
        else:
            distinct = len({str(v) for v in vals})
            if 1 < distinct <= 24:
                categorical_cols.append(h)
    return categorical_cols, numeric_cols


def _state_path(workdir: Path, html_filename: str) -> Path:
    return workdir / f".{html_filename}.state.json"


def load_dashboard_state(workdir: Path, html_filename: str) -> dict[str, Any] | None:
    sp = _state_path(workdir, html_filename)
    if not sp.exists():
        return None
    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def save_dashboard_state(workdir: Path, html_filename: str, state: dict[str, Any]) -> None:
    sp = _state_path(workdir, html_filename)
    sp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _theme_vars(theme: str, accent: str) -> str:
    acc = accent if accent.startswith("#") and len(accent) in (4, 7) else "#0000c9"
    if theme == "dark":
        return f"""
    --bg: #0b1120;
    --surface: #111827;
    --surface-soft: #1e293b;
    --ink: #f8fafc;
    --slate: #cbd5e1;
    --muted: #94a3b8;
    --line: #273549;
    --pfizer: {acc if acc != '#0000c9' else '#4f7cff'};
    --pfizer-soft: rgba(79, 124, 255, 0.16);
    --grid-line: rgba(148, 163, 184, 0.18);
"""
    if theme == "midnight":
        return f"""
    --bg: #070b1a;
    --surface: #0e1630;
    --surface-soft: #172347;
    --ink: #f1f5ff;
    --slate: #c7d4f4;
    --muted: #8ea2d1;
    --line: #22325f;
    --pfizer: {acc if acc != '#0000c9' else '#38bdf8'};
    --pfizer-soft: rgba(56, 189, 248, 0.16);
    --grid-line: rgba(142, 162, 209, 0.2);
"""
    return f"""
    --bg: #f6f8fc;
    --surface: #ffffff;
    --surface-soft: #f1f5fb;
    --ink: #0f172a;
    --slate: #475569;
    --muted: #64748b;
    --line: #e2e8f0;
    --pfizer: {acc};
    --pfizer-soft: rgba(0, 0, 201, 0.08);
    --grid-line: #e2e8f0;
"""


def build_animated_html_dashboard(
    source_path: Path,
    *,
    title: str = "",
    subtitle: str = "",
    insights: list[str] | None = None,
    charts: list[str] | None = None,
    table_filters: bool = False,
    theme: str = "light",
    accent_color: str = "#0000c9",
    show_kpis: bool = True,
    show_table: bool = True,
    default_metric: str = "",
    default_filters: dict[str, str] | None = None,
    highlight_rules: list[dict[str, Any]] | None = None,
    extra_css: str = "",
    extra_js: str = "",
    workdir: Path | None = None,
    html_filename: str = "dashboard.html",
) -> tuple[str, dict[str, Any]]:
    """Parse ``source_path`` and return ``(html_text, metadata_summary)``."""
    headers, rows = _load_tabular_rows(source_path)
    if not headers or not rows:
        raise ValueError(f"'{source_path.name}' does not contain tabular rows to visualize.")

    cat_cols, num_cols = _classify_columns(headers, rows)
    safe_title = title.strip() or f"{source_path.stem.replace('-', ' ').replace('_', ' ').title()} Dashboard"
    safe_subtitle = (
        subtitle.strip()
        or f"Interactive Executive Analytics · Generated from {source_path.name} ({len(rows)} records)"
    )

    clean_theme = theme.strip().lower() if theme else "light"
    if clean_theme not in VALID_THEMES:
        clean_theme = "light"

    clean_charts: list[str] = []
    for ch in (charts if charts is not None else ["bar", "donut"]):
        c_low = str(ch).strip().lower()
        if c_low in VALID_CHARTS and c_low not in clean_charts:
            clean_charts.append(c_low)
    if not clean_charts:
        clean_charts = ["bar", "donut"]

    clean_insights = [str(x).strip() for x in (insights or []) if str(x).strip()][:6]
    clean_highlights = [r for r in (highlight_rules or []) if isinstance(r, dict) and r.get("column")]
    clean_def_filters = {
        str(k): str(v) for k, v in (default_filters or {}).items() if str(k).strip() and str(v).strip()
    }

    state_record = {
        "source_file": source_path.name,
        "title": safe_title,
        "subtitle": safe_subtitle,
        "insights": clean_insights,
        "charts": clean_charts,
        "table_filters": bool(table_filters),
        "theme": clean_theme,
        "accent_color": accent_color or "#0000c9",
        "show_kpis": bool(show_kpis),
        "show_table": bool(show_table),
        "default_metric": default_metric or (num_cols[0] if num_cols else ""),
        "default_filters": clean_def_filters,
        "highlight_rules": clean_highlights,
        "extra_css": extra_css or "",
        "extra_js": extra_js or "",
    }
    if workdir is not None:
        save_dashboard_state(workdir, html_filename, state_record)

    payload_json = json.dumps(
        {
            "source": source_path.name,
            "headers": headers,
            "rows": rows,
            "catCols": cat_cols[:4],
            "numCols": num_cols[:8],
            "insights": clean_insights,
            "charts": clean_charts,
            "tableFilters": bool(table_filters),
            "theme": clean_theme,
            "accentColor": state_record["accent_color"],
            "showKpis": bool(show_kpis),
            "showTable": bool(show_table),
            "defaultMetric": state_record["default_metric"],
            "defaultFilters": clean_def_filters,
            "highlightRules": clean_highlights,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    title_esc = html.escape(safe_title)
    subtitle_esc = html.escape(safe_subtitle)
    theme_css = _theme_vars(clean_theme, state_record["accent_color"])

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title_esc}</title>
<style>
  :root {{{theme_css}
    --teal: #0d9488;
    --amber: #d97706;
    --coral: #dc2626;
    --violet: #7c3aed;
    --sky: #0284c7;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: radial-gradient(circle at top right, var(--pfizer-soft), transparent 44%), var(--bg);
    color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, Helvetica, Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
    padding: 20px 22px 40px;
  }}
  .wrap {{ max-width: 1220px; margin: 0 auto; display: flex; flex-direction: column; gap: 15px; }}
  @keyframes fadeUp {{
    from {{ opacity: 0; transform: translateY(10px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
  @keyframes drawLine {{
    from {{ stroke-dashoffset: 1600; }}
    to {{ stroke-dashoffset: 0; }}
  }}
  .anim {{ animation: fadeUp 440ms cubic-bezier(0.22, 1, 0.36, 1) both; }}
  .hero {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 16px 20px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    flex-wrap: wrap;
    box-shadow: 0 8px 24px -16px rgba(15, 23, 42, 0.16);
  }}
  .eyebrow {{
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--pfizer);
    margin-bottom: 4px;
  }}
  h1 {{ margin: 0; font-size: 21px; font-weight: 750; letter-spacing: -0.02em; color: var(--ink); }}
  .sub {{ margin: 3px 0 0; font-size: 12.5px; color: var(--muted); }}
  .controls {{
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 10px 14px;
  }}
  .filter-group {{ display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }}
  .filter-label {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-right: 4px; }}
  .chip {{
    border: 1px solid var(--line);
    background: var(--surface-soft);
    color: var(--slate);
    border-radius: 999px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    transition: all 150ms ease;
  }}
  .chip:hover {{ border-color: var(--pfizer); color: var(--pfizer); }}
  .chip.active {{ background: var(--pfizer); border-color: var(--pfizer); color: #fff; box-shadow: 0 4px 12px -4px rgba(0, 0, 201, 0.45); }}
  .search {{
    margin-left: auto;
    height: 32px;
    min-width: 190px;
    border-radius: 999px;
    border: 1px solid var(--line);
    padding: 0 12px;
    font-size: 12.5px;
    outline: none;
    background: var(--bg);
    color: var(--ink);
  }}
  .search:focus {{ border-color: var(--pfizer); background: var(--surface); }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
    gap: 12px;
  }}
  .kpi-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 14px 16px;
    position: relative;
    overflow: hidden;
    box-shadow: 0 6px 20px -16px rgba(15, 23, 42, 0.16);
    transition: transform 180ms ease, border-color 180ms ease;
  }}
  .kpi-card:hover {{ transform: translateY(-2px); border-color: var(--pfizer); }}
  .kpi-card::before {{
    content: "";
    position: absolute;
    left: 0; top: 0; right: 0; height: 3px;
    background: var(--accent, var(--pfizer));
  }}
  .kpi-label {{ font-size: 11.5px; font-weight: 600; color: var(--muted); }}
  .kpi-val {{ font-size: 26px; font-weight: 800; letter-spacing: -0.02em; margin-top: 6px; font-variant-numeric: tabular-nums; color: var(--ink); }}
  .kpi-meta {{ font-size: 11.5px; color: var(--slate); margin-top: 4px; }}
  .charts-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
    gap: 14px;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 16px;
    padding: 16px 18px;
    box-shadow: 0 8px 24px -18px rgba(15, 23, 42, 0.14);
  }}
  .card-span-full {{ grid-column: 1 / -1; }}
  .card-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 12px;
    flex-wrap: wrap;
  }}
  .card-title {{ font-size: 14px; font-weight: 700; color: var(--ink); margin: 0; }}
  .card-sub {{ font-size: 11.5px; color: var(--muted); }}
  select.metric-select {{
    height: 28px;
    border-radius: 8px;
    border: 1px solid var(--line);
    background: var(--surface-soft);
    color: var(--ink);
    font-size: 11.5px;
    font-weight: 600;
    padding: 0 8px;
  }}
  .bar-row {{
    display: grid;
    grid-template-columns: 126px 1fr 74px;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
    font-size: 12px;
  }}
  .bar-name {{ font-weight: 600; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .bar-track {{ height: 12px; border-radius: 999px; background: var(--surface-soft); overflow: hidden; }}
  .bar-fill {{
    height: 100%;
    border-radius: 999px;
    width: 0;
    transition: width 620ms cubic-bezier(0.22, 1, 0.36, 1);
  }}
  .bar-num {{ text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; color: var(--slate); }}
  .donut-wrap {{ display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }}
  .legend {{ flex: 1; min-width: 140px; display: flex; flex-direction: column; gap: 7px; }}
  .legend-inline {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; font-size: 11.5px; }}
  .legend-item {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    padding: 4px 8px;
    border-radius: 8px;
    cursor: pointer;
    transition: background 140ms ease;
  }}
  .legend-item:hover {{ background: var(--surface-soft); }}
  .dot {{ width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; display: inline-block; }}
  .line-path {{
    fill: none;
    stroke-width: 2.6;
    stroke-linecap: round;
    stroke-linejoin: round;
    stroke-dasharray: 1600;
    animation: drawLine 850ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
  }}
  .table-wrap {{ overflow-x: auto; border: 1px solid var(--line); border-radius: 12px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th {{
    text-align: left;
    padding: 9px 11px;
    background: var(--surface-soft);
    color: var(--slate);
    font-weight: 700;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    border-bottom: 1px solid var(--line);
    cursor: pointer;
    user-select: none;
    white-space: nowrap;
  }}
  th:hover {{ color: var(--pfizer); }}
  tr.tbl-filter-row th {{
    padding: 6px 8px;
    cursor: default;
    background: var(--surface);
    text-transform: none;
  }}
  .tbl-filter-ctrl {{
    width: 100%;
    min-width: 78px;
    height: 26px;
    border-radius: 6px;
    border: 1px solid var(--line);
    background: var(--bg);
    color: var(--ink);
    font-size: 11px;
    padding: 0 6px;
    outline: none;
  }}
  .tbl-filter-ctrl:focus {{ border-color: var(--pfizer); background: var(--surface); }}
  td {{ padding: 8px 11px; border-bottom: 1px solid var(--line); font-variant-numeric: tabular-nums; color: var(--ink); }}
  tr:last-child td {{ border-bottom: 0; }}
  tr:hover td {{ background: var(--pfizer-soft); }}
  .hl-coral {{ background: rgba(220, 38, 38, 0.14); color: #dc2626; font-weight: 700; border-radius: 6px; padding: 2px 6px; display: inline-block; }}
  .hl-amber {{ background: rgba(217, 119, 6, 0.16); color: #b45309; font-weight: 700; border-radius: 6px; padding: 2px 6px; display: inline-block; }}
  .hl-green {{ background: rgba(16, 185, 129, 0.16); color: #047857; font-weight: 700; border-radius: 6px; padding: 2px 6px; display: inline-block; }}
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    background: var(--pfizer-soft);
    color: var(--pfizer);
  }}
  .insights {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .insight-pill {{
    background: var(--pfizer-soft);
    color: var(--pfizer);
    border-radius: 10px;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 600;
  }}
  .tooltip-box {{
    position: fixed;
    pointer-events: none;
    z-index: 50;
    background: #0f172a;
    color: #fff;
    font-size: 11.5px;
    padding: 6px 10px;
    border-radius: 8px;
    box-shadow: 0 8px 20px rgba(0, 0, 0, 0.28);
    display: none;
  }}
  {extra_css}
</style>
</head>
<body>
<div class="tooltip-box" id="tip"></div>
<div class="wrap">
  <header class="hero anim">
    <div>
      <div class="eyebrow">OPTIMUS INTERACTIVE DASHBOARD STUDIO</div>
      <h1>{title_esc}</h1>
      <p class="sub" id="subtitle">{subtitle_esc}</p>
    </div>
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
      <span class="badge" id="rowCountBadge">0 rows</span>
      <button type="button" class="chip" id="resetBtn">Reset Filters</button>
    </div>
  </header>

  <div class="controls anim" style="animation-delay:50ms">
    <div id="filterBars" style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;"></div>
    <input class="search" id="searchInput" type="search" placeholder="Search records…" aria-label="Search records" />
  </div>

  <div id="insightsRow" class="insights anim" style="display:none;animation-delay:80ms"></div>
  <section class="kpi-grid anim" id="kpiGrid" style="animation-delay:110ms"></section>
  <section class="charts-grid anim" id="chartsGrid" style="animation-delay:160ms"></section>

  <section class="card anim" id="tableSection" style="animation-delay:210ms">
    <div class="card-head">
      <div>
        <h2 class="card-title">Interactive Data Explorer</h2>
        <div class="card-sub" id="tableHelp">Click any column header to sort ascending or descending</div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;">
        <span class="card-sub" id="tableSummary"></span>
        <button type="button" class="chip" id="clearTblFiltersBtn" style="display:none;padding:3px 9px;font-size:11px;">Clear table filters</button>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead id="tableHead"></thead>
        <tbody id="tableBody"></tbody>
      </table>
    </div>
  </section>
</div>

<script>
const DATA = {payload_json};
const PALETTE = [DATA.accentColor || "#0000c9", "#0d9488", "#d97706", "#7c3aed", "#0284c7", "#dc2626", "#059669", "#4f46e5"];
const state = {{
  filters: {{ ...(DATA.defaultFilters || {{}}) }},
  tableFilters: {{}},
  search: "",
  metric: DATA.defaultMetric || DATA.numCols[0] || "",
  lineMetric: DATA.defaultMetric || DATA.numCols[0] || "",
  sortCol: DATA.defaultMetric || DATA.numCols[0] || DATA.headers[0] || "",
  sortDir: -1
}};

function prettyLabel(col) {{
  return String(col || "").replace(/_/g, " ").replace(/\\bPct\\b/i, "(%)").replace(/\\bMins\\b/i, "(mins)");
}}

function fmtNum(n, col) {{
  if (!Number.isFinite(n)) return "—";
  const low = String(col || "").toLowerCase();
  if (low.includes("pct") || low.includes("rate") || low.includes("avail")) return n.toFixed(2) + "%";
  if (Number.isInteger(n) && Math.abs(n) < 1e7) return n.toLocaleString();
  return n.toLocaleString(undefined, {{ maximumFractionDigits: 2 }});
}}

function animateValue(el, target, col) {{
  const duration = 380;
  const t0 = performance.now();
  function step(now) {{
    const p = Math.min(1, (now - t0) / duration);
    const eased = 1 - Math.pow(1 - p, 3);
    el.textContent = fmtNum(target * eased, col);
    if (p < 1) requestAnimationFrame(step);
    else el.textContent = fmtNum(target, col);
  }}
  requestAnimationFrame(step);
}}

function showTip(evt, htmlText) {{
  const tip = document.getElementById("tip");
  tip.innerHTML = htmlText;
  tip.style.display = "block";
  tip.style.left = Math.min(window.innerWidth - 220, evt.clientX + 12) + "px";
  tip.style.top = Math.max(8, evt.clientY - 34) + "px";
}}
function hideTip() {{
  document.getElementById("tip").style.display = "none";
}}

function getFilteredRows() {{
  const q = state.search.trim().toLowerCase();
  return DATA.rows.filter(r => {{
    for (const [col, val] of Object.entries(state.filters)) {{
      if (val && String(r[col]) !== val) return false;
    }}
    for (const [col, val] of Object.entries(state.tableFilters)) {{
      const fv = String(val || "").trim().toLowerCase();
      if (!fv) continue;
      const cell = r[col];
      if (DATA.catCols.includes(col)) {{
        if (String(cell ?? "").toLowerCase() !== fv) return false;
      }} else if (fv.startsWith(">=") && typeof cell === "number") {{
        if (!(cell >= Number(fv.slice(2)))) return false;
      }} else if (fv.startsWith("<=") && typeof cell === "number") {{
        if (!(cell <= Number(fv.slice(2)))) return false;
      }} else if (fv.startsWith(">") && typeof cell === "number") {{
        if (!(cell > Number(fv.slice(1)))) return false;
      }} else if (fv.startsWith("<") && typeof cell === "number") {{
        if (!(cell < Number(fv.slice(1)))) return false;
      }} else {{
        if (!String(cell ?? "").toLowerCase().includes(fv)) return false;
      }}
    }}
    if (q) {{
      const hay = DATA.headers.map(h => String(r[h] ?? "")).join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
}}

function renderFilters() {{
  const host = document.getElementById("filterBars");
  host.innerHTML = "";
  const filterCols = DATA.catCols.slice(0, 2);
  filterCols.forEach(col => {{
    const vals = Array.from(new Set(DATA.rows.map(r => String(r[col] ?? "")).filter(Boolean)));
    const grp = document.createElement("div");
    grp.className = "filter-group";
    const lbl = document.createElement("span");
    lbl.className = "filter-label";
    lbl.textContent = prettyLabel(col) + ":";
    grp.appendChild(lbl);

    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "chip" + (!state.filters[col] ? " active" : "");
    allBtn.textContent = "All";
    allBtn.onclick = () => {{ delete state.filters[col]; renderAll(); }};
    grp.appendChild(allBtn);

    vals.slice(0, 8).forEach(v => {{
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip" + (state.filters[col] === v ? " active" : "");
      b.textContent = v;
      b.onclick = () => {{
        if (state.filters[col] === v) delete state.filters[col];
        else state.filters[col] = v;
        renderAll();
      }};
      grp.appendChild(b);
    }});
    host.appendChild(grp);
  }});
}}

function renderKpis(rows) {{
  const grid = document.getElementById("kpiGrid");
  if (!DATA.showKpis) {{
    grid.style.display = "none";
    return;
  }}
  grid.style.display = "grid";
  grid.innerHTML = "";
  const cards = [{{
    label: "Filtered Records",
    value: rows.length,
    col: "count",
    meta: "of " + DATA.rows.length + " total rows",
    color: PALETTE[0]
  }}];
  DATA.numCols.slice(0, 3).forEach((col, i) => {{
    const nums = rows.map(r => Number(r[col])).filter(Number.isFinite);
    const low = col.toLowerCase();
    const useSum = low.includes("incident") || low.includes("count") || low.includes("total") || low.includes("revenue") || low.includes("cost");
    const val = nums.length ? (useSum ? nums.reduce((a, b) => a + b, 0) : nums.reduce((a, b) => a + b, 0) / nums.length) : 0;
    const minV = nums.length ? Math.min(...nums) : 0;
    const maxV = nums.length ? Math.max(...nums) : 0;
    cards.push({{
      label: (useSum ? "Total " : "Avg ") + prettyLabel(col),
      value: val,
      col,
      meta: "Min " + fmtNum(minV, col) + " · Max " + fmtNum(maxV, col),
      color: PALETTE[(i + 1) % PALETTE.length]
    }});
  }});
  cards.forEach(c => {{
    const el = document.createElement("div");
    el.className = "kpi-card";
    el.style.setProperty("--accent", c.color);
    el.innerHTML = `<div class="kpi-label">${{c.label}}</div><div class="kpi-val">—</div><div class="kpi-meta">${{c.meta}}</div>`;
    grid.appendChild(el);
    animateValue(el.querySelector(".kpi-val"), c.value, c.col);
  }});
}}

function buildBarCard(rows) {{
  const card = document.createElement("div");
  card.className = "card";
  const groupCol = DATA.catCols[DATA.catCols.length - 1] || DATA.catCols[0] || DATA.headers[0];
  const metric = state.metric || DATA.numCols[0];
  const head = document.createElement("div");
  head.className = "card-head";
  head.innerHTML = `<div><h2 class="card-title">${{prettyLabel(metric || "Count")}} by ${{prettyLabel(groupCol)}}</h2><div class="card-sub">Grouped breakdown across filtered rows</div></div>`;
  if (DATA.numCols.length) {{
    const sel = document.createElement("select");
    sel.className = "metric-select";
    sel.setAttribute("aria-label", "Bar chart metric");
    DATA.numCols.forEach(c => {{
      const o = document.createElement("option");
      o.value = c; o.textContent = prettyLabel(c);
      sel.appendChild(o);
    }});
    sel.value = metric;
    sel.onchange = () => {{ state.metric = sel.value; renderCharts(getFilteredRows()); }};
    head.appendChild(sel);
  }}
  card.appendChild(head);

  const buckets = new Map();
  rows.forEach(r => {{
    const k = String(r[groupCol] ?? "Other");
    if (!buckets.has(k)) buckets.set(k, []);
    buckets.get(k).push(metric ? Number(r[metric]) : 1);
  }});
  const items = Array.from(buckets.entries()).map(([k, vals]) => {{
    const valid = vals.filter(Number.isFinite);
    const low = String(metric || "").toLowerCase();
    const useSum = !metric || low.includes("incident") || low.includes("count") || low.includes("total");
    const v = valid.length ? (useSum ? valid.reduce((a, b) => a + b, 0) : valid.reduce((a, b) => a + b, 0) / valid.length) : 0;
    return {{ name: k, value: v }};
  }}).sort((a, b) => b.value - a.value).slice(0, 10);

  const maxVal = Math.max(...items.map(i => i.value), 1e-6);
  const body = document.createElement("div");
  items.forEach((item, idx) => {{
    const row = document.createElement("div");
    row.className = "bar-row";
    const pct = Math.max(4, Math.round((item.value / maxVal) * 100));
    const color = PALETTE[idx % PALETTE.length];
    row.innerHTML = `<div class="bar-name" title="${{item.name}}">${{item.name}}</div><div class="bar-track"><div class="bar-fill" style="background:${{color}}"></div></div><div class="bar-num">${{fmtNum(item.value, metric)}}</div>`;
    body.appendChild(row);
    requestAnimationFrame(() => {{ row.querySelector(".bar-fill").style.width = pct + "%"; }});
  }});
  card.appendChild(body);
  return card;
}}

function buildLineOrAreaCard(rows, isArea) {{
  const card = document.createElement("div");
  card.className = "card" + (DATA.charts.length % 2 === 1 ? " card-span-full" : "");
  const xCol = DATA.catCols[0] || DATA.headers[0];
  const seriesCol = DATA.catCols.length > 1 ? DATA.catCols[1] : null;
  const metric = state.lineMetric || DATA.numCols[0];

  const head = document.createElement("div");
  head.className = "card-head";
  head.innerHTML = `<div><h2 class="card-title">${{prettyLabel(metric || "Trend")}} Trend (${{isArea ? "Area" : "Line"}} Graph)</h2><div class="card-sub">Across ${{prettyLabel(xCol)}}${{seriesCol ? " · Series by " + prettyLabel(seriesCol) : ""}}</div></div>`;
  if (DATA.numCols.length) {{
    const sel = document.createElement("select");
    sel.className = "metric-select";
    sel.setAttribute("aria-label", "Line chart metric");
    DATA.numCols.forEach(c => {{
      const o = document.createElement("option");
      o.value = c; o.textContent = prettyLabel(c);
      sel.appendChild(o);
    }});
    sel.value = metric;
    sel.onchange = () => {{ state.lineMetric = sel.value; renderCharts(getFilteredRows()); }};
    head.appendChild(sel);
  }}
  card.appendChild(head);

  const xOrder = Array.from(new Set(rows.map(r => String(r[xCol] ?? "")).filter(Boolean)));
  const seriesNames = seriesCol
    ? Array.from(new Set(rows.map(r => String(r[seriesCol] ?? "")).filter(Boolean))).slice(0, 6)
    : ["Overall"];

  const seriesData = seriesNames.map((sName, sIdx) => {{
    const pts = xOrder.map((xVal, xIdx) => {{
      const matching = rows.filter(r => String(r[xCol]) === xVal && (!seriesCol || String(r[seriesCol]) === sName));
      const nums = matching.map(r => Number(r[metric])).filter(Number.isFinite);
      const low = String(metric || "").toLowerCase();
      const useSum = low.includes("incident") || low.includes("count") || low.includes("total");
      const v = nums.length ? (useSum ? nums.reduce((a, b) => a + b, 0) : nums.reduce((a, b) => a + b, 0) / nums.length) : null;
      return {{ xIdx, xVal, value: v }};
    }}).filter(p => p.value !== null);
    return {{ name: sName, color: PALETTE[sIdx % PALETTE.length], points: pts }};
  }}).filter(s => s.points.length > 0);

  const allVals = seriesData.flatMap(s => s.points.map(p => p.value));
  const minV = allVals.length ? Math.min(...allVals) : 0;
  const maxV = allVals.length ? Math.max(...allVals) : 1;
  const padY = (maxV - minV) * 0.16 || (Math.abs(maxV) * 0.1) || 1;
  const yMin = minV - padY;
  const yMax = maxV + padY;

  const W = 620, H = 225, padL = 56, padR = 20, padT = 18, padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xPos = (i) => xOrder.length <= 1 ? padL + plotW / 2 : padL + (i / (xOrder.length - 1)) * plotW;
  const yPos = (v) => padT + plotH - ((v - yMin) / Math.max(1e-9, yMax - yMin)) * plotH;

  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${{W}} ${{H}}`);
  svg.style.width = "100%";
  svg.style.height = "225px";
  svg.style.display = "block";

  // Horizontal grid lines + Y labels
  for (let g = 0; g <= 4; g++) {{
    const frac = g / 4;
    const val = yMin + (yMax - yMin) * (1 - frac);
    const y = padT + plotH * frac;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("x1", String(padL)); line.setAttribute("x2", String(W - padR));
    line.setAttribute("y1", String(y)); line.setAttribute("y2", String(y));
    line.setAttribute("stroke", "var(--grid-line)");
    line.setAttribute("stroke-dasharray", g === 4 ? "" : "3 3");
    svg.appendChild(line);

    const lbl = document.createElementNS("http://www.w3.org/2000/svg", "text");
    lbl.setAttribute("x", String(padL - 8)); lbl.setAttribute("y", String(y + 4));
    lbl.setAttribute("text-anchor", "end"); lbl.setAttribute("font-size", "10.5");
    lbl.setAttribute("fill", "var(--muted)");
    lbl.textContent = fmtNum(val, metric);
    svg.appendChild(lbl);
  }}

  // X axis labels
  xOrder.forEach((xv, idx) => {{
    const tx = document.createElementNS("http://www.w3.org/2000/svg", "text");
    tx.setAttribute("x", String(xPos(idx))); tx.setAttribute("y", String(H - 10));
    tx.setAttribute("text-anchor", "middle"); tx.setAttribute("font-size", "11");
    tx.setAttribute("font-weight", "600"); tx.setAttribute("fill", "var(--slate)");
    tx.textContent = xv.length > 14 ? xv.slice(0, 12) + "…" : xv;
    svg.appendChild(tx);
  }});

  // Draw series lines + optional area fill + interactive points
  seriesData.forEach(s => {{
    const dLine = s.points.map((p, i) => `${{i === 0 ? "M" : "L"}} ${{xPos(p.xIdx).toFixed(1)}} ${{yPos(p.value).toFixed(1)}}`).join(" ");
    if (isArea && s.points.length >= 2) {{
      const baseY = (padT + plotH).toFixed(1);
      const dArea = `${{dLine}} L ${{xPos(s.points[s.points.length - 1].xIdx).toFixed(1)}} ${{baseY}} L ${{xPos(s.points[0].xIdx).toFixed(1)}} ${{baseY}} Z`;
      const area = document.createElementNS("http://www.w3.org/2000/svg", "path");
      area.setAttribute("d", dArea);
      area.setAttribute("fill", s.color);
      area.setAttribute("fill-opacity", "0.12");
      svg.appendChild(area);
    }}
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", dLine);
    path.setAttribute("stroke", s.color);
    path.setAttribute("class", "line-path");
    svg.appendChild(path);

    s.points.forEach(p => {{
      const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      dot.setAttribute("cx", xPos(p.xIdx).toFixed(1));
      dot.setAttribute("cy", yPos(p.value).toFixed(1));
      dot.setAttribute("r", "4.5");
      dot.setAttribute("fill", "var(--surface)");
      dot.setAttribute("stroke", s.color);
      dot.setAttribute("stroke-width", "2.4");
      dot.style.cursor = "pointer";
      dot.addEventListener("mousemove", (e) => showTip(e, `<strong>${{s.name}}</strong> · ${{p.xVal}}<br/>${{prettyLabel(metric)}}: <strong>${{fmtNum(p.value, metric)}}</strong>`));
      dot.addEventListener("mouseleave", hideTip);
      svg.appendChild(dot);
    }});
  }});

  card.appendChild(svg);
  const leg = document.createElement("div");
  leg.className = "legend-inline";
  seriesData.forEach(s => {{
    const span = document.createElement("span");
    span.style.display = "inline-flex";
    span.style.alignItems = "center";
    span.style.gap = "5px";
    span.style.color = "var(--slate)";
    span.style.fontWeight = "600";
    span.innerHTML = `<span class="dot" style="background:${{s.color}}"></span>${{s.name}}`;
    leg.appendChild(span);
  }});
  card.appendChild(leg);
  return card;
}}

function buildDonutCard(rows) {{
  const card = document.createElement("div");
  card.className = "card";
  const catCol = DATA.catCols[0] || DATA.headers[0];
  card.innerHTML = `<div class="card-head"><div><h2 class="card-title">Share by ${{prettyLabel(catCol)}}</h2><div class="card-sub">Click any segment to filter</div></div></div>`;
  const wrap = document.createElement("div");
  wrap.className = "donut-wrap";
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "164"); svg.setAttribute("height", "164"); svg.setAttribute("viewBox", "0 0 164 164");
  const legend = document.createElement("div");
  legend.className = "legend";

  const counts = new Map();
  rows.forEach(r => {{
    const k = String(r[catCol] ?? "Other");
    counts.set(k, (counts.get(k) || 0) + 1);
  }});
  const items = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  const total = Math.max(1, rows.length);
  const cx = 82, cy = 82, r = 58, circ = 2 * Math.PI * r;
  let offset = 0;

  items.forEach(([label, count], idx) => {{
    const frac = count / total;
    const len = frac * circ;
    const color = PALETTE[idx % PALETTE.length];
    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    circle.setAttribute("cx", String(cx)); circle.setAttribute("cy", String(cy)); circle.setAttribute("r", String(r));
    circle.setAttribute("fill", "none"); circle.setAttribute("stroke", color); circle.setAttribute("stroke-width", "22");
    circle.setAttribute("stroke-dasharray", `${{len}} ${{circ - len}}`);
    circle.setAttribute("stroke-dashoffset", String(-offset));
    circle.setAttribute("transform", `rotate(-90 ${{cx}} ${{cy}})`);
    svg.appendChild(circle);
    offset += len;

    const li = document.createElement("div");
    li.className = "legend-item";
    li.innerHTML = `<span style="display:inline-flex;align-items:center;gap:7px"><span class="dot" style="background:${{color}}"></span><strong>${{label}}</strong></span><span style="color:var(--muted)">${{count}} (${{Math.round(frac * 100)}}%)</span>`;
    li.onclick = () => {{
      if (state.filters[catCol] === label) delete state.filters[catCol];
      else state.filters[catCol] = label;
      renderAll();
    }};
    legend.appendChild(li);
  }});

  const centerText = document.createElementNS("http://www.w3.org/2000/svg", "text");
  centerText.setAttribute("x", String(cx)); centerText.setAttribute("y", String(cy + 5));
  centerText.setAttribute("text-anchor", "middle"); centerText.setAttribute("font-size", "18");
  centerText.setAttribute("font-weight", "800"); centerText.setAttribute("fill", "var(--ink)");
  centerText.textContent = String(rows.length);
  svg.appendChild(centerText);

  wrap.appendChild(svg);
  wrap.appendChild(legend);
  card.appendChild(wrap);
  return card;
}}

function renderCharts(rows) {{
  const host = document.getElementById("chartsGrid");
  host.innerHTML = "";
  (DATA.charts || ["bar", "donut"]).forEach(kind => {{
    if (kind === "bar") host.appendChild(buildBarCard(rows));
    else if (kind === "line") host.appendChild(buildLineOrAreaCard(rows, false));
    else if (kind === "area") host.appendChild(buildLineOrAreaCard(rows, true));
    else if (kind === "donut") host.appendChild(buildDonutCard(rows));
  }});
}}

function evalHighlight(col, val) {{
  if (!DATA.highlightRules || !DATA.highlightRules.length) return "";
  for (const rule of DATA.highlightRules) {{
    if (String(rule.column).toLowerCase() !== String(col).toLowerCase()) continue;
    const op = String(rule.op || ">");
    const target = Number(rule.value);
    const num = Number(val);
    let matched = false;
    if (Number.isFinite(num) && Number.isFinite(target)) {{
      if (op === ">") matched = num > target;
      else if (op === ">=") matched = num >= target;
      else if (op === "<") matched = num < target;
      else if (op === "<=") matched = num <= target;
      else if (op === "==" || op === "=") matched = num === target;
    }} else if (op === "==" || op === "=") {{
      matched = String(val).toLowerCase() === String(rule.value).toLowerCase();
    }}
    if (matched) {{
      const c = String(rule.color || "coral").toLowerCase();
      return c === "green" ? "hl-green" : c === "amber" ? "hl-amber" : "hl-coral";
    }}
  }}
  return "";
}}

function renderTableHeadOnce() {{
  const head = document.getElementById("tableHead");
  head.innerHTML = "";
  const trH = document.createElement("tr");
  DATA.headers.forEach(h => {{
    const th = document.createElement("th");
    const arrow = state.sortCol === h ? (state.sortDir > 0 ? " ▲" : " ▼") : "";
    th.textContent = prettyLabel(h) + arrow;
    th.onclick = () => {{
      if (state.sortCol === h) state.sortDir *= -1;
      else {{ state.sortCol = h; state.sortDir = -1; }}
      renderTableHeadOnce();
      renderTableBody(getFilteredRows());
    }};
    trH.appendChild(th);
  }});
  head.appendChild(trH);

  if (DATA.tableFilters) {{
    document.getElementById("tableHelp").textContent = "Filter per column below (numeric columns also support >20, <99.9) or click headers to sort";
    document.getElementById("clearTblFiltersBtn").style.display = "inline-flex";
    const trF = document.createElement("tr");
    trF.className = "tbl-filter-row";
    DATA.headers.forEach(h => {{
      const th = document.createElement("th");
      if (DATA.catCols.includes(h)) {{
        const sel = document.createElement("select");
        sel.className = "tbl-filter-ctrl";
        sel.setAttribute("aria-label", "Filter " + prettyLabel(h));
        const optAll = document.createElement("option");
        optAll.value = ""; optAll.textContent = "All";
        sel.appendChild(optAll);
        const vals = Array.from(new Set(DATA.rows.map(r => String(r[h] ?? "")).filter(Boolean))).sort();
        vals.forEach(v => {{
          const o = document.createElement("option");
          o.value = v; o.textContent = v;
          sel.appendChild(o);
        }});
        sel.value = state.tableFilters[h] || "";
        sel.onchange = () => {{
          if (sel.value) state.tableFilters[h] = sel.value;
          else delete state.tableFilters[h];
          renderFilteredOnly();
        }};
        th.appendChild(sel);
      }} else {{
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "tbl-filter-ctrl";
        inp.placeholder = DATA.numCols.includes(h) ? "e.g. >20" : "Filter…";
        inp.setAttribute("aria-label", "Filter " + prettyLabel(h));
        inp.value = state.tableFilters[h] || "";
        inp.oninput = () => {{
          if (inp.value.trim()) state.tableFilters[h] = inp.value;
          else delete state.tableFilters[h];
          renderFilteredOnly();
        }};
        th.appendChild(inp);
      }}
      trF.appendChild(th);
    }});
    head.appendChild(trF);
  }}
}}

function renderTableBody(rows) {{
  const sec = document.getElementById("tableSection");
  if (!DATA.showTable) {{
    sec.style.display = "none";
    return;
  }}
  sec.style.display = "block";
  const body = document.getElementById("tableBody");
  const sorted = [...rows].sort((a, b) => {{
    const av = a[state.sortCol], bv = b[state.sortCol];
    if (typeof av === "number" && typeof bv === "number") return (av - bv) * state.sortDir;
    return String(av ?? "").localeCompare(String(bv ?? "")) * state.sortDir;
  }});

  body.innerHTML = "";
  sorted.slice(0, 120).forEach(r => {{
    const tr = document.createElement("tr");
    DATA.headers.forEach(h => {{
      const td = document.createElement("td");
      const v = r[h];
      const formatted = typeof v === "number" ? fmtNum(v, h) : String(v ?? "");
      const hlClass = evalHighlight(h, v);
      if (hlClass) {{
        const sp = document.createElement("span");
        sp.className = hlClass;
        sp.textContent = formatted;
        td.appendChild(sp);
      }} else {{
        td.textContent = formatted;
      }}
      tr.appendChild(td);
    }});
    body.appendChild(tr);
  }});
  document.getElementById("tableSummary").textContent = `Showing ${{Math.min(sorted.length, 120)}} of ${{sorted.length}} rows`;
}}

function renderFilteredOnly() {{
  const rows = getFilteredRows();
  document.getElementById("rowCountBadge").textContent = `${{rows.length}} / ${{DATA.rows.length}} rows`;
  renderKpis(rows);
  renderCharts(rows);
  renderTableBody(rows);
}}

function renderAll() {{
  renderFilters();
  renderTableHeadOnce();
  renderFilteredOnly();
}}

if (DATA.insights && DATA.insights.length) {{
  const ir = document.getElementById("insightsRow");
  ir.style.display = "flex";
  DATA.insights.forEach(txt => {{
    const pill = document.createElement("div");
    pill.className = "insight-pill";
    pill.textContent = txt;
    ir.appendChild(pill);
  }});
}}

document.getElementById("searchInput").addEventListener("input", (e) => {{
  state.search = e.target.value || "";
  renderFilteredOnly();
}});
document.getElementById("resetBtn").addEventListener("click", () => {{
  state.filters = {{}};
  state.tableFilters = {{}};
  state.search = "";
  document.getElementById("searchInput").value = "";
  renderAll();
}});
document.getElementById("clearTblFiltersBtn").addEventListener("click", () => {{
  state.tableFilters = {{}};
  renderAll();
}});

renderAll();
{extra_js}
</script>
</body>
</html>
"""
    meta = {
        "source_file": source_path.name,
        "row_count": len(rows),
        "columns": headers,
        "categorical_columns": cat_cols,
        "numeric_columns": num_cols,
        "title": safe_title,
        "charts": clean_charts,
        "table_filters": bool(table_filters),
        "theme": clean_theme,
    }
    return doc, meta


def update_existing_dashboard(
    workdir: Path,
    html_filename: str,
    updates: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Mutate an existing generated dashboard in place and re-render its HTML."""
    state = load_dashboard_state(workdir, html_filename)

    # Fallback: if the user/agent wrote custom raw HTML without a state sidecar, support surgical html_edits
    html_path = (workdir / html_filename).resolve()
    raw_edits = updates.get("html_edits")
    if state is None:
        if not html_path.exists():
            raise FileNotFoundError(f"Dashboard '{html_filename}' does not exist in this session.")
        if isinstance(raw_edits, list) and raw_edits:
            text = html_path.read_text(encoding="utf-8", errors="replace")
            applied = 0
            for ed in raw_edits:
                if isinstance(ed, dict) and ed.get("find"):
                    find_s = str(ed["find"])
                    rep_s = str(ed.get("replace") or "")
                    if find_s in text:
                        text = text.replace(find_s, rep_s, 1)
                        applied += 1
            return text, {"filename": html_filename, "applied_edits": applied}
        # Otherwise locate the first CSV/XLSX/JSON source in the conversation folder and bootstrap state
        candidates = [
            p for p in sorted(workdir.iterdir())
            if p.is_file() and p.suffix.lower() in (".csv", ".xlsx", ".xlsm", ".json")
        ]
        if not candidates:
            raise ValueError("No source dataset found to rebuild dashboard; provide `html_edits` for custom HTML.")
        state = {
            "source_file": candidates[0].name,
            "title": "",
            "subtitle": "",
            "insights": [],
            "charts": ["bar", "donut"],
            "table_filters": False,
            "theme": "light",
            "accent_color": "#0000c9",
            "show_kpis": True,
            "show_table": True,
            "default_metric": "",
            "default_filters": {},
            "highlight_rules": [],
            "extra_css": "",
            "extra_js": "",
        }

    # Apply incremental updates onto state
    if updates.get("title"):
        state["title"] = str(updates["title"]).strip()
    if updates.get("subtitle"):
        state["subtitle"] = str(updates["subtitle"]).strip()
    if updates.get("theme"):
        t = str(updates["theme"]).strip().lower()
        if t in VALID_THEMES:
            state["theme"] = t
    if updates.get("accent_color"):
        state["accent_color"] = str(updates["accent_color"]).strip()
    if updates.get("default_metric"):
        state["default_metric"] = str(updates["default_metric"]).strip()
    if isinstance(updates.get("default_filters"), dict):
        state["default_filters"] = dict(updates["default_filters"])
    if updates.get("table_filters") is not None:
        state["table_filters"] = bool(updates["table_filters"])
    if updates.get("show_kpis") is not None:
        state["show_kpis"] = bool(updates["show_kpis"])
    if updates.get("show_table") is not None:
        state["show_table"] = bool(updates["show_table"])

    charts = list(state.get("charts") or ["bar", "donut"])
    if isinstance(updates.get("charts"), list) and updates["charts"]:
        charts = [str(c).strip().lower() for c in updates["charts"] if str(c).strip().lower() in VALID_CHARTS]
    if isinstance(updates.get("add_charts"), list):
        for c in updates["add_charts"]:
            cl = str(c).strip().lower()
            if cl in VALID_CHARTS and cl not in charts:
                charts.append(cl)
    if isinstance(updates.get("remove_charts"), list):
        rem = {str(c).strip().lower() for c in updates["remove_charts"]}
        charts = [c for c in charts if c not in rem]
    if charts:
        state["charts"] = charts

    if isinstance(updates.get("insights"), list):
        state["insights"] = [str(x).strip() for x in updates["insights"] if str(x).strip()][:6]
    if isinstance(updates.get("add_insights"), list):
        existing_ins = list(state.get("insights") or [])
        for x in updates["add_insights"]:
            xs = str(x).strip()
            if xs and xs not in existing_ins:
                existing_ins.append(xs)
        state["insights"] = existing_ins[:6]

    if isinstance(updates.get("highlight_rules"), list):
        state["highlight_rules"] = [r for r in updates["highlight_rules"] if isinstance(r, dict) and r.get("column")]
    if updates.get("extra_css"):
        state["extra_css"] = (state.get("extra_css") or "") + "\n" + str(updates["extra_css"])
    if updates.get("extra_js"):
        state["extra_js"] = (state.get("extra_js") or "") + "\n" + str(updates["extra_js"])

    src_path = (workdir / state["source_file"]).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Original dataset '{state['source_file']}' not found in session folder.")

    doc, meta = build_animated_html_dashboard(
        src_path,
        title=state["title"],
        subtitle=state["subtitle"],
        insights=state["insights"],
        charts=state["charts"],
        table_filters=state["table_filters"],
        theme=state["theme"],
        accent_color=state["accent_color"],
        show_kpis=state["show_kpis"],
        show_table=state["show_table"],
        default_metric=state["default_metric"],
        default_filters=state["default_filters"],
        highlight_rules=state["highlight_rules"],
        extra_css=state["extra_css"],
        extra_js=state["extra_js"],
        workdir=workdir,
        html_filename=html_filename,
    )

    if isinstance(raw_edits, list) and raw_edits:
        for ed in raw_edits:
            if isinstance(ed, dict) and ed.get("find"):
                find_s = str(ed["find"])
                rep_s = str(ed.get("replace") or "")
                if find_s in doc:
                    doc = doc.replace(find_s, rep_s, 1)
    return doc, meta
