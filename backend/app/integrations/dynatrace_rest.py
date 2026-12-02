"""Live Dynatrace connector (Environment API v2). Enable with DYNATRACE_MODE=rest.

Not exercised by the demo; uses `/api/v2/problems`, `/api/v2/metrics/query`
and `/api/v2/entities/{id}` with an `Api-Token` (scopes: problems.read,
metrics.read, entities.read).
"""

import os

import httpx

from .base import METRICS, ConnectorError, Record

METRIC_SELECTORS = {
    "response_time": "builtin:service.response.time:avg:toUnit(MicroSecond,MilliSecond)",
    "failure_rate": "builtin:service.errors.total.rate:avg",
    "throughput": "builtin:service.requestCount.total:value:rate(1m)",
    "cpu": "builtin:host.cpu.usage:avg",
}


class RestDynatrace:
    name = "Dynatrace"

    def __init__(self) -> None:
        base = os.environ.get("DYNATRACE_ENV_URL", "").rstrip("/")
        token = os.environ.get("DYNATRACE_API_TOKEN", "")
        self.client = httpx.AsyncClient(base_url=base, headers={"Authorization": f"Api-Token {token}"}, timeout=30)

    async def _get(self, path: str, params: dict) -> dict:
        resp = await self.client.get(path, params=params)
        if resp.status_code >= 400:
            raise ConnectorError(f"Dynatrace {path} failed: HTTP {resp.status_code}")
        return resp.json()

    async def list_problems(self, entity: str, *, status: str = "", hours: int = 72) -> list[Record]:
        selector = f'entityId("{entity}")'
        params = {"from": f"now-{hours}h", "entitySelector": selector, "pageSize": 50}
        if status:
            params["problemSelector"] = f'status("{status.lower()}")'
        data = await self._get("/api/v2/problems", params)
        return [
            {
                "problem_id": p["problemId"],
                "display_id": p["displayId"],
                "title": p["title"],
                "severity": p["severityLevel"],
                "status": p["status"],
                "impact": p["impactLevel"],
                "entity": entity,
                "root_cause": (p.get("rootCauseEntity") or {}).get("name", ""),
                "affected_users": 0,
                "start_time": p["startTime"],
                "end_time": p.get("endTime"),
            }
            for p in data.get("problems", [])
        ]

    async def get_metrics(self, entity: str, metric: str, *, hours: int = 6) -> Record:
        meta = METRICS.get(metric, METRICS["response_time"])
        selector = METRIC_SELECTORS.get(metric, METRIC_SELECTORS["response_time"])
        data = await self._get(
            "/api/v2/metrics/query",
            {"metricSelector": selector, "entitySelector": f'entityId("{entity}")', "from": f"now-{hours}h", "resolution": "10m"},
        )
        series = (data.get("result") or [{}])[0].get("data") or [{}]
        ts, values = series[0].get("timestamps", []), series[0].get("values", [])
        points = [{"t": t, "v": v} for t, v in zip(ts, values) if v is not None]
        baseline = sorted(p["v"] for p in points)[len(points) // 2] if points else None
        return {"entity": entity, "metric": metric, **meta, "points": points, "baseline": baseline}

    async def get_entity(self, entity: str) -> Record | None:
        data = await self._get(f"/api/v2/entities/{entity}", {})
        problems = await self.list_problems(entity, status="OPEN")
        return {
            "entityId": data.get("entityId", entity),
            "displayName": data.get("displayName", entity),
            "type": data.get("type", ""),
            "health": "HEALTHY" if not problems else "DEGRADED",
            "open_problems": len(problems),
        }
