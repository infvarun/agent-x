"""Database-backed Model Provider registry, credential encryption, discovery, and streaming client.

All Model Providers (inbuilt Ollama, Pfizer Mule AI Passthrough, Google Gemini, Azure OpenAI,
plus any Admin-created custom OpenAI-compatible / vLLM / LiteLLM / Ollama providers) are stored
in PostgreSQL (`modelprovider` + `systemsetting`), seeded idempotently from `backend/providers.json`
on first startup. API keys and custom header values are encrypted at rest with Fernet while
preserving environment-variable fallbacks and never exposing raw secrets over the API.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlmodel import Session, col, select

from .. import db as db_mod
from ..config import get_settings
from ..models import ModelProvider, SystemSetting, iso_utc, utcnow

_ENC_PREFIX = "enc:v1:"
_VISION_HINTS = ("gemma3", "muse-glimmer", "glimmer", "vision", "llava", "vl:", "-vl", "minicpm-v", "moondream", "gpt-4o", "gpt-4.1", "gemini-", "claude-3", "claude-4", "claude-sonnet", "claude-opus")


class ProviderError(RuntimeError):
    pass


def _fernet() -> Fernet:
    settings = get_settings()
    seed_secret = os.environ.get("PROVIDER_ENCRYPTION_KEY") or f"{settings.jwt_secret}:optimus-providers-v1"
    digest = hashlib.sha256(seed_secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if val.startswith(_ENC_PREFIX):
        return val
    return _ENC_PREFIX + _fernet().encrypt(val.encode("utf-8")).decode("ascii")


def decrypt_secret(stored: str) -> str:
    val = (stored or "").strip()
    if not val:
        return ""
    if not val.startswith(_ENC_PREFIX):
        return val
    try:
        return _fernet().decrypt(val[len(_ENC_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""


def infer_vision_capable(model_id: str) -> bool:
    low = (model_id or "").lower()
    return any(h in low for h in _VISION_HINTS)


def slugify_provider_id(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (raw or "").strip().lower()).strip("-")
    return slug[:48] or "custom-provider"


def _normalize_models(raw_models: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_models or []:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        vision = item.get("vision")
        tools = item.get("tools")
        enabled = item.get("enabled")
        out.append({
            "id": mid,
            "label": str(item.get("label") or mid).strip(),
            "vision": bool(vision) if vision is not None else infer_vision_capable(mid),
            "tools": bool(tools) if tools is not None else ("gemma3" not in mid.lower()),
            "enabled": True if enabled is None else bool(enabled),
        })
    return out


def _resolved_base_url(row: ModelProvider) -> str:
    url = (row.base_url or (os.environ.get(row.base_url_env, "") if row.base_url_env else "")).strip()
    return url.rstrip("/")


def _resolved_api_key(row: ModelProvider) -> str:
    if row.api_key_enc:
        dec = decrypt_secret(row.api_key_enc)
        if dec:
            return dec
    if row.api_key_env:
        return os.environ.get(row.api_key_env, "").strip()
    return ""


def _resolved_headers(row: ModelProvider) -> dict[str, str]:
    out: dict[str, str] = {"Content-Type": "application/json"}
    for name, env_var in (row.headers_env or {}).items():
        val = os.environ.get(env_var, "").strip()
        if val:
            out[name] = val
    for name, enc_val in (row.headers_enc or {}).items():
        dec = decrypt_secret(enc_val)
        if dec:
            out[name] = dec
    api_key = _resolved_api_key(row)
    if api_key:
        out.setdefault("Authorization", f"Bearer {api_key}")
    return out


def _is_ready(row: ModelProvider) -> bool:
    if not row.enabled:
        return False
    if not _resolved_base_url(row):
        return False
    if row.provider_type != "ollama" and row.api_key_env and not _resolved_api_key(row):
        return False
    return True


def provider_public_view(row: ModelProvider, discovered: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    api_key = _resolved_api_key(row)
    masked = f"••••{api_key[-4:]}" if len(api_key) >= 4 else ("••••" if api_key else "")
    merged_models: list[dict[str, Any]] = []
    seen: set[str] = set()
    saved_map: dict[str, dict[str, Any]] = {
        str(m.get("id") or "").strip(): m
        for m in (row.models or [])
        if isinstance(m, dict) and str(m.get("id") or "").strip()
    }
    for item in [*(row.models or []), *(discovered or [])]:
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        saved = saved_map.get(mid) or item
        is_vision = bool(saved.get("vision")) if saved.get("vision") is not None else infer_vision_capable(mid)
        supports_tools = bool(saved.get("tools")) if saved.get("tools") is not None else ("gemma3" not in mid.lower())
        is_enabled = True if saved.get("enabled") is None else bool(saved.get("enabled"))
        merged_models.append({
            "id": mid,
            "ref": f"{row.provider_id}/{mid}",
            "label": str(saved.get("label") or item.get("label") or mid),
            "vision": is_vision,
            "tools": supports_tools,
            "enabled": is_enabled,
        })

    all_header_keys = sorted(set((row.headers_enc or {}).keys()) | set((row.headers_env or {}).keys()))
    header_status: dict[str, bool] = {}
    for k in all_header_keys:
        enc_val = (row.headers_enc or {}).get(k, "")
        env_var = (row.headers_env or {}).get(k, "")
        header_status[k] = bool(decrypt_secret(enc_val) or (os.environ.get(env_var, "").strip() if env_var else ""))

    return {
        "id": row.provider_id,
        "db_id": row.id,
        "label": row.label,
        "type": row.provider_type,
        "wire_api": row.wire_api or "completions",
        "azure_api_version": row.azure_api_version or "",
        "base_url": _resolved_base_url(row),
        "base_url_env": row.base_url_env,
        "api_key_env": row.api_key_env,
        "api_key_configured": bool(api_key),
        "api_key_preview": masked,
        "headers_configured": header_status,
        "headers_env": dict(row.headers_env or {}),
        "enabled": row.enabled,
        "ready": _is_ready(row),
        "discover_models": row.discover_models,
        "temperature": row.temperature,
        "max_tokens": row.max_tokens,
        "is_inbuilt": row.is_inbuilt,
        "models": merged_models,
        "notes": row.notes,
        "updated_at": iso_utc(row.updated_at),
    }


def _load_seed_template(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {"default_model": get_settings().default_model, "providers": []}
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    local_path = config_path.with_name("providers.local.json")
    local: dict[str, Any] = {}
    if local_path.exists():
        try:
            local = json.loads(local_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            local = {}
    if local.get("default_model"):
        raw["default_model"] = local["default_model"]
    local_map = {p["id"]: p for p in local.get("providers", []) if isinstance(p, dict) and p.get("id")}
    merged_list: list[dict[str, Any]] = []
    for item in raw.get("providers", []):
        pid = item["id"]
        merged = {**item, **local_map.get(pid, {})}
        if "headers" in local_map.get(pid, {}):
            merged["headers"] = {**item.get("headers", {}), **local_map[pid]["headers"]}
        merged_list.append(merged)
    raw["providers"] = merged_list
    return raw


def ensure_default_providers(session: Session, config_path: Path | None = None) -> None:
    """Idempotently seed inbuilt Model Providers & default_model into PostgreSQL."""
    tpl_path = config_path or get_settings().providers_file
    tpl = _load_seed_template(tpl_path)

    # Seed global default_model setting if absent
    default_setting = session.get(SystemSetting, "default_model")
    if not default_setting:
        default_val = os.environ.get("DEFAULT_MODEL") or tpl.get("default_model") or get_settings().default_model
        session.add(SystemSetting(key="default_model", value=str(default_val)))

    changed = False
    for item in tpl.get("providers", []):
        pid = str(item.get("id") or "").strip()
        if not pid:
            continue
        exists = session.exec(select(ModelProvider).where(ModelProvider.provider_id == pid)).first()
        if exists:
            continue
        headers_enc = {
            str(k): encrypt_secret(str(v))
            for k, v in (item.get("headers") or {}).items()
            if v is not None and str(v).strip()
        }
        row = ModelProvider(
            provider_id=pid,
            label=str(item.get("label") or pid),
            provider_type=str(item.get("type") or "openai-compatible"),
            base_url=str(item.get("base_url") or ""),
            base_url_env=str(item.get("base_url_env") or ""),
            api_key_enc=encrypt_secret(str(item.get("api_key") or "")),
            api_key_env=str(item.get("api_key_env") or ""),
            headers_enc=headers_enc,
            headers_env=dict(item.get("headers_env") or {}),
            enabled=bool(item.get("enabled", False)),
            discover_models=bool(item.get("discover_models", False)),
            models=_normalize_models(item.get("models")),
            temperature=float(item.get("temperature", 0.2)),
            max_tokens=item.get("max_tokens"),
            notes=str(item.get("notes") or ""),
            is_inbuilt=True,
        )
        session.add(row)
        changed = True

    if changed or not default_setting:
        session.commit()


class ProviderRegistry:
    """DB-backed Model Provider registry that reads/writes PostgreSQL cleanly across replicas."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = config_path or get_settings().providers_file

    def _session(self) -> Session:
        return Session(db_mod.engine)

    def _ensure_seeded(self, session: Session) -> None:
        if not session.exec(select(ModelProvider.id)).first():
            ensure_default_providers(session, self.config_path)

    @property
    def default_model(self) -> str:
        with self._session() as session:
            self._ensure_seeded(session)
            row = session.get(SystemSetting, "default_model")
            return (row.value if row and row.value else "") or get_settings().default_model

    def set_default_model(self, session: Session, model_ref: str) -> None:
        val = (model_ref or "").strip()
        if not val:
            return
        row = session.get(SystemSetting, "default_model")
        if row:
            row.value = val
            row.updated_at = utcnow()
            session.add(row)
        else:
            session.add(SystemSetting(key="default_model", value=val))

    def reload(self) -> None:
        with self._session() as session:
            ensure_default_providers(session, self.config_path)

    def create(self, payload: dict[str, Any], session: Session | None = None) -> ModelProvider:
        own = session is None
        s = session or self._session()
        try:
            self._ensure_seeded(s)
            label = str(payload.get("label") or "").strip()
            if not label:
                raise ProviderError("Provider label is required.")
            base_slug = slugify_provider_id(str(payload.get("id") or payload.get("provider_id") or label))
            pid = base_slug
            suffix = 2
            while s.exec(select(ModelProvider).where(ModelProvider.provider_id == pid)).first():
                pid = f"{base_slug}-{suffix}"
                suffix += 1

            headers_enc = {
                str(k).strip(): encrypt_secret(str(v))
                for k, v in (payload.get("headers") or {}).items()
                if str(k).strip() and v is not None and str(v).strip()
            }
            raw_ptype = str(payload.get("type") or "").strip()
            ptype = raw_ptype if raw_ptype in ("ollama", "openai-compatible", "azure", "anthropic") else "openai-compatible"
            raw_wire = str(payload.get("wire_api") or "completions").strip()
            wire_api = raw_wire if raw_wire in ("completions", "responses") else "completions"
            temp_val = payload.get("temperature")
            temperature = float(temp_val) if temp_val is not None else 0.2
            max_tok = payload.get("max_tokens")
            row = ModelProvider(
                provider_id=pid,
                label=label,
                provider_type=ptype,
                wire_api=wire_api,
                azure_api_version=str(payload.get("azure_api_version") or "").strip(),
                base_url=str(payload.get("base_url") or "").strip(),
                base_url_env=str(payload.get("base_url_env") or "").strip(),
                api_key_enc=encrypt_secret(str(payload.get("api_key") or "")),
                api_key_env=str(payload.get("api_key_env") or "").strip(),
                headers_enc=headers_enc,
                headers_env=dict(payload.get("headers_env") or {}),
                enabled=bool(payload.get("enabled", True)),
                discover_models=bool(payload.get("discover_models", ptype == "ollama")),
                models=_normalize_models(payload.get("models")),
                temperature=max(0.0, min(2.0, temperature)),
                max_tokens=int(max_tok) if max_tok else None,
                notes=str(payload.get("notes") or "").strip(),
                is_inbuilt=False,
            )
            s.add(row)
            if payload.get("default_model"):
                self.set_default_model(s, str(payload["default_model"]))
            s.commit()
            s.refresh(row)
            return row
        finally:
            if own:
                s.close()

    def update(self, provider_id: str, patch: dict[str, Any], session: Session | None = None) -> ModelProvider:
        own = session is None
        s = session or self._session()
        try:
            self._ensure_seeded(s)
            row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == provider_id)).first()
            if not row:
                raise ProviderError(f"Unknown provider '{provider_id}'")

            if patch.get("label") is not None and str(patch["label"]).strip():
                row.label = str(patch["label"]).strip()
            if patch.get("type") in ("ollama", "openai-compatible", "azure", "anthropic"):
                row.provider_type = str(patch["type"])
            if patch.get("wire_api") in ("completions", "responses"):
                row.wire_api = str(patch["wire_api"])
            if patch.get("azure_api_version") is not None:
                row.azure_api_version = str(patch["azure_api_version"]).strip()
            if patch.get("enabled") is not None:
                row.enabled = bool(patch["enabled"])
            if patch.get("discover_models") is not None:
                row.discover_models = bool(patch["discover_models"])
            if patch.get("base_url") is not None:
                row.base_url = str(patch["base_url"]).strip()
            if patch.get("notes") is not None:
                row.notes = str(patch["notes"]).strip()
            if patch.get("temperature") is not None:
                row.temperature = max(0.0, min(2.0, float(patch["temperature"])))
            if "max_tokens" in patch:
                mt = patch["max_tokens"]
                row.max_tokens = int(mt) if mt else None
            if patch.get("api_key") is not None and str(patch["api_key"]).strip():
                row.api_key_enc = encrypt_secret(str(patch["api_key"]))
            if patch.get("clear_api_key"):
                row.api_key_enc = ""
            if isinstance(patch.get("headers"), dict):
                current_headers = dict(row.headers_enc or {})
                for k, v in patch["headers"].items():
                    key = str(k).strip()
                    if not key:
                        continue
                    if v is None or str(v).strip() == "":
                        current_headers.pop(key, None)
                    else:
                        current_headers[key] = encrypt_secret(str(v))
                row.headers_enc = current_headers
            if isinstance(patch.get("models"), list):
                row.models = _normalize_models(patch["models"])
            if patch.get("default_model"):
                self.set_default_model(s, str(patch["default_model"]))

            row.updated_at = utcnow()
            s.add(row)
            s.commit()
            s.refresh(row)
            return row
        finally:
            if own:
                s.close()

    def reset_inbuilt(self, provider_id: str, session: Session | None = None) -> ModelProvider:
        own = session is None
        s = session or self._session()
        try:
            self._ensure_seeded(s)
            row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == provider_id)).first()
            if not row:
                raise ProviderError(f"Unknown provider '{provider_id}'")
            if not row.is_inbuilt:
                raise ProviderError("Only inbuilt providers can be reset to default.")
            base_tpl = json.loads(self.config_path.read_text(encoding="utf-8"))
            match = next((p for p in base_tpl.get("providers", []) if p.get("id") == provider_id), None)
            if not match:
                raise ProviderError(f"No inbuilt template found for '{provider_id}'.")
            row.label = str(match.get("label") or provider_id)
            row.provider_type = str(match.get("type") or "openai-compatible")
            row.wire_api = str(match.get("wire_api") or "completions")
            row.azure_api_version = str(match.get("azure_api_version") or "")
            row.base_url = str(match.get("base_url") or "")
            row.base_url_env = str(match.get("base_url_env") or "")
            row.api_key_enc = ""
            row.api_key_env = str(match.get("api_key_env") or "")
            row.headers_enc = {}
            row.headers_env = dict(match.get("headers_env") or {})
            row.enabled = bool(match.get("enabled", False))
            row.discover_models = bool(match.get("discover_models", False))
            row.models = _normalize_models(match.get("models"))
            row.temperature = 0.2
            row.max_tokens = None
            row.notes = str(match.get("notes") or "")
            row.updated_at = utcnow()
            s.add(row)
            s.commit()
            s.refresh(row)
            return row
        finally:
            if own:
                s.close()

    def delete(self, provider_id: str, session: Session | None = None) -> None:
        own = session is None
        s = session or self._session()
        try:
            self._ensure_seeded(s)
            row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == provider_id)).first()
            if not row:
                raise ProviderError(f"Unknown provider '{provider_id}'")
            if row.is_inbuilt:
                raise ProviderError("Inbuilt providers cannot be deleted (disable them instead).")
            s.delete(row)
            s.commit()
        finally:
            if own:
                s.close()

    async def discover_models_for_provider(self, row: ModelProvider) -> list[dict[str, Any]]:
        base = _resolved_base_url(row)
        if not base:
            return []
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                if row.provider_type == "ollama":
                    tags_url = base[:-3] + "/api/tags" if base.endswith("/v1") else base + "/api/tags"
                    resp = await client.get(tags_url)
                    if resp.status_code != 200:
                        return []
                    data = resp.json()
                    out: list[dict[str, Any]] = []
                    for m in data.get("models", []):
                        if not (isinstance(m, dict) and m.get("name")):
                            continue
                        mname = str(m["name"])
                        is_vis = infer_vision_capable(mname)
                        tag = "Vision · Ollama" if is_vis else "Ollama"
                        out.append({
                            "id": mname,
                            "label": f"{mname} ({tag})",
                            "vision": is_vis,
                            "tools": "gemma3" not in mname.lower(),
                        })
                    return out
                resp = await client.get(f"{base}/models", headers=_resolved_headers(row))
                if resp.status_code >= 400:
                    return []
                payload = resp.json()
                out_oa: list[dict[str, Any]] = []
                for m in payload.get("data", [])[:30]:
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    mid = str(m["id"])
                    is_vis = infer_vision_capable(mid)
                    out_oa.append({
                        "id": mid,
                        "label": f"{mid} ({row.label})",
                        "vision": is_vis,
                        "tools": True,
                    })
                return out_oa
        except httpx.HTTPError:
            return []

    async def list_public(self, session: Session | None = None) -> dict[str, Any]:
        own = session is None
        s = session or self._session()
        try:
            self._ensure_seeded(s)
            rows = s.exec(select(ModelProvider).order_by(col(ModelProvider.is_inbuilt).desc(), col(ModelProvider.id))).all()
            def_row = s.get(SystemSetting, "default_model")
            default_model = (def_row.value if def_row and def_row.value else "") or get_settings().default_model
        finally:
            if own:
                s.close()

        providers_out: list[dict[str, Any]] = []
        all_models: list[dict[str, Any]] = []
        for row in rows:
            discovered = await self.discover_models_for_provider(row) if row.discover_models and row.enabled else []
            view = provider_public_view(row, discovered=discovered)
            providers_out.append(view)
            if view["ready"]:
                for m in view["models"]:
                    if m.get("enabled", True):
                        all_models.append({**m, "provider_id": row.provider_id, "provider_label": row.label})
        return {
            "default_model": default_model,
            "providers": providers_out,
            "available_models": all_models,
        }

    async def test_provider(self, provider_id: str) -> dict[str, Any]:
        with self._session() as s:
            self._ensure_seeded(s)
            row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == provider_id)).first()
        if not row:
            raise ProviderError(f"Unknown provider '{provider_id}'")
        base = _resolved_base_url(row)
        if not base:
            return {"ok": False, "error": "Base URL is not configured.", "latency_ms": 0, "models": []}
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                if row.provider_type == "ollama":
                    tags_url = base[:-3] + "/api/tags" if base.endswith("/v1") else base + "/api/tags"
                    resp = await client.get(tags_url)
                    latency = int((time.perf_counter() - started) * 1000)
                    if resp.status_code != 200:
                        return {"ok": False, "error": f"HTTP {resp.status_code}", "latency_ms": latency, "models": []}
                    models = [m["name"] for m in resp.json().get("models", [])]
                    return {"ok": True, "latency_ms": latency, "models": models}
                resp = await client.get(f"{base}/models", headers=_resolved_headers(row))
                latency = int((time.perf_counter() - started) * 1000)
                if resp.status_code >= 400:
                    return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}", "latency_ms": latency, "models": []}
                payload = resp.json()
                models = [m.get("id", "") for m in payload.get("data", []) if isinstance(m, dict)][:30]
                return {"ok": True, "latency_ms": latency, "models": models}
        except httpx.HTTPError as exc:
            latency = int((time.perf_counter() - started) * 1000)
            return {"ok": False, "error": str(exc), "latency_ms": latency, "models": []}

    def resolve_model(self, model_ref: str | None) -> tuple[ModelProvider, str]:
        with self._session() as s:
            self._ensure_seeded(s)
            def_row = s.get(SystemSetting, "default_model")
            fallback_default = (def_row.value if def_row and def_row.value else "") or get_settings().default_model
            ref = (model_ref or fallback_default).strip()
            if "/" in ref:
                pid, mid = ref.split("/", 1)
            else:
                pid, mid = "ollama", ref
            row = s.exec(select(ModelProvider).where(ModelProvider.provider_id == pid)).first()
        if not row:
            raise ProviderError(f"Model provider '{pid}' is not configured.")
        if not _is_ready(row):
            raise ProviderError(
                f"Provider '{row.label}' is not enabled or missing credentials/base URL. Configure it in Settings → Model Provider."
            )
        return row, mid

    def build_copilot_byok_config(self, model_ref: str | None) -> dict[str, Any]:
        """Build an official github-copilot-sdk BYOK ProviderConfig dict (docs/auth/byok.md)."""
        row, model_id = self.resolve_model(model_ref)
        base_url = _resolved_base_url(row)
        api_key = _resolved_api_key(row)

        # Custom decrypted HTTP headers (e.g. Pfizer Mule client_id / client_secret)
        custom_headers: dict[str, str] = {}
        for name, env_var in (row.headers_env or {}).items():
            val = os.environ.get(env_var, "").strip()
            if val:
                custom_headers[name] = val
        for name, enc_val in (row.headers_enc or {}).items():
            dec = decrypt_secret(enc_val)
            if dec:
                custom_headers[name] = dec

        ptype = row.provider_type or "openai-compatible"
        wire_api = row.wire_api if row.wire_api in ("completions", "responses") else "completions"

        sdk_type: str
        sdk_model_provider: str
        if ptype == "ollama":
            sdk_type = "openai"
            sdk_model_provider = "ollama"
        elif ptype == "azure":
            sdk_type = "azure"
            sdk_model_provider = "azure_openai"
        elif ptype == "anthropic":
            sdk_type = "anthropic"
            sdk_model_provider = "anthropic"
        else:
            sdk_type = "openai"
            sdk_model_provider = "openai"

        provider_cfg: dict[str, Any] = {
            "type": sdk_type,
            "base_url": base_url,
            "model_provider": sdk_model_provider,
        }
        if sdk_type in ("openai", "azure"):
            provider_cfg["wire_api"] = wire_api
        if api_key:
            provider_cfg["api_key"] = api_key
        if custom_headers:
            provider_cfg["headers"] = custom_headers
        if sdk_type == "azure" and (row.azure_api_version or "").strip():
            provider_cfg["azure"] = {"api_version": row.azure_api_version.strip()}
        if row.max_tokens and row.max_tokens > 0:
            provider_cfg["max_output_tokens"] = int(row.max_tokens)

        matched_model = next(
            (m for m in (row.models or []) if isinstance(m, dict) and str(m.get("id") or "") == model_id),
            None,
        )
        supports_vision = (
            bool(matched_model.get("vision"))
            if matched_model and matched_model.get("vision") is not None
            else infer_vision_capable(model_id)
        )
        supports_tools = (
            bool(matched_model.get("tools"))
            if matched_model and matched_model.get("tools") is not None
            else ("gemma3" not in model_id.lower())
        )

        return {
            "provider_id": row.provider_id,
            "provider_label": row.label,
            "provider_type": ptype,
            "model_id": model_id,
            "model_ref": f"{row.provider_id}/{model_id}",
            "provider_config": provider_cfg,
            "supports_vision": supports_vision,
            "supports_tools": supports_tools,
            "temperature": row.temperature,
        }

    @staticmethod
    def _flatten_multimodal_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        flattened: list[dict[str, Any]] = []
        for m in messages:
            content = m.get("content")
            if isinstance(content, list):
                parts: list[str] = []
                img_count = 0
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    if item.get("type") == "text" and item.get("text"):
                        parts.append(str(item["text"]))
                    elif item.get("type") == "image_url":
                        img_count += 1
                if img_count:
                    parts.append(
                        f"\n[Note: {img_count} screenshot/image attachment(s) were included, but this model is text-only. "
                        "Use a vision-capable model such as muse-glimmer:latest, gemma3:4b, or gpt-4o for direct pixel inspection.]"
                    )
                flattened.append({**m, "content": "\n".join(parts).strip()})
            else:
                flattened.append(m)
        return flattened

    async def stream_chat(
        self,
        model_ref: str | None,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream a chat completion from any DB-configured OpenAI-compatible or Ollama provider."""
        provider, model_id = self.resolve_model(model_ref)
        base = _resolved_base_url(provider)
        headers = _resolved_headers(provider)
        timeout = httpx.Timeout(get_settings().llm_timeout_seconds, connect=10.0)

        active_messages = messages
        active_tools = tools

        for attempt in range(3):
            body: dict[str, Any] = {
                "model": model_id,
                "messages": active_messages,
                "stream": True,
                "temperature": provider.temperature if provider.temperature is not None else 0.2,
            }
            if provider.max_tokens:
                body["max_tokens"] = provider.max_tokens
            if active_tools:
                body["tools"] = active_tools
                body["tool_choice"] = "auto"
            if provider.provider_type == "ollama" and "qwen3" in model_id.lower():
                body["reasoning_effort"] = "none"

            tool_acc: dict[int, dict[str, Any]] = {}
            finish_reason = "stop"
            usage: dict[str, Any] | None = None
            retry_requested = False

            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream(
                        "POST",
                        f"{base}/chat/completions",
                        headers=headers,
                        json=body,
                    ) as resp:
                        if resp.status_code >= 400:
                            err_body = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                            low = err_body.lower()
                            if resp.status_code == 400 and active_tools and "does not support tools" in low and attempt < 2:
                                active_tools = None
                                retry_requested = True
                            elif (
                                resp.status_code == 400
                                and attempt < 2
                                and any(isinstance(m.get("content"), list) for m in active_messages)
                                and any(k in low for k in ("image", "vision", "multimodal", "unsupported", "content"))
                            ):
                                active_messages = self._flatten_multimodal_messages(active_messages)
                                retry_requested = True
                            else:
                                raise ProviderError(f"{provider.label} returned HTTP {resp.status_code}: {err_body}")

                        if not retry_requested:
                            async for line in resp.aiter_lines():
                                if not line or not line.startswith("data:"):
                                    continue
                                raw = line[5:].strip()
                                if raw == "[DONE]":
                                    break
                                try:
                                    chunk = json.loads(raw)
                                except json.JSONDecodeError:
                                    continue
                                if chunk.get("usage"):
                                    usage = chunk["usage"]
                                choices = chunk.get("choices") or []
                                if not choices:
                                    continue
                                choice = choices[0]
                                if choice.get("finish_reason"):
                                    finish_reason = choice["finish_reason"]
                                delta = choice.get("delta") or {}
                                text = delta.get("content")
                                if text:
                                    yield {"type": "token", "text": text}
                                for tc in delta.get("tool_calls") or []:
                                    idx = int(tc.get("index", 0))
                                    entry = tool_acc.setdefault(
                                        idx,
                                        {
                                            "id": tc.get("id") or f"call_{idx}_{int(time.time() * 1000)}",
                                            "type": "function",
                                            "function": {"name": "", "arguments": ""},
                                        },
                                    )
                                    if tc.get("id"):
                                        entry["id"] = tc["id"]
                                    fn = tc.get("function") or {}
                                    if fn.get("name"):
                                        entry["function"]["name"] += fn["name"]
                                    if fn.get("arguments"):
                                        entry["function"]["arguments"] += fn["arguments"]
            except httpx.HTTPError as exc:
                raise ProviderError(f"Could not reach {provider.label} at {base}: {exc}") from exc

            if retry_requested:
                continue

            if tool_acc:
                ordered = [tool_acc[i] for i in sorted(tool_acc)]
                yield {"type": "tool_calls", "calls": ordered}
            yield {"type": "finish", "reason": finish_reason, "usage": usage}
            return


_registry: ProviderRegistry | None = None


def get_provider_registry() -> ProviderRegistry:
    global _registry
    if _registry is None:
        _registry = ProviderRegistry(get_settings().providers_file)
    return _registry
