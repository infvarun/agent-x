"""Scheduled automatic cleanup of temporary per-user session folders (default TTL: 48 hours / 2 days)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..models import iso_utc, utcnow
from .file_store import _CONV_FOLDER_CACHE, get_workspace_root

logger = logging.getLogger(__name__)

_LAST_CLEANUP_STATS: dict[str, Any] = {
    "last_run_at": None,
    "removed_count": 0,
    "kept_count": 0,
    "freed_bytes": 0,
    "removed_folders": [],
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
    """Periodic background task that purges expired temporary session folders every 2 days (checked every 6h)."""
    settings = get_settings()
    interval_sec = max(300.0, float(settings.session_cleanup_interval_hours) * 3600.0)
    while True:
        try:
            cleanup_expired_session_folders()
        except Exception:
            logger.exception("Error during scheduled session workspace cleanup")
        await asyncio.sleep(interval_sec)
