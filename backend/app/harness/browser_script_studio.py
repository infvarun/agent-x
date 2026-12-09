"""Agent Studio Browsing Script studio:
- Accepts plain-English raw text OR uploaded .txt, .csv, .xlsx/.xls files.
- Uses AI synthesis (+ optional lightweight live-page DOM peek) to turn casual
  non-technical instructions into crisp atomic navigation steps & Playwright code.
- Includes a completely hardened deterministic fallback parser (zero false 'navigate'
  matches on words like 'load' or 'download').
- Executes steps live in headless Playwright with smart locator fallback, real
  download handling, screenshot capture, and AI Auto-Fix on failures.
"""

from __future__ import annotations

import asyncio
import base64
import csv
from difflib import SequenceMatcher
import io
import json
import re
import time
from typing import Any
from urllib.parse import urlparse

import openpyxl

from .browser_engine import BrowserError, get_browser_engine
from .providers import get_provider_registry

VALID_ACTIONS = {
    "navigate",
    "click",
    "type",
    "wait",
    "scroll",
    "extract",
    "assert_text",
    "download",
    "screenshot",
}

_URL_RE = re.compile(r"(https?://[^\s,;\"'<>]+)", flags=re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s,;\"'<>]*)?)\b", flags=re.IGNORECASE)
_FILE_EXT_RE = re.compile(r"\b[\w.-]+\.(?:md|csv|xlsx|xls|pdf|json|txt|zip|png|jpg|html|xml)\b", flags=re.IGNORECASE)


def _normalize_action(raw: str) -> str:
    low = (raw or "").strip().lower()
    if low in VALID_ACTIONS:
        return low
    # Check download BEFORE navigate (avoid matching "load" inside "download"!)
    if re.search(r"\b(download|export|save file)\b", low):
        return "download"
    if _URL_RE.search(raw or "") or re.search(r"\b(goto|go to|navigate|visit|open url)\b", low):
        return "navigate"
    if re.search(r"\b(type|fill|enter|input)\b", low):
        return "type"
    if re.search(r"\b(wait|sleep|pause|delay|let it load)\b", low):
        return "wait"
    if re.search(r"\b(scroll|page down|page up)\b", low):
        return "scroll"
    if re.search(r"\b(screenshot|capture|snap)\b", low):
        return "screenshot"
    if re.search(r"\b(assert|verify|expect|confirm)\b", low):
        return "assert_text"
    if re.search(r"\b(extract|read|scrape|grab|copy text)\b", low):
        return "extract"
    if re.search(r"\b(click|press|tap|select|submit|look for|find|open|choose)\b", low):
        return "click"
    return "click"


def _extract_clean_target(phrase: str) -> str:
    """Pull the most likely short clickable label/filename out of a casual English sentence."""
    cleaned = phrase.strip()
    # 1. Explicit quoted text
    q = re.search(r"['\"]([^'\"]{2,80})['\"]", cleaned)
    if q:
        return q.group(1).strip()

    # 2. "look for X from/in/on ..." or "click on X from/in ..."
    m = re.search(
        r"(?:look for|find|click(?:\s+on)?|select|open|choose|press)\s+(.+?)(?:\s+(?:from|in|on|at|under|inside)\s+(?:the\s+)?(?:left|right|top|bottom|side|sidebar|menu|table|page|panel|header|footer|nav|list)\b.*$|$)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip(" .,:;\"'")
        if candidate:
            return candidate[:80]

    # 3. Standalone filename / artifact name (e.g. Free Design.md, micro-design.md)
    fm = _FILE_EXT_RE.search(cleaned)
    if fm:
        return fm.group(0).strip()

    # 4. Strip common leading verbs
    stripped = re.sub(
        r"^(?:and\s+)?(?:then\s+)?(?:click|press|tap|select|open|find|look for|choose)\s+(?:on\s+)?(?:the\s+)?",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip(" .,:;\"'")
    return (stripped or cleaned)[:80]


def _parse_freeform_line_multi(line: str, start_idx: int) -> list[dict[str, str]]:
    """Parse one plain-English line into 1 or more clean atomic steps (handles compound sentences!)."""
    cleaned = re.sub(r"^\s*(?:step\s*)?\d+[\).\:\-]\s*", "", (line or "").strip(), flags=re.IGNORECASE)
    if not cleaned:
        return []

    # Pipe-delimited structured line: Action | Target | Value | Note
    if "|" in cleaned:
        parts = [p.strip() for p in cleaned.split("|")]
        action = _normalize_action(parts[0])
        target = parts[1] if len(parts) > 1 else ""
        value = parts[2] if len(parts) > 2 else ""
        note = parts[3] if len(parts) > 3 else ""
        return [{
            "id": f"step-{start_idx}",
            "action": action,
            "target": target,
            "value": value,
            "note": note or cleaned,
        }]

    low = cleaned.lower()
    out: list[dict[str, str]] = []

    # 1. URL navigation (only when an explicit http(s) URL or 'go to domain.tld' appears)
    url_match = _URL_RE.search(cleaned)
    if url_match:
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "navigate",
            "target": url_match.group(1).rstrip(".,;)"),
            "value": "",
            "note": cleaned,
        })
        return out

    if re.match(r"^(?:go to|open|visit|navigate to)\s+", low) and _DOMAIN_RE.search(cleaned):
        dm = _DOMAIN_RE.search(cleaned)
        if dm and not dm.group(1).lower().endswith((".md", ".csv", ".xlsx", ".pdf", ".txt", ".json")):
            out.append({
                "id": f"step-{start_idx + len(out)}",
                "action": "navigate",
                "target": f"https://{dm.group(1).rstrip('.,;)')}",
                "value": "",
                "note": cleaned,
            })
            return out

    # 2. Download step (check BEFORE 'load'!)
    if re.search(r"\b(download|export|save)\b", low):
        tgt = ""
        m = re.search(r"(?:download|export)\s+(?:the\s+)?(.+)$", cleaned, flags=re.IGNORECASE)
        if m:
            cand = m.group(1).strip(" .,:;\"'")
            if cand.lower() not in ("it", "this", "that", "file", "the file"):
                tgt = cand[:80]
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "download",
            "target": tgt or "Download",
            "value": "",
            "note": cleaned,
        })
        return out

    # 3. Compound "let it load / table will load ... and look for / click X"
    has_load_wait = bool(re.search(r"\b(let it load|wait for|will load|after.*loads?)\b", low))
    has_follow_action = bool(re.search(r"\b(look for|find|click|select|open|choose|type|fill|extract|verify|check)\b", low))
    if has_load_wait:
        sec_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|second)", low)
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "wait",
            "target": "",
            "value": sec_match.group(1) if sec_match else "2",
            "note": "Wait for content to load",
        })
        if not has_follow_action:
            return out

    # 4. Type / fill input
    if re.search(r"\b(type|fill|enter|input|search for)\b", low):
        m = re.match(
            r"^(?:.*?\b)?(?:type|fill|enter|input)\s+['\"]?([^'\"]+?)['\"]?\s+(?:into|in|on)\s+(.+)$",
            cleaned,
            flags=re.IGNORECASE,
        )
        if m:
            out.append({
                "id": f"step-{start_idx + len(out)}",
                "action": "type",
                "target": m.group(2).strip(" .,:;"),
                "value": m.group(1).strip(" .,:;"),
                "note": cleaned,
            })
            return out
        ms = re.search(r"search\s+(?:for\s+)?['\"]?([^'\"]+?)['\"]?$", cleaned, flags=re.IGNORECASE)
        if ms:
            out.append({
                "id": f"step-{start_idx + len(out)}",
                "action": "type",
                "target": "Search",
                "value": ms.group(1).strip(" .,:;"),
                "note": cleaned,
            })
            return out

    # 5. Pure wait / pause
    if re.match(r"^(?:wait|pause|sleep)\b", low):
        sec_match = re.search(r"(\d+(?:\.\d+)?)", cleaned)
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "wait",
            "target": "",
            "value": sec_match.group(1) if sec_match else "2",
            "note": cleaned,
        })
        return out

    # 6. Scroll
    if re.match(r"^scroll\b", low):
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "scroll",
            "target": "up" if "up" in low else "down",
            "value": "600",
            "note": cleaned,
        })
        return out

    # 7. Screenshot
    if re.search(r"\b(screenshot|capture screen|take snap)\b", low):
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "screenshot",
            "target": "step_capture.png",
            "value": "",
            "note": cleaned,
        })
        return out

    # 8. Assert / Verify
    if re.match(r"^(?:assert|verify|expect|confirm)\b", low):
        expected = re.sub(r"^(?:assert|verify|expect|confirm)\s+(?:that\s+)?", "", cleaned, flags=re.IGNORECASE).strip(" '\"")
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "assert_text",
            "target": expected[:80],
            "value": "",
            "note": cleaned,
        })
        return out

    # 9. Extract / Read
    if re.match(r"^(?:extract|read|scrape|get table|get text|copy)\b", low):
        target = re.sub(r"^(?:extract|read|scrape|get|copy)\s+", "", cleaned, flags=re.IGNORECASE).strip(" '\"")
        out.append({
            "id": f"step-{start_idx + len(out)}",
            "action": "extract",
            "target": target[:80] if _looks_like_css(target) else "main",
            "value": "",
            "note": cleaned,
        })
        return out

    # 10. Default: click the clean extracted target (NOT the raw full sentence!)
    out.append({
        "id": f"step-{start_idx + len(out)}",
        "action": "click",
        "target": _extract_clean_target(cleaned),
        "value": "",
        "note": cleaned,
    })
    return out


def _rows_to_steps(rows: list[list[str]]) -> list[dict[str, str]]:
    clean_rows = [[(c or "").strip() for c in r] for r in rows if any((c or "").strip() for c in r)]
    if not clean_rows:
        return []

    header = [c.lower() for c in clean_rows[0]]
    has_header = len(header) >= 2 and any(
        h in {"action", "command", "type", "step_type", "target", "selector", "url", "value", "input"}
        for h in header
    )

    steps: list[dict[str, str]] = []
    if has_header:
        def _col(names: set[str]) -> int | None:
            for idx, h in enumerate(header):
                if h in names:
                    return idx
            return None

        c_act = _col({"action", "command", "type", "step_type", "operation"})
        c_tgt = _col({"target", "selector", "url", "element", "locator"})
        c_val = _col({"value", "input", "text", "data"})
        c_note = _col({"note", "description", "details", "step", "instruction"})

        for row in clean_rows[1:]:
            def _get(ci: int | None) -> str:
                return row[ci].strip() if ci is not None and ci < len(row) else ""

            raw_act = _get(c_act)
            raw_tgt = _get(c_tgt)
            raw_val = _get(c_val)
            raw_note = _get(c_note)
            if not raw_act and not raw_tgt and raw_note:
                steps.extend(_parse_freeform_line_multi(raw_note, len(steps) + 1))
            else:
                steps.append({
                    "id": f"step-{len(steps) + 1}",
                    "action": _normalize_action(raw_act or raw_note),
                    "target": raw_tgt,
                    "value": raw_val,
                    "note": raw_note,
                })
        return steps

    # Headerless rows
    for row in clean_rows:
        if len(row) == 1:
            steps.extend(_parse_freeform_line_multi(row[0], len(steps) + 1))
        else:
            steps.append({
                "id": f"step-{len(steps) + 1}",
                "action": _normalize_action(row[0]),
                "target": row[1] if len(row) > 1 else "",
                "value": row[2] if len(row) > 2 else "",
                "note": row[3] if len(row) > 3 else "",
            })
    return steps


def extract_raw_text_from_upload(filename: str, raw_bytes: bytes) -> tuple[str, list[dict[str, str]]]:
    """Extract clean readable text AND deterministic fallback steps from .txt, .csv, or .xlsx/.xls."""
    name = (filename or "steps.txt").lower()
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        rows: list[list[str]] = []
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else str(v).strip() for v in row]
            if any(vals):
                rows.append(vals)
        wb.close()
        raw_text = "\n".join(" | ".join(r) for r in rows[:50])
        return raw_text, _rows_to_steps(rows)[:40]

    text = raw_bytes.decode("utf-8", errors="replace")
    if name.endswith(".csv"):
        reader = csv.reader(io.StringIO(text))
        rows = [r for r in reader if any((c or "").strip() for c in r)]
        raw_text = "\n".join(" | ".join(c.strip() for c in r) for r in rows[:50])
        return raw_text, _rows_to_steps(rows)[:40]

    # Plain text / markdown
    lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    steps: list[dict[str, str]] = []
    for ln in lines[:40]:
        steps.extend(_parse_freeform_line_multi(ln, len(steps) + 1))
    return "\n".join(lines[:50]), steps[:40]


def parse_uploaded_browser_steps(filename: str, raw_bytes: bytes) -> list[dict[str, str]]:
    """Synchronous deterministic parser (kept for backward compatibility & tests)."""
    _, steps = extract_raw_text_from_upload(filename, raw_bytes)
    return steps


def parse_raw_text_deterministic(raw_text: str) -> list[dict[str, str]]:
    """Deterministic plain-English text -> clean atomic steps."""
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    steps: list[dict[str, str]] = []
    for ln in lines[:40]:
        steps.extend(_parse_freeform_line_multi(ln, len(steps) + 1))
    return steps[:40]


async def _collect_page_clickables(page: Any, limit: int = 400) -> list[dict[str, str]]:
    """Collect visible clickable links, buttons & menu items across the full page (not truncated at 'E')."""
    try:
        items = await page.evaluate(
            """(maxItems) => {
              const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim();
              const firstLine = (s) => {
                const lines = (s || '').split(/\\r?\\n/).map(x => x.trim()).filter(Boolean);
                return clean(lines[0] || s || '').slice(0, 64);
              };
              const seen = new Set();
              const out = [];
              for (const el of document.querySelectorAll('a, button, [role="button"], [role="menuitem"], nav li')) {
                const r = el.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                const label = firstLine(el.innerText || el.getAttribute('aria-label') || '');
                const href = (el.getAttribute('href') || '').trim();
                if (!label || label.length < 2) continue;
                const key = label.toLowerCase() + '|' + href.toLowerCase();
                if (seen.has(key)) continue;
                seen.add(key);
                out.push({ tag: el.tagName.toLowerCase(), label, href });
                if (out.length >= maxItems) break;
              }
              return out;
            }""",
            limit,
        )
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _stem_target(raw: str) -> str:
    s = re.sub(r"[-_]?design\.md$", "", (raw or "").strip(), flags=re.IGNORECASE)
    s = re.sub(r"\.(?:md|html|csv|xlsx|pdf|txt|json)$", "", s, flags=re.IGNORECASE)
    return s.strip(" -_./")


def _rank_clickable_matches(target: str, items: list[dict[str, str]], top_k: int = 4) -> list[tuple[float, dict[str, str]]]:
    """Score clickable elements by similarity to target label & stem (handles typos like 'micro-design.md' -> 'Miro')."""
    raw_low = (target or "").strip().lower()
    stem = _stem_target(raw_low).lower()
    if not raw_low:
        return []
    scored: list[tuple[float, dict[str, str]]] = []
    for it in items:
        lbl = (it.get("label") or "").strip()
        lbl_low = lbl.lower()
        href_low = (it.get("href") or "").strip().lower()
        # Extract first path segment slug from href e.g. /miro/design-md -> miro
        slug_parts = [seg for seg in href_low.strip("/").split("/") if seg and seg not in ("design-md", "docs", "app")]
        slug = slug_parts[0] if slug_parts else ""

        best = 0.0
        if raw_low == lbl_low or (stem and stem == lbl_low) or (stem and slug and stem == slug):
            best = 1.0
        else:
            if raw_low in lbl_low or (stem and len(stem) >= 3 and stem in lbl_low):
                best = max(best, 0.88)
            best = max(best, SequenceMatcher(None, raw_low, lbl_low).ratio())
            if stem and len(stem) >= 3:
                best = max(best, SequenceMatcher(None, stem, lbl_low).ratio())
                # Also compare against the first word of the label (e.g. "Miro" in "Miro AI whiteboard")
                first_word = lbl_low.split(" ")[0]
                if first_word:
                    best = max(best, SequenceMatcher(None, stem, first_word).ratio())
                if slug:
                    best = max(best, SequenceMatcher(None, stem, slug).ratio())
        if best >= 0.55:
            scored.append((best, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


async def _peek_live_dom_summary(url: str, query_hint: str = "") -> tuple[str, list[dict[str, str]]]:
    """Quick 6-second headless peek of real clickable links, buttons, inputs & relevant matches on the target URL."""
    try:
        safe_url = _safe_test_url(url)
        engine = get_browser_engine()
        browser = await engine._ensure_browser()
        context = await browser.new_context(viewport={"width": 1280, "height": 800})
        page = await context.new_page()
        try:
            await page.goto(safe_url, wait_until="domcontentloaded", timeout=7000)
            await page.wait_for_timeout(900)
            all_items = await _collect_page_clickables(page, limit=400)
            inputs = await page.evaluate(
                """() => Array.from(document.querySelectorAll('input, textarea, select'))
                  .filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
                  .map(el => ({
                    tag: el.tagName.toLowerCase(),
                    placeholder: el.getAttribute('placeholder') || '',
                    name: el.getAttribute('name') || '',
                    id: el.id || '',
                    aria: el.getAttribute('aria-label') || ''
                  })).slice(0, 15)"""
            )
            title = await page.title()

            # Combine top nav items + highest-relevance matches to any words in query_hint
            chosen: list[dict[str, str]] = list(all_items[:25])
            seen_keys = {(x["label"].lower(), x["href"].lower()) for x in chosen}
            tokens = [
                tok
                for tok in re.findall(r"[A-Za-z0-9._-]{3,}", query_hint or "")
                if tok.lower() not in {"http", "https", "www", "com", "the", "and", "for", "from", "left", "right", "side", "bar", "menu", "table", "will", "load", "look", "let", "download", "click", "open", "wait"}
            ]
            for tok in dict.fromkeys(tokens):
                for score, it in _rank_clickable_matches(tok, all_items, top_k=5):
                    if score >= 0.65:
                        k = (it["label"].lower(), it["href"].lower())
                        if k not in seen_keys:
                            seen_keys.add(k)
                            chosen.append(it)

            link_texts = [
                f"{l['label']}" + (f" ({l['href'][:45]})" if l.get("href") else "")
                for l in chosen[:60]
            ]
            summary = (
                f"LIVE PAGE SNAPSHOT ({page.url} — {title}):\n"
                f"Visible links/buttons/menu items: {json.dumps(link_texts)}\n"
                f"Visible inputs: {json.dumps(inputs)}"
            )
            return summary, all_items
        finally:
            await context.close()
    except Exception:
        return "", []


def _sanitize_ai_steps(raw_steps: Any) -> list[dict[str, str]]:
    if not isinstance(raw_steps, list):
        return []
    out: list[dict[str, str]] = []
    for idx, item in enumerate(raw_steps[:30], start=1):
        if not isinstance(item, dict):
            continue
        act = str(item.get("action") or "").strip().lower()
        if act not in VALID_ACTIONS:
            act = _normalize_action(act or str(item.get("note") or ""))
        tgt = str(item.get("target") or "").strip()
        val = str(item.get("value") or "").strip()
        note = str(item.get("note") or "").strip()
        # Guard against ever stuffing a full sentence into navigate URL
        if act == "navigate" and (" " in tgt and not tgt.startswith(("http://", "https://"))):
            um = _URL_RE.search(tgt) or _URL_RE.search(note)
            if um:
                tgt = um.group(1)
            else:
                act = "click"
                tgt = _extract_clean_target(tgt)
        out.append({
            "id": f"step-{idx}",
            "action": act,
            "target": tgt[:240],
            "value": val[:240],
            "note": note[:240],
        })
    return out


async def synthesize_browser_script(
    *,
    raw_text: str,
    fallback_steps: list[dict[str, str]],
    language: str = "python",
    script_name: str = "Agent Navigation Script",
    model: str | None = None,
    inspect_live_page: bool = True,
) -> dict[str, Any]:
    """Turn casual plain-English instructions or uploaded TXT/CSV/Excel into the best Playwright script."""
    cleaned_raw = (raw_text or "").strip()
    if not cleaned_raw and not fallback_steps:
        raise ValueError("Provide plain-English instructions or upload a file with steps.")

    # Detect starting URL so we can optionally inspect real visible DOM elements
    first_url = ""
    um = _URL_RE.search(cleaned_raw)
    if um:
        first_url = um.group(1).rstrip(".,;)")
    else:
        for st in fallback_steps:
            if st.get("action") == "navigate" and st.get("target"):
                first_url = st["target"]
                break

    dom_snapshot = ""
    dom_items: list[dict[str, str]] = []
    if inspect_live_page and first_url:
        dom_snapshot, dom_items = await _peek_live_dom_summary(first_url, query_hint=cleaned_raw)

    registry = get_provider_registry()
    if registry.default_model or model:
        sys_msg = (
            "You are a senior Playwright browser automation engineer helping a non-technical enterprise user.\n"
            "Convert the user's casual plain-English instructions (or uploaded TXT/CSV/Excel rows) into clean, "
            "minimal, reliable atomic browser steps that will ACTUALLY pass in Playwright.\n\n"
            "ALLOWED ACTIONS (strictly choose from these 9):\n"
            "- navigate: target = exact https:// URL (NEVER put a sentence in target!)\n"
            "- wait: value = seconds as string (e.g. '2'), target = ''\n"
            "- click: target = short exact visible button/link/menu text or clean CSS selector (e.g. 'Free Design.md', 'Miro', '#submit')\n"
            "- type: target = input placeholder/label/CSS selector, value = text to type\n"
            "- scroll: target = 'down' or 'up', value = pixels (e.g. '600')\n"
            "- extract: target = CSS selector like 'table, main' or 'main'\n"
            "- assert_text: target = short expected visible text on page\n"
            "- download: target = short visible download button/link text (e.g. 'Download', 'Download DESIGN.md', or CSS selector)\n"
            "- screenshot: target = filename like 'result.png'\n\n"
            "CRITICAL RULES:\n"
            "1. Split compound sentences cleanly (e.g. 'Let it load and look for Free Design.md from Left side bar menu' -> "
            "Step A: wait 2s, Step B: click 'Free Design.md').\n"
            "2. NEVER copy the whole English sentence into `target` — put ONLY the concise clickable text or selector in `target`, "
            "and put the human explanation in `note`.\n"
            "3. If LIVE PAGE SNAPSHOT is provided below, prefer the ACTUAL visible button/link/menu text from that snapshot "
            "(fixing user typos like 'micro-design.md' -> 'Miro' if the real link on the page is 'Miro' or 'miro').\n"
            "4. Preserve every user intent (never drop an explicit type, click, extract, download, or screenshot step). "
            "For 'Download it' or 'Save file', use action='download' with the real download link/button text (default 'Download').\n"
            "5. Return ONLY valid JSON with keys:\n"
            "   { \"script_name\": \"...\", \"steps\": [{\"action\":\"...\",\"target\":\"...\",\"value\":\"...\",\"note\":\"...\"}], \"summary\": \"1-line summary of improvements\" }"
        )
        user_msg = f"USER INSTRUCTIONS:\n{cleaned_raw[:4000]}"
        if dom_snapshot:
            user_msg += f"\n\n{dom_snapshot[:3500]}"

        chunks: list[str] = []

        async def _call_llm() -> str:
            async for ev in registry.stream_chat(
                model or None,
                [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_msg},
                ],
                tools=None,
            ):
                if ev.get("type") == "token":
                    chunks.append(str(ev.get("text") or ""))
            return "".join(chunks).strip()

        try:
            raw_out = await asyncio.wait_for(_call_llm(), timeout=16.0)
            m = re.search(r"\{[\s\S]*\}", raw_out)
            if m:
                parsed = json.loads(m.group(0))
                ai_steps = _sanitize_ai_steps(parsed.get("steps"))
                if ai_steps:
                    final_name = str(parsed.get("script_name") or script_name).strip()[:64] or script_name
                    code = generate_playwright_code(ai_steps, language=language, script_name=final_name)
                    return {
                        "source": "ai_dom_synthesizer" if dom_snapshot else "ai_synthesizer",
                        "script_name": final_name,
                        "steps": ai_steps,
                        "playwright_code": code,
                        "dom_inspected": bool(dom_snapshot),
                        "summary": str(parsed.get("summary") or f"Generated {len(ai_steps)} clean Playwright steps."),
                    }
        except Exception:
            pass

    # Hardened deterministic fallback (still splits compound sentences, aligns close live-DOM labels & never misclassifies 'load'/'download'!)
    steps = [dict(s) for s in (fallback_steps or parse_raw_text_deterministic(cleaned_raw))]
    matched_notes: list[str] = []
    if dom_items:
        for st in steps:
            if st.get("action") == "click" and st.get("target") and not _looks_like_css(st["target"]):
                ranked = _rank_clickable_matches(st["target"], dom_items, top_k=1)
                if ranked and ranked[0][0] >= 0.78:
                    real_label = ranked[0][1]["label"].split("\n")[0].strip()
                    if real_label.lower() != st["target"].lower():
                        matched_notes.append(f"matched '{st['target']}' → '{real_label}'")
                        st["target"] = real_label
    code = generate_playwright_code(steps, language=language, script_name=script_name)
    extra = f" ({'; '.join(matched_notes)})" if matched_notes else ""
    return {
        "source": "smart_parser",
        "script_name": script_name,
        "steps": steps,
        "playwright_code": code,
        "dom_inspected": bool(dom_snapshot),
        "summary": f"Converted plain text into {len(steps)} structured Playwright steps{extra}.",
    }


def _looks_like_css(target: str) -> bool:
    t = (target or "").strip()
    if not t:
        return False
    return t.startswith(("#", ".", "[", "//", "css=", "xpath=")) or any(ch in t for ch in (">", "=", "[", "]"))


def generate_playwright_code(
    steps: list[dict[str, Any]],
    language: str = "python",
    script_name: str = "Agent Navigation Script",
) -> str:
    """Generate clean, resilient Playwright Python or TypeScript code from visual steps."""
    lang = "typescript" if (language or "").lower() in ("ts", "typescript", "js") else "python"

    if lang == "typescript":
        lines = [
            f"// {script_name} — Generated by Optimus Agent Studio",
            "import { chromium } from 'playwright';",
            "",
            "export async function runNavigationScript() {",
            "  const browser = await chromium.launch({ headless: true });",
            "  const context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1366, height: 860 } });",
            "  const page = await context.newPage();",
            "  const extracted: Record<string, string> = {};",
            "  const downloads: string[] = [];",
            "  try {",
        ]
        for idx, s in enumerate(steps, start=1):
            act = _normalize_action(str(s.get("action") or ""))
            tgt = str(s.get("target") or "").strip()
            val = str(s.get("value") or "").strip()
            note = str(s.get("note") or "").strip()
            if note:
                lines.append(f"    // Step {idx}: {note}")
            if act == "navigate":
                url = tgt if tgt.startswith(("http://", "https://")) else f"https://{tgt}"
                lines.append(f"    await page.goto({json.dumps(url)}, {{ waitUntil: 'domcontentloaded', timeout: 15000 }});")
            elif act == "click":
                if _looks_like_css(tgt):
                    lines.append(f"    await page.locator({json.dumps(tgt)}).first().click({{ timeout: 10000 }});")
                else:
                    lines.append(f"    await page.getByText({json.dumps(tgt)}, {{ exact: false }}).first().click({{ timeout: 10000 }});")
            elif act == "download":
                loc = (
                    f"page.locator({json.dumps(tgt)}).first()"
                    if _looks_like_css(tgt)
                    else f"page.getByRole('link', {{ name: {json.dumps(tgt or 'Download')} }}).or(page.getByRole('button', {{ name: {json.dumps(tgt or 'Download')} }})).or(page.getByText({json.dumps(tgt or 'Download')}, {{ exact: false }})).first()"
                )
                lines.append("    const [dl] = await Promise.all([")
                lines.append("      page.waitForEvent('download', { timeout: 10000 }).catch(() => null),")
                lines.append(f"      {loc}.click({{ timeout: 10000 }}),")
                lines.append("    ]);")
                lines.append("    if (dl) { await dl.saveAs(dl.suggestedFilename()); downloads.push(dl.suggestedFilename()); }")
            elif act == "type":
                if _looks_like_css(tgt):
                    lines.append(f"    await page.locator({json.dumps(tgt)}).first().fill({json.dumps(val)});")
                else:
                    lines.append(f"    await page.getByPlaceholder({json.dumps(tgt)}).or(page.getByLabel({json.dumps(tgt)})).first().fill({json.dumps(val)});")
            elif act == "wait":
                ms = int(max(0.2, min(float(val or 2), 15.0)) * 1000)
                lines.append(f"    await page.waitForTimeout({ms});")
            elif act == "scroll":
                dy = -abs(int(float(val or 600))) if tgt.lower() == "up" else abs(int(float(val or 600)))
                lines.append(f"    await page.mouse.wheel(0, {dy});")
            elif act == "extract":
                loc = tgt if _looks_like_css(tgt) else "main, body"
                lines.append(f"    extracted['step_{idx}'] = await page.locator({json.dumps(loc)}).first().innerText();")
            elif act == "assert_text":
                lines.append(f"    await page.getByText({json.dumps(tgt)}, {{ exact: false }}).first().waitFor({{ state: 'visible', timeout: 10000 }});")
            elif act == "screenshot":
                fname = tgt or f"step_{idx}.png"
                lines.append(f"    await page.screenshot({{ path: {json.dumps(fname)}, fullPage: false }});")
        lines.extend([
            "    return { ok: true, url: page.url(), extracted, downloads };",
            "  } finally {",
            "    await browser.close();",
            "  }",
            "}",
        ])
        return "\n".join(lines)

    # Default: Python async_playwright
    lines = [
        f'"""{script_name} — Generated by Optimus Agent Studio."""',
        "import asyncio",
        "from playwright.async_api import async_playwright",
        "",
        "",
        "async def run_navigation_script() -> dict:",
        "    extracted: dict[str, str] = {}",
        "    downloads: list[str] = []",
        "    async with async_playwright() as p:",
        "        browser = await p.chromium.launch(headless=True)",
        "        context = await browser.new_context(accept_downloads=True, viewport={'width': 1366, 'height': 860})",
        "        page = await context.new_page()",
        "        try:",
    ]
    for idx, s in enumerate(steps, start=1):
        act = _normalize_action(str(s.get("action") or ""))
        tgt = str(s.get("target") or "").strip()
        val = str(s.get("value") or "").strip()
        note = str(s.get("note") or "").strip()
        if note:
            lines.append(f"            # Step {idx}: {note}")
        if act == "navigate":
            url = tgt if tgt.startswith(("http://", "https://")) else f"https://{tgt}"
            lines.append(f"            await page.goto({url!r}, wait_until='domcontentloaded', timeout=15000)")
        elif act == "click":
            if _looks_like_css(tgt):
                lines.append(f"            await page.locator({tgt!r}).first.click(timeout=10000)")
            else:
                lines.append(
                    f"            await page.get_by_role('link', name={tgt!r}).or_(page.get_by_role('button', name={tgt!r})).or_(page.get_by_text({tgt!r}, exact=False)).first.click(timeout=10000)"
                )
        elif act == "download":
            dl_tgt = tgt or "Download"
            loc = (
                f"page.locator({dl_tgt!r}).first"
                if _looks_like_css(dl_tgt)
                else f"page.get_by_role('link', name={dl_tgt!r}).or_(page.get_by_role('button', name={dl_tgt!r})).or_(page.get_by_text({dl_tgt!r}, exact=False)).first"
            )
            lines.append("            try:")
            lines.append("                async with page.expect_download(timeout=10000) as dl_info:")
            lines.append(f"                    await {loc}.click(timeout=10000)")
            lines.append("                dl = await dl_info.value")
            lines.append("                await dl.save_as(dl.suggested_filename)")
            lines.append("                downloads.append(dl.suggested_filename)")
            lines.append("            except Exception:")
            lines.append(f"                await {loc}.click(timeout=10000)")
        elif act == "type":
            if _looks_like_css(tgt):
                lines.append(f"            await page.locator({tgt!r}).first.fill({val!r})")
            else:
                lines.append(f"            await page.get_by_placeholder({tgt!r}).or_(page.get_by_label({tgt!r})).first.fill({val!r})")
        elif act == "wait":
            ms = int(max(0.2, min(float(val or 2), 15.0)) * 1000)
            lines.append(f"            await page.wait_for_timeout({ms})")
        elif act == "scroll":
            dy = -abs(int(float(val or 600))) if tgt.lower() == "up" else abs(int(float(val or 600)))
            lines.append(f"            await page.mouse.wheel(0, {dy})")
        elif act == "extract":
            loc = tgt if _looks_like_css(tgt) else "main, body"
            lines.append(f"            extracted['step_{idx}'] = (await page.locator({loc!r}).first.inner_text())[:2000]")
        elif act == "assert_text":
            lines.append(f"            await page.get_by_text({tgt!r}, exact=False).first.wait_for(state='visible', timeout=10000)")
        elif act == "screenshot":
            fname = tgt or f"step_{idx}.png"
            lines.append(f"            await page.screenshot(path={fname!r}, full_page=False)")
    lines.extend([
        "            return {'ok': True, 'url': page.url, 'extracted': extracted, 'downloads': downloads}",
        "        finally:",
        "            await browser.close()",
        "",
        "",
        "if __name__ == '__main__':",
        "    print(asyncio.run(run_navigation_script()))",
    ])
    return "\n".join(lines)


def _safe_test_url(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        raise BrowserError("Navigate step requires a URL.")
    if " " in cleaned and not cleaned.startswith(("http://", "https://")):
        raise BrowserError(f"'{cleaned[:60]}' is not a valid URL. Change this step's action to Click or Wait.")
    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BrowserError(f"Invalid URL: {raw}")
    return cleaned


async def _click_first_visible(base_loc: Any, timeout: int = 2500) -> bool:
    """Click the first actually-visible element matching `base_loc` (skips hidden mobile/drawer duplicates)."""
    try:
        cnt = min(await base_loc.count(), 12)
    except Exception:
        return False
    for i in range(cnt):
        el = base_loc.nth(i)
        try:
            if not await el.is_visible():
                continue
            await el.scroll_into_view_if_needed(timeout=1800)
            await el.click(timeout=timeout)
            return True
        except Exception:
            continue
    return False


async def _smart_click(page: Any, target: str, timeout: int = 6000) -> tuple[str, str | None, list[str]]:
    """Try CSS selector, accessible link/button role, visible text, and live-DOM fuzzy fallback.
    Always targets the first VISIBLE matching node (avoiding hidden responsive duplicates).
    Returns (matched_label, fuzzy_suggestion_if_different, close_alternatives).
    """
    t = (target or "").strip()
    if not t:
        raise BrowserError("Click step needs a CSS selector or visible button/link text.")
    if _looks_like_css(t):
        if await _click_first_visible(page.locator(t), timeout=timeout):
            return t, None, []
        loc = page.locator(t).first
        await loc.scroll_into_view_if_needed(timeout=min(timeout, 3000))
        await loc.click(timeout=timeout)
        return t, None, []

    candidates = [t]
    stem = _stem_target(t)
    if stem and stem.lower() != t.lower() and len(stem) >= 3:
        candidates.append(stem)

    for cand in candidates:
        for base_loc in (
            page.get_by_role("button", name=cand),
            page.get_by_role("link", name=cand),
            page.get_by_text(cand, exact=True),
            page.get_by_text(cand, exact=False),
        ):
            if await _click_first_visible(base_loc, timeout=min(timeout, 2500)):
                return cand, (cand if cand.lower() != t.lower() else None), []

    # Live DOM fuzzy match (handles minor typos like 'micro-design.md' -> 'Miro')
    live_items = await _collect_page_clickables(page, limit=400)
    ranked = _rank_clickable_matches(t, live_items, top_k=3)
    alternatives = [it["label"] for _, it in ranked]
    if ranked and ranked[0][0] >= 0.78:
        best_item = ranked[0][1]
        best_label = best_item["label"]
        best_href = best_item.get("href") or ""
        base_loc = (
            page.locator(f'a[href="{best_href}"]')
            if best_href and not best_href.startswith("javascript:")
            else page.get_by_text(best_label, exact=False)
        )
        if await _click_first_visible(base_loc, timeout=3500):
            return best_label, best_label, alternatives

    alt_note = f" Closest visible elements: {', '.join(repr(a) for a in alternatives)}." if alternatives else ""
    raise BrowserError(f"Could not find clickable element matching {t!r}.{alt_note}")


async def run_browser_script_test(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute visual browsing steps inside an isolated headless Playwright context and return step traces + screenshot."""
    if not steps:
        return {
            "ok": False,
            "total_ms": 0,
            "final_url": "",
            "page_title": "",
            "results": [],
            "screenshot_data_url": None,
            "refinement_hints": ["Add at least one Navigate step before running a test."],
        }

    engine = get_browser_engine()
    browser = await engine._ensure_browser()
    context = await browser.new_context(accept_downloads=True, viewport={"width": 1280, "height": 800})
    page = await context.new_page()

    t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    hints: list[str] = []
    suggestions: list[dict[str, Any]] = []
    all_ok = True
    screenshot_data_url: str | None = None

    try:
        for idx, step in enumerate(steps[:25], start=1):
            act = _normalize_action(str(step.get("action") or ""))
            tgt = str(step.get("target") or "").strip()
            val = str(step.get("value") or "").strip()
            st = time.perf_counter()
            if not all_ok:
                results.append({
                    "step_index": idx,
                    "action": act,
                    "target": tgt,
                    "status": "skipped",
                    "duration_ms": 0,
                    "detail": "Skipped because an earlier step failed.",
                })
                continue

            try:
                extracted_preview = ""
                detail = ""
                if act == "navigate":
                    url = _safe_test_url(tgt)
                    resp = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    code = resp.status if resp else 200
                    detail = f"Loaded {page.url} (HTTP {code})"
                elif act == "click":
                    matched, suggested, _ = await _smart_click(page, tgt, timeout=6000)
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=2500)
                    except Exception:
                        pass
                    await page.wait_for_timeout(800)
                    if suggested and suggested.lower() != tgt.lower():
                        detail = f"Clicked closest match {matched!r} (for {tgt!r})"
                        suggestions.append({"step_index": idx, "suggested_target": suggested, "reason": f"Matched live element '{suggested}'"})
                    else:
                        detail = f"Clicked {matched!r}"
                elif act == "download":
                    dl_tgt = tgt or "Download"
                    try:
                        async with page.expect_download(timeout=6000) as dl_info:
                            matched, suggested, _ = await _smart_click(page, dl_tgt, timeout=5000)
                        dl = await dl_info.value
                        detail = f"Downloaded '{dl.suggested_filename}' via {matched!r}"
                    except Exception:
                        # Fallback: click Download / Copy / Raw link even if it navigates or copies rather than browser download event
                        matched, suggested, _ = await _smart_click(page, dl_tgt, timeout=5000)
                        await page.wait_for_timeout(350)
                        detail = f"Triggered download action {matched!r}"
                    if suggested and suggested.lower() != dl_tgt.lower():
                        suggestions.append({"step_index": idx, "suggested_target": suggested, "reason": f"Matched download button '{suggested}'"})
                elif act == "type":
                    if not tgt:
                        raise BrowserError("Type step needs an input CSS selector, placeholder, or label.")
                    loc = (
                        page.locator(tgt).first
                        if _looks_like_css(tgt)
                        else page.get_by_placeholder(tgt).or_(page.get_by_label(tgt)).first
                    )
                    await loc.fill(val, timeout=8000)
                    detail = f"Filled {tgt!r}"
                elif act == "wait":
                    secs = max(0.1, min(float(val or 1.5), 10.0))
                    await page.wait_for_timeout(int(secs * 1000))
                    detail = f"Waited {secs:.1f}s"
                elif act == "scroll":
                    dy = -abs(int(float(val or 600))) if tgt.lower() == "up" else abs(int(float(val or 600)))
                    await page.mouse.wheel(0, dy)
                    await page.wait_for_timeout(200)
                    detail = f"Scrolled {'up' if dy < 0 else 'down'} {abs(dy)}px"
                elif act == "extract":
                    loc_str = tgt if _looks_like_css(tgt) else "main, body"
                    txt = (await page.locator(loc_str).first.inner_text(timeout=6000)).strip()
                    extracted_preview = re.sub(r"\s+", " ", txt)[:420]
                    detail = f"Extracted {len(txt)} chars from {loc_str}"
                elif act == "assert_text":
                    if not tgt:
                        raise BrowserError("Assert step needs expected visible text.")
                    await page.get_by_text(tgt, exact=False).first.wait_for(state="visible", timeout=8000)
                    detail = f"Verified visible text {tgt!r}"
                elif act == "screenshot":
                    png = await page.screenshot(type="png", full_page=False)
                    screenshot_data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
                    detail = "Captured viewport screenshot"

                results.append({
                    "step_index": idx,
                    "action": act,
                    "target": tgt,
                    "status": "passed",
                    "duration_ms": int((time.perf_counter() - st) * 1000),
                    "detail": detail,
                    "extracted_preview": extracted_preview,
                })
            except Exception as exc:
                all_ok = False
                err_msg = str(exc).splitlines()[0][:240]
                results.append({
                    "step_index": idx,
                    "action": act,
                    "target": tgt,
                    "status": "failed",
                    "duration_ms": int((time.perf_counter() - st) * 1000),
                    "detail": err_msg,
                })
                if act in ("click", "type", "download"):
                    hints.append(
                        f"Step {idx} ({act} {tgt!r}) missed the element — click 'Auto-Fix with AI' below or verify the exact visible label on the page."
                    )
                elif act == "navigate":
                    hints.append(
                        f"Step {idx} could not load {tgt!r} — make sure this step has a valid https:// URL."
                    )
                else:
                    hints.append(f"Step {idx} ({act}) failed: {err_msg}")

        if screenshot_data_url is None and page.url and page.url != "about:blank":
            try:
                png = await page.screenshot(type="png", full_page=False)
                screenshot_data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
            except Exception:
                pass

        title = ""
        try:
            title = await page.title()
        except Exception:
            pass

        return {
            "ok": all_ok,
            "total_ms": int((time.perf_counter() - t0) * 1000),
            "final_url": page.url or "",
            "page_title": title,
            "results": results,
            "screenshot_data_url": screenshot_data_url,
            "refinement_hints": hints,
            "suggestions": suggestions,
        }
    finally:
        try:
            await context.close()
        except Exception:
            pass
