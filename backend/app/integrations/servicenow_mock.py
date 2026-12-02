"""Mock ServiceNow connector backed by the local ``sn_*`` tables.

Behaves like the ServiceNow Table API from the caller's perspective: records use
ServiceNow field names, numbers are generated (INC/CHG/RITM), and writes persist.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, func, or_, select

from ..db import engine
from ..models import SnChangeRequest, SnCmdbCi, SnIncident, SnRequestItem, iso_utc, utcnow
from .base import ConnectorError, Record

ACTIVE_STATES = ("New", "In Progress", "On Hold")
PRIORITIES = ("1 - Critical", "2 - High", "3 - Moderate", "4 - Low")


def _iso(value: datetime | None) -> str | None:
    return iso_utc(value)


def _record(row: Any) -> Record:
    data = row.model_dump()
    for key, value in data.items():
        if isinstance(value, datetime):
            data[key] = _iso(value)
    return data


def _same(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _next_number(session: Session, model: Any, prefix: str, start: int) -> str:
    count = session.exec(select(func.count()).select_from(model)).one()
    return f"{prefix}{start + count + 1:07d}"


class MockServiceNow:
    name = "ServiceNow (mock)"

    async def search_cmdb(self, query: str, limit: int = 20) -> list[Record]:
        q = f"%{query.strip()}%"
        with Session(engine) as s:
            rows = s.exec(
                select(SnCmdbCi)
                .where(or_(col(SnCmdbCi.name).ilike(q), col(SnCmdbCi.number).ilike(q), col(SnCmdbCi.service).ilike(q)))
                .order_by(SnCmdbCi.name)
                .limit(limit)
            ).all()
            return [_record(r) for r in rows]

    async def get_ci(self, sys_id: str) -> Record | None:
        with Session(engine) as s:
            row = s.get(SnCmdbCi, sys_id)
            return _record(row) if row else None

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
    ) -> list[Record]:
        if not assignment_group.strip():
            return []
        with Session(engine) as s:
            stmt = select(SnIncident).where(func.lower(SnIncident.assignment_group) == assignment_group.strip().lower())
            if state == "active":
                stmt = stmt.where(col(SnIncident.state).in_(ACTIVE_STATES))
            elif state == "resolved":
                stmt = stmt.where(col(SnIncident.state).in_(("Resolved", "Closed")))
            elif state and state != "all":
                stmt = stmt.where(func.lower(SnIncident.state) == state.lower())
            if priority:
                stmt = stmt.where(col(SnIncident.priority).startswith(priority[:1]))
            if assigned_to:
                stmt = stmt.where(func.lower(SnIncident.assigned_to) == assigned_to.lower())
            if opened_by:
                stmt = stmt.where(func.lower(SnIncident.opened_by) == opened_by.lower())
            if query:
                q = f"%{query.strip()}%"
                stmt = stmt.where(
                    or_(col(SnIncident.short_description).ilike(q), col(SnIncident.number).ilike(q), col(SnIncident.description).ilike(q))
                )
            rows = s.exec(stmt.order_by(col(SnIncident.priority), col(SnIncident.updated_at).desc()).limit(limit)).all()
            return [
                _record(r)
                for r in rows
                if (not service.strip() or _same(r.service, service)) and (not offering.strip() or _same(r.offering, offering))
            ]

    async def get_incident(self, number: str) -> Record | None:
        with Session(engine) as s:
            row = s.exec(select(SnIncident).where(func.upper(SnIncident.number) == number.strip().upper())).first()
            return _record(row) if row else None

    async def create_incident(self, fields: Record, actor: str) -> Record:
        with Session(engine) as s:
            priority = fields.get("priority") or "3 - Moderate"
            if priority not in PRIORITIES:
                priority = next((p for p in PRIORITIES if p.startswith(str(priority)[:1])), "3 - Moderate")
            row = SnIncident(
                sys_id=uuid.uuid4().hex,
                number=_next_number(s, SnIncident, "INC", 13000),
                short_description=fields["short_description"],
                description=fields.get("description", ""),
                priority=priority,
                state="New",
                assignment_group=fields["assignment_group"],
                assigned_to=fields.get("assigned_to", ""),
                caller=actor,
                opened_by=actor,
                service=fields.get("service", ""),
                offering=fields.get("offering", ""),
                cmdb_ci=fields.get("cmdb_ci", ""),
                category=fields.get("category", ""),
                work_notes=[{"author": actor, "at": _iso(utcnow()), "text": "Created via Optimus copilot."}],
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return _record(row)

    async def update_incident(self, number: str, fields: Record, actor: str) -> Record:
        allowed = {"state", "priority", "assigned_to", "short_description", "description"}
        with Session(engine) as s:
            row = s.exec(select(SnIncident).where(func.upper(SnIncident.number) == number.strip().upper())).first()
            if not row:
                raise ConnectorError(f"Incident {number} not found")
            changes = {k: v for k, v in fields.items() if k in allowed and v not in (None, "")}
            for key, value in changes.items():
                setattr(row, key, value)
            if changes.get("state") in ("Resolved", "Closed"):
                row.resolved_at = utcnow()
            row.updated_at = utcnow()
            row.work_notes = [
                *row.work_notes,
                {"author": actor, "at": _iso(utcnow()), "text": "Updated via Optimus: " + ", ".join(f"{k}={v}" for k, v in changes.items())},
            ]
            s.add(row)
            s.commit()
            s.refresh(row)
            return _record(row)

    async def add_work_note(self, number: str, note: str, actor: str) -> Record:
        with Session(engine) as s:
            row = s.exec(select(SnIncident).where(func.upper(SnIncident.number) == number.strip().upper())).first()
            if not row:
                raise ConnectorError(f"Incident {number} not found")
            row.work_notes = [*row.work_notes, {"author": actor, "at": _iso(utcnow()), "text": note}]
            row.updated_at = utcnow()
            s.add(row)
            s.commit()
            s.refresh(row)
            return _record(row)

    async def list_changes(self, assignment_group: str, *, state: str = "", limit: int = 50) -> list[Record]:
        with Session(engine) as s:
            stmt = select(SnChangeRequest).where(
                func.lower(SnChangeRequest.assignment_group) == assignment_group.strip().lower()
            )
            if state:
                stmt = stmt.where(func.lower(SnChangeRequest.state) == state.lower())
            rows = s.exec(stmt.order_by(col(SnChangeRequest.planned_start).desc()).limit(limit)).all()
            return [_record(r) for r in rows]

    async def get_change(self, number: str) -> Record | None:
        with Session(engine) as s:
            row = s.exec(select(SnChangeRequest).where(func.upper(SnChangeRequest.number) == number.strip().upper())).first()
            return _record(row) if row else None

    async def create_change(self, fields: Record, actor: str) -> Record:
        def parse(value: Any) -> datetime | None:
            if not value:
                return None
            try:
                from datetime import timezone
                dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                return None

        with Session(engine) as s:
            row = SnChangeRequest(
                sys_id=uuid.uuid4().hex,
                number=_next_number(s, SnChangeRequest, "CHG", 30200),
                short_description=fields["short_description"],
                description=fields.get("description", ""),
                type=fields.get("type") or "Normal",
                state="New",
                risk=fields.get("risk") or "Moderate",
                assignment_group=fields["assignment_group"],
                requested_by=actor,
                cmdb_ci=fields.get("cmdb_ci", ""),
                implementation_plan=fields.get("implementation_plan", ""),
                backout_plan=fields.get("backout_plan", ""),
                test_plan=fields.get("test_plan", ""),
                planned_start=parse(fields.get("planned_start")),
                planned_end=parse(fields.get("planned_end")),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return _record(row)

    async def list_requests(self, assignment_group: str, *, limit: int = 50) -> list[Record]:
        with Session(engine) as s:
            rows = s.exec(
                select(SnRequestItem)
                .where(func.lower(SnRequestItem.assignment_group) == assignment_group.strip().lower())
                .order_by(col(SnRequestItem.opened_at).desc())
                .limit(limit)
            ).all()
            return [_record(r) for r in rows]
