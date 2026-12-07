"""Offline vendored GreenSock GSAP 3.x helper for single-file HTML dashboards, infographics & presentations.

Ensures every generated HTML file runs genuine GSAP 3.12.7 (+ ScrollTrigger) with zero
external CDN dependencies — 100% compatible with air-gapped enterprise browsers and
Playwright's network-blocked local preview verification.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parent / "vendor"

_GSAP_CDN_RE = re.compile(
    r'<script\s+[^>]*src=["\'][^"\']*gsap[^"\']*gsap(?:\.min)?\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
_SCROLLTRIGGER_CDN_RE = re.compile(
    r'<script\s+[^>]*src=["\'][^"\']*ScrollTrigger(?:\.min)?\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
_DRAWSVG_CDN_RE = re.compile(
    r'<script\s+[^>]*src=["\'][^"\']*DrawSVGPlugin(?:\.min)?\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
_MOTIONPATH_CDN_RE = re.compile(
    r'<script\s+[^>]*src=["\'][^"\']*MotionPathPlugin(?:\.min)?\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
_MERMAID_CDN_RE = re.compile(
    r'<script\s+[^>]*src=["\'][^"\']*mermaid(?:\.min)?\.js["\'][^>]*>\s*</script>',
    re.IGNORECASE,
)
_EXTERNAL_FONT_LINK_RE = re.compile(
    r'<link\s+[^>]*href=["\']https?://fonts\.(?:googleapis|gstatic)\.com[^"\']*["\'][^>]*/?>\s*',
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=10)
def load_vendor_js(filename: str) -> str:
    path = VENDOR_DIR / filename
    if not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8", errors="replace")
    # Prevent accidental premature closing of inline <script> blocks
    return raw.replace("</script>", "<\\/script>").replace("</SCRIPT>", "<\\/SCRIPT>")


def mermaid_inline_tag() -> str:
    """Return a self-contained <script> tag embedding official MermaidJS 11.4.1 inline."""
    js = load_vendor_js("mermaid.min.js")
    if not js:
        return ""
    return f"<script>/* Vendored MermaidJS 11.4.1 */\n{js}\n</script>"


def gsap_inline_tag(
    *,
    include_scrolltrigger: bool = False,
    include_drawsvg: bool = False,
    include_motionpath: bool = False,
) -> str:
    """Return self-contained <script> tag(s) embedding official GSAP 3.x (+ optional plugins) inline."""
    parts: list[str] = []
    gsap_js = load_vendor_js("gsap.min.js")
    if gsap_js:
        parts.append(f"<script>/* Vendored GSAP 3.12.7 */\n{gsap_js}\n</script>")
    if include_scrolltrigger:
        st_js = load_vendor_js("ScrollTrigger.min.js")
        if st_js:
            parts.append(f"<script>/* Vendored GSAP ScrollTrigger 3.12.7 */\n{st_js}\n</script>")
    if include_drawsvg:
        ds_js = load_vendor_js("DrawSVGPlugin.min.js")
        if ds_js:
            parts.append(f"<script>/* Vendored GSAP DrawSVGPlugin 3.13.0 */\n{ds_js}\n</script>")
    if include_motionpath:
        mp_js = load_vendor_js("MotionPathPlugin.min.js")
        if mp_js:
            parts.append(f"<script>/* Vendored GSAP MotionPathPlugin 3.13.0 */\n{mp_js}\n</script>")
    return "\n".join(parts)


def inline_gsap_in_html(html_text: str) -> str:
    """Replace GSAP/DrawSVG/MotionPath/ScrollTrigger/Mermaid CDN or marker tags inside HTML with vendored offline inline scripts."""
    if not html_text:
        return html_text
    out = html_text
    gsap_js = load_vendor_js("gsap.min.js")
    st_js = load_vendor_js("ScrollTrigger.min.js")
    ds_js = load_vendor_js("DrawSVGPlugin.min.js")
    mp_js = load_vendor_js("MotionPathPlugin.min.js")
    mmd_js = load_vendor_js("mermaid.min.js")

    if gsap_js:
        tag = f"<script>/* Vendored GSAP 3.12.7 */\n{gsap_js}\n</script>"
        if "<!-- OPTIMUS_GSAP_INLINE -->" in out:
            out = out.replace("<!-- OPTIMUS_GSAP_INLINE -->", tag)
        if _GSAP_CDN_RE.search(out):
            out = _GSAP_CDN_RE.sub(lambda _: tag, out)

    if st_js:
        st_tag = f"<script>/* Vendored GSAP ScrollTrigger 3.12.7 */\n{st_js}\n</script>"
        if "<!-- OPTIMUS_SCROLLTRIGGER_INLINE -->" in out:
            out = out.replace("<!-- OPTIMUS_SCROLLTRIGGER_INLINE -->", st_tag)
        if _SCROLLTRIGGER_CDN_RE.search(out):
            out = _SCROLLTRIGGER_CDN_RE.sub(lambda _: st_tag, out)

    if ds_js:
        ds_tag = f"<script>/* Vendored GSAP DrawSVGPlugin 3.13.0 */\n{ds_js}\n</script>"
        if "<!-- OPTIMUS_DRAW_SVG_INLINE -->" in out:
            out = out.replace("<!-- OPTIMUS_DRAW_SVG_INLINE -->", ds_tag)
        if _DRAWSVG_CDN_RE.search(out):
            out = _DRAWSVG_CDN_RE.sub(lambda _: ds_tag, out)

    if mp_js:
        mp_tag = f"<script>/* Vendored GSAP MotionPathPlugin 3.13.0 */\n{mp_js}\n</script>"
        if "<!-- OPTIMUS_MOTION_PATH_INLINE -->" in out:
            out = out.replace("<!-- OPTIMUS_MOTION_PATH_INLINE -->", mp_tag)
        if _MOTIONPATH_CDN_RE.search(out):
            out = _MOTIONPATH_CDN_RE.sub(lambda _: mp_tag, out)

    if mmd_js:
        mmd_tag = f"<script>/* Vendored MermaidJS 11.4.1 */\n{mmd_js}\n</script>"
        if "<!-- OPTIMUS_MERMAID_INLINE -->" in out:
            out = out.replace("<!-- OPTIMUS_MERMAID_INLINE -->", mmd_tag)
        if _MERMAID_CDN_RE.search(out):
            out = _MERMAID_CDN_RE.sub(lambda _: mmd_tag, out)

    # Strip external Google Font links so air-gapped & network-blocked previews report 0 failed requests
    if "fonts.googleapis.com" in out or "fonts.gstatic.com" in out:
        out = _EXTERNAL_FONT_LINK_RE.sub("", out)

    return out
