"""Copilot tool registry: read-only observability/ITSM tools + approval-gated write tools.

All tools call the integration interfaces (``ITSMConnector`` / ``ObservabilityConnector``)
or the Optimus database. Write tools are marked ``requires_approval=True`` and are
intercepted by the agent harness to create a ``PendingAction`` requiring explicit
human approval before execution.
"""

from __future__ import annotations

import asyncio
import copy
import os
import shutil
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, func, select

from ..auth import can_approve_requests, is_admin_user, normalize_cn_group
from ..integrations.base import METRICS, ConnectorError
from ..integrations.registry import get_itsm, get_observability
from ..models import AppManager, ApprovalRequest, CustomConnector, SkillPackage, Team, TeamApplication, TeamMember, User, iso_utc, utcnow
from .browser_engine import BrowserError, get_browser_engine
from .dashboard_builder import _normalize_escaped_newlines, build_animated_html_dashboard, update_existing_dashboard
from .db_connectors import query_db_connector_readonly
from .dql_engine import execute_dql
from .features import is_feature_enabled
from .file_store import (
    conv_dir,
    list_session_files,
    read_text_file,
    save_text_file,
    sync_workspace_files,
)
from .python_connectors import run_python_connector
from .python_sandbox import (
    check_shell_sandbox_containment,
    install_session_venv_packages,
    run_isolated_python,
    session_venv_dir,
)
from .safety import check_destructive_command
from .session_memory import append_session_context, init_task_plan, read_session_memory, update_todo_step
from .skill_store import list_enabled_skill_packages, read_skill_package_file
from .sql_engine import execute_readonly_sql, inspect_schema, validate_sql_dialect


@dataclass(frozen=True)
class ToolContext:
    user: User
    team: Team | None
    app: TeamApplication | None
    environment: str = "Production"
    conversation_id: int | None = None
    is_first_comer: bool = False

    @property
    def env_config(self) -> dict[str, str]:
        if not self.app or not isinstance(self.app.config, dict):
            return {}
        return self.app.config.get(self.environment) or self.app.config.get("Production") or {}

    @property
    def assignment_group(self) -> str:
        return (self.env_config.get("assignment_group") or "").strip()

    @property
    def dynatrace_entity(self) -> str:
        return (self.env_config.get("dynatrace_entity") or "").strip()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    kind: str  # "read" | "write"
    source: str  # "ServiceNow" | "Dynatrace" | "Runbook" | "Directory"
    parameters: dict[str, Any]

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


TOOL_SPECS: list[ToolSpec] = [
    # --- ServiceNow Read ---
    ToolSpec(
        name="list_incidents",
        description=(
            "List ServiceNow incidents already scoped to the active application's assignment group. "
            "Call with {} or {'state': 'all'} to get all incidents. Do NOT pass the application name or acronym in query."
        ),
        kind="read",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "state": {
                    "type": "string",
                    "enum": ["active", "all", "resolved", "New", "In Progress", "On Hold"],
                    "description": "Filter by incident state (default: active). Use 'all' to include resolved.",
                },
                "priority": {
                    "type": "string",
                    "description": "Omit unless filtering to one priority: '1', '2', '3', or '4'.",
                },
                "query": {
                    "type": "string",
                    "description": "Omit unless searching for a specific symptom keyword (never pass the app name/acronym).",
                },
            },
        },
    ),
    ToolSpec(
        name="get_incident",
        description="Fetch full details and work notes for a specific ServiceNow incident by its number (e.g. INC0012948).",
        kind="read",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "ServiceNow incident number, e.g. INC0012948."},
            },
            "required": ["number"],
        },
    ),
    ToolSpec(
        name="list_changes",
        description="List ServiceNow Change Requests (CHGs) for the active application's assignment group.",
        kind="read",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "state": {"type": "string", "description": "Optional state filter (New, Assess, Authorize, Scheduled, Closed)."},
            },
        },
    ),
    ToolSpec(
        name="get_change",
        description="Fetch full details (including implementation, backout, and test plans) for a specific ServiceNow Change Request (e.g. CHG0030110).",
        kind="read",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "ServiceNow change number, e.g. CHG0030110."},
            },
            "required": ["number"],
        },
    ),
    ToolSpec(
        name="list_requests",
        description="List open ServiceNow Service Requests (RITMs) for the active application's assignment group.",
        kind="read",
        source="ServiceNow",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="search_cmdb",
        description="Search the ServiceNow CMDB catalog for applications / configuration items by name, CI number, or service.",
        kind="read",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword (name, CI number, or business service)."},
            },
            "required": ["query"],
        },
    ),
    # --- Dynatrace Read ---
    ToolSpec(
        name="list_dynatrace_problems",
        description="List Dynatrace observability problems (alerts, root causes, impacted users) for the active application's configured Dynatrace entity.",
        kind="read",
        source="Dynatrace",
        parameters={
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["OPEN", "CLOSED", ""],
                    "description": "Filter by problem status (default: OPEN).",
                },
                "hours": {"type": "integer", "description": "Lookback window in hours (default: 72)."},
            },
        },
    ),
    ToolSpec(
        name="get_dynatrace_metrics",
        description="Fetch Dynatrace metric time-series and baseline comparison for the active application.",
        kind="read",
        source="Dynatrace",
        parameters={
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "enum": list(METRICS.keys()),
                    "description": "Metric to query: response_time, failure_rate, throughput, or cpu.",
                },
                "hours": {"type": "integer", "description": "Lookback window in hours (default: 6)."},
            },
            "required": ["metric"],
        },
    ),
    ToolSpec(
        name="get_dynatrace_entity",
        description="Get Dynatrace entity health status (HEALTHY / DEGRADED / CRITICAL) and open problem count.",
        kind="read",
        source="Dynatrace",
        parameters={"type": "object", "properties": {}},
    ),
    # --- App Runbook & Team Directory ---
    ToolSpec(
        name="get_app_runbook",
        description="Read the active application's operations runbook (architecture, common issues, mitigation steps, escalation rules).",
        kind="read",
        source="Runbook",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="get_team_directory",
        description="Get the support team's leads, members, and supported applications for escalation and ownership questions.",
        kind="read",
        source="Directory",
        parameters={"type": "object", "properties": {}},
    ),
    # --- ServiceNow Write (Approval-gated, Agent mode only) ---
    ToolSpec(
        name="add_work_note",
        description="Append an investigation or status work note to an existing ServiceNow incident. Requires human approval before executing.",
        kind="write",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "ServiceNow incident number, e.g. INC0012948."},
                "note": {"type": "string", "description": "Clear, concise work note summarizing evidence or action taken."},
            },
            "required": ["number", "note"],
        },
    ),
    ToolSpec(
        name="update_incident",
        description="Update fields (state, priority, assigned_to) on an existing ServiceNow incident. Requires human approval before executing.",
        kind="write",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "number": {"type": "string", "description": "ServiceNow incident number, e.g. INC0012948."},
                "state": {"type": "string", "enum": ["New", "In Progress", "On Hold", "Resolved"]},
                "priority": {"type": "string", "enum": ["1 - Critical", "2 - High", "3 - Moderate", "4 - Low"]},
                "assigned_to": {"type": "string", "description": "Full name of the support engineer."},
            },
            "required": ["number"],
        },
    ),
    ToolSpec(
        name="create_incident",
        description="Create a new ServiceNow incident for the active application. Requires human approval before executing.",
        kind="write",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "short_description": {"type": "string", "description": "Concise incident title."},
                "description": {"type": "string", "description": "Detailed symptoms, impact, and evidence."},
                "priority": {"type": "string", "enum": ["1 - Critical", "2 - High", "3 - Moderate", "4 - Low"]},
                "assigned_to": {"type": "string", "description": "Optional engineer name."},
                "category": {"type": "string", "description": "e.g. Performance, Authentication, Integration, Application."},
            },
            "required": ["short_description", "description"],
        },
    ),
    ToolSpec(
        name="create_change_request",
        description="Draft and create a ServiceNow Change Request (CHG) with implementation, backout, and test plans. Requires human approval before executing.",
        kind="write",
        source="ServiceNow",
        parameters={
            "type": "object",
            "properties": {
                "short_description": {"type": "string", "description": "Change title."},
                "description": {"type": "string", "description": "Business justification and linked incident(s)."},
                "type": {"type": "string", "enum": ["Standard", "Normal", "Emergency"]},
                "risk": {"type": "string", "enum": ["Low", "Moderate", "High"]},
                "implementation_plan": {"type": "string", "description": "Step-by-step execution steps."},
                "backout_plan": {"type": "string", "description": "Rollback procedure if validation fails."},
                "test_plan": {"type": "string", "description": "Post-change verification checks."},
            },
            "required": ["short_description", "implementation_plan", "backout_plan"],
        },
    ),
    # --- Session File Generation (Plan & Agent modes) ---
    ToolSpec(
        name="write_session_file",
        description="Create or overwrite a downloadable file in the session workspace (e.g. report.md, incidents.csv, postmortem.md, plan.md, config.yaml, dashboard.html, diag.py). The file immediately appears in the Files tab for preview and download.",
        kind="read",
        source="Files",
        parameters={
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "File name with extension, e.g. incident-report.md or incidents.csv."},
                "content": {"type": "string", "description": "Complete file contents."},
                "description": {"type": "string", "description": "Short summary of what this file contains."},
            },
            "required": ["filename", "content"],
        },
    ),
    ToolSpec(
        name="read_session_file",
        description="Read the contents of a file previously generated in this session workspace.",
        kind="read",
        source="Files",
        parameters={
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "File name in the session workspace."},
            },
            "required": ["filename"],
        },
    ),
    ToolSpec(
        name="list_session_files",
        description="List all files and screenshots generated in this session workspace.",
        kind="read",
        source="Files",
        parameters={"type": "object", "properties": {}},
    ),
    # --- Antigravity-style Browser Use (Agent mode) ---
    ToolSpec(
        name="browser_open",
        description=(
            "Open a local session HTML filename (e.g. 'dashboard.html', 'presentation.html') or a web URL in a headless browser, "
            "capture a PNG verification screenshot, run an automated DOM & SVG Visual QA Audit across every slide/view "
            "(checking text overflow, element/node overlap, missing/invisible SVG connectors, rounded border clipping distortion, "
            "hidden-slide filter ghost noise, WCAG contrast, and GSAP animations), and inspect console/HTTP errors. "
            "If `visual_audit.passed` is false or `console_errors` is non-empty, fix the underlying HTML/tool output at the source "
            "(never inject brittle DOM-patching hacks) and re-run `browser_open` until `verified_ok` is true."
        ),
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Local session HTML filename (e.g. 'dashboard.html') or full http:// / https:// URL to open."},
            },
            "required": ["url"],
        },
    ),
    ToolSpec(
        name="browser_click",
        description="Click a button, link, tab, or element on the currently open browser page by visible text or CSS selector, then capture an updated screenshot.",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Visible button/link text or CSS selector to click."},
            },
            "required": ["target"],
        },
    ),
    ToolSpec(
        name="browser_type",
        description="Type text into a form input or search box on the open browser page (by label, placeholder, or CSS selector) and capture a screenshot.",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Input label, placeholder, or CSS selector."},
                "text": {"type": "string", "description": "Text to enter."},
                "submit": {"type": "boolean", "description": "Press Enter after typing (default: false)."},
            },
            "required": ["target", "text"],
        },
    ),
    ToolSpec(
        name="browser_screenshot",
        description="Capture a fresh PNG screenshot of the currently open browser page.",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "full_page": {"type": "boolean", "description": "Capture full scrollable page (default: false)."},
                "label": {"type": "string", "description": "Caption describing what this screenshot verifies."},
            },
        },
    ),
    ToolSpec(
        name="browser_extract",
        description="Extract visible text and console/network errors from the currently open browser page (or a specific CSS selector).",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "selector": {"type": "string", "description": "Optional CSS selector (defaults to full body text)."},
            },
        },
    ),
    ToolSpec(
        name="browser_scroll",
        description="Scroll the currently open browser page ('down', 'up', 'bottom', or 'top') to load lazy-rendered products, tables, or sections, then capture an updated screenshot with newly visible interactive links and prices.",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["down", "up", "bottom", "top"], "description": "Scroll direction (default: down)."},
                "pixels": {"type": "integer", "description": "Pixels to scroll for up/down (default: 900)."},
            },
        },
    ),
    ToolSpec(
        name="browser_query",
        description="Fast DOM inspection across the ENTIRE loaded browser page: find all matching links (with exact href URLs), extract all priced items/products sorted cheapest-first, and return matching text snippets without taking extra screenshots.",
        kind="read",
        source="Browser",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional keywords to filter links, products, prices, and text (e.g. 'watch', 'SE', 'band', 'price'). Leave blank to list top links and cheapest items on the page."},
                "include_prices": {"type": "boolean", "description": "Extract priced items sorted ascending by price (default: true)."},
                "include_links": {"type": "boolean", "description": "Extract matching links with full href URLs (default: true)."},
                "limit": {"type": "integer", "description": "Max links and priced items to return (default: 30)."},
            },
        },
    ),
    ToolSpec(
        name="browser_close",
        description="Close the active browser session when web inspection is complete.",
        kind="read",
        source="Browser",
        parameters={"type": "object", "properties": {}},
    ),
    # --- Session Working Memory & Goal-Driven Task Planning (`TODO.md` + `context.md`) ---
    ToolSpec(
        name="init_task_plan",
        description=(
            "Analyze the user's request, conclude the exact final goal & success criteria, and write a persistent step-by-step "
            "`TODO.md` checklist plus `context.md` working memory inside this user's unique temporary session folder. "
            "ALWAYS call this first on any multi-step web browsing, research, comparison, or operational investigation task."
        ),
        kind="read",
        source="Memory",
        parameters={
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Clear, concrete statement of the final goal to achieve before replying."},
                "steps": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered list of 2 to 8 concrete steps to execute sequentially until the goal is achieved.",
                },
                "success_criteria": {"type": "string", "description": "What concrete verified data/proof must be collected to mark the goal done."},
                "notes": {"type": "string", "description": "Optional initial analysis or strategy notes saved into context.md."},
            },
            "required": ["goal", "steps"],
        },
    ),
    ToolSpec(
        name="update_todo_step",
        description=(
            "Update a step in `TODO.md` (`done`, `in_progress`, `blocked`, or `pending`) and automatically log the step's "
            "grounded evidence/findings into `context.md`. Call this after completing each step in your plan."
        ),
        kind="read",
        source="Memory",
        parameters={
            "type": "object",
            "properties": {
                "step_number": {"type": "integer", "description": "1-based step number in TODO.md."},
                "status": {"type": "string", "enum": ["done", "in_progress", "blocked", "pending"], "description": "Updated status for this step."},
                "evidence": {"type": "string", "description": "Concise grounded findings, URLs, prices, or observations recorded into TODO.md and context.md."},
            },
            "required": ["step_number", "status"],
        },
    ),
    ToolSpec(
        name="update_session_context",
        description="Record discovered facts, extracted product prices, visited URLs, or intermediate notes into this session's temporary `context.md` memory file.",
        kind="read",
        source="Memory",
        parameters={
            "type": "object",
            "properties": {
                "heading": {"type": "string", "description": "Short section heading, e.g. 'Apple Watch Prices Extracted'."},
                "content": {"type": "string", "description": "Grounded facts, prices, URLs, or tables to remember in this session."},
            },
            "required": ["heading", "content"],
        },
    ),
    ToolSpec(
        name="read_session_memory",
        description="Read this session's `TODO.md` checklist (including remaining unchecked steps) and `context.md` working memory.",
        kind="read",
        source="Memory",
        parameters={"type": "object", "properties": {}},
    ),
    # --- Orchestrator Discovery & Delegation (Prime) ---
    ToolSpec(
        name="list_available_agents",
        description=(
            "List all currently enabled Inbuilt and Custom specialist agents available for orchestration "
            "in the active team and application context, including each agent's slug, kind (inbuilt/custom), "
            "role, description, tools, and skills."
        ),
        kind="read",
        source="Orchestrator",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="delegate_to_agent",
        description=(
            "Delegate a focused subtask to a specialist inbuilt or custom-built agent "
            "(e.g. 'itsm' for ServiceNow tickets/changes, 'analyzer' for Dynatrace DQL/logs/problems/RCA, "
            "'configuration' for team/app onboarding & config, 'browser' for live UI inspection, 'formatting' for report formatting, "
            "or any enabled custom agent slug)."
        ),
        kind="read",
        source="Orchestrator",
        parameters={
            "type": "object",
            "properties": {
                "agent_slug": {"type": "string", "description": "Target specialist agent slug (e.g. itsm, analyzer, configuration, browser, formatting, or custom slug)."},
                "task": {"type": "string", "description": "Clear, concrete task instructions and any IDs (INC, CHG, URL, entity) the specialist needs."},
            },
            "required": ["agent_slug", "task"],
        },
    ),
    # --- Dynatrace Grail DQL & Log Analysis (Analyzer Agent) ---
    ToolSpec(
        name="query_dynatrace_dql",
        description=(
            "Write and execute a Dynatrace Query Language (DQL) query against Grail logs "
            "(e.g. `fetch logs | filter loglevel == \"ERROR\" | sort timestamp desc | limit 20` or "
            "`fetch logs | summarize count() by service.name`). Returns structured rows and a copyable DQL artifact."
        ),
        kind="read",
        source="Dynatrace DQL",
        parameters={
            "type": "object",
            "properties": {
                "dql": {"type": "string", "description": "Valid Dynatrace DQL query starting with `fetch logs`."},
                "explanation": {"type": "string", "description": "Brief summary of what this DQL query checks."},
            },
            "required": ["dql"],
        },
    ),
    ToolSpec(
        name="search_dynatrace_logs",
        description="Quickly search Dynatrace Grail logs by loglevel (ERROR/WARN/INFO) and keyword; automatically builds and runs the corresponding DQL query.",
        kind="read",
        source="Dynatrace Logs",
        parameters={
            "type": "object",
            "properties": {
                "loglevel": {"type": "string", "description": "Optional log level filter: ERROR, WARN, or INFO."},
                "query": {"type": "string", "description": "Optional substring to search inside log content (e.g. Hikari, 504, timeout)."},
                "limit": {"type": "integer", "description": "Max log records to return (default: 20)."},
            },
        },
    ),
    # --- Dashboard Studio Tools (Generate & Iteratively Update Live HTML Dashboards) ---
    ToolSpec(
        name="generate_html_dashboard",
        description=(
            "Build a polished, 100% self-contained single-file animated interactive HTML dashboard or infographic directly from an uploaded "
            "CSV, Excel (.xlsx), JSON, or PDF (.pdf) file in this conversation sandbox (animated infographic hero, document metadata cards, "
            "KPI count-up cards, interactive filters, live search, animated SVG bar/line/area/donut charts, optional per-column table filters, "
            "and sortable table — zero external CDNs). Pass a .pdf filename directly (do NOT convert PDF to CSV first). "
            "Call `browser_open` on the generated filename afterward to visually verify 0 console errors. "
            "To modify an existing dashboard later (e.g. add line graph, add table filters, change theme/style/colors), call `update_html_dashboard` instead."
        ),
        kind="read",
        source="Dashboard Studio",
        parameters={
            "type": "object",
            "properties": {
                "source_file": {"type": "string", "description": "Filename of the uploaded CSV, XLSX, JSON, or PDF file in this session (e.g. Site_Summary_Report.pdf or sample-quarterly-sla-metrics.csv)."},
                "filename": {"type": "string", "description": "Output HTML filename (default: dashboard.html)."},
                "title": {"type": "string", "description": "Executive dashboard or infographic title."},
                "subtitle": {"type": "string", "description": "Short subtitle describing the report or dataset."},
                "insights": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional 2-4 concise executive insight badges grounded in the document/dataset.",
                },
                "charts": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["bar", "line", "area", "donut"]},
                    "description": "Charts to render (default: ['bar', 'donut']). Include 'line' for an animated line graph or 'area' for an area trend chart.",
                },
                "table_filters": {
                    "type": "boolean",
                    "description": "Include per-column dropdown/comparator filter inputs in the Data Explorer table header (default: false).",
                },
                "theme": {
                    "type": "string",
                    "enum": ["light", "dark", "midnight"],
                    "description": "Visual theme (default: 'light').",
                },
                "style": {
                    "type": "string",
                    "enum": ["executive", "infographic"],
                    "description": "Visual layout style: 'infographic' (animated gradient hero, metadata cards & visual section tiles — default for PDFs) or 'executive'.",
                },
                "accent_color": {
                    "type": "string",
                    "description": "Optional hex accent color, e.g. '#0000c9' or '#0d9488'.",
                },
            },
            "required": ["source_file"],
        },
    ),
    ToolSpec(
        name="update_html_dashboard",
        description=(
            "Modify an existing interactive HTML dashboard in this session IN PLACE without losing prior settings — "
            "for example: add or remove charts (`add_charts: ['line']` or `['area']`), enable per-column table filters "
            "(`table_filters: true`), switch theme (`light`, `dark`, `midnight`), change accent color/title/subtitle/insights, "
            "set default metric or filters, add conditional cell highlight rules, or apply custom CSS/JS/HTML edits. "
            "The 70/30 Live Preview refreshes automatically. Call `browser_open` on the updated filename afterward to verify 0 console errors."
        ),
        kind="read",
        source="Dashboard Studio",
        parameters={
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Existing HTML dashboard filename (defaults to the latest .html file in this session, e.g. 'dashboard.html')."},
                "add_charts": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["bar", "line", "area", "donut"]},
                    "description": "Add one or more chart types to the existing dashboard (e.g. ['line'] or ['line', 'area']).",
                },
                "remove_charts": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["bar", "line", "area", "donut"]},
                    "description": "Remove one or more chart types from the dashboard.",
                },
                "charts": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["bar", "line", "area", "donut"]},
                    "description": "Replace the full ordered list of charts (e.g. ['bar', 'line', 'donut']).",
                },
                "table_filters": {
                    "type": "boolean",
                    "description": "Set true to add per-column dropdown and numeric comparator (>20, <99.9) filters to the Data Explorer table header.",
                },
                "theme": {
                    "type": "string",
                    "enum": ["light", "dark", "midnight"],
                    "description": "Switch the dashboard theme.",
                },
                "style": {
                    "type": "string",
                    "enum": ["executive", "infographic"],
                    "description": "Switch between 'infographic' (animated gradient hero & infographic tiles) and 'executive'.",
                },
                "accent_color": {"type": "string", "description": "Hex accent color (e.g. '#0d9488', '#6366f1')."},
                "title": {"type": "string", "description": "Updated dashboard title."},
                "subtitle": {"type": "string", "description": "Updated dashboard subtitle."},
                "insights": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Replace the executive insight badges.",
                },
                "add_insights": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Append new insight badges.",
                },
                "default_metric": {"type": "string", "description": "Default numeric column shown in charts."},
                "show_kpis": {"type": "boolean", "description": "Show or hide the KPI summary strip."},
                "show_table": {"type": "boolean", "description": "Show or hide the Data Explorer table."},
                "highlight_rules": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "op": {"type": "string", "enum": [">", ">=", "<", "<=", "==", "!="]},
                            "value": {"type": "number"},
                            "color": {"type": "string", "enum": ["coral", "amber", "green"]},
                        },
                    },
                    "description": "Optional conditional table cell highlight rules (e.g. highlight MTTR_Minutes > 20 in coral).",
                },
                "extra_css": {"type": "string", "description": "Optional extra CSS rules to inject."},
                "extra_js": {"type": "string", "description": "Optional extra JavaScript snippet to run after render."},
                "html_edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "find": {"type": "string"},
                            "replace": {"type": "string"},
                        },
                    },
                    "description": "Optional exact search/replace patches on the rendered HTML.",
                },
            },
        },
    ),
    ToolSpec(
        name="generate_html_presentation",
        description=(
            "Build a polished, 100% self-contained single-file 16:9 animated interactive HTML presentation / slide deck "
            "using Optimus's standard GSAP Motion Studio template (Pfizer Digital Blue & Optimus cyan/teal gradients, "
            "Light & Dark mode with instant toggle, smooth transitions, animated conceptual SVG dataflow diagrams "
            "[`pipeline`, `hub`, `cause_effect`, `layered`, `loop`] with glowing traveling data packets, KPI count-ups, "
            "and animated bar charts — zero external CDNs). For conceptual/design/business decks, author rich `diagram` "
            "slides (`nodes` + `edges`) so business stakeholders can visually follow the idea and dataflow effortlessly. "
            "Call `browser_open` on the generated filename afterward to visually verify 0 console errors."
        ),
        kind="read",
        source="Dashboard Studio",
        parameters={
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Output HTML filename (default: presentation.html)."},
                "title": {"type": "string", "description": "Presentation title."},
                "subtitle": {"type": "string", "description": "Short deck subtitle."},
                "source_file": {
                    "type": "string",
                    "description": "Optional uploaded PDF, CSV, XLSX, or JSON filename in this session to auto-synthesize slides from when `slides` is omitted.",
                },
                "theme": {
                    "type": "string",
                    "enum": ["light", "dark"],
                    "description": "Initial visual theme (default: 'light'; users can always toggle Light/Dark live inside the deck).",
                },
                "accent_color": {"type": "string", "description": "Optional hex accent color (default: '#0000c9')."},
                "slides": {
                    "type": "array",
                    "description": "Ordered list of slides (2-12 slides). Prefer conceptual `diagram` slides (`pipeline`, `hub`, `cause_effect`, `layered`, `loop`) alongside `metrics`/`chart` so business readers grasp the idea visually.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "eyebrow": {"type": "string"},
                            "title": {"type": "string"},
                            "subtitle": {"type": "string"},
                            "layout": {
                                "type": "string",
                                "enum": [
                                    "cover",
                                    "dataflow",
                                    "diagram",
                                    "architecture",
                                    "cause_effect",
                                    "loop",
                                    "metrics",
                                    "chart",
                                    "bullets",
                                    "workflow",
                                    "comparison",
                                    "takeaway",
                                ],
                            },
                            "cover_style": {
                                "type": "string",
                                "enum": ["auto", "kpi_pulse", "story_arc", "concept_hub"],
                                "description": "Optional Slide 1 cover visual style when no custom Slide 1 `diagram` is provided: 'kpi_pulse' (animated radial KPI gauge + live trend sparkline from deck metrics/bars), 'story_arc' (animated narrative flow from deck stages), 'concept_hub' (topic-centered concept map), or 'auto' (picks the best match for the deck).",
                            },
                            "diagram": {
                                "type": "object",
                                "description": "Animated SVG conceptual dataflow diagram rendered with Pfizer Blue / Optimus gradients and moving data packets.",
                                "properties": {
                                    "type": {
                                        "type": "string",
                                        "enum": ["pipeline", "hub", "cause_effect", "layered", "loop"],
                                        "description": "Diagram topology matching the concept.",
                                    },
                                    "caption": {"type": "string", "description": "1-line business takeaway below the animated diagram."},
                                    "nodes": {
                                        "type": "array",
                                        "description": "3-6 concise conceptual nodes.",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "id": {"type": "string"},
                                                "label": {"type": "string"},
                                                "sub": {"type": "string"},
                                                "badge": {"type": "string"},
                                                "tone": {
                                                    "type": "string",
                                                    "enum": ["pfizer", "electric", "cyan", "teal", "iris", "emerald", "warn", "coral"],
                                                },
                                            },
                                        },
                                    },
                                    "edges": {
                                        "type": "array",
                                        "description": "Directed conceptual connections with optional short labels.",
                                        "items": {
                                            "type": "object",
                                            "properties": {
                                                "from": {"type": "string"},
                                                "to": {"type": "string"},
                                                "label": {"type": "string"},
                                            },
                                        },
                                    },
                                },
                            },
                            "metrics": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string"},
                                        "value": {"type": ["number", "string"]},
                                        "prefix": {"type": "string"},
                                        "suffix": {"type": "string"},
                                        "detail": {"type": "string"},
                                    },
                                },
                            },
                            "bars": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string"},
                                        "value": {"type": "number"},
                                        "suffix": {"type": "string"},
                                    },
                                },
                            },
                            "bullets": {
                                "type": "array",
                                "items": {"type": ["object", "string"]},
                            },
                            "steps": {
                                "type": "array",
                                "items": {"type": ["object", "string"]},
                            },
                            "callout": {"type": "string"},
                        },
                    },
                },
            },
        },
    ),
    ToolSpec(
        name="generate_solution_visual",
        description=(
            "Build an interactive, self-contained single-file MermaidJS + GSAP 3 visualization (`solution-visual.html`) "
            "for a Command Center solution, incident triage, or workflow (supports Sequence Diagrams, Flowcharts, "
            "Animated Infographics, Architecture diagrams, or Smart Auto mode with Pfizer Light & Dark Mode toggle, "
            "zoom controls, SVG export, and GSAP choreography — zero external CDNs). "
            "Call `browser_open(url='<filename>')` afterward to visually verify 0 console errors."
        ),
        kind="read",
        source="Visualizer",
        parameters={
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "Output HTML filename (default: solution-visual.html)."},
                "title": {"type": "string", "description": "Clear visual title summarizing the solution."},
                "subtitle": {"type": "string", "description": "Short subtitle describing the scope or incident."},
                "visual_type": {
                    "type": "string",
                    "enum": ["sequence", "flowchart", "infographic", "architecture", "auto"],
                    "description": "Type of visualization: 'sequence' (MermaidJS sequenceDiagram), 'flowchart' (MermaidJS flowchart), 'infographic' (GSAP 3 animated workflow & KPIs), 'architecture', or 'auto' (best combination).",
                },
                "mermaid_code": {
                    "type": "string",
                    "description": "Valid MermaidJS syntax (e.g. sequenceDiagram or flowchart LR). Quote node labels containing parentheses or punctuation.",
                },
                "metrics": {
                    "type": "array",
                    "description": "Optional 2-4 headline KPIs for the solution (label, value, detail).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {"type": "string"},
                            "value": {"type": ["number", "string"]},
                            "prefix": {"type": "string"},
                            "suffix": {"type": "string"},
                            "detail": {"type": "string"},
                        },
                    },
                },
                "steps": {
                    "type": "array",
                    "description": "Ordered remediation or workflow steps (title, detail, owner).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "detail": {"type": "string"},
                            "owner": {"type": "string"},
                        },
                    },
                },
                "highlights": {
                    "type": "array",
                    "description": "Optional 2-4 root-cause / remediation / risk highlight cards (tag, title, detail).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tag": {"type": "string"},
                            "title": {"type": "string"},
                            "detail": {"type": "string"},
                        },
                    },
                },
                "takeaway": {"type": "string", "description": "One-sentence executive takeaway banner."},
                "theme": {"type": "string", "enum": ["light", "dark"], "description": "Initial theme (default: 'light')."},
            },
            "required": ["title"],
        },
    ),
    ToolSpec(
        name="list_joinable_teams",
        description="List approved Pfizer support teams available to join (returns public team name and description only — never exposes private members, emails, or applications).",
        kind="read",
        source="Onboarding",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional search substring to filter team names or descriptions."},
            },
        },
    ),
    ToolSpec(
        name="config_request_join_team",
        description="Submit a request for the signed-in user to join an existing approved Pfizer support team as a Member (awaits Site Manager or Admin approval).",
        kind="read",
        source="Onboarding",
        parameters={
            "type": "object",
            "properties": {
                "team_name": {"type": "string", "description": "Exact or partial name of the approved team to request joining."},
            },
            "required": ["team_name"],
        },
    ),
    ToolSpec(
        name="get_my_onboarding_status",
        description="Check the signed-in user's own Team Create, Team Join, or App Onboarding approval requests and reviewer notes.",
        kind="read",
        source="Onboarding",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="config_onboard_team",
        description="Create a new Pfizer support team (with optional AD CN group mappings) and assign the current user as Team Lead.",
        kind="read",
        source="Configuration",
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Unique team name."},
                "description": {"type": "string", "description": "Short team description."},
                "lead_cn_group": {"type": "string", "description": "Optional AD CN group granting Team Lead role."},
                "member_cn_group": {"type": "string", "description": "Optional AD CN group granting Team Member role."},
            },
            "required": ["name"],
        },
    ),
    ToolSpec(
        name="config_onboard_app",
        description="Link a ServiceNow CMDB application (by CI number or name) to the active or specified team.",
        kind="read",
        source="Configuration",
        parameters={
            "type": "object",
            "properties": {
                "ci_query": {"type": "string", "description": "CMDB CI number (e.g. CI-11204) or application name."},
                "team_name": {"type": "string", "description": "Optional team name (defaults to the active team)."},
            },
            "required": ["ci_query"],
        },
    ),
    ToolSpec(
        name="config_offboard_app",
        description="Offboard (unlink/remove) an onboarded application from a support team by CI number or name. Requires human approval (Allow Once / Allow for Session / Reject).",
        kind="write",
        source="Configuration",
        parameters={
            "type": "object",
            "properties": {
                "ci_query": {"type": "string", "description": "Application CI number (e.g. CI-10562) or application name to offboard."},
                "team_name": {"type": "string", "description": "Optional team name to offboard the app from (defaults to the active team)."},
            },
            "required": ["ci_query"],
        },
    ),
    ToolSpec(
        name="config_update_app",
        description="Update the active application's Production/Staging ServiceNow queue, Dynatrace entity, custom connections, App Skills, or custom Tools.",
        kind="read",
        source="Configuration",
        parameters={
            "type": "object",
            "properties": {
                "environment": {"type": "string", "enum": ["Production", "Staging"], "description": "Target environment (default: Production)."},
                "assignment_group": {"type": "string", "description": "Optional new ServiceNow assignment group."},
                "dynatrace_entity": {"type": "string", "description": "Optional new Dynatrace entity ID."},
                "add_connection_name": {"type": "string", "description": "Optional custom connection name (e.g. Splunk Logs)."},
                "add_connection_type": {"type": "string", "description": "Optional custom connection type (e.g. Splunk, Datadog, GitHub, API)."},
                "add_connection_endpoint": {"type": "string", "description": "Optional connection URL/endpoint."},
                "add_skill_name": {"type": "string", "description": "Optional new App Skill name."},
                "add_skill_content": {"type": "string", "description": "Optional Markdown content for the new App Skill."},
                "add_tool_name": {"type": "string", "description": "Optional new custom tool snake_case name."},
                "add_tool_description": {"type": "string", "description": "Optional description for the new custom tool."},
            },
        },
    ),
    # --- Multi-file Skill Package Progressive-Disclosure Tools ---
    ToolSpec(
        name="list_skill_packages",
        description="List all enabled standardized multi-file Agent Skill packages (SKILL.md + references/ + scripts/ + examples/) available in Optimus.",
        kind="read",
        source="Skills",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="read_skill_file",
        description="Read SKILL.md or any nested file (e.g. references/sop-reference.md, references/runtime.md, examples/EXAMPLES.md, scripts/...) inside an enabled Skill Package.",
        kind="read",
        source="Skills",
        parameters={
            "type": "object",
            "properties": {
                "skill_slug": {"type": "string", "description": "Skill package slug, e.g. pfizer-p1-incident-triage."},
                "path": {"type": "string", "description": "Relative file path inside the skill folder (default: SKILL.md)."},
            },
            "required": ["skill_slug"],
        },
    ),
    # --- Data Analyst SQL Tools (PostgreSQL, MSSQL, Oracle, MySQL, Snowflake, SQLite) ---
    ToolSpec(
        name="inspect_database_schema",
        description="Inspect live database tables, column names, data types, primary/foreign keys, and row counts before writing SQL queries.",
        kind="read",
        source="SQL / Database",
        parameters={
            "type": "object",
            "properties": {
                "table_filter": {"type": "string", "description": "Optional substring to filter table names (e.g. 'sn_', 'dt_', 'team'). Leave blank for all tables."},
            },
        },
    ),
    ToolSpec(
        name="run_readonly_sql_query",
        description="Execute a strictly read-only SQL query (SELECT, WITH CTE, or EXPLAIN) against the live operational database and return structured rows + a copyable SQL result card. Mutations (INSERT/UPDATE/DELETE/DROP) are blocked.",
        kind="read",
        source="SQL / Database",
        parameters={
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "Read-only SQL query (SELECT or WITH CTE)."},
                "limit": {"type": "integer", "description": "Maximum rows to return (default: 100, max: 250)."},
            },
            "required": ["sql"],
        },
    ),
    ToolSpec(
        name="validate_sql_dialect",
        description="Validate and lint a complex SQL query for a target database dialect (PostgreSQL, MSSQL, Oracle, MySQL, Snowflake, SQLite) and emit a verified, copyable SQL card with dialect compatibility and performance notes.",
        kind="read",
        source="SQL / Database",
        parameters={
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "Full SQL query to validate for the target dialect."},
                "dialect": {
                    "type": "string",
                    "description": "Target DB dialect: PostgreSQL, MSSQL, Oracle, MySQL, Snowflake, or SQLite.",
                },
            },
            "required": ["sql", "dialect"],
        },
    ),
    ToolSpec(
        name="list_app_connectors",
        description="List all Database Connectors (PostgreSQL, Oracle, MSSQL, Snowflake, etc.) and Reusable Python Connectors configured for the active application in the current environment.",
        kind="read",
        source="SQL / Database",
        parameters={"type": "object", "properties": {}},
    ),
    ToolSpec(
        name="query_app_database",
        description="Execute a strictly read-only SQL query against one of the active application's configured Database Connectors using its encrypted Credential Vault secret.",
        kind="read",
        source="SQL / Database",
        parameters={
            "type": "object",
            "properties": {
                "connection_name": {"type": "string", "description": "Name of the configured DB connector on this application."},
                "sql": {"type": "string", "description": "Read-only SELECT / WITH CTE query."},
                "limit": {"type": "integer", "description": "Max rows (default: 100, max: 250)."},
            },
            "required": ["connection_name", "sql"],
        },
    ),
    ToolSpec(
        name="run_app_python_connector",
        description="Execute a Reusable Custom Python Connector attached to the active application (injecting its bound Vault secrets inside an isolated sandbox).",
        kind="read",
        source="Custom Connector",
        parameters={
            "type": "object",
            "properties": {
                "connection_name": {"type": "string", "description": "Name of the attached Python Connector node on this application."},
                "params": {"type": "object", "description": "Optional runtime parameters dictionary passed to execute(config, secrets, params)."},
            },
            "required": ["connection_name"],
        },
    ),
    # --- Computer Use: Sandboxed Python & Shell/PowerShell Execution (Human Approval Required) ---
    ToolSpec(
        name="run_python_script",
        description=(
            "Execute a Python script strictly inside this session's isolated sandbox folder (jailed: no access outside this session folder). "
            "Pass either inline `code` OR `filename` (to run a `.py` file already saved in this session sandbox — NEVER use `runpy` or `exec`). "
            "Uses this session's isolated `.venv` automatically when packages have been installed via `install_sandbox_packages`. "
            "Any created files appear automatically in the Files tab. Requires human approval."
        ),
        kind="write",
        source="Computer",
        parameters={
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python 3 source code to run inside the session sandbox directory (optional if `filename` is provided)."},
                "filename": {"type": "string", "description": "Optional filename of a `.py` script already saved in this session sandbox folder to execute directly."},
                "description": {"type": "string", "description": "Short explanation of what the script computes or generates."},
            },
        },
    ),
    ToolSpec(
        name="install_sandbox_packages",
        description=(
            "Ask the user for approval to install Python libraries (e.g. ['numpy', 'pandas', 'scipy', 'tabulate']) "
            "strictly inside this session's isolated `.venv` folder (never modifies host packages or accesses outside folders). "
            "Call this whenever a Python script needs a third-party library not yet installed in the session sandbox, then re-run `run_python_script`."
        ),
        kind="write",
        source="Computer",
        parameters={
            "type": "object",
            "properties": {
                "packages": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of PyPI package names (with optional version pins, e.g. ['numpy', 'scipy']).",
                },
                "reason": {"type": "string", "description": "Brief explanation of why these packages are needed for the task."},
            },
            "required": ["packages"],
        },
    ),
    ToolSpec(
        name="run_shell_command",
        description="Run a non-destructive shell script or command (bash, sh, or PowerShell pwsh) inside this session's isolated sandbox folder to process temporary files, parse logs, or generate artifacts. Destructive commands are blocked; requires human approval (Allow Once or Allow for Session).",
        kind="write",
        source="Shell",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Shell or PowerShell command/script to run inside the session sandbox folder."},
                "shell": {"type": "string", "enum": ["bash", "sh", "pwsh"], "description": "Shell interpreter (default: bash; use pwsh for PowerShell)."},
                "description": {"type": "string", "description": "Short explanation of what the command does."},
            },
            "required": ["command"],
        },
    ),
]

TOOL_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


def tool_catalog() -> list[dict[str, Any]]:
    """Return metadata for every built-in tool for the Admin Agents customization UI."""
    return [
        {
            "name": spec.name,
            "source": spec.source,
            "kind": spec.kind,
            "description": spec.description,
        }
        for spec in TOOL_SPECS
    ]


def custom_tools_for_app(app: TeamApplication | None) -> dict[str, dict[str, Any]]:
    if not app or not isinstance(app.config, dict):
        return {}
    raw = app.config.get("tools")
    if not isinstance(raw, list):
        return {}
    return {
        t["name"]: t
        for t in raw
        if isinstance(t, dict) and t.get("name") and t["name"] not in TOOL_BY_NAME
    }


MEMORY_TOOLS = {
    "init_task_plan",
    "update_todo_step",
    "update_session_context",
    "read_session_memory",
}
FILE_TOOLS = {
    "write_session_file",
    "read_session_file",
    "list_session_files",
    "generate_html_dashboard",
    "update_html_dashboard",
    "generate_html_presentation",
    "generate_solution_visual",
    *MEMORY_TOOLS,
}
DASHBOARD_TOOLS = {"generate_html_dashboard", "update_html_dashboard", "generate_html_presentation", "generate_solution_visual"}
BROWSER_TOOLS = {
    "browser_open",
    "browser_click",
    "browser_type",
    "browser_screenshot",
    "browser_extract",
    "browser_scroll",
    "browser_query",
    "browser_close",
}
CONFIG_TOOLS = {"config_onboard_team", "config_onboard_app", "config_offboard_app", "config_update_app"}
ONBOARDING_SAFE_TOOLS = {"list_joinable_teams", "config_onboard_team", "config_request_join_team", "get_my_onboarding_status"}
DQL_TOOLS = {"query_dynatrace_dql", "search_dynatrace_logs"}

# Strict server-side allowlist for First-Time / Unassigned SSO Users (0 approved teams).
# Guarantees zero leakage of other teams' apps, ServiceNow tickets, Dynatrace logs, SQL tables, or member PII.
FIRST_COMER_ALLOWED_TOOLS: set[str] = {
    *ONBOARDING_SAFE_TOOLS,
    "list_skill_packages",
    "read_skill_file",
    *FILE_TOOLS,
    *BROWSER_TOOLS,  # Locked to local_only session HTML artifacts via browser_open(local_only=True)
    "run_python_script",  # AST-validated, stripped-env, conv_dir-jailed Python sandbox
    "install_sandbox_packages",  # Approval-gated per-session .venv package installer
}


def schemas_for_mode(
    mode: str,
    has_app: bool,
    app: TeamApplication | None = None,
    allowed_tools: set[str] | None = None,
    include_delegation: bool = False,
    is_first_comer: bool = False,
    allow_dashboard_studio: bool = True,
    allow_code_sandbox: bool = True,
) -> list[dict[str, Any]]:
    """Return OpenAI tool definitions allowed in the given copilot mode and agent tool allowlist."""
    allowed: list[dict[str, Any]] = []
    for spec in TOOL_SPECS:
        if is_first_comer:
            if spec.name not in FIRST_COMER_ALLOWED_TOOLS:
                continue
            if not allow_dashboard_studio and (spec.name in BROWSER_TOOLS or spec.name in DASHBOARD_TOOLS):
                continue
            if not allow_code_sandbox and spec.name in ("run_python_script", "install_sandbox_packages"):
                continue
        if spec.name in ("delegate_to_agent", "list_available_agents") and (not include_delegation or is_first_comer):
            continue
        if allowed_tools is not None and not is_first_comer and spec.name not in allowed_tools:
            continue
        if spec.kind == "write" and mode != "Agent":
            continue
        if spec.name in BROWSER_TOOLS and mode != "Agent":
            continue
        if spec.name in FILE_TOOLS and mode == "Ask":
            continue
        if (
            not has_app
            and not is_first_comer
            and spec.name not in (
                "list_available_agents",
                "delegate_to_agent",
                "search_cmdb",
                "get_team_directory",
                "get_incident",
                "get_change",
                "run_python_script",
                "install_sandbox_packages",
                "run_shell_command",
                "list_skill_packages",
                "read_skill_file",
            )
            and spec.name not in FILE_TOOLS
            and spec.name not in BROWSER_TOOLS
            and spec.name not in CONFIG_TOOLS
            and spec.name not in ONBOARDING_SAFE_TOOLS
            and spec.name not in DQL_TOOLS
        ):
            continue
        allowed.append(spec.openai_schema())
    if is_first_comer:
        return allowed
    # Dynamically attach custom tools configured for this application
    for name, item in custom_tools_for_app(app).items():
        if allowed_tools is not None and name not in allowed_tools and "delegate_to_agent" not in allowed_tools:
            continue
        kind = item.get("kind", "read")
        if kind == "write" and mode != "Agent":
            continue
        allowed.append({
            "type": "function",
            "function": {
                "name": name,
                "description": f"[{item.get('source', 'Custom')}] {item.get('description', name)}",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Optional query, filter, or target parameter."},
                    },
                },
            },
        })
    return allowed


def describe_action(tool_name: str, args: dict[str, Any], ctx: ToolContext) -> str:
    app_label = ctx.app.name if ctx.app else "Application"
    if tool_name == "add_work_note":
        return f"Add work note to {args.get('number', 'incident')}"
    if tool_name == "update_incident":
        changes = [f"{k} → {v}" for k, v in args.items() if k != "number" and v]
        return f"Update {args.get('number', 'incident')} ({', '.join(changes) or 'fields'})"
    if tool_name == "create_incident":
        return f"Create {args.get('priority', '3 - Moderate')} incident for {app_label}: {args.get('short_description', '')}"
    if tool_name == "create_change_request":
        ctype = args.get("type", "Normal")
        return f"Create {ctype} Change Request for {app_label}: {args.get('short_description', '')}"
    if tool_name == "run_python_script":
        fname = str(args.get("filename") or "").strip()
        desc = str(args.get("description") or "").strip()
        if fname:
            return f"Run sandboxed Python file `{fname}`{f': {desc}' if desc else ''}"
        return f"Run sandboxed Python script: {desc or 'generate files / analysis'}"
    if tool_name == "install_sandbox_packages":
        pkgs = ", ".join(str(p).strip() for p in (args.get("packages") or []) if str(p).strip()) or "packages"
        reason = str(args.get("reason") or "").strip()
        return f"Install Python packages into isolated session .venv ({pkgs}){f' — {reason}' if reason else ''}"
    if tool_name == "run_shell_command":
        shell = args.get("shell") or "bash"
        return f"Run sandboxed {shell} command: {args.get('description') or str(args.get('command', ''))[:70]}"
    if tool_name == "config_offboard_app":
        team_part = f" from {args.get('team_name')}" if args.get("team_name") else ""
        return f"Offboard application {args.get('ci_query', '')}{team_part}"
    return f"Execute {tool_name}"


def _clean_opt_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    if text.lower() in ("", "null", "none", "undefined", "n/a"):
        return default
    return text


async def execute_tool(
    session: Session,
    ctx: ToolContext,
    tool_name: str,
    args: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Run a tool and return ``(llm_result, optional_ui_artifact)``."""
    # Hard server-side First-Comer guardrail: block any operational/team/app tool for unassigned SSO users
    if ctx.is_first_comer:
        if tool_name not in FIRST_COMER_ALLOWED_TOOLS:
            return {
                "error": (
                    f"Tool '{tool_name}' is restricted until you belong to an approved support team. "
                    "I can help you create or join a team, explain how Optimus works, analyze uploaded CSV/XLSX/PDF files, "
                    "or build a verified interactive HTML dashboard in your private session sandbox."
                )
            }, None
        if (tool_name in BROWSER_TOOLS or tool_name in DASHBOARD_TOOLS) and not is_feature_enabled(session, "first_comer_dashboard_studio"):
            return {"error": "First-Comer Interactive HTML Dashboard Studio is currently disabled by an Admin."}, None
        if tool_name in ("run_python_script", "install_sandbox_packages") and not is_feature_enabled(session, "first_comer_code_sandbox"):
            return {"error": "First-Comer Isolated Python Data Sandbox is currently disabled by an Admin."}, None

    itsm = get_itsm()
    obs = get_observability()

    try:
        # --- ServiceNow Read ---
        if tool_name == "list_incidents":
            if not ctx.assignment_group:
                return {"error": "No ServiceNow assignment group configured for this application."}, None
            state_arg = _clean_opt_str(args.get("state"), "active")
            priority_arg = _clean_opt_str(args.get("priority"), "")
            if priority_arg.lower() == "all":
                priority_arg = ""
            query_arg = _clean_opt_str(args.get("query"), "")
            # Ignore redundant app-name/acronym queries since list_incidents is already app-scoped
            if query_arg and ctx.app:
                acronym = "".join(w[0] for w in ctx.app.name.split() if w).lower()
                app_tokens = {
                    ctx.app.name.lower(),
                    ctx.app.number.lower(),
                    acronym,
                    ctx.assignment_group.lower(),
                }
                if query_arg.lower() in app_tokens:
                    query_arg = ""
            rows = await itsm.list_incidents(
                ctx.assignment_group,
                service=ctx.env_config.get("service", ""),
                offering=ctx.env_config.get("offering", ""),
                state=state_arg,
                priority=priority_arg,
                query=query_arg,
            )
            summary_rows = [
                {
                    "number": r["number"],
                    "short_description": r["short_description"],
                    "priority": r["priority"],
                    "state": r["state"],
                    "assigned_to": r["assigned_to"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
            artifact = {"kind": "incidents", "title": f"ServiceNow incidents ({len(rows)})", "data": summary_rows}
            return {"count": len(rows), "assignment_group": ctx.assignment_group, "incidents": summary_rows}, artifact

        if tool_name == "get_incident":
            number = str(args.get("number", "")).strip()
            row = await itsm.get_incident(number)
            if not row:
                return {"error": f"Incident {number} not found in ServiceNow."}, None
            artifact = {"kind": "record", "title": f"{row['number']} · {row['short_description']}", "data": row}
            return row, artifact

        if tool_name == "list_changes":
            if not ctx.assignment_group:
                return {"error": "No ServiceNow assignment group configured for this application."}, None
            rows = await itsm.list_changes(ctx.assignment_group, state=_clean_opt_str(args.get("state"), ""))
            summary_rows = [
                {
                    "number": r["number"],
                    "short_description": r["short_description"],
                    "type": r["type"],
                    "state": r["state"],
                    "risk": r["risk"],
                    "planned_start": r["planned_start"],
                }
                for r in rows
            ]
            artifact = {"kind": "changes", "title": f"Change requests ({len(rows)})", "data": summary_rows}
            return {"count": len(rows), "changes": summary_rows}, artifact

        if tool_name == "get_change":
            number = str(args.get("number", "")).strip()
            row = await itsm.get_change(number)
            if not row:
                return {"error": f"Change Request {number} not found."}, None
            artifact = {"kind": "record", "title": f"{row['number']} · {row['short_description']}", "data": row}
            return row, artifact

        if tool_name == "list_requests":
            if not ctx.assignment_group:
                return {"error": "No ServiceNow assignment group configured."}, None
            rows = await itsm.list_requests(ctx.assignment_group)
            return {"count": len(rows), "requests": rows}, None

        if tool_name == "search_cmdb":
            rows = await itsm.search_cmdb(_clean_opt_str(args.get("query"), ""))
            return {"count": len(rows), "applications": rows}, None

        # --- Dynatrace Read ---
        if tool_name == "list_dynatrace_problems":
            if not ctx.dynatrace_entity:
                return {"error": "No Dynatrace entity is configured for this application."}, None
            status = _clean_opt_str(args.get("status"), "OPEN") if "status" in args else "OPEN"
            hours = int(args.get("hours") or 72)
            rows = await obs.list_problems(ctx.dynatrace_entity, status=status, hours=hours)
            artifact = {"kind": "problems", "title": f"Dynatrace problems ({len(rows)})", "data": rows}
            return {"entity": ctx.dynatrace_entity, "count": len(rows), "problems": rows}, artifact

        if tool_name == "get_dynatrace_metrics":
            if not ctx.dynatrace_entity:
                return {"error": "No Dynatrace entity is configured for this application."}, None
            metric = str(args.get("metric") or "response_time")
            hours = int(args.get("hours") or 6)
            series = await obs.get_metrics(ctx.dynatrace_entity, metric, hours=hours)
            pts = series.get("points") or []
            vals = [p["v"] for p in pts]
            stats = {
                "entity": series["entity"],
                "metric": series["metric"],
                "label": series["label"],
                "unit": series["unit"],
                "baseline": series["baseline"],
                "latest": vals[-1] if vals else None,
                "peak": max(vals) if vals else None,
                "min": min(vals) if vals else None,
                "avg": round(sum(vals) / len(vals), 2) if vals else None,
                "sample_count": len(vals),
            }
            artifact = {"kind": "metrics", "title": f"Dynatrace · {series['label']} ({series['unit']})", "data": series}
            return stats, artifact

        if tool_name == "get_dynatrace_entity":
            if not ctx.dynatrace_entity:
                return {"error": "No Dynatrace entity is configured for this application."}, None
            entity = await obs.get_entity(ctx.dynatrace_entity)
            if not entity:
                return {"error": f"Entity {ctx.dynatrace_entity} not found in Dynatrace."}, None
            return entity, None

        # --- App Runbook & Custom App Skills ---
        if tool_name == "get_app_runbook":
            if not ctx.app:
                return {"error": "No application is selected."}, None
            custom_skills = (ctx.app.config or {}).get("skills") or []
            sections = [ctx.app.runbook.strip()] if ctx.app.runbook.strip() else []
            for sk in custom_skills:
                if isinstance(sk, dict) and sk.get("name"):
                    sections.append(
                        f"## Skill: {sk['name']}\n_{sk.get('description', '')}_\n\n{sk.get('content', '')}"
                    )
            combined = "\n\n---\n\n".join(sections) or "No runbook or app skills configured yet."
            artifact = {"kind": "runbook", "title": f"{ctx.app.name} App Skills", "data": {"markdown": combined}}
            return {"application": ctx.app.name, "runbook": combined, "custom_skills_count": len(custom_skills)}, artifact

        if tool_name == "get_team_directory":
            if not ctx.team:
                teams = session.exec(select(Team)).all()
                return {"teams": [{"id": t.id, "name": t.name, "description": t.description} for t in teams]}, None
            rows = session.exec(
                select(TeamMember, User)
                .join(User, User.id == TeamMember.user_id)
                .where(TeamMember.team_id == ctx.team.id)
            ).all()
            leads = [{"name": u.name, "email": u.email, "title": u.title} for m, u in rows if m.role == "lead"]
            members = [{"name": u.name, "email": u.email, "title": u.title} for m, u in rows if m.role != "lead"]
            apps = session.exec(select(TeamApplication).where(TeamApplication.team_id == ctx.team.id)).all()
            result = {
                "team": ctx.team.name,
                "description": ctx.team.description,
                "leads": leads,
                "members": members,
                "supported_applications": [{"name": a.name, "number": a.number, "kind": a.kind} for a in apps],
            }
            return result, None

        # --- ServiceNow Write (called only after human approval) ---
        if tool_name == "add_work_note":
            updated = await itsm.add_work_note(str(args["number"]), str(args["note"]), actor=ctx.user.name)
            artifact = {"kind": "record", "title": f"Updated {updated['number']}", "data": updated}
            return {"status": "work_note_added", "incident": updated}, artifact

        if tool_name == "update_incident":
            number = str(args["number"])
            fields = {k: v for k, v in args.items() if k != "number"}
            updated = await itsm.update_incident(number, fields, actor=ctx.user.name)
            artifact = {"kind": "record", "title": f"Updated {updated['number']}", "data": updated}
            return {"status": "incident_updated", "incident": updated}, artifact

        if tool_name == "create_incident":
            fields = {
                **args,
                "assignment_group": ctx.assignment_group or "Application Support",
                "service": ctx.env_config.get("service", ""),
                "offering": ctx.env_config.get("offering", ""),
                "cmdb_ci": ctx.app.name if ctx.app else "",
            }
            created = await itsm.create_incident(fields, actor=ctx.user.name)
            artifact = {"kind": "record", "title": f"Created {created['number']}", "data": created}
            return {"status": "incident_created", "incident": created}, artifact

        if tool_name == "create_change_request":
            fields = {
                **args,
                "assignment_group": ctx.assignment_group or "Application Support",
                "cmdb_ci": ctx.app.name if ctx.app else "",
            }
            created = await itsm.create_change(fields, actor=ctx.user.name)
            artifact = {"kind": "record", "title": f"Created {created['number']}", "data": created}
            return {"status": "change_created", "change": created}, artifact

        # --- Session File Tools ---
        if tool_name == "write_session_file":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace for saving files."}, None
            out_fname = str(args["filename"])
            raw_content = str(args["content"])
            if out_fname.lower().endswith((".csv", ".tsv", ".md", ".html", ".htm", ".py", ".sql", ".yaml", ".yml")):
                raw_content = _normalize_escaped_newlines(raw_content)
            saved = save_text_file(
                session,
                ctx.conversation_id,
                out_fname,
                raw_content,
                description=str(args.get("description") or "Generated by Prime"),
                source="agent",
            )
            if str(saved.get("filename") or "").lower().endswith((".html", ".htm")):
                artifact = {
                    "kind": "html_preview",
                    "title": saved["filename"],
                    "data": {
                        "file": saved,
                        "filename": saved["filename"],
                        "verified": False,
                        "revision": iso_utc(utcnow()),
                    },
                }
            else:
                artifact = {"kind": "file", "title": saved["filename"], "data": saved}
            return {"status": "file_written", "file": saved}, artifact

        if tool_name == "read_session_file":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            text = read_text_file(ctx.conversation_id, str(args["filename"]))
            return {"filename": args["filename"], "content": text}, None

        if tool_name == "list_session_files":
            if ctx.conversation_id is None:
                return {"files": []}, None
            files = list_session_files(session, ctx.conversation_id)
            return {"count": len(files), "files": files}, None

        if tool_name == "generate_html_dashboard":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace for generating dashboards."}, None
            src_name = str(args.get("source_file") or "").strip()
            out_name = str(args.get("filename") or "dashboard.html").strip() or "dashboard.html"
            if not out_name.lower().endswith((".html", ".htm")):
                out_name = f"{out_name}.html"
            from .file_store import sanitize_filename

            out_name = sanitize_filename(out_name)
            workdir = conv_dir(ctx.conversation_id)
            src_path = (workdir / sanitize_filename(src_name)).resolve() if src_name else (workdir / "__missing__")
            if not src_path.exists() or not src_path.is_file():
                # Fallback: pick matching CSV/XLSX/JSON/PDF file in session dir (prefer uploaded PDF/XLSX/CSV)
                candidates = [
                    p for p in sorted(workdir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
                    if p.is_file() and p.suffix.lower() in (".csv", ".xlsx", ".xlsm", ".json", ".pdf")
                ]
                if candidates:
                    # Try stem match first (e.g. model passed Report.csv when Report.pdf was uploaded!)
                    req_stem = Path(src_name).stem.lower() if src_name else ""
                    matched = next((p for p in candidates if p.stem.lower() == req_stem), None) if req_stem else None
                    src_path = matched or candidates[0]
                else:
                    return {"error": f"Source file '{src_name}' not found in this session. Upload or attach a CSV, XLSX, JSON, or PDF file first."}, None
            insights_arg = args.get("insights")
            insights_list = [str(x) for x in insights_arg] if isinstance(insights_arg, list) else []
            charts_arg = args.get("charts")
            charts_list = [str(x) for x in charts_arg] if isinstance(charts_arg, list) and charts_arg else None
            html_text, meta = build_animated_html_dashboard(
                src_path,
                title=str(args.get("title") or ""),
                subtitle=str(args.get("subtitle") or ""),
                insights=insights_list,
                charts=charts_list,
                table_filters=bool(args.get("table_filters", False)),
                theme=str(args.get("theme") or "light"),
                style=str(args.get("style") or ""),
                accent_color=str(args.get("accent_color") or "#0000c9"),
                workdir=workdir,
                html_filename=out_name,
            )
            saved = save_text_file(
                session,
                ctx.conversation_id,
                out_name,
                html_text,
                description=f"Interactive animated HTML dashboard ({meta['title']})",
                source="agent",
            )
            artifact = {
                "kind": "html_preview",
                "title": saved["filename"],
                "data": {
                    "file": saved,
                    "filename": saved["filename"],
                    "verified": False,
                    "revision": iso_utc(utcnow()),
                    "charts": meta.get("charts", []),
                    "table_filters": meta.get("table_filters", False),
                    "theme": meta.get("theme", "light"),
                },
            }
            return {
                "status": "dashboard_generated",
                "filename": saved["filename"],
                "file": saved,
                "metadata": meta,
                "next_step": f"Call browser_open(url='{saved['filename']}') to visually verify the dashboard and confirm 0 console errors.",
            }, artifact

        if tool_name == "update_html_dashboard":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace for updating dashboards."}, None
            from .file_store import sanitize_filename

            workdir = conv_dir(ctx.conversation_id)
            req_name = str(args.get("filename") or "").strip()
            if req_name:
                target_name = sanitize_filename(req_name)
                if not target_name.lower().endswith((".html", ".htm")):
                    target_name = f"{target_name}.html"
            else:
                html_files = sorted(
                    [p for p in workdir.iterdir() if p.is_file() and p.suffix.lower() in (".html", ".htm")],
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                target_name = html_files[0].name if html_files else "dashboard.html"

            try:
                html_text, meta = update_existing_dashboard(workdir, target_name, args)
            except (FileNotFoundError, ValueError) as exc:
                return {"error": str(exc)}, None

            saved = save_text_file(
                session,
                ctx.conversation_id,
                target_name,
                html_text,
                description=f"Updated interactive HTML dashboard ({meta.get('title', target_name)})",
                source="agent",
            )
            artifact = {
                "kind": "html_preview",
                "title": saved["filename"],
                "data": {
                    "file": saved,
                    "filename": saved["filename"],
                    "verified": False,
                    "revision": iso_utc(utcnow()),
                    "charts": meta.get("charts", []),
                    "table_filters": meta.get("table_filters", False),
                    "theme": meta.get("theme", "light"),
                },
            }
            return {
                "status": "dashboard_updated",
                "filename": saved["filename"],
                "file": saved,
                "metadata": meta,
                "next_step": f"Call browser_open(url='{saved['filename']}') to visually verify the updated dashboard and confirm 0 console errors.",
            }, artifact

        if tool_name == "generate_html_presentation":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace for generating presentations."}, None
            from .file_store import sanitize_filename
            from .presentation_builder import build_animated_html_presentation

            out_name = str(args.get("filename") or "presentation.html").strip() or "presentation.html"
            if not out_name.lower().endswith((".html", ".htm")):
                out_name = f"{out_name}.html"
            out_name = sanitize_filename(out_name)

            workdir = conv_dir(ctx.conversation_id)
            src_name = str(args.get("source_file") or "").strip()
            src_path: Path | None = None
            if src_name:
                cand = (workdir / sanitize_filename(src_name)).resolve()
                if cand.exists() and cand.is_file():
                    src_path = cand
            slides_arg = args.get("slides")
            slides_list = slides_arg if isinstance(slides_arg, list) and slides_arg else None
            if src_path is None and slides_list is None:
                candidates = [
                    p for p in sorted(workdir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)
                    if p.is_file() and p.suffix.lower() in (".pdf", ".csv", ".xlsx", ".xlsm", ".json")
                ]
                if candidates:
                    src_path = candidates[0]

            html_text, meta = build_animated_html_presentation(
                title=str(args.get("title") or ""),
                subtitle=str(args.get("subtitle") or ""),
                slides=slides_list,
                source_path=src_path,
                theme=str(args.get("theme") or "light"),
                accent_color=str(args.get("accent_color") or "#0000c9"),
            )
            saved = save_text_file(
                session,
                ctx.conversation_id,
                out_name,
                html_text,
                description=f"Animated interactive HTML presentation ({meta['title']} · {meta['slide_count']} slides)",
                source="agent",
            )
            artifact = {
                "kind": "html_preview",
                "title": saved["filename"],
                "data": {
                    "file": saved,
                    "filename": saved["filename"],
                    "verified": False,
                    "revision": iso_utc(utcnow()),
                    "slide_count": meta.get("slide_count", 0),
                    "theme": meta.get("theme", "light"),
                },
            }
            return {
                "status": "presentation_generated",
                "filename": saved["filename"],
                "file": saved,
                "metadata": meta,
                "next_step": (
                    f"Call browser_open(url='{saved['filename']}') to run the automated multi-slide Visual QA Audit "
                    "and confirm verified_ok=True (0 console errors and 0 layout/connector/overlap/contrast defects)."
                ),
            }, artifact

        if tool_name == "list_available_agents":
            from ..auth import is_admin_user as _is_admin_u
            from ..models import TeamMember as _TM
            from .agents import list_agents_for_context

            u_team_ids = {
                m.team_id
                for m in session.exec(
                    select(_TM).where(_TM.user_id == ctx.user.id, _TM.approval_status == "approved")
                ).all()
            }
            rows = list_agents_for_context(
                session,
                team_id=ctx.team.id if ctx.team else None,
                app_id=ctx.app.id if ctx.app else None,
                include_disabled=False,
                current_user_id=ctx.user.id,
                user_team_ids=u_team_ids,
                is_admin=_is_admin_u(ctx.user),
            )
            allowed_app_slugs: set[str] | None = None
            if ctx.app and isinstance((ctx.app.config or {}).get("enabled_agents"), list):
                raw_enabled = [str(x).strip() for x in (ctx.app.config or {}).get("enabled_agents") if str(x).strip()]
                if raw_enabled:
                    allowed_app_slugs = set(raw_enabled) | {"prime", "visualizer"}
            agents_out = []
            for r in rows:
                if r.slug == "prime":
                    continue
                if allowed_app_slugs is not None and r.slug not in allowed_app_slugs and not (
                    r.kind == "custom" and (r.scope_app_id == (ctx.app.id if ctx.app else None) or r.scope_team_id == (ctx.team.id if ctx.team else None))
                ):
                    continue
                agents_out.append({
                    "slug": r.slug,
                    "name": r.name,
                    "kind": r.kind,
                    "role": r.role,
                    "description": r.description,
                    "tools": list(r.tools or []),
                    "skills": list(r.skills or []),
                    "scope": "app" if r.scope_app_id else ("team" if r.scope_team_id else "global"),
                })
            return {
                "orchestrator": "prime",
                "total": len(agents_out),
                "inbuilt_count": sum(1 for a in agents_out if a["kind"] == "inbuilt"),
                "custom_count": sum(1 for a in agents_out if a["kind"] == "custom"),
                "agents": agents_out,
            }, None

        if tool_name == "generate_solution_visual":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace for generating visualizations."}, None
            from .file_store import sanitize_filename
            from .visual_builder import build_solution_visualization

            out_name = str(args.get("filename") or "solution-visual.html").strip() or "solution-visual.html"
            if not out_name.lower().endswith((".html", ".htm")):
                out_name = f"{out_name}.html"
            out_name = sanitize_filename(out_name)

            metrics_arg = args.get("metrics") if isinstance(args.get("metrics"), list) else args.get("kpis")
            html_text, meta = build_solution_visualization(
                title=str(args.get("title") or "Solution Visualization"),
                subtitle=str(args.get("subtitle") or args.get("summary") or ""),
                visual_type=str(args.get("visual_type") or "auto"),
                mermaid_code=str(args.get("mermaid_code") or ""),
                metrics=metrics_arg if isinstance(metrics_arg, list) else [],
                steps=args.get("steps") if isinstance(args.get("steps"), list) else [],
                highlights=args.get("highlights") if isinstance(args.get("highlights"), list) else [],
                takeaway=str(args.get("takeaway") or ""),
                theme=str(args.get("theme") or "light"),
            )
            saved = save_text_file(
                session,
                ctx.conversation_id,
                out_name,
                html_text,
                description=f"Solution visualization ({meta['title']} · {meta['visual_type']})",
                source="agent",
            )
            artifact = {
                "kind": "html_preview",
                "title": saved["filename"],
                "data": {
                    "file": saved,
                    "filename": saved["filename"],
                    "category": "visualization",
                    "visual_type": meta.get("visual_type", "auto"),
                    "verified": False,
                    "revision": iso_utc(utcnow()),
                    "theme": meta.get("theme", "light"),
                },
            }
            return {
                "status": "visualization_generated",
                "filename": saved["filename"],
                "visual_type": meta.get("visual_type", "auto"),
                "file": saved,
                "metadata": meta,
                "next_step": f"Call browser_open(url='{saved['filename']}') to visually verify the visualization and confirm 0 console errors.",
            }, artifact

        # --- Antigravity-style Browser Use Tools ---
        if tool_name == "browser_open":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            return await get_browser_engine().open_url(
                session,
                ctx.conversation_id,
                str(args["url"]),
                local_only=ctx.is_first_comer,
            )

        if tool_name == "browser_click":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            return await get_browser_engine().click(session, ctx.conversation_id, str(args["target"]))

        if tool_name == "browser_type":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            return await get_browser_engine().type_text(
                session,
                ctx.conversation_id,
                str(args["target"]),
                str(args["text"]),
                submit=bool(args.get("submit", False)),
            )

        if tool_name == "browser_screenshot":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            return await get_browser_engine().screenshot(
                session,
                ctx.conversation_id,
                full_page=bool(args.get("full_page", False)),
                label=str(args.get("label") or "Screenshot"),
            )

        if tool_name == "browser_extract":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            data = await get_browser_engine().extract(ctx.conversation_id, str(args.get("selector") or ""))
            return data, None

        if tool_name == "browser_scroll":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            return await get_browser_engine().scroll(
                session,
                ctx.conversation_id,
                direction=str(args.get("direction") or "down"),
                pixels=int(args.get("pixels") or 900),
            )

        if tool_name == "browser_query":
            if ctx.conversation_id is None:
                return {"error": "No active conversation for browser session."}, None
            data = await get_browser_engine().query_dom(
                ctx.conversation_id,
                query=str(args.get("query") or ""),
                include_prices=bool(args.get("include_prices", True)),
                include_links=bool(args.get("include_links", True)),
                limit=int(args.get("limit") or 30),
            )
            return data, None

        if tool_name == "browser_close":
            if ctx.conversation_id is None:
                return {"closed": False}, None
            return await get_browser_engine().close(ctx.conversation_id), None

        # --- Session Working Memory & Goal-Driven TODO.md Tools ---
        if tool_name == "init_task_plan":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            steps_arg = args.get("steps")
            steps_list = [str(x) for x in steps_arg] if isinstance(steps_arg, list) else []
            res = init_task_plan(
                session,
                ctx.conversation_id,
                goal=str(args.get("goal") or ""),
                steps=steps_list,
                success_criteria=str(args.get("success_criteria") or ""),
                notes=str(args.get("notes") or ""),
            )
            return res, None

        if tool_name == "update_todo_step":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            res = update_todo_step(
                session,
                ctx.conversation_id,
                step_number=int(args.get("step_number") or 1),
                status=str(args.get("status") or "done"),
                evidence=str(args.get("evidence") or ""),
            )
            return res, None

        if tool_name == "update_session_context":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            res = append_session_context(
                session,
                ctx.conversation_id,
                heading=str(args.get("heading") or "Finding"),
                content=str(args.get("content") or ""),
            )
            return res, None

        if tool_name == "read_session_memory":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            return read_session_memory(ctx.conversation_id), None

        # --- Dynatrace Grail DQL & Log Search (Analyzer Agent) ---
        if tool_name == "query_dynatrace_dql":
            dql_str = str(args.get("dql") or "").strip()
            return execute_dql(session, dql_str, default_entity=ctx.dynatrace_entity)

        if tool_name == "search_dynatrace_logs":
            level = _clean_opt_str(args.get("loglevel"), "").upper()
            q = _clean_opt_str(args.get("query"), "")
            # Local models sometimes pass the active app name or acronym (e.g. "PSP") as query
            if q and ctx.app:
                acronym = "".join(w[0] for w in ctx.app.name.split() if w).lower()
                app_tokens = {
                    ctx.app.name.lower(),
                    ctx.app.number.lower(),
                    acronym,
                    ctx.dynatrace_entity.lower(),
                }
                if q.lower() in app_tokens:
                    q = ""
            lim = int(args.get("limit") or 20)
            filters: list[str] = []
            if ctx.dynatrace_entity:
                filters.append(f'dt.entity.service == "{ctx.dynatrace_entity}"')
            if level in ("ERROR", "WARN", "INFO"):
                filters.append(f'loglevel == "{level}"')
            if q:
                safe_q = q.replace('"', "")
                filters.append(f'contains(content, "{safe_q}")')
            dql_parts = ["fetch logs"]
            if filters:
                dql_parts.append(f"filter {' and '.join(filters)}")
            dql_parts.append("sort timestamp desc")
            dql_parts.append(f"limit {max(1, min(100, lim))}")
            return execute_dql(session, " | ".join(dql_parts), default_entity=ctx.dynatrace_entity)

        # --- Multi-file Skill Package Tools ---
        if tool_name == "list_skill_packages":
            pkgs = list_enabled_skill_packages(session)
            if ctx.is_first_comer:
                pkgs = [p for p in pkgs if p.get("scope") == "global"]
            return {"count": len(pkgs), "skills": pkgs}, None

        if tool_name == "read_skill_file":
            slug = str(args.get("skill_slug") or "").strip()
            if ctx.is_first_comer:
                pkg_row = session.exec(select(SkillPackage).where(SkillPackage.slug == slug)).first()
                if pkg_row and pkg_row.scope != "global":
                    return {"error": "Only Global skill packages are accessible before you join an approved team."}, None
            rel_path = _clean_opt_str(args.get("path"), "SKILL.md") or "SKILL.md"
            res = read_skill_package_file(session, slug, rel_path)
            if "error" in res:
                return res, None
            artifact = {"kind": "runbook", "title": f"Skill · {slug}/{rel_path}", "data": {"markdown": res["content"]}}
            return res, artifact

        # --- Data Analyst SQL Tools ---
        if tool_name == "inspect_database_schema":
            return inspect_schema(session, table_filter=_clean_opt_str(args.get("table_filter"), ""))

        if tool_name == "run_readonly_sql_query":
            sql_str = str(args.get("sql") or "").strip()
            lim = int(args.get("limit") or 100)
            return execute_readonly_sql(session, sql_str, limit=lim)

        if tool_name == "validate_sql_dialect":
            sql_str = str(args.get("sql") or "").strip()
            dialect = _clean_opt_str(args.get("dialect"), "PostgreSQL")
            return validate_sql_dialect(sql_str, dialect=dialect)

        if tool_name == "list_app_connectors":
            if not ctx.app:
                return {"error": "No active application selected."}, None
            conns = [c for c in (ctx.env_config.get("connections") or []) if isinstance(c, dict)]
            safe_list = [
                {
                    "name": c.get("name"),
                    "category": c.get("category") or "integration",
                    "type": c.get("type"),
                    "db_type": c.get("db_type"),
                    "dialect": c.get("dialect"),
                    "host": c.get("host"),
                    "database": c.get("database"),
                    "protocol": c.get("protocol"),
                    "mount_path": c.get("mount_path"),
                    "endpoint": c.get("endpoint"),
                    "connector_slug": c.get("connector_slug"),
                    "vault_configured": bool(c.get("vault_secret_slug") or c.get("vault_secret_id") or c.get("vault_bindings")),
                }
                for c in conns
            ]
            return {"application": ctx.app.name, "environment": ctx.environment, "count": len(safe_list), "connectors": safe_list}, None

        if tool_name == "query_app_database":
            if not ctx.app:
                return {"error": "No active application selected."}, None
            cname = str(args.get("connection_name") or "").strip().lower()
            sql_str = str(args.get("sql") or "").strip()
            lim = int(args.get("limit") or 100)
            conns = [c for c in (ctx.env_config.get("connections") or []) if isinstance(c, dict) and c.get("category") == "database"]
            target = next((c for c in conns if str(c.get("name") or "").lower() == cname), None) or (conns[0] if len(conns) == 1 else None)
            if not target:
                return {"error": f"Database connector '{args.get('connection_name')}' not found on {ctx.app.name} ({ctx.environment})."}, None
            res = query_db_connector_readonly(session, target, sql_str, limit=lim)
            if not res.get("ok"):
                return {"error": res.get("error", "Database query failed"), "dialect": res.get("dialect")}, None
            artifact = {
                "kind": "sql_result",
                "title": f"{target.get('name')} ({res.get('dialect')}) · {res.get('row_count', 0)} rows",
                "data": {
                    "mode": "executed",
                    "dialect": res.get("dialect", "PostgreSQL"),
                    "sql": res.get("sql", sql_str),
                    "columns": res.get("columns", []),
                    "rows": res.get("rows", []),
                    "row_count": res.get("row_count", 0),
                    "truncated": res.get("truncated", False),
                    "execution_ms": res.get("execution_ms", 0),
                    "notes": [f"Executed read-only against {target.get('name')} via encrypted Vault credential."],
                },
            }
            return res, artifact

        if tool_name == "run_app_python_connector":
            if not ctx.app:
                return {"error": "No active application selected."}, None
            cname = str(args.get("connection_name") or "").strip().lower()
            conns = [c for c in (ctx.env_config.get("connections") or []) if isinstance(c, dict) and c.get("category") == "python_connector"]
            target = next((c for c in conns if str(c.get("name") or "").lower() == cname or str(c.get("connector_slug") or "").lower() == cname), None)
            if not target:
                return {"error": f"Attached Python connector '{args.get('connection_name')}' not found on {ctx.app.name} ({ctx.environment})."}, None
            conn_row = (
                session.get(CustomConnector, int(target["connector_id"]))
                if target.get("connector_id")
                else session.exec(select(CustomConnector).where(CustomConnector.slug == str(target.get("connector_slug") or ""))).first()
            )
            if not conn_row:
                return {"error": "Underlying reusable Python connector definition was not found."}, None
            res = await run_python_connector(
                session,
                conn_row,
                target.get("instance_config") or {},
                target.get("vault_bindings") or {},
                action="execute",
                params=args.get("params") if isinstance(args.get("params"), dict) else {},
            )
            artifact = {"kind": "record", "title": f"Python Connector · {target.get('name')}", "data": res}
            return res, artifact

        # --- Safe Day-0 Onboarding Tools (zero private member/app leakage) ---
        if tool_name == "list_joinable_teams":
            q = _clean_opt_str(args.get("query"), "").lower()
            approved_teams = session.exec(
                select(Team).where(Team.approval_status == "approved").order_by(col(Team.name))
            ).all()
            my_memberships = {
                m.team_id: (m.role, m.approval_status or "approved")
                for m in session.exec(select(TeamMember).where(TeamMember.user_id == ctx.user.id)).all()
                if (m.approval_status or "approved") != "rejected"
            }
            rows = []
            for t in approved_teams:
                if q and q not in f"{t.name} {t.description}".lower():
                    continue
                mem_info = my_memberships.get(t.id or 0)
                rows.append({
                    "id": t.id,
                    "name": t.name,
                    "description": t.description,
                    "your_status": (
                        f"{mem_info[0]} ({mem_info[1]})" if mem_info else "available_to_join"
                    ),
                })
            return {"count": len(rows), "teams": rows}, None

        if tool_name == "config_request_join_team":
            tname = str(args.get("team_name") or "").strip()
            if not tname:
                return {"error": "Provide the name of the approved team you would like to join."}, None
            if not can_approve_requests(ctx.user) and not is_feature_enabled(session, "self_service_team_creation"):
                return {"error": "Self-service team join requests are currently disabled by an Admin."}, None
            approved_teams = session.exec(
                select(Team).where(Team.approval_status == "approved")
            ).all()
            target = next((t for t in approved_teams if t.name.lower() == tname.lower()), None) or next(
                (t for t in approved_teams if tname.lower() in t.name.lower()), None
            )
            if not target:
                return {"error": f"No approved team matching '{tname}' was found. Call `list_joinable_teams` to see available teams."}, None
            existing_mem = session.exec(
                select(TeamMember).where(TeamMember.team_id == target.id, TeamMember.user_id == ctx.user.id)
            ).first()
            if existing_mem and (existing_mem.approval_status or "approved") != "rejected":
                return {
                    "status": "already_member_or_pending",
                    "team_name": target.name,
                    "role": existing_mem.role,
                    "approval_status": existing_mem.approval_status or "approved",
                }, None
            auto_approved = can_approve_requests(ctx.user)
            status_val = "approved" if auto_approved else "pending"
            if existing_mem:
                existing_mem.role = "member"
                existing_mem.approval_status = status_val
                session.add(existing_mem)
            else:
                session.add(
                    TeamMember(team_id=target.id, user_id=ctx.user.id, role="member", approval_status=status_val)
                )
            if not auto_approved:
                session.add(
                    ApprovalRequest(
                        request_type="team_join",
                        requester_user_id=ctx.user.id,
                        team_id=target.id,
                        target_label=target.name,
                        status="pending",
                        note=f"Join request submitted via Prime Copilot for {target.name}",
                    )
                )
            session.commit()
            res = {
                "status": "joined" if auto_approved else "join_pending_approval",
                "team_id": target.id,
                "team_name": target.name,
                "role": "member",
                "approval_status": status_val,
            }
            return res, {"kind": "record", "title": f"Team Join · {target.name} ({status_val})", "data": res}

        if tool_name == "get_my_onboarding_status":
            reqs = session.exec(
                select(ApprovalRequest)
                .where(ApprovalRequest.requester_user_id == ctx.user.id)
                .order_by(col(ApprovalRequest.created_at).desc())
            ).all()
            items = [
                {
                    "id": r.id,
                    "request_type": r.request_type,
                    "target_label": r.target_label,
                    "status": r.status,
                    "decision_note": r.decision_note,
                    "created_at": iso_utc(r.created_at),
                }
                for r in reqs[:15]
            ]
            return {"count": len(items), "requests": items}, None

        # --- Configuration Agent Tools (Team/App Onboarding & Config) ---
        if tool_name == "config_onboard_team":
            tname = str(args.get("name") or "").strip()
            if not tname:
                return {"error": "Team name is required."}, None
            if not can_approve_requests(ctx.user) and not is_feature_enabled(session, "self_service_team_creation"):
                return {"error": "Self-service team creation is currently disabled by an Admin."}, None
            exists = session.exec(select(Team).where(func.lower(Team.name) == tname.lower())).first()
            if exists:
                return {"error": f"Team '{tname}' already exists (id={exists.id})."}, None
            auto_approved = can_approve_requests(ctx.user)
            status_val = "approved" if auto_approved else "pending"
            team = Team(
                name=tname,
                description=str(args.get("description") or "Application support team.").strip(),
                lead_cn_group=normalize_cn_group(str(args.get("lead_cn_group") or "")),
                member_cn_group=normalize_cn_group(str(args.get("member_cn_group") or "")),
                approval_status=status_val,
                requested_by_user_id=ctx.user.id,
            )
            session.add(team)
            session.commit()
            session.refresh(team)
            session.add(
                TeamMember(
                    team_id=team.id,
                    user_id=ctx.user.id,
                    role="lead",
                    approval_status=status_val,
                )
            )
            if not auto_approved:
                session.add(
                    ApprovalRequest(
                        request_type="team_create",
                        requester_user_id=ctx.user.id,
                        team_id=team.id,
                        target_label=team.name,
                        status="pending",
                        note=team.description,
                    )
                )
            session.commit()
            res = {
                "status": "team_created" if auto_approved else "team_pending_approval",
                "approval_status": status_val,
                "team_id": team.id,
                "name": team.name,
                "lead": ctx.user.name,
                "lead_cn_group": team.lead_cn_group,
            }
            return res, {"kind": "record", "title": f"Team · {team.name} ({status_val})", "data": res}

        if tool_name == "config_onboard_app":
            ci_query = str(args.get("ci_query") or "").strip()
            target_team = ctx.team
            req_team_name = _clean_opt_str(args.get("team_name"), "")
            if req_team_name:
                found_team = session.exec(select(Team).where(func.lower(Team.name) == req_team_name.lower())).first()
                if found_team:
                    target_team = found_team
            if not target_team:
                return {"error": "No target team available. Onboard or select a team first."}, None
            if (target_team.approval_status or "approved") != "approved":
                return {"error": f"Team '{target_team.name}' is still awaiting Site Manager or Admin approval."}, None
            if not is_admin_user(ctx.user):
                lead_mem = session.exec(
                    select(TeamMember).where(
                        TeamMember.team_id == target_team.id,
                        TeamMember.user_id == ctx.user.id,
                        TeamMember.role == "lead",
                        TeamMember.approval_status == "approved",
                    )
                ).first()
                if not lead_mem:
                    return {
                        "error": f"Only a Team Lead of '{target_team.name}' (or an Admin) can onboard applications."
                    }, None
            matches = await itsm.search_cmdb(ci_query, limit=5)
            if not matches:
                return {"error": f"No ServiceNow CMDB application matched '{ci_query}'."}, None
            ci = matches[0]
            existing = session.exec(
                select(TeamApplication).where(
                    TeamApplication.team_id == target_team.id,
                    TeamApplication.ci_sys_id == ci["sys_id"],
                )
            ).first()
            if existing:
                res = {"status": "already_linked", "app_id": existing.id, "name": existing.name, "number": existing.number, "team": target_team.name}
                return res, {"kind": "record", "title": f"Linked · {existing.name}", "data": res}
            # Enforce cross-team uniqueness: a user cannot add the same app in two teams they belong to
            my_team_ids = [
                m.team_id
                for m in session.exec(select(TeamMember).where(TeamMember.user_id == ctx.user.id)).all()
                if m.team_id != target_team.id
            ]
            if my_team_ids:
                dup_app = session.exec(
                    select(TeamApplication).where(
                        col(TeamApplication.team_id).in_(my_team_ids),
                        TeamApplication.ci_sys_id == ci["sys_id"],
                    )
                ).first()
                if dup_app:
                    other_t = session.get(Team, dup_app.team_id)
                    tname = other_t.name if other_t else f"team #{dup_app.team_id}"
                    return {
                        "error": (
                            f"{dup_app.name} ({dup_app.number}) is already onboarded in another team you belong to "
                            f"('{tname}'). You cannot add the same application to two different teams you are part of."
                        )
                    }, None
            entity = ci.get("dynatrace_entity", "")
            group = ci.get("support_group", "")
            cfg = {
                "environments": [],
                "cmdb_defaults": {
                    "assignment_group": group,
                    "service": ci.get("service", ""),
                    "offering": ci.get("offering", ""),
                    "dynatrace_entity": entity,
                },
                "skills": [],
                "tools": [],
            }
            auto_approved = can_approve_requests(ctx.user)
            status_val = "approved" if auto_approved else "pending"
            app_row = TeamApplication(
                team_id=target_team.id,
                ci_sys_id=ci["sys_id"],
                name=ci["name"],
                number=ci["number"],
                kind=ci.get("kind", "Custom"),
                config=cfg,
                runbook=f"# {ci['name']} ({ci['number']}) Runbook\n\n## Support Queue\n- Production: `{group}`\n",
                approval_status=status_val,
                requested_by_user_id=ctx.user.id,
            )
            session.add(app_row)
            session.commit()
            session.refresh(app_row)
            if not auto_approved:
                session.add(
                    ApprovalRequest(
                        request_type="app_onboard",
                        requester_user_id=ctx.user.id,
                        team_id=target_team.id,
                        team_app_id=app_row.id,
                        target_label=f"{app_row.name} ({app_row.number}) -> {target_team.name}",
                        status="pending",
                        note=f"CMDB CI {app_row.number} for {target_team.name}",
                    )
                )
                session.commit()
            res = {
                "status": "app_onboarded" if auto_approved else "app_pending_approval",
                "approval_status": status_val,
                "app_id": app_row.id,
                "name": app_row.name,
                "number": app_row.number,
                "team": target_team.name,
            }
            return res, {"kind": "record", "title": f"Onboarded App · {app_row.name} ({status_val})", "data": res}

        if tool_name == "config_offboard_app":
            ci_query = _clean_opt_str(args.get("ci_query"))
            if not ci_query:
                return {"error": "Provide a CMDB CI number (e.g. CI-10562) or application name to offboard."}, None
            my_memberships = session.exec(
                select(TeamMember).where(
                    TeamMember.user_id == ctx.user.id,
                    TeamMember.approval_status == "approved",
                )
            ).all()
            my_team_ids = [m.team_id for m in my_memberships]
            if not my_team_ids and not is_admin_user(ctx.user):
                return {"error": "You do not belong to any approved support team."}, None

            req_team_name = _clean_opt_str(args.get("team_name"))
            target_team_ids: list[int] = []
            if req_team_name:
                found_team = session.exec(select(Team).where(func.lower(Team.name) == req_team_name.lower())).first()
                if not found_team:
                    return {"error": f"Team '{req_team_name}' not found."}, None
                if not is_admin_user(ctx.user) and found_team.id not in my_team_ids:
                    return {"error": f"You are not a member of team '{found_team.name}'."}, None
                target_team_ids = [found_team.id]
            elif ctx.team and (is_admin_user(ctx.user) or ctx.team.id in my_team_ids):
                # Prefer active team first, then fall back to user's other teams
                target_team_ids = [ctx.team.id, *[tid for tid in my_team_ids if tid != ctx.team.id]]
            else:
                target_team_ids = my_team_ids

            q_low = ci_query.lower()
            matched_app: TeamApplication | None = None
            matched_team: Team | None = None
            for tid in target_team_ids:
                apps_in_team = session.exec(select(TeamApplication).where(TeamApplication.team_id == tid)).all()
                for a in apps_in_team:
                    if a.number.lower() == q_low or q_low in a.name.lower() or a.ci_sys_id.lower() == q_low:
                        matched_app = a
                        matched_team = session.get(Team, tid)
                        break
                if matched_app:
                    break

            if not matched_app or not matched_team:
                return {"error": f"No onboarded application matching '{ci_query}' was found on your team(s)."}, None

            if not is_admin_user(ctx.user):
                lead_check = next(
                    (m for m in my_memberships if m.team_id == matched_team.id and m.role == "lead"),
                    None,
                )
                if not lead_check:
                    return {"error": f"Only a Team Lead of '{matched_team.name}' (or an Admin) can offboard applications."}, None

            # Detach conversations linked to this app before removing the TeamApplication row
            from ..models import Conversation as ConvModel
            linked_convs = session.exec(select(ConvModel).where(ConvModel.team_app_id == matched_app.id)).all()
            for lc in linked_convs:
                lc.team_app_id = None
                session.add(lc)

            removed_info = {
                "status": "app_offboarded",
                "app_id": matched_app.id,
                "name": matched_app.name,
                "number": matched_app.number,
                "team": matched_team.name,
            }
            session.delete(matched_app)
            session.commit()
            return removed_info, {"kind": "record", "title": f"Offboarded App · {matched_app.name}", "data": removed_info}

        if tool_name == "config_update_app":
            if not ctx.app:
                return {"error": "No active application selected to configure."}, None
            live_app = session.get(TeamApplication, ctx.app.id)
            if not live_app:
                return {"error": "Application not found."}, None
            if (live_app.approval_status or "approved") != "approved":
                return {"error": "This application is awaiting Site Manager or Admin approval before it can be configured."}, None
            if not is_admin_user(ctx.user):
                mem = session.exec(
                    select(TeamMember).where(
                        TeamMember.team_id == live_app.team_id,
                        TeamMember.user_id == ctx.user.id,
                        TeamMember.approval_status == "approved",
                    )
                ).first()
                is_lead = bool(mem and mem.role == "lead")
                is_app_mgr = bool(
                    mem
                    and session.exec(
                        select(AppManager).where(
                            AppManager.team_app_id == live_app.id,
                            AppManager.user_id == ctx.user.id,
                        )
                    ).first()
                )
                if not (is_lead or is_app_mgr):
                    return {"error": "Only a Team Lead, delegated App Manager, or Admin can configure this application."}, None
            env_name = "Staging" if str(args.get("environment") or "").lower().startswith("st") else "Production"
            cfg = copy.deepcopy(live_app.config or {})
            env_cfg = dict(cfg.get(env_name) or {})
            changes: list[str] = []
            if _clean_opt_str(args.get("assignment_group")):
                env_cfg["assignment_group"] = _clean_opt_str(args.get("assignment_group"))
                changes.append(f"{env_name} queue -> {env_cfg['assignment_group']}")
            if _clean_opt_str(args.get("dynatrace_entity")):
                env_cfg["dynatrace_entity"] = _clean_opt_str(args.get("dynatrace_entity"))
                changes.append(f"{env_name} Dynatrace -> {env_cfg['dynatrace_entity']}")
            if _clean_opt_str(args.get("add_connection_name")):
                conns = list(env_cfg.get("connections") or [])
                cname = _clean_opt_str(args.get("add_connection_name"))
                conns.append({
                    "id": f"conn-{uuid.uuid4().hex[:8]}",
                    "name": cname,
                    "type": _clean_opt_str(args.get("add_connection_type"), "Integration"),
                    "endpoint": _clean_opt_str(args.get("add_connection_endpoint"), ""),
                    "detail": "",
                })
                env_cfg["connections"] = conns
                changes.append(f"Added {env_name} connection '{cname}'")
            cfg[env_name] = env_cfg
            if _clean_opt_str(args.get("add_skill_name")):
                skills = list(cfg.get("skills") or [])
                sname = _clean_opt_str(args.get("add_skill_name"))
                skills.append({
                    "id": f"skill-{uuid.uuid4().hex[:8]}",
                    "name": sname,
                    "description": sname,
                    "content": str(args.get("add_skill_content") or ""),
                })
                cfg["skills"] = skills
                changes.append(f"Added App Skill '{sname}'")
            if _clean_opt_str(args.get("add_tool_name")):
                tools_list = list(cfg.get("tools") or [])
                tname_raw = _clean_opt_str(args.get("add_tool_name")).lower().replace(" ", "_")
                tools_list.append({
                    "id": f"tool-{uuid.uuid4().hex[:8]}",
                    "name": tname_raw,
                    "description": _clean_opt_str(args.get("add_tool_description"), tname_raw),
                    "source": "Custom",
                    "kind": "read",
                    "endpoint": _clean_opt_str(args.get("add_connection_endpoint"), ""),
                })
                cfg["tools"] = tools_list
                changes.append(f"Added Custom Tool '{tname_raw}'")
            live_app.config = cfg
            live_app.updated_at = utcnow()
            session.add(live_app)
            session.commit()
            res = {"status": "app_configured", "application": live_app.name, "changes": changes}
            return res, {"kind": "record", "title": f"Configured · {live_app.name}", "data": res}

        # --- Computer Use: Approval-Gated Per-Session .venv Package Installer ---
        if tool_name == "install_sandbox_packages":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            raw_pkgs = args.get("packages") or []
            if isinstance(raw_pkgs, str):
                raw_pkgs = [p.strip() for p in raw_pkgs.split(",") if p.strip()]
            pkgs = [str(p).strip() for p in raw_pkgs if str(p).strip()]
            workdir = conv_dir(ctx.conversation_id)
            inst_res = await install_session_venv_packages(pkgs, workdir, timeout_sec=90.0)
            if not inst_res.get("ok"):
                return {"error": inst_res.get("error") or "Failed to install sandbox packages.", **inst_res}, None
            artifact = {
                "kind": "record",
                "title": f"Session .venv · installed {', '.join(pkgs[:4])}",
                "data": {"packages": pkgs, "venv": ".venv", "status": "installed"},
            }
            return inst_res, artifact

        # --- Computer Use: Hardened Isolated Python Data Sandbox (AST-validated, per-session .venv, conv_dir-jailed) ---
        if tool_name == "run_python_script":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            workdir = conv_dir(ctx.conversation_id)
            code_str = str(args.get("code") or "")
            filename_arg = str(args.get("filename") or "").strip()
            if not code_str.strip() and filename_arg:
                try:
                    code_str = read_text_file(ctx.conversation_id, filename_arg, max_chars=80_000)
                except Exception as exc:
                    return {"error": f"Could not read session script '{filename_arg}': {exc}"}, None
            if not code_str.strip():
                return {"error": "Provide either inline `code` or a saved session `filename` to run."}, None
            blocked_reason = check_destructive_command(code_str)
            if blocked_reason:
                return {"error": f"Blocked by safety policy: {blocked_reason}"}, None
            before_mtimes = {p.name: p.stat().st_mtime for p in workdir.iterdir() if p.is_file()}
            run_res = await run_isolated_python(code_str, workdir, timeout_sec=18.0)
            if run_res.get("blocked"):
                return {"error": f"Blocked by sandbox policy: {run_res.get('error')}"}, None

            created_files = sync_workspace_files(session, ctx.conversation_id, before_mtimes, source="script")
            stdout_txt = str(run_res.get("stdout") or "")[:4000]
            stderr_txt = str(run_res.get("stderr") or "")[:2000]
            exit_code = int(run_res.get("returncode", -1))
            payload: dict[str, Any] = {
                "exit_code": exit_code,
                "stdout": stdout_txt,
                "stderr": stderr_txt,
                "generated_files": created_files,
            }
            if run_res.get("missing_module"):
                payload["missing_module"] = run_res["missing_module"]
                payload["hint"] = run_res.get("hint", "")
            html_file = next(
                (f for f in created_files if str(f.get("filename") or "").lower().endswith((".html", ".htm"))),
                None,
            )
            if html_file:
                artifact = {
                    "kind": "html_preview",
                    "title": html_file["filename"],
                    "data": {"file": html_file, "filename": html_file["filename"], "verified": False},
                }
            elif created_files:
                artifact = {"kind": "file", "title": created_files[0]["filename"], "data": created_files[0]}
            else:
                artifact = {
                    "kind": "record",
                    "title": f"Python sandbox (exit {exit_code})",
                    "data": {"exit_code": exit_code, "stdout": stdout_txt[:400], "stderr": stderr_txt[:300]},
                }
            return payload, artifact

        # --- Computer Use: Sandboxed Shell / PowerShell Execution (after human approval) ---
        if tool_name == "run_shell_command":
            if ctx.conversation_id is None:
                return {"error": "No active conversation workspace."}, None
            cmd_str = str(args.get("command") or "").strip()
            blocked_reason = check_destructive_command(cmd_str)
            if blocked_reason:
                return {"error": f"Blocked by safety policy: {blocked_reason}"}, None
            containment_err = check_shell_sandbox_containment(cmd_str)
            if containment_err:
                return {"error": f"Blocked by sandbox containment policy: {containment_err}"}, None
            shell_choice = str(args.get("shell") or "bash").strip().lower()
            if shell_choice == "pwsh":
                exe = shutil.which("pwsh") or shutil.which("powershell")
                if not exe:
                    return {"error": "PowerShell (`pwsh`) is not installed on this host. Use `bash` or `run_python_script` instead."}, None
                exec_args = [exe, "-NoProfile", "-NonInteractive", "-Command", cmd_str]
            elif shell_choice == "sh":
                exec_args = ["/bin/sh", "-c", cmd_str]
            else:
                exe = shutil.which("bash") or "/bin/sh"
                exec_args = [exe, "-c", cmd_str]

            workdir = conv_dir(ctx.conversation_id)
            venv_bin = session_venv_dir(workdir) / "bin"
            base_path = os.environ.get("PATH", "/usr/bin:/bin")
            shell_env = {
                "PATH": f"{venv_bin}:{base_path}" if venv_bin.is_dir() else base_path,
                "HOME": str(workdir),
                "TMPDIR": str(workdir),
                "LANG": "en_US.UTF-8",
                "LC_ALL": "en_US.UTF-8",
            }
            if venv_bin.is_dir():
                shell_env["VIRTUAL_ENV"] = str(session_venv_dir(workdir))
            before_mtimes = {p.name: p.stat().st_mtime for p in workdir.iterdir() if p.is_file()}
            proc = await asyncio.create_subprocess_exec(
                *exec_args,
                cwd=str(workdir),
                env=shell_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                return {"error": f"{shell_choice} command timed out after 15 seconds."}, None

            created_files = sync_workspace_files(session, ctx.conversation_id, before_mtimes, source="script")
            stdout_txt = stdout_b.decode("utf-8", errors="replace")[:4000]
            stderr_txt = stderr_b.decode("utf-8", errors="replace")[:2000]
            payload = {
                "shell": shell_choice,
                "exit_code": proc.returncode,
                "stdout": stdout_txt,
                "stderr": stderr_txt,
                "generated_files": created_files,
            }
            artifact = (
                {"kind": "file", "title": created_files[0]["filename"], "data": created_files[0]}
                if created_files
                else {"kind": "record", "title": f"{shell_choice} (exit {proc.returncode})", "data": {"shell": shell_choice, "exit_code": proc.returncode, "stdout": stdout_txt[:500]}}
            )
            return payload, artifact

        # --- Dynamic Custom App Tools ---
        custom = custom_tools_for_app(ctx.app).get(tool_name)
        if custom:
            result = {
                "tool": tool_name,
                "source": custom.get("source", "Custom"),
                "endpoint": custom.get("endpoint", ""),
                "kind": custom.get("kind", "read"),
                "query": args.get("query", ""),
                "status": "ok (mock connector)",
                "message": (
                    f"Executed custom tool '{tool_name}' against {custom.get('source', 'Custom')}"
                    + (f" ({custom['endpoint']})" if custom.get("endpoint") else "")
                    + " in mock mode. Connect live credentials to run against the real endpoint."
                ),
            }
            artifact = {"kind": "record", "title": f"{custom.get('source', 'Custom')} · {tool_name}", "data": result}
            return result, artifact

        return {"error": f"Unknown tool '{tool_name}'."}, None
    except (ConnectorError, BrowserError, ValueError, FileNotFoundError) as exc:
        return {"error": str(exc)}, None
    except KeyError as exc:
        return {"error": f"Missing required parameter: {exc}"}, None
