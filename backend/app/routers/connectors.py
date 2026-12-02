"""Multi-DB Connector Catalog, Live DB Tester/Schema Explorer & Reusable Custom Python Connectors API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlmodel import Session

from ..auth import get_current_user, record_audit
from ..db import get_session
from ..harness.db_connectors import (
    inspect_db_connector_schema,
    list_db_catalog,
    query_db_connector_readonly,
    test_db_connection,
)
from ..harness.python_connectors import (
    ConnectorError,
    connector_view,
    create_custom_connector,
    delete_custom_connector,
    list_custom_connectors,
    run_python_connector,
    update_custom_connector,
)
from ..models import CustomConnector, User

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


class DbConnectionPayload(BaseModel):
    db_type: str = "postgresql"
    host: str = ""
    port: int | str | None = None
    database: str = ""
    username: str = ""
    schema_name: str = ""
    schema: str = ""
    ssl_mode: str = "prefer"
    vault_secret_id: int | None = None
    vault_secret_slug: str | None = None
    extra_params: dict[str, Any] = {}
    table_filter: str = ""
    sql: str = ""
    limit: int = 100


class CreateCustomConnectorRequest(BaseModel):
    name: str
    code: str
    slug: str | None = None
    category: str = "custom"
    description: str = ""
    icon: str = "code"
    scope: str = "global"
    scope_team_id: int | None = None
    scope_app_id: int | None = None
    config_schema: list[dict[str, Any]] = []
    secret_keys: list[str] = []


class UpdateCustomConnectorRequest(BaseModel):
    name: str | None = None
    code: str | None = None
    category: str | None = None
    description: str | None = None
    scope: str | None = None
    config_schema: list[dict[str, Any]] | None = None
    secret_keys: list[str] | None = None
    enabled: bool | None = None


class RunCustomConnectorRequest(BaseModel):
    config: dict[str, Any] = {}
    vault_bindings: dict[str, int | str] = {}
    params: dict[str, Any] = {}


def _to_conn_cfg(body: DbConnectionPayload) -> dict[str, Any]:
    return {
        "db_type": body.db_type,
        "host": body.host,
        "port": body.port,
        "database": body.database,
        "username": body.username,
        "schema": (body.schema or body.schema_name or "").strip(),
        "ssl_mode": body.ssl_mode,
        "vault_secret_id": body.vault_secret_id,
        "vault_secret_slug": body.vault_secret_slug,
        **(body.extra_params or {}),
    }


@router.get("/db-catalog")
def get_db_catalog(_: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    return list_db_catalog()


@router.post("/db/test")
def post_test_db(
    body: DbConnectionPayload,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    res = test_db_connection(session, _to_conn_cfg(body))
    record_audit(session, user.id, "db.test", f"{body.db_type}:{body.host}/{body.database}", {"ok": res.get("ok")})
    session.commit()
    return res


@router.post("/db/schema")
def post_db_schema(
    body: DbConnectionPayload,
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return inspect_db_connector_schema(session, _to_conn_cfg(body), table_filter=body.table_filter)


@router.post("/db/query")
def post_db_query(
    body: DbConnectionPayload,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if not body.sql.strip():
        raise HTTPException(status_code=400, detail="SQL query is required.")
    res = query_db_connector_readonly(session, _to_conn_cfg(body), body.sql, limit=body.limit)
    record_audit(session, user.id, "db.query", f"{body.db_type}:{body.database}", {"ok": res.get("ok")})
    session.commit()
    return res


@router.get("/custom")
def get_custom_connectors(
    team_id: int | None = Query(default=None),
    app_id: int | None = Query(default=None),
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    return list_custom_connectors(session, team_id=team_id, app_id=app_id)


@router.post("/custom", status_code=status.HTTP_201_CREATED)
def post_custom_connector(
    body: CreateCustomConnectorRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = create_custom_connector(
            session,
            name=body.name,
            code=body.code,
            slug=body.slug,
            category=body.category,
            description=body.description,
            icon=body.icon,
            scope=body.scope,
            scope_team_id=body.scope_team_id,
            scope_app_id=body.scope_app_id,
            config_schema=body.config_schema,
            secret_keys=body.secret_keys,
            created_by=user.name,
        )
    except ConnectorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        session,
        user.id,
        "connector.create",
        row.slug,
        {"name": row.name, "category": row.category, "scope": row.scope},
    )
    session.commit()
    return connector_view(row)


@router.patch("/custom/{connector_id}")
def patch_custom_connector(
    connector_id: int,
    body: UpdateCustomConnectorRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    try:
        row = update_custom_connector(session, connector_id, body.model_dump(exclude_unset=True))
    except ConnectorError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    record_audit(session, user.id, "connector.update", row.slug)
    session.commit()
    return connector_view(row)


@router.delete("/custom/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_custom_connector(
    connector_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    try:
        slug = delete_custom_connector(session, connector_id)
    except ConnectorError as exc:
        code = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    record_audit(session, user.id, "connector.delete", slug)
    session.commit()


@router.post("/custom/{connector_id}/test")
async def post_test_custom_connector(
    connector_id: int,
    body: RunCustomConnectorRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(CustomConnector, connector_id)
    if not row:
        raise HTTPException(status_code=404, detail="Custom connector not found")
    res = await run_python_connector(
        session,
        row,
        body.config,
        body.vault_bindings,
        action="test",
        params=body.params,
    )
    record_audit(session, user.id, "connector.test", row.slug, {"ok": res.get("ok")})
    session.commit()
    return res


@router.post("/custom/{connector_id}/execute")
async def post_execute_custom_connector(
    connector_id: int,
    body: RunCustomConnectorRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(CustomConnector, connector_id)
    if not row:
        raise HTTPException(status_code=404, detail="Custom connector not found")
    res = await run_python_connector(
        session,
        row,
        body.config,
        body.vault_bindings,
        action="execute",
        params=body.params,
    )
    record_audit(session, user.id, "connector.execute", row.slug, {"ok": res.get("ok")})
    session.commit()
    return res
