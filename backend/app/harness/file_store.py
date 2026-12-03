"""Per-conversation sandboxed file store for generated reports, scripts, CSVs, and screenshots."""

from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from ..config import BACKEND_DIR
from ..models import Conversation, SessionFile, iso_utc, utcnow

WORKSPACE_ROOT = BACKEND_DIR / "workspace_files"
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB per generated file

# Fast in-process cache mapping conversation_id -> unique per-user folder name
_CONV_FOLDER_CACHE: dict[int, str] = {}


def get_workspace_root() -> Path:
    return WORKSPACE_ROOT


def sanitize_filename(raw: str) -> str:
    name = Path(raw.strip().replace("\\", "/")).name
    name = re.sub(r"[^a-zA-Z0-9._-]+", "_", name).lstrip(".")
    if not name or name in (".", ".."):
        raise ValueError("Invalid filename")
    return name[:120]


def ensure_session_workspace(session: Session, conversation: Conversation) -> Path:
    """Guarantee a unique temporary per-user session folder for ``conversation``.

    Format: ``u{user_id}_s{conversation_id}_{short_token}`` (backward-compatible with
    legacy ``conv_{conversation_id}`` directories if one already exists on disk).
    """
    assert conversation.id is not None
    cid = conversation.id
    root = get_workspace_root()
    root.mkdir(parents=True, exist_ok=True)

    folder = (conversation.workspace_folder or "").strip()
    if not folder:
        legacy = root / f"conv_{cid}"
        if legacy.is_dir():
            folder = legacy.name
        else:
            folder = f"u{conversation.user_id}_s{cid}_{uuid.uuid4().hex[:8]}"
        conversation.workspace_folder = folder
        session.add(conversation)
        session.commit()

    _CONV_FOLDER_CACHE[cid] = folder
    directory = (root / folder).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def conv_dir(conversation_id: int) -> Path:
    root = get_workspace_root()
    root.mkdir(parents=True, exist_ok=True)

    cached = _CONV_FOLDER_CACHE.get(conversation_id)
    if cached:
        directory = (root / cached).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    # Check if a unique per-user session folder (`u*_s{id}_*`) already exists on disk
    matches = sorted(root.glob(f"u*_s{conversation_id}_*"))
    if matches and matches[0].is_dir():
        _CONV_FOLDER_CACHE[conversation_id] = matches[0].name
        return matches[0].resolve()

    directory = (root / f"conv_{conversation_id}").resolve()
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _resolve_safe(conversation_id: int, filename: str) -> tuple[str, Path]:
    safe = sanitize_filename(filename)
    base = conv_dir(conversation_id)
    target = (base / safe).resolve()
    if target.parent != base:
        raise ValueError("Path traversal is not permitted")
    return safe, target


def _guess_mime(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    overrides = {
        ".md": "text/markdown; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".yaml": "text/yaml; charset=utf-8",
        ".yml": "text/yaml; charset=utf-8",
        ".py": "text/x-python; charset=utf-8",
        ".sh": "text/x-shellscript; charset=utf-8",
        ".sql": "text/plain; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".svg": "image/svg+xml",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def file_view(row: SessionFile) -> dict[str, Any]:
    return {
        "id": row.id,
        "conversation_id": row.conversation_id,
        "filename": row.filename,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "description": row.description,
        "source": row.source,
        "download_url": f"/api/conversations/{row.conversation_id}/files/{row.id}/download",
        "preview_url": f"/api/conversations/{row.conversation_id}/files/{row.id}/content",
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def upsert_record(
    session: Session,
    conversation_id: int,
    safe_name: str,
    size_bytes: int,
    description: str = "",
    source: str = "agent",
) -> SessionFile:
    existing = session.exec(
        select(SessionFile).where(
            SessionFile.conversation_id == conversation_id,
            SessionFile.filename == safe_name,
        )
    ).first()
    mime = _guess_mime(safe_name)
    if existing:
        existing.size_bytes = size_bytes
        existing.mime_type = mime
        if description:
            existing.description = description
        existing.source = source
        existing.updated_at = utcnow()
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing

    row = SessionFile(
        conversation_id=conversation_id,
        filename=safe_name,
        mime_type=mime,
        size_bytes=size_bytes,
        description=description,
        source=source,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def save_text_file(
    session: Session,
    conversation_id: int,
    filename: str,
    content: str,
    description: str = "",
    source: str = "agent",
) -> dict[str, Any]:
    if filename.strip().lower().endswith((".html", ".htm")):
        from .gsap_vendor import inline_gsap_in_html

        content = inline_gsap_in_html(content)
    raw_bytes = content.encode("utf-8")
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise ValueError(f"File exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB limit")
    safe, target = _resolve_safe(conversation_id, filename)
    target.write_bytes(raw_bytes)
    row = upsert_record(session, conversation_id, safe, len(raw_bytes), description=description, source=source)
    return file_view(row)


def save_bytes_file(
    session: Session,
    conversation_id: int,
    filename: str,
    data: bytes,
    description: str = "",
    source: str = "browser",
) -> dict[str, Any]:
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"File exceeds {MAX_FILE_BYTES // (1024 * 1024)} MB limit")
    safe, target = _resolve_safe(conversation_id, filename)
    target.write_bytes(data)
    row = upsert_record(session, conversation_id, safe, len(data), description=description, source=source)
    return file_view(row)


def read_text_file(conversation_id: int, filename: str, max_chars: int = 32000) -> str:
    _, target = _resolve_safe(conversation_id, filename)
    if not target.exists():
        raise FileNotFoundError(f"File '{filename}' does not exist in this session")
    return target.read_text(encoding="utf-8", errors="replace")[:max_chars]


def list_session_files(session: Session, conversation_id: int) -> list[dict[str, Any]]:
    rows = session.exec(
        select(SessionFile)
        .where(SessionFile.conversation_id == conversation_id)
        .order_by(col(SessionFile.updated_at).desc())
    ).all()
    return [file_view(r) for r in rows]


def get_session_file_path(session: Session, conversation_id: int, file_id: int) -> tuple[SessionFile, Path] | None:
    row = session.get(SessionFile, file_id)
    if not row or row.conversation_id != conversation_id:
        return None
    _, target = _resolve_safe(conversation_id, row.filename)
    if not target.exists():
        return None
    return row, target


def sync_workspace_files(
    session: Session,
    conversation_id: int,
    before_mtimes: dict[str, float],
    source: str = "script",
) -> list[dict[str, Any]]:
    """Register any files created or modified by a Python script inside the session directory."""
    directory = conv_dir(conversation_id)
    registered: list[dict[str, Any]] = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.name.startswith(".") or path.name == "_runner.py":
            continue
        mtime = path.stat().st_mtime
        if path.name not in before_mtimes or mtime > before_mtimes[path.name]:
            row = upsert_record(
                session,
                conversation_id,
                path.name,
                path.stat().st_size,
                description=f"Generated by Python script ({path.suffix.lstrip('.') or 'file'})",
                source=source,
            )
            registered.append(file_view(row))
    return registered


def extract_xlsx_summary(raw_bytes: bytes, max_sheets: int = 6, max_rows: int = 80) -> str:
    """Extract readable sheet summaries, headers, and preview rows from an Excel (.xlsx) file."""
    import io
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for name in wb.sheetnames[:max_sheets]:
            ws = wb[name]
            rows_out: list[str] = []
            total_rows = 0
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if all(cell is None or str(cell).strip() == "" for cell in row):
                    continue
                total_rows += 1
                if len(rows_out) < max_rows:
                    cells = [str(c).replace("\n", " ").strip()[:80] if c is not None else "" for c in row[:24]]
                    rows_out.append(" | ".join(cells))
                elif r_idx > 2000:
                    break
            header = f"[Sheet: {name} · {total_rows}{'+' if total_rows > max_rows else ''} non-empty rows]"
            parts.append(header + "\n" + ("\n".join(rows_out) if rows_out else "(empty sheet)"))
    finally:
        wb.close()
    return "\n\n".join(parts) or "(Workbook has no readable sheets)"
