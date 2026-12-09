"""Admin CRUD API for Inbuilt and Custom-Built Agents (tools, skills, default model, prompts)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlmodel import Session, select

from ..auth import get_current_user, is_admin_user, record_audit, require_admin
from ..db import get_session
from ..harness.agents import (
    INBUILT_BY_SLUG,
    SKILL_CATALOG,
    agent_view,
    list_agents_for_context,
    reset_inbuilt_agent,
)
from ..harness.browser_script_studio import (
    extract_raw_text_from_upload,
    generate_playwright_code,
    parse_raw_text_deterministic,
    run_browser_script_test,
    synthesize_browser_script,
)
from ..harness.providers import get_provider_registry
from ..harness.skill_store import list_enabled_skill_packages
from ..harness.tools import tool_catalog
from ..harness.workflow_runtime import (
    serialize_workflow_run,
    synthesize_workflow_from_prompt,
    validate_workflow_graph,
)
from ..models import AgentDefinition, ApprovalRequest, TeamMember, User, WorkflowRun, WorkflowStepRun, utcnow
from sqlmodel import col

router = APIRouter(prefix="/api/agents", tags=["agents"])

# Skills excluded from Agent Studio's user-facing Skills selector:
# - Orchestration is handled implicitly by Prime
# - Internal USP / platform meta-skills (GSAP Motion Studio, Skill Creator, JSON Canvas,
#   Optimus Platform Guide, Interactive HTML internals, Team & App Onboarding)
STUDIO_EXCLUDED_SKILLS: set[str] = {
    "agent-orchestration",
    "prime-agent-orchestrator",
    "team-app-onboarding",
    "json-canvas",
    "skill-creator",
    "gsap-motion-studio",
    "optimus-platform-guide",
    "interactive-html-dashboard",
    "interactive-html-playground",
}


class CreateAgentRequest(BaseModel):
    name: str
    slug: str | None = None
    kind: str = "custom"  # "custom" | "workflow"
    role: str = "Custom Specialist Agent"
    description: str = ""
    icon: str = "sparkle"
    enabled: bool = True
    default_model: str = ""
    system_prompt: str = ""
    tools: list[str] = []
    skills: list[str] = []
    scope_team_id: int | None = None
    scope_app_id: int | None = None
    visibility: str | None = None  # private | team | global
    canvas_config: dict[str, Any] = {}


class UpdateAgentRequest(BaseModel):
    name: str | None = None
    role: str | None = None
    description: str | None = None
    icon: str | None = None
    enabled: bool | None = None
    default_model: str | None = None
    system_prompt: str | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    visibility: str | None = None
    scope_team_id: int | None = None
    canvas_config: dict[str, Any] | None = None


class StudioGenerateRequest(BaseModel):
    prompt: str
    model: str | None = None


class WorkflowValidateRequest(BaseModel):
    workflow: dict[str, Any]


class BrowserScriptGenerateRequest(BaseModel):
    raw_text: str
    language: str = "python"
    script_name: str = "Agent Navigation Script"
    model: str | None = None
    inspect_live_page: bool = True


class BrowserScriptTestRequest(BaseModel):
    steps: list[dict[str, Any]]
    language: str = "python"
    script_name: str = "Agent Navigation Script"


class BrowserScriptRefineRequest(BaseModel):
    steps: list[dict[str, Any]] = []
    playwright_code: str = ""
    language: str = "python"
    instruction: str
    script_name: str = "Agent Navigation Script"
    model: str | None = None
    test_results: list[dict[str, Any]] = []
    final_url: str = ""


def _lead_team_ids(session: Session, user_id: int) -> set[int]:
    rows = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user_id,
            TeamMember.role == "lead",
            TeamMember.approval_status == "approved",
        )
    ).all()
    return {r.team_id for r in rows}


def _member_team_ids(session: Session, user_id: int) -> set[int]:
    rows = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user_id,
            TeamMember.approval_status == "approved",
        )
    ).all()
    return {r.team_id for r in rows}


def _ensure_agent_approval_request(session: Session, agent: AgentDefinition, user: User) -> None:
    vis_label = (agent.visibility or "private").strip().title()
    label = f"{agent.name} ({vis_label})" if vis_label != "Global" else agent.name
    existing = session.exec(
        select(ApprovalRequest).where(
            ApprovalRequest.request_type == "agent_global",
            ApprovalRequest.agent_id == agent.id,
            ApprovalRequest.status == "pending",
        )
    ).first()
    if existing:
        existing.target_label = label
        existing.note = (
            f"Admin approval requested for custom agent '{agent.name}' ({agent.slug}, visibility: {vis_label})."
        )
        session.add(existing)
        return
    session.add(
        ApprovalRequest(
            request_type="agent_global",
            status="pending",
            requester_user_id=user.id,
            agent_id=agent.id,
            target_label=label,
            note=f"Admin approval requested for custom agent '{agent.name}' ({agent.slug}, visibility: {vis_label}).",
        )
    )


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return slug[:48] or "custom-agent"


@router.get("/catalog")
def get_agent_catalog(
    scope: str | None = Query(default=None),
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    is_studio = (scope or "").strip().lower() == "studio"
    merged_skills = [
        s for s in SKILL_CATALOG if not (is_studio and s["id"] in STUDIO_EXCLUDED_SKILLS)
    ]
    existing_ids = {s["id"] for s in merged_skills}
    for pkg in list_enabled_skill_packages(session):
        slug = pkg["slug"]
        if is_studio and slug in STUDIO_EXCLUDED_SKILLS:
            continue
        if slug not in existing_ids:
            merged_skills.append({
                "id": slug,
                "name": f"{pkg['display_name']} (Package · {pkg['file_count']} files)",
                "description": pkg["description"],
            })
            existing_ids.add(slug)
    return {
        "tools": tool_catalog(),
        "skills": merged_skills,
    }


@router.get("")
def list_agents(
    team_id: int | None = Query(default=None),
    app_id: int | None = Query(default=None),
    include_disabled: bool = Query(default=False),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    rows = list_agents_for_context(
        session,
        team_id=team_id,
        app_id=app_id,
        include_disabled=include_disabled,
        current_user_id=user.id,
        user_team_ids=_member_team_ids(session, user.id),
        is_admin=is_admin_user(user),
    )
    return [agent_view(r) for r in rows]


@router.get("/mine")
def list_my_custom_agents(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Custom agents built by the signed-in user or shared with teams they lead."""
    lead_teams = _lead_team_ids(session, user.id)
    rows = session.exec(
        select(AgentDefinition)
        .where(col(AgentDefinition.kind).in_(["custom", "workflow"]))
        .order_by(AgentDefinition.updated_at.desc())
    ).all()
    visible = [
        r
        for r in rows
        if r.created_by_user_id == user.id
        or (r.visibility == "team" and r.scope_team_id in lead_teams)
    ]
    return [agent_view(r) for r in visible]


def _deterministic_studio_blueprint(prompt: str, valid_tools: set[str], valid_skills: set[str]) -> dict[str, Any]:
    low = (prompt or "").lower()
    tools: list[str] = []
    skills: list[str] = ["enterprise-formatting"]
    sub_agents: list[str] = []
    knowledge: list[dict[str, str]] = []
    guardrails: list[str] = ["pfizer_workplace_scope"]
    output_format = "Markdown Report"
    icon = "sparkle"
    role = "Custom Specialist Agent"

    if any(k in low for k in ("incident", "servicenow", "ticket", "triage", "escalat")):
        tools.extend(["list_incidents", "get_incident", "get_app_runbook", "add_work_note"])
        skills.append("itil-incident-triage")
        sub_agents.append("itsm")
        knowledge.append({"id": "app-runbook", "label": "Application Runbook", "note": "Use live app runbook SOP"})
        guardrails.append("human_approval_writes")
        icon = "ticket"
        role = "Incident Triage Specialist"

    if any(k in low for k in ("change", "cab", "gxp", "release", "rollback", "compliance", "audit")):
        tools.extend(["list_changes", "get_change", "get_app_runbook", "create_change_request"])
        skills.append("change-risk-review")
        guardrails.append("human_approval_writes")
        icon = "shield"
        role = "CAB & GxP Release Auditor"

    if any(k in low for k in ("dynatrace", "dql", "log", "latency", "metric", "trace", "problem", "alert")):
        tools.extend(["list_dynatrace_problems", "get_dynatrace_metrics", "query_dynatrace_dql", "search_dynatrace_logs"])
        skills.extend(["dynatrace-dql-authoring", "log-rca-analysis"])
        sub_agents.append("analyzer")
        icon = "activity"
        if role == "Custom Specialist Agent":
            role = "Observability & RCA Specialist"

    if any(k in low for k in ("sql", "database", "postgres", "oracle", "mssql", "query", "schema", "kpi", "csv", "analytics")):
        tools.extend(["inspect_database_schema", "run_readonly_sql_query", "validate_sql_dialect", "run_python_script", "install_sandbox_packages", "write_session_file"])
        skills.append("sql-data-analysis")
        sub_agents.append("data-analyst")
        icon = "database"
        if role == "Custom Specialist Agent":
            role = "SQL & KPI Analytics Specialist"

    if any(k in low for k in ("slide", "deck", "presentation", "ppt", "executive")):
        tools.extend(["generate_html_presentation", "write_session_file", "browser_open"])
        skills.append("browser-ui-verification")
        output_format = "16:9 Slide Deck"
        icon = "layers"
    elif any(k in low for k in ("dashboard", "chart", "infographic")):
        tools.extend(["generate_html_dashboard", "update_html_dashboard", "browser_open"])
        skills.append("browser-ui-verification")
        output_format = "Interactive HTML Dashboard"
        icon = "layout"
    elif any(k in low for k in ("diagram", "flowchart", "sequence", "visual")):
        tools.extend(["generate_solution_visual", "browser_open"])
        sub_agents.append("visualizer")
        output_format = "Interactive Diagram"
        icon = "layout"

    if any(k in low for k in ("browser", "website", "url", "ui check", "screenshot")):
        tools.extend(["browser_open", "browser_query", "browser_screenshot", "browser_extract"])
        sub_agents.append("browser")

    if any(k in low for k in ("read-only", "readonly", "no write")):
        guardrails.append("read_only_mode")
        tools = [t for t in tools if t not in ("add_work_note", "update_incident", "create_incident", "create_change_request")]

    if not tools:
        tools = ["list_incidents", "list_dynatrace_problems", "get_app_runbook", "write_session_file"]
        knowledge.append({"id": "app-runbook", "label": "Application Runbook", "note": "Reference team SOPs"})

    # Craft a crisp name from the prompt
    words = [w for w in re.findall(r"[A-Za-z0-9]+", prompt) if w.lower() not in {"create", "build", "make", "an", "a", "the", "me", "agent", "that", "which", "who", "for", "and", "with", "to", "of", "in"}]
    name = " ".join(w.capitalize() if not w.isupper() else w for w in words[:3]).strip()
    if not name or len(name) < 3:
        name = role
    elif "agent" not in name.lower() and "auditor" not in name.lower() and "specialist" not in name.lower():
        name = f"{name} Specialist"

    clean_tools = [t for t in dict.fromkeys(tools) if t in valid_tools]
    clean_skills = [s for s in dict.fromkeys(skills) if s in valid_skills]
    clean_subs = list(dict.fromkeys(sub_agents))

    return {
        "name": name[:56],
        "role": role[:64],
        "description": prompt.strip()[:220] or f"Custom Pfizer Digital specialist: {name}",
        "icon": icon,
        "system_prompt": (
            f"You are {name} ({role}) for Pfizer Digital.\n"
            f"Primary mission: {prompt.strip()}\n\n"
            "Rules:\n"
            "1. Gather concrete evidence using your wired tools before drawing conclusions.\n"
            "2. Pause for explicit human approval before any write action or script execution.\n"
            f"3. Deliver crisp, emoji-free enterprise output formatted as: {output_format}."
        ),
        "tools": clean_tools,
        "skills": clean_skills,
        "sub_agents": clean_subs,
        "knowledge": knowledge,
        "guardrails": list(dict.fromkeys(guardrails)),
        "output_format": output_format,
    }


@router.post("/studio/generate")
async def generate_studio_blueprint(
    body: StudioGenerateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """AI Co-Builder: convert a plain-English agent description into a wired Hub-and-Spoke canvas blueprint."""
    prompt = (body.prompt or "").strip()
    if len(prompt) < 6:
        raise HTTPException(status_code=400, detail="Describe what you want your custom agent to do.")

    cat_tools = tool_catalog()
    valid_tools = {t["name"] for t in cat_tools}
    merged_skills = [s for s in SKILL_CATALOG if s["id"] not in STUDIO_EXCLUDED_SKILLS]
    for pkg in list_enabled_skill_packages(session):
        if pkg["slug"] not in STUDIO_EXCLUDED_SKILLS:
            merged_skills.append({"id": pkg["slug"], "name": pkg["display_name"], "description": pkg["description"]})
    valid_skills = {s["id"] for s in merged_skills}

    fallback = _deterministic_studio_blueprint(prompt, valid_tools, valid_skills)

    registry = get_provider_registry()
    if not registry.default_model and not body.model:
        return {"source": "smart_template", "blueprint": fallback}

    sys_msg = (
        "You are Optimus Agent Studio AI Co-Builder for Pfizer Digital.\n"
        "Convert the user's description into a Hub-and-Spoke custom agent blueprint.\n"
        f"VALID_TOOLS: {sorted(valid_tools)}\n"
        f"VALID_SKILLS: {sorted(valid_skills)}\n"
        "VALID_ICONS: ['sparkle','shield','ticket','activity','database','layout','layers','globe','code','book','sliders']\n"
        "VALID_SUB_AGENTS: ['itsm','analyzer','data-analyst','visualizer','browser','formatting','configuration']\n"
        "VALID_GUARDRAILS: ['pfizer_workplace_scope','human_approval_writes','read_only_mode','pii_redaction']\n"
        "VALID_OUTPUTS: ['Markdown Report','Interactive HTML Dashboard','16:9 Slide Deck','Interactive Diagram','CSV / Table Export']\n"
        "Return ONLY valid JSON with keys: name, role, description, icon, system_prompt, tools (list from VALID_TOOLS), "
        "skills (list from VALID_SKILLS), sub_agents (list), knowledge (list of {id,label,note}), guardrails (list), output_format."
    )

    chunks: list[str] = []

    async def _call_llm() -> str:
        async for ev in registry.stream_chat(
            body.model or None,
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": prompt[:1500]},
            ],
            tools=None,
        ):
            if ev.get("type") == "token":
                chunks.append(str(ev.get("text") or ""))
        return "".join(chunks).strip()

    try:
        raw = await asyncio.wait_for(_call_llm(), timeout=14.0)
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, dict) and parsed.get("name"):
                bp = {
                    "name": str(parsed.get("name") or fallback["name"])[:56],
                    "role": str(parsed.get("role") or fallback["role"])[:64],
                    "description": str(parsed.get("description") or fallback["description"])[:260],
                    "icon": str(parsed.get("icon") or fallback["icon"]),
                    "system_prompt": str(parsed.get("system_prompt") or fallback["system_prompt"])[:2400],
                    "tools": [t for t in (parsed.get("tools") or []) if t in valid_tools] or fallback["tools"],
                    "skills": [s for s in (parsed.get("skills") or []) if s in valid_skills] or fallback["skills"],
                    "sub_agents": [
                        a
                        for a in (parsed.get("sub_agents") or [])
                        if a in ("itsm", "analyzer", "data-analyst", "visualizer", "browser", "formatting", "configuration")
                    ],
                    "knowledge": parsed.get("knowledge") if isinstance(parsed.get("knowledge"), list) else fallback["knowledge"],
                    "guardrails": parsed.get("guardrails") if isinstance(parsed.get("guardrails"), list) and parsed.get("guardrails") else fallback["guardrails"],
                    "output_format": str(parsed.get("output_format") or fallback["output_format"]),
                }
                return {"source": "ai_cobuilder", "blueprint": bp}
    except Exception:
        pass

    return {"source": "smart_template", "blueprint": fallback}


@router.post("/studio/browser-script/generate")
async def generate_studio_browser_script(
    body: BrowserScriptGenerateRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Generate clean atomic steps + Playwright script from plain-English raw text (AI + live-page DOM assist)."""
    raw = (body.raw_text or "").strip()
    if len(raw) < 4:
        raise HTTPException(status_code=400, detail="Enter plain-English navigation instructions first.")
    fallback = parse_raw_text_deterministic(raw)
    return await synthesize_browser_script(
        raw_text=raw,
        fallback_steps=fallback,
        language=body.language,
        script_name=body.script_name,
        model=body.model,
        inspect_live_page=body.inspect_live_page,
    )


@router.post("/studio/browser-script/parse")
async def parse_studio_browser_script(
    file: UploadFile = File(...),
    language: str = Query(default="python"),
    model: str | None = Query(default=None),
    inspect_live_page: bool = Query(default=True),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Parse an uploaded .txt, .csv, or .xlsx/.xls file using AI + live DOM synthesis into clean Playwright steps."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File exceeds 5 MB limit.")
    try:
        raw_text, fallback_steps = extract_raw_text_from_upload(file.filename or "steps.txt", raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse navigation steps: {exc}") from exc
    if not raw_text.strip() and not fallback_steps:
        raise HTTPException(status_code=400, detail="No navigation steps found in the uploaded file.")
    clean_name = re.sub(r"\.[^.]+$", "", file.filename or "Agent Navigation Script") or "Agent Navigation Script"
    synthesized = await synthesize_browser_script(
        raw_text=raw_text,
        fallback_steps=fallback_steps,
        language=language,
        script_name=clean_name,
        model=model,
        inspect_live_page=inspect_live_page,
    )
    return {
        "filename": file.filename,
        "raw_text": raw_text,
        **synthesized,
    }


@router.post("/studio/browser-script/test")
async def test_studio_browser_script(
    body: BrowserScriptTestRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Execute visual browsing steps in headless Playwright and return per-step pass/fail, timing & screenshot."""
    result = await run_browser_script_test(body.steps)
    result["playwright_code"] = generate_playwright_code(
        body.steps,
        language=body.language,
        script_name=body.script_name,
    )
    return result


@router.post("/studio/browser-script/refine")
async def refine_studio_browser_script(
    body: BrowserScriptRefineRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Refine or auto-fix a browsing script & steps using AI (+ live DOM context) or deterministic hardening."""
    instruction = (body.instruction or "").strip()
    if len(instruction) < 3:
        raise HTTPException(status_code=400, detail="Enter a refinement instruction.")

    base_code = body.playwright_code.strip() or generate_playwright_code(
        body.steps,
        language=body.language,
        script_name=body.script_name,
    )

    registry = get_provider_registry()
    if registry.default_model or body.model:
        # Also re-synthesize structured steps when test results or step-level fixes are requested
        step_summary = "\n".join(
            f"{i + 1}. [{s.get('action')}] {s.get('target')} {s.get('value') or ''} — {s.get('note') or ''}".strip()
            for i, s in enumerate(body.steps)
        )
        trace_note = ""
        if body.test_results:
            trace_note = "\n\nLAST TEST TRACE:\n" + "\n".join(
                f"Step {r.get('step_index')} ({r.get('action')} {r.get('target')}): {r.get('status')} — {r.get('detail')}"
                for r in body.test_results
            )
        combined = f"CURRENT STEPS:\n{step_summary}{trace_note}\n\nREFINEMENT GOAL:\n{instruction}"
        if body.final_url and body.final_url.startswith(("http://", "https://")):
            combined = f"URL: {body.final_url}\n{combined}"
        synthesized = await synthesize_browser_script(
            raw_text=combined,
            fallback_steps=body.steps,
            language=body.language,
            script_name=body.script_name,
            model=body.model,
            inspect_live_page=bool(body.final_url or any(s.get("action") == "navigate" for s in body.steps)),
        )
        if synthesized.get("source", "").startswith("ai"):
            return {
                "source": synthesized["source"],
                "steps": synthesized["steps"],
                "playwright_code": synthesized["playwright_code"],
                "note": synthesized.get("summary") or "Refined navigation steps & Playwright script with AI.",
            }

        sys_msg = (
            "You are a senior Playwright test automation engineer refining an enterprise navigation script.\n"
            f"Target language: {body.language}.\n"
            "Apply the user's refinement instruction cleanly (resilient locators, explicit waits, clean error handling, "
            "concise comments). Return ONLY the updated Playwright code with no markdown fences."
        )
        user_msg = (
            f"REFINEMENT REQUEST:\n{instruction}\n\n"
            f"CURRENT STEPS (JSON):\n{json.dumps(body.steps, indent=2)[:2500]}\n\n"
            f"CURRENT SCRIPT:\n{base_code[:5000]}"
        )
        chunks: list[str] = []

        async def _call() -> str:
            async for ev in registry.stream_chat(
                body.model or None,
                [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_msg},
                ],
                tools=None,
            ):
                if ev.get("type") == "token":
                    chunks.append(str(ev.get("text") or ""))
            return "".join(chunks).strip()

        try:
            raw = await asyncio.wait_for(_call(), timeout=14.0)
            cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", raw).strip()
            cleaned = re.sub(r"\n?```$", "", cleaned).strip()
            if len(cleaned) > 40:
                return {"source": "ai", "playwright_code": cleaned, "note": "Refined Playwright script with AI."}
        except Exception:
            pass

    # Deterministic smart refinement fallback when no LLM is configured
    low = instruction.lower()
    updated_steps = [dict(s) for s in body.steps]
    applied_notes: list[str] = []
    if any(k in low for k in ("wait", "slow", "sso", "load", "delay", "retry")):
        if updated_steps and not any(s.get("action") == "wait" for s in updated_steps):
            updated_steps.insert(1, {
                "id": f"step-wait-{len(updated_steps) + 1}",
                "action": "wait",
                "target": "",
                "value": "2.5",
                "note": "Wait for page / SSO settle",
            })
            applied_notes.append("Inserted a 2.5s settle wait after initial navigation.")
    if any(k in low for k in ("screenshot", "capture", "snap")):
        if not any(s.get("action") == "screenshot" for s in updated_steps):
            updated_steps.append({
                "id": f"step-shot-{len(updated_steps) + 1}",
                "action": "screenshot",
                "target": "verified_result.png",
                "value": "",
                "note": "Capture verified result screenshot",
            })
            applied_notes.append("Appended a viewport verification screenshot step.")
    if any(k in low for k in ("extract", "table", "read", "scrape")):
        if not any(s.get("action") == "extract" for s in updated_steps):
            updated_steps.append({
                "id": f"step-ext-{len(updated_steps) + 1}",
                "action": "extract",
                "target": "table, main",
                "value": "",
                "note": "Extract structured table / page summary",
            })
            applied_notes.append("Appended a table/content extraction step.")

    refined = generate_playwright_code(updated_steps, language=body.language, script_name=body.script_name)
    if not applied_notes:
        comment_prefix = "//" if body.language == "typescript" else "#"
        refined = f"{comment_prefix} Refinement note: {instruction}\n{refined}"
        applied_notes.append("Recorded refinement guidance and regenerated resilient Playwright selectors.")

    return {
        "source": "optimizer",
        "steps": updated_steps,
        "playwright_code": refined,
        "note": " ".join(applied_notes),
    }


@router.post("/studio/validate-workflow")
def validate_studio_workflow(
    body: WorkflowValidateRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Validate a Phase 2 multi-step workflow DAG (cycles, trigger root, GxP approval checks)."""
    return validate_workflow_graph(body.workflow)


@router.post("/studio/generate-workflow")
async def generate_studio_workflow(
    body: StudioGenerateRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """AI Workflow Co-Builder: convert plain English into an auto-laid-out multi-step workflow DAG."""
    prompt = (body.prompt or "").strip()
    if len(prompt) < 6:
        raise HTTPException(status_code=400, detail="Describe the multi-step workflow you want to build.")
    return await synthesize_workflow_from_prompt(prompt, model_ref=body.model)


@router.get("/{agent_id}/workflow-runs")
def list_agent_workflow_runs(
    agent_id: int,
    limit: int = Query(default=15, ge=1, le=50),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Return durable execution history & per-step I/O traces for a workflow agent."""
    ag = session.get(AgentDefinition, agent_id)
    if not ag:
        raise HTTPException(status_code=404, detail="Workflow not found")
    stmt = select(WorkflowRun).where(WorkflowRun.workflow_agent_id == agent_id)
    if not is_admin_user(user) and ag.created_by_user_id != user.id:
        stmt = stmt.where(WorkflowRun.user_id == user.id)
    runs = session.exec(stmt.order_by(col(WorkflowRun.created_at).desc()).limit(limit)).all()
    return [serialize_workflow_run(session, r) for r in runs]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_agent(
    body: CreateAgentRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    admin_flag = is_admin_user(user)
    lead_teams = _lead_team_ids(session, user.id)
    member_teams = _member_team_ids(session, user.id)
    is_lead = bool(lead_teams)

    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Agent name is required")
    default_vis = "global" if admin_flag else ("team" if body.scope_team_id else "private")
    vis = (body.visibility or default_vis).strip().lower()
    if vis not in ("private", "team", "global"):
        raise HTTPException(status_code=400, detail="Visibility must be 'private', 'team', or 'global'.")

    scope_team_id = body.scope_team_id
    scope_app_id = body.scope_app_id
    if vis == "private":
        scope_team_id = None
        scope_app_id = None
    elif vis == "team":
        allowed_team_set = lead_teams if is_lead else member_teams
        if not scope_team_id and len(allowed_team_set) == 1:
            scope_team_id = next(iter(allowed_team_set))
        if not scope_team_id:
            raise HTTPException(status_code=400, detail="Select a team when creating a team-scoped agent.")
        if not admin_flag and scope_team_id not in allowed_team_set:
            raise HTTPException(status_code=403, detail="You can only share team agents with teams you belong to.")
    elif vis == "global":
        if not admin_flag:
            scope_team_id = None
            scope_app_id = None

    # Governance RBAC:
    # - Admin: never requires approval
    # - Team Lead: Private & Team publish immediately (no approval); Global requires Admin approval
    # - Regular Member (everyone else): Allowed to build on canvas, requires Admin approval
    if admin_flag:
        approval_status = "approved"
    elif is_lead:
        approval_status = "approved" if vis != "global" else "pending"
    else:
        approval_status = "pending"

    base_slug = _slugify(body.slug or name)
    slug = base_slug
    suffix = 2
    while session.exec(select(AgentDefinition).where(AgentDefinition.slug == slug)).first():
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    resolved_kind = "workflow" if (body.kind or "").strip().lower() == "workflow" else "custom"
    if resolved_kind == "workflow":
        wf_obj = (body.canvas_config or {}).get("workflow") if isinstance(body.canvas_config, dict) else None
        if isinstance(wf_obj, dict):
            val = validate_workflow_graph(wf_obj)
            if not val["valid"]:
                raise HTTPException(status_code=400, detail="; ".join(val["errors"]))

    row = AgentDefinition(
        slug=slug,
        name=name,
        role=body.role.strip() or ("Multi-Step Agent Workflow" if resolved_kind == "workflow" else "Custom Specialist Agent"),
        description=body.description.strip() or f"Custom {resolved_kind}: {name}",
        icon=body.icon.strip() or ("layers" if resolved_kind == "workflow" else "sparkle"),
        kind=resolved_kind,
        enabled=body.enabled,
        default_model=body.default_model.strip(),
        system_prompt=body.system_prompt.strip()
        or f"You are {name}, a Pfizer Digital specialist agent. Provide concise, evidence-backed enterprise answers without emojis.",
        tools=list(dict.fromkeys(body.tools)),
        skills=list(dict.fromkeys(body.skills)),
        scope_team_id=scope_team_id,
        scope_app_id=scope_app_id,
        visibility=vis,
        approval_status=approval_status,
        created_by_user_id=user.id,
        canvas_config=body.canvas_config or {},
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    if approval_status == "pending":
        _ensure_agent_approval_request(session, row, user)

    record_audit(
        session,
        user.id,
        "agent.create",
        slug,
        {
            "name": name,
            "visibility": vis,
            "approval_status": approval_status,
            "tools": row.tools,
            "default_model": row.default_model,
        },
    )
    session.commit()
    session.refresh(row)
    return agent_view(row)


@router.patch("/{agent_id}")
def update_agent(
    agent_id: int,
    body: UpdateAgentRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")

    admin_flag = is_admin_user(user)
    lead_teams = _lead_team_ids(session, user.id)
    if not admin_flag:
        if row.kind not in ("custom", "workflow"):
            raise HTTPException(status_code=403, detail="Only Admins can modify inbuilt agents.")
        is_owner = row.created_by_user_id == user.id
        is_team_lead_owner = row.visibility == "team" and row.scope_team_id in lead_teams
        if not (is_owner or is_team_lead_owner):
            raise HTTPException(status_code=403, detail="You can only edit custom agents you created or lead.")

    if body.name is not None and body.name.strip():
        row.name = body.name.strip()
    if body.role is not None:
        row.role = body.role.strip()
    if body.description is not None:
        row.description = body.description.strip()
    if body.icon is not None and body.icon.strip():
        row.icon = body.icon.strip()
    if body.enabled is not None:
        if row.slug == "prime" and not body.enabled:
            raise HTTPException(status_code=400, detail="Prime orchestrator cannot be disabled")
        row.enabled = body.enabled
    if body.default_model is not None:
        row.default_model = body.default_model.strip()
    if body.system_prompt is not None:
        row.system_prompt = body.system_prompt.strip()
    if body.tools is not None:
        row.tools = list(dict.fromkeys(body.tools))
    if body.skills is not None:
        row.skills = list(dict.fromkeys(body.skills))
    if body.canvas_config is not None:
        row.canvas_config = body.canvas_config

    member_teams = _member_team_ids(session, user.id)
    is_lead = bool(lead_teams)

    if body.visibility is not None and row.kind in ("custom", "workflow"):
        vis = body.visibility.strip().lower()
        if vis not in ("private", "team", "global"):
            raise HTTPException(status_code=400, detail="Visibility must be 'private', 'team', or 'global'.")
        prev_vis = (row.visibility or "global").lower()
        row.visibility = vis
        if vis == "private":
            row.scope_team_id = None
            row.scope_app_id = None
            if admin_flag or is_lead:
                row.approval_status = "approved"
            elif row.approval_status != "approved":
                row.approval_status = "pending"
                _ensure_agent_approval_request(session, row, user)
        elif vis == "team":
            allowed_team_set = lead_teams if is_lead else member_teams
            tid = body.scope_team_id or row.scope_team_id or (next(iter(allowed_team_set)) if len(allowed_team_set) == 1 else None)
            if not tid:
                raise HTTPException(status_code=400, detail="Select a team for team visibility.")
            if not admin_flag and tid not in allowed_team_set:
                raise HTTPException(status_code=403, detail="You can only share with teams you belong to.")
            row.scope_team_id = tid
            if admin_flag or is_lead:
                row.approval_status = "approved"
            else:
                row.approval_status = "pending"
                _ensure_agent_approval_request(session, row, user)
        elif vis == "global":
            row.scope_team_id = None
            row.scope_app_id = None
            if admin_flag:
                row.approval_status = "approved"
            elif prev_vis != "global" or row.approval_status != "approved":
                row.approval_status = "pending"
                _ensure_agent_approval_request(session, row, user)

    row.updated_at = utcnow()
    session.add(row)
    record_audit(
        session,
        user.id,
        "agent.update",
        row.slug,
        {
            "enabled": row.enabled,
            "visibility": row.visibility,
            "approval_status": row.approval_status,
            "default_model": row.default_model,
            "tools_count": len(row.tools),
        },
    )
    session.commit()
    session.refresh(row)
    return agent_view(row)


@router.post("/{agent_id}/reset")
def reset_agent(
    agent_id: int,
    user: User = Depends(require_admin),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    if row.slug not in INBUILT_BY_SLUG:
        raise HTTPException(status_code=400, detail="Only inbuilt agents can be reset")
    updated = reset_inbuilt_agent(session, row)
    record_audit(session, user.id, "agent.reset", updated.slug)
    session.commit()
    return agent_view(updated)


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent(
    agent_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    row = session.get(AgentDefinition, agent_id)
    if not row:
        raise HTTPException(status_code=404, detail="Agent not found")
    if row.slug in INBUILT_BY_SLUG:
        raise HTTPException(status_code=400, detail="Inbuilt agents cannot be deleted (disable them instead)")
    if not is_admin_user(user) and row.created_by_user_id != user.id:
        raise HTTPException(status_code=403, detail="Only the creator or an Admin can delete this custom agent.")
    slug = row.slug
    # Clean up durable workflow runs before deleting workflow agent
    runs = session.exec(select(WorkflowRun).where(WorkflowRun.workflow_agent_id == row.id)).all()
    for r in runs:
        for sr in session.exec(select(WorkflowStepRun).where(WorkflowStepRun.run_id == r.id)).all():
            session.delete(sr)
        session.delete(r)
    session.delete(row)
    record_audit(session, user.id, "agent.delete", slug)
    session.commit()
