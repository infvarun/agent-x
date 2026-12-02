"""Admin CRUD & connectivity API for PostgreSQL-backed Model Providers."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlmodel import Session, select

from ..auth import get_current_user, record_audit, require_admin
from ..db import get_session
from ..harness.copilot_sdk_runtime import get_copilot_sdk_status
from ..harness.providers import ProviderError, get_provider_registry
from ..models import ModelProvider, User

router = APIRouter(prefix="/api/providers", tags=["providers"])


class CreateProviderRequest(BaseModel):
    label: str
    id: str | None = None
    type: str = "openai-compatible"  # "ollama" | "openai-compatible" | "azure" | "anthropic"
    wire_api: str = "completions"    # "completions" | "responses" (Copilot SDK BYOK wire_api)
    azure_api_version: str = ""
    base_url: str = ""
    api_key: str = ""
    headers: dict[str, str] = {}
    enabled: bool = True
    discover_models: bool = False
    temperature: float = 0.2
    max_tokens: int | None = None
    models: list[dict[str, Any]] = []
    notes: str = ""
    default_model: str | None = None


class UpdateProviderRequest(BaseModel):
    label: str | None = None
    type: str | None = None
    wire_api: str | None = None
    azure_api_version: str | None = None
    enabled: bool | None = None
    discover_models: bool | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    headers: dict[str, str | None] | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    models: list[dict[str, Any]] | None = None
    notes: str | None = None
    default_model: str | None = None


@router.get("/sdk-status")
async def sdk_status(_: User = Depends(get_current_user)) -> dict[str, Any]:
    """Return official github-copilot-sdk BYOK runtime version & connectivity."""
    return await get_copilot_sdk_status(ensure_started=False)


async def _with_sdk_status(payload: dict[str, Any]) -> dict[str, Any]:
    payload["sdk_status"] = await get_copilot_sdk_status(ensure_started=False)
    return payload


@router.get("")
async def list_providers(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return await _with_sdk_status(await get_provider_registry().list_public(session=session))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: CreateProviderRequest,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    registry = get_provider_registry()
    try:
        created = registry.create(body.model_dump(), session=session)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        user.id,
        "provider.create",
        created.provider_id,
        {"label": created.label, "type": created.provider_type, "base_url": created.base_url},
    )
    session.commit()
    payload = await _with_sdk_status(await registry.list_public(session=session))
    return {**payload, "created_id": created.provider_id}


@router.put("/{provider_id}")
async def update_provider(
    provider_id: str,
    body: UpdateProviderRequest,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    registry = get_provider_registry()
    try:
        patch = body.model_dump(exclude_unset=True)
        registry.update(provider_id, patch, session=session)
    except ProviderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    record_audit(
        session,
        user.id,
        "provider.update",
        provider_id,
        {"enabled": body.enabled, "base_url": body.base_url, "default_model": body.default_model},
    )
    session.commit()
    return await _with_sdk_status(await registry.list_public(session=session))


@router.post("/{provider_id}/reset")
async def reset_provider(
    provider_id: str,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    registry = get_provider_registry()
    try:
        registry.reset_inbuilt(provider_id, session=session)
    except ProviderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(session, user.id, "provider.reset", provider_id)
    session.commit()
    return await _with_sdk_status(await registry.list_public(session=session))


@router.delete("/{provider_id}")
async def delete_provider(
    provider_id: str,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    registry = get_provider_registry()
    try:
        registry.delete(provider_id, session=session)
    except ProviderError as exc:
        code = 404 if "Unknown" in str(exc) else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    record_audit(session, user.id, "provider.delete", provider_id)
    session.commit()
    return await _with_sdk_status(await registry.list_public(session=session))


@router.post("/{provider_id}/test")
async def test_provider(
    provider_id: str,
    _: User = Depends(require_admin),
) -> dict[str, Any]:
    try:
        return await get_provider_registry().test_provider(provider_id)
    except ProviderError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{provider_id}/discover")
async def discover_provider_models(
    provider_id: str,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Query the live provider endpoint (/api/tags or /models) and merge discovered models into PostgreSQL."""
    registry = get_provider_registry()
    row = session.exec(select(ModelProvider).where(ModelProvider.provider_id == provider_id)).first()
    if not row:
        raise HTTPException(status_code=404, detail=f"Unknown provider '{provider_id}'")
    found = await registry.discover_models_for_provider(row)
    if found:
        existing_ids = {str(m.get("id")) for m in (row.models or []) if isinstance(m, dict)}
        merged = list(row.models or [])
        for m in found:
            if m["id"] not in existing_ids:
                merged.append(m)
        registry.update(provider_id, {"models": merged}, session=session)
        record_audit(session, user.id, "provider.discover", provider_id, {"discovered_count": len(found)})
        session.commit()
    payload = await _with_sdk_status(await registry.list_public(session=session))
    return {**payload, "discovered_count": len(found)}
