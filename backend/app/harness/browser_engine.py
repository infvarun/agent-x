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
        try:
            await tab.page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            if local_path is not None:
                # Let CSS/JS chart animations settle briefly
                await tab.page.wait_for_timeout(450)
            else:
                try:
                    await tab.page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
        except Exception as exc:
            raise BrowserError(f"Failed to load {target_url}: {exc}") from exc
        result, artifact = await self._snapshot(session, conversation_id, tab, label=label)
        if local_path is not None:
            result["local_file"] = local_path.name
            result["verified_ok"] = len(result["console_errors"]) == 0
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
        await page.wait_for_timeout(450)
        return await self._snapshot(session, conversation_id, tab, label=f"Clicked '{target}'")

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
