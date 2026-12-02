"""Connector interfaces.

Every integration (mock or real) implements one of these protocols. The API
routers and the agent tools only ever talk to these interfaces, so swapping the
mock store for a live ServiceNow / Dynatrace tenant is a configuration change.

Records are plain JSON-serialisable dicts using ServiceNow / Dynatrace field
names, so the same shapes flow to the UI and into the model's context.
"""

from typing import Any, Protocol

Record = dict[str, Any]


class ITSMConnector(Protocol):
    name: str

    async def search_cmdb(self, query: str, limit: int = 20) -> list[Record]: ...
    async def get_ci(self, sys_id: str) -> Record | None: ...

    async def list_incidents(
        self,
        assignment_group: str,
        *,
        service: str = "",
        offering: str = "",
        state: str = "active",
        priority: str = "",
        assigned_to: str = "",
        opened_by: str = "",
        query: str = "",
        limit: int = 50,
    ) -> list[Record]: ...
    async def get_incident(self, number: str) -> Record | None: ...
    async def create_incident(self, fields: Record, actor: str) -> Record: ...
    async def update_incident(self, number: str, fields: Record, actor: str) -> Record: ...
    async def add_work_note(self, number: str, note: str, actor: str) -> Record: ...

    async def list_changes(self, assignment_group: str, *, state: str = "", limit: int = 50) -> list[Record]: ...
    async def get_change(self, number: str) -> Record | None: ...
    async def create_change(self, fields: Record, actor: str) -> Record: ...

    async def list_requests(self, assignment_group: str, *, limit: int = 50) -> list[Record]: ...


class ObservabilityConnector(Protocol):
    name: str

    async def list_problems(self, entity: str, *, status: str = "", hours: int = 72) -> list[Record]: ...
    async def get_metrics(self, entity: str, metric: str, *, hours: int = 6) -> Record: ...
    async def get_entity(self, entity: str) -> Record | None: ...


METRICS: dict[str, dict[str, str]] = {
    "response_time": {"label": "Response time", "unit": "ms"},
    "failure_rate": {"label": "Failure rate", "unit": "%"},
    "throughput": {"label": "Throughput", "unit": "req/min"},
    "cpu": {"label": "Host CPU", "unit": "%"},
}


class ConnectorError(RuntimeError):
    pass
