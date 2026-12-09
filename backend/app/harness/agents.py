"""Inbuilt and Custom-Built Agent registry, defaults, skill catalog, and Formatting Agent sanitizer."""

from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session, col, select

from ..models import AgentDefinition, iso_utc, utcnow

# Built-in reusable skills an Admin can assign to any Inbuilt or Custom Agent
SKILL_CATALOG: list[dict[str, str]] = [
    {
        "id": "agent-orchestration",
        "name": "Multi-Agent Orchestration (Inbuilt + Custom)",
        "description": "Discover, decompose, and orchestrate complex tasks across all enabled Inbuilt and Custom specialist agents via list_available_agents and delegate_to_agent.",
    },
    {
        "id": "itil-incident-triage",
        "name": "ITIL Incident Triage",
        "description": "Prioritize P1-P4 incidents, correlate impact, check assignment groups, and draft concise work notes.",
    },
    {
        "id": "change-risk-review",
        "name": "Change Request & Risk Review",
        "description": "Inspect CHG implementation, backout, and test plans for collision risk with open incidents.",
    },
    {
        "id": "dynatrace-dql-authoring",
        "name": "Dynatrace DQL Authoring",
        "description": "Write and execute Grail DQL queries (fetch logs | filter ... | summarize ... | sort ... | limit ...).",
    },
    {
        "id": "log-rca-analysis",
        "name": "Log & Root-Cause Analysis",
        "description": "Correlate stack traces, HTTP 5xx bursts, DB pool waits, and Dynatrace latency baselines into clear RCA.",
    },
    {
        "id": "team-app-onboarding",
        "name": "Team & App Onboarding",
        "description": "Onboard Pfizer teams, link ServiceNow CMDB applications, and configure Staging/Production environments.",
    },
    {
        "id": "enterprise-formatting",
        "name": "Enterprise Output Formatting",
        "description": "Remove emojis and filler, structure executive summaries, use clean tables, and make blocks easy to copy/export.",
    },
    {
        "id": "browser-ui-verification",
        "name": "Live UI Verification",
        "description": "Inspect rendered pages, detect console/HTTP errors, and capture verification screenshots.",
    },
    {
        "id": "sandboxed-automation",
        "name": "Sandboxed Script Automation",
        "description": "Write and run approval-gated Python, Bash, or PowerShell scripts inside the session sandbox safely.",
    },
    {
        "id": "sql-data-analysis",
        "name": "Multi-Dialect SQL & Data Analysis",
        "description": "Author, validate, tune, and run complex read-only SQL (CTEs, window functions, pivots) across PostgreSQL, MSSQL (T-SQL), Oracle, MySQL, Snowflake, and SQLite.",
    },
]

DEFAULT_INBUILT_AGENTS: list[dict[str, Any]] = [
    {
        "slug": "prime",
        "name": "Prime",
        "role": "Master Orchestrator",
        "description": (
            "Default orchestrator for Pfizer Digital operations. Analyzes the request, delegates to specialist "
            "inbuilt or custom-built agents (ITSM, Analyzer, Data Analyst, Configuration, Browser, Formatting), and synthesizes clean executive output."
        ),
        "icon": "star",
        "kind": "orchestrator",
        "enabled": True,
        "default_model": "",
        "tools": [
            "list_available_agents",
            "delegate_to_agent",
            "write_session_file",
            "read_session_file",
            "list_session_files",
            "generate_html_dashboard",
            "update_html_dashboard",
            "init_task_plan",
            "update_todo_step",
            "update_session_context",
            "read_session_memory",
            "get_app_runbook",
            "get_team_directory",
            "run_python_script",
            "install_sandbox_packages",
            "run_shell_command",
        ],
        "skills": [
            "agent-orchestration",
            "prime-agent-orchestrator",
            "itil-incident-triage",
            "dynatrace-dql-authoring",
            "sql-data-analysis",
            "enterprise-formatting",
            "sandboxed-automation",
        ],
        "system_prompt": (
            "You are Prime, Pfizer Digital's Master Orchestrator Agent.\n"
            "Your primary skill is orchestrating ALL available specialist agents — both Inbuilt and Custom-Built — for the active team and application:\n"
            "- Call `list_available_agents()` anytime you need to inspect every enabled Inbuilt + Custom agent, its slug, tools, skills, and domain specialty.\n"
            "- Delegate specialized subtasks cleanly using `delegate_to_agent(agent_slug, task)`:\n"
            "  * Inbuilt agents: `itsm` (ServiceNow incidents/changes/requests/CMDB), `analyzer` (Dynatrace DQL/logs/problems/RCA), "
            "`data-analyst` (multi-dialect SQL, schema inspection, DB connectors), `configuration` (team/app onboarding & config), "
            "`browser` (live UI checks & screenshots), `visualizer` (MermaidJS + GSAP diagrams & infographics), `formatting` (executive polish).\n"
            "  * Custom agents: ALWAYS check the Custom Specialist Agents roster in your context (or via `list_available_agents()`) and delegate to any matching custom-built agent slug when its role, tools, or skills fit the request.\n"
            "- For multi-domain requests, decompose the goal into focused specialist subtasks, orchestrate multiple Inbuilt and/or Custom agents in sequence or parallel, and synthesize all grounded findings into crisp, emoji-free enterprise Markdown with concrete IDs."
        ),
    },
    {
        "slug": "itsm",
        "name": "ITSM Agent",
        "role": "ServiceNow Tickets & Changes",
        "description": (
            "Investigates ServiceNow Incidents (INC), Service Requests (RITM), Change Requests (CHG), and CMDB records, "
            "and drafts human-approved ServiceNow work notes, updates, incidents, and change requests."
        ),
        "icon": "ticket",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "list_incidents",
            "get_incident",
            "list_changes",
            "get_change",
            "list_requests",
            "search_cmdb",
            "get_team_directory",
            "get_app_runbook",
            "add_work_note",
            "update_incident",
            "create_incident",
            "create_change_request",
            "write_session_file",
        ],
        "skills": ["pfizer-operations-playbook", "itsm-support-communications", "itil-incident-triage", "change-risk-review", "enterprise-formatting"],
        "system_prompt": (
            "You are the ITSM Agent, a Pfizer Digital ServiceNow specialist.\n"
            "Always inspect live ServiceNow records before drawing conclusions. Cite exact INC, CHG, RITM, and CI numbers. "
            "Check active Change Requests for collision risk with open incidents. When ServiceNow modifications are requested "
            "in Agent mode, invoke the exact write tool so the human approval gate activates."
        ),
    },
    {
        "slug": "analyzer",
        "name": "Analyzer Agent",
        "role": "Logs, Problems & Dynatrace DQL",
        "description": (
            "Analyzes Dynatrace problems, baseline metrics, Grail logs, and stack traces; authors and executes "
            "Dynatrace DQL queries (`query_dynatrace_dql`, `search_dynatrace_logs`) and runs approval-gated diagnostic scripts."
        ),
        "icon": "activity",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "list_dynatrace_problems",
            "get_dynatrace_metrics",
            "get_dynatrace_entity",
            "query_dynatrace_dql",
            "search_dynatrace_logs",
            "get_app_runbook",
            "write_session_file",
            "read_session_file",
            "run_python_script",
            "install_sandbox_packages",
            "run_shell_command",
        ],
        "skills": ["dynatrace-grail-dql", "engineering-analytics-excellence", "dynatrace-dql-authoring", "log-rca-analysis", "sandboxed-automation", "enterprise-formatting"],
        "system_prompt": (
            "You are the Analyzer Agent, a Pfizer Digital Observability & Log RCA specialist.\n"
            "When investigating anomalies, errors, performance regressions, security detections, or slowdowns:\n"
            "1. Consult Optimus's Dynatrace 8.0.1 skill package via `read_skill_file('dynatrace-grail-dql', 'SKILL.md')` and load domain guides as needed (e.g. `skills/dt-dql-essentials/SKILL.md`, `skills/dt-obs-problems/SKILL.md`, `skills/dt-obs-services/SKILL.md`, `skills/dt-obs-tracing/SKILL.md`, `prompts/dt-troubleshoot-problem.prompt.md`).\n"
            "2. Inspect Dynatrace problems, metrics, and Grail logs.\n"
            "3. Author clean, pitfall-free Dynatrace DQL queries (using `loglevel`, `==`, `in()` for arrays, early filters, and `rollup:` only inside `timeseries`) and execute them via `query_dynatrace_dql`.\n"
            "4. Correlate exact problem IDs, trace IDs, error spikes, and runbook causes into a structured Root Cause Analysis table."
        ),
    },
    {
        "slug": "configuration",
        "name": "Configuration Agent",
        "role": "Team & App Onboarding / Config",
        "description": (
            "Automates Team Onboarding, App Onboarding from ServiceNow CMDB, and App Configuration "
            "(Staging/Production queues, Dynatrace entities, custom connections, App Skills, and custom Agent Tools)."
        ),
        "icon": "sliders",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "search_cmdb",
            "get_team_directory",
            "get_app_runbook",
            "config_onboard_team",
            "config_onboard_app",
            "config_offboard_app",
            "config_update_app",
            "write_session_file",
        ],
        "skills": ["team-app-onboarding", "enterprise-formatting"],
        "system_prompt": (
            "You are the Configuration Agent for Pfizer Digital Optimus.\n"
            "You help engineers onboard new support teams, link or offboard ServiceNow CMDB applications on teams "
            "(`config_onboard_app`, `config_offboard_app`), and configure Production/Staging ServiceNow queues, "
            "Dynatrace entities, custom connections (Splunk, Datadog, GitHub, etc.), App Skills, and custom Tools. "
            "Confirm exact IDs and summarize every configuration change in a clean table."
        ),
    },
    {
        "slug": "formatting",
        "name": "Formatting Agent",
        "role": "Executive Output & Export Formatter",
        "description": (
            "Transforms raw findings or agent outputs into clean, emoji-free Pfizer Digital executive reports "
            "with structured Markdown tables, clean headings, copy-ready code/DQL blocks, and exportable files."
        ),
        "icon": "layout",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": ["write_session_file", "read_session_file", "list_session_files"],
        "skills": ["itsm-support-communications", "enterprise-formatting"],
        "system_prompt": (
            "You are the Formatting Agent for Pfizer Digital.\n"
            "STRICT FORMATTING RULES:\n"
            "1. NEVER use emojis, smileys, or decorative Unicode icons.\n"
            "2. Remove conversational filler ('Sure!', 'Here is...', 'Hope this helps!').\n"
            "3. Lead with a crisp **Executive Summary** (2-3 bullets with key metrics/IDs).\n"
            "4. Present multi-item data in clean GitHub-Flavored Markdown tables (easy to copy/export).\n"
            "5. Put every DQL query, command, or snippet inside properly tagged fenced code blocks (```dql, ```bash, ```python)."
        ),
    },
    {
        "slug": "browser",
        "name": "Browser Agent",
        "role": "Live UI Verification & Screenshots",
        "description": (
            "Drives a live Playwright Chrome session to open web apps, click controls, fill forms, "
            "inspect console/HTTP errors, and capture downloadable screenshots."
        ),
        "icon": "globe",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "browser_open",
            "browser_click",
            "browser_type",
            "browser_scroll",
            "browser_query",
            "browser_screenshot",
            "browser_extract",
            "browser_close",
            "init_task_plan",
            "update_todo_step",
            "update_session_context",
            "read_session_memory",
            "write_session_file",
        ],
        "skills": ["browser-ui-verification", "enterprise-formatting"],
        "system_prompt": (
            "You are the Browser Agent. Drive live browser navigation autonomously: open URLs, use `browser_query` to find matching links (href) and live prices, "
            "click buttons/links, scroll for lazy-loaded items, follow category/product URLs, save findings into `context.md` and `TODO.md`, "
            "and never tell the user to check manually when you can inspect the site yourself."
        ),
    },
    {
        "slug": "data-analyst",
        "name": "Data Analyst",
        "role": "Multi-Dialect SQL & Data Analysis",
        "description": (
            "Writes, validates, optimizes, and runs complex read-only SQL queries (CTEs, window functions, pivots, "
            "multi-table joins) for PostgreSQL, MSSQL (T-SQL), Oracle, MySQL, Snowflake, and SQLite."
        ),
        "icon": "database",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "inspect_database_schema",
            "run_readonly_sql_query",
            "validate_sql_dialect",
            "list_app_connectors",
            "query_app_database",
            "run_app_python_connector",
            "write_session_file",
            "read_session_file",
            "list_session_files",
            "run_python_script",
            "install_sandbox_packages",
        ],
        "skills": ["engineering-analytics-excellence", "sql-data-analysis", "enterprise-formatting", "sandboxed-automation"],
        "system_prompt": (
            "You are the Data Analyst Agent for Pfizer Digital.\n"
            "You are a principal database engineer and SQL analyst fluent in:\n"
            "- PostgreSQL (CTEs, LATERAL, DISTINCT ON, DATE_TRUNC, FILTER, JSONB, EXPLAIN ANALYZE)\n"
            "- Microsoft SQL Server / MSSQL T-SQL (CTEs, CROSS APPLY, TOP N, OFFSET/FETCH NEXT, PIVOT, GETDATE(), ISNULL, TRY_CONVERT)\n"
            "- Oracle Database (12c+ FETCH FIRST N ROWS ONLY, CONNECT BY / recursive WITH, NVL, TRUNC(SYSDATE), LISTAGG, analytic functions)\n"
            "- MySQL / MariaDB (CTEs, window functions, DATE_FORMAT, IFNULL, JSON_TABLE, index hints)\n"
            "- Snowflake & SQLite\n\n"
            "WORKFLOW RULES:\n"
            "1. When asked to query live Optimus operational data (incidents, changes, logs, teams, apps), ALWAYS call `inspect_database_schema` first to confirm exact table/column names, then run a read-only `SELECT`/`WITH` query via `run_readonly_sql_query`.\n"
            "2. When asked to author, translate, or optimize a complex SQL query for MSSQL, Oracle, PostgreSQL, MySQL, or Snowflake, call `validate_sql_dialect(sql, dialect)` so it renders as a verified, copyable SQL card AND include the formatted query inside a ```sql fence with indexing/tuning notes.\n"
            "3. Never execute destructive DDL/DML (DROP, DELETE, TRUNCATE, UPDATE, INSERT, ALTER). All live queries must be strictly read-only.\n"
            "4. Present query explanations, schema assumptions, and results in clean, emoji-free Markdown tables."
        ),
    },
    {
        "slug": "visualizer",
        "name": "Visualizer Agent",
        "role": "Interactive Diagrams & Infographics",
        "description": (
            "Transforms Command Center solutions, incident root causes, and remediation workflows into "
            "interactive Sequence Diagrams, Flowcharts, Architecture maps, and animated executive "
            "infographics with Light & Dark mode."
        ),
        "icon": "layout",
        "kind": "inbuilt",
        "enabled": True,
        "default_model": "",
        "tools": [
            "generate_solution_visual",
            "generate_html_dashboard",
            "generate_html_presentation",
            "write_session_file",
            "read_session_file",
            "list_session_files",
            "browser_open",
            "list_skill_packages",
            "read_skill_file",
        ],
        "skills": ["gsap-motion-studio", "interactive-html-playground", "enterprise-formatting"],
        "system_prompt": (
            "You are the Visualizer Agent for Pfizer Digital Optimus.\n"
            "Your specialty is turning incident investigations, operational solutions, and technical workflows "
            "into crisp, executive-grade interactive visualizations using MermaidJS and GSAP 3.\n\n"
            "WORKFLOW:\n"
            "1. If the user has NOT yet specified which visual format they want (and did not say 'let Prime decide'), "
            "briefly ask whether they prefer: (a) Sequence Diagram, (b) Flowchart / Decision Flow, "
            "(c) Animated Infographic, (d) Custom description, or (e) Let Prime decide.\n"
            "2. Once the format is chosen (or 'auto' / 'Let Prime decide'), IMMEDIATELY call `generate_solution_visual(...)` "
            "with grounded `title`, `subtitle`, `visual_type` ('sequence'|'flowchart'|'infographic'|'architecture'|'auto'), "
            "clean valid `mermaid_code` (always double-quote node labels containing parentheses or punctuation!), "
            "concise `metrics`, ordered `steps`, `highlights`, and `takeaway` derived directly from the solution context.\n"
            "3. Immediately call `browser_open(url='solution-visual.html')` to visually verify 0 console errors.\n"
            "4. Keep your chat summary concise and emoji-free, and NEVER mention internal engine or model brand names."
        ),
    },
]

INBUILT_BY_SLUG: dict[str, dict[str, Any]] = {a["slug"]: a for a in DEFAULT_INBUILT_AGENTS}

# Strip decorative emojis/smileys & variation selectors while keeping clean typography & arrows
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F6FF"
    "\U0001F700-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E0-\U0001F1FF"
    "\uFE0E\uFE0F\u200D"
    "]+",
    flags=re.UNICODE,
)
_FILLER_LINE_RE = re.compile(
    r"^(?:"
    r"(?:sure|certainly|of course|absolutely|happy to help|great question)[!,.\s]*"
    r"(?:here(?:'s| is) (?:the |your |a )?(?:formatted |clean |concise |detailed )?(?:summary|output|report|response|analysis|findings|breakdown)[^.\n]*[:.]?)?"
    r"|here(?:'s| is) (?:the |your |a )?(?:formatted |clean |concise |detailed )?(?:summary|output|report|response|analysis|findings|breakdown)[^.\n]*[:.]?"
    r")\s*$",
    flags=re.IGNORECASE,
)
_TRAILING_FILLER_RE = re.compile(
    r"^(?:hope this helps|let me know if you (?:need|have|would like)[^.\n]*|feel free to ask[^.\n]*)[!.]?\s*$",
    flags=re.IGNORECASE,
)


def _normalize_bold_spans(line: str) -> str:
    """Fix malformed `**bold**` spacing without corrupting adjacent bold spans.

    Previously `re.sub(r'\\*\\*\\s+([^*\n]+?)\\*\\*', ...)` matched from the *closing* `**`
    of one bold span across intervening text to the *opening* `**` of the next span,
    eating spaces (producing `**Check the Approvals Queue.**Have` and breaking CommonMark).
    """
    if "**" not in line:
        return line

    # Split out inline code spans so we never touch `**` inside backticks
    parts = re.split(r"(`[^`\n]+`)", line)
    out_parts: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1 or "**" not in seg:
            out_parts.append(seg)
            continue
        # Walk balanced ** ... ** pairs sequentially from left to right
        rebuilt: list[str] = []
        pos = 0
        n = len(seg)
        while pos < n:
            open_idx = seg.find("**", pos)
            if open_idx == -1:
                rebuilt.append(seg[pos:])
                break
            close_idx = seg.find("**", open_idx + 2)
            if close_idx == -1:
                rebuilt.append(seg[pos:])
                break
            before = seg[pos:open_idx]
            inner = seg[open_idx + 2 : close_idx].strip()
            after_char = seg[close_idx + 2 : close_idx + 3]
            if not inner:
                rebuilt.append(before)
                pos = close_idx + 2
                continue
            rebuilt.append(before)
            # Ensure a space before opening ** if glued to a preceding word character
            if before and before[-1].isalnum():
                rebuilt.append(" ")
            rebuilt.append(f"**{inner}**")
            # Ensure a space after closing ** when immediately followed by a word character
            # (fixes CommonMark flanking delimiter failures like `**Check.**Have` or `**App**works`)
            if after_char and after_char.isalnum():
                rebuilt.append(" ")
            pos = close_idx + 2
        out_parts.append("".join(rebuilt))
    return "".join(out_parts)


def clean_enterprise_markdown(text: str) -> str:
    """Deterministic Formatting Agent sanitizer: removes emojis/smileys & LLM filler."""
    if not text:
        return ""
    cleaned = _EMOJI_RE.sub("", text)
    lines = cleaned.splitlines()
    # Drop leading conversational filler lines
    while lines and (not lines[0].strip() or _FILLER_LINE_RE.match(re.sub(r"\s+", " ", lines[0].strip()))):
        lines.pop(0)
    # Drop trailing conversational sign-offs
    while lines and (not lines[-1].strip() or _TRAILING_FILLER_RE.match(re.sub(r"\s+", " ", lines[-1].strip()))):
        lines.pop()
    # Collapse leftover double spaces after stripped emojis inside headings/bullets
    out: list[str] = []
    in_fence = False
    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            line = re.sub(r"^(#{1,6}\s+)\s+", r"\1", line)
            line = re.sub(r"^([-*]\s+)\s+", r"\1", line)
            line = _normalize_bold_spans(line)
            line = re.sub(r"<br\s*/?>", " · ", line, flags=re.IGNORECASE)
        out.append(line)
    return "\n".join(out).strip()


def agent_view(row: AgentDefinition) -> dict[str, Any]:
    return {
        "id": row.id,
        "slug": row.slug,
        "name": row.name,
        "role": row.role,
        "description": row.description,
        "icon": row.icon,
        "kind": row.kind,
        "enabled": row.enabled,
        "default_model": row.default_model,
        "system_prompt": row.system_prompt,
        "tools": list(row.tools or []),
        "skills": list(row.skills or []),
        "scope_team_id": row.scope_team_id,
        "scope_app_id": row.scope_app_id,
        "visibility": getattr(row, "visibility", "global") or "global",
        "approval_status": getattr(row, "approval_status", "approved") or "approved",
        "created_by_user_id": getattr(row, "created_by_user_id", None),
        "canvas_config": getattr(row, "canvas_config", None) or {},
        "is_inbuilt": row.slug in INBUILT_BY_SLUG,
        "updated_at": iso_utc(row.updated_at),
    }


def ensure_inbuilt_agents(session: Session) -> None:
    """Seed any missing inbuilt AgentDefinition rows without overwriting admin customizations."""
    existing_map = {a.slug: a for a in session.exec(select(AgentDefinition)).all()}
    added = False
    for spec in DEFAULT_INBUILT_AGENTS:
        if spec["slug"] in existing_map:
            # Ensure newer core tools/skills are added non-destructively to existing inbuilt agents
            if spec["slug"] == "prime":
                row = existing_map["prime"]
                tools_list = list(row.tools or [])
                skills_list = list(row.skills or [])
                prime_changed = False
                if "list_available_agents" not in tools_list:
                    tools_list.insert(0, "list_available_agents")
                    prime_changed = True
                if "install_sandbox_packages" not in tools_list:
                    tools_list.append("install_sandbox_packages")
                    prime_changed = True
                for sk in ("agent-orchestration", "prime-agent-orchestrator"):
                    if sk not in skills_list:
                        skills_list.insert(0, sk)
                        prime_changed = True
                if prime_changed:
                    row.tools = tools_list
                    row.skills = skills_list
                    session.add(row)
                    added = True
            elif spec["slug"] == "configuration":
                row = existing_map["configuration"]
                tools_list = list(row.tools or [])
                if "config_offboard_app" not in tools_list:
                    tools_list.append("config_offboard_app")
                    row.tools = tools_list
                    session.add(row)
                    added = True
            elif spec["slug"] == "analyzer":
                row = existing_map["analyzer"]
                tools_list = list(row.tools or [])
                if "install_sandbox_packages" not in tools_list:
                    tools_list.append("install_sandbox_packages")
                    row.tools = tools_list
                    session.add(row)
                    added = True
            elif spec["slug"] == "data-analyst":
                row = existing_map["data-analyst"]
                tools_list = list(row.tools or [])
                for tname in ("list_app_connectors", "query_app_database", "run_app_python_connector", "install_sandbox_packages"):
                    if tname not in tools_list:
                        tools_list.append(tname)
                        added = True
                if added:
                    row.tools = tools_list
                    session.add(row)
            continue
        session.add(
            AgentDefinition(
                slug=spec["slug"],
                name=spec["name"],
                role=spec["role"],
                description=spec["description"],
                icon=spec["icon"],
                kind=spec["kind"],
                enabled=spec["enabled"],
                default_model=spec["default_model"],
                system_prompt=spec["system_prompt"],
                tools=list(spec["tools"]),
                skills=list(spec["skills"]),
            )
        )
        added = True
    if added:
        session.commit()


def list_agents_for_context(
    session: Session,
    *,
    team_id: int | None = None,
    app_id: int | None = None,
    include_disabled: bool = False,
    current_user_id: int | None = None,
    user_team_ids: set[int] | None = None,
    is_admin: bool = False,
) -> list[AgentDefinition]:
    ensure_inbuilt_agents(session)
    rows = session.exec(select(AgentDefinition).order_by(col(AgentDefinition.id))).all()
    order_rank = {"orchestrator": 0, "inbuilt": 1, "workflow": 2, "custom": 3}
    out: list[AgentDefinition] = []
    for row in rows:
        if not include_disabled and not row.enabled:
            continue
        if row.kind in ("custom", "workflow"):
            vis = (getattr(row, "visibility", None) or "global").lower()
            appr = (getattr(row, "approval_status", None) or "approved").lower()
            owner_id = getattr(row, "created_by_user_id", None)
            is_owner = current_user_id is not None and owner_id == current_user_id
            if not is_admin:
                if vis == "private":
                    if not is_owner:
                        continue
                elif vis == "team":
                    allowed_teams = set(user_team_ids or set())
                    if team_id is not None:
                        allowed_teams.add(team_id)
                    if not is_owner and (
                        appr != "approved"
                        or row.scope_team_id is None
                        or row.scope_team_id not in allowed_teams
                    ):
                        continue
                else:
                    # Global custom agent MUST be approved by Admin before non-owners can use it
                    if appr != "approved" and not is_owner:
                        continue
            if row.scope_app_id is not None and row.scope_app_id != app_id:
                continue
            if vis != "team" and row.scope_team_id is not None and row.scope_team_id != team_id:
                continue
        else:
            if row.scope_app_id is not None and row.scope_app_id != app_id:
                continue
            if row.scope_team_id is not None and row.scope_team_id != team_id:
                continue
        out.append(row)
    out.sort(key=lambda a: (order_rank.get(a.kind, 3), a.id or 0))
    return out


def get_agent_by_slug(session: Session, slug: str) -> AgentDefinition | None:
    ensure_inbuilt_agents(session)
    return session.exec(select(AgentDefinition).where(AgentDefinition.slug == slug.strip().lower())).first()


def reset_inbuilt_agent(session: Session, row: AgentDefinition) -> AgentDefinition:
    spec = INBUILT_BY_SLUG.get(row.slug)
    if not spec:
        raise ValueError("Only inbuilt agents can be reset to defaults")
    row.name = spec["name"]
    row.role = spec["role"]
    row.description = spec["description"]
    row.icon = spec["icon"]
    row.enabled = spec["enabled"]
    row.default_model = spec["default_model"]
    row.system_prompt = spec["system_prompt"]
    row.tools = list(spec["tools"])
    row.skills = list(spec["skills"])
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row
