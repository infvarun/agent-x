"""Antigravity-style Browser Use Engine powered by Playwright (Chrome / Chromium).

Maintains isolated per-conversation browser sessions so Prime in Agent mode can
navigate URLs, click buttons/links, type into forms, inspect DOM & console errors,
and capture live PNG screenshots saved directly into the session file store.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlmodel import Session

from .file_store import conv_dir, sanitize_filename, save_bytes_file
from .vision_qa import run_vision_critique


class BrowserError(RuntimeError):
    pass


def _resolve_local_session_file(conversation_id: int, raw: str) -> Path | None:
    """Resolve a session HTML filename or session:// / file:// reference inside conv_dir."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith(("http://", "https://")):
        return None
    if cleaned.startswith("session://"):
        cleaned = cleaned[len("session://"):].lstrip("/")
    elif cleaned.startswith("file://"):
        parsed = urlparse(cleaned)
        cand = Path(parsed.path).resolve()
        jail = conv_dir(conversation_id).resolve()
        try:
            cand.relative_to(jail)
        except ValueError as exc:
            raise BrowserError("Access denied: browser can only open HTML files inside this session's sandbox folder.") from exc
        if not cand.exists() or not cand.is_file():
            raise BrowserError(f"Session file '{cand.name}' does not exist yet.")
        return cand
    # Bare filename like "dashboard.html"
    if "://" not in cleaned and not cleaned.startswith("/"):
        safe = sanitize_filename(cleaned)
        cand = (conv_dir(conversation_id) / safe).resolve()
        if cand.exists() and cand.is_file():
            return cand
        # If it looks like an HTML filename that wasn't created yet, return clear error
        if safe.lower().endswith((".html", ".htm")):
            raise BrowserError(f"Session file '{safe}' was not found. Write it with `write_session_file` first.")
    return None


def _validate_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        raise BrowserError("URL is required.")
    if not cleaned.startswith(("http://", "https://")):
        cleaned = "https://" + cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise BrowserError(f"Unsupported URL: {url}")
    return cleaned


@dataclass
class _TabState:
    context: Any
    page: Any
    local_only: bool = False
    step: int = 0
    console_errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    last_used: float = field(default_factory=time.time)


class BrowserEngine:
    """Lazy Playwright Chromium/Chrome controller with per-conversation isolation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._playwright: Any = None
        self._browser: Any = None
        self._tabs: dict[int, _TabState] = {}

    async def _ensure_browser(self) -> Any:
        cur_loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not cur_loop:
            self._playwright = None
            self._browser = None
            self._tabs.clear()
        self._loop = cur_loop
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        from playwright.async_api import async_playwright

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        # Prefer installed Google Chrome on macOS/Enterprise hosts; fall back to bundled Chromium.
        for launch_kwargs in (
            {"channel": "chrome", "headless": True},
            {"headless": True},
        ):
            try:
                self._browser = await self._playwright.chromium.launch(**launch_kwargs)
                return self._browser
            except Exception:
                continue
        raise BrowserError(
            "Could not launch Chrome or Chromium. Install Google Chrome or run `uv run playwright install chromium`."
        )

    async def _get_tab(self, conversation_id: int, *, local_only: bool = False) -> _TabState:
        cur_loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not cur_loop:
            self._lock = asyncio.Lock()
            self._playwright = None
            self._browser = None
            self._tabs.clear()
            self._loop = cur_loop
        async with self._lock:
            existing = self._tabs.get(conversation_id)
            if existing is not None:
                try:
                    if not existing.page.is_closed() and (not local_only or existing.local_only):
                        existing.last_used = time.time()
                        return existing
                except Exception:
                    pass
                try:
                    await existing.context.close()
                except Exception:
                    pass
                self._tabs.pop(conversation_id, None)

            browser = await self._ensure_browser()
            context = await browser.new_context(viewport={"width": 1280, "height": 800})
            page = await context.new_page()
            state = _TabState(context=context, page=page, local_only=local_only)

            if local_only:
                # Hard network kill-switch: block ALL http/https/ws requests (external & intranet)
                async def _block_network(route: Any) -> None:
                    req_url = route.request.url or ""
                    if req_url.startswith(("file://", "data:", "blob:", "about:")):
                        await route.continue_()
                    else:
                        state.failed_requests.append(f"Blocked external/intranet request: {req_url[:120]}")
                        await route.abort("blockedbyclient")

                await page.route("**/*", _block_network)

            page.on(
                "console",
                lambda msg: state.console_errors.append(msg.text[:240])
                if msg.type == "error"
                else None,
            )
            page.on(
                "pageerror",
                lambda exc: state.console_errors.append(f"Uncaught error: {str(exc)[:220]}"),
            )
            page.on(
                "response",
                lambda resp: state.failed_requests.append(f"HTTP {resp.status} {resp.url[:140]}")
                if resp.status >= 400
                else None,
            )
            self._tabs[conversation_id] = state
            return state

    async def _snapshot(
        self,
        session: Session,
        conversation_id: int,
        tab: _TabState,
        label: str,
        full_page: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab.step += 1
        page = tab.page
        title = ""
        try:
            title = await page.title()
        except Exception:
            pass
        url = page.url

        png = await page.screenshot(type="png", full_page=full_page)
        filename = f"browser_step_{tab.step:02d}.png"
        desc = f"Browser step {tab.step}: {label} ({title or url})"
        saved_file = save_bytes_file(session, conversation_id, filename, png, description=desc, source="browser")

        dom_info = await page.evaluate(
            """() => {
              const mainRoot = document.querySelector("main, [role='main'], #main, .main") || document.body;
              const rawMain = (mainRoot?.innerText || document.body?.innerText || "").replace(/\\s+/g, " ").trim();
              const text = rawMain.slice(0, 3000);

              // Collect interactive elements, prioritizing <main> content BEFORE global header nav
              const seenKeys = new Set();
              const mainItems = [];
              const otherItems = [];
              const nodes = document.querySelectorAll("a, button, input, select, textarea, [role='button'], [role='tab']");
              for (const el of nodes) {
                const rect = el.getBoundingClientRect();
                if (rect.width < 4 || rect.height < 4) continue;
                const tag = el.tagName.toLowerCase();
                const label = (
                  el.getAttribute("aria-label") ||
                  el.getAttribute("placeholder") ||
                  el.innerText ||
                  el.value ||
                  ""
                ).replace(/\\s+/g, " ").trim().slice(0, 80);
                if (!label && tag !== "input") continue;
                const href = tag === "a" ? (el.href || "") : "";
                const key = tag + "|" + label.toLowerCase() + "|" + href;
                if (seenKeys.has(key)) continue;
                seenKeys.add(key);
                const item = { tag, label, id: el.id || "" };
                if (href) item.href = href;
                const inNav = Boolean(el.closest("nav, header, footer, [role='navigation']"));
                if (!inNav) {
                  if (mainItems.length < 14) mainItems.push(item);
                } else if (otherItems.length < 6) {
                  otherItems.push(item);
                }
              }
              const interactive = [...mainItems, ...otherItems].slice(0, 18);

              // Auto-extract structured currency-priced items/cards (sorted cheapest-first)
              const priceRe = /(?:US)?\\$\\s*(\\d{1,3}(?:,\\d{3})*(?:\\.\\d{2})?)/i;
              const priceMap = new Map();
              const cardSelectors = "article, li, [class*='tile'], [class*='card'], [class*='product'], [class*='item'], section div";
              const candidates = (mainRoot || document.body).querySelectorAll(cardSelectors);
              for (const el of candidates) {
                const txt = (el.innerText || "").replace(/\\s+/g, " ").trim();
                if (!txt || txt.length < 5 || txt.length > 360) continue;
                const m = txt.match(priceRe);
                if (!m) continue;
                const val = parseFloat(m[1].replace(/,/g, ""));
                if (!Number.isFinite(val) || val <= 0) continue;
                // Prefer compact leaf/card elements over huge wrappers
                const heading = el.querySelector("h1, h2, h3, h4, a, [class*='title'], [class*='name']");
                const title = (heading?.innerText || txt.slice(0, 95)).replace(/\\s+/g, " ").trim().slice(0, 95);
                const link = el.querySelector("a[href]") || el.closest("a[href]");
                const href = link?.href || "";
                const pKey = title.toLowerCase() + "|" + val;
                if (!priceMap.has(pKey)) {
                  priceMap.set(pKey, {
                    title,
                    price_text: m[0].replace(/\\s+/g, ""),
                    price_value: val,
                    href,
                  });
                }
                if (priceMap.size >= 40) break;
              }
              const prices = Array.from(priceMap.values())
                .sort((a, b) => a.price_value - b.price_value)
                .slice(0, 10);

              return { text, interactive, prices };
            }"""
        )

        result = {
            "url": url,
            "title": title,
            "step": tab.step,
            "screenshot_file": saved_file["filename"],
            "screenshot_url": saved_file["preview_url"],
            "console_errors": tab.console_errors[-5:],
            "failed_requests": tab.failed_requests[-5:],
            "interactive_elements": dom_info.get("interactive", [])[:18],
            "prices_detected": dom_info.get("prices", [])[:10],
            "visible_text_excerpt": dom_info.get("text", "")[:1000],
        }
        artifact = {
            "kind": "browser_frame",
            "title": f"Browser · {title or url}",
            "data": {
                "step": tab.step,
                "label": label,
                "url": url,
                "title": title,
                "file": saved_file,
                "console_errors": tab.console_errors[-5:],
                "failed_requests": tab.failed_requests[-5:],
            },
        }
        return result, artifact

    async def _run_visual_audit(self, page: Any, slide_num: int | None = None) -> list[dict[str, Any]]:
        """Inspect rendered DOM & SVG layout for overflow, overlap, missing connectors, border issues, noise, contrast, and broken animations."""
        try:
            issues = await page.evaluate(
                """(slideNum) => {
                  const issues = [];
                  const pushIssue = (type, detail, suggestion) => {
                    issues.push({
                      type,
                      slide: slideNum || 1,
                      detail: String(detail || "").slice(0, 220),
                      suggestion: String(suggestion || "").slice(0, 200),
                    });
                  };

                  const isVisible = (el) => {
                    if (!el) return false;
                    const cs = getComputedStyle(el);
                    if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) < 0.05) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0.5 && r.height > 0.5;
                  };

                  // 1. Visual noise: hidden slides using visibility:hidden instead of display:none with filters/backdrop
                  document.querySelectorAll(".slide").forEach((sl, sidx) => {
                    const cs = getComputedStyle(sl);
                    if (cs.visibility === "hidden" && cs.display !== "none") {
                      if (sl.querySelector("filter, [filter]") || (cs.backdropFilter && cs.backdropFilter !== "none")) {
                        pushIssue(
                          "visual_noise",
                          `Inactive slide ${sidx + 1} uses visibility:hidden while keeping display!='none', leaking SVG/backdrop filters.`,
                          "Use display:none on inactive .slide elements and display:flex only on .slide.is-active/.is-exiting."
                        );
                      }
                    }
                  });

                  // Active view root (for presentations, scope to active slide; otherwise document.body)
                  const activeSlide = document.querySelector(".slide.is-active") ||
                    Array.from(document.querySelectorAll(".slide")).find((s) => {
                      const cs = getComputedStyle(s);
                      return cs.display !== "none" && cs.visibility !== "hidden" && parseFloat(cs.opacity) > 0.3;
                    });
                  const scope = activeSlide || document.body;

                  // 2. Missing or invisible SVG connectors (e.g., objectBoundingBox gradient on horizontal/vertical path)
                  scope.querySelectorAll("svg").forEach((svg) => {
                    if (!isVisible(svg)) return;
                    const paths = svg.querySelectorAll("path.flow-edge-path, path[stroke^='url('], line[stroke^='url(']");
                    paths.forEach((pEl, pi) => {
                      const cs = getComputedStyle(pEl);
                      if (cs.display === "none" || cs.visibility === "hidden") return;
                      if (cs.stroke === "none" || parseFloat(cs.opacity) === 0 || parseFloat(cs.strokeOpacity) === 0) {
                        pushIssue(
                          "missing_connector",
                          `SVG connector #${pi + 1} has stroke='none' or opacity 0 and is invisible.`,
                          "Give SVG paths explicit visible stroke width and opacity."
                        );
                        return;
                      }
                      const rawStroke = pEl.getAttribute("stroke") || "";
                      const m = rawStroke.match(/^url\\(#([^)]+)\\)/);
                      if (m && typeof pEl.getBBox === "function") {
                        const bb = pEl.getBBox();
                        const grad = svg.querySelector(`[id="${CSS.escape(m[1])}"]`) || document.getElementById(m[1]);
                        if (grad && (grad.getAttribute("gradientUnits") || "") !== "userSpaceOnUse" && (bb.width < 2 || bb.height < 2)) {
                          pushIssue(
                            "missing_connector",
                            `Flat horizontal/vertical SVG connector '${m[1]}' uses default objectBoundingBox gradient, making it transparent.`,
                            "Set gradientUnits='userSpaceOnUse' with explicit SVG coordinates on linearGradient."
                          );
                        }
                      }
                      if (typeof pEl.getTotalLength === "function") {
                        const len = pEl.getTotalLength();
                        if (len < 4) {
                          pushIssue("missing_connector", `SVG connector #${pi + 1} has near-zero length (${len.toFixed(1)}).`, "Space connected nodes apart cleanly.");
                        } else {
                          const dashOff = parseFloat(cs.strokeDashoffset || "0");
                          const dashArr = parseFloat((cs.strokeDasharray || "").split(/[,\\s]+/)[0] || "0");
                          if (dashArr > 10 && Math.abs(dashOff) >= len * 0.85) {
                            pushIssue(
                              "animation_issue",
                              `Animated SVG connector did not finish drawing (dashoffset=${dashOff.toFixed(0)} / len=${len.toFixed(0)}).`,
                              "Verify GSAP draws .flow-edge-path strokeDashoffset to 0 on slide entry."
                            );
                          }
                        }
                      }
                    });
                  });

                  // 3 & 4. SVG node checks: border distortion (unclipped accent bar) + text overflow (via BBox!)
                  const nodeBoxes = [];
                  scope.querySelectorAll(".flow-node, svg g").forEach((g) => {
                    if (!isVisible(g)) return;
                    const rects = Array.from(g.querySelectorAll(":scope > rect, :scope > g > rect"));
                    if (!rects.length) return;
                    let cardRect = null;
                    let maxArea = 0;
                    for (const r of rects) {
                      if (typeof r.getBBox !== "function") continue;
                      const bb = r.getBBox();
                      const area = bb.width * bb.height;
                      if (bb.width >= 60 && bb.height >= 28 && area > maxArea) {
                        maxArea = area;
                        cardRect = r;
                      }
                    }
                    if (!cardRect) return;
                    const cbb = cardRect.getBBox();
                    const cr = cardRect.getBoundingClientRect();
                    if (g.classList.contains("flow-node") && cr.width > 0) {
                      nodeBoxes.push({ el: g, rect: cr, label: (g.textContent || "").trim().slice(0, 40) });
                    }

                    // 3a. Border distortion check: top/bottom accent bar >=40px wide, <=10px tall outside clipPath on rounded card
                    const rx = parseFloat(cardRect.getAttribute("rx") || "0");
                    if (rx >= 6) {
                      for (const r of rects) {
                        if (r === cardRect || typeof r.getBBox !== "function") continue;
                        const sbb = r.getBBox();
                        const nearTopOrBottom = Math.abs(sbb.y - cbb.y) <= 2.5 || Math.abs((sbb.y + sbb.height) - (cbb.y + cbb.height)) <= 2.5;
                        const clipped = Boolean(r.closest("[clip-path]"));
                        if (sbb.height > 0 && sbb.height <= 10 && sbb.width >= cbb.width * 0.6 && nearTopOrBottom && !clipped) {
                          pushIssue(
                            "border_distortion",
                            `SVG card stripe bar protrudes outside rounded border corners (rx=${rx}) without clipPath.`,
                            "Wrap card background and top stripe inside an SVG <clipPath> matching the card rx radius."
                          );
                        }
                      }
                    }

                    // 3b. SVG text overflow check (getBBox measures true unclipped glyph bounds!)
                    g.querySelectorAll("text").forEach((tEl) => {
                      const txt = (tEl.textContent || "").trim();
                      if (!txt || typeof tEl.getBBox !== "function") return;
                      const tbb = tEl.getBBox();
                      if (tbb.width <= 0 || tbb.height <= 0) return;
                      if (tbb.x + tbb.width > cbb.x + cbb.width + 2 || tbb.x < cbb.x - 2 || tbb.y + tbb.height > cbb.y + cbb.height + 2) {
                        pushIssue(
                          "text_overflow",
                          `SVG text '${txt.slice(0, 42)}' overflows node box width/height (${Math.round(tbb.width)}px in ${Math.round(cbb.width)}px card).`,
                          "Wrap SVG text across multiple <tspan> lines inside generous card dimensions."
                        );
                      }
                    });
                  });

                  // 4. Pairwise node overlap + edge label collisions + HTML card overflow/overlap
                  for (let i = 0; i < nodeBoxes.length; i++) {
                    for (let j = i + 1; j < nodeBoxes.length; j++) {
                      const a = nodeBoxes[i].rect, b = nodeBoxes[j].rect;
                      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                      if (ox > 4 && oy > 4) {
                        pushIssue(
                          "overlap",
                          `Diagram nodes overlap by ${Math.round(ox)}x${Math.round(oy)}px ('${nodeBoxes[i].label}' & '${nodeBoxes[j].label}').`,
                          "Increase spacing or reduce node width/height in SVG layout coordinates."
                        );
                      }
                    }
                  }
                  scope.querySelectorAll(".flow-edge-label").forEach((lbl) => {
                    if (!isVisible(lbl)) return;
                    const lr = lbl.getBoundingClientRect();
                    for (const nb of nodeBoxes) {
                      const ox = Math.min(lr.right, nb.rect.right) - Math.max(lr.left, nb.rect.left);
                      const oy = Math.min(lr.bottom, nb.rect.bottom) - Math.max(lr.top, nb.rect.top);
                      if (ox > 3 && oy > 3) {
                        pushIssue(
                          "overlap",
                          `Connector label '${(lbl.textContent || "").trim()}' overlaps node '${nb.label}'.`,
                          "Offset horizontal connector labels above the path or widen node spacing."
                        );
                      }
                    }
                  });
                  scope.querySelectorAll(".kpi-card, .bullet-card, .meta-pill, .diagram-cap").forEach((card) => {
                    if (!isVisible(card)) return;
                    if (card.scrollWidth > card.clientWidth + 6 || card.scrollHeight > card.clientHeight + 6) {
                      pushIssue(
                        "text_overflow",
                        `HTML card '${(card.innerText || "").trim().slice(0, 40)}' overflows its container (${card.scrollWidth}x${card.scrollHeight} vs ${card.clientWidth}x${card.clientHeight}).`,
                        "Allow clean text wrapping and responsive height."
                      );
                    }
                  });

                  // 5. Animation / flow-packet sanity
                  scope.querySelectorAll(".flow-packet").forEach((pkt) => {
                    const cx = parseFloat(pkt.getAttribute("cx") || "0");
                    const cy = parseFloat(pkt.getAttribute("cy") || "0");
                    const op = parseFloat(getComputedStyle(pkt).opacity || "1");
                    if (op > 0.05 && cx <= 1 && cy <= 1) {
                      pushIssue(
                        "animation_issue",
                        "Animated data packet is visible at (0,0) instead of along its connector path.",
                        "Initialize cx/cy at the path start coordinate and animate along getPointAtLength()."
                      );
                    }
                  });
                  if (activeSlide && parseFloat(getComputedStyle(activeSlide).opacity || "1") < 0.85) {
                    pushIssue(
                      "animation_issue",
                      "Active slide did not complete entrance fade-in.",
                      "Ensure GSAP timeline completes cleanly without stuck opacity."
                    );
                  }

                  // 6. WCAG color contrast check for visible titles, eyebrows, badges, KPIs
                  const parseRgb = (str) => {
                    const m = String(str || "").match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
                    if (!m) return null;
                    return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10), m[4] !== undefined ? parseFloat(m[4]) : 1];
                  };
                  const relLum = ([r, g, b]) => {
                    const f = (c) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4); };
                    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
                  };
                  const resolveBg = (el) => {
                    // Check SVG node sibling card fill first
                    const nodeGrp = el.closest && el.closest(".flow-node, g");
                    if (nodeGrp && el.tagName && el.tagName.toLowerCase() === "text") {
                      const rects = Array.from(nodeGrp.querySelectorAll("rect"));
                      for (const r of rects) {
                        const rbb = typeof r.getBBox === "function" ? r.getBBox() : null;
                        if (rbb && rbb.height <= 12) continue;
                        const f = r.getAttribute("fill") || "";
                        if (!f || f === "none") continue;
                        if (f.startsWith("url(#")) {
                          const gid = f.slice(5, -1);
                          const grad = document.getElementById(gid);
                          const stop = grad && grad.querySelector("stop");
                          const sc = stop && stop.getAttribute("stop-color");
                          if (sc) {
                            const probe = document.createElement("span");
                            probe.style.color = sc;
                            document.body.appendChild(probe);
                            const pc = parseRgb(getComputedStyle(probe).color);
                            probe.remove();
                            if (pc) return pc;
                          }
                        } else {
                          const fc = parseRgb(getComputedStyle(r).fill);
                          if (fc && fc[3] > 0.5) return fc;
                        }
                      }
                    }
                    let cur = el.parentElement;
                    while (cur) {
                      const bc = parseRgb(getComputedStyle(cur).backgroundColor);
                      if (bc && bc[3] >= 0.75) return bc;
                      cur = cur.parentElement;
                    }
                    return parseRgb(getComputedStyle(document.body).backgroundColor) || [255, 255, 255, 1];
                  };

                  scope.querySelectorAll(".s-title, .s-eyebrow, .kpi-lbl, .kpi-num, .flow-node text").forEach((el) => {
                    if (!isVisible(el)) return;
                    const isSvg = el.tagName.toLowerCase() === "text";
                    const cs = getComputedStyle(el);
                    const fg = parseRgb(isSvg ? cs.fill : cs.color);
                    const bg = resolveBg(el);
                    if (!fg || !bg || fg[3] < 0.4) return;
                    const l1 = relLum(fg), l2 = relLum(bg);
                    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                    if (ratio < 3.0) {
                      pushIssue(
                        "low_contrast",
                        `Low contrast (${ratio.toFixed(1)}:1) on '${(el.textContent || "").trim().slice(0, 32)}'.`,
                        "Use theme-aware high-contrast CSS variables in both Light and Dark mode."
                      );
                    }
                  });

                  // 7. Mermaid / diagram syntax error detection (catches Mermaid 11 bomb SVGs & render errors)
                  if (window.__OPTIMUS_MERMAID_ERROR__ || document.querySelector("[data-mermaid-error='true']")) {
                    pushIssue(
                      "diagram_error",
                      `Mermaid diagram failed to render: ${String(window.__OPTIMUS_MERMAID_ERROR__ || "Syntax error").slice(0, 160)}`,
                      "Fix Mermaid syntax (avoid semicolons ';' in sequenceDiagram messages and quote labels with punctuation) and re-run generate_solution_visual."
                    );
                  }
                  const mmdErrSvgs = document.querySelectorAll('svg[aria-roledescription="error"], svg .error-icon, svg .error-text');
                  if (mmdErrSvgs.length > 0 || /Syntax error in text/i.test(document.body.innerText || "")) {
                    pushIssue(
                      "diagram_error",
                      "Page contains a Mermaid 'Syntax error in text' error graphic.",
                      "Fix the Mermaid diagram syntax and re-verify in both Light and Dark mode."
                    );
                  }

                  // 8. Mermaid SVG node collapse / clipping / overlap detection
                  const mmdSvg = document.querySelector("#mermaidHost svg, .mermaid svg");
                  if (mmdSvg && isVisible(mmdSvg)) {
                    const svgRect = mmdSvg.getBoundingClientRect();
                    if (svgRect.width < 40 || svgRect.height < 40) {
                      pushIssue(
                        "diagram_error",
                        `Mermaid SVG rendered collapsed (${Math.round(svgRect.width)}x${Math.round(svgRect.height)}px).`,
                        "Verify Mermaid diagram syntax and container sizing."
                      );
                    }
                    const mmdNodeRects = [];
                    mmdSvg.querySelectorAll("g.node").forEach((nd) => {
                      if (!isVisible(nd)) return;
                      const nr = nd.getBoundingClientRect();
                      if (nr.width < 8 || nr.height < 8) return;
                      mmdNodeRects.push({ rect: nr, label: (nd.textContent || "").trim().slice(0, 32) });
                      if (nr.left < svgRect.left - 12 || nr.top < svgRect.top - 12 || nr.right > svgRect.right + 12) {
                        pushIssue(
                          "overlap",
                          `Mermaid node '${(nd.textContent || "").trim().slice(0, 32)}' is clipped outside its SVG bounds (possible GSAP transform overwrite).`,
                          "Never clear or overwrite Mermaid SVG transform attributes with GSAP; animate opacity only."
                        );
                      }
                    });
                    for (let i = 0; i < mmdNodeRects.length; i++) {
                      for (let j = i + 1; j < mmdNodeRects.length; j++) {
                        const a = mmdNodeRects[i].rect, b = mmdNodeRects[j].rect;
                        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                        if (ox > 8 && oy > 8) {
                          const minArea = Math.min(a.width * a.height, b.width * b.height);
                          if ((ox * oy) / Math.max(1, minArea) > 0.25) {
                            pushIssue(
                              "overlap",
                              `Mermaid nodes collapsed/overlapping: '${mmdNodeRects[i].label}' & '${mmdNodeRects[j].label}'.`,
                              "Ensure GSAP does not strip Mermaid's SVG transform='translate(x,y)' positioning."
                            );
                          }
                        }
                      }
                    }
                  }

                  return issues;
                }""",
                slide_num,
            )
            return list(issues or [])
        except Exception:
            return []

    async def open_url(
        self,
        session: Session,
        conversation_id: int,
        url: str,
        *,
        local_only: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        local_path = _resolve_local_session_file(conversation_id, url)
        if local_only and local_path is None:
            raise BrowserError(
                "External and intranet browsing is restricted until you belong to an approved team. "
                "Pass a session HTML filename (e.g. 'dashboard.html') to test and verify your generated dashboard locally."
            )

        if local_path is not None:
            target_url = local_path.as_uri()
            tab = await self._get_tab(conversation_id, local_only=True)
            label = f"Verified local HTML · {local_path.name}"
        else:
            target_url = _validate_url(url)
            tab = await self._get_tab(conversation_id, local_only=False)
            label = f"Opened {target_url}"

        tab.console_errors.clear()
        tab.failed_requests.clear()
        visual_audit: dict[str, Any] | None = None
        try:
            await tab.page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            if local_path is not None:
                # Allow entrance GSAP timelines & SVG path drawing to settle cleanly
                await tab.page.wait_for_timeout(1200)
                slide_count = int(
                    await tab.page.evaluate(
                        "() => document.querySelectorAll('#slidesHost .slide, #stage .slide, .deck-stage .slide').length || document.querySelectorAll('section.slide').length"
                    )
                    or 0
                )
                has_go = bool(await tab.page.evaluate("() => typeof window.go === 'function'"))
                has_next_btn = bool(
                    await tab.page.evaluate("() => Boolean(document.getElementById('nextBtn') || document.getElementById('next'))")
                )
                all_issues: list[dict[str, Any]] = []
                vision_shots: list[tuple[str, bytes]] = []
                slides_checked = 1
                if slide_count > 1 and (has_go or has_next_btn):
                    slides_checked = min(slide_count, 12)
                    all_issues.extend(await self._run_visual_audit(tab.page, slide_num=1))
                    try:
                        vision_shots.append(("Slide 1", await tab.page.screenshot(full_page=False)))
                    except Exception:
                        pass
                    for si in range(1, slides_checked):
                        if has_go:
                            await tab.page.evaluate(f"() => window.go({si}, 1)")
                        else:
                            await tab.page.evaluate("() => (document.getElementById('nextBtn') || document.getElementById('next'))?.click()")
                        await tab.page.wait_for_timeout(1050)
                        all_issues.extend(await self._run_visual_audit(tab.page, slide_num=si + 1))
                        if len(vision_shots) < 5:
                            try:
                                vision_shots.append((f"Slide {si + 1}", await tab.page.screenshot(full_page=False)))
                            except Exception:
                                pass
                    if has_go:
                        await tab.page.evaluate("() => window.go(0, -1)")
                        await tab.page.wait_for_timeout(950)
                    else:
                        await tab.page.evaluate("() => { const p = document.querySelector('.pips button, .deck-dot'); if (p) p.click(); }")
                        await tab.page.wait_for_timeout(950)
                else:
                    all_issues.extend(await self._run_visual_audit(tab.page, slide_num=None))
                    try:
                        vision_shots.append((local_path.name, await tab.page.screenshot(full_page=True)))
                    except Exception:
                        try:
                            vision_shots.append((local_path.name, await tab.page.screenshot(full_page=False)))
                        except Exception:
                            pass

                vision_critique = await run_vision_critique(
                    session,
                    screenshots=vision_shots,
                    context_label=local_path.name,
                )
                if vision_critique:
                    for v_iss in vision_critique.get("issues") or []:
                        all_issues.append(v_iss)

                visual_audit = {
                    "passed": len(all_issues) == 0 and (vision_critique["passed"] if vision_critique else True),
                    "issue_count": len(all_issues),
                    "slides_checked": slides_checked,
                    "issues": all_issues[:18],
                    "vision_critique": (
                        {
                            "model": vision_critique["model"],
                            "passed": vision_critique["passed"],
                            "score": vision_critique["score"],
                            "summary": vision_critique["summary"],
                            "views_checked": vision_critique["views_checked"],
                        }
                        if vision_critique
                        else None
                    ),
                }
            else:
                try:
                    await tab.page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
        except Exception as exc:
            raise BrowserError(f"Failed to load {target_url}: {exc}") from exc

        result, artifact = await self._snapshot(session, conversation_id, tab, label=label)
        if visual_audit is not None:
            result["visual_audit"] = visual_audit
            artifact["data"]["visual_audit"] = visual_audit
        if local_path is not None:
            result["local_file"] = local_path.name
            result["verified_ok"] = (
                len(result["console_errors"]) == 0
                and len(result["failed_requests"]) == 0
                and (visual_audit["passed"] if visual_audit is not None else True)
            )
        return result, artifact

    async def click(self, session: Session, conversation_id: int, target: str) -> tuple[dict[str, Any], dict[str, Any]]:
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        page = tab.page
        clicked = False
        attempts = [
            lambda: page.get_by_role("button", name=target, exact=False).first.click(timeout=3500),
            lambda: page.get_by_role("link", name=target, exact=False).first.click(timeout=3500),
            lambda: page.get_by_text(target, exact=False).first.click(timeout=3500),
            lambda: page.locator(target).first.click(timeout=3500),
        ]
        last_err: Exception | None = None
        for attempt in attempts:
            try:
                await attempt()
                clicked = True
                break
            except Exception as exc:
                last_err = exc
        if not clicked:
            raise BrowserError(f"Could not click '{target}': {last_err}")
        await page.wait_for_timeout(650)
        result, artifact = await self._snapshot(session, conversation_id, tab, label=f"Clicked '{target}'")
        if tab.page.url.startswith("file://"):
            issues = await self._run_visual_audit(page, slide_num=1)
            vision_critique = None
            try:
                shot_bytes = await page.screenshot(full_page=False)
                vision_critique = await run_vision_critique(
                    session,
                    screenshots=[(f"After clicking '{target}'", shot_bytes)],
                    context_label=f"{Path(urlparse(tab.page.url).path).name} ({target})",
                )
            except Exception:
                vision_critique = None
            if vision_critique:
                for v_iss in vision_critique.get("issues") or []:
                    issues.append(v_iss)
            visual_audit = {
                "passed": len(issues) == 0 and (vision_critique["passed"] if vision_critique else True),
                "issue_count": len(issues),
                "slides_checked": 1,
                "issues": issues[:18],
                "vision_critique": (
                    {
                        "model": vision_critique["model"],
                        "passed": vision_critique["passed"],
                        "score": vision_critique["score"],
                        "summary": vision_critique["summary"],
                        "views_checked": vision_critique["views_checked"],
                    }
                    if vision_critique
                    else None
                ),
            }
            result["visual_audit"] = visual_audit
            artifact["data"]["visual_audit"] = visual_audit
            result["verified_ok"] = (
                len(result["console_errors"]) == 0
                and len(result["failed_requests"]) == 0
                and visual_audit["passed"]
            )
        return result, artifact

    async def type_text(
        self,
        session: Session,
        conversation_id: int,
        target: str,
        text: str,
        submit: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        page = tab.page
        locator = None
        candidates = [
            page.get_by_label(target, exact=False).first,
            page.get_by_placeholder(target, exact=False).first,
            page.locator(target).first,
        ]
        for cand in candidates:
            try:
                if await cand.count() > 0:
                    locator = cand
                    break
            except Exception:
                continue
        if locator is None:
            raise BrowserError(f"Could not find input matching '{target}'.")
        await locator.fill(text, timeout=4000)
        if submit:
            await locator.press("Enter")
            await page.wait_for_timeout(500)
        return await self._snapshot(session, conversation_id, tab, label=f"Typed into '{target}'")

    async def screenshot(
        self,
        session: Session,
        conversation_id: int,
        full_page: bool = False,
        label: str = "Screenshot",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        return await self._snapshot(session, conversation_id, tab, label=label or "Screenshot", full_page=full_page)

    async def extract(self, conversation_id: int, selector: str = "") -> dict[str, Any]:
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        page = tab.page
        if selector.strip():
            text = await page.locator(selector.strip()).first.inner_text(timeout=4000)
        else:
            text = await page.evaluate("() => (document.body?.innerText || '').trim()")
        return {
            "url": page.url,
            "title": await page.title(),
            "selector": selector or "body",
            "text": text[:6000],
            "console_errors": tab.console_errors[-10:],
            "failed_requests": tab.failed_requests[-10:],
        }

    async def scroll(
        self,
        session: Session,
        conversation_id: int,
        direction: str = "down",
        pixels: int = 900,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        page = tab.page
        d = (direction or "down").strip().lower()
        px = max(200, min(4000, int(pixels or 900)))
        if d == "top":
            await page.evaluate("() => window.scrollTo(0, 0)")
        elif d == "bottom":
            await page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        elif d == "up":
            await page.evaluate("(p) => window.scrollBy(0, -p)", px)
        else:
            await page.evaluate("(p) => window.scrollBy(0, p)", px)
        await page.wait_for_timeout(550)
        return await self._snapshot(session, conversation_id, tab, label=f"Scrolled {d}")

    async def query_dom(
        self,
        conversation_id: int,
        query: str = "",
        *,
        include_prices: bool = True,
        include_links: bool = True,
        limit: int = 30,
    ) -> dict[str, Any]:
        """Search the entire live rendered DOM for matching links (with href), priced items (sorted cheapest-first), and snippets."""
        tab = await self._get_tab(conversation_id)
        if tab.page.url == "about:blank":
            raise BrowserError("No page is open yet. Call browser_open(url) first.")
        page = tab.page
        cap = max(5, min(25, int(limit or 14)))
        data = await page.evaluate(
            """([qRaw, incPrices, incLinks, cap]) => {
              const tokens = String(qRaw || "").toLowerCase().split(/\\s+/).filter(Boolean);
              const matchesQuery = (str) => {
                if (!tokens.length) return true;
                const low = String(str || "").toLowerCase();
                return tokens.some(t => low.includes(t));
              };

              const links = [];
              if (incLinks) {
                const seen = new Set();
                for (const a of document.querySelectorAll("a[href]")) {
                  const href = a.href || "";
                  if (!href || href.startsWith("javascript:")) continue;
                  const label = (a.getAttribute("aria-label") || a.innerText || "").replace(/\\s+/g, " ").trim().slice(0, 110);
                  if (!label) continue;
                  if (!matchesQuery(label + " " + href)) continue;
                  const key = label.toLowerCase() + "|" + href;
                  if (seen.has(key)) continue;
                  seen.add(key);
                  links.push({ label, href });
                  if (links.length >= cap) break;
                }
              }

              const priced_items = [];
              if (incPrices) {
                const priceRe = /(?:US)?\\$\\s*(\\d{1,3}(?:,\\d{3})*(?:\\.\\d{2})?)/i;
                const seenP = new Set();
                const nodes = document.querySelectorAll("article, li, [class*='tile'], [class*='card'], [class*='product'], [class*='item'], [class*='compare'], section div");
                for (const el of nodes) {
                  const txt = (el.innerText || "").replace(/\\s+/g, " ").trim();
                  if (!txt || txt.length < 5 || txt.length > 420) continue;
                  const m = txt.match(priceRe);
                  if (!m) continue;
                  const val = parseFloat(m[1].replace(/,/g, ""));
                  if (!Number.isFinite(val) || val <= 0) continue;
                  const heading = el.querySelector("h1, h2, h3, h4, a, [class*='title'], [class*='name']");
                  const title = (heading?.innerText || txt.slice(0, 110)).replace(/\\s+/g, " ").trim().slice(0, 110);
                  const link = el.querySelector("a[href]") || el.closest("a[href]");
                  const href = link?.href || "";
                  if (!matchesQuery(title + " " + txt + " " + href)) continue;
                  const key = title.toLowerCase() + "|" + val;
                  if (seenP.has(key)) continue;
                  seenP.add(key);
                  priced_items.push({
                    title,
                    price_text: m[0].replace(/\\s+/g, ""),
                    price_value: val,
                    href,
                  });
                }
                priced_items.sort((a, b) => a.price_value - b.price_value);
              }

              const text_matches = [];
              if (tokens.length) {
                const seenT = new Set();
                for (const el of document.querySelectorAll("h1, h2, h3, h4, p, li, td, span")) {
                  const txt = (el.innerText || "").replace(/\\s+/g, " ").trim();
                  if (!txt || txt.length < 4 || txt.length > 140) continue;
                  if (!matchesQuery(txt)) continue;
                  if (seenT.has(txt)) continue;
                  seenT.add(txt);
                  text_matches.push(txt);
                  if (text_matches.length >= 10) break;
                }
              }

              return {
                url: location.href,
                title: document.title,
                query: qRaw || "",
                links: links.slice(0, cap),
                priced_items: priced_items.slice(0, cap),
                text_matches,
              };
            }""",
            [query, include_prices, include_links, cap],
        )
        return data

    async def close(self, conversation_id: int) -> dict[str, Any]:
        tab = self._tabs.pop(conversation_id, None)
        if tab is not None:
            try:
                await tab.context.close()
            except Exception:
                pass
            return {"closed": True}
        return {"closed": False, "note": "No active browser session."}


_engine = BrowserEngine()


def get_browser_engine() -> BrowserEngine:
    return _engine
