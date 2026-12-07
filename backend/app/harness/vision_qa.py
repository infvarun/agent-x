"""Multimodal Vision Self-Critique Engine for Playwright-verified HTML artifacts.

Inspects rendered PNG screenshots of generated presentations, MermaidJS + GSAP visuals,
dashboards, and interactive playgrounds using the configured vision-capable model
(Admin `vision_model` route -> preferred/dashboard model -> default model) across both
OpenAI `/v1/responses` (`wire_api="responses"`) and standard `/v1/chat/completions`.

Returns structured visual QA feedback (`passed`, `score`, `summary`, `issues`) that feeds
directly into `browser_open` / `browser_click` `visual_audit` and triggers Optimus's
autonomous self-refinement loop whenever visual defects are spotted.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any

import httpx
from sqlmodel import Session

from .model_routing import get_routing_map
from .providers import ProviderError, _resolved_base_url, _resolved_headers, get_provider_registry

logger = logging.getLogger("optimus.vision_qa")

VISION_QA_PROMPT = """You are a ruthless UI/UX & Data-Visualization QA Critic reviewing rendered Playwright screenshot(s) of an executive HTML presentation, MermaidJS + GSAP diagram, dashboard, or interactive playground.

Inspect every screenshot carefully for REAL visible defects:
1. Broken diagrams: Mermaid 'Syntax error in text' / bomb icons, empty diagram boxes, collapsed/piled-up nodes at (0,0), or clipped diagrams.
2. Text & layout defects: overlapping text or cards, text overflowing/clipping outside its card or box borders, squished columns, blank/cut-off panels.
3. Connector & SVG defects: missing/invisible arrows, disconnected or nonsensical connectors, misaligned top accent stripes sticking out of rounded corners, stray grey ghost boxes or visual noise.
4. Contrast & readability: unreadable low-contrast text (especially dark text on dark background in Dark Mode, or faint labels).

Be STRICT on genuine visual bugs, but do NOT invent nitpicks when a visual is genuinely clean, well-aligned, legible, and executive-ready.

Respond with ONLY a single valid JSON object (no prose outside JSON):
{
  "passed": true or false,
  "score": 1 to 10 integer,
  "summary": "One concise sentence describing the visual quality.",
  "issues": [
    {
      "type": "diagram_error | overlap | text_overflow | missing_connector | border_distortion | visual_noise | low_contrast | layout_defect",
      "slide": 1,
      "detail": "Exact visible defect observed in the screenshot.",
      "suggestion": "Concrete HTML/CSS/SVG/Mermaid fix."
    }
  ]
}
Set "passed": false if there is ANY broken diagram, syntax error, severe overlap, clipped content, unreadable contrast, or score < 7."""


def _is_test_or_disabled() -> bool:
    if os.getenv("OPTIMUS_DISABLE_VISION_QA", "").strip() in ("1", "true", "yes"):
        return True
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("OPTIMUS_ENABLE_VISION_QA_IN_TESTS", "").strip() != "1":
        return True
    return False


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _pick_vision_model(session: Session, preferred_model_ref: str | None = None) -> tuple[str, Any, str, str] | None:
    """Resolve `(model_ref, provider_row, model_id, wire_api)` for a usable vision-capable model."""
    registry = get_provider_registry()
    routes = get_routing_map(session)
    candidates: list[str] = []
    for ref in (
        routes.get("vision_model", ""),
        preferred_model_ref or "",
        routes.get("dashboard_model", ""),
        registry.default_model,
    ):
        r = (ref or "").strip()
        if r and "/" in r and r not in candidates:
            candidates.append(r)

    for ref in candidates:
        try:
            byok = registry.build_copilot_byok_config(ref)
            if not byok.get("supports_vision"):
                continue
            prov, mid = registry.resolve_model(ref)
            if prov.provider_type != "ollama" and not (prov.api_key or "").strip():
                continue
            wire = str((byok.get("provider_config") or {}).get("wire_api") or "chat_completions").strip().lower()
            return ref, prov, mid, wire
        except ProviderError:
            continue
    return None


async def _call_vision_endpoint(
    *,
    provider: Any,
    model_id: str,
    wire_api: str,
    screenshots: list[tuple[str, bytes]],
    context_label: str,
) -> str:
    base = _resolved_base_url(provider)
    headers = _resolved_headers(provider)
    timeout = httpx.Timeout(24.0, connect=8.0)

    intro = (
        f"{VISION_QA_PROMPT}\n\n"
        f"Artifact being audited: `{context_label}` ({len(screenshots)} rendered screenshot(s))."
    )

    if wire_api == "responses" and provider.provider_type in ("openai", "azure"):
        content_items: list[dict[str, Any]] = [{"type": "input_text", "text": intro}]
        for idx, (lbl, png_bytes) in enumerate(screenshots, start=1):
            b64 = base64.b64encode(png_bytes).decode("ascii")
            content_items.append({"type": "input_text", "text": f"View {idx}: {lbl}"})
            content_items.append({"type": "input_image", "image_url": f"data:image/png;base64,{b64}"})
        body: dict[str, Any] = {
            "model": model_id,
            "input": [{"role": "user", "content": content_items}],
            "reasoning": {"effort": "low"},
        }
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base}/responses", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
        if isinstance(data.get("output_text"), str) and data["output_text"].strip():
            return data["output_text"]
        chunks: list[str] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("text"):
                    chunks.append(str(part["text"]))
        return "\n".join(chunks)

    # Standard OpenAI-compatible / Ollama / Anthropic-bridge /v1/chat/completions
    msg_content: list[dict[str, Any]] = [{"type": "text", "text": intro}]
    for idx, (lbl, png_bytes) in enumerate(screenshots, start=1):
        b64 = base64.b64encode(png_bytes).decode("ascii")
        msg_content.append({"type": "text", "text": f"View {idx}: {lbl}"})
        msg_content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
    chat_body: dict[str, Any] = {
        "model": model_id,
        "messages": [{"role": "user", "content": msg_content}],
        "temperature": 0.0,
        "max_tokens": 900,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{base}/chat/completions", headers=headers, json=chat_body)
        resp.raise_for_status()
        data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        return ""
    return str(((choices[0].get("message") or {}).get("content")) or "")


async def run_vision_critique(
    session: Session,
    *,
    screenshots: list[tuple[str, bytes]],
    context_label: str,
    preferred_model_ref: str | None = None,
) -> dict[str, Any] | None:
    """Run multimodal Vision QA over up to 5 rendered PNG screenshots.

    Returns a normalized critique dict or `None` when vision QA is disabled/unavailable.
    """
    if not screenshots or _is_test_or_disabled():
        return None

    picked = _pick_vision_model(session, preferred_model_ref=preferred_model_ref)
    if not picked:
        return None
    model_ref, provider, model_id, wire_api = picked

    # Keep at most 5 screenshots (first, middle, last if >5) to stay fast and under token budgets
    sample = screenshots
    if len(screenshots) > 5:
        idxs = sorted({0, 1, len(screenshots) // 2, len(screenshots) - 2, len(screenshots) - 1})
        sample = [screenshots[i] for i in idxs]

    try:
        raw_reply = await _call_vision_endpoint(
            provider=provider,
            model_id=model_id,
            wire_api=wire_api,
            screenshots=sample,
            context_label=context_label,
        )
    except Exception as exc:
        logger.warning("Vision QA critique skipped for %s (%s): %s", context_label, model_ref, exc)
        return None

    parsed = _extract_json_object(raw_reply)
    if not parsed:
        logger.warning("Vision QA returned non-JSON response for %s", context_label)
        return None

    try:
        score = max(1, min(10, int(round(float(parsed.get("score", 8))))))
    except (TypeError, ValueError):
        score = 8

    norm_issues: list[dict[str, Any]] = []
    for raw_iss in (parsed.get("issues") or [])[:10]:
        if not isinstance(raw_iss, dict):
            continue
        detail = str(raw_iss.get("detail") or "").strip()
        if not detail:
            continue
        norm_issues.append({
            "type": str(raw_iss.get("type") or "layout_defect").strip().lower(),
            "slide": int(raw_iss.get("slide") or 1),
            "detail": detail[:220],
            "suggestion": str(raw_iss.get("suggestion") or "").strip()[:200],
            "source": "vision",
        })

    passed_flag = bool(parsed.get("passed", True))
    if score < 7 or len(norm_issues) > 0:
        passed_flag = False

    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        summary = (
            f"Vision QA passed ({score}/10) with no visible layout or diagram defects."
            if passed_flag
            else f"Vision QA detected {len(norm_issues)} visual defect(s) (score {score}/10)."
        )

    return {
        "model": model_ref,
        "passed": passed_flag,
        "score": score,
        "summary": summary[:260],
        "views_checked": len(sample),
        "issues": norm_issues,
    }
