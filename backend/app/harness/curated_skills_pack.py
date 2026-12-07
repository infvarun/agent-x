"""Curated Skill Packages (Operations, Customer Support, Playground, Humanize Writing & AI Engineering)
plus the Optimus `/` Slash Command Registry & Runtime Directive Resolver.

Packages vendored under `backend/app/harness/vendor/curated_skills/` are aligned strictly
to Optimus's real connectors (ServiceNow ITSM, Dynatrace Observability, App Runbooks,
Multi-Dialect SQL, Live Preview Studio, and Sandboxed Files/Scripts) and follow the
`skill-creator` spec (`SKILL.md` <= 500 lines, valid YAML frontmatter, `evals/evals.json`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

VENDOR_CURATED_DIR = Path(__file__).resolve().parent / "vendor" / "curated_skills"


# ---------------------------------------------------------------------------
# Optimus Connector Alignment Docs (bundled in references/optimus-connectors.md)
# ---------------------------------------------------------------------------

_OPS_CONNECTORS_MD = """\
# Optimus Connector Alignment — IT Operations & Change Playbook

Every workflow in this package maps directly to Optimus's live enterprise connectors and tools:

| Workflow Category | Optimus Live Tooling / Connector | Approval Gate |
| --- | --- | --- |
| **ITSM / Change / Incidents / CMDB** | ServiceNow Connector (`list_incidents`, `get_incident`, `list_changes`, `get_change`, `list_requests`, `search_cmdb`) & Human-Approved Writes (`create_change_request`, `add_work_note`, `update_incident`, `create_incident`) | Reads automatic; writes pause for Allow Once / Allow for Session / Reject |
| **Observability / SLA Baselines** | Dynatrace Connector (`list_dynatrace_problems`, `get_dynatrace_metrics`, `get_dynatrace_entity`, `query_dynatrace_dql`, `search_dynatrace_logs`) + `dynatrace-grail-dql` v8.0.1 | Automatic read-only |
| **Knowledge Base / Runbooks** | App Runbook & Skill Packages (`get_app_runbook`, `read_skill_file`, `list_skill_packages`) | Automatic read-only |
| **Database Capacity / Queries** | Multi-Dialect SQL Connectors (`inspect_database_schema`, `run_readonly_sql_query`, `query_app_database`) + Credential Vault | Read-only SQL automatic |
| **Status Reports / SOP Exports** | Executive Markdown Output + Session Files (`write_session_file`) + Visuals (`generate_solution_visual`, `generate_html_presentation`) | Direct preview & download |

> **Future Custom Connectors:** Any application onboarded in **App Configuration -> Connections & Connectors** (Splunk, Datadog, GitHub, Python connectors, NAS shares) is automatically discoverable via `list_app_connectors` and `run_app_python_connector`. Never claim to post directly to Slack or send email unless a custom notification connector explicitly provides that tool.
"""

_SUPPORT_CONNECTORS_MD = """\
# Optimus Connector Alignment — ITSM Support, Escalations & Humanized Writing

All triage, escalation, KB authoring, and communication workflows bind cleanly to Optimus's live stack:

| Support Function | Optimus Tooling & Output Behavior |
| --- | --- |
| **Ticket Triage & Queue Lookup** | `list_incidents`, `get_incident`, `list_requests`, `search_cmdb`, `get_app_runbook` |
| **Telemetry & Log Corroboration** | `list_dynatrace_problems`, `get_dynatrace_metrics`, `query_dynatrace_dql`, `search_dynatrace_logs` |
| **ServiceNow Work Notes / Updates** | `add_work_note`, `update_incident`, `create_incident` (always routes through Human Approval Banner) |
| **Humanized Customer / Exec Drafts** | Follows `skills/humanize-writing/SKILL.md` ("add nothing fabricated, strip robotic stock templates, preserve all IDs/metrics verbatim") delivered directly as ready-to-copy drafts (no external email/chat transmission claimed) |
"""

_PLAYGROUND_CONNECTORS_MD = """\
# Optimus Connector Alignment — Interactive HTML Playground Builder

Interactive playgrounds integrate directly with Optimus's **Live Preview Studio** and **Visualize** pane:

- **Single-File Delivery:** Save via `write_session_file('<name>.html', html, description=...)` with `<!-- OPTIMUS_GSAP_INLINE -->` so GSAP 3.12.7 is automatically inlined with **zero external CDN calls**.
- **Light & Dark Theme Support:** Match Pfizer Digital tokens (`#0000c9` Cobalt, `#0d9488` Teal, `#050038` Deep Navy Ink) and include a subtle top-right Light/Dark theme switcher (defaulting cleanly or honoring the user's request).
- **Mandatory Visual Check:** Always call `browser_open(url='<name>.html')` immediately after saving to verify 0 console errors and 0 failed requests — never use shell `open`.
"""

_ENG_CONNECTORS_MD = """\
# Optimus Connector Alignment — Engineering, Analytics & DB Tuning

| Engineering Workflow | Optimus Live Tools |
| --- | --- |
| **Data Analytics & Chart Selection** | `inspect_database_schema`, `run_readonly_sql_query`, `run_python_script`, `generate_html_dashboard` |
| **SQL & Query Optimization** | `validate_sql_dialect`, `inspect_database_schema`, `run_readonly_sql_query`, `query_app_database` (PostgreSQL, MSSQL T-SQL, Oracle, MySQL, Snowflake) |
| **Debugging & Error Recovery** | `query_dynatrace_dql`, `search_dynatrace_logs`, `list_dynatrace_problems`, `run_python_script` (human-approved) |
| **Security & Hardening Audit** | `read_session_file`, Vault secret discipline, read-only SQL/sandbox boundary verification |
"""


# ---------------------------------------------------------------------------
# Helpers to Read Vendored Source Trees Safely
# ---------------------------------------------------------------------------

def _read_vendor_tree(subdir: str, *, rewrite_fn: Any = None) -> dict[str, str]:
    base = VENDOR_CURATED_DIR / subdir
    if not base.exists():
        return {}
    out: dict[str, str] = {}
    for p in sorted(base.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(base).as_posix()
        txt = p.read_text(encoding="utf-8", errors="replace")
        if callable(rewrite_fn):
            txt = rewrite_fn(rel, txt)
        out[rel] = txt
    return out


def _make_skill_md(
    *,
    slug: str,
    display_name: str,
    description: str,
    license_str: str,
    compatibility: str,
    scope: str,
    target_agents: list[str],
    source_summary: str,
    body: str,
) -> str:
    clean_desc = description.replace("<", "").replace(">", "").strip()[:1024]
    fm = {
        "name": slug,
        "description": clean_desc,
        "license": license_str,
        "compatibility": compatibility[:500],
        "metadata": {
            "author": "Pfizer Digital Platform Engineering",
            "source": source_summary,
            "optimus": {
                "display_name": display_name,
                "display_description": clean_desc[:180],
                "scope": scope,
                "target_agents": target_agents,
            },
        },
    }
    fm_yaml = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=100).strip()
    return f"---\n{fm_yaml}\n---\n\n{body.strip()}\n"


def _evals_json(slug: str, evals: list[dict[str, Any]]) -> str:
    return json.dumps({"skill_name": slug, "evals": evals}, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# 1. pfizer-operations-playbook (Operations-1.3.0-v1.zip — 9 skills)
# ---------------------------------------------------------------------------

def _build_operations_playbook() -> dict[str, Any]:
    files = _read_vendor_tree("operations")
    files["references/optimus-connectors.md"] = _OPS_CONNECTORS_MD
    files["references/provenance.md"] = (
        "# Provenance — IT Operations & Change Playbook\n\n"
        "- Upstream bundle: `Operations-1.3.0-v1.zip` (9 operational skills)\n"
        "- Connector alignment: Mapped all `~~category` references to Optimus ServiceNow ITSM, Dynatrace Observability, App Runbooks, and Session Deliverables.\n"
    )
    evals = [
        {
            "id": 1,
            "prompt": "/change-request Increase payments-db HikariPool maximum connections from 40 to 80 in Production",
            "expected_output": "CAB-ready Change Request with scope, risk score, impact analysis, test verification, and rollback plan grounded in ServiceNow/Dynatrace.",
            "files": [],
            "expectations": [
                "Inspects active incidents/changes via ServiceNow before drafting the CHG",
                "Includes clear Impact Analysis, Implementation Plan, Validation Criteria, and Rollback Plan",
                "Uses create_change_request only with human approval if live creation is requested",
            ],
        },
        {
            "id": 2,
            "prompt": "/runbook Create an on-call remediation runbook for Redis token cache eviction on Patient Services Portal",
            "expected_output": "Repeatable step-by-step runbook with preconditions, Dynatrace/ServiceNow verification steps, mitigation commands, and escalation contacts.",
            "files": [],
            "expectations": [
                "Consults skills/runbook/SKILL.md and current App Runbook before authoring",
                "Includes exact symptoms, pre-checks, numbered remediation steps, and verification criteria",
            ],
        },
        {
            "id": 3,
            "prompt": "/status-report Prepare a leadership RAG status report for Digital Patient Experience this week",
            "expected_output": "Executive RAG status report with KPI summary, open P1/P2 incidents, active CHGs, top risks, and next-week actions.",
            "files": [],
            "expectations": [
                "Pulls real open incidents, changes, and Dynatrace health instead of fabricating figures",
                "Formats KPIs and risks in clean emoji-free Markdown tables",
            ],
        },
    ]
    files["evals/evals.json"] = _evals_json("pfizer-operations-playbook", evals)

    desc = (
        "Enterprise IT Operations playbook bundling 9 repeatable operational workflows: CAB Change Requests "
        "(/change-request), On-Call Runbooks (/runbook), Leadership Status Reports (/status-report), Risk Assessments "
        "(/risk-assessment), Capacity Planning (/capacity-plan), Compliance & Audit Prep (/compliance), Process Docs/RACI "
        "(/process-doc), Bottleneck Optimization (/process-opt), and Vendor Reviews (/vendor-review). Make sure to use "
        "this skill whenever planning changes, documenting runbooks or SOPs, assessing risk/compliance, or writing ops reports."
    )
    body = """\
# IT Operations & Change Playbook

Unified enterprise operations suite adapted cleanly to **Optimus's ServiceNow, Dynatrace, Runbook, and SQL connectors**.

## Included Sub-Skills (9 Workflows)

Read the matching sub-skill on demand via `read_skill_file("pfizer-operations-playbook", "<path>")`:

| Slash Command | Sub-Skill Path | Use When |
| --- | --- | --- |
| `/change-request` | `skills/change-request/SKILL.md` | Preparing CAB-ready change requests with impact analysis and rollback |
| `/runbook` | `skills/runbook/SKILL.md` | Writing or updating repeatable on-call incident/maintenance runbooks |
| `/status-report` | `skills/status-report/SKILL.md` | Drafting RAG leadership updates with real incident KPIs & risks |
| `/risk-assessment` | `skills/risk-assessment/SKILL.md` | Building structured risk registers with likelihood, impact & mitigations |
| `/capacity-plan` | `skills/capacity-plan/SKILL.md` | Forecasting workload, pool sizing, and infrastructure headroom |
| `/compliance` | `skills/compliance-tracking/SKILL.md` | Preparing SOC 2, ISO 27001, GDPR, or GxP audit evidence & control checks |
| `/process-doc` | `skills/process-doc/SKILL.md` | Formalizing workflows, RACI matrices, and team SOPs |
| `/process-opt` | `skills/process-optimization/SKILL.md` | Diagnosing queue bottlenecks, manual toil, and cycle-time improvements |
| `/vendor-review` | `skills/vendor-review/SKILL.md` | Evaluating software/SaaS vendors across cost, risk, SLA, and fit |

## Connector Grounding

Load `references/optimus-connectors.md` when grounding any workflow in live data:
- Use `list_incidents`, `list_changes`, `list_requests`, and `search_cmdb` for live ServiceNow state.
- Use `list_dynatrace_problems` and `get_dynatrace_metrics` for capacity & SLA baselines.
- Any ServiceNow write (`create_change_request`, `add_work_note`) routes through Optimus's explicit Human Approval Gate.
"""
    return {
        "slug": "pfizer-operations-playbook",
        "version": "1.3.0",
        "display_name": "IT Operations & Change Playbook",
        "description": desc,
        "compatibility": "Optimus Prime, ITSM Agent, Configuration Agent & Formatting Agent (ServiceNow + Dynatrace aligned).",
        "license": "Apache-2.0 (see upstream README)",
        "scope": "global",
        "target_agents": ["prime", "itsm", "configuration", "formatting"],
        "source_summary": "Operations-1.3.0-v1.zip (9 skills, Optimus connector-aligned)",
        "upgrade_if_version_differs": True,
        "skill_md": _make_skill_md(
            slug="pfizer-operations-playbook",
            display_name="IT Operations & Change Playbook",
            description=desc,
            license_str="Apache-2.0",
            compatibility="Optimus Prime, ITSM Agent, Configuration Agent & Formatting Agent.",
            scope="global",
            target_agents=["prime", "itsm", "configuration", "formatting"],
            source_summary="Operations-1.3.0-v1.zip (9 skills)",
            body=body,
        ),
        "files": files,
    }


# ---------------------------------------------------------------------------
# 2. itsm-support-communications (Customer Support 1.3.0 + Humanize Writing 0.2.0)
# ---------------------------------------------------------------------------

def _build_support_communications() -> dict[str, Any]:
    files = _read_vendor_tree("support")
    # Merge humanize-writing cleanly under skills/humanize-writing/
    def _rewrite_humanize(rel: str, txt: str) -> str:
        return txt

    humanize_files = _read_vendor_tree("humanize", rewrite_fn=_rewrite_humanize)
    for rel, content in humanize_files.items():
        if rel == "LICENSE":
            files["HUMANIZE-LICENSE"] = content
        elif rel == "README.md":
            files["references/humanize-readme.md"] = content
        else:
            files[rel] = content

    files["references/optimus-connectors.md"] = _SUPPORT_CONNECTORS_MD
    files["references/provenance.md"] = (
        "# Provenance — ITSM Support, Escalations & Humanized Writing\n\n"
        "- Upstream bundles: `Customer Support-1.3.0-v1.zip` (5 skills) + `Humanize Writing-0.2.0-v1.zip` (1 skill + pattern catalog + examples)\n"
        "- Aligned with Optimus ServiceNow ITSM, Dynatrace telemetry, and executive copy-ready draft standards.\n"
    )
    evals = [
        {
            "id": 1,
            "prompt": "/triage Assess priority, affected CI, and owner team for INC0012949 based on ServiceNow & Dynatrace",
            "expected_output": "P1-P4 classification, business impact summary, probable component owner, and next triage steps grounded in live records.",
            "files": [],
            "expectations": [
                "Inspects INC0012949 and Dynatrace metrics/problems before assigning severity",
                "Recommends clear category, priority justification, and escalation path",
            ],
        },
        {
            "id": 2,
            "prompt": "/escalate Package an engineering escalation brief for PSP intermittent sign-in failures",
            "expected_output": "Structured escalation summary with timeline, affected user scope, error evidence, reproduction context, and clear ask.",
            "files": [],
            "expectations": [
                "Includes concrete INC/Problem IDs and observed failure metrics without fabrication",
                "Separates confirmed evidence from hypothesized causes",
            ],
        },
        {
            "id": 3,
            "prompt": "/humanize Rewrite this stiff AI-sounding outage update into clear, natural stakeholder communication without altering any numbers",
            "expected_output": "Natural, direct stakeholder message preserving 100% of original facts, IDs, percentages, and timestamps without fabricated offers or fluff.",
            "files": [],
            "expectations": [
                "Adds zero new facts, timelines, promises, or generic filler phrases",
                "Preserves every identifier, metric, and technical command verbatim",
            ],
        },
    ]
    files["evals/evals.json"] = _evals_json("itsm-support-communications", evals)

    desc = (
        "ITSM Support triage, escalation packaging, knowledge base authoring, and human-sounding stakeholder "
        "communication. Covers /triage (P1-P4 prioritization), /escalate (engineering & leadership handoffs), "
        "/kb-article (turning resolved tickets into searchable runbook KB), /draft-response (clear stakeholder replies), "
        "/research (multi-source incident investigation), and /humanize (removing robotic AI phrasing without inventing facts). "
        "Use whenever triaging tickets, escalating incidents, drafting comms, authoring KB articles, or humanizing text."
    )
    body = """\
# ITSM Support, Escalations & Humanized Writing

Combines structured L1/L2/L3 support workflows with strict natural-writing discipline (`humanize-writing`).

## Included Sub-Skills (6 Workflows)

| Slash Command | Sub-Skill Path | Use When |
| --- | --- | --- |
| `/triage` | `skills/ticket-triage/SKILL.md` | Assigning P1-P4 priority, category, blast radius, and owning team |
| `/escalate` | `skills/customer-escalation/SKILL.md` | Packaging an actionable escalation brief for engineering or leadership |
| `/kb-article` | `skills/kb-article/SKILL.md` | Converting a resolved incident or workaround into a reusable KB article |
| `/draft-response` | `skills/draft-response/SKILL.md` | Writing clear customer or stakeholder outage/status replies |
| `/research` | `skills/customer-research/SKILL.md` | Multi-source lookup across ServiceNow, Dynatrace, and App Runbooks |
| `/humanize` | `skills/humanize-writing/SKILL.md` | Rewriting stiff AI-sounding text so it reads naturally with zero added facts |

## Humanize References & Connector Grounding

- Pattern guide & before/after examples: `skills/humanize-writing/references/patterns.md` and `skills/humanize-writing/references/examples.md`.
- Core rule from `humanize-writing`: **Add nothing** not present in the draft; never invent numbers, dates, or false reassurance; preserve all IDs, code, commands, and metrics verbatim.
- Connector guide: `references/optimus-connectors.md` (ServiceNow reads & approval-gated `add_work_note` / `update_incident`).
"""
    return {
        "slug": "itsm-support-communications",
        "version": "1.3.0",
        "display_name": "ITSM Support & Humanized Writing",
        "description": desc,
        "compatibility": "Optimus Prime, ITSM Agent & Formatting Agent (ServiceNow aligned + Day-0 safe for /humanize).",
        "license": "Apache-2.0 & MIT (see LICENSE / HUMANIZE-LICENSE)",
        "scope": "global",
        "target_agents": ["prime", "itsm", "formatting"],
        "source_summary": "Customer Support-1.3.0-v1.zip + Humanize Writing-0.2.0-v1.zip (6 skills)",
        "upgrade_if_version_differs": True,
        "skill_md": _make_skill_md(
            slug="itsm-support-communications",
            display_name="ITSM Support & Humanized Writing",
            description=desc,
            license_str="Apache-2.0 / MIT",
            compatibility="Optimus Prime, ITSM Agent & Formatting Agent.",
            scope="global",
            target_agents=["prime", "itsm", "formatting"],
            source_summary="Customer Support 1.3.0 + Humanize Writing 0.2.0",
            body=body,
        ),
        "files": files,
    }


# ---------------------------------------------------------------------------
# 3. interactive-html-playground (playground-v1.zip — 1 skill + 6 HTML templates)
# ---------------------------------------------------------------------------

def _build_interactive_playground() -> dict[str, Any]:
    def _rewrite_playground(rel: str, txt: str) -> str:
        if rel == "skills/playground/SKILL.md":
            txt = txt.replace("copies the generated prompt back into Claude.", "copies the generated prompt back into Prime.")
            txt = txt.replace(
                "- **Dark theme.** System font for UI, monospace for code/values. Minimal chrome.",
                "- **Pfizer Light & Dark Theme Toggle.** Default cleanly to Pfizer Digital crisp slate/cobalt or midnight dark mode (`<!-- OPTIMUS_GSAP_INLINE -->` supported for subtle GSAP motion). Use system font for UI and monospace for code/values.",
            )
        return txt

    raw_files = _read_vendor_tree("playground", rewrite_fn=_rewrite_playground)
    files: dict[str, str] = {}
    for rel, content in raw_files.items():
        if rel == "skills/playground/SKILL.md":
            # Elevate to reference copy while keeping clean top-level SKILL.md < 500 lines
            files["references/playground-core.md"] = content
        elif rel.startswith("skills/playground/templates/"):
            tpl_name = Path(rel).name
            files[f"templates/{tpl_name}"] = content
        else:
            files[rel] = content

    files["references/optimus-connectors.md"] = _PLAYGROUND_CONNECTORS_MD
    files["references/provenance.md"] = (
        "# Provenance — Interactive HTML Playground Builder\n\n"
        "- Upstream bundle: `playground-v1.zip` (6 HTML explorer templates)\n"
        "- Adapted to Optimus Live Preview Studio (`write_session_file`, offline GSAP/assets, `browser_open` local verification).\n"
    )
    evals = [
        {
            "id": 1,
            "prompt": "/playground Build an interactive SQL query & index tuning playground where users toggle indexes, batch size, and isolation levels",
            "expected_output": "Single-file HTML saved via write_session_file and verified via browser_open with live preview, presets, Light/Dark toggle, and copyable prompt output.",
            "files": [],
            "expectations": [
                "Reads templates/data-explorer.md before building playground.html",
                "Produces a self-contained HTML file with zero external CDN links",
                "Verifies the rendered file via browser_open with 0 console errors",
            ],
        },
        {
            "id": 2,
            "prompt": "/playground Create a concept map explorer comparing ServiceNow Incident, Problem, and Change lifecycles",
            "expected_output": "Interactive HTML concept explorer saved via write_session_file and verified in Live Preview.",
            "files": [],
            "expectations": [
                "Follows templates/concept-map.md with clickable nodes and state presets",
                "Includes a working Copy button for the generated action prompt",
            ],
        },
    ]
    files["evals/evals.json"] = _evals_json("interactive-html-playground", evals)

    desc = (
        "Creates self-contained single-file interactive HTML playgrounds and explorers with live visual controls, "
        "presets, Light & Dark theme toggle, instant preview, and a copyable action prompt. Bundles 6 templates "
        "(data-explorer, concept-map, design-playground, document-critique, diff-review, code-map). "
        "Use when the user asks to build a playground, interactive explorer, sandbox configurator, or visual workbench."
    )
    body = """\
# Interactive HTML Playground Builder

Build single-file interactive HTML workbenches (controls on one side, live preview on the other, copyable prompt output at bottom) designed specifically for **Optimus's Live Preview Studio** (`Home` 70/30 canvas or **Visualize** tab).

## Workflow

1. Identify the playground archetype from the request and read the matching template in `templates/` via `read_skill_file("interactive-html-playground", "<path>")`:
   - `templates/data-explorer.md` — SQL / DQL / API / pipeline & filter explorers
   - `templates/concept-map.md` — Architecture concepts, process maps, learning graphs
   - `templates/design-playground.md` — Visual layout, theme, palette & component controls
   - `templates/document-critique.md` — Runbook / RFC / SOP review with approve/comment actions
   - `templates/diff-review.md` — Code/config diff inspection with inline review state
   - `templates/code-map.md` — System & module dependency map explorer
2. Also read `references/playground-core.md` and `references/optimus-connectors.md` for state-management and copy-prompt patterns.
3. Author a **100% self-contained `.html` file** (ZERO external CDN links; include `<!-- OPTIMUS_GSAP_INLINE -->` if adding GSAP transitions, plus a runtime Light/Dark toggle matching Pfizer Digital palette).
4. Save via `write_session_file("playground.html", html, "Interactive HTML Playground")` and **immediately call `browser_open(url="playground.html")`** to verify 0 console errors.
"""
    return {
        "slug": "interactive-html-playground",
        "version": "1.0.0",
        "display_name": "Interactive HTML Playground Builder",
        "description": desc,
        "compatibility": "All Optimus users (Live Preview Studio & Visualize tab, zero external network required).",
        "license": "Apache-2.0 (see LICENSE)",
        "scope": "global",
        "target_agents": ["prime", "visualizer", "data-analyst"],
        "source_summary": "playground-v1.zip (1 skill + 6 HTML templates, Optimus Live Preview aligned)",
        "upgrade_if_version_differs": True,
        "skill_md": _make_skill_md(
            slug="interactive-html-playground",
            display_name="Interactive HTML Playground Builder",
            description=desc,
            license_str="Apache-2.0",
            compatibility="All Optimus users (Home Live Preview & Visualizer Agent).",
            scope="global",
            target_agents=["prime", "visualizer", "data-analyst"],
            source_summary="playground-v1.zip (6 templates)",
            body=body,
        ),
        "files": files,
    }


# ---------------------------------------------------------------------------
# 4. engineering-analytics-excellence (AI Skills 0.5.0 — 4 cherry-picked gems)
# ---------------------------------------------------------------------------

def _build_engineering_analytics_pack() -> dict[str, Any]:
    files = _read_vendor_tree("ai_engineering")
    files["references/optimus-connectors.md"] = _ENG_CONNECTORS_MD
    files["references/provenance.md"] = (
        "# Provenance — Data Analytics, DB Optimization & Root-Cause Engineering\n\n"
        "- Upstream bundle: `AI Skills-0.5.0-v5.zip` (4 cherry-picked engineering skills out of 36)\n"
        "- Included: `data-analytics`, `database-optimization` (+ `postgres-tuning.md`), `debugging-and-error-recovery`, `security-and-hardening`.\n"
    )
    evals = [
        {
            "id": 1,
            "prompt": "/db-optimize Diagnose why our ServiceNow incident analytics query scans 400k rows and suggest exact indexes and a rewritten CTE",
            "expected_output": "SQL/PostgreSQL query optimization analysis with exact EXPLAIN criteria, composite index recommendations, and clean rewritten SQL.",
            "files": [],
            "expectations": [
                "Inspects schema before recommending index columns or table joins",
                "Uses valid SQL verified with validate_sql_dialect when appropriate",
            ],
        },
        {
            "id": 2,
            "prompt": "/data-analytics Which KPIs and chart types should our quarterly application SLA executive dashboard show?",
            "expected_output": "Decision-oriented KPI and chart selection plan mapping questions to exact visual forms before building a dashboard.",
            "files": [],
            "expectations": [
                "Prioritizes decision-driving KPIs over vanity counts",
                "Pairs each metric with the right chart type and baseline comparison",
            ],
        },
        {
            "id": 3,
            "prompt": "/security-review Audit this connector configuration snippet for secret exposure, SSRF, and least-privilege gaps",
            "expected_output": "Focused security review checking secret handling, input boundaries, SSRF/path traversal, and Vault usage.",
            "files": [],
            "expectations": [
                "Checks credential storage vs Optimus Credential Vault standards",
                "Highlights concrete exploit paths and specific hardening fixes",
            ],
        },
    ]
    files["evals/evals.json"] = _evals_json("engineering-analytics-excellence", evals)

    desc = (
        "Curated engineering excellence suite covering KPI & dashboard metric design (/data-analytics), SQL & PostgreSQL "
        "query/index tuning (/db-optimize), systematic root-cause debugging (/debug), and security hardening / secret "
        "hygiene audits (/security-review). Use whenever designing dashboard KPIs, tuning slow SQL/ORM queries, diagnosing "
        "failing errors systematically, or reviewing configs/connectors for security vulnerabilities."
    )
    body = """\
# Data Analytics, DB Optimization & Root-Cause Engineering

Four high-leverage engineering playbooks curated for **Data Analyst, Analyzer Agent, Dashboard Studio, and Prime**.

## Included Sub-Skills (4 Workflows)

| Slash Command | Sub-Skill Path | Companion Guide |
| --- | --- | --- |
| `/data-analytics` | `skills/data-analytics/SKILL.md` | `skills/data-analytics/site-measurement.md` |
| `/db-optimize` | `skills/database-optimization/SKILL.md` | `skills/database-optimization/postgres-tuning.md` |
| `/debug` | `skills/debugging-and-error-recovery/SKILL.md` | — |
| `/security-review` | `skills/security-and-hardening/SKILL.md` | — |

## Workflow Integration in Optimus

- Pair `/data-analytics` with `generate_html_dashboard` so every dashboard leads with decision-driving KPIs, period deltas, and the right chart encodings.
- Pair `/db-optimize` with `inspect_database_schema`, `run_readonly_sql_query`, and `validate_sql_dialect` when tuning PostgreSQL, MSSQL, Oracle, or MySQL queries.
- Pair `/debug` with `query_dynatrace_dql`, `search_dynatrace_logs`, and `list_dynatrace_problems` for hypothesis-driven root-cause analysis.
- Read `references/optimus-connectors.md` for live tool mappings.
"""
    return {
        "slug": "engineering-analytics-excellence",
        "version": "0.5.0",
        "display_name": "Analytics, DB Optimization & RCA Engineering",
        "description": desc,
        "compatibility": "Optimus Prime, Data Analyst & Analyzer Agent (Day-0 safe for /data-analytics).",
        "license": "MIT / Apache-2.0 (see upstream)",
        "scope": "global",
        "target_agents": ["prime", "data-analyst", "analyzer"],
        "source_summary": "AI Skills-0.5.0-v5.zip (4 cherry-picked engineering skills)",
        "upgrade_if_version_differs": True,
        "skill_md": _make_skill_md(
            slug="engineering-analytics-excellence",
            display_name="Analytics, DB Optimization & RCA Engineering",
            description=desc,
            license_str="MIT",
            compatibility="Optimus Prime, Data Analyst & Analyzer Agent.",
            scope="global",
            target_agents=["prime", "data-analyst", "analyzer"],
            source_summary="AI Skills-0.5.0-v5.zip (4 cherry-picked skills)",
            body=body,
        ),
        "files": files,
    }


def build_curated_skill_defaults() -> list[dict[str, Any]]:
    """Return all 4 curated Global Skill Packages ready for seed_default_skill_packages."""
    return [
        _build_operations_playbook(),
        _build_support_communications(),
        _build_interactive_playground(),
        _build_engineering_analytics_pack(),
    ]


# ---------------------------------------------------------------------------
# Authoritative `/` Slash Command Registry & Runtime Directive
# ---------------------------------------------------------------------------

SLASH_SKILL_COMMANDS: list[dict[str, Any]] = [
    # --- IT Operations (pfizer-operations-playbook) ---
    {
        "command": "/change-request",
        "slug": "change-request",
        "title": "Change Request (CAB)",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/change-request/SKILL.md",
        "summary": "Draft a CAB-ready ServiceNow Change Request with impact analysis, risk score, validation & rollback plan.",
        "when_to_use": "Proposing a production deployment, DB pool resize, config change, or CAB review.",
        "output_format": "Structured Change Request with Assess/Plan/Execute/Sustain sections + optional human-approved `create_change_request`.",
        "example_prompt": "/change-request Increase payments-db HikariPool max connections from 40 to 80 with zero downtime",
        "connectors": ["ServiceNow", "Dynatrace"],
        "icon": "ticket",
        "first_comer_safe": False,
    },
    {
        "command": "/runbook",
        "slug": "runbook",
        "title": "Operational Runbook",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/runbook/SKILL.md",
        "summary": "Create or update a repeatable on-call troubleshooting & remediation runbook for an application.",
        "when_to_use": "Turning tribal operational knowledge or post-incident fixes into executable SOPs.",
        "output_format": "Pre-checks, step-by-step commands/DQL queries, verification gates & escalation contacts.",
        "example_prompt": "/runbook Redis session cache eviction recovery for Patient Services Portal",
        "connectors": ["App Runbook", "Dynatrace", "ServiceNow"],
        "icon": "book",
        "first_comer_safe": False,
    },
    {
        "command": "/status-report",
        "slug": "status-report",
        "title": "Leadership Status Report",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/status-report/SKILL.md",
        "summary": "Generate an executive RAG status update summarizing KPIs, active incidents, changes, risks & next steps.",
        "when_to_use": "Weekly/monthly leadership readouts, service health reviews, or incident summaries.",
        "output_format": "Green/Amber/Red executive digest with Markdown KPI & risk tables.",
        "example_prompt": "/status-report Weekly production stability & open incident summary for Digital Patient Experience",
        "connectors": ["ServiceNow", "Dynatrace"],
        "icon": "activity",
        "first_comer_safe": False,
    },
    {
        "command": "/risk-assessment",
        "slug": "risk-assessment",
        "title": "Operational Risk Assessment",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/risk-assessment/SKILL.md",
        "summary": "Identify operational & release risks with likelihood/impact scoring and concrete mitigations.",
        "when_to_use": "Pre-release risk reviews, architectural changes, or building a risk register.",
        "output_format": "Prioritized Risk Matrix table + Mitigation & Owner plan.",
        "example_prompt": "/risk-assessment Assess operational risks of migrating SSO callbacks behind a new API gateway",
        "connectors": ["ServiceNow", "Dynatrace"],
        "icon": "shield",
        "first_comer_safe": False,
    },
    {
        "command": "/capacity-plan",
        "slug": "capacity-plan",
        "title": "Capacity & Headroom Plan",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/capacity-plan/SKILL.md",
        "summary": "Forecast workload demand, resource bottlenecks, and DB/compute headroom requirements.",
        "when_to_use": "Quarterly scaling reviews, traffic spike readiness, or recurring resource saturation alerts.",
        "output_format": "Utilization baseline, bottleneck forecast & scaling recommendations table.",
        "example_prompt": "/capacity-plan Forecast checkout service & DB pool headroom for 2x peak launch volume",
        "connectors": ["Dynatrace", "SQL / DB"],
        "icon": "layers",
        "first_comer_safe": False,
    },
    {
        "command": "/compliance",
        "slug": "compliance",
        "title": "Compliance & Audit Prep",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/compliance-tracking/SKILL.md",
        "summary": "Organize compliance controls, change evidence, and audit readiness (SOC 2, ISO 27001, GDPR, GxP).",
        "when_to_use": "Audit preparation, change approval traceability checks, or control gap tracking.",
        "output_format": "Control checklist with evidence mapping & remediation gaps.",
        "example_prompt": "/compliance Audit recent Production change approvals & rollback evidence against CAB policy",
        "connectors": ["ServiceNow", "App Runbook"],
        "icon": "shield",
        "first_comer_safe": False,
    },
    {
        "command": "/process-doc",
        "slug": "process-doc",
        "title": "Process Doc & RACI",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/process-doc/SKILL.md",
        "summary": "Formalize an operational workflow with step-by-step swimlanes, ownership RACI matrix, and SOPs.",
        "when_to_use": "Clarifying team handoffs, on-call ownership, or documenting a cross-team procedure.",
        "output_format": "Standard SOP + RACI Matrix table (Responsible, Accountable, Consulted, Informed).",
        "example_prompt": "/process-doc Document P1 incident escalation & CAB emergency approval RACI across L1/L2/DBA/IAM",
        "connectors": ["ServiceNow", "Team Directory"],
        "icon": "file",
        "first_comer_safe": True,
    },
    {
        "command": "/process-opt",
        "slug": "process-opt",
        "title": "Process Bottleneck Analysis",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/process-optimization/SKILL.md",
        "summary": "Diagnose slow operational workflows, high MTTR handoffs, and manual toil reduction opportunities.",
        "when_to_use": "Reducing MTTR, streamlining incident triage queues, or eliminating repetitive approvals.",
        "output_format": "Current-state bottlenecks, root causes, and prioritized automation wins.",
        "example_prompt": "/process-opt Analyze why P2 database incidents average 3.5 hours before DBA engagement",
        "connectors": ["ServiceNow", "Dynatrace"],
        "icon": "sliders",
        "first_comer_safe": False,
    },
    {
        "command": "/vendor-review",
        "slug": "vendor-review",
        "title": "Vendor Evaluation",
        "category": "IT Operations",
        "skill_slug": "pfizer-operations-playbook",
        "skill_file": "skills/vendor-review/SKILL.md",
        "summary": "Compare or review vendors across TCO cost, SLA guarantees, security/compliance risk, and fit.",
        "when_to_use": "Contract renewals, new SaaS/tooling evaluations, or side-by-side vendor scorecards.",
        "output_format": "Weighted comparison matrix, risk summary, and clear recommendation.",
        "example_prompt": "/vendor-review Compare two managed Redis observability add-ons on cost, SLA, and RBAC",
        "connectors": ["Executive Report"],
        "icon": "sliders",
        "first_comer_safe": True,
    },

    # --- ITSM & Comms (itsm-support-communications) ---
    {
        "command": "/triage",
        "slug": "triage",
        "title": "Ticket Triage & Priority",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/ticket-triage/SKILL.md",
        "summary": "Categorize and prioritize an incoming ServiceNow ticket (P1-P4) with correlated telemetry & routing.",
        "when_to_use": "New incident arrival, severity calibration, or deciding which specialist team owns a ticket.",
        "output_format": "Severity verdict, affected CI/service, corroborating telemetry & immediate next action.",
        "example_prompt": "/triage Assess priority and likely owning team for INC0012949",
        "connectors": ["ServiceNow", "Dynatrace"],
        "icon": "ticket",
        "first_comer_safe": False,
    },
    {
        "command": "/escalate",
        "slug": "escalate",
        "title": "Engineering Escalation Brief",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/customer-escalation/SKILL.md",
        "summary": "Package a complete L3 engineering or leadership escalation brief with IDs, timeline & blast radius.",
        "when_to_use": "Handing an unresolved P1/P2 issue to DBA, IAM, Platform, or Executive leadership.",
        "output_format": "Crisp escalation brief: Impact, Confirmed Evidence, Timeline, What Was Tried, Specific Ask.",
        "example_prompt": "/escalate Package an IAM + DBA escalation brief for INC0012949 intermittent sign-in failures",
        "connectors": ["ServiceNow", "Dynatrace", "App Runbook"],
        "icon": "alert",
        "first_comer_safe": False,
    },
    {
        "command": "/kb-article",
        "slug": "kb-article",
        "title": "Draft KB Article",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/kb-article/SKILL.md",
        "summary": "Turn a resolved incident, workaround, or recurring support question into a clean Knowledge Base article.",
        "when_to_use": "Post-incident closure when an issue or fix should be searchable for self-service.",
        "output_format": "Symptoms, Environment, Root Cause, Step-by-Step Resolution & Verification.",
        "example_prompt": "/kb-article Turn the IdP callback HTTP 502 + HikariPool fix from INC0012949 into a KB article",
        "connectors": ["ServiceNow", "App Runbook"],
        "icon": "book",
        "first_comer_safe": False,
    },
    {
        "command": "/draft-response",
        "slug": "draft-response",
        "title": "Draft Stakeholder Update",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/draft-response/SKILL.md",
        "summary": "Draft a clear, empathetic, fact-accurate stakeholder or ServiceNow customer-visible status update.",
        "when_to_use": "Communicating outage status, mitigation ETA, or resolution confirmation.",
        "output_format": "Ready-to-send status update with humanized tone and verified facts only.",
        "example_prompt": "/draft-response Write a 4-sentence stakeholder update on PSP login degradation recovery",
        "connectors": ["ServiceNow"],
        "icon": "chat",
        "first_comer_safe": True,
    },
    {
        "command": "/research",
        "slug": "research",
        "title": "Multi-Source Investigation",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/customer-research/SKILL.md",
        "summary": "Correlate ServiceNow history, Dynatrace logs/problems, CMDB & runbooks with full source attribution.",
        "when_to_use": "Deep-dive research on whether an issue has occurred before or spans multiple systems.",
        "output_format": "Synthesized answer citing exact tickets, problems, log timestamps & runbook sections.",
        "example_prompt": "/research Have we seen recurring HTTP 502 IdP callback failures across recent incidents or changes?",
        "connectors": ["ServiceNow", "Dynatrace", "App Runbook"],
        "icon": "search",
        "first_comer_safe": False,
    },
    {
        "command": "/humanize",
        "slug": "humanize",
        "title": "Humanize Writing",
        "category": "ITSM & Comms",
        "skill_slug": "itsm-support-communications",
        "skill_file": "skills/humanize-writing/SKILL.md",
        "summary": "Remove robotic AI phrasing and corporate templates while keeping 100% of facts, metrics & IDs intact.",
        "when_to_use": "Polishing outage comms, leadership notes, docs, or emails so they sound genuinely human.",
        "output_format": "Rewritten natural prose matching your audience — zero added or fabricated claims.",
        "example_prompt": "/humanize Make this executive incident summary sound direct and human without changing any numbers:",
        "connectors": ["Formatting Agent"],
        "icon": "chat",
        "first_comer_safe": True,
    },

    # --- Visuals & Playgrounds ---
    {
        "command": "/playground",
        "slug": "playground",
        "title": "Interactive HTML Playground",
        "category": "Visuals & Playgrounds",
        "skill_slug": "interactive-html-playground",
        "skill_file": "SKILL.md",
        "summary": "Build a single-file interactive HTML explorer with live controls, presets, preview & copyable prompt.",
        "when_to_use": "Exploring SQL/DQL parameters, design tokens, concept maps, or config trade-offs visually.",
        "output_format": "Self-contained `playground.html` rendered in Live Preview Studio & checked in browser.",
        "example_prompt": "/playground Create a PostgreSQL connection pool & retry-backoff interactive simulator",
        "connectors": ["Live Preview", "Visual Check"],
        "icon": "sliders",
        "first_comer_safe": True,
    },
    {
        "command": "/dashboard",
        "slug": "dashboard",
        "title": "Animated HTML Dashboard",
        "category": "Visuals & Playgrounds",
        "skill_slug": "gsap-motion-studio",
        "skill_file": "SKILL.md",
        "summary": "Transform uploaded CSV, Excel (.xlsx), PDF, or JSON data into an animated GSAP dashboard/infographic.",
        "when_to_use": "Turning operational metrics, SLA reports, or uploaded PDFs into interactive Light/Dark dashboards.",
        "output_format": "Single-file `dashboard.html` with animated charts, KPI counters, table filters & Dark Mode.",
        "example_prompt": "/dashboard Build an animated dark-mode executive SLA infographic from my attached report",
        "connectors": ["Live Preview", "GSAP Motion", "Visual Check"],
        "icon": "layout",
        "first_comer_safe": True,
    },
    {
        "command": "/presentation",
        "slug": "presentation",
        "title": "16:9 Animated Slide Deck",
        "category": "Visuals & Playgrounds",
        "skill_slug": "gsap-motion-studio",
        "skill_file": "references/keynote-deck-playbook.md",
        "summary": "Author a bespoke 1920x1080 Keynote-grade HTML presentation with custom per-slide SVG simulations, DrawSVG & MotionPath choreography.",
        "when_to_use": "Explaining business concepts, modernization proposals, system architecture, or executive reviews through rich visual animation.",
        "output_format": "Bespoke single-file `presentation.html` (1920x1080 scaled stage) with custom per-slide animations & Light/Dark toggle.",
        "example_prompt": "/presentation Create a 5-slide quarterly application reliability & MTTR review deck",
        "connectors": ["Live Preview", "GSAP Motion", "Visual Check"],
        "icon": "layers",
        "first_comer_safe": True,
    },
    {
        "command": "/visualize",
        "slug": "visualize",
        "title": "MermaidJS + GSAP Diagram",
        "category": "Visuals & Playgrounds",
        "skill_slug": "gsap-motion-studio",
        "skill_file": "SKILL.md",
        "summary": "Turn a solution, architecture, or incident flow into an animated MermaidJS Sequence/Flowchart visual.",
        "when_to_use": "Explaining sequence calls, remediation flowcharts, or system architecture inside Visualize.",
        "output_format": "Interactive `solution-visual.html` rendered live in Command Center's Visualize tab.",
        "example_prompt": "/visualize Create a MermaidJS Sequence Diagram showing how PSP checkout requests hit the DB pool bottleneck",
        "connectors": ["Visualize Tab", "MermaidJS + GSAP"],
        "icon": "sparkle",
        "first_comer_safe": False,
    },

    # --- Observability & SQL ---
    {
        "command": "/dql",
        "slug": "dql",
        "title": "Dynatrace 8.0.1 Grail DQL",
        "category": "Observability & SQL",
        "skill_slug": "dynatrace-grail-dql",
        "skill_file": "skills/dt-dql-essentials/SKILL.md",
        "summary": "Author, fix, or optimize Dynatrace Grail DQL queries across logs, spans, metrics, Davis problems & security.",
        "when_to_use": "Writing or debugging DQL queries without pitfalls (`loglevel`, `in()`, timeseries `rollup:`).",
        "output_format": "Executed copyable DQL card with CSV export + pitfall-free tuned DQL block.",
        "example_prompt": "/dql Top erroring services and log patterns over the last 2 hours in Grail",
        "connectors": ["Dynatrace", "Dynatrace DQL"],
        "icon": "terminal",
        "first_comer_safe": False,
    },
    {
        "command": "/dt-incident",
        "slug": "dt-incident",
        "title": "P1 Incident & Davis Problem RCA",
        "category": "Observability & SQL",
        "skill_slug": "dynatrace-grail-dql",
        "skill_file": "prompts/dt-incident-response.prompt.md",
        "summary": "Correlate active Davis Problems, ServiceNow incidents, response-time spikes & error logs into RCA.",
        "when_to_use": "Active production incident investigation spanning ServiceNow, Dynatrace & App Runbook.",
        "output_format": "Executive RCA, correlated problem/ticket IDs, blast radius & prioritized mitigation.",
        "example_prompt": "/dt-incident Investigate INC0012949 correlating Davis problems, latency spikes, and runbook steps",
        "connectors": ["Dynatrace", "ServiceNow", "App Runbook"],
        "icon": "activity",
        "first_comer_safe": False,
    },
    {
        "command": "/sql",
        "slug": "sql",
        "title": "Multi-Dialect SQL Analytics",
        "category": "Observability & SQL",
        "skill_slug": "multi-dialect-sql-analytics",
        "skill_file": "SKILL.md",
        "summary": "Write, translate, and run read-only SQL (CTEs, window functions, pivots) for Postgres, MSSQL, Oracle & MySQL.",
        "when_to_use": "Querying connected databases or authoring/translating complex SQL across enterprise dialects.",
        "output_format": "Validated copyable SQL card + schema-verified query result table.",
        "example_prompt": "/sql Write an Oracle and PostgreSQL CTE ranking P1/P2 incidents by assignment group",
        "connectors": ["SQL / DB", "Data Analyst"],
        "icon": "database",
        "first_comer_safe": False,
    },

    # --- Engineering Excellence (engineering-analytics-excellence) ---
    {
        "command": "/data-analytics",
        "slug": "data-analytics",
        "title": "KPI & Chart Advisor",
        "category": "Engineering",
        "skill_slug": "engineering-analytics-excellence",
        "skill_file": "skills/data-analytics/SKILL.md",
        "summary": "Choose decision-driving KPIs, baseline deltas, and the exact right chart types for any dataset.",
        "when_to_use": "Deciding what metrics a dashboard should highlight before generating visualizations.",
        "output_format": "KPI spec table (metric, formula, target, chart type) ready to build.",
        "example_prompt": "/data-analytics Recommend KPIs and charts for an application reliability & MTTR review dataset",
        "connectors": ["Data Analyst", "Live Preview"],
        "icon": "activity",
        "first_comer_safe": True,
    },
    {
        "command": "/db-optimize",
        "slug": "db-optimize",
        "title": "Database Query & Index Tuning",
        "category": "Engineering",
        "skill_slug": "engineering-analytics-excellence",
        "skill_file": "skills/database-optimization/SKILL.md",
        "summary": "Optimize slow SQL queries, eliminate N+1 scans, and design composite/covering indexes.",
        "when_to_use": "Latency spikes from DB queries, schema design reviews, or PostgreSQL/MSSQL/Oracle tuning.",
        "output_format": "Bottleneck diagnosis, exact `CREATE INDEX` recommendations & rewritten SQL.",
        "example_prompt": "/db-optimize Analyze slow incident-lookup queries and propose composite PostgreSQL indexes",
        "connectors": ["SQL / DB"],
        "icon": "database",
        "first_comer_safe": False,
    },
    {
        "command": "/debug",
        "slug": "debug",
        "title": "Systematic Root-Cause Debug",
        "category": "Engineering",
        "skill_slug": "engineering-analytics-excellence",
        "skill_file": "skills/debugging-and-error-recovery/SKILL.md",
        "summary": "Apply disciplined hypothesis-test-verify debugging to isolate the true root cause before patching.",
        "when_to_use": "Elusive production errors, flaky services, or regressions where guesswork wastes time.",
        "output_format": "Repro hypothesis matrix, telemetry verification & minimal verified fix.",
        "example_prompt": "/debug Isolate why OAuth callbacks return intermittent HTTP 502 during peak traffic",
        "connectors": ["Dynatrace", "Sandbox Python"],
        "icon": "code",
        "first_comer_safe": False,
    },
    {
        "command": "/security-review",
        "slug": "security-review",
        "title": "Security & Hardening Audit",
        "category": "Engineering",
        "skill_slug": "engineering-analytics-excellence",
        "skill_file": "skills/security-and-hardening/SKILL.md",
        "summary": "Audit configs, connectors, SQL inputs & permissions for secret leaks, SSRF, injection & RBAC gaps.",
        "when_to_use": "Reviewing connector configs, code changes, credential handling, or compliance readiness.",
        "output_format": "Severity-ranked findings table with concrete Vault & code hardening fixes.",
        "example_prompt": "/security-review Audit this connector YAML and database script for secret exposure or SQL injection",
        "connectors": ["Credential Vault", "Sandboxed Analysis"],
        "icon": "shield",
        "first_comer_safe": False,
    },

    # --- Skill Studio ---
    {
        "command": "/skill-creator",
        "slug": "skill-creator",
        "title": "Author or Improve a Skill",
        "category": "Skill Studio",
        "skill_slug": "skill-creator",
        "skill_file": "SKILL.md",
        "summary": "Design a new multi-file skill package, craft evals/evals.json, or optimize trigger descriptions.",
        "when_to_use": "Turning a recurring team SOP or script into a validated reusable Optimus skill.",
        "output_format": "Spec-valid SKILL.md draft, progressive-disclosure structure & verifiable evals.",
        "example_prompt": "/skill-creator Help me turn our Oracle Tablespace Alert SOP into a standard Optimus skill",
        "connectors": ["Skills Studio"],
        "icon": "sparkle",
        "first_comer_safe": True,
    },
]

_COMMAND_BY_NAME: dict[str, dict[str, Any]] = {
    c["command"].lower(): c for c in SLASH_SKILL_COMMANDS
}

_COMPOSER_HINT_TEMPLATES: dict[str, str] = {
    "/change-request": "Type /change-request to draft a CAB Change Request with impact & rollback plan…",
    "/triage": "Type /triage INC0012949 to prioritize tickets using live ServiceNow & Dynatrace…",
    "/dql": "Type /dql to write or optimize Dynatrace 8.0.1 Grail DQL queries without pitfalls…",
    "/playground": "Type /playground to build an interactive single-file HTML explorer in Live Preview…",
    "/humanize": "Type /humanize to rewrite stiff AI text cleanly without altering facts or numbers…",
    "/runbook": "Type /runbook to create an executable on-call recovery runbook for your app…",
    "/dashboard": "Type /dashboard or drop a CSV / XLSX / PDF to build an animated HTML dashboard…",
    "/db-optimize": "Type /db-optimize to tune slow SQL queries and design composite indexes…",
    "/escalate": "Type /escalate to package an L3 engineering escalation brief with full telemetry…",
    "/visualize": "Type /visualize for a MermaidJS + GSAP Sequence Diagram or Flowchart…",
    "/security-review": "Type /security-review to audit connectors, scripts & permissions for security gaps…",
    "/skill-creator": "Type /skill-creator to design a new SOP skill package with starter evals…",
}

_LEADING_SLASH_RE = re.compile(r"^\s*(/[a-z][a-z0-9-]*)(?:\s+(.*))?$", re.DOTALL | re.IGNORECASE)


def list_slash_commands(
    enabled_skill_slugs: set[str],
    *,
    is_first_comer: bool = False,
) -> dict[str, Any]:
    """Return available `/` slash commands and rotating one-by-one composer hints."""
    cmds: list[dict[str, Any]] = []
    for item in SLASH_SKILL_COMMANDS:
        if enabled_skill_slugs and item["skill_slug"] not in enabled_skill_slugs:
            continue
        if is_first_comer and not item.get("first_comer_safe", False):
            continue
        cmds.append(dict(item))

    allowed_names = {c["command"] for c in cmds}
    hints = [
        text
        for cmd_key, text in _COMPOSER_HINT_TEMPLATES.items()
        if cmd_key in allowed_names
    ]
    if not hints:
        hints = [
            "Type / to pick a skill (/playground, /humanize, /dashboard, /skill-creator)…",
            "Drop a CSV, Excel (.xlsx), or PDF to generate an animated HTML dashboard…",
        ]
    return {"commands": cmds, "composer_hints": hints}


def resolve_slash_command_directive(
    prompt_text: str,
    enabled_skill_slugs: set[str],
    *,
    is_first_comer: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """Detect a leading `/command` in prompt_text and build an explicit runtime activation directive."""
    m = _LEADING_SLASH_RE.match(prompt_text or "")
    if not m:
        return None, ""
    slash = m.group(1).lower()
    cmd = _COMMAND_BY_NAME.get(slash)
    if not cmd:
        return None, ""
    if enabled_skill_slugs and cmd["skill_slug"] not in enabled_skill_slugs:
        return None, ""
    if is_first_comer and not cmd.get("first_comer_safe", False):
        return None, ""

    remainder = (m.group(2) or "").strip()
    directive = (
        f"[ACTIVE SLASH SKILL INVOCATION: `{cmd['command']}` -> Skill `{cmd['skill_slug']}`]\n"
        f"- The user explicitly invoked `{cmd['command']}` ({cmd['title']}).\n"
        f"- FIRST call `read_skill_file('{cmd['skill_slug']}', '{cmd['skill_file']}')` to load the exact skill instructions.\n"
        f"- If working with enterprise connectors or live tools, also consult `read_skill_file('{cmd['skill_slug']}', 'references/optimus-connectors.md')`.\n"
        f"- Ground your work strictly in Optimus's real connectors ({', '.join(cmd['connectors'])}) — never invent unconfigured tools.\n"
        f"- Expected deliverable: {cmd['output_format']}\n"
        + (f"- Task focus from user: {remainder}\n" if remainder else "- If essential details are missing, gather context from active app/session tools first or ask a concise clarifying question.\n")
    )
    return cmd, directive
