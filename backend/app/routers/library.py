"""Shared Content Library API: share Presentations, Visualizations, Dashboards & HTML files
with specific users, whole teams, or globally across Optimus."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session, col, select

from ..auth import get_current_user, is_admin_user, record_audit
from ..config import BACKEND_DIR
from ..db import get_session
from ..harness.file_store import get_session_file_path, sanitize_filename
from ..models import SharedResource, Team, TeamMember, User, iso_utc, utcnow

router = APIRouter(prefix="/api/library", tags=["library"])

SHARED_LIBRARY_ROOT = BACKEND_DIR / "shared_library"


def _ensure_library_dir() -> Path:
    SHARED_LIBRARY_ROOT.mkdir(parents=True, exist_ok=True)
    return SHARED_LIBRARY_ROOT


class ShareResourceRequest(BaseModel):
    conversation_id: int
    session_file_id: int
    title: str = ""
    resource_type: str = "html"  # presentation | visualization | dashboard | html | file
    visibility: str = "team"  # user | team | global
    shared_with_user_id: int | None = None
    shared_with_team_id: int | None = None
    note: str = ""


class UpdateShareRequest(BaseModel):
    title: str | None = None
    visibility: str | None = None  # user | team | global
    shared_with_user_id: int | None = None
    shared_with_team_id: int | None = None
    note: str | None = None


def _infer_resource_type(filename: str, explicit: str = "") -> str:
    clean = (explicit or "").strip().lower()
    if clean in ("presentation", "visualization", "dashboard", "html", "file"):
        return clean
    low = (filename or "").lower()
    if "presentation" in low or "deck" in low or "slides" in low:
        return "presentation"
    if "visual" in low or "diagram" in low:
        return "visualization"
    if "dashboard" in low or "playground" in low:
        return "dashboard"
    if low.endswith((".html", ".htm")):
        return "html"
    return "file"


def _user_team_ids(session: Session, user_id: int) -> set[int]:
    rows = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user_id,
            TeamMember.approval_status == "approved",
        )
    ).all()
    return {r.team_id for r in rows}


def _can_access_resource(session: Session, user: User, res: SharedResource) -> bool:
    if is_admin_user(user):
        return True
    if res.owner_user_id == user.id:
        return True
    if res.visibility == "global":
        return True
    if res.visibility == "user" and res.shared_with_user_id == user.id:
        return True
    if res.visibility == "team" and res.shared_with_team_id in _user_team_ids(session, user.id):
        return True
    return False


def _person_brief(u: User) -> dict[str, Any]:
    raw_name = (u.name or "").strip()
    first = raw_name.split()[0] if raw_name else (u.email.split("@")[0] if u.email else "User")
    return {
        "id": u.id,
        "name": raw_name or first,
        "first_name": first,
        "email": u.email,
        "network_id": u.network_id,
    }


def _members_by_team(session: Session, users_by_id: dict[int, User]) -> dict[int, list[User]]:
    rows = session.exec(
        select(TeamMember).where(TeamMember.approval_status == "approved")
    ).all()
    grouped: dict[int, list[User]] = {}
    for m in rows:
        u = users_by_id.get(m.user_id)
        if not u:
            continue
        grouped.setdefault(m.team_id, []).append(u)
    for tid in grouped:
        grouped[tid].sort(key=lambda u: (u.name or u.email or "").lower())
    return grouped


def _serialize_resource(
    res: SharedResource,
    *,
    users_by_id: dict[int, User],
    teams_by_id: dict[int, Team],
    members_by_team: dict[int, list[User]] | None = None,
) -> dict[str, Any]:
    owner = users_by_id.get(res.owner_user_id)
    target_user = users_by_id.get(res.shared_with_user_id) if res.shared_with_user_id else None
    target_team = teams_by_id.get(res.shared_with_team_id) if res.shared_with_team_id else None

    shared_with_people: list[dict[str, Any]] = []
    if res.visibility == "global":
        shared_with_label = "Everyone (Global)"
    elif res.visibility == "team" and target_team:
        shared_with_label = f"Team · {target_team.name}"
        team_users = (members_by_team or {}).get(target_team.id, [])
        shared_with_people = [_person_brief(u) for u in team_users]
    elif res.visibility == "user" and target_user:
        shared_with_label = f"{target_user.name} ({target_user.email})"
        shared_with_people = [_person_brief(target_user)]
    else:
        shared_with_label = res.visibility.title()

    return {
        "id": res.id,
        "title": res.title,
        "filename": res.filename,
        "mime_type": res.mime_type,
        "resource_type": res.resource_type,
        "visibility": res.visibility,
        "shared_with_user_id": res.shared_with_user_id,
        "shared_with_team_id": res.shared_with_team_id,
        "shared_with_team_name": target_team.name if target_team else None,
        "shared_with_label": shared_with_label,
        "shared_with_people": shared_with_people,
        "owner": _person_brief(owner) if owner else None,
        "note": res.note,
        "size_bytes": res.size_bytes,
        "preview_url": f"/api/library/{res.id}/content",
        "download_url": f"/api/library/{res.id}/download",
        "created_at": iso_utc(res.created_at),
        "updated_at": iso_utc(res.updated_at),
    }


@router.get("/recipients")
def list_share_recipients(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return directory users and user's approved teams for the Share modal recipient selector."""
    all_users = session.exec(select(User).order_by(col(User.name))).all()
    memberships = session.exec(
        select(TeamMember).where(
            TeamMember.user_id == user.id,
            TeamMember.approval_status == "approved",
        )
    ).all()
    team_ids = [m.team_id for m in memberships]
    role_by_team = {m.team_id: m.role for m in memberships}
    teams = (
        session.exec(select(Team).where(col(Team.id).in_(team_ids)).order_by(col(Team.name))).all()
        if team_ids
        else []
    )
    if is_admin_user(user):
        teams = session.exec(select(Team).where(Team.approval_status == "approved").order_by(col(Team.name))).all()
    return {
        "users": [
            {
                "id": u.id,
                "name": u.name,
                "email": u.email,
                "network_id": u.network_id,
            }
            for u in all_users
            if u.id != user.id
        ],
        "teams": [
            {
                "id": t.id,
                "name": t.name,
                "my_role": role_by_team.get(t.id, "member"),
            }
            for t in teams
        ],
    }


@router.post("/share", status_code=status.HTTP_201_CREATED)
def share_resource(
    body: ShareResourceRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    vis = (body.visibility or "").strip().lower()
    if vis not in ("user", "team", "global"):
        raise HTTPException(status_code=400, detail="Visibility must be 'user', 'team', or 'global'.")

    target_user_id: int | None = None
    target_team_id: int | None = None
    if vis == "user":
        if not body.shared_with_user_id:
            raise HTTPException(status_code=400, detail="Select a user to share with.")
        if not session.get(User, body.shared_with_user_id):
            raise HTTPException(status_code=404, detail="Recipient user not found.")
        target_user_id = body.shared_with_user_id
    elif vis == "team":
        if not body.shared_with_team_id:
            raise HTTPException(status_code=400, detail="Select a team to share with.")
        if not session.get(Team, body.shared_with_team_id):
            raise HTTPException(status_code=404, detail="Target team not found.")
        if not is_admin_user(user) and body.shared_with_team_id not in _user_team_ids(session, user.id):
            raise HTTPException(status_code=403, detail="You can only share with teams you belong to.")
        target_team_id = body.shared_with_team_id

    found = get_session_file_path(session, body.conversation_id, body.session_file_id)
    if not found:
        raise HTTPException(status_code=404, detail="Source file not found in this conversation.")
    sf, src_path = found
    if not src_path.exists() or not src_path.is_file():
        raise HTTPException(status_code=404, detail="Source file is no longer available on disk.")

    safe_name = sanitize_filename(sf.filename)
    storage_name = f"{uuid.uuid4().hex[:12]}_{safe_name}"
    dest_path = _ensure_library_dir() / storage_name
    shutil.copy2(src_path, dest_path)

    clean_title = (body.title or "").strip() or sf.description.strip() or safe_name
    res_type = _infer_resource_type(safe_name, body.resource_type)
    row = SharedResource(
        owner_user_id=user.id,
        conversation_id=body.conversation_id,
        session_file_id=sf.id,
        title=clean_title[:160],
        filename=safe_name,
        mime_type=sf.mime_type or "text/html; charset=utf-8",
        resource_type=res_type,
        visibility=vis,
        shared_with_user_id=target_user_id,
        shared_with_team_id=target_team_id,
        storage_filename=storage_name,
        note=(body.note or "").strip()[:300],
        size_bytes=dest_path.stat().st_size,
    )
    session.add(row)
    session.commit()
    session.refresh(row)

    record_audit(
        session,
        user.id,
        "library.share",
        row.filename,
        {
            "resource_id": row.id,
            "title": row.title,
            "visibility": row.visibility,
            "shared_with_user_id": target_user_id,
            "shared_with_team_id": target_team_id,
        },
    )
    session.commit()

    users_by_id = {u.id: u for u in session.exec(select(User)).all() if u.id is not None}
    teams_by_id = {t.id: t for t in session.exec(select(Team)).all() if t.id is not None}
    mbt = _members_by_team(session, users_by_id)
    return _serialize_resource(row, users_by_id=users_by_id, teams_by_id=teams_by_id, members_by_team=mbt)


@router.get("")
def list_library(
    tab: str = Query(default="shared_by_me"),  # shared_by_me | shared_with_me | global
    q: str = Query(default=""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    all_rows = session.exec(select(SharedResource).order_by(col(SharedResource.created_at).desc())).all()
    users_by_id = {u.id: u for u in session.exec(select(User)).all() if u.id is not None}
    teams_by_id = {t.id: t for t in session.exec(select(Team)).all() if t.id is not None}
    mbt = _members_by_team(session, users_by_id)
    my_teams = _user_team_ids(session, user.id)

    shared_by_me_rows = [r for r in all_rows if r.owner_user_id == user.id]
    shared_with_me_rows = [
        r
        for r in all_rows
        if r.owner_user_id != user.id
        and (
            (r.visibility == "user" and r.shared_with_user_id == user.id)
            or (r.visibility == "team" and r.shared_with_team_id in my_teams)
        )
    ]
    global_rows = [r for r in all_rows if r.visibility == "global"]

    bucket = {
        "shared_by_me": shared_by_me_rows,
        "shared_with_me": shared_with_me_rows,
        "global": global_rows,
    }.get(tab, shared_by_me_rows)

    serialized = [
        _serialize_resource(r, users_by_id=users_by_id, teams_by_id=teams_by_id, members_by_team=mbt)
        for r in bucket
    ]
    needle = q.strip().lower()
    if needle:
        serialized = [
            item
            for item in serialized
            if needle in (item["title"] or "").lower()
            or needle in (item["filename"] or "").lower()
            or needle in (item["resource_type"] or "").lower()
            or needle in (item["shared_with_label"] or "").lower()
            or needle in ((item.get("owner") or {}).get("name") or "").lower()
            or needle in (item["note"] or "").lower()
        ]

    return {
        "tab": tab,
        "total": len(serialized),
        "counts": {
            "shared_by_me": len(shared_by_me_rows),
            "shared_with_me": len(shared_with_me_rows),
            "global": len(global_rows),
        },
        "items": serialized,
    }


@router.patch("/{resource_id}")
def update_shared_resource(
    resource_id: int,
    body: UpdateShareRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    row = session.get(SharedResource, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Shared resource not found.")
    if row.owner_user_id != user.id and not is_admin_user(user):
        raise HTTPException(status_code=403, detail="Only the owner can update sharing settings.")

    if body.title is not None and body.title.strip():
        row.title = body.title.strip()[:160]
    if body.note is not None:
        row.note = body.note.strip()[:300]
    if body.visibility is not None:
        vis = body.visibility.strip().lower()
        if vis not in ("user", "team", "global"):
            raise HTTPException(status_code=400, detail="Visibility must be 'user', 'team', or 'global'.")
        row.visibility = vis
        if vis == "global":
            row.shared_with_user_id = None
            row.shared_with_team_id = None
        elif vis == "team":
            tid = body.shared_with_team_id or row.shared_with_team_id
            if not tid or not session.get(Team, tid):
                raise HTTPException(status_code=400, detail="Select a valid team.")
            row.shared_with_team_id = tid
            row.shared_with_user_id = None
        elif vis == "user":
            uid = body.shared_with_user_id or row.shared_with_user_id
            if not uid or not session.get(User, uid):
                raise HTTPException(status_code=400, detail="Select a valid recipient user.")
            row.shared_with_user_id = uid
            row.shared_with_team_id = None

    row.updated_at = utcnow()
    session.add(row)
    record_audit(
        session,
        user.id,
        "library.update",
        row.filename,
        {"resource_id": row.id, "visibility": row.visibility},
    )
    session.commit()
    session.refresh(row)

    users_by_id = {u.id: u for u in session.exec(select(User)).all() if u.id is not None}
    teams_by_id = {t.id: t for t in session.exec(select(Team)).all() if t.id is not None}
    mbt = _members_by_team(session, users_by_id)
    return _serialize_resource(row, users_by_id=users_by_id, teams_by_id=teams_by_id, members_by_team=mbt)


@router.delete("/{resource_id}", status_code=status.HTTP_204_NO_CONTENT)
def stop_sharing_resource(
    resource_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    row = session.get(SharedResource, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Shared resource not found.")
    if row.owner_user_id != user.id and not is_admin_user(user):
        raise HTTPException(status_code=403, detail="Only the owner or an Admin can stop sharing this resource.")
    if row.storage_filename:
        p = _ensure_library_dir() / row.storage_filename
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    fname = row.filename
    session.delete(row)
    record_audit(session, user.id, "library.unshare", fname, {"resource_id": resource_id})
    session.commit()


@router.get("/{resource_id}/content")
def get_shared_resource_content(
    resource_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    row = session.get(SharedResource, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Shared resource not found.")
    if not _can_access_resource(session, user, row):
        raise HTTPException(status_code=403, detail="Not authorized to view this shared resource.")
    p = _ensure_library_dir() / row.storage_filename
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Shared file missing from storage.")
    return FileResponse(path=str(p), media_type=row.mime_type or "text/html; charset=utf-8")


@router.get("/{resource_id}/download")
def download_shared_resource(
    resource_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    row = session.get(SharedResource, resource_id)
    if not row:
        raise HTTPException(status_code=404, detail="Shared resource not found.")
    if not _can_access_resource(session, user, row):
        raise HTTPException(status_code=403, detail="Not authorized to download this shared resource.")
    p = _ensure_library_dir() / row.storage_filename
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Shared file missing from storage.")
    return FileResponse(path=str(p), filename=row.filename, media_type=row.mime_type or "application/octet-stream")
