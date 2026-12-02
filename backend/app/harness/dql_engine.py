"""Mock Dynatrace Grail DQL parser & executor over PostgreSQL `dt_log`.

Supports realistic DQL queries authored by Analyzer Agent:
  fetch logs
  | filter dt.entity.service == "SERVICE-PSP-CHECKOUT" and loglevel == "ERROR"
  | filter contains(content, "Hikari")
  | summarize count() by service.name
  | sort timestamp desc
  | limit 20
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from typing import Any

from sqlmodel import Session, col, select

from ..models import DtLog, iso_utc, utcnow

_DURATION_RE = re.compile(r"now\(\)\s*-\s*(\d+)\s*([mhd])", re.I)


def _row_dict(row: DtLog) -> dict[str, Any]:
    return {
        "timestamp": iso_utc(row.timestamp) or "",
        "dt.entity.service": row.entity,
        "service.name": row.service_name,
        "loglevel": row.loglevel,
        "status_code": row.status_code,
        "trace_id": row.trace_id,
        "host": row.host,
        "content": row.content,
    }


def _match_condition(rec: dict[str, Any], cond: str) -> bool:
    c = cond.strip()
    if not c:
        return True

    # contains(field, "needle") or matchesPhrase(content, "needle")
    m = re.match(r"(?:contains|matchesPhrase)\s*\(\s*([\w.]+)\s*,\s*['\"]([^'\"]+)['\"]\s*\)", c, re.I)
    if m:
        field, needle = m.group(1), m.group(2).lower()
        val = str(rec.get(field) or rec.get("content") or "").lower()
        return needle in val

    # field == "value" / != / >= / <= / > / <
    m = re.match(r"([\w.]+)\s*(==|!=|>=|<=|>|<)\s*['\"]?([^'\"]+)['\"]?$", c)
    if m:
        field, op, raw_val = m.group(1), m.group(2), m.group(3).strip()
        field_alias = {
            "entity": "dt.entity.service",
            "service": "service.name",
            "level": "loglevel",
            "status": "status_code",
            "message": "content",
        }.get(field.lower(), field)
        actual = rec.get(field_alias)
        if actual is None:
            return True
        if isinstance(actual, int):
            try:
                num = int(raw_val)
                if op == "==":
                    return actual == num
                if op == "!=":
                    return actual != num
                if op == ">=":
                    return actual >= num
                if op == "<=":
                    return actual <= num
                if op == ">":
                    return actual > num
                if op == "<":
                    return actual < num
            except ValueError:
                return False
        a_str = str(actual).lower()
        v_str = raw_val.lower()
        if op == "==":
            return a_str == v_str
        if op == "!=":
            return a_str != v_str
    return True


def execute_dql(
    session: Session,
    dql: str,
    *,
    default_entity: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Parse and run a Dynatrace DQL query against `dt_log` and return (result, ui_artifact)."""
    cleaned_dql = (dql or "").strip()
    if not cleaned_dql:
        entity_clause = f' | filter dt.entity.service == "{default_entity}"' if default_entity else ""
        cleaned_dql = f"fetch logs{entity_clause} | sort timestamp desc | limit 20"

    stages = [s.strip() for s in cleaned_dql.split("|") if s.strip()]

    # Timeframe from `fetch logs, from:now()-6h`
    hours = 72
    if stages:
        dm = _DURATION_RE.search(stages[0])
        if dm:
            qty, unit = int(dm.group(1)), dm.group(2).lower()
            hours = qty * 24 if unit == "d" else (max(1, qty // 60) if unit == "m" else qty)

    since = utcnow() - timedelta(hours=hours)
    rows_db = session.exec(
        select(DtLog).where(DtLog.timestamp >= since).order_by(col(DtLog.timestamp).desc())
    ).all()
    records = [_row_dict(r) for r in rows_db]

    # Auto-scope to active app's Dynatrace entity unless query explicitly specifies dt.entity.service
    has_explicit_entity = "dt.entity.service" in cleaned_dql.lower()
    if default_entity and not has_explicit_entity:
        scoped = [r for r in records if r["dt.entity.service"].lower() == default_entity.lower()]
        if scoped:
            records = scoped

    limit = 25
    summarize_by: str | None = None
    sort_field = "timestamp"
    sort_desc = True

    for stage in stages[1:]:
        low = stage.lower()
        if low.startswith("filter "):
            expr = stage[7:].strip()
            parts = re.split(r"\s+and\s+", expr, flags=re.I)
            for part in parts:
                records = [r for r in records if _match_condition(r, part)]
        elif low.startswith("limit "):
            m = re.search(r"\d+", stage)
            if m:
                limit = max(1, min(100, int(m.group(0))))
        elif low.startswith("sort "):
            sm = re.match(r"sort\s+([\w.]+)(?:\s+(asc|desc))?", stage, re.I)
            if sm:
                sort_field = sm.group(1)
                sort_desc = (sm.group(2) or "desc").lower() != "asc"
        elif low.startswith("summarize "):
            bm = re.search(r"\bby\s*[:=]?\s*\{?\s*([\w.]+)", stage, re.I)
            summarize_by = bm.group(1) if bm else "loglevel"

    if summarize_by:
        key_alias = {
            "entity": "dt.entity.service",
            "service": "service.name",
            "level": "loglevel",
            "status": "status_code",
        }.get(summarize_by.lower(), summarize_by)
        counts = Counter(str(r.get(key_alias, "unknown")) for r in records)
        out_rows = [{key_alias: k, "count": v} for k, v in counts.most_common(limit)]
        columns = [key_alias, "count"]
    else:
        records.sort(key=lambda r: str(r.get(sort_field, "")), reverse=sort_desc)
        out_rows = records[:limit]
        columns = ["timestamp", "loglevel", "status_code", "service.name", "trace_id", "content"]

    result = {
        "dql": cleaned_dql,
        "row_count": len(out_rows),
        "columns": columns,
        "records": out_rows,
    }
    artifact = {
        "kind": "dql_result",
        "title": f"Dynatrace DQL ({len(out_rows)} row{'s' if len(out_rows) != 1 else ''})",
        "data": result,
    }
    return result, artifact
