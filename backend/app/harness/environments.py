"""Shared 20-color reserved environment palette and dynamic environment helpers."""

from __future__ import annotations

from typing import Any

# 20 unique reserved colors — each environment on an application gets a distinct color.
ENV_COLOR_PALETTE: list[dict[str, str]] = [
    {"hex": "#0000c9", "name": "Pfizer Cobalt"},
    {"hex": "#059669", "name": "Emerald"},
    {"hex": "#d97706", "name": "Amber"},
    {"hex": "#dc2626", "name": "Crimson"},
    {"hex": "#7c3aed", "name": "Violet"},
    {"hex": "#0d9488", "name": "Teal"},
    {"hex": "#e11d48", "name": "Rose"},
    {"hex": "#4f46e5", "name": "Indigo"},
    {"hex": "#0891b2", "name": "Cyan"},
    {"hex": "#ea580c", "name": "Burnt Orange"},
    {"hex": "#334155", "name": "Slate Steel"},
    {"hex": "#c026d3", "name": "Fuchsia"},
    {"hex": "#65a30d", "name": "Lime"},
    {"hex": "#0284c7", "name": "Cerulean"},
    {"hex": "#9f1239", "name": "Burgundy"},
    {"hex": "#15803d", "name": "Forest"},
    {"hex": "#b45309", "name": "Ochre"},
    {"hex": "#7e22ce", "name": "Royal Plum"},
    {"hex": "#475569", "name": "Graphite"},
    {"hex": "#be185d", "name": "Magenta"},
]

RESERVED_CONFIG_KEYS = {"environments", "enabled_agents", "skills", "tools", "cmdb_defaults"}


def get_app_environments(cfg: dict[str, Any] | None) -> list[dict[str, str]]:
    """Return normalized environment definitions for an application config."""
    raw_cfg = cfg or {}
    if isinstance(raw_cfg.get("environments"), list):
        return [
            {
                "id": str(e.get("id") or f"env-{i}"),
                "name": str(e.get("name") or "").strip(),
                "color": str(e.get("color") or ENV_COLOR_PALETTE[i % len(ENV_COLOR_PALETTE)]["hex"]).lower(),
            }
            for i, e in enumerate(raw_cfg["environments"])
            if isinstance(e, dict) and str(e.get("name") or "").strip()
        ]
    # Backwards-compatible derivation for legacy configs without explicit `environments` list
    derived: list[dict[str, str]] = []
    idx = 0
    for key, val in raw_cfg.items():
        if key in RESERVED_CONFIG_KEYS or not isinstance(val, dict):
            continue
        default_hex = (
            "#0000c9"
            if key == "Production"
            else ("#d97706" if key == "Staging" else ENV_COLOR_PALETTE[idx % len(ENV_COLOR_PALETTE)]["hex"])
        )
        derived.append({"id": f"env-{key.lower().replace(' ', '-')}", "name": key, "color": default_hex})
        idx += 1
    return derived


def pick_next_unique_color(existing_envs: list[dict[str, str]], requested: str = "") -> str:
    """Return a validated unique color hex from the 20-color palette (or next unused color)."""
    used = {str(e.get("color") or "").strip().lower() for e in existing_envs}
    req = (requested or "").strip().lower()
    if req and req not in used:
        return req
    for swatch in ENV_COLOR_PALETTE:
        if swatch["hex"].lower() not in used:
            return swatch["hex"].lower()
    return ENV_COLOR_PALETTE[0]["hex"].lower()
