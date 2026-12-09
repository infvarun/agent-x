import io
import re
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..auth import get_current_user, is_admin_user
from ..db import engine, get_session
from ..harness.agents import get_agent_by_slug
from ..harness.file_store import ensure_session_workspace, get_session_file_path, list_session_files, save_bytes_file
from ..harness.runtime import stream_action_decision, stream_user_turn
from ..harness.session_memory import read_session_memory
from ..harness.workflow_runtime import stream_workflow_resume, stream_workflow_turn
from ..models import AuditLog, Conversation, Message, PendingAction, SessionFile, TeamApplication, TeamMember, User, iso_utc

router = APIRouter(prefix="/api", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class CreateConversationRequest(BaseModel):
    team_id: int | None = None
    team_app_id: int | None = None
    title: str = "New conversation"


class UpdateConversationRequest(BaseModel):
    title: str | None = None
    pinned: bool | None = None


class SendMessageRequest(BaseModel):
    prompt: str = ""
    mode: str = "Agent"  # Ask | Plan | Agent
    model: str | None = None
    agent_slug: str = "prime"
    incident_number: str | None = None
    environment: str = "Production"
    attachment_ids: list[int] = []
    reasoning_effort: str | None = None
    studio_test: bool = False


class DecideActionRequest(BaseModel):
    approved: bool = True
    decision: str | None = None  # "allow_once" | "allow_session" | "reject"
    comment: str = ""
    model: str | None = None
    mode: str = "Agent"
    agent_slug: str = "prime"
    reasoning_effort: str | None = None
    studio_test: bool = False
    approve_all_pending: bool = False
    reject_all_pending: bool = False


class TableExportRequest(BaseModel):
    headers: list[str] = []
    rows: list[list[str]] = []
    filename: str = "prime-table-export.xlsx"


def _clean_preview(raw: str, limit: int = 160) -> str:
    text = " ".join((raw or "").replace("#", " ").replace("*", " ").replace("`", "").split())
    return (text[:limit] + "...") if len(text) > limit else text


def _conv_summary(
    c: Conversation,
    pending_count: int = 0,
    preview: str = "",
    message_count: int = 0,
    file_count: int = 0,
    has_html: bool = False,
) -> dict[str, Any]:
    return {
        "id": c.id,
        "team_id": c.team_id,
        "team_app_id": c.team_app_id,
        "title": c.title,
        "pinned": c.pinned,
        "session_permissions": list(c.session_permissions or []),
        "workspace_folder": c.workspace_folder or "",
        "pending_actions": pending_count,
        "preview": preview,
        "message_count": message_count,
        "file_count": file_count,
        "has_html": has_html,
        "created_at": iso_utc(c.created_at),
        "updated_at": iso_utc(c.updated_at),
    }


def _action_view(a: PendingAction) -> dict[str, Any]:
    return {
        "id": a.id,
        "conversation_id": a.conversation_id,
        "message_id": a.message_id,
        "tool": a.tool,
        "arguments": a.arguments,
        "summary": a.summary,
        "status": a.status,
        "result": a.result,
        "created_at": iso_utc(a.created_at),
        "decided_at": iso_utc(a.decided_at),
    }


def _message_view(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "tool_calls": m.tool_calls,
        "tool_call_id": m.tool_call_id,
        "name": m.name,
        "meta": m.meta,
        "created_at": iso_utc(m.created_at),
    }


@router.get("/conversations")
def list_conversations(
    team_id: int | None = Query(default=None),
    team_app_id: int | None = Query(default=None),
    home_only: bool = Query(default=False),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if home_only:
        stmt = stmt.where(col(Conversation.team_app_id).is_(None))
    elif team_app_id is not None:
        stmt = stmt.where(Conversation.team_app_id == team_app_id)
    elif team_id is not None:
        stmt = stmt.where(Conversation.team_id == team_id)
    convs = session.exec(stmt.order_by(col(Conversation.updated_at).desc()).limit(50)).all()
    if not convs:
        return []
    conv_ids = [c.id for c in convs]
    pending = session.exec(
        select(PendingAction).where(
            col(PendingAction.conversation_id).in_(conv_ids),
            PendingAction.status == "pending",
        )
    ).all()
    counts: dict[int, int] = {}
    for a in pending:
        counts[a.conversation_id] = counts.get(a.conversation_id, 0) + 1

    # Gather latest readable message preview and turn counts for History Preview Cards
    msgs = session.exec(
        select(Message)
        .where(col(Message.conversation_id).in_(conv_ids))
        .order_by(col(Message.id))
    ).all()
    msg_counts: dict[int, int] = {}
    last_assistant: dict[int, str] = {}
    last_user: dict[int, str] = {}
    for m in msgs:
        if m.role in ("user", "assistant") and (m.content or "").strip():
            msg_counts[m.conversation_id] = msg_counts.get(m.conversation_id, 0) + 1
            if m.role == "assistant":
                last_assistant[m.conversation_id] = m.content
            elif m.role == "user":
                last_user[m.conversation_id] = m.content

    # Track attached/generated files & interactive HTML previews for Home resume cards
    sfiles = session.exec(
        select(SessionFile).where(col(SessionFile.conversation_id).in_(conv_ids))
    ).all()
    file_counts: dict[int, int] = {}
    has_html_map: dict[int, bool] = {}
    for sf in sfiles:
        fname = (sf.filename or "").lower()
        if fname.startswith("browser_step_") or fname in ("operations-summary.md",):
            continue
        file_counts[sf.conversation_id] = file_counts.get(sf.conversation_id, 0) + 1
        if fname.endswith((".html", ".htm")):
            has_html_map[sf.conversation_id] = True

    return [
        _conv_summary(
            c,
            counts.get(c.id, 0),
            preview=_clean_preview(last_assistant.get(c.id) or last_user.get(c.id) or ""),
            message_count=msg_counts.get(c.id, 0),
            file_count=file_counts.get(c.id, 0),
            has_html=has_html_map.get(c.id, False),
        )
        for c in convs
    ]


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: CreateConversationRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    conv = Conversation(
        user_id=user.id,
        team_id=body.team_id,
        team_app_id=body.team_app_id,
        title=body.title.strip() or "New conversation",
    )
    session.add(conv)
    session.commit()
    session.refresh(conv)
    ensure_session_workspace(session, conv)
    return _conv_summary(conv)


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    ensure_session_workspace(session, conv)
    msgs = session.exec(
        select(Message).where(Message.conversation_id == conv.id).order_by(col(Message.id))
    ).all()
    actions = session.exec(
        select(PendingAction).where(PendingAction.conversation_id == conv.id).order_by(col(PendingAction.id))
    ).all()
    msg_views = [_message_view(m) for m in msgs]
    mem = read_session_memory(conv.id)
    if mem.get("has_todo"):
        todo_payload = {
            "goal": mem.get("goal") or "",
            "total": int(mem.get("total") or 0),
            "completed": int(mem.get("completed") or 0),
            "remaining": int(mem.get("remaining") or 0),
            "steps": mem.get("steps") or [],
        }
        for mv in reversed(msg_views):
            if mv["role"] == "assistant":
                meta = dict(mv.get("meta") or {})
                if not meta.get("todo"):
                    meta["todo"] = todo_payload
                    mv["meta"] = meta
                break
    return {
        "conversation": _conv_summary(conv, sum(1 for a in actions if a.status == "pending")),
        "messages": msg_views,
        "actions": [_action_view(a) for a in actions],
        "files": list_session_files(session, conv.id),
    }


@router.post("/conversations/{conversation_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_chat_attachments(
    conversation_id: int,
    files: list[UploadFile] = File(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    """Upload screenshots or files pasted/dropped into the Chat Input Box into the conversation sandbox."""
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")

    saved_items: list[dict[str, Any]] = []
    for up in files:
        if not up or not up.filename:
            continue
        raw = await up.read()
        if len(raw) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"Attachment '{up.filename}' exceeds 20 MB limit")
        info = save_bytes_file(
            session,
            conv.id,
            up.filename,
            raw,
            description="User chat attachment",
            source="upload",
        )
        info["is_image"] = str(info.get("mime_type") or "").startswith("image/")
        saved_items.append(info)
    if not saved_items:
        raise HTTPException(status_code=400, detail="No valid attachments uploaded")
    return saved_items


@router.get("/conversations/{conversation_id}/files")
def get_conversation_files(
    conversation_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return list_session_files(session, conv.id)


@router.get("/conversations/{conversation_id}/files/{file_id}/download")
def download_session_file(
    conversation_id: int,
    file_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FileResponse:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    found = get_session_file_path(session, conv.id, file_id)
    if not found:
        raise HTTPException(status_code=404, detail="File not found")
    row, path = found
    return FileResponse(path, media_type=row.mime_type, filename=row.filename)


@router.get("/conversations/{conversation_id}/files/{file_id}/content")
def preview_session_file(
    conversation_id: int,
    file_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FileResponse:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    found = get_session_file_path(session, conv.id, file_id)
    if not found:
        raise HTTPException(status_code=404, detail="File not found")
    row, path = found
    return FileResponse(path, media_type=row.mime_type)


@router.patch("/conversations/{conversation_id}")
def update_conversation(
    conversation_id: int,
    body: UpdateConversationRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if body.title is not None:
        conv.title = body.title.strip() or conv.title
    if body.pinned is not None:
        conv.pinned = body.pinned
    session.add(conv)
    session.commit()
    session.refresh(conv)
    return _conv_summary(conv)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    for row in session.exec(select(SessionFile).where(SessionFile.conversation_id == conv.id)).all():
        session.delete(row)
    for row in session.exec(select(PendingAction).where(PendingAction.conversation_id == conv.id)).all():
        session.delete(row)
    for row in session.exec(select(Message).where(Message.conversation_id == conv.id)).all():
        session.delete(row)
    session.delete(conv)
    session.commit()


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: int,
    body: SendMessageRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    conv = session.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    prompt_text = body.prompt.strip()
    attachment_ids = [int(i) for i in (body.attachment_ids or []) if int(i) > 0]
    if not prompt_text and not attachment_ids:
        raise HTTPException(status_code=400, detail="Prompt or attachment is required")
    if not prompt_text and attachment_ids:
        prompt_text = "Analyze the attached screenshot(s) and file(s)."
    mode = body.mode if body.mode in ("Ask", "Plan", "Agent") else "Agent"
    user_id = user.id

    async def event_stream():
        with Session(engine) as s:
            live_conv = s.get(Conversation, conversation_id)
            live_user = s.get(User, user_id)
            if not live_conv or not live_user:
                return
            requested_slug = (body.agent_slug or "prime").strip().lower()
            target_ag = get_agent_by_slug(s, requested_slug) if requested_slug != "prime" else None
            if target_ag and target_ag.kind == "workflow":
                async for chunk in stream_workflow_turn(
                    s,
                    live_conv,
                    live_user,
                    target_ag,
                    prompt=prompt_text,
                    model_ref=body.model,
                    environment=body.environment,
                ):
                    yield chunk
                return

            effective_agent_slug = (
                (body.agent_slug or "prime")
                if (live_conv.team_app_id is not None or body.studio_test or (target_ag and target_ag.kind == "custom"))
                else "prime"
            )
            async for chunk in stream_user_turn(
                s,
                live_conv,
                live_user,
                prompt=prompt_text,
                model_ref=body.model,
                mode=mode,
                agent_slug=effective_agent_slug,
                incident_number=body.incident_number,
                environment=body.environment,
                attachment_ids=attachment_ids,
                reasoning_effort=body.reasoning_effort,
            ):
                yield chunk

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/actions")
def list_actions(
    status_filter: str = Query(default="pending", alias="status"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    stmt = (
        select(PendingAction)
        .join(Conversation, Conversation.id == PendingAction.conversation_id)
        .where(Conversation.user_id == user.id)
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(PendingAction.status == status_filter)
    rows = session.exec(stmt.order_by(col(PendingAction.created_at).desc()).limit(50)).all()
    return [_action_view(a) for a in rows]


@router.post("/actions/{action_id}/decide")
async def decide_action(
    action_id: int,
    body: DecideActionRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> StreamingResponse:
    action = session.get(PendingAction, action_id)
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    conv = session.get(Conversation, action.conversation_id)
    if not conv or conv.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to decide this action")
    if action.status != "pending":
        raise HTTPException(status_code=409, detail=f"Action already {action.status}")
    user_id = user.id

    decision = body.decision
    if decision not in ("allow_once", "allow_session", "reject"):
        decision = "allow_once" if body.approved else "reject"

    async def event_stream():
        with Session(engine) as s:
            live_action = s.get(PendingAction, action_id)
            live_user = s.get(User, user_id)
            if not live_action or not live_user:
                return
            if live_action.tool == "workflow_gate":
                async for chunk in stream_workflow_resume(
                    s,
                    live_action,
                    live_user,
                    approved=decision != "reject",
                    comment=body.comment,
                    model_ref=body.model,
                ):
                    yield chunk
                return

            live_conv_act = s.get(Conversation, live_action.conversation_id)
            effective_agent_slug = (
                (body.agent_slug or "prime")
                if (live_conv_act and live_conv_act.team_app_id is not None)
                else "prime"
            )
            async for chunk in stream_action_decision(
                s,
                live_action,
                live_user,
                approved=decision != "reject",
                decision=decision,
                comment=body.comment,
                model_ref=body.model,
                mode=body.mode,
                agent_slug=effective_agent_slug,
                reasoning_effort=body.reasoning_effort,
                approve_all_pending=bool(body.approve_all_pending),
                reject_all_pending=bool(body.reject_all_pending),
            ):
                yield chunk

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/export/table-xlsx")
def export_table_xlsx(
    body: TableExportRequest,
    _user: User = Depends(get_current_user),
) -> Response:
    """Export any structured Markdown table to a Pfizer-styled native .xlsx workbook."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Table Export"

    header_fill = PatternFill(start_color="0000C9", end_color="0000C9", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    stripe_fill = PatternFill(start_color="F5F7FF", end_color="F5F7FF", fill_type="solid")
    body_font = Font(name="Calibri", size=10.5, color="0F172A")

    col_widths: list[int] = []
    row_offset = 1
    if body.headers:
        ws.append(body.headers)
        for col_idx, val in enumerate(body.headers, start=1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
            col_widths.append(min(54, max(12, len(str(val or "")) + 4)))
        ws.freeze_panes = "A2"
        row_offset = 2

    for r_idx, row in enumerate(body.rows):
        ws.append(row)
        excel_row = row_offset + r_idx
        for col_idx, val in enumerate(row, start=1):
            cell = ws.cell(row=excel_row, column=col_idx)
            cell.font = body_font
            cell.alignment = Alignment(vertical="top", horizontal="left", wrap_text=True)
            if r_idx % 2 == 1:
                cell.fill = stripe_fill
            width_needed = min(56, max(10, len(str(val or "")) + 3))
            if col_idx - 1 < len(col_widths):
                col_widths[col_idx - 1] = max(col_widths[col_idx - 1], width_needed)
            else:
                col_widths.append(width_needed)

    for col_idx, w in enumerate(col_widths, start=1):
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = w

    buf = io.BytesIO()
    wb.save(buf)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", (body.filename or "prime-table-export.xlsx").strip())
    if not safe_name.lower().endswith(".xlsx"):
        safe_name += ".xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.get("/usage")
def get_usage(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict:
    conv_ids = [
        c.id
        for c in session.exec(select(Conversation).where(Conversation.user_id == user.id)).all()
    ]
    responses = (
        len(
            session.exec(
                select(Message.id).where(
                    col(Message.conversation_id).in_(conv_ids),
                    Message.role == "assistant",
                    Message.content != "",
                )
            ).all()
        )
        if conv_ids
        else 0
    )
    tool_calls = (
        len(
            session.exec(
                select(Message.id).where(
                    col(Message.conversation_id).in_(conv_ids),
                    Message.role == "tool",
                )
            ).all()
        )
        if conv_ids
        else 0
    )
    approved = (
        len(
            session.exec(
                select(PendingAction.id).where(
                    col(PendingAction.conversation_id).in_(conv_ids),
                    PendingAction.status == "approved",
                )
            ).all()
        )
        if conv_ids
        else 0
    )
    my_team_ids = [
        m.team_id for m in session.exec(select(TeamMember).where(TeamMember.user_id == user.id)).all()
    ]
    configured_apps = (
        len(
            session.exec(
                select(TeamApplication.id).where(col(TeamApplication.team_id).in_(my_team_ids))
            ).all()
        )
        if my_team_ids
        else 0
    )
    return {
        "conversations": len(conv_ids),
        "responses": responses,
        "tool_calls": tool_calls,
        "approved_writes": approved,
        "teams": len(my_team_ids),
        "configured_apps": configured_apps,
    }


@router.get("/audit")
def list_audit(
    limit: int = Query(default=60, le=200),
    scope: str = Query(default="auto"),  # auto | mine | team | all
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[dict]:
    admin_flag = is_admin_user(user)
    lead_memberships = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user.id,
            TeamMember.role == "lead",
            TeamMember.approval_status == "approved",
        )
    ).all()
    lead_team_ids = [m.team_id for m in lead_memberships]

    eff_scope = (scope or "auto").strip().lower()
    if eff_scope == "auto":
        eff_scope = "all" if admin_flag else ("team" if lead_team_ids else "mine")

    stmt = select(AuditLog).order_by(col(AuditLog.created_at).desc())
    if eff_scope == "all":
        if not admin_flag:
            raise HTTPException(status_code=403, detail="Platform-wide audit log is restricted to Admins.")
    elif eff_scope == "team" and lead_team_ids:
        team_user_ids = {user.id}
        members = session.exec(
            select(TeamMember).where(
                col(TeamMember.team_id).in_(lead_team_ids),
                TeamMember.approval_status == "approved",
            )
        ).all()
        for m in members:
            team_user_ids.add(m.user_id)
        stmt = stmt.where(col(AuditLog.user_id).in_(list(team_user_ids)))
    else:
        stmt = stmt.where(AuditLog.user_id == user.id)

    rows = session.exec(stmt.limit(limit)).all()
    users = {u.id: u.name for u in session.exec(select(User)).all()}
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "user": users.get(r.user_id, "System"),
            "action": r.action,
            "target": r.target,
            "detail": r.detail,
            "created_at": iso_utc(r.created_at),
        }
        for r in rows
    ]
