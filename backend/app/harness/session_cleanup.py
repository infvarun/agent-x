"""Scheduled automatic cleanup of temporary session folders (48h TTL) and visual-check screenshots (24h / 1-day TTL)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import shutil
import time
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..config import get_settings
from .. import db as db_mod
from ..models import SessionFile, iso_utc, utcnow
from .file_store import _CONV_FOLDER_CACHE, get_workspace_root

logger = logging.getLogger(__name__)

VISUAL_CHECK_TTL_HOURS = 24.0

_LAST_CLEANUP_STATS: dict[str, Any] = {
    "last_run_at": None,
    "removed_count": 0,
    "kept_count": 0,
    "freed_bytes": 0,
    "removed_folders": [],
    "visual_check_ttl_hours": VISUAL_CHECK_TTL_HOURS,
    "visual_checks_removed_files": 0,
    "visual_checks_removed_rows": 0,
    "visual_checks_freed_bytes": 0,
}


def _folder_last_activity_ts(folder: Path) -> tuple[float, int]:
    """Return ``(newest_mtime_epoch, total_size_bytes)`` across a session directory."""
    newest = folder.stat().st_mtime
    total_bytes = 0
    try:
        for p in folder.rglob("*"):
            try:
                st = p.stat()
                if st.st_mtime > newest:
                    newest = st.st_mtime
                if p.is_file():
                    total_bytes += st.st_size
            except OSError:
                continue
    except OSError:
        pass
    return newest, total_bytes


def _is_session_folder(path: Path) -> bool:
    if not path.is_dir():
        return False
    name = path.name
    return (
        name.startswith("conv_")
        or name.startswith("skill_gen_")
        or (name.startswith("u") and ("_s" in name or "_cfg" in name))
    )


def cleanup_expired_session_folders(
    *,
    ttl_hours: float | None = None,
    root: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove temporary session folders whose newest file is older than ``ttl_hours`` (default 48h / 2 days)."""
    settings = get_settings()
    effective_ttl = float(settings.session_workspace_ttl_hours if ttl_hours is None else ttl_hours)
    cutoff = time.time() - (effective_ttl * 3600.0)
    ws_root = (root or get_workspace_root()).resolve()

    removed: list[str] = []
    kept = 0
    freed_bytes = 0

    if ws_root.exists():
        for entry in sorted(ws_root.iterdir()):
            if not _is_session_folder(entry):
                continue
            newest_mtime, size_bytes = _folder_last_activity_ts(entry)
            if newest_mtime < cutoff:
                removed.append(entry.name)
                freed_bytes += size_bytes
                if not dry_run:
                    shutil.rmtree(entry, ignore_errors=True)
                    # Evict from folder cache if present
                    stale_cids = [cid for cid, fname in _CONV_FOLDER_CACHE.items() if fname == entry.name]
                    for cid in stale_cids:
                        _CONV_FOLDER_CACHE.pop(cid, None)
            else:
                kept += 1

    stats = {
        "last_run_at": iso_utc(utcnow()),
        "ttl_hours": effective_ttl,
        "dry_run": dry_run,
        "removed_count": len(removed),
        "kept_count": kept,
        "freed_bytes": freed_bytes,
        "removed_folders": removed[:50],
    }
    if not dry_run:
        _LAST_CLEANUP_STATS.update(stats)
        if removed:
            logger.info(
                "Session cleanup removed %d expired folder(s) (>%.1fh old), freed %d bytes, kept %d active.",
                len(removed),
                effective_ttl,
                freed_bytes,
                kept,
            )
    return stats


def _is_visual_check_file(name: str) -> bool:
    low = (name or "").lower()
    return low.startswith("browser_step_") and low.endswith(".png")


def cleanup_expired_visual_checks(
    *,
    ttl_hours: float = VISUAL_CHECK_TTL_HOURS,
    root: Path | None = None,
    dry_run: bool = False,
    purge_db: bool = True,
) -> dict[str, Any]:
    """Delete automated visual-check screenshots (`browser_step_*.png`) older than 1 day (24h)."""
    effective_ttl = float(ttl_hours)
    cutoff_epoch = time.time() - (effective_ttl * 3600.0)
    cutoff_dt = utcnow() - timedelta(hours=effective_ttl)
    ws_root = (root or get_workspace_root()).resolve()

    removed_files = 0
    kept_files = 0
    freed_bytes = 0
    removed_rows = 0

    if ws_root.exists():
        for folder in sorted(ws_root.iterdir()):
            if not _is_session_folder(folder):
                continue
            try:
                for p in folder.iterdir():
                    if not p.is_file() or not _is_visual_check_file(p.name):
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    if st.st_mtime < cutoff_epoch:
                        removed_files += 1
                        freed_bytes += st.st_size
                        if not dry_run:
                            try:
                                p.unlink(missing_ok=True)
                            except OSError:
                                pass
                    else:
                        kept_files += 1
            except OSError:
                continue

    if purge_db:
        try:
            with Session(db_mod.engine) as s:
                rows = s.exec(
                    select(SessionFile).where(
                        SessionFile.source == "browser",
                    )
                ).all()
                for row in rows:
                    if not _is_visual_check_file(row.filename):
                        continue
                    created = row.created_at
                    if created is not None:
                        created_cmp = created if created.tzinfo else created.replace(tzinfo=cutoff_dt.tzinfo)
                        is_expired = created_cmp < cutoff_dt
                    else:
                        is_expired = False
                    if is_expired:
                        removed_rows += 1
                        if not dry_run:
                            s.delete(row)
                if not dry_run and removed_rows > 0:
                    s.commit()
        except Exception:
            logger.exception("Failed purging expired visual-check SessionFile rows")

    stats = {
        "ttl_hours": effective_ttl,
        "dry_run": dry_run,
        "removed_files": removed_files,
        "kept_files": kept_files,
        "removed_rows": removed_rows,
        "freed_bytes": freed_bytes,
    }
    if not dry_run:
        _LAST_CLEANUP_STATS.update({
            "visual_check_ttl_hours": effective_ttl,
            "visual_checks_removed_files": removed_files,
            "visual_checks_removed_rows": removed_rows,
            "visual_checks_freed_bytes": freed_bytes,
        })
        if removed_files or removed_rows:
            logger.info(
                "Visual-check cleanup removed %d expired PNG file(s) and %d DB row(s) (>%.1fh old), freed %d bytes.",
                removed_files,
                removed_rows,
                effective_ttl,
                freed_bytes,
            )
    return stats


def get_session_cleanup_status(root: Path | None = None) -> dict[str, Any]:
    settings = get_settings()
    ws_root = (root or get_workspace_root()).resolve()
    active_folders = 0
    total_bytes = 0
    if ws_root.exists():
        for entry in ws_root.iterdir():
            if _is_session_folder(entry):
                active_folders += 1
                _, sz = _folder_last_activity_ts(entry)
                total_bytes += sz
    return {
        "ttl_hours": settings.session_workspace_ttl_hours,
        "interval_hours": settings.session_cleanup_interval_hours,
        "active_folders": active_folders,
        "total_bytes": total_bytes,
        **_LAST_CLEANUP_STATS,
    }


async def session_cleanup_loop() -> None:
    """Periodic background task purging expired visual-check PNGs (>24h) and session folders (>48h)."""
    settings = get_settings()
    interval_sec = max(300.0, float(settings.session_cleanup_interval_hours) * 3600.0)
    while True:
        try:
            cleanup_expired_visual_checks()
            cleanup_expired_session_folders()
        except Exception:
            logger.exception("Error during scheduled session workspace cleanup")
        await asyncio.sleep(interval_sec)
