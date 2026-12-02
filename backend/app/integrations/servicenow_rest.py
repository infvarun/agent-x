"""Live ServiceNow connector (Table API). Enable with SERVICENOW_MODE=rest.

Not exercised by the demo; written against the documented Table API
(`/api/now/table/{table}`) using basic auth or an OAuth bearer token.
"""

import os
from typing import Any

import httpx

from .base import ConnectorError, Record

ACTIVE_QUERY = "active=true"


class RestServiceNow:
    name = "ServiceNow"

    def __init__(self) -> None:
        self.base_url = os.environ.get("SERVICENOW_INSTANCE_URL", "").rstrip("/")
        token = os.environ.get("SERVICENOW_TOKEN")
        auth = None if token else (os.environ.get("SERVICENOW_USER", ""), os.environ.get("SERVICENOW_PASSWORD", ""))
        headers = {"Accept": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        self.client = httpx.AsyncClient(base_url=self.base_url, auth=auth, headers=headers, timeout=30)

    async def _get(self, table: str, query: str, limit: int, fields: str = "") -> list[Record]:
        params: dict[str, Any] = {"sysparm_query": query, "sysparm_limit": limit, "sysparm_display_value": "true"}
        if fields:
            params["sysparm_fields"] = fields
        resp = await self.client.get(f"/api/now/table/{table}", params=params)
        if resp.status_code >= 400:
            raise ConnectorError(f"ServiceNow {table} query failed: HTTP {resp.status_code}")
        return resp.json().get("result", [])

    async def _write(self, method: str, path: str, body: Record) -> Record:
        resp = await self.client.request(method, path, json=body, params={"sysparm_display_value": "true"})
        if resp.status_code >= 400:
            raise ConnectorError(f"ServiceNow write failed: HTTP {resp.status_code} {resp.text[:200]}")
        return resp.json().get("result", {})

    async def search_cmdb(self, query: str, limit: int = 20) -> list[Record]:
        q = f"nameLIKE{query}^ORnumberLIKE{query}"
        return await self._get("cmdb_ci_service", q, limit)

    async def get_ci(self, sys_id: str) -> Record | None:
        rows = await self._get("cmdb_ci_service", f"sys_id={sys_id}", 1)
        return rows[0] if rows else None

    async def list_incidents(self, assignment_group: str, *, service: str = "", offering: str = "", state: str = "active",
                             priority: str = "", assigned_to: str = "", opened_by: str = "", query: str = "", limit: int = 50) -> list[Record]:
        parts = [f"assignment_group.name={assignment_group}"]
        if state == "active":
            parts.append(ACTIVE_QUERY)
        elif state == "resolved":
            parts.append("stateIN6,7")
        if service:
            parts.append(f"business_service.name={service}")
        if offering:
            parts.append(f"service_offering.name={offering}")
        if priority:
            parts.append(f"priority={priority[:1]}")
        if assigned_to:
            parts.append(f"assigned_to.name={assigned_to}")
        if opened_by:
            parts.append(f"opened_by.name={opened_by}")
        if query:
            parts.append(f"short_descriptionLIKE{query}^ORnumberLIKE{query}")
        return await self._get("incident", "^".join(parts) + "^ORDERBYpriority", limit)

    async def get_incident(self, number: str) -> Record | None:
        rows = await self._get("incident", f"number={number}", 1)
        return rows[0] if rows else None

    async def create_incident(self, fields: Record, actor: str) -> Record:
        body = {**fields, "assignment_group": fields.get("assignment_group"), "caller_id": actor}
        return await self._write("POST", "/api/now/table/incident", body)

    async def update_incident(self, number: str, fields: Record, actor: str) -> Record:
        current = await self.get_incident(number)
        if not current:
            raise ConnectorError(f"Incident {number} not found")
        return await self._write("PATCH", f"/api/now/table/incident/{current['sys_id']}", fields)

    async def add_work_note(self, number: str, note: str, actor: str) -> Record:
        return await self.update_incident(number, {"work_notes": note}, actor)

    async def list_changes(self, assignment_group: str, *, state: str = "", limit: int = 50) -> list[Record]:
        q = f"assignment_group.name={assignment_group}" + (f"^state={state}" if state else "")
        return await self._get("change_request", q + "^ORDERBYDESCstart_date", limit)

    async def get_change(self, number: str) -> Record | None:
        rows = await self._get("change_request", f"number={number}", 1)
        return rows[0] if rows else None

    async def create_change(self, fields: Record, actor: str) -> Record:
        body = {**fields, "start_date": fields.get("planned_start"), "end_date": fields.get("planned_end")}
        return await self._write("POST", "/api/now/table/change_request", body)

    async def list_requests(self, assignment_group: str, *, limit: int = 50) -> list[Record]:
        return await self._get("sc_req_item", f"assignment_group.name={assignment_group}^active=true", limit)
