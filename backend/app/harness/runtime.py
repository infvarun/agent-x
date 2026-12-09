"""Copilot SDK-style Multi-Agent Orchestrator Harness runtime.

Orchestrates multi-step reasoning, specialist delegation, tool calling, live
activity feedback (with semantic step icons), destructive-command blocking,
granular Allow Once / Allow for Session approvals, and Formatting Agent polish.
"""

from __future__ import annotations

import base64
import io
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from pypdf import PdfReader
from sqlmodel import Session, col, select

from ..auth import record_audit, user_has_approved_team
from ..config import get_settings
from ..models import AgentDefinition, Conversation, Message, ModelProvider, PendingAction, SessionFile, Team, TeamApplication, TeamMember, User, utcnow
from .agents import (
    SKILL_CATALOG,
    clean_enterprise_markdown,
    get_agent_by_slug,
    list_agents_for_context,
)
from .dashboard_builder import load_dashboard_state
from .features import is_feature_enabled
from .file_store import conv_dir, extract_xlsx_summary, file_view, get_session_file_path, list_session_files, save_text_file
from .guardrails import build_guardrail_system_block, evaluate_prompt_guardrail, get_guardrails_policy
from .model_routing import resolve_task_model
from .providers import ProviderError, ProviderRegistry, get_provider_registry
from .safety import check_destructive_command
from .session_memory import ensure_session_context_initialized, read_session_memory
from .curated_skills_pack import resolve_slash_command_directive
from .skill_store import list_enabled_skill_packages
from .tools import TOOL_BY_NAME, ToolContext, custom_tools_for_app, describe_action, execute_tool, schemas_for_mode
from .copilot_sdk_runtime import stream_copilot_sdk_turn

_SKILL_BY_ID = {s["id"]: s for s in SKILL_CATALOG}


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _icon_for_tool(tool_name: str, source: str) -> str:
    if tool_name == "delegate_to_agent":
        return "star"
    if tool_name in ("inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect") or source == "SQL / Database":
        return "database"
    if tool_name in ("query_dynatrace_dql", "search_dynatrace_logs"):
        return "terminal"
    if source == "Dynatrace":
        return "activity"
    if source == "ServiceNow":
        return "ticket"
    if source == "Browser":
        return "globe"
    if source in ("Computer", "Shell"):
        return "terminal"
    if source == "Files":
        return "file"
    if source == "Memory":
        return "check"
    if source == "Skills":
        return "book"
    if source == "Configuration":
        return "sliders"
    return "sparkle"


def _owner_agent_for_tool(tool_name: str, fallback: str) -> str:
    if tool_name in ("list_incidents", "get_incident", "list_changes", "get_change", "list_requests", "search_cmdb",
                     "add_work_note", "update_incident", "create_incident", "create_change_request"):
        return "ITSM Agent"
    if tool_name in ("list_dynatrace_problems", "get_dynatrace_metrics", "get_dynatrace_entity",
                     "query_dynatrace_dql", "search_dynatrace_logs"):
        return "Analyzer Agent"
    if tool_name in ("inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect"):
        return "Data Analyst"
    if tool_name in ("config_onboard_team", "config_onboard_app", "config_offboard_app", "config_update_app"):
        return "Configuration Agent"
    if tool_name == "generate_solution_visual":
        return "Visualizer Agent"
    if tool_name.startswith("browser_"):
        return "Browser Agent"
    return fallback


def _build_system_prompt(
    ctx: ToolContext,
    mode: str,
    incident_number: str | None,
    agent: AgentDefinition,
    available_specialists: list[AgentDefinition],
    skill_packages: list[dict[str, Any]] | None = None,
    guardrail_block: str = "",
) -> str:
    mode_rules = {
        "Ask": (
            "MODE: Ask (read-only). Give a clear, concise answer grounded in the highest-priority skill available. "
            "Do not claim to make ServiceNow writes or run scripts; if the user wants actions, suggest Agent mode."
        ),
        "Plan": (
            "MODE: Plan (read tools + structured execution plan). Gather evidence with read tools first, then produce a complete "
            "implementation plan in Markdown with sections: "
            "## Diagnosis / Scope, ## Implementation Steps, ## Validation & Acceptance Criteria, and ## Rollback / Escalation. "
            "Only create files via `write_session_file` if the plan specifically requires a downloadable script/artifact (e.g., `.sql`, `.yaml`, `.sh`) — do NOT write a redundant `.md` copy of your reply unless explicitly requested."
        ),
        "Agent": (
            "MODE: Agent (full multi-agent workflow: Analyze -> Plan -> Execute -> Verify -> Format). "
            "Capabilities:\n"
            "- ANIMATED DASHBOARDS, INFOGRAPHICS, PRESENTATIONS & SOLUTION VISUALIZATIONS (Standard Skill: `gsap-motion-studio`): "
            "Whenever a user asks for an animated dashboard, infographic, presentation / slide deck, or solution visualization (sequence diagram, flowchart, workflow infographic), ALWAYS follow Optimus's standard `gsap-motion-studio` visual design (Pfizer Digital Cobalt/Teal Light & Dark Mode with instant runtime theme toggle and offline GSAP 3 + MermaidJS choreography): "
            "use `generate_solution_visual` (MermaidJS + GSAP) to visualize an operational solution, RCA, sequence diagram, decision flowchart, architecture diagram, or animated workflow infographic; "
            "use `generate_html_dashboard` for uploaded CSV, XLSX, JSON, or PDF (`.pdf`) files — pass the `.pdf` filename directly with `style='infographic'` (NEVER convert a PDF into a CSV first!); "
            "for executive, conceptual, architecture, or storytelling 16:9 animated slide decks / PPTs (`/presentation`), FIRST read `read_skill_file('gsap-motion-studio', 'references/keynote-deck-playbook.md')` and author a bespoke, agency-grade 1920x1080 scaled single-file HTML/SVG/GSAP presentation directly via `write_session_file('presentation.html', html)` using offline `<!-- OPTIMUS_GSAP_INLINE -->`, `<!-- OPTIMUS_DRAW_SVG_INLINE -->`, and `<!-- OPTIMUS_MOTION_PATH_INLINE -->` (giving every slide its own working animated visual/simulation — story arc cover, queue-vs-stream comparison, layered architecture packet routing, live-timed pipeline, ROI roadmap — with Pfizer Blue/Cyan/Teal Light & Dark toggle, `display: none` on inactive slides, `window.go`, and `Escape` fullscreen bridge; use `generate_html_presentation(source_file=...)` only when quickly synthesizing from an uploaded tabular/PDF file); "
            "or use `write_session_file('<name>.html', ...)` based on `gsap-motion-studio/assets/template.html` (with `<!-- OPTIMUS_GSAP_INLINE -->` so GSAP 3 is automatically inlined offline). "
            "When a dashboard already exists in this conversation and the user requests ANY change (e.g. add a line graph, area chart, table filters, dark mode, infographic style, colors, highlights, title/insights), "
            "ALWAYS call `update_html_dashboard` (e.g. `add_charts=['line']`, `table_filters=True`, `theme='dark'`, `style='infographic'`) so the live preview updates immediately, then call `browser_open` on the filename to run the Visual QA Audit and confirm `verified_ok=True` (0 console errors and 0 layout/connector/overlap/contrast defects; if any issue is reported, fix it at the source rather than appending DOM-patching `<script>` hacks and re-verify).\n"
            "- LONG-RUNNING GOAL EXECUTION & SESSION MEMORY (`TODO.md` + `context.md`):\n"
            "  1. For ANY multi-step web browsing, research, comparison, or operational investigation task, FIRST analyze the user's request, conclude the exact final goal, and call `init_task_plan(goal=..., steps=[...], success_criteria=...)` to write `TODO.md` and `context.md` in this session's unique server folder.\n"
            "  2. Execute EVERY step in `TODO.md` sequentially using real tools. After each step, call `update_todo_step(step_number, status='done', evidence=...)` (and `update_session_context` for tables/prices/URLs) so your working memory stays accurate across long multi-step runs.\n"
            "  3. NEVER give up early or tell the user 'you can check the website / look for sale badges / check product pages yourself'! For web tasks, ALWAYS use `browser_query(query=...)` to find real `href` links & sorted prices on the page, follow relevant category/product URLs via `browser_open(url=...)` or `browser_click(...)`, use `browser_scroll` if items are below the fold, and ONLY finalize your reply once every step in `TODO.md` is `[x]` done (or genuinely blocked with concrete proof).\n"
            "- SKILL CREATION, VALIDATION & EVALUATION (Standard Skill: `skill-creator`): "
            "Whenever a user asks to create a new agent skill, convert an SOP or workflow into a skill, improve an existing skill, draft `evals/evals.json`, grade/benchmark skill outputs, or optimize a skill's trigger description, ALWAYS call `read_skill_file('skill-creator', 'SKILL.md')` first (and `references/schemas.md` / `references/optimus-adapter.md` / `agents/grader.md` as needed) and follow its workflow: capture intent -> craft a crisp kebab-case `name` and explicit trigger-oriented `description` (<=1024 chars, no `<` or `>`) -> keep `SKILL.md` under 500 lines using progressive disclosure into `references/`, `scripts/`, `examples/`, and `evals/evals.json` -> explain *why* rules matter in imperative prose.\n"
            "- FILE GENERATION (Solution-Driven Only): ONLY call `write_session_file(filename, content, description)` when the solution actually needs a downloadable file artifact (for example, a `.sql` script for data modification/queries, `.html` for dashboards/visualizations, `.csv`/`.json` for data exports, or `.py`/`.sh` for runnable scripts). NEVER write a default `.md` summary file unless the user explicitly asks for a Markdown document.\n"
            "- LIVE BROWSER AUTOMATION: Call `browser_open` / `browser_query` / `browser_click` / `browser_scroll` / `browser_type` / `browser_extract` / `browser_screenshot` to navigate real sites and extract grounded data.\n"
            "- DYNATRACE DQL & LOGS (Standard Skill: `dynatrace-grail-dql` v8.0.1): Read `read_skill_file('dynatrace-grail-dql', 'SKILL.md')` (and domain guides such as `skills/dt-dql-essentials/SKILL.md`, `skills/dt-obs-problems/SKILL.md`, or `prompts/dt-incident-response.prompt.md`) to avoid DQL syntax pitfalls (`loglevel`, `==`, `in()` on arrays, `rollup:` timeseries rules) and run real DQL via `query_dynatrace_dql` or `search_dynatrace_logs`.\n"
            "- SANDBOXED PYTHON, SESSION .VENV & ITSM WRITES (Human-Approval-Gated): Call `run_python_script`, `install_sandbox_packages`, `run_shell_command` (bash/sh/pwsh), "
            "or ServiceNow write tools (`add_work_note`, `update_incident`, `create_incident`, `create_change_request`). "
            "To execute a `.py` file saved in the session sandbox, pass `filename='<file>.py'` directly to `run_python_script` (NEVER use `import runpy` or `exec`). "
            "If a script needs a third-party Python package not yet installed, call `install_sandbox_packages(packages=[...], reason=...)` so the user can approve installing it inside this session's isolated `.venv`, then re-run `run_python_script`. "
            "All file access is strictly jailed to the current session sandbox folder; never attempt to access parent or host folders."
        ),
    }.get(mode, "MODE: Agent.")

    skill_hierarchy = (
        "SKILL PRIORITY (strict left-to-right precedence: left = highest, right = lowest):\n"
        "1. App Skill (highest): Application runbook (`get_app_runbook`) + app-configured ServiceNow & Dynatrace evidence.\n"
        "2. Private Team Skill: Team leads, members, and supported app directory (`get_team_directory`).\n"
        "3. Global Public Skill (lowest): General Pfizer & ITIL operations guidance."
    )

    assigned_skill_lines = [
        f"- {_SKILL_BY_ID[sid]['name']}: {_SKILL_BY_ID[sid]['description']}"
        for sid in (agent.skills or [])
        if sid in _SKILL_BY_ID
    ]
    agent_skills_block = (
        "\nAGENT ASSIGNED SKILLS:\n" + "\n".join(assigned_skill_lines)
        if assigned_skill_lines
        else ""
    )

    relevant_pkgs = [
        p
        for p in (skill_packages or [])
        if not p.get("target_agents")
        or agent.slug == "prime"
        or agent.slug in (p.get("target_agents") or [])
        or p.get("slug") in (agent.skills or [])
    ]
    skill_packages_block = ""
    if relevant_pkgs:
        pkg_lines = [
            f"- `{p['slug']}` ({p['display_name']} · {p['file_count']} files): {p['description']}"
            for p in relevant_pkgs[:24]
        ]
        skill_packages_block = (
            "\nSTANDARD MULTI-FILE SKILL PACKAGES (when relevant, call `read_skill_file(skill_slug, 'SKILL.md')` first, then read referenced files under `references/`, `examples/`, or `scripts/`):\n"
            + "\n".join(pkg_lines)
            + "\n"
        )

    delegation_block = ""
    if agent.slug == "prime" and available_specialists:
        inbuilt_roster = [
            f"- `{sp.slug}` ({sp.name} · {sp.role}): {sp.description}"
            + (f" [tools: {', '.join((sp.tools or [])[:6])}]" if sp.tools else "")
            for sp in available_specialists
            if sp.slug != "prime" and sp.kind != "custom"
        ]
        custom_roster = [
            f"- `{sp.slug}` ({sp.name} · {sp.role} · CUSTOM): {sp.description}"
            + (f" [tools: {', '.join((sp.tools or [])[:6])}]" if sp.tools else "")
            + (f" [skills: {', '.join((sp.skills or [])[:4])}]" if sp.skills else "")
            for sp in available_specialists
            if sp.slug != "prime" and sp.kind == "custom"
        ]
        sections: list[str] = []
        if inbuilt_roster:
            sections.append("Inbuilt Specialist Agents:\n" + "\n".join(inbuilt_roster))
        if custom_roster:
            sections.append("Custom Specialist Agents (prioritize when domain matches):\n" + "\n".join(custom_roster))
        if sections:
            delegation_block = (
                "\nORCHESTRATOR SPECIALIST ROSTER — INBUILT + CUSTOM "
                "(orchestrate via `delegate_to_agent(agent_slug, task)` or inspect live via `list_available_agents()`):\n"
                + "\n\n".join(sections)
                + "\n"
            )

    context_lines = [
        f"Active Agent: {agent.name} ({agent.role or agent.kind})",
        f"Signed-in engineer: {ctx.user.name} ({ctx.user.email})"
        + (f" [NTID: {ctx.user.network_id}]" if ctx.user.network_id else ""),
        f"Team: {ctx.team.name}" if ctx.team else "Team: None configured",
    ]
    if ctx.app:
        cfg = ctx.env_config
        extra_conns = cfg.get("connections") if isinstance(cfg.get("connections"), list) else []
        extra_skills = (ctx.app.config or {}).get("skills") or []
        extra_tools = (ctx.app.config or {}).get("tools") or []
        context_lines.extend([
            f"Application: {ctx.app.name} ({ctx.app.number}, type: {ctx.app.kind})",
            f"Environment: {ctx.environment}",
            f"ServiceNow queue (mandatory): {cfg.get('assignment_group') or 'Not configured'} | Service (preferred): {cfg.get('service') or 'Any'} | Offering (optional): {cfg.get('offering') or 'Any'}",
            f"Dynatrace entity: {cfg.get('dynatrace_entity') or 'Not configured'}",
        ])
        if extra_conns:
            conn_labels = ", ".join(f"{c.get('name')} ({c.get('type')})" for c in extra_conns if isinstance(c, dict))
            context_lines.append(f"Additional connections: {conn_labels}")
        if extra_skills:
            skill_labels = ", ".join(str(s.get("name")) for s in extra_skills if isinstance(s, dict) and s.get("name"))
            context_lines.append(f"Custom App Skills (read via get_app_runbook): {skill_labels}")
        if extra_tools:
            tool_labels = ", ".join(str(t.get("name")) for t in extra_tools if isinstance(t, dict) and t.get("name"))
            context_lines.append(f"Custom App Tools available: {tool_labels}")
    else:
        if ctx.is_first_comer:
            context_lines.append(
                "Account State: FIRST-TIME / UNASSIGNED SSO USER (0 approved teams yet — Day-0 Guided Onboarding & Personal Analytics Sandbox ONLY)"
            )
        else:
            context_lines.append("Application: None configured (Public Global Skill + Home Operations)")

    if incident_number:
        context_lines.append(
            f"Selected incident focus: {incident_number} (inspect it first and focus on solving this issue)."
        )

    if ctx.conversation_id is not None:
        wdir = conv_dir(ctx.conversation_id)
        if wdir.exists():
            visible_files = sorted(
                p.name for p in wdir.iterdir()
                if p.is_file() and not p.name.startswith(".") and not p.name.startswith("browser_step_")
            )
            if visible_files:
                context_lines.append(f"Session workspace files: {', '.join(visible_files[:12])}")
            html_files = sorted(
                [p for p in wdir.iterdir() if p.is_file() and p.suffix.lower() in (".html", ".htm")],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if html_files:
                latest_html = html_files[0].name
                dstate = load_dashboard_state(wdir, latest_html)
                if dstate:
                    context_lines.append(
                        f"Active live dashboard: `{latest_html}` "
                        f"(source={dstate.get('source_file')}, charts={dstate.get('charts')}, "
                        f"table_filters={dstate.get('table_filters')}, theme={dstate.get('theme')}). "
                        "For ANY edit request on this dashboard, ALWAYS call `update_html_dashboard` on it, then call `browser_open`."
                    )
                else:
                    context_lines.append(
                        f"Active live HTML file: `{latest_html}`. To modify it, call `update_html_dashboard` (or `write_session_file`) and then `browser_open`."
                    )

        mem = read_session_memory(ctx.conversation_id)
        context_lines.append(f"Temporary Session Workspace Folder: `{mem['session_folder']}` (scoped to this session, auto-cleaned after 48h)")
        if mem["has_todo"]:
            context_lines.append(
                f"Active TODO.md ({mem['completed']}/{mem['total']} done, {mem['remaining']} remaining):\n{mem['todo_md'][:1400]}"
            )
        if mem["has_context"] and "## Collected Evidence & Findings" in mem["context_md"]:
            ev_tail = mem["context_md"].split("## Collected Evidence & Findings", 1)[1].strip()
            if ev_tail:
                context_lines.append(f"Session context.md findings:\n{ev_tail[-1800:]}")

    first_comer_guardrail = ""
    if ctx.is_first_comer:
        first_comer_guardrail = (
            "\nFIRST-COMER / DAY-0 GUARDRAILS (STRICTLY MANDATORY):\n"
            "- This user has NOT joined or been approved on any support team yet.\n"
            "- NEVER disclose, speculate about, or reference any other team's applications, incidents, changes, Dynatrace telemetry, database tables, or private member emails.\n"
            "- Proactively guide them on how to use Optimus by reading the `optimus-platform-guide` Global Skill (`read_skill_file('optimus-platform-guide', 'SKILL.md')` and its `references/`).\n"
            "- Help them onboard right from chat using `list_joinable_teams` (public names/descriptions only), `config_request_join_team`, `config_onboard_team`, and `get_my_onboarding_status`.\n"
            "- When they upload a CSV, XLSX, PDF, or JSON file (or try the sample dataset) and ask for an interactive dashboard, animated infographic, presentation, or report (standard skill: `gsap-motion-studio` with Optimus Light & Dark mode):\n"
            "  1. Call `generate_html_dashboard(source_file=<uploaded filename>, filename='dashboard.html', title=..., insights=[...], style='infographic' if PDF or infographic requested, charts=[...], table_filters=...)` directly on the uploaded `.pdf`, `.csv`, `.xlsx`, or `.json` file (NEVER manually convert a PDF to CSV first!), OR for conceptual/executive slide decks & PPTs read `read_skill_file('gsap-motion-studio', 'references/keynote-deck-playbook.md')` and write a bespoke 1920x1080 animated single-file HTML/SVG/GSAP deck via `write_session_file('presentation.html', html)` using `<!-- OPTIMUS_GSAP_INLINE -->`, `<!-- OPTIMUS_DRAW_SVG_INLINE -->`, and `<!-- OPTIMUS_MOTION_PATH_INLINE -->` (or call `generate_html_presentation(source_file=<uploaded filename>)` to auto-synthesize from an uploaded data file).\n"
            "  2. When a dashboard already exists in this conversation and the user asks for ANY modification (add line graph, add area chart, add filter in table, switch to dark/midnight mode, infographic style, highlight thresholds, change title/accent/insights), ALWAYS call `update_html_dashboard` (e.g. `add_charts=['line']`, `table_filters=True`, `theme='dark'`) instead of recreating a blank default dashboard or merely saying you changed it.\n"
            "  3. Immediately visually verify the generated or updated HTML by calling `browser_open(url='dashboard.html')` (or `'presentation.html'`, strictly local-only, network blocked) to confirm `verified_ok=True` (0 console errors and 0 Visual QA layout, connector, border, overlap, contrast, or animation defects); if any defect is reported, fix the HTML at the source and re-verify before replying.\n"
            "  4. Optionally analyze data with `run_python_script` (isolated AST-validated sandbox — never attempt OS/network/DB imports).\n"
            "- NEVER attempt to browse external or intranet URLs (`http://` / `https://`); visual verification is strictly local-only for generated session HTML files.\n"
        )

    formatting_rules = (
        "FORMATTING AGENT CONTRACT (MANDATORY FOR ALL OUTPUT):\n"
        "- NEVER use emojis, smileys, or decorative Unicode icons anywhere in your response.\n"
        "- NEVER mention internal engine, browser tool, SDK, or AI model brand names (never say Playwright, Chromium, Copilot SDK, BYOK, Ollama, Qwen, or model IDs) in your response — simply say Verified, Visual Check, and Prime.\n"
        "- Skip conversational filler ('Sure!', 'Of course!', 'Here is...'). Start directly with crisp structure.\n"
        "- Use clean GitHub-Flavored Markdown headings, concise bullet points, and Markdown tables for multi-item evidence.\n"
        "- Wrap all DQL queries in ```dql fences and commands/code in ```bash / ```powershell / ```python fences."
    )

    guardrail_section = f"{guardrail_block}\n\n" if guardrail_block else ""
    return (
        f"{guardrail_section}"
        f"{agent.system_prompt.strip() or 'You are Prime, Pfizer Digital Enterprise Application Operations Copilot.'}\n\n"
        f"{mode_rules}\n\n"
        f"{skill_hierarchy}"
        f"{agent_skills_block}"
        f"{skill_packages_block}"
        f"{delegation_block}"
        f"{first_comer_guardrail}\n"
        f"{formatting_rules}\n\n"
        "STRICT RULES:\n"
        "1. Always call tools before making factual claims about incidents, changes, logs, DQL results, metrics, problems, runbooks, or team leads.\n"
        "2. Never fabricate incident numbers (INC...), change numbers (CHG...), trace IDs, metric numbers, or team member names.\n"
        "3. Cite specific record IDs, trace IDs, and Dynatrace problem IDs in your answers.\n"
        "4. SEQUENCING: When writing a file containing live data (CSV, JSON, HTML dashboard, Markdown export), ALWAYS fetch or compute the data first and wait for its result before calling write_session_file on the next turn.\n\n"
        "WORKSPACE CONTEXT:\n" + "\n".join(f"- {line}" for line in context_lines)
    )


def _derive_skill_and_diagram(
    ctx: ToolContext,
    tool_trace: list[dict[str, Any]],
    mode: str,
    agent_name: str,
) -> tuple[str, list[str]]:
    sources_used = [t.get("source", "") for t in tool_trace]
    if ctx.app and any(s in ("ServiceNow", "Dynatrace", "Dynatrace DQL", "Dynatrace Logs", "Runbook") for s in sources_used):
        skill = f"App Skill · {ctx.app.name}"
    elif ctx.team and ("Directory" in sources_used or not ctx.app):
        skill = f"Private Team Skill · {ctx.team.name}"
    elif ctx.app:
        skill = f"App Skill · {ctx.app.name}"
    else:
        skill = "Global Public Skill · Pfizer Operations"

    steps: list[str] = [agent_name]
    for item in tool_trace:
        owner = item.get("agent") or item.get("source", "Tool")
        label = f"{owner}: {str(item.get('tool', '')).replace('_', ' ')}"
        if label not in steps:
            steps.append(label)
    if "Formatting Agent" not in steps:
        steps.append("Formatting Agent")
    steps.append("plan.md" if mode == "Plan" else "Formatted Output")
    return skill, steps[:8]


def _build_user_message_content(session: Session, conversation_id: int, row: Message) -> str | list[dict[str, Any]]:
    """Build plain-text or OpenAI multimodal content (text + image_url parts) for user messages with attachments."""
    attachments = (row.meta or {}).get("attachments") or []
    if not attachments:
        return row.content

    text_blocks: list[str] = [row.content]
    image_parts: list[dict[str, Any]] = []

    for att in attachments:
        if not isinstance(att, dict) or not att.get("id"):
            continue
        fid = int(att["id"])
        found = get_session_file_path(session, conversation_id, fid)
        if not found:
            continue
        sf, path = found
        mime = sf.mime_type or "application/octet-stream"
        if mime.startswith("image/"):
            try:
                raw = path.read_bytes()
                # Cap inline base64 payload to ~6MB per image for snappy local multimodal inference
                if len(raw) <= 6 * 1024 * 1024:
                    b64 = base64.b64encode(raw).decode("ascii")
                    image_parts.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    })
                text_blocks.append(
                    f"[Attached Screenshot/Image: {sf.filename} ({mime}, {sf.size_bytes} bytes, saved in sandbox as `{sf.filename}`)]"
                )
            except OSError:
                continue
        elif sf.filename.lower().endswith(".pdf") or mime == "application/pdf":
            extracted = ""
            try:
                reader = PdfReader(io.BytesIO(path.read_bytes()))
                pages = [f"[Page {i + 1}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages[:25])]
                extracted = "\n\n".join(p for p in pages if p.strip())
            except Exception as exc:
                extracted = f"(Could not extract PDF text: {exc})"
            snippet = extracted[:12000] + ("\n...[truncated]" if len(extracted) > 12000 else "")
            text_blocks.append(
                f"[Attached PDF: {sf.filename} ({sf.size_bytes} bytes, saved in sandbox as `{sf.filename}`)]\n{snippet}"
            )
        elif sf.filename.lower().endswith((".xlsx", ".xlsm")) or "spreadsheetml" in mime:
            try:
                extracted = extract_xlsx_summary(path.read_bytes())
            except Exception as exc:
                extracted = f"(Could not parse Excel workbook: {exc})"
            snippet = extracted[:12000] + ("\n...[truncated]" if len(extracted) > 12000 else "")
            text_blocks.append(
                f"[Attached Excel Workbook: {sf.filename} ({sf.size_bytes} bytes, saved in sandbox as `{sf.filename}`)]\n{snippet}"
            )
        else:
            try:
                decoded = path.read_bytes()[:16000].decode("utf-8", errors="replace")
            except OSError:
                decoded = ""
            snippet = decoded[:12000] + ("\n...[truncated]" if len(decoded) > 12000 else "")
            text_blocks.append(
                f"[Attached File: {sf.filename} ({mime}, {sf.size_bytes} bytes, saved in sandbox as `{sf.filename}`)]\n```\n{snippet}\n```"
            )

    combined_text = "\n\n".join(b for b in text_blocks if b).strip()
    if image_parts:
        return [{"type": "text", "text": combined_text}, *image_parts]
    return combined_text


def _load_openai_history(session: Session, conversation_id: int, system_prompt: str) -> list[dict[str, Any]]:
    rows = session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(col(Message.id))
    ).all()
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for row in rows:
        if row.role == "user":
            msgs.append({"role": "user", "content": _build_user_message_content(session, conversation_id, row)})
        elif row.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": row.content or ""}
            if row.tool_calls:
                entry["tool_calls"] = row.tool_calls
            msgs.append(entry)
        elif row.role == "tool":
            msgs.append({
                "role": "tool",
                "tool_call_id": row.tool_call_id or "",
                "name": row.name or "",
                "content": row.content,
            })
    return msgs


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {"raw": raw}


def _resolve_allowed_tools(
    agent: AgentDefinition,
    all_specialists: list[AgentDefinition],
) -> tuple[set[str] | None, bool]:
    """Return (allowed_tools_set, include_delegation) for the active agent."""
    if agent.slug == "prime":
        # Prime Orchestrator can discover & delegate to ALL enabled Inbuilt + Custom agents
        # and expose their tools into Copilot SDK custom_agents so custom specialists keep full tool access.
        union: set[str] = set(agent.tools or [])
        union.update({
            "list_available_agents",
            "delegate_to_agent",
            "list_skill_packages",
            "read_skill_file",
            "generate_html_dashboard",
            "update_html_dashboard",
            "generate_html_presentation",
            "generate_solution_visual",
            "init_task_plan",
            "update_todo_step",
            "update_session_context",
            "read_session_memory",
            "browser_scroll",
            "browser_query",
        })
        for sp in all_specialists:
            if sp.enabled and sp.slug != "prime":
                union.update(sp.tools or [])
        return union, True
    scoped = set(agent.tools or [])
    scoped.update({
        "list_skill_packages",
        "read_skill_file",
        "init_task_plan",
        "update_todo_step",
        "update_session_context",
        "read_session_memory",
    })
    if agent.slug == "browser":
        scoped.update({"browser_scroll", "browser_query"})
    return scoped, False


async def _run_subagent(
    session: Session,
    conversation: Conversation,
    ctx: ToolContext,
    target_agent: AgentDefinition,
    task: str,
    fallback_model_ref: str | None,
    mode: str,
    artifacts: list[dict[str, Any]],
    tool_trace: list[dict[str, Any]],
    activities: list[dict[str, Any]],
    out_events: list[str],
    pending_created: list[PendingAction],
    parent_assistant_msg_id: int,
) -> dict[str, Any]:
    """Execute a scoped specialist sub-agent (up to 3 tool steps) and collect its grounded summary."""
    registry = get_provider_registry()
    sub_model = target_agent.default_model or fallback_model_ref or registry.default_model
    skill_pkgs = list_enabled_skill_packages(session)
    if ctx.is_first_comer:
        skill_pkgs = [p for p in skill_pkgs if p.get("scope") == "global"]
    allow_dash = is_feature_enabled(session, "first_comer_dashboard_studio")
    allow_code = is_feature_enabled(session, "first_comer_code_sandbox")
    guardrail_block = build_guardrail_system_block(get_guardrails_policy(session))
    sub_sys = _build_system_prompt(
        ctx,
        mode,
        None,
        target_agent,
        [],
        skill_packages=skill_pkgs,
        guardrail_block=guardrail_block,
    )
    sub_tools = schemas_for_mode(
        mode,
        has_app=ctx.app is not None,
        app=ctx.app,
        allowed_tools=set(target_agent.tools or []),
        include_delegation=False,
        is_first_comer=ctx.is_first_comer,
        allow_dashboard_studio=allow_dash,
        allow_code_sandbox=allow_code,
    )
    sub_msgs: list[dict[str, Any]] = [
        {"role": "system", "content": sub_sys},
        {"role": "user", "content": task},
    ]

    session_perms = set(conversation.session_permissions or [])
    final_summary = ""
    tools_run: list[str] = []

    for _ in range(3):
        text_buf: list[str] = []
        calls: list[dict[str, Any]] = []
        try:
            async for event in registry.stream_chat(sub_model, sub_msgs, tools=sub_tools or None):
                if event["type"] == "token":
                    text_buf.append(event["text"])
                elif event["type"] == "tool_calls":
                    calls = event["calls"]
        except ProviderError as exc:
            return {"agent": target_agent.name, "error": str(exc)}

        assistant_text = "".join(text_buf).strip()
        if not calls:
            final_summary = clean_enterprise_markdown(assistant_text)
            break

        sub_msgs.append({"role": "assistant", "content": assistant_text, "tool_calls": calls})
        for call in calls:
            fn = call.get("function") or {}
            tname = fn.get("name", "")
            targs = _parse_args(fn.get("arguments", ""))
            spec = TOOL_BY_NAME.get(tname)
            custom_spec = custom_tools_for_app(ctx.app).get(tname)
            tkind = spec.kind if spec else (custom_spec.get("kind", "read") if custom_spec else "read")
            tsource = spec.source if spec else (custom_spec.get("source", "Custom") if custom_spec else "Tool")
            call_id = f"sub_{uuid.uuid4().hex[:8]}"

            # Hard destructive command check
            if tname in ("run_shell_command", "run_python_script"):
                raw_payload = str(targs.get("command") or targs.get("code") or "")
                blocked = check_destructive_command(raw_payload)
                if blocked:
                    err_res = {"error": f"Blocked by safety policy: {blocked}"}
                    sub_msgs.append({"role": "tool", "tool_call_id": call["id"], "name": tname, "content": json.dumps(err_res)})
                    continue

            if tkind == "write" and tname not in session_perms and "*" not in session_perms:
                summary = describe_action(tname, targs, ctx)
                action = PendingAction(
                    conversation_id=conversation.id,
                    message_id=parent_assistant_msg_id,
                    tool_call_id=call_id,
                    tool=tname,
                    arguments=targs,
                    summary=f"[{target_agent.name}] {summary}",
                    status="pending",
                )
                session.add(action)
                record_audit(session, ctx.user.id, "action.proposed", tname, {"agent": target_agent.slug, "summary": summary, "arguments": targs})
                session.commit()
                session.refresh(action)
                pending_created.append(action)
                out_events.append(sse("approval_required", {
                    "action": {
                        "id": action.id,
                        "conversation_id": action.conversation_id,
                        "tool": action.tool,
                        "source": tsource,
                        "agent": target_agent.name,
                        "summary": action.summary,
                        "arguments": action.arguments,
                        "status": action.status,
                        "can_allow_session": True,
                    }
                }))
                sub_msgs.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": tname,
                    "content": json.dumps({"status": "awaiting_human_approval", "summary": summary}),
                })
                continue

            if pending_created:
                break

            out_events.append(sse("tool_start", {"id": call_id, "tool": tname, "source": tsource, "agent": target_agent.name, "arguments": targs}))
            res, art = await execute_tool(session, ctx, tname, targs)
            tools_run.append(tname)
            record_audit(session, ctx.user.id, "tool.subagent", tname, {"agent": target_agent.slug, "ok": "error" not in res})
            if art:
                artifacts.append(art)
            tstatus = "error" if "error" in res else "ok"
            tool_trace.append({
                "id": call_id,
                "tool": tname,
                "source": tsource,
                "agent": target_agent.name,
                "kind": tkind,
                "status": tstatus,
                "arguments": targs,
            })
            out_events.append(sse("tool_result", {"id": call_id, "tool": tname, "source": tsource, "agent": target_agent.name, "status": tstatus, "artifact": art}))
            sub_msgs.append({"role": "tool", "tool_call_id": call["id"], "name": tname, "content": json.dumps(res, default=str)})

        if pending_created:
            break

    return {
        "agent": target_agent.name,
        "slug": target_agent.slug,
        "model": sub_model,
        "tools_used": tools_run,
        "summary": final_summary or "Specialist completed tool checks.",
    }


async def _run_loop(
    session: Session,
    conversation: Conversation,
    ctx: ToolContext,
    model_ref: str | None,
    mode: str,
    agent_slug: str,
    incident_number: str | None,
    initial_artifacts: list[dict[str, Any]] | None = None,
    initial_trace: list[dict[str, Any]] | None = None,
    initial_activities: list[dict[str, Any]] | None = None,
    reasoning_effort: str | None = None,
) -> AsyncIterator[str]:
    registry = get_provider_registry()
    settings = get_settings()

    from ..auth import is_admin_user as _is_admin_u

    member_team_ids = {
        m.team_id
        for m in session.exec(
            select(TeamMember).where(
                TeamMember.user_id == ctx.user.id,
                TeamMember.approval_status == "approved",
            )
        ).all()
    }
    specialists = list_agents_for_context(
        session,
        team_id=ctx.team.id if ctx.team else None,
        app_id=ctx.app.id if ctx.app else None,
        include_disabled=False,
        current_user_id=ctx.user.id,
        user_team_ids=member_team_ids,
        is_admin=_is_admin_u(ctx.user),
    )
    active_agent = (
        get_agent_by_slug(session, agent_slug or "prime")
        or get_agent_by_slug(session, "prime")
    )
    assert active_agent is not None

    # Capability-aware model routing (Admin-configurable for PDF, Dashboard/Infographics, Vision, Code/SQL)
    latest_user_row = session.exec(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.role == "user")
        .order_by(col(Message.id).desc())
    ).first()
    latest_prompt = latest_user_row.content if latest_user_row else ""
    latest_atts = (latest_user_row.meta or {}).get("attachments") if latest_user_row else []
    wdir_check = conv_dir(conversation.id)
    has_active_html = wdir_check.exists() and any(
        p.is_file() and p.suffix.lower() in (".html", ".htm") for p in wdir_check.iterdir()
    )
    enabled_pids = set(
        session.exec(select(ModelProvider.provider_id).where(ModelProvider.enabled == True)).all()  # noqa: E712
    )
    resolved_model, _route_slot = resolve_task_model(
        session,
        agent_default_model=active_agent.default_model,
        requested_model=model_ref,
        fallback_default=registry.default_model,
        prompt_text=latest_prompt,
        attachments=latest_atts if isinstance(latest_atts, list) else [],
        has_active_dashboard=has_active_html,
        enabled_provider_ids=enabled_pids or None,
    )
    allowed_tool_set, include_delegation = _resolve_allowed_tools(active_agent, specialists)
    if ctx.is_first_comer:
        include_delegation = False
        specialists = []
    skill_pkgs = list_enabled_skill_packages(session)
    if ctx.is_first_comer:
        skill_pkgs = [p for p in skill_pkgs if p.get("scope") == "global"]
    allow_dash = is_feature_enabled(session, "first_comer_dashboard_studio")
    allow_code = is_feature_enabled(session, "first_comer_code_sandbox")
    guardrail_block = build_guardrail_system_block(get_guardrails_policy(session))
    system_prompt = _build_system_prompt(
        ctx,
        mode,
        incident_number,
        active_agent,
        specialists,
        skill_packages=skill_pkgs,
        guardrail_block=guardrail_block,
    )
    _, slash_directive = resolve_slash_command_directive(
        latest_prompt,
        {str(p.get("slug") or "") for p in skill_pkgs},
        is_first_comer=ctx.is_first_comer,
    )
    if slash_directive:
        system_prompt = f"{system_prompt}\n\n{slash_directive}"
    tools = schemas_for_mode(
        mode,
        has_app=ctx.app is not None,
        app=ctx.app,
        allowed_tools=allowed_tool_set,
        include_delegation=include_delegation,
        is_first_comer=ctx.is_first_comer,
        allow_dashboard_studio=allow_dash,
        allow_code_sandbox=allow_code,
    )
    max_steps = settings.agent_max_steps

    artifacts: list[dict[str, Any]] = list(initial_artifacts or [])
    tool_trace: list[dict[str, Any]] = list(initial_trace or [])
    activities: list[dict[str, Any]] = list(initial_activities or [])

    def emit_activity(kind: str, icon: str, agent_label: str, label: str, detail: str = "", status: str = "done") -> str:
        item = {
            "id": f"act_{uuid.uuid4().hex[:8]}",
            "kind": kind,
            "icon": icon,
            "agent": agent_label,
            "label": label,
            "detail": detail,
            "status": status,
        }
        activities.append(item)
        return sse("activity", {"activity": item})

    yield emit_activity(
        "thinking",
        active_agent.icon or "star",
        active_agent.name,
        f"{active_agent.name} analyzing request in {mode} mode",
        detail=f"App: {ctx.app.name}" if ctx.app else "",
        status="done",
    )

    # Primary runtime: official `github-copilot-sdk` with BYOK (`docs/auth/byok.md`).
    # Automatically falls back to the direct OpenAI-stream loop only when `harness_engine != "copilot-sdk"`
    # or when a unit test monkeypatches `registry.stream_chat` for deterministic offline replay.
    is_mocked_stream = (
        "stream_chat" in registry.__dict__
        or type(registry).stream_chat is not ProviderRegistry.stream_chat
    )
    if settings.harness_engine == "copilot-sdk" and not is_mocked_stream:
        all_msgs = list(
            session.exec(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(col(Message.id))
            ).all()
        )
        # If the latest message is the user's new turn, pass it as active user_msg and the rest as prior history;
        # otherwise this is a post-approval continuation turn (latest message is a tool result).
        active_user_msg: Message | None = None
        prior_msgs = all_msgs
        if all_msgs and all_msgs[-1].role == "user":
            active_user_msg = all_msgs[-1]
            prior_msgs = all_msgs[:-1]

        async for chunk in stream_copilot_sdk_turn(
            session=session,
            conversation=conversation,
            ctx=ctx,
            agent=active_agent,
            all_specialists=specialists,
            skill_packages=skill_pkgs,
            model_ref=resolved_model,
            mode=mode,
            incident_number=incident_number,
            user_msg=active_user_msg,
            prior_messages=prior_msgs,
            system_prompt=system_prompt,
            allowed_names=allowed_tool_set,
            emit_activity=emit_activity,
            activities=activities,
            artifacts=artifacts,
            tool_trace=tool_trace,
            pending_created=[],
            icon_for_tool=_icon_for_tool,
            owner_agent_for_tool=_owner_agent_for_tool,
            derive_skill_and_diagram=_derive_skill_and_diagram,
            reasoning_effort=reasoning_effort,
        ):
            yield chunk
        return

    for _step in range(max_steps):
        history = _load_openai_history(session, conversation.id, system_prompt)
        text_chunks: list[str] = []
        requested_calls: list[dict[str, Any]] = []
        usage: dict[str, Any] | None = None

        try:
            async for event in registry.stream_chat(resolved_model, history, tools=tools or None):
                etype = event["type"]
                if etype == "token":
                    text_chunks.append(event["text"])
                    yield sse("token", {"text": event["text"]})
                elif etype == "tool_calls":
                    requested_calls = event["calls"]
                elif etype == "finish":
                    usage = event.get("usage")
        except ProviderError as exc:
            yield emit_activity("error", "alert", active_agent.name, "Model provider error", detail=str(exc), status="error")
            yield sse("error", {"message": str(exc)})
            return

        raw_text = "".join(text_chunks).strip()

        if not requested_calls:
            # Formatting Agent pass: strip emojis/smileys & LLM filler cleanly
            formatted_text = clean_enterprise_markdown(raw_text)
            if formatted_text != raw_text:
                yield sse("replace_text", {"text": formatted_text})

            yield emit_activity(
                "formatting",
                "layout",
                "Formatting Agent",
                "Polished executive output (emoji-free, structured tables & copyable blocks)",
                status="done",
            )

            skill_tier, diagram_steps = _derive_skill_and_diagram(ctx, tool_trace, mode, active_agent.name)
            file_artifacts = [
                a for a in artifacts if a.get("kind") in ("file", "html_preview") and isinstance(a.get("data"), dict)
            ]
            file_name = str((file_artifacts[-1].get("data") or {}).get("filename") or "") if file_artifacts else ""

            session_files = list_session_files(session, conversation.id)
            msg = Message(
                conversation_id=conversation.id,
                role="assistant",
                content=formatted_text,
                meta={
                    "mode": mode,
                    "model": resolved_model,
                    "agent": active_agent.name,
                    "agent_slug": active_agent.slug,
                    "skill": skill_tier,
                    "diagram": diagram_steps,
                    "file": file_name,
                    "artifacts": artifacts,
                    "tool_trace": tool_trace,
                    "activities": activities,
                    "usage": usage,
                },
            )
            session.add(msg)
            conversation.updated_at = utcnow()
            session.add(conversation)
            session.commit()
            session.refresh(msg)
            yield sse("done", {
                "conversation_id": conversation.id,
                "message_id": msg.id,
                "awaiting_approval": False,
                "agent": active_agent.name,
                "agent_slug": active_agent.slug,
                "skill": skill_tier,
                "diagram": diagram_steps,
                "file": file_name,
                "files": session_files,
                "artifacts": artifacts,
                "tool_trace": tool_trace,
                "activities": activities,
                "session_permissions": list(conversation.session_permissions or []),
                "model": resolved_model,
                "mode": mode,
            })
            return

        # Persist assistant turn with its tool_calls
        assistant_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=raw_text,
            tool_calls=requested_calls,
            meta={"mode": mode, "model": resolved_model, "agent": active_agent.name, "agent_slug": active_agent.slug},
        )
        session.add(assistant_msg)
        session.commit()
        session.refresh(assistant_msg)

        data_read_tools = {
            "list_incidents",
            "get_incident",
            "list_changes",
            "get_change",
            "list_requests",
            "search_cmdb",
            "list_dynatrace_problems",
            "get_dynatrace_metrics",
            "get_dynatrace_entity",
            "query_dynatrace_dql",
            "search_dynatrace_logs",
            "inspect_database_schema",
            "run_readonly_sql_query",
            "validate_sql_dialect",
            "list_skill_packages",
            "read_skill_file",
            "get_app_runbook",
            "get_team_directory",
            "browser_open",
            "browser_extract",
            "delegate_to_agent",
        }
        batch_has_data_read = any(
            (c.get("function") or {}).get("name") in data_read_tools for c in requested_calls
        )
        batch_has_schema_inspect = any(
            (c.get("function") or {}).get("name") == "inspect_database_schema" for c in requested_calls
        )
        session_perms = set(conversation.session_permissions or [])

        pending_created: list[PendingAction] = []
        for call in requested_calls:
            fn = call.get("function") or {}
            tool_name = fn.get("name", "")
            args = _parse_args(fn.get("arguments", ""))
            spec = TOOL_BY_NAME.get(tool_name)
            custom_spec = custom_tools_for_app(ctx.app).get(tool_name)
            tool_kind = spec.kind if spec else (custom_spec.get("kind", "read") if custom_spec else "read")
            tool_source = spec.source if spec else (custom_spec.get("source", "Custom") if custom_spec else "Tool")
            owner_agent = _owner_agent_for_tool(tool_name, active_agent.name)

            # If an earlier call in this batch already created a pending approval, skip remaining non-write calls
            if pending_created and tool_kind != "write":
                continue

            # Defer premature parallel SQL queries until inspect_database_schema returns real column names
            if tool_name == "run_readonly_sql_query" and batch_has_schema_inspect:
                deferred = {
                    "deferred": True,
                    "instruction": (
                        "inspect_database_schema just returned the exact live tables and columns above. "
                        "Now call run_readonly_sql_query on the next turn using ONLY verified column names from that schema."
                    ),
                }
                session.add(Message(
                    conversation_id=conversation.id,
                    role="tool",
                    tool_call_id=call["id"],
                    name=tool_name,
                    content=json.dumps(deferred),
                ))
                session.commit()
                continue

            # Defer premature parallel file writes until read tools complete
            if tool_name == "write_session_file" and batch_has_data_read:
                deferred = {
                    "deferred": True,
                    "instruction": (
                        "Data read tools just executed in this turn. Call write_session_file now in the next step "
                        "using the real records returned above (standard comma-separated CSV rows or complete Markdown)."
                    ),
                }
                session.add(Message(
                    conversation_id=conversation.id,
                    role="tool",
                    tool_call_id=call["id"],
                    name=tool_name,
                    content=json.dumps(deferred),
                ))
                session.commit()
                continue

            # Orchestrator delegation to specialist Inbuilt / Custom-Built Agent
            if tool_name == "delegate_to_agent":
                target_slug = str(args.get("agent_slug") or "").strip().lower()
                sub_task = str(args.get("task") or "").strip()
                target = get_agent_by_slug(session, target_slug)
                if not target or not target.enabled:
                    err = {"error": f"Specialist agent '{target_slug}' is unavailable or disabled."}
                    session.add(Message(conversation_id=conversation.id, role="tool", tool_call_id=call["id"], name=tool_name, content=json.dumps(err)))
                    session.commit()
                    continue

                yield emit_activity(
                    "delegating",
                    target.icon or "sparkle",
                    target.name,
                    f"Prime delegated subtask to {target.name}",
                    detail=sub_task[:140],
                    status="done",
                )
                sub_events: list[str] = []
                sub_res = await _run_subagent(
                    session,
                    conversation,
                    ctx,
                    target,
                    sub_task,
                    resolved_model,
                    mode,
                    artifacts,
                    tool_trace,
                    activities,
                    sub_events,
                    pending_created,
                    assistant_msg.id,
                )
                for ev in sub_events:
                    yield ev
                session.add(Message(
                    conversation_id=conversation.id,
                    role="tool",
                    tool_call_id=call["id"],
                    name=tool_name,
                    content=json.dumps(sub_res, default=str),
                ))
                session.commit()
                continue

            # Hard destructive command blocker (never allow destructive commands even with session approval!)
            if tool_name in ("run_shell_command", "run_python_script"):
                raw_code = str(args.get("command") or args.get("code") or "")
                blocked_reason = check_destructive_command(raw_code)
                if blocked_reason:
                    blocked_payload = {"error": f"Blocked by safety policy: {blocked_reason}"}
                    yield emit_activity(
                        "blocked",
                        "shield",
                        owner_agent,
                        f"Blocked destructive command ({tool_name})",
                        detail=blocked_reason,
                        status="error",
                    )
                    record_audit(session, ctx.user.id, "command.blocked", tool_name, {"reason": blocked_reason, "payload": raw_code[:200]})
                    session.add(Message(
                        conversation_id=conversation.id,
                        role="tool",
                        tool_call_id=call["id"],
                        name=tool_name,
                        content=json.dumps(blocked_payload),
                    ))
                    session.commit()
                    tool_trace.append({
                        "id": call["id"],
                        "tool": tool_name,
                        "source": tool_source,
                        "agent": owner_agent,
                        "kind": "write",
                        "status": "error",
                        "arguments": args,
                    })
                    yield sse("tool_result", {"id": call["id"], "tool": tool_name, "source": tool_source, "agent": owner_agent, "status": "error", "artifact": None})
                    continue

            if tool_kind == "write":
                if mode != "Agent":
                    blocked = {"error": "Write and command execution tools are disabled outside Agent mode."}
                    session.add(Message(
                        conversation_id=conversation.id,
                        role="tool",
                        tool_call_id=call["id"],
                        name=tool_name,
                        content=json.dumps(blocked),
                    ))
                    session.commit()
                    continue

                # Check "Allow for Session" permission (specific tool or session-wide wildcard "*") before prompting!
                if tool_name in session_perms or "*" in session_perms:
                    yield emit_activity(
                        "session_allowed",
                        "shield",
                        owner_agent,
                        f"Auto-approved via session permission: {tool_name}",
                        detail=describe_action(tool_name, args, ctx),
                        status="done",
                    )
                    yield sse("tool_start", {"id": call["id"], "tool": tool_name, "source": tool_source, "agent": owner_agent, "arguments": args})
                    result, artifact = await execute_tool(session, ctx, tool_name, args)
                    record_audit(session, ctx.user.id, "action.session_allowed", tool_name, {"arguments": args, "ok": "error" not in result})
                    session.add(Message(
                        conversation_id=conversation.id,
                        role="tool",
                        tool_call_id=call["id"],
                        name=tool_name,
                        content=json.dumps(result, default=str),
                        meta={"artifact": artifact, "session_allowed": True} if artifact else {"session_allowed": True},
                    ))
                    session.commit()
                    if artifact:
                        artifacts.append(artifact)
                    tstatus = "error" if "error" in result else "ok"
                    tool_trace.append({
                        "id": call["id"],
                        "tool": tool_name,
                        "source": tool_source,
                        "agent": owner_agent,
                        "kind": "write",
                        "status": tstatus,
                        "arguments": args,
                    })
                    yield sse("tool_result", {"id": call["id"], "tool": tool_name, "source": tool_source, "agent": owner_agent, "status": tstatus, "artifact": artifact})
                    continue

                # Otherwise pause for explicit Allow Once / Allow for Session / Reject
                summary = describe_action(tool_name, args, ctx)
                action = PendingAction(
                    conversation_id=conversation.id,
                    message_id=assistant_msg.id,
                    tool_call_id=call["id"],
                    tool=tool_name,
                    arguments=args,
                    summary=summary,
                    status="pending",
                )
                session.add(action)
                record_audit(session, ctx.user.id, "action.proposed", tool_name, {"summary": summary, "arguments": args})
                session.commit()
                session.refresh(action)
                pending_created.append(action)
                tool_trace.append({
                    "id": call["id"],
                    "tool": tool_name,
                    "source": tool_source,
                    "agent": owner_agent,
                    "kind": "write",
                    "status": "pending_approval",
                    "summary": summary,
                    "action_id": action.id,
                })
                yield emit_activity(
                    "approval",
                    "shield",
                    owner_agent,
                    f"Waiting for your approval: {summary}",
                    detail="Choose Allow Once, Allow for Session, or Reject",
                    status="pending",
                )
                yield sse("approval_required", {
                    "action": {
                        "id": action.id,
                        "conversation_id": action.conversation_id,
                        "tool": action.tool,
                        "source": tool_source,
                        "agent": owner_agent,
                        "summary": action.summary,
                        "arguments": action.arguments,
                        "status": action.status,
                        "can_allow_session": True,
                    }
                })
                continue

            # Read / File / Browser / DQL / Config tool: execute immediately with live Copilot step icon
            source = tool_source
            yield emit_activity(
                "tool",
                _icon_for_tool(tool_name, source),
                owner_agent,
                f"{owner_agent} running {tool_name.replace('_', ' ')}",
                detail=str(args.get("sql") or args.get("dql") or args.get("url") or args.get("filename") or args.get("number") or "")[:120],
                status="done",
            )
            yield sse("tool_start", {"id": call["id"], "tool": tool_name, "source": source, "agent": owner_agent, "arguments": args})
            result, artifact = await execute_tool(session, ctx, tool_name, args)
            record_audit(session, ctx.user.id, "tool.read", tool_name, {"agent": owner_agent, "arguments": args, "ok": "error" not in result})

            session.add(Message(
                conversation_id=conversation.id,
                role="tool",
                tool_call_id=call["id"],
                name=tool_name,
                content=json.dumps(result, default=str),
                meta={"artifact": artifact} if artifact else {},
            ))
            session.commit()

            if artifact:
                artifacts.append(artifact)
            trace_entry = {
                "id": call["id"],
                "tool": tool_name,
                "source": source,
                "agent": owner_agent,
                "kind": "read",
                "status": "error" if "error" in result else "ok",
                "arguments": args,
            }
            tool_trace.append(trace_entry)
            yield sse("tool_result", {
                "id": call["id"],
                "tool": tool_name,
                "source": source,
                "agent": owner_agent,
                "status": trace_entry["status"],
                "artifact": artifact,
            })
            if tool_name in ("init_task_plan", "update_todo_step") and trace_entry["status"] == "ok":
                mem_now = read_session_memory(conversation.id)
                if mem_now.get("has_todo"):
                    yield sse(
                        "todo_update",
                        {
                            "todo": {
                                "goal": mem_now.get("goal") or "",
                                "total": int(mem_now.get("total") or 0),
                                "completed": int(mem_now.get("completed") or 0),
                                "remaining": int(mem_now.get("remaining") or 0),
                                "steps": mem_now.get("steps") or [],
                            }
                        },
                    )

        if pending_created:
            assistant_msg.meta = {
                **(assistant_msg.meta or {}),
                "artifacts": artifacts,
                "tool_trace": tool_trace,
                "activities": activities,
            }
            session.add(assistant_msg)
            conversation.updated_at = utcnow()
            session.add(conversation)
            session.commit()
            yield sse("done", {
                "conversation_id": conversation.id,
                "message_id": assistant_msg.id,
                "awaiting_approval": True,
                "pending_action_ids": [a.id for a in pending_created],
                "artifacts": artifacts,
                "tool_trace": tool_trace,
                "activities": activities,
                "agent": active_agent.name,
                "agent_slug": active_agent.slug,
                "session_permissions": list(conversation.session_permissions or []),
                "model": resolved_model,
                "mode": mode,
            })
            return

    yield sse("error", {"message": f"Agent reached maximum tool steps ({max_steps}) without a final response."})


async def stream_user_turn(
    session: Session,
    conversation: Conversation,
    user: User,
    prompt: str,
    model_ref: str | None,
    mode: str,
    agent_slug: str = "prime",
    incident_number: str | None = None,
    environment: str = "Production",
    attachment_ids: list[int] | None = None,
    reasoning_effort: str | None = None,
) -> AsyncIterator[str]:
    team = session.get(Team, conversation.team_id) if conversation.team_id else None
    app = session.get(TeamApplication, conversation.team_app_id) if conversation.team_app_id else None
    first_comer = not user_has_approved_team(session, user)
    if first_comer:
        team = None
        app = None
    ensure_session_context_initialized(session, conversation, user_name=user.name, user_prompt=prompt)
    ctx = ToolContext(
        user=user,
        team=team,
        app=app,
        environment=environment,
        conversation_id=conversation.id,
        is_first_comer=first_comer,
    )

    attached_views: list[dict[str, Any]] = []
    if attachment_ids:
        sf_rows = session.exec(
            select(SessionFile).where(
                SessionFile.conversation_id == conversation.id,
                col(SessionFile.id).in_(attachment_ids),
            )
        ).all()
        by_id = {r.id: r for r in sf_rows}
        for fid in attachment_ids:
            row = by_id.get(fid)
            if row:
                v = file_view(row)
                v["is_image"] = str(row.mime_type or "").startswith("image/")
                attached_views.append(v)

    existing_count = len(session.exec(select(Message.id).where(Message.conversation_id == conversation.id)).all())
    if existing_count == 0:
        conversation.title = prompt.strip()[:80]
        session.add(conversation)

    active_agent = get_agent_by_slug(session, agent_slug or "prime")
    user_meta: dict[str, Any] = {
        "mode": mode,
        "model": model_ref,
        "agent_slug": agent_slug,
        "agent": active_agent.name if active_agent else "Prime",
        "incident": incident_number,
    }
    if attached_views:
        user_meta["attachments"] = attached_views

    user_msg = Message(
        conversation_id=conversation.id,
        role="user",
        content=prompt.strip(),
        meta=user_meta,
    )
    session.add(user_msg)
    conversation.updated_at = utcnow()
    session.commit()

    yield sse("start", {
        "conversation_id": conversation.id,
        "title": conversation.title,
        "mode": mode,
        "agent_slug": agent_slug,
        "agent": active_agent.name if active_agent else "Prime",
        "attachments": attached_views,
        "model": (active_agent.default_model if active_agent and active_agent.default_model else None)
        or model_ref
        or get_provider_registry().default_model,
    })

    initial_activities: list[dict[str, Any]] = []
    if attached_views:
        img_n = sum(1 for a in attached_views if a.get("is_image"))
        file_n = len(attached_views) - img_n
        parts = []
        if img_n:
            parts.append(f"{img_n} screenshot{'s' if img_n != 1 else ''}")
        if file_n:
            parts.append(f"{file_n} file{'s' if file_n != 1 else ''}")
        att_step = {
            "id": f"act_{uuid.uuid4().hex[:8]}",
            "kind": "attachment",
            "icon": "file",
            "agent": active_agent.name if active_agent else "Prime",
            "label": f"Loaded {' & '.join(parts)} into model context",
            "detail": ", ".join(str(a.get("filename") or "") for a in attached_views)[:120],
            "status": "done",
        }
        initial_activities.append(att_step)
        yield sse("activity", {"activity": att_step})

    # Layer 1 Pre-Execution Pfizer Workplace & Safety Guardrail Gate
    verdict = await evaluate_prompt_guardrail(
        session,
        prompt.strip(),
        has_attachments=bool(attached_views),
        has_app_context=ctx.app is not None,
        model_ref=model_ref,
    )
    if verdict.get("flagged"):
        audit_action = "guardrail.monitored" if verdict.get("allowed") else "guardrail.blocked"
        record_audit(
            session,
            user.id,
            audit_action,
            str(verdict.get("category") or "off_topic"),
            {
                "stage": verdict.get("stage"),
                "mode": verdict.get("mode"),
                "reason": verdict.get("reason"),
                "prompt_preview": prompt.strip()[:180],
                "conversation_id": conversation.id,
            },
        )
        session.commit()

    if not verdict.get("allowed", True):
        refusal_text = str(verdict.get("refusal_message") or "This request is outside Pfizer Digital workplace scope.")
        guard_step = {
            "id": f"act_{uuid.uuid4().hex[:8]}",
            "kind": "guardrail",
            "icon": "shield",
            "agent": active_agent.name if active_agent else "Prime",
            "label": "Blocked by Pfizer Workplace Guardrails",
            "detail": str(verdict.get("reason") or verdict.get("category") or "Off-topic or restricted request"),
            "status": "done",
        }
        all_acts = [*initial_activities, guard_step]
        yield sse("activity", {"activity": guard_step})
        yield sse("token", {"text": refusal_text})
        guard_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=refusal_text,
            meta={
                "mode": mode,
                "model": "guardrail",
                "agent_slug": agent_slug,
                "agent": active_agent.name if active_agent else "Prime",
                "activities": all_acts,
                "guardrail_blocked": True,
                "guardrail_category": verdict.get("category"),
                "guardrail_stage": verdict.get("stage"),
                "guardrail_reason": verdict.get("reason"),
            },
        )
        session.add(guard_msg)
        conversation.updated_at = utcnow()
        session.commit()
        session.refresh(guard_msg)
        yield sse("done", {
            "message_id": guard_msg.id,
            "conversation_id": conversation.id,
            "mode": mode,
            "model": "guardrail",
            "agent_slug": agent_slug,
            "agent": active_agent.name if active_agent else "Prime",
            "guardrail_blocked": True,
            "guardrail_category": verdict.get("category"),
            "files": list_session_files(session, conversation.id),
        })
        return

    async for chunk in _run_loop(
        session,
        conversation,
        ctx,
        model_ref,
        mode,
        agent_slug,
        incident_number,
        initial_activities=initial_activities,
        reasoning_effort=reasoning_effort,
    ):
        yield chunk


async def stream_action_decision(
    session: Session,
    action: PendingAction,
    user: User,
    approved: bool,
    decision: str = "allow_once",
    comment: str = "",
    model_ref: str | None = None,
    mode: str = "Agent",
    agent_slug: str = "prime",
    reasoning_effort: str | None = None,
    approve_all_pending: bool = False,
    reject_all_pending: bool = False,
) -> AsyncIterator[str]:
    conversation = session.get(Conversation, action.conversation_id)
    if not conversation:
        yield sse("error", {"message": "Conversation not found."})
        return
    team = session.get(Team, conversation.team_id) if conversation.team_id else None
    app = session.get(TeamApplication, conversation.team_app_id) if conversation.team_app_id else None
    first_comer = not user_has_approved_team(session, user)
    if first_comer:
        team = None
        app = None
    ensure_session_context_initialized(
        session,
        conversation,
        user_name=user.name,
        user_prompt=conversation.title or action.summary,
    )
    ctx = ToolContext(
        user=user,
        team=team,
        app=app,
        conversation_id=conversation.id,
        is_first_comer=first_comer,
    )

    artifacts: list[dict[str, Any]] = []
    trace: list[dict[str, Any]] = []
    activities: list[dict[str, Any]] = []

    # Collect target action(s) — single action by default, or all pending actions in the conversation
    # when triggered from the sticky Quick Approval Bar ("Approve All for Session" / batch Deny).
    target_actions: list[PendingAction] = [action]
    if (approved and decision == "allow_session" and approve_all_pending) or (
        (not approved or decision == "reject") and reject_all_pending
    ):
        other_pending = session.exec(
            select(PendingAction)
            .where(
                PendingAction.conversation_id == conversation.id,
                PendingAction.status == "pending",
                PendingAction.id != action.id,
            )
            .order_by(col(PendingAction.id))
        ).all()
        target_actions.extend(other_pending)

    if approved and decision != "reject":
        # Persist "Allow for Session" permission on the conversation
        if decision == "allow_session":
            perms = list(conversation.session_permissions or [])
            added_tools: list[str] = []
            for act_item_row in target_actions:
                if act_item_row.tool not in perms:
                    perms.append(act_item_row.tool)
                    added_tools.append(act_item_row.tool)
            if approve_all_pending and "*" not in perms:
                perms.append("*")
            if added_tools or approve_all_pending:
                conversation.session_permissions = perms
                session.add(conversation)
                session.commit()
            owner_first = _owner_agent_for_tool(action.tool, "Prime")
            act_item = {
                "id": f"act_{uuid.uuid4().hex[:8]}",
                "kind": "session_allowed",
                "icon": "shield",
                "agent": owner_first,
                "label": (
                    "Approved all non-destructive actions for this session"
                    if approve_all_pending
                    else f"Granted session permission for {action.tool}"
                ),
                "detail": (
                    "All non-destructive write & sandbox actions will auto-run for this conversation (destructive commands remain blocked)."
                    if approve_all_pending
                    else "Non-destructive calls to this tool will auto-run for this session."
                ),
                "status": "done",
            }
            activities.append(act_item)
            yield sse("activity", {"activity": act_item})

        for act_row in target_actions:
            spec = TOOL_BY_NAME.get(act_row.tool)
            source = spec.source if spec else "ServiceNow"
            owner_agent = _owner_agent_for_tool(act_row.tool, "Prime")
            yield sse("tool_start", {"id": act_row.tool_call_id, "tool": act_row.tool, "source": source, "agent": owner_agent, "arguments": act_row.arguments})
            result, artifact = await execute_tool(session, ctx, act_row.tool, act_row.arguments)
            failed = "error" in result
            act_row.status = "failed" if failed else "approved"
            act_row.result = result
            act_row.decided_by = user.id
            act_row.decided_at = utcnow()
            session.add(act_row)
            record_audit(session, user.id, "action.approved", act_row.tool, {
                "action_id": act_row.id,
                "decision": decision,
                "approve_all_pending": approve_all_pending,
                "arguments": act_row.arguments,
                "failed": failed,
                "comment": comment,
            })
            session.add(Message(
                conversation_id=conversation.id,
                role="tool",
                tool_call_id=act_row.tool_call_id,
                name=act_row.tool,
                content=json.dumps(result, default=str),
                meta={"artifact": artifact, "approved_by": user.name, "decision": decision} if artifact else {"approved_by": user.name, "decision": decision},
            ))
            session.commit()
            if artifact:
                artifacts.append(artifact)
            trace.append({
                "id": act_row.tool_call_id,
                "tool": act_row.tool,
                "source": source,
                "agent": owner_agent,
                "kind": "write",
                "status": "error" if failed else "approved",
                "summary": act_row.summary,
            })
            yield sse("action_resolved", {
                "action_id": act_row.id,
                "status": act_row.status,
                "decision": decision,
                "session_permissions": list(conversation.session_permissions or []),
                "result": result,
                "artifact": artifact,
            })
    else:
        for act_row in target_actions:
            spec = TOOL_BY_NAME.get(act_row.tool)
            source = spec.source if spec else "ServiceNow"
            owner_agent = _owner_agent_for_tool(act_row.tool, "Prime")
            act_row.status = "rejected"
            act_row.result = {"rejected": True, "reason": comment or "Denied by user."}
            act_row.decided_by = user.id
            act_row.decided_at = utcnow()
            session.add(act_row)
            record_audit(session, user.id, "action.rejected", act_row.tool, {"action_id": act_row.id, "comment": comment})
            session.add(Message(
                conversation_id=conversation.id,
                role="tool",
                tool_call_id=act_row.tool_call_id,
                name=act_row.tool,
                content=json.dumps({"status": "rejected_by_user", "reason": comment or "User declined this action."}),
            ))
            session.commit()
            trace.append({
                "id": act_row.tool_call_id,
                "tool": act_row.tool,
                "source": source,
                "agent": owner_agent,
                "kind": "write",
                "status": "rejected",
                "summary": act_row.summary,
            })
            yield sse("action_resolved", {
                "action_id": act_row.id,
                "status": "rejected",
                "decision": "reject",
                "result": act_row.result,
                "artifact": None,
            })

    # Wait if other pending actions from the same batch are still undecided
    remaining = session.exec(
        select(PendingAction).where(
            PendingAction.conversation_id == conversation.id,
            PendingAction.status == "pending",
        )
    ).all()
    if remaining:
        yield sse("done", {
            "conversation_id": conversation.id,
            "awaiting_approval": True,
            "pending_action_ids": [a.id for a in remaining],
            "session_permissions": list(conversation.session_permissions or []),
            "artifacts": artifacts,
            "tool_trace": trace,
            "activities": activities,
        })
        return

    # Layer 1 Pre-Execution Pfizer Workplace & Safety Guardrail Gate
    verdict = await evaluate_prompt_guardrail(
        session,
        prompt.strip(),
        has_attachments=bool(attached_views),
        has_app_context=ctx.app is not None,
        model_ref=model_ref,
    )
    if verdict.get("flagged"):
        audit_action = "guardrail.monitored" if verdict.get("allowed") else "guardrail.blocked"
        record_audit(
            session,
            user.id,
            audit_action,
            str(verdict.get("category") or "off_topic"),
            {
                "stage": verdict.get("stage"),
                "mode": verdict.get("mode"),
                "reason": verdict.get("reason"),
                "prompt_preview": prompt.strip()[:180],
                "conversation_id": conversation.id,
            },
        )
        session.commit()

    if not verdict.get("allowed", True):
        refusal_text = str(verdict.get("refusal_message") or "This request is outside Pfizer Digital workplace scope.")
        guard_step = {
            "id": f"act_{uuid.uuid4().hex[:8]}",
            "kind": "guardrail",
            "icon": "shield",
            "agent": active_agent.name if active_agent else "Prime",
            "label": "Blocked by Pfizer Workplace Guardrails",
            "detail": str(verdict.get("reason") or verdict.get("category") or "Off-topic or restricted request"),
            "status": "done",
        }
        all_acts = [*initial_activities, guard_step]
        yield sse("activity", {"activity": guard_step})
        yield sse("token", {"text": refusal_text})
        guard_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=refusal_text,
            meta={
                "mode": mode,
                "model": "guardrail",
                "agent_slug": agent_slug,
                "agent": active_agent.name if active_agent else "Prime",
                "activities": all_acts,
                "guardrail_blocked": True,
                "guardrail_category": verdict.get("category"),
                "guardrail_stage": verdict.get("stage"),
                "guardrail_reason": verdict.get("reason"),
            },
        )
        session.add(guard_msg)
        conversation.updated_at = utcnow()
        session.commit()
        session.refresh(guard_msg)
        yield sse("done", {
            "message_id": guard_msg.id,
            "conversation_id": conversation.id,
            "mode": mode,
            "model": "guardrail",
            "agent_slug": agent_slug,
            "agent": active_agent.name if active_agent else "Prime",
            "guardrail_blocked": True,
            "guardrail_category": verdict.get("category"),
            "files": list_session_files(session, conversation.id),
        })
        return

    async for chunk in _run_loop(
        session,
        conversation,
        ctx,
        model_ref,
        mode,
        agent_slug,
        None,
        initial_artifacts=artifacts,
        initial_trace=trace,
        initial_activities=activities,
        reasoning_effort=reasoning_effort,
    ):
        yield chunk
