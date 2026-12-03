"""Session-scoped working memory (`context.md`) and step-by-step task tracker (`TODO.md`).

Stored temporarily inside each conversation's unique per-user server folder
(`workspace_files/u{user_id}_s{conv_id}_{token}/`) and automatically pruned after 48 hours.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlmodel import Session

from ..models import Conversation, iso_utc, utcnow
from .file_store import conv_dir, ensure_session_workspace

CONTEXT_FILE = "context.md"
TODO_FILE = "TODO.md"


def _write_memory_file_in_dir(wdir: Path, filename: str, content: str) -> None:
    """Write temporary session memory file directly into a unique server folder."""
    wdir.mkdir(parents=True, exist_ok=True)
    (wdir / filename).write_text(content, encoding="utf-8")


def _write_memory_file(conversation_id: int, filename: str, content: str) -> None:
    """Write temporary session memory file directly into the user's unique server folder."""
    _write_memory_file_in_dir(conv_dir(conversation_id), filename, content)

_TODO_LINE_RE = re.compile(r"^\s*-\s*\[([ xX~!])\]\s*(?:(\d+)\.\s*)?(.*)$")


def parse_todo_markdown(text: str) -> dict[str, Any]:
    """Parse TODO.md into structured step statuses so the agent loop knows what remains."""
    steps: list[dict[str, Any]] = []
    goal = ""
    for line in (text or "").splitlines():
        s = line.strip()
        if s.lower().startswith("**goal:**") or s.lower().startswith("- **goal:**"):
            goal = s.split(":", 1)[1].strip().lstrip("*").strip()
        m = _TODO_LINE_RE.match(line)
        if not m:
            continue
        mark = m.group(1).lower()
        num = int(m.group(2)) if m.group(2) else (len(steps) + 1)
        body = m.group(3).strip()
        status = (
            "done"
            if mark == "x"
            else "in_progress"
            if mark == "~"
            else "blocked"
            if mark == "!"
            else "pending"
        )
        steps.append({"step": num, "status": status, "text": body})

    pending = [st for st in steps if st["status"] in ("pending", "in_progress")]
    done = [st for st in steps if st["status"] == "done"]
    blocked = [st for st in steps if st["status"] == "blocked"]
    return {
        "goal": goal,
        "steps": steps,
        "total": len(steps),
        "completed": len(done),
        "blocked": len(blocked),
        "remaining": len(pending),
        "pending_steps": pending,
        "next_step": pending[0] if pending else None,
        "all_done": len(steps) > 0 and len(pending) == 0,
    }


def read_memory_in_dir(wdir: Path) -> dict[str, Any]:
    """Read `TODO.md` and `context.md` directly from any unique session folder."""
    wdir.mkdir(parents=True, exist_ok=True)
    todo_path = wdir / TODO_FILE
    ctx_path = wdir / CONTEXT_FILE
    todo_md = todo_path.read_text(encoding="utf-8", errors="replace") if todo_path.exists() else ""
    context_md = ctx_path.read_text(encoding="utf-8", errors="replace") if ctx_path.exists() else ""
    parsed = parse_todo_markdown(todo_md)
    return {
        "session_folder": wdir.name,
        "has_todo": bool(todo_md.strip()),
        "has_context": bool(context_md.strip()),
        "todo_md": todo_md,
        "context_md": context_md,
        **parsed,
    }


def read_session_memory(conversation_id: int) -> dict[str, Any]:
    """Read `TODO.md` and `context.md` directly from the conversation's unique session folder."""
    return read_memory_in_dir(conv_dir(conversation_id))


def init_task_plan_in_dir(
    wdir: Path,
    *,
    goal: str,
    steps: list[str],
    success_criteria: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Write `TODO.md` and update `context.md` inside any unique server session folder."""
    clean_goal = (goal or "").strip() or "Complete the user's request thoroughly using grounded tool evidence."
    clean_steps = [str(s).strip() for s in (steps or []) if str(s).strip()][:12]
    if not clean_steps:
        clean_steps = [
            "Inspect current state and gather grounded evidence",
            "Apply requested updates or follow links to verify details",
            "Verify final state and summarize clearly",
        ]

    todo_lines = [
        "# Task Plan (TODO)",
        "",
        f"- **Goal:** {clean_goal}",
    ]
    if success_criteria.strip():
        todo_lines.append(f"- **Success Criteria:** {success_criteria.strip()}")
    todo_lines.extend([
        f"- **Updated (UTC):** {iso_utc(utcnow())}",
        "",
        "## Steps",
        "",
    ])
    for idx, st in enumerate(clean_steps, start=1):
        todo_lines.append(f"- [ ] {idx}. {st}")
    todo_md = "\n".join(todo_lines) + "\n"
    _write_memory_file_in_dir(wdir, TODO_FILE, todo_md)

    ctx_path = wdir / CONTEXT_FILE
    existing_ctx = ctx_path.read_text(encoding="utf-8", errors="replace") if ctx_path.exists() else ""
    goal_block = (
        "## Final Goal\n\n"
        f"{clean_goal}\n"
        + (f"\n**Success Criteria:** {success_criteria.strip()}\n" if success_criteria.strip() else "")
        + (f"\n**Initial Analysis:** {notes.strip()}\n" if notes.strip() else "")
    )
    if "## Final Goal" in existing_ctx and "## Collected Evidence & Findings" in existing_ctx:
        before = existing_ctx.split("## Final Goal", 1)[0]
        after = "## Collected Evidence & Findings" + existing_ctx.split("## Collected Evidence & Findings", 1)[1]
        new_ctx = before + goal_block + "\n" + after
    else:
        new_ctx = (
            f"# Session Context ({wdir.name})\n\n"
            f"- **Updated (UTC):** {iso_utc(utcnow())}\n\n"
            + goal_block
            + "\n## Collected Evidence & Findings\n\n"
        )
    _write_memory_file_in_dir(wdir, CONTEXT_FILE, new_ctx)

    state = read_memory_in_dir(wdir)
    return {
        "status": "plan_initialized",
        "session_folder": state["session_folder"],
        "goal": clean_goal,
        "total_steps": state["total"],
        "remaining_steps": state["remaining"],
        "next_step": state["next_step"],
        "steps": state["steps"],
        "todo_md": todo_md,
    }


def append_context_in_dir(wdir: Path, *, heading: str, content: str) -> dict[str, Any]:
    ctx_path = wdir / CONTEXT_FILE
    existing = (
        ctx_path.read_text(encoding="utf-8", errors="replace")
        if ctx_path.exists()
        else f"# Session Context ({wdir.name})\n\n## Collected Evidence & Findings\n\n"
    )
    clean_heading = (heading or "Observation").strip()
    clean_body = (content or "").strip()
    if not clean_body:
        return {"status": "skipped", "reason": "Empty content."}
    entry = f"### {clean_heading} ({iso_utc(utcnow())})\n{clean_body}\n\n"
    combined = existing.rstrip() + "\n\n" + entry
    if len(combined) > 32000:
        header_end = combined.find("## Collected Evidence & Findings")
        head = combined[: header_end + 36] if header_end != -1 else combined[:2000]
        tail = combined[-28000:]
        combined = head + "\n\n_[Earlier notes compacted]_\n\n" + tail
    _write_memory_file_in_dir(wdir, CONTEXT_FILE, combined)
    return {"status": "context_updated", "session_folder": wdir.name, "bytes": len(combined.encode("utf-8"))}


def update_todo_step_in_dir(
    wdir: Path,
    *,
    step_number: int,
    status: str = "done",
    evidence: str = "",
) -> dict[str, Any]:
    todo_path = wdir / TODO_FILE
    if not todo_path.exists():
        return {"error": "TODO.md has not been initialized yet. Call `init_task_plan` first."}
    st_low = (status or "done").strip().lower()
    mark = (
        "x"
        if st_low in ("done", "complete", "completed", "ok")
        else "~"
        if st_low in ("in_progress", "running", "working")
        else "!"
        if st_low in ("blocked", "failed", "skipped")
        else " "
    )
    lines = todo_path.read_text(encoding="utf-8", errors="replace").splitlines()
    updated = False
    matched_text = ""
    step_idx = 0
    new_lines: list[str] = []
    for ln in lines:
        m = _TODO_LINE_RE.match(ln)
        if m:
            step_idx += 1
            num = int(m.group(2)) if m.group(2) else step_idx
            body = m.group(3).strip()
            base_body = body.split(" — ", 1)[0].strip()
            if num == step_number:
                matched_text = base_body
                note_part = f" — {evidence.strip()[:220]}" if evidence.strip() else ""
                new_lines.append(f"- [{mark}] {num}. {base_body}{note_part}")
                updated = True
                continue
        if ln.startswith("- **Updated (UTC):**"):
            new_lines.append(f"- **Updated (UTC):** {iso_utc(utcnow())}")
            continue
        new_lines.append(ln)
    if not updated:
        return {"error": f"Step {step_number} not found in TODO.md (found {step_idx} steps)."}

    todo_md = "\n".join(new_lines) + "\n"
    _write_memory_file_in_dir(wdir, TODO_FILE, todo_md)
    if evidence.strip():
        append_context_in_dir(
            wdir,
            heading=f"Step {step_number} ({st_low}): {matched_text[:80]}",
            content=evidence.strip(),
        )
    state = read_memory_in_dir(wdir)
    return {
        "status": "step_updated",
        "step_number": step_number,
        "step_status": st_low,
        "completed": state["completed"],
        "remaining": state["remaining"],
        "total": state["total"],
        "all_done": state["all_done"],
        "next_step": state["next_step"],
        "steps": state["steps"],
        "goal": state["goal"],
        "todo_md": todo_md,
    }


def ensure_session_context_initialized(
    session: Session,
    conversation: Conversation,
    *,
    user_name: str,
    user_prompt: str,
) -> dict[str, Any]:
    """Ensure unique session folder & initial `context.md` exist for this conversation."""
    assert conversation.id is not None
    wdir = ensure_session_workspace(session, conversation)
    ctx_path = wdir / CONTEXT_FILE
    if not ctx_path.exists():
        initial_ctx = (
            f"# Session Context ({wdir.name})\n\n"
            f"- **Session Scope:** Temporary per-user server workspace (auto-cleaned after 48 hours)\n"
            f"- **User:** {user_name}\n"
            f"- **Started (UTC):** {iso_utc(utcnow())}\n"
            f"- **Initial Request:** {user_prompt.strip()[:500]}\n\n"
            "## Final Goal\n\n"
            "_Pending task analysis — call `init_task_plan` to finalize goal and checklist._\n\n"
            "## Collected Evidence & Findings\n\n"
        )
        _write_memory_file(conversation.id, CONTEXT_FILE, initial_ctx)
    return read_session_memory(conversation.id)


def init_task_plan(
    session: Session,
    conversation_id: int,
    *,
    goal: str,
    steps: list[str],
    success_criteria: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Write `TODO.md` (step-by-step plan) and update `context.md` with the concluded final goal."""
    clean_goal = (goal or "").strip() or "Complete the user's request thoroughly using grounded tool evidence."
    clean_steps = [str(s).strip() for s in (steps or []) if str(s).strip()][:12]
    if not clean_steps:
        clean_steps = [
            "Inspect target sources or web pages to gather live evidence",
            "Follow relevant links, filters, or details to verify complete data",
            "Compare findings in context.md and deliver verified final answer",
        ]

    todo_lines = [
        "# Task Plan (TODO)",
        "",
        f"- **Goal:** {clean_goal}",
    ]
    if success_criteria.strip():
        todo_lines.append(f"- **Success Criteria:** {success_criteria.strip()}")
    todo_lines.extend([
        f"- **Updated (UTC):** {iso_utc(utcnow())}",
        "",
        "## Steps",
        "",
    ])
    for idx, st in enumerate(clean_steps, start=1):
        todo_lines.append(f"- [ ] {idx}. {st}")
    todo_md = "\n".join(todo_lines) + "\n"

    _write_memory_file(conversation_id, TODO_FILE, todo_md)

    # Update or create context.md with the concluded goal
    wdir = conv_dir(conversation_id)
    ctx_path = wdir / CONTEXT_FILE
    existing_ctx = ctx_path.read_text(encoding="utf-8", errors="replace") if ctx_path.exists() else ""
    goal_block = (
        "## Final Goal\n\n"
        f"{clean_goal}\n"
        + (f"\n**Success Criteria:** {success_criteria.strip()}\n" if success_criteria.strip() else "")
        + (f"\n**Initial Analysis:** {notes.strip()}\n" if notes.strip() else "")
    )
    if "## Final Goal" in existing_ctx and "## Collected Evidence & Findings" in existing_ctx:
        before = existing_ctx.split("## Final Goal", 1)[0]
        after = "## Collected Evidence & Findings" + existing_ctx.split("## Collected Evidence & Findings", 1)[1]
        new_ctx = before + goal_block + "\n" + after
    else:
        new_ctx = (
            f"# Session Context ({wdir.name})\n\n"
            f"- **Updated (UTC):** {iso_utc(utcnow())}\n\n"
            + goal_block
            + "\n## Collected Evidence & Findings\n\n"
        )

    _write_memory_file(conversation_id, CONTEXT_FILE, new_ctx)

    state = read_session_memory(conversation_id)
    return {
        "status": "plan_initialized",
        "session_folder": state["session_folder"],
        "goal": clean_goal,
        "total_steps": state["total"],
        "remaining_steps": state["remaining"],
        "next_step": state["next_step"],
        "todo_md": todo_md,
    }


def update_todo_step(
    session: Session,
    conversation_id: int,
    *,
    step_number: int,
    status: str = "done",
    evidence: str = "",
) -> dict[str, Any]:
    """Update one step in `TODO.md` (`done`, `in_progress`, `blocked`, `pending`) and log evidence to `context.md`."""
    wdir = conv_dir(conversation_id)
    todo_path = wdir / TODO_FILE
    if not todo_path.exists():
        return {"error": "TODO.md has not been initialized yet. Call `init_task_plan` first."}

    st_low = (status or "done").strip().lower()
    mark = (
        "x"
        if st_low in ("done", "complete", "completed", "ok")
        else "~"
        if st_low in ("in_progress", "running", "working")
        else "!"
        if st_low in ("blocked", "failed", "skipped")
        else " "
    )

    lines = todo_path.read_text(encoding="utf-8", errors="replace").splitlines()
    updated = False
    matched_text = ""
    step_idx = 0
    new_lines: list[str] = []
    for ln in lines:
        m = _TODO_LINE_RE.match(ln)
        if m:
            step_idx += 1
            num = int(m.group(2)) if m.group(2) else step_idx
            body = m.group(3).strip()
            # Strip any previous inline note before appending fresh evidence
            base_body = body.split(" — ", 1)[0].strip()
            if num == step_number:
                matched_text = base_body
                note_part = f" — {evidence.strip()[:220]}" if evidence.strip() else ""
                new_lines.append(f"- [{mark}] {num}. {base_body}{note_part}")
                updated = True
                continue
        if ln.startswith("- **Updated (UTC):**"):
            new_lines.append(f"- **Updated (UTC):** {iso_utc(utcnow())}")
            continue
        new_lines.append(ln)

    if not updated:
        return {"error": f"Step {step_number} not found in TODO.md (found {step_idx} steps)."}

    todo_md = "\n".join(new_lines) + "\n"
    _write_memory_file(conversation_id, TODO_FILE, todo_md)

    if evidence.strip():
        append_session_context(
            session,
            conversation_id,
            heading=f"Step {step_number} ({st_low}): {matched_text[:80]}",
            content=evidence.strip(),
        )

    state = read_session_memory(conversation_id)
    return {
        "status": "step_updated",
        "step_number": step_number,
        "step_status": st_low,
        "completed": state["completed"],
        "remaining": state["remaining"],
        "total": state["total"],
        "all_done": state["all_done"],
        "next_step": state["next_step"],
        "todo_md": todo_md,
    }


def append_session_context(
    session: Session,
    conversation_id: int,
    *,
    heading: str,
    content: str,
) -> dict[str, Any]:
    """Append grounded findings, prices, URLs, or intermediate notes to `context.md`."""
    wdir = conv_dir(conversation_id)
    ctx_path = wdir / CONTEXT_FILE
    existing = ctx_path.read_text(encoding="utf-8", errors="replace") if ctx_path.exists() else f"# Session Context ({wdir.name})\n\n## Collected Evidence & Findings\n\n"
    clean_heading = (heading or "Observation").strip()
    clean_body = (content or "").strip()
    if not clean_body:
        return {"status": "skipped", "reason": "Empty content."}

    entry = f"### {clean_heading} ({iso_utc(utcnow())})\n{clean_body}\n\n"
    combined = existing.rstrip() + "\n\n" + entry
    # Keep temporary context.md bounded (~32 KB) while preserving header + most recent findings
    if len(combined) > 32000:
        header_end = combined.find("## Collected Evidence & Findings")
        head = combined[: header_end + 36] if header_end != -1 else combined[:2000]
        tail = combined[-28000:]
        combined = head + "\n\n_[Earlier notes compacted]_\n\n" + tail

    _write_memory_file(conversation_id, CONTEXT_FILE, combined)
    return {
        "status": "context_updated",
        "session_folder": wdir.name,
        "bytes": len(combined.encode("utf-8")),
    }
