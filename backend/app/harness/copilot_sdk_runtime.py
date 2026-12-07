"""Official GitHub Copilot SDK (`github-copilot-sdk`) Agent Harness with BYOK.

Implements the official Microsoft / GitHub Copilot SDK Python runtime
(`CopilotClient` + `CopilotSession`) configured with Bring-Your-Own-Key (BYOK)
per https://github.com/microsoft/copilot-sdk/blob/main/docs/auth/byok.md:

- Isolated multi-tenant `mode="empty"` server runtime (`base_directory=copilot_runtime/`)
- PostgreSQL-backed BYOK `ProviderConfig` (Ollama, OpenAI-compatible + custom headers
  like Pfizer Mule `client_id`/`client_secret`, Azure OpenAI, Anthropic, `wire_api`)
- All Optimus domain tools (ServiceNow, Dynatrace DQL/Logs, Multi-Dialect SQL,
  Configuration, Browser, Sandboxed Files/Python/Shell, Skill Packages) wrapped
  as native SDK `Tool` objects
- Native `skill_directories` pointing to Skill Studio (`SKILL.md`) packages
- Native `custom_agents` populated from the PostgreSQL Agents Studio
- Native `on_permission_request` gate with hard destructive-command blocking and
  `is_terminal=True` pause/resume bridged to Optimus UI Allow Once / Allow for Session / Reject
- Native multimodal `BlobAttachment` support for pasted screenshots on Vision models
- Live `SessionEvent` streaming (intent, reasoning, skill.invoked, subagent.*,
  tool execution, token deltas) bridged directly to Optimus SSE events
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import copilot
from copilot import (
    ClientInfo,
    CopilotClient,
    ModelCapabilitiesOverride,
    ModelSupportsOverride,
    SessionEvent,
    SessionEventType,
    Tool,
    ToolBinaryResult,
    ToolInvocation,
    ToolResult,
)
from copilot.generated.rpc import (
    PermissionDecisionApproveOnce,
    PermissionDecisionReject,
)
from copilot.generated.session_events import (
    PermissionRequest,
    PermissionRequestCustomTool,
    PermissionRequestRead,
    PermissionRequestShell,
)
from pypdf import PdfReader
from sqlmodel import Session

from ..auth import record_audit
from ..config import BACKEND_DIR, get_settings
from ..models import AgentDefinition, Conversation, Message, PendingAction, utcnow
from .agents import clean_enterprise_markdown, get_agent_by_slug
from .features import is_feature_enabled
from .file_store import conv_dir as conversation_dir, extract_xlsx_summary, get_session_file_path, list_session_files, save_text_file
from .providers import ProviderError, get_provider_registry
from .safety import check_destructive_command
from .session_memory import read_session_memory, update_todo_step
from .skill_store import SKILLS_ROOT
from .tools import (
    TOOL_BY_NAME,
    ToolContext,
    custom_tools_for_app,
    describe_action,
    execute_tool,
    schemas_for_mode,
)

logger = logging.getLogger(__name__)

COPILOT_RUNTIME_DIR = BACKEND_DIR / "copilot_runtime"

_client_lock: asyncio.Lock | None = None
_client: CopilotClient | None = None
_cli_status_cache: dict[str, Any] = {}
_THINK_TAG_RE = re.compile(r"<think>.*?</think>\s*", flags=re.DOTALL | re.IGNORECASE)


def _get_lock() -> asyncio.Lock:
    global _client_lock
    if _client_lock is None:
        _client_lock = asyncio.Lock()
    return _client_lock


async def ensure_copilot_client() -> CopilotClient:
    """Lazily start and return the singleton isolated `CopilotClient`."""
    global _client, _cli_status_cache
    async with _get_lock():
        if _client is not None:
            return _client
        COPILOT_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        settings = get_settings()
        client = CopilotClient(
            mode="empty",
            base_directory=str(COPILOT_RUNTIME_DIR),
            log_level=settings.copilot_cli_log_level,  # type: ignore[arg-type]
            client_info=ClientInfo(name="optimus-pfizer-ops", version="0.2.0"),
        )
        await client.start()
        status = await client.get_status()
        _cli_status_cache = {
            "cli_version": getattr(status, "version", "unknown"),
            "protocol_version": getattr(status, "protocol_version", None),
        }
        _client = client
        logger.info(
            "Started official github-copilot-sdk %s (CLI %s, protocol v%s, mode=empty, BYOK)",
            copilot.__version__,
            _cli_status_cache.get("cli_version"),
            _cli_status_cache.get("protocol_version"),
        )
        return _client


async def stop_copilot_client() -> None:
    """Gracefully stop the singleton `CopilotClient` during FastAPI shutdown."""
    global _client
    async with _get_lock():
        if _client is not None:
            try:
                await _client.stop()
            except Exception as exc:  # pragma: no cover - defensive shutdown
                logger.warning("Error stopping CopilotClient: %s", exc)
            finally:
                _client = None


async def get_copilot_sdk_status(ensure_started: bool = False) -> dict[str, Any]:
    """Return runtime health & version telemetry for the official Copilot SDK harness."""
    settings = get_settings()
    base: dict[str, Any] = {
        "engine": settings.harness_engine,
        "package": "github-copilot-sdk",
        "sdk_version": copilot.__version__,
        "cli_version": _cli_status_cache.get("cli_version"),
        "protocol_version": _cli_status_cache.get("protocol_version"),
        "mode": "empty",
        "byok": True,
        "connected": _client is not None,
        "docs": "https://github.com/microsoft/copilot-sdk/blob/main/docs/auth/byok.md",
    }
    if ensure_started and settings.harness_engine == "copilot-sdk" and _client is None:
        try:
            await ensure_copilot_client()
            base["connected"] = True
            base["cli_version"] = _cli_status_cache.get("cli_version")
            base["protocol_version"] = _cli_status_cache.get("protocol_version")
        except Exception as exc:
            base["connected"] = False
            base["error"] = str(exc)
    return base


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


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


def _strip_think_tags(text: str) -> str:
    if not text:
        return ""
    return _THINK_TAG_RE.sub("", text).strip()


_PREMATURE_GIVEUP_RE = re.compile(
    r"(?:"
    r"you(?:'d| would| will| can)\s+(?:need to|want to|have to|check|visit|browse|look|compare|navigate)"
    r"|check the (?:specific|product|official|website|store|apple)"
    r"|depends on current"
    r"|please (?:visit|check|navigate|browse|log ?in)"
    r"|for (?:direct|full|actual|exact|current)[^.\n]{0,40}visit"
    r"|visit the [a-z0-9 _-]{2,35} (?:product |store |main |official )?page"
    r"|not listed (?:here|on this page)"
    r"|look for [\"']?sale"
    r"|manually check"
    r"|i cannot (?:directly )?(?:determine|compare|see|access|find) (?:the )?(?:exact |current )?(?:price|cheapest|lowest|count)"
    r")",
    re.I,
)
_HARD_HANDOFF_RE = re.compile(
    r"(?:for (?:direct|full|actual|exact|current)[^.\n]{0,40}visit|visit the [a-z0-9 _-]{2,35} (?:product |store |main |official )?page|not listed (?:here|on this page))",
    re.I,
)
_PRICE_GOAL_RE = re.compile(r"\b(cheapest|lowest|price|cost|compare|how many|count|find all|find the)\b", re.I)
_MULTI_STEP_GOAL_RE = re.compile(r"(?:https?://|\b(cheapest|lowest|compare|investigate|how many|find all|research|step by step|audit|root cause)\b)", re.I)
_CURRENCY_RE = re.compile(r"\$\s?\d{1,3}(?:,\d{3})*(?:\.\d{2})?")
_META_ALREADY_DONE_RE = re.compile(
    r"(?:already been (?:fully )?(?:executed|completed)|executed in the previous round|completed in the previous (?:round|turn)|previous round \(step|steps? \d+\s*[-–]\s*\d+\s+(?:are\s+)?already completed)",
    re.I,
)


def _looks_like_meta_already_done(draft_text: str) -> bool:
    """Detect meta continuation blurbs that refer back to a previous round instead of delivering the solution."""
    txt = (draft_text or "").strip()
    if not txt:
        return False
    return bool(_META_ALREADY_DONE_RE.search(txt)) and len(txt) < 900


def _requires_task_plan(user_prompt: str) -> bool:
    return bool(_MULTI_STEP_GOAL_RE.search(user_prompt or ""))


def _looks_like_premature_giveup(draft_text: str, tool_trace: list[dict[str, Any]], user_prompt: str) -> bool:
    """Detect when Prime stopped after minimal effort or handed off a URL to the user instead of visiting it."""
    txt = (draft_text or "").strip()
    if not txt:
        return False
    used_browser = any(str(t.get("tool") or "").startswith("browser_") for t in tool_trace)
    has_url = bool(re.search(r"https?://", user_prompt or "", re.I))
    wants_concrete = bool(_PRICE_GOAL_RE.search(user_prompt or ""))
    if not (used_browser or (has_url and wants_concrete)):
        return False
    # Hard hand-off (e.g. "not listed here; visit https://www.apple.com/watch/") is ALWAYS incomplete!
    if _HARD_HANDOFF_RE.search(txt):
        return True
    if _PREMATURE_GIVEUP_RE.search(txt):
        if re.search(r"\b(cheapest|lowest|price|cost)\b", user_prompt or "", re.I):
            distinct_prices = {m.group(0).replace(" ", "") for m in _CURRENCY_RE.finditer(txt)}
            if len(distinct_prices) < 2:
                return True
        elif len(tool_trace) <= 2:
            return True
    if used_browser and len(tool_trace) <= 1 and re.search(r"\b(cheapest|lowest|price|cost)\b", user_prompt or "", re.I):
        if not _CURRENCY_RE.search(txt):
            return True
    return False


def _ollama_reasoning_effort(byok_cfg: dict[str, Any], requested: str | None = None) -> str | None:
    """Resolve effective `reasoning_effort` for Copilot SDK BYOK sessions.

    - Supports explicit user choice (`low` / `medium` / `high`) when compatible with the provider.
    - For Ollama models, only passes `reasoning_effort` to models known to support thinking
      (passing it to non-thinking Ollama models causes HTTP 400).
    - For OpenAI `chat_completions` wire API, omits `reasoning_effort` when tools are active
      to prevent HTTP 400 on reasoning models that require `/v1/responses`.
    """
    req = (requested or "").strip().lower()
    explicit = req if req in ("low", "medium", "high") else None
    ptype = str(byok_cfg.get("provider_type") or "").strip().lower()
    if ptype == "ollama":
        mid = str(byok_cfg.get("model_id") or "").strip().lower()
        if mid.startswith(("qwen3", "muse-glimmer", "deepseek-r1", "qwq", "gpt-oss", "magistral")):
            return explicit or "low"
        return None
    if explicit:
        prov_cfg = byok_cfg.get("provider_config") or {}
        wire_api = str(prov_cfg.get("wire_api") or "").strip().lower()
        if ptype == "openai" and wire_api == "chat_completions":
            return None
        return explicit
    return None


def _build_prompt_and_attachments(
    session: Session,
    conversation_id: int,
    user_msg: Message | None,
    *,
    supports_vision: bool,
    continuation_note: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """Build user prompt text + native Copilot SDK `BlobAttachment`s for screenshots."""
    if user_msg is None:
        return (
            continuation_note
            or "The human-approved action above has completed. Summarize the exact result concisely for the user.",
            [],
        )

    text_blocks: list[str] = [user_msg.content]
    sdk_attachments: list[dict[str, Any]] = []
    attachments = (user_msg.meta or {}).get("attachments") or []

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
                if supports_vision and len(raw) <= 6 * 1024 * 1024:
                    b64 = base64.b64encode(raw).decode("ascii")
                    sdk_attachments.append({
                        "type": "blob",
                        "data": b64,
                        "mimeType": mime,
                        "displayName": sf.filename,
                    })
                    text_blocks.append(
                        f"[Attached Screenshot/Image: {sf.filename} ({mime}, {sf.size_bytes} bytes, saved in sandbox as `{sf.filename}`)]"
                    )
                else:
                    text_blocks.append(
                        f"[Attached Screenshot/Image: {sf.filename} ({mime}, {sf.size_bytes} bytes). "
                        "Note: image pixel inspection is not available with the currently active configuration.]"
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

    return "\n\n".join(b for b in text_blocks if b).strip(), sdk_attachments


def _format_prior_history_block(prior_messages: list[Message], max_items: int = 16) -> str:
    """Format recent PostgreSQL conversation messages so multi-turn memory survives model/agent switches."""
    recent = [m for m in prior_messages if m.role in ("user", "assistant", "tool")][-max_items:]
    if not recent:
        return ""
    lines: list[str] = ["\nPRIOR CONVERSATION HISTORY (most recent turns, oldest first):"]
    for m in recent:
        body = (m.content or "").strip()
        if not body:
            continue
        if len(body) > 1400:
            body = body[:1400] + " ...[truncated]"
        if m.role == "user":
            lines.append(f"User: {body}")
        elif m.role == "assistant":
            lines.append(f"Assistant: {body}")
        elif m.role == "tool":
            lines.append(f"Tool[{m.name or 'tool'}]: {body[:700]}")
    return "\n".join(lines) + "\n"


def _skill_directories_for_session(skill_packages: list[dict[str, Any]]) -> list[str]:
    """Return on-disk Skill Studio directories containing `SKILL.md` for native Copilot SDK discovery."""
    if not skill_packages or not SKILLS_ROOT.exists():
        return []
    has_skill_md = any((SKILLS_ROOT / p["slug"] / "SKILL.md").is_file() for p in skill_packages if p.get("slug"))
    return [str(SKILLS_ROOT)] if has_skill_md else []


def _build_custom_agents_config(
    agent: AgentDefinition,
    all_specialists: list[AgentDefinition],
    exposed_tool_names: set[str],
) -> list[dict[str, Any]]:
    """Convert PostgreSQL Agents Studio definitions into Copilot SDK `CustomAgentConfig` entries."""
    if agent.slug != "prime":
        return []
    out: list[dict[str, Any]] = []
    for sp in all_specialists:
        if not sp.enabled or sp.slug == "prime":
            continue
        sp_tools = [t for t in (sp.tools or []) if t in exposed_tool_names]
        cfg: dict[str, Any] = {
            "name": sp.slug,
            "display_name": sp.name,
            "description": sp.description or f"{sp.name} ({sp.role})",
            "prompt": sp.system_prompt or f"You are {sp.name}, an enterprise operations specialist.",
            "infer": True,
        }
        if sp_tools:
            cfg["tools"] = sp_tools
        out.append(cfg)
    return out


async def _run_sdk_specialist_delegation(
    *,
    client: CopilotClient,
    session: Session,
    conversation: Conversation,
    ctx: ToolContext,
    specialist: AgentDefinition,
    task: str,
    byok: dict[str, Any],
    mode: str,
    db_lock: asyncio.Lock,
    artifacts: list[dict[str, Any]],
    tool_trace: list[dict[str, Any]],
    pending_created: list[PendingAction],
    pending_holder: dict[str, Message | None],
    session_perms: set[str],
    push_sse: Callable[[str], None],
    emit_activity: Callable[..., str],
    icon_for_tool: Callable[[str, str], str],
    owner_agent_for_tool: Callable[[str, str], str],
    skill_dirs: list[str],
    on_approval_pause: Callable[[], None] | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Execute a specialist agent subtask in a dedicated child `CopilotSession` with BYOK."""
    registry = get_provider_registry()
    sub_byok = byok
    if specialist.default_model:
        try:
            sub_byok = registry.build_copilot_byok_config(specialist.default_model)
        except ProviderError:
            sub_byok = byok

    custom_map = custom_tools_for_app(ctx.app)
    allowed = set(specialist.tools or [])
    allowed.discard("delegate_to_agent")
    schemas = schemas_for_mode(
        mode,
        has_app=ctx.app is not None,
        app=ctx.app,
        allowed_tools=allowed if allowed else None,
        include_delegation=False,
        is_first_comer=ctx.is_first_comer,
        allow_dashboard_studio=is_feature_enabled(session, "first_comer_dashboard_studio"),
        allow_code_sandbox=is_feature_enabled(session, "first_comer_code_sandbox"),
    )

    sub_tools, sub_tool_names = _wrap_optimus_tools(
        schemas=schemas,
        custom_map=custom_map,
        session=session,
        conversation=conversation,
        ctx=ctx,
        active_agent=specialist,
        mode=mode,
        db_lock=db_lock,
        artifacts=artifacts,
        tool_trace=tool_trace,
        pending_created=pending_created,
        pending_holder=pending_holder,
        session_perms=session_perms,
        push_sse=push_sse,
        emit_activity=emit_activity,
        icon_for_tool=icon_for_tool,
        owner_agent_for_tool=owner_agent_for_tool,
        delegation_runner=None,
        on_approval_pause=on_approval_pause,
        is_subagent=True,
    )

    sandbox_dir = str(conversation_dir(conversation.id))
    avail = list(sub_tool_names)
    if skill_dirs:
        avail.append("builtin:skill")

    def sub_permission(req: PermissionRequest, _inv: Any) -> Any:
        return _evaluate_sdk_permission(
            req,
            sandbox_dir=sandbox_dir,
            session=session,
            ctx=ctx,
            owner_agent=specialist.name,
            emit_activity=emit_activity,
            push_sse=push_sse,
        )

    sub_prompt = (
        f"{specialist.system_prompt}\n\n"
        f"You are executing a delegated subtask for Prime in {mode} mode.\n"
        f"Application: {ctx.app.name if ctx.app else 'None'} ({ctx.environment}).\n"
        "Use your tools to gather real evidence, never fabricate IDs or values, and return crisp Markdown without emojis."
    )

    child = await client.create_session(
        model=sub_byok["model_id"],
        provider=sub_byok["provider_config"],  # type: ignore[arg-type]
        tools=sub_tools if sub_byok["supports_tools"] else [],
        available_tools=avail if sub_byok["supports_tools"] else [],
        working_directory=sandbox_dir,
        enable_skills=bool(skill_dirs),
        skill_directories=skill_dirs or None,
        system_message={"mode": "replace", "content": sub_prompt},
        reasoning_effort=_ollama_reasoning_effort(sub_byok, reasoning_effort),
        streaming=False,
        on_permission_request=sub_permission,
    )
    try:
        reply = await child.send_and_wait(task, timeout=min(90.0, get_settings().llm_timeout_seconds))
        raw_text = getattr(getattr(reply, "data", None), "content", "") if reply else ""
        cleaned = clean_enterprise_markdown(_strip_think_tags(str(raw_text or "")))
        return {
            "agent": specialist.name,
            "agent_slug": specialist.slug,
            "result": cleaned or f"{specialist.name} completed its step.",
            "pending_approval": bool(pending_created),
        }
    finally:
        try:
            await child.disconnect()
        except Exception:
            pass


def _evaluate_sdk_permission(
    req: PermissionRequest,
    *,
    sandbox_dir: str,
    session: Session,
    ctx: ToolContext,
    owner_agent: str,
    emit_activity: Callable[..., str],
    push_sse: Callable[[str], None],
) -> Any:
    """Official Copilot SDK `on_permission_request` security gate."""
    if isinstance(req, PermissionRequestShell):
        cmd_text = getattr(req, "full_command_text", "") or ""
        blocked_reason = check_destructive_command(cmd_text)
        if blocked_reason:
            push_sse(
                emit_activity(
                    "blocked",
                    "shield",
                    owner_agent,
                    "Blocked destructive shell command",
                    detail=blocked_reason,
                    status="error",
                )
            )
            record_audit(session, ctx.user.id, "command.blocked", "sdk.shell", {"reason": blocked_reason, "payload": cmd_text[:200]})
            session.commit()
            return PermissionDecisionReject(feedback=f"Blocked by Pfizer safety policy: {blocked_reason}")
        return PermissionDecisionReject(
            feedback="Direct host shell execution is disabled. Use Optimus approval-gated tool `run_shell_command`."
        )

    if isinstance(req, PermissionRequestCustomTool):
        tool_name = getattr(req, "tool_name", "") or ""
        args = _parse_args(getattr(req, "args", None))
        if tool_name in ("run_shell_command", "run_python_script"):
            raw_code = str(args.get("command") or args.get("code") or "")
            blocked_reason = check_destructive_command(raw_code)
            if blocked_reason:
                push_sse(
                    emit_activity(
                        "blocked",
                        "shield",
                        owner_agent,
                        f"Blocked destructive command ({tool_name})",
                        detail=blocked_reason,
                        status="error",
                    )
                )
                record_audit(session, ctx.user.id, "command.blocked", tool_name, {"reason": blocked_reason, "payload": raw_code[:200]})
                session.commit()
                return PermissionDecisionReject(feedback=f"Blocked by safety policy: {blocked_reason}")
        return PermissionDecisionApproveOnce()

    if isinstance(req, PermissionRequestRead):
        target_path = str(getattr(req, "resolved_path", None) or getattr(req, "path", "") or "")
        try:
            resolved = Path(target_path).resolve()
            allowed_roots = [Path(sandbox_dir).resolve(), SKILLS_ROOT.resolve()]
            if any(resolved == root or root in resolved.parents for root in allowed_roots):
                return PermissionDecisionApproveOnce()
        except Exception:
            pass
        return PermissionDecisionReject(feedback="File read restricted to conversation sandbox and Skill Studio packages.")

    return PermissionDecisionReject(feedback="Action restricted to Optimus registered sandboxed tools.")


def _wrap_optimus_tools(
    *,
    schemas: list[dict[str, Any]],
    custom_map: dict[str, dict[str, Any]],
    session: Session,
    conversation: Conversation,
    ctx: ToolContext,
    active_agent: AgentDefinition,
    mode: str,
    db_lock: asyncio.Lock,
    artifacts: list[dict[str, Any]],
    tool_trace: list[dict[str, Any]],
    pending_created: list[PendingAction],
    pending_holder: dict[str, Message | None],
    session_perms: set[str],
    push_sse: Callable[[str], None],
    emit_activity: Callable[..., str],
    icon_for_tool: Callable[[str, str], str],
    owner_agent_for_tool: Callable[[str, str], str],
    delegation_runner: Callable[[str, str], Any] | None,
    on_approval_pause: Callable[[], None] | None = None,
    is_subagent: bool = False,
    supports_vision: bool = False,
    latest_visual_qa: dict[str, Any] | None = None,
) -> tuple[list[Tool], list[str]]:
    """Wrap Optimus tool definitions into native `copilot.Tool` instances."""
    sdk_tools: list[Tool] = []
    tool_names: list[str] = []
    schema_inspected = {"done": False}

    for entry in schemas:
        fn = entry.get("function") or {}
        tool_name = str(fn.get("name") or "").strip()
        if not tool_name:
            continue
        description = str(fn.get("description") or "")
        parameters = fn.get("parameters") or {"type": "object", "properties": {}}

        spec = TOOL_BY_NAME.get(tool_name)
        custom_spec = custom_map.get(tool_name)
        tool_kind = (
            spec.kind
            if spec
            else (str(custom_spec.get("kind") or "read") if custom_spec else "read")
        )
        tool_source = (
            spec.source
            if spec
            else (str(custom_spec.get("source") or "Custom") if custom_spec else "Orchestrator")
        )
        owner_agent = owner_agent_for_tool(tool_name, active_agent.name)

        is_write = tool_kind == "write"
        is_session_allowed = tool_name in session_perms or "*" in session_perms
        needs_human_approval = is_write and mode == "Agent" and not is_session_allowed

        def _make_handler(
            _tname: str = tool_name,
            _tkind: str = tool_kind,
            _tsource: str = tool_source,
            _owner: str = owner_agent,
            _is_write: bool = is_write,
        ):
            async def _handler(invocation: ToolInvocation) -> ToolResult:
                call_id = invocation.tool_call_id or f"sdk_{_tname}"
                args = _parse_args(invocation.arguments)

                # Guard Data Analyst SQL sequence (inspect schema before querying)
                if _tname == "inspect_database_schema":
                    schema_inspected["done"] = True
                elif _tname == "run_readonly_sql_query" and not schema_inspected["done"]:
                    hint = {
                        "deferred": True,
                        "message": "Call `inspect_database_schema` first to inspect exact table/column names before running SQL.",
                    }
                    return ToolResult(text_result_for_llm=json.dumps(hint), result_type="success")

                # If an approval-gated write tool has already paused this turn, never execute
                # additional read/delegation tools before the user approves or denies.
                if pending_created and not _is_write:
                    if not is_subagent and on_approval_pause is not None:
                        on_approval_pause()
                    return ToolResult(
                        text_result_for_llm=json.dumps({
                            "status": "paused_for_human_approval",
                            "message": "Turn is paused waiting for user approval of pending action(s). Do not run more tools or finalize yet.",
                        }),
                        result_type="success",
                    )

                # Specialist delegation via child Copilot SDK session
                if _tname == "delegate_to_agent" and delegation_runner is not None:
                    target_slug = str(args.get("agent_slug") or "").strip().lower()
                    sub_task = str(args.get("task") or "").strip()
                    async with db_lock:
                        target = get_agent_by_slug(session, target_slug)
                    if not target or not target.enabled:
                        return ToolResult(
                            text_result_for_llm=json.dumps({"error": f"Specialist agent '{target_slug}' is unavailable or disabled."}),
                            result_type="failure",
                        )
                    push_sse(
                        emit_activity(
                            "delegating",
                            target.icon or "sparkle",
                            target.name,
                            f"Prime delegated subtask to {target.name}",
                            detail=sub_task[:140],
                            status="done",
                        )
                    )
                    pending_before = len(pending_created)
                    sub_res = await delegation_runner(target_slug, sub_task)
                    async with db_lock:
                        session.add(Message(
                            conversation_id=conversation.id,
                            role="tool",
                            tool_call_id=call_id,
                            name=_tname,
                            content=json.dumps(sub_res, default=str),
                        ))
                        session.commit()
                    if len(pending_created) > pending_before and on_approval_pause is not None:
                        on_approval_pause()
                    return ToolResult(text_result_for_llm=json.dumps(sub_res, default=str), result_type="success")

                # Hard destructive command blocker (defense-in-depth alongside on_permission_request)
                if _tname in ("run_shell_command", "run_python_script"):
                    raw_code = str(args.get("command") or args.get("code") or "")
                    blocked_reason = check_destructive_command(raw_code)
                    if blocked_reason:
                        blocked_payload = {"error": f"Blocked by safety policy: {blocked_reason}"}
                        push_sse(
                            emit_activity(
                                "blocked",
                                "shield",
                                _owner,
                                f"Blocked destructive command ({_tname})",
                                detail=blocked_reason,
                                status="error",
                            )
                        )
                        async with db_lock:
                            record_audit(session, ctx.user.id, "command.blocked", _tname, {"reason": blocked_reason, "payload": raw_code[:200]})
                            session.add(Message(
                                conversation_id=conversation.id,
                                role="tool",
                                tool_call_id=call_id,
                                name=_tname,
                                content=json.dumps(blocked_payload),
                            ))
                            session.commit()
                        tool_trace.append({
                            "id": call_id,
                            "tool": _tname,
                            "source": _tsource,
                            "agent": _owner,
                            "kind": "write",
                            "status": "error",
                            "arguments": args,
                        })
                        push_sse(_sse("tool_result", {"id": call_id, "tool": _tname, "source": _tsource, "agent": _owner, "status": "error", "artifact": None}))
                        return ToolResult(
                            text_result_for_llm=json.dumps(blocked_payload),
                            result_type="denied",
                            error=blocked_reason,
                        )

                # Write / command tools
                if _is_write:
                    if mode != "Agent":
                        return ToolResult(
                            text_result_for_llm=json.dumps({"error": "Write and command execution tools are disabled outside Agent mode."}),
                            result_type="denied",
                        )

                    # Already granted "Allow for Session" (specific tool or session-wide wildcard "*")
                    if _tname in session_perms or "*" in session_perms:
                        push_sse(
                            emit_activity(
                                "session_allowed",
                                "shield",
                                _owner,
                                f"Auto-approved via session permission: {_tname}",
                                detail=describe_action(_tname, args, ctx),
                                status="done",
                            )
                        )
                        push_sse(_sse("tool_start", {"id": call_id, "tool": _tname, "source": _tsource, "agent": _owner, "arguments": args}))
                        async with db_lock:
                            result, artifact = await execute_tool(session, ctx, _tname, args)
                            record_audit(session, ctx.user.id, "action.session_allowed", _tname, {"arguments": args, "ok": "error" not in result})
                            session.add(Message(
                                conversation_id=conversation.id,
                                role="tool",
                                tool_call_id=call_id,
                                name=_tname,
                                content=json.dumps(result, default=str),
                                meta={"artifact": artifact, "session_allowed": True} if artifact else {"session_allowed": True},
                            ))
                            session.commit()
                        if artifact:
                            artifacts.append(artifact)
                        tstatus = "error" if "error" in result else "ok"
                        tool_trace.append({
                            "id": call_id,
                            "tool": _tname,
                            "source": _tsource,
                            "agent": _owner,
                            "kind": "write",
                            "status": tstatus,
                            "arguments": args,
                        })
                        push_sse(_sse("tool_result", {"id": call_id, "tool": _tname, "source": _tsource, "agent": _owner, "status": tstatus, "artifact": artifact}))
                        return ToolResult(
                            text_result_for_llm=json.dumps(result, default=str),
                            result_type="failure" if tstatus == "error" else "success",
                        )

                    # Pause for explicit Allow Once / Allow for Session / Reject (is_terminal=True halts turn!)
                    summary = describe_action(_tname, args, ctx)
                    async with db_lock:
                        try:
                            holder_msg = pending_holder.get("assistant_msg")
                            call_entry = {
                                "id": call_id,
                                "type": "function",
                                "function": {"name": _tname, "arguments": json.dumps(args, default=str)},
                            }
                            if holder_msg is None:
                                holder_msg = Message(
                                    conversation_id=conversation.id,
                                    role="assistant",
                                    content="",
                                    tool_calls=[call_entry],
                                    meta={
                                        "mode": mode,
                                        "agent": active_agent.name,
                                        "agent_slug": active_agent.slug,
                                        "engine": "github-copilot-sdk",
                                    },
                                )
                                session.add(holder_msg)
                                session.commit()
                                session.refresh(holder_msg)
                                pending_holder["assistant_msg"] = holder_msg
                            else:
                                existing_calls = list(holder_msg.tool_calls or [])
                                existing_calls.append(call_entry)
                                holder_msg.tool_calls = existing_calls
                                session.add(holder_msg)
                                session.commit()

                            action = PendingAction(
                                conversation_id=conversation.id,
                                message_id=holder_msg.id,
                                tool_call_id=call_id,
                                tool=_tname,
                                arguments=args,
                                summary=summary,
                                status="pending",
                            )
                            session.add(action)
                            record_audit(session, ctx.user.id, "action.proposed", _tname, {"summary": summary, "arguments": args})
                            session.commit()
                            session.refresh(action)
                        except Exception as db_exc:
                            session.rollback()
                            logger.exception("Failed creating PendingAction for %s", _tname)
                            return ToolResult(
                                text_result_for_llm=json.dumps({"error": f"Approval gate failed: {db_exc}"}),
                                result_type="failure",
                                error=str(db_exc),
                            )
                    pending_created.append(action)
                    tool_trace.append({
                        "id": call_id,
                        "tool": _tname,
                        "source": _tsource,
                        "agent": _owner,
                        "kind": "write",
                        "status": "pending_approval",
                        "summary": summary,
                        "action_id": action.id,
                    })
                    push_sse(
                        emit_activity(
                            "approval",
                            "shield",
                            _owner,
                            f"Waiting for your approval: {summary}",
                            detail="Choose Allow Once, Allow for Session, or Reject",
                            status="pending",
                        )
                    )
                    push_sse(
                        _sse(
                            "approval_required",
                            {
                                "action": {
                                    "id": action.id,
                                    "conversation_id": action.conversation_id,
                                    "tool": action.tool,
                                    "source": _tsource,
                                    "agent": _owner,
                                    "summary": action.summary,
                                    "arguments": action.arguments,
                                    "status": action.status,
                                    "can_allow_session": True,
                                }
                            },
                        )
                    )
                    return ToolResult(
                        text_result_for_llm=json.dumps({
                            "status": "awaiting_human_approval",
                            "action_id": action.id,
                            "summary": summary,
                        }),
                        result_type="success",
                    )

                # Read / File / Browser / DQL / SQL / Config / Skill / Memory tool: execute immediately
                step_detail = (
                    str(args.get("goal") or "")
                    or (f"Step {args.get('step_number')} -> {args.get('status')}: {args.get('evidence', '')}" if _tname == "update_todo_step" else "")
                    or str(args.get("heading") or "")
                    or str(args.get("sql") or args.get("dql") or args.get("url") or args.get("query") or args.get("target") or args.get("direction") or args.get("filename") or args.get("number") or "")
                )[:120]
                push_sse(
                    emit_activity(
                        "tool",
                        icon_for_tool(_tname, _tsource),
                        _owner,
                        f"{_owner} running {_tname.replace('_', ' ')}",
                        detail=step_detail,
                        status="done",
                    )
                )
                push_sse(_sse("tool_start", {"id": call_id, "tool": _tname, "source": _tsource, "agent": _owner, "arguments": args}))
                async with db_lock:
                    result, artifact = await execute_tool(session, ctx, _tname, args)
                    record_audit(session, ctx.user.id, "tool.read", _tname, {"agent": _owner, "arguments": args, "ok": "error" not in result})
                    session.add(Message(
                        conversation_id=conversation.id,
                        role="tool",
                        tool_call_id=call_id,
                        name=_tname,
                        content=json.dumps(result, default=str),
                        meta={"artifact": artifact} if artifact else {},
                    ))
                    session.commit()
                if artifact:
                    artifacts.append(artifact)
                tstatus = "error" if "error" in result else "ok"
                tool_trace.append({
                    "id": call_id,
                    "tool": _tname,
                    "source": _tsource,
                    "agent": _owner,
                    "kind": "read",
                    "status": tstatus,
                    "arguments": args,
                })
                push_sse(_sse("tool_result", {"id": call_id, "tool": _tname, "source": _tsource, "agent": _owner, "status": tstatus, "artifact": artifact}))
                if _tname in ("init_task_plan", "update_todo_step") and tstatus == "ok":
                    mem_now = read_session_memory(conversation.id)
                    if mem_now.get("has_todo"):
                        push_sse(
                            _sse(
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
                        )

                # Track DOM + Vision QA results for local HTML artifacts & attach rendered PNG directly
                # to ToolResult.binary_results_for_llm so vision-capable models inspect their own output!
                binary_results: list[ToolBinaryResult] | None = None
                if _tname in ("browser_open", "browser_click", "browser_screenshot") and tstatus == "ok":
                    va = result.get("visual_audit")
                    if isinstance(va, dict):
                        vc = va.get("vision_critique")
                        v_ok = bool(result.get("verified_ok", va.get("passed", True)))
                        if latest_visual_qa is not None:
                            latest_visual_qa["verified_ok"] = v_ok
                            latest_visual_qa["file"] = str(result.get("local_file") or result.get("title") or "")
                            latest_visual_qa["issues"] = list(va.get("issues") or [])
                            latest_visual_qa["console_errors"] = list(result.get("console_errors") or [])
                            latest_visual_qa["vision_critique"] = vc
                        if isinstance(vc, dict):
                            sc = vc.get("score")
                            vc_pass = bool(vc.get("passed"))
                            push_sse(
                                emit_activity(
                                    "vision_qa",
                                    "check" if vc_pass else "alert",
                                    "Vision QA Critic",
                                    f"Vision QA {'passed' if vc_pass else 'flagged defects'} ({sc}/10)",
                                    detail=str(vc.get("summary") or "")[:140],
                                    status="done" if vc_pass else "error",
                                )
                            )
                    if supports_vision and isinstance(artifact, dict) and artifact.get("kind") == "browser_frame":
                        sf_meta = (artifact.get("data") or {}).get("file") or {}
                        sf_id = sf_meta.get("id")
                        if sf_id:
                            try:
                                async with db_lock:
                                    _, png_path = get_session_file_path(session, conversation.id, int(sf_id))
                                if png_path.exists() and png_path.stat().st_size <= 6 * 1024 * 1024:
                                    b64_png = base64.b64encode(png_path.read_bytes()).decode("ascii")
                                    binary_results = [
                                        ToolBinaryResult(
                                            data=b64_png,
                                            mime_type="image/png",
                                            type="image",
                                            description=(
                                                f"Rendered Playwright screenshot ({result.get('local_file') or result.get('title') or sf_meta.get('filename')}). "
                                                "Inspect closely for broken diagrams, overlaps, clipping, or contrast issues before finalizing."
                                            ),
                                        )
                                    ]
                            except Exception:
                                binary_results = None

                return ToolResult(
                    text_result_for_llm=json.dumps(result, default=str),
                    result_type="failure" if tstatus == "error" else "success",
                    binary_results_for_llm=binary_results,
                )

            return _handler

        sdk_tools.append(
            Tool(
                name=tool_name,
                description=description,
                handler=_make_handler(),
                parameters=parameters,
                skip_permission=not is_write,
                defer="never",
                is_terminal=needs_human_approval,
            )
        )
        tool_names.append(tool_name)

    return sdk_tools, tool_names


async def stream_copilot_sdk_turn(
    *,
    session: Session,
    conversation: Conversation,
    ctx: ToolContext,
    agent: AgentDefinition,
    all_specialists: list[AgentDefinition],
    skill_packages: list[dict[str, Any]],
    model_ref: str | None,
    mode: str,
    incident_number: str | None,
    user_msg: Message | None,
    prior_messages: list[Message],
    system_prompt: str,
    allowed_names: set[str] | None,
    emit_activity: Callable[..., str],
    activities: list[dict[str, Any]],
    artifacts: list[dict[str, Any]],
    tool_trace: list[dict[str, Any]],
    pending_created: list[PendingAction],
    icon_for_tool: Callable[[str, str], str],
    owner_agent_for_tool: Callable[[str, str], str],
    derive_skill_and_diagram: Callable[[ToolContext, list[dict[str, Any]], str, str], tuple[str, list[str]]],
    continuation_note: str = "",
    reasoning_effort: str | None = None,
) -> AsyncIterator[str]:
    """Execute one streaming agent turn through official `github-copilot-sdk` with BYOK."""
    registry = get_provider_registry()
    try:
        byok = registry.build_copilot_byok_config(model_ref)
    except ProviderError as exc:
        yield _sse("error", {"message": str(exc)})
        return

    try:
        client = await ensure_copilot_client()
    except Exception as exc:
        yield _sse("error", {"message": f"Prime runtime failed to start: {exc}"})
        return

    session_perms = set(conversation.session_permissions or [])
    sandbox_dir = str(conversation_dir(conversation.id))
    skill_dirs = _skill_directories_for_session(skill_packages)
    custom_map = custom_tools_for_app(ctx.app)
    schemas = schemas_for_mode(
        mode,
        has_app=ctx.app is not None,
        app=ctx.app,
        allowed_tools=allowed_names,
        include_delegation=(agent.slug == "prime" and not ctx.is_first_comer),
        is_first_comer=ctx.is_first_comer,
        allow_dashboard_studio=is_feature_enabled(session, "first_comer_dashboard_studio"),
        allow_code_sandbox=is_feature_enabled(session, "first_comer_code_sandbox"),
    )

    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    db_lock = asyncio.Lock()
    pending_holder: dict[str, Message | None] = {"assistant_msg": None}

    def push_sse(chunk: str) -> None:
        queue.put_nowait(("sse", chunk))

    approval_pause_sent = {"done": False}

    def trigger_approval_pause() -> None:
        if not approval_pause_sent["done"]:
            approval_pause_sent["done"] = True
            queue.put_nowait(("pause_for_approval", None))

    async def _delegate(target_slug: str, sub_task: str) -> dict[str, Any]:
        async with db_lock:
            target = get_agent_by_slug(session, target_slug)
        if not target or not target.enabled:
            return {"error": f"Specialist agent '{target_slug}' is unavailable or disabled."}
        return await _run_sdk_specialist_delegation(
            client=client,
            session=session,
            conversation=conversation,
            ctx=ctx,
            specialist=target,
            task=sub_task,
            byok=byok,
            mode=mode,
            db_lock=db_lock,
            artifacts=artifacts,
            tool_trace=tool_trace,
            pending_created=pending_created,
            pending_holder=pending_holder,
            session_perms=session_perms,
            push_sse=push_sse,
            emit_activity=emit_activity,
            icon_for_tool=icon_for_tool,
            owner_agent_for_tool=owner_agent_for_tool,
            skill_dirs=skill_dirs,
            on_approval_pause=trigger_approval_pause,
            reasoning_effort=reasoning_effort,
        )

    latest_visual_qa: dict[str, Any] = {
        "verified_ok": True,
        "file": "",
        "issues": [],
        "console_errors": [],
        "vision_critique": None,
    }

    sdk_tools, sdk_tool_names = _wrap_optimus_tools(
        schemas=schemas,
        custom_map=custom_map,
        session=session,
        conversation=conversation,
        ctx=ctx,
        active_agent=agent,
        mode=mode,
        db_lock=db_lock,
        artifacts=artifacts,
        tool_trace=tool_trace,
        pending_created=pending_created,
        pending_holder=pending_holder,
        session_perms=session_perms,
        push_sse=push_sse,
        emit_activity=emit_activity,
        icon_for_tool=icon_for_tool,
        owner_agent_for_tool=owner_agent_for_tool,
        delegation_runner=_delegate if agent.slug == "prime" else None,
        on_approval_pause=trigger_approval_pause,
        supports_vision=bool(byok.get("supports_vision")),
        latest_visual_qa=latest_visual_qa,
    )

    avail_tools: list[str] = []
    custom_agents_cfg: list[dict[str, Any]] | None = None
    is_local_ollama = byok.get("provider_type") == "ollama"
    if byok["supports_tools"]:
        avail_tools = list(sdk_tool_names)
        if skill_dirs:
            avail_tools.append("builtin:skill")
        # Cloud models can use native Copilot SDK `builtin:task` subagents; local Ollama models
        # already have our lightweight `delegate_to_agent` tool and stay 5x faster without
        # duplicating 6 full specialist prompts into every turn's prefill.
        if not is_local_ollama:
            ca = _build_custom_agents_config(agent, all_specialists, set(sdk_tool_names))
            if ca:
                custom_agents_cfg = ca
                avail_tools.append("builtin:task")

    prompt_text, sdk_attachments = _build_prompt_and_attachments(
        session,
        conversation.id,
        user_msg,
        supports_vision=bool(byok["supports_vision"]),
        continuation_note=continuation_note,
    )
    history_block = _format_prior_history_block(prior_messages)
    full_system_prompt = system_prompt + (f"\n{history_block}" if history_block else "")

    model_caps = (
        ModelCapabilitiesOverride(supports=ModelSupportsOverride(vision=True))
        if byok["supports_vision"]
        else None
    )

    streamed_chunks: list[str] = []
    final_msg_fallback = {"text": ""}
    reasoning_announced = {"done": False}
    sdk_error_msg = {"text": ""}

    def on_sdk_event(ev: SessionEvent) -> None:
        etype = ev.type
        data = ev.data
        if etype == SessionEventType.ASSISTANT_MESSAGE_DELTA:
            if pending_created:
                trigger_approval_pause()
                return
            delta = getattr(data, "delta_content", "") or ""
            if delta:
                streamed_chunks.append(delta)
                push_sse(_sse("token", {"text": delta}))
        elif etype == SessionEventType.ASSISTANT_MESSAGE:
            if pending_created:
                trigger_approval_pause()
                return
            content = getattr(data, "content", "") or ""
            if content:
                final_msg_fallback["text"] = content
        elif etype == SessionEventType.ASSISTANT_TURN_START:
            if pending_created:
                trigger_approval_pause()
                return
        elif etype == SessionEventType.ASSISTANT_INTENT:
            intent = str(getattr(data, "intent", "") or "").strip()
            if intent:
                push_sse(emit_activity("intent", "sparkle", agent.name, intent, status="done"))
        elif etype == SessionEventType.ASSISTANT_REASONING_DELTA:
            if not reasoning_announced["done"]:
                reasoning_announced["done"] = True
                push_sse(
                    emit_activity(
                        "thinking",
                        "sparkle",
                        agent.name,
                        f"{agent.name} thinking...",
                        status="done",
                    )
                )
        elif etype == SessionEventType.SKILL_INVOKED:
            sk_name = str(getattr(data, "name", "") or "skill")
            push_sse(
                emit_activity(
                    "skill",
                    "book",
                    agent.name,
                    f"Loaded skill: {sk_name}",
                    detail=str(getattr(data, "description", "") or "")[:120],
                    status="done",
                )
            )
        elif etype == SessionEventType.SUBAGENT_STARTED:
            disp = str(getattr(data, "agent_display_name", "") or getattr(data, "agent_name", "Specialist"))
            desc = str(getattr(data, "agent_description", "") or "")
            push_sse(
                emit_activity(
                    "delegating",
                    "star",
                    disp,
                    f"Delegated to {disp}",
                    detail=desc[:120],
                    status="done",
                )
            )
        elif etype == SessionEventType.SUBAGENT_COMPLETED:
            disp = str(getattr(data, "agent_display_name", "") or getattr(data, "agent_name", "Specialist"))
            push_sse(
                emit_activity(
                    "delegating",
                    "check",
                    disp,
                    f"Subagent {disp} completed",
                    status="done",
                )
            )
            if pending_created:
                trigger_approval_pause()
        elif etype == SessionEventType.SUBAGENT_FAILED:
            disp = str(getattr(data, "agent_display_name", "") or getattr(data, "agent_name", "Specialist"))
            err = str(getattr(data, "error", "") or "")
            push_sse(
                emit_activity(
                    "delegating",
                    "alert",
                    disp,
                    f"Subagent {disp} failed",
                    detail=err[:140],
                    status="error",
                )
            )
        elif etype == SessionEventType.TOOL_EXECUTION_PROGRESS:
            msg = str(getattr(data, "progress_message", "") or "").strip()
            if msg:
                push_sse(emit_activity("tool", "sparkle", agent.name, msg[:120], status="done"))
        elif etype == SessionEventType.SESSION_ERROR:
            if pending_created:
                # Intentional abort while pausing for human approval should not surface as an error
                queue.put_nowait(("idle", None))
                return
            sdk_error_msg["text"] = str(getattr(data, "message", "") or "Prime session error")
            queue.put_nowait(("error", sdk_error_msg["text"]))
        elif etype == SessionEventType.SESSION_IDLE:
            queue.put_nowait(("idle", None))

    def on_permission(req: PermissionRequest, _inv: Any) -> Any:
        return _evaluate_sdk_permission(
            req,
            sandbox_dir=sandbox_dir,
            session=session,
            ctx=ctx,
            owner_agent=agent.name,
            emit_activity=emit_activity,
            push_sse=push_sse,
        )

    copilot_session = None
    try:
        copilot_session = await client.create_session(
            model=byok["model_id"],
            provider=byok["provider_config"],  # type: ignore[arg-type]
            tools=sdk_tools if byok["supports_tools"] else [],
            available_tools=avail_tools if byok["supports_tools"] else [],
            custom_agents=custom_agents_cfg,  # type: ignore[arg-type]
            working_directory=sandbox_dir,
            enable_skills=bool(skill_dirs) and not is_local_ollama,
            skill_directories=(skill_dirs or None) if not is_local_ollama else None,
            model_capabilities=model_caps,
            system_message={"mode": "replace", "content": full_system_prompt},
            reasoning_effort=_ollama_reasoning_effort(byok, reasoning_effort),
            streaming=True,
            include_sub_agent_streaming_events=True,
            on_permission_request=on_permission,
            on_event=on_sdk_event,
        )

        settings_obj = get_settings()
        timeout_s = float(settings_obj.llm_timeout_seconds)
        max_rounds = max(1, int(settings_obj.agent_max_continuation_rounds)) if mode == "Agent" else 1
        loop = asyncio.get_running_loop()

        active_prompt = prompt_text
        if mode == "Agent" and not ctx.is_first_comer and agent.slug != "visualizer" and _requires_task_plan(prompt_text):
            existing_mem = read_session_memory(conversation.id)
            if not existing_mem["has_todo"]:
                active_prompt = (
                    f"{prompt_text}\n\n"
                    "[AUTONOMOUS GOAL PROTOCOL: First analyze this request, conclude the exact final goal, and call "
                    "`init_task_plan(goal=..., steps=[...], success_criteria=...)` to create `TODO.md` and update `context.md` "
                    "in your session folder. Then execute EVERY step sequentially using your tools (`browser_open`, `browser_query`, "
                    "`browser_click`, `browser_scroll`, etc.), updating `TODO.md` via `update_todo_step` and saving findings in `context.md`. "
                    "If the initial page only lists accessories or navigation links rather than the actual target product/answer, "
                    "follow the actual product/store link yourself — NEVER tell the user to visit another URL themselves.]"
                )
        active_attachments = sdk_attachments or None
        no_progress_rounds = 0
        visual_refine_rounds = 0
        best_substantive_draft = ""

        for round_idx in range(1, max_rounds + 1):
            streamed_chunks.clear()
            final_msg_fallback["text"] = ""
            sdk_error_msg["text"] = ""
            tools_before_round = len(tool_trace)

            await copilot_session.send(
                active_prompt,
                attachments=active_attachments,  # type: ignore[arg-type]
            )
            active_attachments = None  # Only attach blobs on round 1

            # Activity-resetting idle timeout so active multi-step autonomous runs never get cut off mid-tool!
            round_started = loop.time()
            hard_round_deadline = round_started + max(420.0, timeout_s * 2.5)
            idle_deadline = round_started + timeout_s
            while True:
                now_t = loop.time()
                remaining = max(0.5, min(idle_deadline, hard_round_deadline) - now_t)
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    sdk_error_msg["text"] = f"Request timed out after {int(timeout_s)}s of inactivity. Please try again."
                    try:
                        await copilot_session.abort()
                    except Exception:
                        pass
                    break

                # Reset inactivity timer whenever any tool/token/activity event arrives
                idle_deadline = loop.time() + timeout_s

                if kind == "sse":
                    yield payload
                elif kind == "pause_for_approval":
                    try:
                        await copilot_session.abort()
                    except Exception:
                        pass
                    while not queue.empty():
                        k2, p2 = queue.get_nowait()
                        if k2 == "sse":
                            yield p2
                    break
                elif kind == "error":
                    sdk_error_msg["text"] = str(payload or "Prime session error")
                    break
                elif kind == "idle":
                    while not queue.empty():
                        k2, p2 = queue.get_nowait()
                        if k2 == "sse":
                            yield p2
                    break

            round_raw = "".join(streamed_chunks) or final_msg_fallback["text"]
            round_clean = clean_enterprise_markdown(_strip_think_tags(round_raw))
            if (
                len(round_clean) >= 160
                and not _looks_like_meta_already_done(round_clean)
                and not _looks_like_premature_giveup(round_clean, tool_trace, prompt_text)
            ):
                best_substantive_draft = round_clean

            if pending_created or sdk_error_msg["text"] or round_idx >= max_rounds:
                break

            made_tool_progress = len(tool_trace) > tools_before_round
            no_progress_rounds = 0 if made_tool_progress else (no_progress_rounds + 1)
            if no_progress_rounds >= 2:
                break

            # Autonomous Continuation #0: Mandatory Visual & Vision Self-Critique Refinement Gate!
            # Never deliver a generated HTML visualization/deck/dashboard while DOM or Vision QA failed.
            if latest_visual_qa.get("verified_ok") is False and visual_refine_rounds < 2:
                visual_refine_rounds += 1
                qa_issues = latest_visual_qa.get("issues") or []
                qa_console = latest_visual_qa.get("console_errors") or []
                vc = latest_visual_qa.get("vision_critique") or {}
                issue_lines: list[str] = []
                for idx_i, iss in enumerate(qa_issues[:8], start=1):
                    src = "Vision QA" if iss.get("source") == "vision" else "DOM QA"
                    sl = f"Slide {iss['slide']} " if iss.get("slide") else ""
                    sugg = f" -> Fix: {iss['suggestion']}" if iss.get("suggestion") else ""
                    issue_lines.append(f"{idx_i}. [{src} · {sl}{iss.get('type', 'defect')}] {iss.get('detail', '')}{sugg}")
                for ce in qa_console[:3]:
                    issue_lines.append(f"- [Console Error] {ce}")
                vc_note = (
                    f"\nVision Critic Verdict ({vc.get('score')}/10): {vc.get('summary')}"
                    if isinstance(vc, dict) and vc.get("summary")
                    else ""
                )
                yield emit_activity(
                    "vision_qa",
                    "sparkle",
                    "Vision QA Critic",
                    f"Auto-refining visual (pass {visual_refine_rounds}/2 · {len(qa_issues) + len(qa_console)} defect(s))",
                    detail=(vc.get("summary") if isinstance(vc, dict) else "") or (issue_lines[0][:120] if issue_lines else ""),
                    status="done",
                )
                if streamed_chunks:
                    yield _sse("replace_text", {"text": ""})
                target_file = latest_visual_qa.get("file") or "the generated HTML file"
                active_prompt = (
                    f"STOP — Visual & Vision QA FAILED for `{target_file}` (refinement pass {visual_refine_rounds}/2). "
                    "You MUST NOT finalize or deliver a broken visual to the user!\n"
                    f"{vc_note}\n\n"
                    "Defects detected in the rendered Playwright screenshot(s):\n"
                    + ("\n".join(issue_lines) if issue_lines else "- Visual audit returned verified_ok=false.")
                    + "\n\nFix EVERY defect above right now by regenerating or updating the HTML file "
                    "(`generate_solution_visual`, `generate_html_presentation`, `update_html_dashboard`, or `write_session_file`), "
                    "then call `browser_open` (and test Dark Mode if applicable) to confirm `verified_ok: true` with 0 console and 0 visual/vision issues."
                )
                continue

            mem = read_session_memory(conversation.id)

            # Autonomous Continuation #1: TODO.md still has unchecked steps remaining!
            if mem["has_todo"] and mem["remaining"] > 0:
                mem_tool_names = {"init_task_plan", "update_todo_step", "update_session_context", "read_session_memory"}
                non_mem_tools = [t for t in tool_trace if str(t.get("tool") or "") not in mem_tool_names]
                is_web_goal = bool(re.search(r"https?://", prompt_text or "", re.I)) or any(
                    str(t.get("tool") or "").startswith("browser_") for t in non_mem_tools
                )
                # If this is an internal enterprise investigation where all investigative tools already ran
                # and a rich grounded answer was produced, auto-reconcile TODO.md steps instead of triggering
                # a redundant round that risks overwriting the solution with a meta-blurb!
                if (
                    not is_web_goal
                    and not _looks_like_premature_giveup(round_clean, tool_trace, prompt_text)
                    and len(non_mem_tools) >= max(2, int(mem.get("total") or 1) - 1)
                    and len(round_clean) >= 240
                    and not _looks_like_meta_already_done(round_clean)
                ):
                    pending_steps = [s for s in (mem.get("steps") or []) if s.get("status") not in ("done", "blocked")]
                    for idx_s, st in enumerate(pending_steps):
                        t_ref = non_mem_tools[min(idx_s, len(non_mem_tools) - 1)]
                        ev_note = f"Verified via {str(t_ref.get('tool') or 'tool').replace('_', ' ')}"
                        update_todo_step(
                            session,
                            conversation.id,
                            step_number=int(st.get("step") or (idx_s + 1)),
                            status="done",
                            evidence=ev_note,
                        )
                    mem_synced = read_session_memory(conversation.id)
                    yield _sse("todo_update", {
                        "goal": mem_synced.get("goal") or "",
                        "total": int(mem_synced.get("total") or 0),
                        "completed": int(mem_synced.get("completed") or 0),
                        "remaining": int(mem_synced.get("remaining") or 0),
                        "steps": mem_synced.get("steps") or [],
                    })
                    break

                nxt = mem.get("next_step") or {}
                step_num = nxt.get("step", "?")
                step_txt = str(nxt.get("text") or "")[:90]
                yield emit_activity(
                    "plan",
                    "check",
                    agent.name,
                    f"Continuing plan ({mem['completed']}/{mem['total']} done · Next: Step {step_num})",
                    detail=step_txt,
                    status="done",
                )
                if streamed_chunks:
                    yield _sse("replace_text", {"text": ""})
                active_prompt = (
                    f"You are in autonomous long-running Agent mode (round {round_idx + 1}/{max_rounds}). "
                    f"`TODO.md` still has {mem['remaining']} unfinished step(s):\n\n"
                    f"{mem['todo_md']}\n"
                    f"Execute Step {step_num} now using your tools (`browser_query`, `browser_open`, `browser_click`, `browser_scroll`, or operational tools). "
                    "After completing each step, call `update_todo_step(step_number=..., status='done', evidence=...)` "
                    "(or `status='blocked'` ONLY if genuinely unreachable after trying alternative links/URLs) and log key data into `context.md`. "
                    "Do NOT instruct the user to check manually, and NEVER reply saying 'already executed in the previous round' — "
                    "ALWAYS present the complete, final verified findings, tables, and actionable recommendations in your final answer."
                )
                continue

            # Autonomous Continuation #2: Premature give-up or URL hand-off detected!
            if _looks_like_premature_giveup(round_clean, tool_trace, prompt_text):
                yield emit_activity(
                    "plan",
                    "check",
                    agent.name,
                    "Goal incomplete — following remaining links & continuing autonomously",
                    detail="Inspecting actual product/target pages and updating TODO.md & context.md",
                    status="done",
                )
                if streamed_chunks:
                    yield _sse("replace_text", {"text": ""})
                plan_step_hint = (
                    ""
                    if mem["has_todo"]
                    else "1. Call `init_task_plan(goal=..., steps=[...], success_criteria=...)` to create `TODO.md` and `context.md`.\n"
                )
                active_prompt = (
                    "STOP — your previous draft either gave up early or told the user to visit another page themselves (e.g. 'not listed here, visit ...').\n"
                    "NEVER hand a URL off to the user when you have live browser tools!\n"
                    f"{plan_step_hint}"
                    "Follow the direct product/store URL yourself right now using `browser_open(url=...)` (e.g., if you suggested visiting another page like `/watch/` or `/shop/buy-watch`, open it now!), "
                    "run `browser_query` and/or `browser_scroll` to extract the real product models, exact dollar prices, and direct URLs, "
                    "record them in `context.md` and check off `TODO.md` via `update_todo_step`, and ONLY THEN provide the complete grounded comparison table."
                )
                continue

            break
    except Exception as exc:
        yield _sse("error", {"message": f"Prime execution error: {exc}"})
        return
    finally:
        if copilot_session is not None:
            try:
                await copilot_session.disconnect()
            except Exception:
                pass

    if sdk_error_msg["text"] and not pending_created and not streamed_chunks and not final_msg_fallback["text"]:
        err_reply = (
            "### Request Could Not Complete\n\n"
            f"- **Details:** {sdk_error_msg['text']}\n"
            "- **Next Step:** Please retry your request or simplify the prompt. Any files generated before the interruption remain available below."
        )
        session.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=err_reply,
                meta={
                    "model": byok["model_ref"],
                    "mode": mode,
                    "agent": agent.name,
                    "agent_slug": agent.slug,
                    "error": sdk_error_msg["text"],
                    "artifacts": artifacts,
                    "tool_trace": tool_trace,
                    "activities": activities,
                },
            )
        )
        conversation.updated_at = utcnow()
        session.add(conversation)
        session.commit()
        yield _sse("error", {"message": sdk_error_msg["text"]})
        return

    raw_text = "".join(streamed_chunks) or final_msg_fallback["text"]
    cleaned_text = clean_enterprise_markdown(_strip_think_tags(raw_text))
    if not pending_created and best_substantive_draft and (not cleaned_text or _looks_like_meta_already_done(cleaned_text)):
        cleaned_text = best_substantive_draft
    if not cleaned_text and not pending_created:
        if any(a.get("kind") == "html_preview" for a in artifacts):
            has_vis = any((a.get("data") or {}).get("category") == "visualization" for a in artifacts if a.get("kind") == "html_preview")
            cleaned_text = (
                "### Interactive Visualization Ready\n\n- Your MermaidJS + GSAP solution visualization has been generated and loaded in the **Visualize** tab."
                if has_vis
                else "### Dashboard Ready\n\n- Your interactive HTML dashboard has been generated and loaded in the Live Preview pane."
            )
        elif artifacts:
            cleaned_text = "### Completed\n\n- Generated the requested output artifacts below."
        else:
            cleaned_text = "### No Response Generated\n\n- Prime could not finalize a response for this turn. Please retry or rephrase your request."

    # Emit cleaned text or replace streamed text if Formatting Agent removed emojis/filler/<think>
    if cleaned_text and not streamed_chunks:
        yield _sse("token", {"text": cleaned_text})
    elif streamed_chunks and cleaned_text != "".join(streamed_chunks):
        yield _sse("replace_text", {"text": cleaned_text})

    mem_final = read_session_memory(conversation.id)
    todo_snapshot = (
        {
            "goal": mem_final.get("goal") or "",
            "total": int(mem_final.get("total") or 0),
            "completed": int(mem_final.get("completed") or 0),
            "remaining": int(mem_final.get("remaining") or 0),
            "steps": mem_final.get("steps") or [],
        }
        if mem_final.get("has_todo")
        else None
    )

    # If approval-gated write tool(s) paused the turn, update the persisted assistant turn & emit awaiting_approval
    if pending_created:
        assistant_msg = pending_holder.get("assistant_msg")
        if assistant_msg is None:
            assistant_msg = Message(
                conversation_id=conversation.id,
                role="assistant",
                content=cleaned_text,
            )
            session.add(assistant_msg)
            session.commit()
            session.refresh(assistant_msg)
        else:
            assistant_msg.content = cleaned_text
        assistant_msg.meta = {
            "model": byok["model_ref"],
            "mode": mode,
            "agent": agent.name,
            "agent_slug": agent.slug,
            "engine": "github-copilot-sdk",
            "sdk_version": copilot.__version__,
            "cli_version": _cli_status_cache.get("cli_version"),
            "artifacts": artifacts,
            "tool_trace": tool_trace,
            "activities": activities,
            "todo": todo_snapshot,
        }
        session.add(assistant_msg)
        for act in pending_created:
            if act.message_id != assistant_msg.id:
                act.message_id = assistant_msg.id
                session.add(act)
        conversation.updated_at = utcnow()
        session.add(conversation)
        session.commit()
        yield _sse("done", {
            "conversation_id": conversation.id,
            "message_id": assistant_msg.id,
            "awaiting_approval": True,
            "pending_action_ids": [a.id for a in pending_created],
            "agent": agent.name,
            "agent_slug": agent.slug,
            "artifacts": artifacts,
            "tool_trace": tool_trace,
            "activities": activities,
            "todo": todo_snapshot,
            "files": list_session_files(session, conversation.id),
            "session_permissions": list(conversation.session_permissions or []),
            "model": byok["model_ref"],
            "mode": mode,
            "engine": "github-copilot-sdk",
        })
        return

    # Only report real files explicitly created by the solution (never auto-generate a default .md copy)
    file_artifacts = [
        a for a in artifacts if a.get("kind") in ("file", "html_preview") and isinstance(a.get("data"), dict)
    ]
    file_name = str((file_artifacts[-1].get("data") or {}).get("filename") or "") if file_artifacts else ""

    skill_tier, diagram_steps = derive_skill_and_diagram(ctx, tool_trace, mode, agent.name)
    if cleaned_text:
        yield emit_activity(
            "formatting",
            "layout",
            "Formatting Agent",
            "Polished executive output (emoji-free, structured tables & copyable blocks)",
            status="done",
        )

    session_files = list_session_files(session, conversation.id)
    assistant_msg = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=cleaned_text,
        meta={
            "model": byok["model_ref"],
            "mode": mode,
            "agent": agent.name,
            "agent_slug": agent.slug,
            "engine": "github-copilot-sdk",
            "sdk_version": copilot.__version__,
            "cli_version": _cli_status_cache.get("cli_version"),
            "skill": skill_tier,
            "diagram": diagram_steps,
            "file": file_name,
            "artifacts": artifacts,
            "tool_trace": tool_trace,
            "activities": activities,
            "todo": todo_snapshot,
        },
    )
    session.add(assistant_msg)
    conversation.updated_at = utcnow()
    session.add(conversation)
    session.commit()
    session.refresh(assistant_msg)

    yield _sse("done", {
        "conversation_id": conversation.id,
        "message_id": assistant_msg.id,
        "awaiting_approval": False,
        "pending_action_ids": [],
        "agent": agent.name,
        "agent_slug": agent.slug,
        "skill": skill_tier,
        "diagram": diagram_steps,
        "file": file_name,
        "files": session_files,
        "artifacts": artifacts,
        "tool_trace": tool_trace,
        "activities": activities,
        "todo": todo_snapshot,
        "session_permissions": list(conversation.session_permissions or []),
        "model": byok["model_ref"],
        "mode": mode,
        "engine": "github-copilot-sdk",
    })
