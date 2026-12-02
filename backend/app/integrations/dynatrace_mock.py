"""Mock Dynatrace connector: problems from ``dt_problem`` + synthetic timeseries.

Metrics are generated deterministically per entity from a baseline; entities
with an OPEN problem show a matching anomaly in the most recent part of the
window so the copilot's evidence is internally consistent.
"""

import hashlib
import math
from datetime import timedelta

from sqlmodel import Session, col, select

from ..db import engine
from ..models import DtProblem, iso_utc, utcnow
from .base import METRICS, Record
from .mock_data import BASELINES
from .servicenow_mock import _record


def _noise(entity: str, metric: str, i: int) -> float:
    digest = hashlib.sha256(f"{entity}:{metric}:{i}".encode()).digest()
    return (digest[0] / 255.0) - 0.5  # -0.5 .. 0.5


class MockDynatrace:
    name = "Dynatrace (mock)"

    async def list_problems(self, entity: str, *, status: str = "", hours: int = 72) -> list[Record]:
        if not entity.strip():
            return []
        since = utcnow() - timedelta(hours=hours)
        with Session(engine) as s:
            stmt = select(DtProblem).where(DtProblem.entity == entity.strip())
            if status:
                stmt = stmt.where(DtProblem.status == status.upper())
            rows = s.exec(stmt.order_by(col(DtProblem.start_time).desc())).all()
            return [_record(r) for r in rows if r.status == "OPEN" or r.start_time >= since]

    async def get_metrics(self, entity: str, metric: str, *, hours: int = 6) -> Record:
        meta = METRICS.get(metric, METRICS["response_time"])
        base = BASELINES.get(entity.strip())
        if base is None:
            return {"entity": entity, "metric": metric, **meta, "points": [], "baseline": None}
        baseline = dict(zip(METRICS.keys(), base))[metric if metric in METRICS else "response_time"]
        problems = await self.list_problems(entity, status="OPEN")
        severities = {p["severity"] for p in problems}
        anomaly = {
            "response_time": "PERFORMANCE" in severities,
            "failure_rate": "ERROR" in severities or "AVAILABILITY" in severities,
            "throughput": "AVAILABILITY" in severities,
            "cpu": "PERFORMANCE" in severities,
        }[metric if metric in METRICS else "response_time"]
        onset = min((p["start_time"] for p in problems), default=None)

        points = []
        steps = 36
        now = utcnow()
        step = timedelta(hours=hours) / steps
        for i in range(steps + 1):
            t = now - timedelta(hours=hours) + step * i
            daily = 1 + 0.08 * math.sin((t.hour + t.minute / 60) / 24 * 2 * math.pi)
            value = baseline * daily * (1 + 0.12 * _noise(entity, metric, i))
            ts = iso_utc(t) or ""
            if anomaly and onset and ts >= onset:
                factor = {"response_time": 3.1, "failure_rate": 6.0, "throughput": 0.35, "cpu": 1.7}[metric]
                value *= factor
            points.append({"t": ts, "v": round(value, 2)})
        return {"entity": entity, "metric": metric, **meta, "points": points, "baseline": baseline}

    async def get_entity(self, entity: str) -> Record | None:
        if entity.strip() not in BASELINES:
            return None
        problems = await self.list_problems(entity, status="OPEN")
        health = "HEALTHY" if not problems else ("CRITICAL" if any(p["severity"] in ("AVAILABILITY", "ERROR") for p in problems) else "DEGRADED")
        return {
            "entityId": entity,
            "displayName": entity.replace("SERVICE-", "").replace("-", " ").title(),
            "type": "SERVICE",
            "health": health,
            "open_problems": len(problems),
        }
