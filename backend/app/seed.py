"""Seed the database with users, teams, and the mock ServiceNow/Dynatrace store.

Run ``uv run python -m app.seed --reset`` to wipe and reseed (timestamps are
relative to "now", so reseeding refreshes the demo timeline).
"""

import sys
from datetime import timedelta

from sqlmodel import Session, SQLModel, select

from .db import engine, init_db
from .harness.agents import ensure_inbuilt_agents
from .harness.providers import ensure_default_providers
from .harness.python_connectors import ensure_default_python_connectors
from .harness.skill_store import seed_default_skill_packages
from .harness.vault import ensure_default_vault_secrets
from .integrations import mock_data as d
from .models import (
    DtLog,
    DtProblem,
    SnChangeRequest,
    SnCmdbCi,
    SnIncident,
    SnRequestItem,
    Team,
    TeamApplication,
    TeamMember,
    User,
    iso_utc,
    utcnow,
)


def default_config(ci: SnCmdbCi) -> dict:
    return {
        "environments": [
            {"id": "env-production", "name": "Production", "color": "#0000c9"},
            {"id": "env-staging", "name": "Staging", "color": "#d97706"},
        ],
        "cmdb_defaults": {
            "assignment_group": ci.support_group,
            "service": ci.service,
            "offering": "",
            "dynatrace_entity": ci.dynatrace_entity,
        },
        "Production": {
            "assignment_group": ci.support_group,
            "service": ci.service,
            "offering": "",
            "dynatrace_entity": ci.dynatrace_entity,
        },
        "Staging": {
            "assignment_group": f"{ci.support_group} - Staging",
            "service": ci.service,
            "offering": "",
            "dynatrace_entity": ci.dynatrace_entity.replace("SERVICE-", "SERVICE-STG-"),
        },
    }


def _backfill_sso_metadata(session: Session) -> None:
    """Populate network_id / CN groups / admin flags on previously seeded rows when upgrading schema."""
    changed = False
    for email, name, title, ntid, cn_groups in d.USERS:
        user = session.exec(select(User).where(User.email == email)).first()
        if not user:
            user = User(
                email=email,
                name=name,
                title=title,
                network_id=ntid,
                cn_groups=list(cn_groups),
                is_admin=("PFZ-OPT-ADMIN" in cn_groups),
            )
            session.add(user)
            changed = True
            continue
        row_changed = False
        if not user.network_id:
            user.network_id = ntid
            row_changed = True
        if user.title != title:
            user.title = title
            row_changed = True
        existing_cns = list(user.cn_groups or [])
        if not existing_cns:
            user.cn_groups = list(cn_groups)
            row_changed = True
        elif "PFZ-OPT-ADMIN" in cn_groups and "PFZ-OPT-ADMIN" not in existing_cns:
            user.cn_groups = [*existing_cns, "PFZ-OPT-ADMIN"]
            row_changed = True
        if "PFZ-OPT-ADMIN" in cn_groups and not user.is_admin:
            user.is_admin = True
            row_changed = True
        if row_changed:
            session.add(user)
            changed = True
    for team_name, (lead_cn, member_cn) in d.TEAM_CN_GROUPS.items():
        team = session.exec(select(Team).where(Team.name == team_name)).first()
        if team and not team.lead_cn_group and not team.member_cn_group:
            team.lead_cn_group = lead_cn
            team.member_cn_group = member_cn
            session.add(team)
            changed = True
    if changed:
        session.commit()


def _seed_dt_logs(session: Session) -> None:
    """Seed realistic Dynatrace Grail log entries if dt_log is empty (used by Analyzer Agent DQL)."""
    if session.exec(select(DtLog)).first():
        return
    now = utcnow()
    entries = [
        # Patient Services Portal (SERVICE-PSP-CHECKOUT) — DB pool exhaustion + 504s
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "ERROR", 504, "tr-9a81f2c1", "ip-10-42-8-14", 6,
         "HikariPool-1 - Connection is not available, request timed out after 30000ms (pool=30/30 active=30)",
         {"endpoint": "/api/v2/copay/checkout", "db": "payments-db-prod", "latency_ms": 30012}),
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "ERROR", 504, "tr-9a81f2c2", "ip-10-42-8-14", 9,
         "Upstream gateway timeout waiting for payments-db transaction lock on table copay_claims",
         {"endpoint": "/api/v2/copay/checkout", "db": "payments-db-prod", "latency_ms": 28450}),
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "ERROR", 500, "tr-9a81f2c3", "ip-10-42-8-19", 14,
         "SQLTransientConnectionException: payments-db connection wait exceeded SLA threshold (2450ms)",
         {"endpoint": "/api/v2/enrollment/submit", "db": "payments-db-prod", "latency_ms": 2490}),
        ("SERVICE-PSP-CHECKOUT", "psp-auth-gateway", "WARN", 401, "tr-9a81f2c4", "ip-10-42-8-22", 21,
         "PingFederate JWKS key cache refresh delayed; retrying token signature validation for session",
         {"endpoint": "/oauth/callback", "idp": "pingfederate", "latency_ms": 940}),
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "WARN", 200, "tr-9a81f2c5", "ip-10-42-8-14", 29,
         "Slow query detected on payments-db: SELECT * FROM copay_eligibility took 1840ms (baseline 190ms)",
         {"endpoint": "/api/v2/copay/eligibility", "db": "payments-db-prod", "latency_ms": 1840}),
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "ERROR", 504, "tr-9a81f2c6", "ip-10-42-8-19", 36,
         "CircuitBreaker 'payments-db-write' transitioned from CLOSED to HALF_OPEN after 18 consecutive timeouts",
         {"endpoint": "/api/v2/copay/checkout", "db": "payments-db-prod", "latency_ms": 30004}),
        ("SERVICE-PSP-CHECKOUT", "psp-checkout-api", "INFO", 200, "tr-9a81f2c7", "ip-10-42-8-14", 48,
         "Health probe OK: JVM heap 68%, active threads 112/200, Hikari pool utilization 94%",
         {"endpoint": "/actuator/health", "latency_ms": 42}),
        # Clinical Trial Hub (SERVICE-CTH-SYNC) — ETL sync batch failures
        ("SERVICE-CTH-SYNC", "cth-edc-sync", "ERROR", 502, "tr-7c40e1a1", "ip-10-58-3-09", 11,
         "EDC nightly sync batch #4821 failed: HTTP 502 Bad Gateway from Medidata Rave endpoint",
         {"batch_id": "4821", "study": "PF-07321332", "latency_ms": 14200}),
        ("SERVICE-CTH-SYNC", "cth-edc-sync", "WARN", 429, "tr-7c40e1a2", "ip-10-58-3-09", 24,
         "Rate limit 429 received on EDC delta pull; exponential backoff scheduled (attempt 3/5)",
         {"batch_id": "4821", "study": "PF-07321332", "latency_ms": 620}),
        ("SERVICE-CTH-SYNC", "cth-edc-sync", "INFO", 200, "tr-7c40e1a3", "ip-10-58-3-11", 55,
         "Completed incremental subject enrollment sync: 1,420 records ingested in 3.2s",
         {"records": 1420, "latency_ms": 3210}),
        # Medical Information Cloud (SERVICE-MIC-SEARCH)
        ("SERVICE-MIC-SEARCH", "mic-search-api", "WARN", 200, "tr-5b19d801", "ip-10-61-4-07", 18,
         "OpenSearch shard mic-articles-v4 high GC pause (680ms) during clinical monograph query",
         {"endpoint": "/api/search", "latency_ms": 1120}),
        ("SERVICE-MIC-SEARCH", "mic-search-api", "INFO", 200, "tr-5b19d802", "ip-10-61-4-07", 40,
         "HCP search response served from edge cache (p95=145ms, error_rate=0.04%)",
         {"endpoint": "/api/search", "latency_ms": 145}),
        # Supply Chain Control Tower (SERVICE-SCT-INGEST)
        ("SERVICE-SCT-INGEST", "sct-kafka-ingest", "ERROR", 503, "tr-3f88a901", "ip-10-70-2-15", 8,
         "Kafka consumer group sct-coldchain lag exceeded 42,000 messages on partition 3",
         {"topic": "coldchain.telemetry", "lag": 42180, "latency_ms": 4890}),
        ("SERVICE-SCT-INGEST", "sct-kafka-ingest", "WARN", 200, "tr-3f88a902", "ip-10-70-2-15", 31,
         "SAP ERP ASN webhook retry succeeded on attempt 2 (shipment batch EU-9914)",
         {"shipment": "EU-9914", "latency_ms": 2110}),
        # Lab Data Exchange (SERVICE-LDX-PIPELINE)
        ("SERVICE-LDX-PIPELINE", "ldx-lims-router", "ERROR", 500, "tr-6d12c401", "ip-10-58-9-04", 15,
         "HL7 payload schema validation failed for LIMS assay file sample_88412.hl7 (missing OBX-5 unit)",
         {"file": "sample_88412.hl7", "latency_ms": 310}),
    ]
    for entity, svc, level, status_code, trace_id, host, mins_ago, content, attrs in entries:
        session.add(
            DtLog(
                timestamp=now - timedelta(minutes=mins_ago),
                entity=entity,
                service_name=svc,
                loglevel=level,
                status_code=status_code,
                trace_id=trace_id,
                host=host,
                content=content,
                attributes=attrs,
            )
        )
    session.commit()


def seed(session: Session) -> None:
    ensure_inbuilt_agents(session)
    ensure_default_providers(session)
    seed_default_skill_packages(session)
    ensure_default_vault_secrets(session)
    ensure_default_python_connectors(session)
    _seed_dt_logs(session)
    if session.exec(select(User)).first():
        _backfill_sso_metadata(session)
        return
    now = utcnow()

    users = {
        email: User(
            email=email,
            name=name,
            title=title,
            network_id=ntid,
            cn_groups=list(cn_groups),
            is_admin="PFZ-OPT-ADMIN" in cn_groups,
            is_site_manager="PFZ-OPT-SITE-MANAGER" in cn_groups,
        )
        for email, name, title, ntid, cn_groups in d.USERS
    }
    session.add_all(users.values())

    cis: dict[str, SnCmdbCi] = {}
    for sys_id, number, name, kind, desc, owner, group, service, offering, entity in d.CIS:
        ci = SnCmdbCi(sys_id=sys_id, number=number, name=name, kind=kind, description=desc, owner=owner,
                      support_group=group, service=service, offering=offering, dynatrace_entity=entity)
        cis[sys_id] = ci
        session.add(ci)
    session.commit()

    for name, description, members in d.TEAMS:
        lead_cn, member_cn = d.TEAM_CN_GROUPS.get(name, ("", ""))
        team = Team(name=name, description=description, lead_cn_group=lead_cn, member_cn_group=member_cn)
        session.add(team)
        session.commit()
        for email, role in members:
            session.add(TeamMember(team_id=team.id, user_id=users[email].id, role=role))
        for sys_id in d.TEAM_APPS.get(name, []):
            ci = cis[sys_id]
            session.add(TeamApplication(team_id=team.id, ci_sys_id=sys_id, name=ci.name, number=ci.number,
                                        kind=ci.kind, config=default_config(ci), runbook=d.RUNBOOKS.get(sys_id, "")))

    inc_n = 12948
    for sys_id, rows in d.INCIDENTS.items():
        ci = cis[sys_id]
        for i, (short, desc, prio, state, assignee, opener, minutes, category, notes) in enumerate(rows):
            opened = now - timedelta(minutes=minutes + 90)
            updated = now - timedelta(minutes=minutes)
            session.add(SnIncident(
                sys_id=f"inc-{sys_id}-{i}", number=f"INC{inc_n:07d}", short_description=short, description=desc,
                priority=prio, state=state, assignment_group=ci.support_group, assigned_to=assignee,
                caller=opener, opened_by=opener, service=ci.service, offering=ci.offering, cmdb_ci=ci.name,
                category=category, opened_at=opened, updated_at=updated,
                resolved_at=updated if state == "Resolved" else None,
                work_notes=[{"author": assignee or "Service Desk", "at": iso_utc(opened + timedelta(minutes=20 + 15 * j)), "text": n}
                            for j, n in enumerate(notes)],
            ))
            inc_n += 1

    chg_n = 30110
    for sys_id, rows in d.CHANGES.items():
        ci = cis[sys_id]
        for i, (short, ctype, state, risk, days, plan) in enumerate(rows):
            start = (now + timedelta(days=days)).replace(hour=22, minute=0, second=0, microsecond=0)
            session.add(SnChangeRequest(
                sys_id=f"chg-{sys_id}-{i}", number=f"CHG{chg_n:07d}", short_description=short, type=ctype,
                state=state, risk=risk, assignment_group=ci.support_group, requested_by=ci.owner, cmdb_ci=ci.name,
                implementation_plan=plan, backout_plan="Revert configuration to previous version.",
                test_plan="Smoke test critical user journeys.", planned_start=start, planned_end=start + timedelta(hours=2),
            ))
            chg_n += 1

    ritm_n = 10420
    for sys_id, rows in d.REQUESTS.items():
        ci = cis[sys_id]
        for i, (short, state, who) in enumerate(rows):
            session.add(SnRequestItem(sys_id=f"ritm-{sys_id}-{i}", number=f"RITM{ritm_n:07d}", short_description=short,
                                      state=state, assignment_group=ci.support_group, requested_for=who,
                                      cmdb_ci=ci.name, opened_at=now - timedelta(hours=5 + i * 7)))
            ritm_n += 1

    p_n = 2611
    for entity, rows in d.PROBLEMS.items():
        for title, severity, status, impact, root, users_n, minutes in rows:
            start = now - timedelta(minutes=minutes)
            session.add(DtProblem(problem_id=f"-{abs(hash(entity)) % 10**8}_{p_n}V2", display_id=f"P-{p_n}", title=title,
                                  severity=severity, status=status, impact=impact, entity=entity, root_cause=root,
                                  affected_users=users_n, start_time=start,
                                  end_time=start + timedelta(minutes=50) if status == "CLOSED" else None))
            p_n += 1
    session.commit()


def main() -> None:
    if "--reset" in sys.argv:
        SQLModel.metadata.drop_all(engine)
    init_db()
    with Session(engine) as session:
        seed(session)
    print("Database ready.")


if __name__ == "__main__":
    main()
