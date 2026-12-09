"""Agent Studio Phase 2 — Streaming Multi-Step Workflow DAG Validator, Executor & AI Co-Builder.

Supports:
- Sequential chaining, Parallel Fan-Out & Merge (`asyncio.gather`), Conditional If/Else branching
- Guided Connectors & Simple Tools (reusing existing backend tools untouched)
- Parameterized Playwright Browsing Script steps (`{{variable}}` interpolation)
- Interactive Human Approval & User Input Gates (durable pause & resume via `PendingAction`)
- Real-time SSE events for both Agent Studio Live Canvas Replay and Chat/Command Center Step Progress Strip
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

from sqlmodel import Session, col, select

from ..auth import record_audit
from ..models import (
    AgentDefinition,
    Conversation,
    Message,
    PendingAction,
    Team,
    TeamApplication,
    User,
    WorkflowRun,
    WorkflowStepRun,
    iso_utc,
    utcnow,
)
from .agents import clean_enterprise_markdown, get_agent_by_slug
from .browser_script_studio import run_browser_script_test
from .file_store import save_bytes_file
from .guardrails import evaluate_prompt_guardrail, get_guardrails_policy
from .providers import get_provider_registry
from .tools import ToolContext, execute_tool

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")

WRITE_CAPABILITY_IDS = {"conn_snow_write", "conn_teams_webhook"}

VALID_WORKFLOW_NODE_TYPES = {
    "trigger",
    "connector",
    "tool",
    "agent",
    "condition",
    "approval",
    "parallel",
    "merge",
    "output",
}


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _wf_graph(agent: AgentDefinition) -> dict[str, Any]:
    cfg = agent.canvas_config or {}
    wf = cfg.get("workflow") if isinstance(cfg, dict) else None
    if isinstance(wf, dict):
        return wf
    return {"nodes": [], "edges": []}


def validate_workflow_graph(workflow: dict[str, Any]) -> dict[str, Any]:
    """Validate DAG structure (single Trigger, no cycles, valid endpoints, GxP approval checks)."""
    raw_nodes = workflow.get("nodes") if isinstance(workflow, dict) else []
    raw_edges = workflow.get("edges") if isinstance(workflow, dict) else []
    nodes: list[dict[str, Any]] = [n for n in (raw_nodes or []) if isinstance(n, dict) and n.get("id")]
    edges: list[dict[str, Any]] = [e for e in (raw_edges or []) if isinstance(e, dict) and e.get("source") and e.get("target")]

    errors: list[str] = []
    warnings: list[str] = []
    by_id = {str(n["id"]): n for n in nodes}

    if not nodes:
        errors.append("Workflow must contain at least a Trigger node and one step.")
        return {"valid": False, "errors": errors, "warnings": warnings, "topo_order": []}

    triggers = [n for n in nodes if str(n.get("type")) == "trigger"]
    if len(triggers) == 0:
        errors.append("Workflow requires a Trigger (Start) node.")
    elif len(triggers) > 1:
        errors.append("Workflow should have only one Trigger (Start) node.")

    indeg: dict[str, int] = {nid: 0 for nid in by_id}
    adj: dict[str, list[str]] = {nid: [] for nid in by_id}
    rev_adj: dict[str, list[str]] = {nid: [] for nid in by_id}

    for e in edges:
        src = str(e["source"])
        tgt = str(e["target"])
        if src not in by_id or tgt not in by_id:
            errors.append(f"Edge {src} -> {tgt} references a missing node.")
            continue
        if src == tgt:
            errors.append(f"Self-loop detected on node '{src}'.")
            continue
        adj[src].append(tgt)
        rev_adj[tgt].append(src)
        indeg[tgt] += 1

    # Kahn's topological sort for strict DAG cycle check
    q = deque([nid for nid, d in indeg.items() if d == 0])
    topo: list[str] = []
    while q:
        cur = q.popleft()
        topo.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)

    if len(topo) < len(by_id):
        errors.append("Cycle detected in workflow graph. Workflows must be acyclic (DAG).")

    # Check GxP guardrail warning: write-capable Connector without an upstream Approval Gate
    def _has_upstream_approval(start_id: str) -> bool:
        visited: set[str] = set()
        stack = list(rev_adj.get(start_id, []))
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            if str(by_id.get(cur, {}).get("type")) == "approval":
                return True
            stack.extend(rev_adj.get(cur, []))
        return False

    for nid, node in by_id.items():
        ntype = str(node.get("type") or "")
        if ntype not in VALID_WORKFLOW_NODE_TYPES:
            warnings.append(f"Node '{nid}' uses unrecognized type '{ntype}'.")
        data = node.get("data") or {}
        cap_id = str(data.get("capability_id") or "")
        if ntype in ("connector", "tool") and cap_id in WRITE_CAPABILITY_IDS and not _has_upstream_approval(nid):
            warnings.append(
                f"Step '{data.get('label') or nid}' performs an external write without an upstream Human Approval Gate."
            )
        if ntype == "condition":
            out_edges = [e for e in edges if str(e.get("source")) == nid]
            if len(out_edges) < 2:
                warnings.append(f"Condition '{data.get('label') or nid}' should connect both True and False branches.")

    if not any(str(n.get("type")) == "output" for n in nodes):
        warnings.append("Consider adding an Output Delivery node to format the final workflow result.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "topo_order": topo,
    }


def interpolate_template(template: str, state: dict[str, Any]) -> str:
    """Resolve `{{trigger.prompt}}`, `{{node_id.output}}`, `{{gate_id.user_input}}`, `{{previous.output}}`."""
    if not template or "{{" not in template:
        return template or ""

    def _repl(match: re.Match[str]) -> str:
        path = match.group(1).strip()
        parts = path.split(".")
        cur: Any = state
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return match.group(0)
        if isinstance(cur, (dict, list)):
            return json.dumps(cur, default=str)[:1200]
        return str(cur)

    return _VAR_RE.sub(_repl, template)


def _evaluate_condition_rule(data: dict[str, Any], state: dict[str, Any]) -> tuple[bool, str]:
    """Evaluate a deterministic condition rule cleanly against previous/named step output."""
    rule_mode = str(data.get("condition_mode") or "rule").lower()
    source_key = str(data.get("source_var") or "previous.output")
    haystack = interpolate_template("{{" + source_key + "}}", state)
    if haystack == "{{" + source_key + "}}":
        haystack = str((state.get("previous") or {}).get("output") or (state.get("trigger") or {}).get("prompt") or "")
    low = haystack.lower()

    op = str(data.get("operator") or "contains").lower()
    expected = str(data.get("expected_value") or "").strip()

    if rule_mode == "rule":
        if op == "priority_p1":
            matched = bool(re.search(r"\b(p1|1\s*-\s*critical|critical|sev\s*1|availability)\b", low))
            return matched, f"Checked for P1 / Critical indicators -> {matched}"
        if op == "contains":
            matched = expected.lower() in low if expected else bool(haystack.strip())
            return matched, f"Checked if output contains {expected!r} -> {matched}"
        if op == "not_contains":
            matched = expected.lower() not in low if expected else not bool(haystack.strip())
            return matched, f"Checked if output excludes {expected!r} -> {matched}"
        if op == "equals":
            matched = haystack.strip().lower() == expected.lower()
            return matched, f"Checked equality with {expected!r} -> {matched}"
        if op == "regex":
            try:
                matched = bool(re.search(expected, haystack, flags=re.IGNORECASE))
            except re.error:
                matched = False
            return matched, f"Evaluated regex {expected!r} -> {matched}"
        if op in ("gt", "lt"):
            nums = re.findall(r"-?\d+(?:\.\d+)?", haystack)
            try:
                actual_n = float(nums[0]) if nums else 0.0
                target_n = float(expected or 0)
                matched = actual_n > target_n if op == "gt" else actual_n < target_n
                return matched, f"Compared {actual_n} {'>' if op == 'gt' else '<'} {target_n} -> {matched}"
            except ValueError:
                return False, "Numeric comparison fallback -> False"

    # Plain-English heuristic fallback when AI is unavailable
    q_low = str(data.get("ai_question") or expected or "").lower()
    if any(k in q_low for k in ("p1", "critical", "outage", "high risk", "error", "anomaly", "issue", "fail")):
        matched = bool(re.search(r"\b(p1|critical|high|error|outage|degraded|failed|anomaly|5xx|timeout|missing)\b", low))
        return matched, f"Evaluated condition ({q_low[:60]}) -> {matched}"
    return bool(haystack.strip()), "Non-empty input check -> True"


async def _evaluate_condition_node(
    data: dict[str, Any],
    state: dict[str, Any],
    model_ref: str | None,
) -> tuple[bool, str]:
    rule_mode = str(data.get("condition_mode") or "rule").lower()
    if rule_mode != "ai":
        return _evaluate_condition_rule(data, state)

    question = str(data.get("ai_question") or data.get("expected_value") or "").strip()
    source_text = str((state.get("previous") or {}).get("output") or (state.get("trigger") or {}).get("prompt") or "")
    registry = get_provider_registry()
    if not question or (not registry.default_model and not model_ref):
        return _evaluate_condition_rule(data, state)

    sys_msg = (
        "You are a strict boolean workflow router for Pfizer Digital Optimus. "
        "Given CONTEXT and a YES/NO QUESTION, respond ONLY with valid JSON: "
        '{"result": true|false, "reason": "short 1-sentence reason"}.'
    )
    chunks: list[str] = []

    async def _ask() -> str:
        async for ev in registry.stream_chat(
            model_ref or None,
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"QUESTION: {question}\n\nCONTEXT:\n{source_text[:3000]}"},
            ],
            tools=None,
        ):
            if ev.get("type") == "token":
                chunks.append(str(ev.get("text") or ""))
        return "".join(chunks).strip()

    try:
        raw = await asyncio.wait_for(_ask(), timeout=10.0)
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            parsed = json.loads(m.group(0))
            res = bool(parsed.get("result"))
            reason = str(parsed.get("reason") or f"AI evaluated '{question[:50]}' -> {res}")
            return res, reason
    except Exception:
        pass
    return _evaluate_condition_rule(data, state)


async def _run_llm_step(
    *,
    system_prompt: str,
    user_prompt: str,
    model_ref: str | None,
    fallback_text: str,
) -> str:
    registry = get_provider_registry()
    if not registry.default_model and not model_ref:
        return fallback_text
    chunks: list[str] = []

    async def _call() -> str:
        async for ev in registry.stream_chat(
            model_ref or None,
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt[:6000]},
            ],
            tools=None,
        ):
            if ev.get("type") == "token":
                chunks.append(str(ev.get("text") or ""))
        return "".join(chunks).strip()

    try:
        out = await asyncio.wait_for(_call(), timeout=22.0)
        return out or fallback_text
    except Exception:
        return fallback_text


async def _execute_single_node(
    session: Session,
    conv: Conversation,
    user: User,
    ctx: ToolContext,
    node: dict[str, Any],
    state: dict[str, Any],
    model_ref: str | None,
) -> tuple[str, dict[str, Any]]:
    """Execute one non-control workflow node (connector, tool, agent, output, merge) and return (output_text, meta)."""
    ntype = str(node.get("type") or "")
    data = dict(node.get("data") or {})
    label = str(data.get("label") or ntype.title())
    step_prompt_tpl = str(data.get("prompt") or data.get("instructions") or "")
    step_prompt = interpolate_template(step_prompt_tpl, state).strip()
    prev_out = str((state.get("previous") or {}).get("output") or "")
    trig_prompt = str((state.get("trigger") or {}).get("prompt") or "")

    # 1. Trigger node
    if ntype == "trigger":
        return (
            f"Workflow started with prompt: {trig_prompt}"
            + (f" (App: {ctx.app.name})" if ctx.app else ""),
            {"trigger_type": data.get("trigger_type") or "prompt"},
        )

    # 2. Merge / Parallel pass-through
    if ntype in ("parallel", "merge"):
        if ntype == "merge":
            branch_outputs = state.get("_last_parallel_outputs") or []
            if branch_outputs:
                merged = "\n\n".join(
                    f"### {b['label']}\n{b['output']}" for b in branch_outputs
                )
                return merged, {"merged_branches": len(branch_outputs)}
        return prev_out or trig_prompt, {"kind": ntype}

    # 3. Guided Connector or Simple Tool step
    if ntype in ("connector", "tool"):
        cap_id = str(data.get("capability_id") or "")
        cfg = dict(data.get("capability_config") or {})

        # 3a. Parameterized Playwright Browsing Script execution!
        if cap_id == "tool_use_browser" and isinstance(cfg.get("browser_script"), dict):
            raw_steps = cfg["browser_script"].get("steps") or []
            if raw_steps:
                interp_steps = [
                    {
                        **st,
                        "target": interpolate_template(str(st.get("target") or ""), state),
                        "value": interpolate_template(str(st.get("value") or ""), state),
                    }
                    for st in raw_steps
                ]
                bres = await run_browser_script_test(interp_steps)
                saved_file = None
                shot = bres.get("screenshot_data_url")
                if isinstance(shot, str) and shot.startswith("data:image/png;base64,"):
                    try:
                        png_bytes = base64.b64decode(shot.split(",", 1)[1])
                        saved_file = save_bytes_file(
                            session,
                            conv.id,
                            f"workflow_{node['id']}_screenshot.png",
                            png_bytes,
                            description=f"Playwright verification screenshot from {label}",
                            source="browser",
                        )
                    except Exception:
                        pass
                lines = [
                    f"**Playwright Script:** `{cfg['browser_script'].get('name') or label}` "
                    f"({'Passed' if bres.get('ok') else 'Partial'} · {bres.get('total_ms', 0)}ms)",
                    f"**Final Page:** {bres.get('page_title') or bres.get('final_url') or 'N/A'}",
                ]
                for r in bres.get("results") or []:
                    lines.append(f"- Step {r['step_index']} ({r['action']}): **{r['status']}** — {r['detail']}")
                    if r.get("extracted_preview"):
                        lines.append(f"  > {r['extracted_preview'][:320]}")
                return "\n".join(lines), {
                    "capability_id": cap_id,
                    "browser_ok": bool(bres.get("ok")),
                    "screenshot_file": saved_file,
                }

        # 3b. Grounded read execution for ServiceNow / Dynatrace / DB Connectors
        grounded_parts: list[str] = []
        if cap_id == "conn_snow_read":
            if cfg.get("list_queue_tickets", True):
                res_inc, _ = await execute_tool(session, ctx, "list_incidents", {})
                grounded_parts.append(f"ServiceNow Incidents:\n{json.dumps(res_inc, default=str)[:1800]}")
                if "changes" in (cfg.get("ticket_types") or []):
                    res_chg, _ = await execute_tool(session, ctx, "list_changes", {})
                    grounded_parts.append(f"ServiceNow Changes:\n{json.dumps(res_chg, default=str)[:1200]}")
            inc_match = re.search(r"\b(INC\d{4,})\b", f"{trig_prompt} {step_prompt} {prev_out}", flags=re.IGNORECASE)
            if cfg.get("fetch_incident_detail", True) and inc_match:
                res_det, _ = await execute_tool(session, ctx, "get_incident", {"number": inc_match.group(1).upper()})
                grounded_parts.append(f"Incident Detail ({inc_match.group(1).upper()}):\n{json.dumps(res_det, default=str)[:1400]}")
        elif cap_id == "conn_dynatrace_logs":
            res_prob, _ = await execute_tool(session, ctx, "list_dynatrace_problems", {})
            grounded_parts.append(f"Dynatrace Problems:\n{json.dumps(res_prob, default=str)[:1600]}")
            res_met, _ = await execute_tool(session, ctx, "get_dynatrace_metrics", {})
            grounded_parts.append(f"Dynatrace Metrics:\n{json.dumps(res_met, default=str)[:1000]}")
        elif cap_id == "conn_db_readonly":
            res_sch, _ = await execute_tool(session, ctx, "inspect_database_schema", {})
            grounded_parts.append(f"Database Schema:\n{json.dumps(res_sch, default=str)[:1400]}")
        elif cap_id == "conn_snow_write":
            grounded_parts.append(
                f"Prepared ServiceNow Write ({', '.join(cfg.get('write_actions') or ['work_note'])}) "
                f"for queue '{cfg.get('default_queue') or (ctx.app.name if ctx.app else 'Active Queue')}'. "
                f"Payload grounded on prior step findings."
            )
        elif cap_id == "conn_teams_webhook":
            grounded_parts.append(
                f"Prepared Microsoft Teams Adaptive Card for channel **{cfg.get('teams_channel') or '#ops-incident-updates'}** "
                f"(webhook alias `{cfg.get('teams_webhook_alias') or 'TEAMS_WEBHOOK_OPS'}`)."
            )
        elif cap_id == "conn_nas_logs":
            grounded_parts.append(
                f"Inspected NAS log configuration ({', '.join(cfg.get('nas_paths') or ['/mnt/nas/app-logs/*.log'])}, "
                f"mode={cfg.get('nas_mode') or 'tail_errors'})."
            )

        raw_evidence = "\n\n".join(grounded_parts) if grounded_parts else (step_prompt or prev_out or trig_prompt)
        fallback_summary = f"### {label}\n{raw_evidence[:1600]}"
        if grounded_parts and cap_id not in ("conn_snow_write", "conn_teams_webhook"):
            synthesized = await _run_llm_step(
                system_prompt=(
                    f"You are executing the '{label}' step inside a Pfizer Digital Optimus workflow. "
                    "Summarize the grounded tool evidence concisely in clean enterprise Markdown with exact IDs and metrics."
                ),
                user_prompt=f"USER GOAL: {trig_prompt}\nSTEP INSTRUCTIONS: {step_prompt or 'Analyze evidence'}\n\nEVIDENCE:\n{raw_evidence}",
                model_ref=str(data.get("model") or model_ref or "") or None,
                fallback_text=fallback_summary,
            )
            return synthesized, {"capability_id": cap_id, "grounded": True}
        return fallback_summary, {"capability_id": cap_id, "grounded": bool(grounded_parts)}

    # 4. Specialist Agent Step
    if ntype == "agent":
        target_slug = str(data.get("agent_slug") or "itsm")
        target_agent = get_agent_by_slug(session, target_slug)
        ag_name = target_agent.name if target_agent else label
        ag_sys = (
            target_agent.system_prompt
            if target_agent and target_agent.system_prompt
            else f"You are {ag_name}, a Pfizer Digital specialist executing a workflow step."
        )
        # Optionally pull lightweight app context if relevant
        context_block = f"TRIGGER PROMPT: {trig_prompt}\n"
        if prev_out:
            context_block += f"\nPREVIOUS STEP OUTPUT:\n{prev_out[:3000]}\n"
        if step_prompt:
            context_block += f"\nSTEP INSTRUCTIONS:\n{step_prompt}\n"
        fallback = (
            f"**{ag_name}** completed step '{label}'.\n\n"
            + (f"Synthesized context:\n{prev_out[:900]}" if prev_out else f"Processed request: {trig_prompt[:400]}")
        )
        out = await _run_llm_step(
            system_prompt=ag_sys,
            user_prompt=context_block,
            model_ref=str(data.get("model") or (target_agent.default_model if target_agent else "") or model_ref or "") or None,
            fallback_text=fallback,
        )
        return out, {"agent_slug": target_slug, "agent_name": ag_name}

    # 5. Output Delivery Node
    if ntype == "output":
        fmt = str(data.get("output_format") or "Markdown Report")
        all_step_summaries = []
        for k, v in state.items():
            if k in ("trigger", "previous", "_last_parallel_outputs") or not isinstance(v, dict):
                continue
            if v.get("output"):
                all_step_summaries.append(f"### {v.get('label') or k}\n{str(v['output'])[:1400]}")
        compiled = "\n\n".join(all_step_summaries) or prev_out or trig_prompt
        fallback_out = f"## {label} ({fmt})\n\n{compiled}"
        final_md = await _run_llm_step(
            system_prompt=(
                f"You are finalizing a Pfizer Digital Optimus workflow delivery formatted as: {fmt}. "
                "Synthesize all prior step outputs into one crisp, executive-ready, emoji-free Markdown response with clear sections and concrete IDs."
            ),
            user_prompt=f"ORIGINAL REQUEST: {trig_prompt}\n\nWORKFLOW STEP OUTPUTS:\n{compiled[:5000]}",
            model_ref=model_ref,
            fallback_text=fallback_out,
        )
        return clean_enterprise_markdown(final_md), {"output_format": fmt}

    return prev_out or trig_prompt, {}


def _build_tool_context(
    session: Session,
    conv: Conversation,
    user: User,
    environment: str = "Production",
) -> ToolContext:
    team = session.get(Team, conv.team_id) if conv.team_id else None
    app = session.get(TeamApplication, conv.team_app_id) if conv.team_app_id else None
    return ToolContext(
        user=user,
        team=team,
        app=app,
        conversation_id=conv.id or 0,
        environment=environment,
    )


def _persist_step_row(
    session: Session,
    run_id: int,
    node: dict[str, Any],
    *,
    status: str,
    input_preview: str = "",
    output_text: str = "",
    branch_taken: str = "",
    duration_ms: int = 0,
    meta: dict[str, Any] | None = None,
) -> WorkflowStepRun:
    nid = str(node["id"])
    row = session.exec(
        select(WorkflowStepRun).where(
            WorkflowStepRun.run_id == run_id,
            WorkflowStepRun.node_id == nid,
        )
    ).first()
    if not row:
        row = WorkflowStepRun(
            run_id=run_id,
            node_id=nid,
            node_type=str(node.get("type") or ""),
            label=str((node.get("data") or {}).get("label") or nid),
        )
    row.status = status
    if input_preview:
        row.input_preview = input_preview[:600]
    if output_text:
        row.output_text = output_text[:8000]
    if branch_taken:
        row.branch_taken = branch_taken
    row.duration_ms = duration_ms
    if meta:
        row.meta = meta
    row.updated_at = utcnow()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _collect_reachable(start_ids: list[str], adj: dict[str, list[dict[str, Any]]]) -> set[str]:
    visited: set[str] = set()
    q = deque(start_ids)
    while q:
        cur = q.popleft()
        if cur in visited:
            continue
        visited.add(cur)
        for e in adj.get(cur, []):
            q.append(str(e["target"]))
    return visited


async def _execute_dag_from_queue(
    session: Session,
    conv: Conversation,
    user: User,
    workflow_agent: AgentDefinition,
    run: WorkflowRun,
    *,
    start_node_ids: list[str],
    state: dict[str, Any],
    executed: set[str],
    skipped: set[str],
    model_ref: str | None,
    environment: str,
    step_summary_strip: list[dict[str, Any]],
) -> AsyncIterator[str]:
    wf = _wf_graph(workflow_agent)
    nodes = [n for n in (wf.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
    edges = [e for e in (wf.get("edges") or []) if isinstance(e, dict) and e.get("source") and e.get("target")]
    by_id = {str(n["id"]): n for n in nodes}
    out_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in by_id}
    for e in edges:
        s = str(e["source"])
        if s in out_edges:
            out_edges[s].append(e)

    ctx = _build_tool_context(session, conv, user, environment=environment)
    t_run_start = time.perf_counter()
    queue: deque[str] = deque(start_node_ids)
    last_output = str((state.get("previous") or {}).get("output") or "")

    while queue:
        nid = queue.popleft()
        if nid in executed or nid in skipped or nid not in by_id:
            continue
        node = by_id[nid]
        ntype = str(node.get("type") or "")
        data = dict(node.get("data") or {})
        label = str(data.get("label") or ntype.title())

        # 1. Human Approval / Interactive Input Gate -> PAUSE workflow cleanly!
        if ntype == "approval":
            gate_mode = str(data.get("gate_mode") or "approval")  # "approval" | "input"
            gate_question = interpolate_template(
                str(data.get("prompt_question") or data.get("approval_message") or f"Approve continuing workflow at '{label}'?"),
                state,
            )
            _persist_step_row(
                session,
                run.id or 0,
                node,
                status="approval",
                input_preview=last_output[:300],
                output_text=gate_question,
                meta={"gate_mode": gate_mode},
            )
            step_summary_strip.append({
                "node_id": nid,
                "label": label,
                "node_type": ntype,
                "status": "approval",
                "duration_ms": 0,
            })

            # Save assistant pause message + real PendingAction
            pause_msg = Message(
                conversation_id=conv.id or 0,
                role="assistant",
                content=f"**Workflow Paused at {label}**\n\n{gate_question}",
                meta={
                    "agent_slug": workflow_agent.slug,
                    "agent_name": workflow_agent.name,
                    "workflow_run": {
                        "run_id": run.id,
                        "status": "waiting_approval",
                        "steps": step_summary_strip,
                    },
                },
            )
            session.add(pause_msg)
            session.commit()
            session.refresh(pause_msg)

            action = PendingAction(
                conversation_id=conv.id or 0,
                message_id=pause_msg.id,
                tool_call_id=f"wf-gate-{run.id}-{nid}",
                tool="workflow_gate",
                arguments={
                    "workflow_run_id": run.id,
                    "workflow_slug": workflow_agent.slug,
                    "node_id": nid,
                    "gate_mode": gate_mode,
                    "prompt_question": gate_question,
                    "input_placeholder": str(data.get("input_placeholder") or "Enter value or optional reviewer note…"),
                },
                summary=f"[{workflow_agent.name}] {label}: {gate_question[:160]}",
                status="pending",
            )
            session.add(action)
            run.status = "waiting_approval"
            run.paused_node_id = nid
            run.state_json = {
                "state": state,
                "executed": sorted(executed),
                "skipped": sorted(skipped),
                "step_strip": step_summary_strip,
                "remaining_queue": list(queue),
                "environment": environment,
            }
            run.updated_at = utcnow()
            session.add(run)
            session.commit()
            session.refresh(action)

            yield sse("workflow_node_start", {"run_id": run.id, "node_id": nid, "node_type": ntype, "label": label})
            yield sse("approval_required", {
                "action": {
                    "id": action.id,
                    "conversation_id": action.conversation_id,
                    "message_id": action.message_id,
                    "tool": action.tool,
                    "arguments": action.arguments,
                    "summary": action.summary,
                    "status": action.status,
                    "created_at": iso_utc(action.created_at),
                },
                "workflow_run_id": run.id,
                "node_id": nid,
                "gate_mode": gate_mode,
            })
            yield sse("replace_text", {"text": pause_msg.content})
            yield sse("done", {
                "conversation_id": conv.id,
                "agent_slug": workflow_agent.slug,
                "workflow_run_id": run.id,
                "status": "waiting_approval",
                "workflow_steps": step_summary_strip,
            })
            return

        # 2. Parallel Fan-Out Node -> Execute all direct branch targets concurrently via asyncio.gather!
        if ntype == "parallel":
            st_t = time.perf_counter()
            yield sse("workflow_node_start", {"run_id": run.id, "node_id": nid, "node_type": ntype, "label": label})
            branch_edges = out_edges.get(nid, [])
            branch_ids = [str(e["target"]) for e in branch_edges if str(e["target"]) in by_id]
            executed.add(nid)
            _persist_step_row(session, run.id or 0, node, status="done", output_text=f"Fanning out to {len(branch_ids)} parallel branches", duration_ms=5)
            step_summary_strip.append({"node_id": nid, "label": label, "node_type": ntype, "status": "done", "duration_ms": 5})
            yield sse("workflow_node_done", {"run_id": run.id, "node_id": nid, "label": label, "duration_ms": 5, "output_preview": f"Running {len(branch_ids)} branches concurrently"})

            # Run immediate parallel branch nodes concurrently
            for bid in branch_ids:
                bnode = by_id[bid]
                yield sse("workflow_node_start", {"run_id": run.id, "node_id": bid, "node_type": str(bnode.get("type") or ""), "label": str((bnode.get("data") or {}).get("label") or bid)})

            async def _run_branch(bid: str) -> tuple[str, str, dict[str, Any], int, str | None]:
                bt0 = time.perf_counter()
                bnode = by_id[bid]
                try:
                    out_txt, bmeta = await _execute_single_node(session, conv, user, ctx, bnode, state, model_ref)
                    return bid, out_txt, bmeta, int((time.perf_counter() - bt0) * 1000), None
                except Exception as exc:
                    return bid, "", {}, int((time.perf_counter() - bt0) * 1000), str(exc)

            branch_results = await asyncio.gather(*[_run_branch(bid) for bid in branch_ids])
            parallel_outputs: list[dict[str, str]] = []
            next_after_branches: list[str] = []

            for bid, out_txt, bmeta, dur_ms, err in branch_results:
                bnode = by_id[bid]
                blabel = str((bnode.get("data") or {}).get("label") or bid)
                executed.add(bid)
                if err:
                    _persist_step_row(session, run.id or 0, bnode, status="error", output_text=err, duration_ms=dur_ms)
                    step_summary_strip.append({"node_id": bid, "label": blabel, "node_type": str(bnode.get("type") or ""), "status": "error", "duration_ms": dur_ms})
                    yield sse("workflow_node_error", {"run_id": run.id, "node_id": bid, "label": blabel, "error": err})
                else:
                    state[bid] = {"label": blabel, "output": out_txt}
                    parallel_outputs.append({"node_id": bid, "label": blabel, "output": out_txt})
                    _persist_step_row(session, run.id or 0, bnode, status="done", output_text=out_txt, duration_ms=dur_ms, meta=bmeta)
                    step_summary_strip.append({"node_id": bid, "label": blabel, "node_type": str(bnode.get("type") or ""), "status": "done", "duration_ms": dur_ms})
                    yield sse("workflow_node_done", {"run_id": run.id, "node_id": bid, "label": blabel, "duration_ms": dur_ms, "output_preview": out_txt[:320]})
                for ne in out_edges.get(bid, []):
                    ntgt = str(ne["target"])
                    if ntgt not in next_after_branches:
                        next_after_branches.append(ntgt)

            if parallel_outputs:
                combined_par = "\n\n".join(f"### {b['label']}\n{b['output']}" for b in parallel_outputs)
                state["_last_parallel_outputs"] = parallel_outputs
                state["previous"] = {"node_id": nid, "label": label, "output": combined_par}
                last_output = combined_par

            for ntgt in next_after_branches:
                if ntgt not in executed and ntgt not in queue:
                    queue.append(ntgt)
            continue

        # 3. Conditional If / Else Branching Node
        if ntype == "condition":
            st_t = time.perf_counter()
            yield sse("workflow_node_start", {"run_id": run.id, "node_id": nid, "node_type": ntype, "label": label})
            passed, reason = await _evaluate_condition_node(data, state, model_ref)
            dur_ms = int((time.perf_counter() - st_t) * 1000)
            taken_branch = "true" if passed else "false"

            true_targets: list[str] = []
            false_targets: list[str] = []
            for e in out_edges.get(nid, []):
                handle = str(e.get("sourceHandle") or e.get("label") or "").strip().lower()
                tgt = str(e["target"])
                if handle in ("false", "no", "else"):
                    false_targets.append(tgt)
                else:
                    true_targets.append(tgt)

            chosen_targets = true_targets if passed else false_targets
            unchosen_targets = false_targets if passed else true_targets

            # Mark strictly-exclusive unchosen nodes as skipped (don't skip a shared join/output node!)
            chosen_reach = _collect_reachable(chosen_targets, out_edges)
            unchosen_reach = _collect_reachable(unchosen_targets, out_edges)
            strictly_skipped = [x for x in unchosen_reach if x not in chosen_reach]
            for sk_id in strictly_skipped:
                skipped.add(sk_id)
                if sk_id in by_id:
                    _persist_step_row(session, run.id or 0, by_id[sk_id], status="skipped", output_text=f"Skipped ({taken_branch.upper()} branch taken)")

            executed.add(nid)
            state[nid] = {"label": label, "output": reason, "branch": taken_branch}
            _persist_step_row(
                session,
                run.id or 0,
                node,
                status="done",
                output_text=reason,
                branch_taken=taken_branch,
                duration_ms=dur_ms,
            )
            step_summary_strip.append({
                "node_id": nid,
                "label": label,
                "node_type": ntype,
                "status": "done",
                "branch_taken": taken_branch,
                "duration_ms": dur_ms,
            })
            yield sse("workflow_branch_taken", {
                "run_id": run.id,
                "node_id": nid,
                "branch": taken_branch,
                "reason": reason,
                "skipped_nodes": strictly_skipped,
            })
            yield sse("workflow_node_done", {
                "run_id": run.id,
                "node_id": nid,
                "label": label,
                "duration_ms": dur_ms,
                "branch_taken": taken_branch,
                "output_preview": reason,
            })
            for tgt in chosen_targets:
                if tgt not in executed and tgt not in queue:
                    queue.append(tgt)
            continue

        # 4. Standard Node (trigger, connector, tool, agent, merge, output)
        st_t = time.perf_counter()
        yield sse("workflow_node_start", {"run_id": run.id, "node_id": nid, "node_type": ntype, "label": label})
        try:
            out_txt, nmeta = await _execute_single_node(session, conv, user, ctx, node, state, model_ref)
            dur_ms = int((time.perf_counter() - st_t) * 1000)
            executed.add(nid)
            state[nid] = {"label": label, "output": out_txt}
            if ntype != "trigger":
                state["previous"] = {"node_id": nid, "label": label, "output": out_txt}
                last_output = out_txt
            _persist_step_row(
                session,
                run.id or 0,
                node,
                status="done",
                input_preview=str((state.get("trigger") or {}).get("prompt") or "")[:300],
                output_text=out_txt,
                duration_ms=dur_ms,
                meta=nmeta,
            )
            step_summary_strip.append({
                "node_id": nid,
                "label": label,
                "node_type": ntype,
                "status": "done",
                "duration_ms": dur_ms,
            })
            yield sse("workflow_node_done", {
                "run_id": run.id,
                "node_id": nid,
                "label": label,
                "duration_ms": dur_ms,
                "output_preview": out_txt[:320],
            })
            yield sse("activity", {
                "activity": {
                    "id": f"wf-{run.id}-{nid}",
                    "kind": "tool",
                    "icon": "check",
                    "label": f"{label} ({dur_ms}ms)",
                    "status": "done",
                }
            })
            for e in out_edges.get(nid, []):
                tgt = str(e["target"])
                if tgt not in executed and tgt not in skipped and tgt not in queue:
                    queue.append(tgt)
        except Exception as exc:
            dur_ms = int((time.perf_counter() - st_t) * 1000)
            err_str = str(exc)[:300]
            _persist_step_row(session, run.id or 0, node, status="error", output_text=err_str, duration_ms=dur_ms)
            step_summary_strip.append({"node_id": nid, "label": label, "node_type": ntype, "status": "error", "duration_ms": dur_ms})
            run.status = "failed"
            run.final_output = f"Workflow failed at step '{label}': {err_str}"
            run.duration_ms = int((time.perf_counter() - t_run_start) * 1000)
            run.updated_at = utcnow()
            session.add(run)
            session.commit()
            yield sse("workflow_node_error", {"run_id": run.id, "node_id": nid, "label": label, "error": err_str})
            yield sse("error", {"message": run.final_output})
            return

    # Workflow completed cleanly!
    total_ms = int((time.perf_counter() - t_run_start) * 1000)
    final_text = clean_enterprise_markdown(last_output or "Workflow completed with no output.")
    run.status = "completed"
    run.paused_node_id = ""
    run.final_output = final_text
    run.duration_ms = total_ms
    run.state_json = {
        "state": state,
        "executed": sorted(executed),
        "skipped": sorted(skipped),
        "step_strip": step_summary_strip,
    }
    run.updated_at = utcnow()
    session.add(run)

    asst_msg = Message(
        conversation_id=conv.id or 0,
        role="assistant",
        content=final_text,
        meta={
            "agent_slug": workflow_agent.slug,
            "agent_name": workflow_agent.name,
            "workflow_run": {
                "run_id": run.id,
                "status": "completed",
                "duration_ms": total_ms,
                "steps": step_summary_strip,
            },
        },
    )
    session.add(asst_msg)
    conv.updated_at = utcnow()
    session.add(conv)
    session.commit()

    yield sse("replace_text", {"text": final_text})
    yield sse("workflow_done", {
        "run_id": run.id,
        "status": "completed",
        "duration_ms": total_ms,
        "steps": step_summary_strip,
    })
    yield sse("done", {
        "conversation_id": conv.id,
        "agent_slug": workflow_agent.slug,
        "workflow_run_id": run.id,
        "status": "completed",
        "workflow_steps": step_summary_strip,
    })


async def stream_workflow_turn(
    session: Session,
    conv: Conversation,
    user: User,
    workflow_agent: AgentDefinition,
    *,
    prompt: str,
    model_ref: str | None = None,
    environment: str = "Production",
) -> AsyncIterator[str]:
    """Entry point for running a multi-step Agent Studio workflow from Chat, Command Center, or Studio Test Run."""
    # 1. Persist user message
    user_msg = Message(conversation_id=conv.id or 0, role="user", content=prompt)
    session.add(user_msg)
    conv.updated_at = utcnow()
    session.add(conv)
    session.commit()

    yield sse("start", {
        "conversation_id": conv.id,
        "agent_slug": workflow_agent.slug,
        "agent_name": workflow_agent.name,
        "workflow": True,
    })

    # 2. Enforce Pfizer Digital Workplace Guardrails before Trigger runs
    policy = get_guardrails_policy(session)
    if policy.get("enabled", True):
        verdict = await evaluate_prompt_guardrail(
            session,
            prompt,
            has_app_context=conv.team_app_id is not None,
            model_ref=model_ref,
        )
        if not verdict.get("allowed", True):
            refusal = str(verdict.get("refusal_message") or "This request is outside Pfizer Digital workplace scope.")
            session.add(Message(conversation_id=conv.id or 0, role="assistant", content=refusal))
            session.commit()
            yield sse("activity", {
                "activity": {
                    "id": f"gr-{int(time.time() * 1000)}",
                    "kind": "guardrail",
                    "icon": "shield",
                    "label": f"Guardrail blocked ({verdict.get('category', 'policy')})",
                    "status": "done",
                }
            })
            yield sse("replace_text", {"text": refusal})
            yield sse("done", {"conversation_id": conv.id, "agent_slug": workflow_agent.slug, "guardrail_blocked": True})
            return

    # 3. Validate workflow DAG
    wf = _wf_graph(workflow_agent)
    val = validate_workflow_graph(wf)
    if not val["valid"]:
        err_msg = "Workflow validation failed: " + "; ".join(val["errors"])
        yield sse("error", {"message": err_msg})
        return

    nodes = [n for n in (wf.get("nodes") or []) if isinstance(n, dict)]
    triggers = [n for n in nodes if str(n.get("type")) == "trigger"]
    start_id = str(triggers[0]["id"])

    run = WorkflowRun(
        workflow_agent_id=workflow_agent.id or 0,
        workflow_slug=workflow_agent.slug,
        conversation_id=conv.id or 0,
        user_id=user.id or 0,
        status="running",
        prompt=prompt,
    )
    session.add(run)
    session.commit()
    session.refresh(run)

    record_audit(
        session,
        user.id,
        "workflow.run",
        workflow_agent.slug,
        {"run_id": run.id, "conversation_id": conv.id},
    )

    app_obj = session.get(TeamApplication, conv.team_app_id) if conv.team_app_id else None
    init_state: dict[str, Any] = {
        "trigger": {
            "prompt": prompt,
            "app_name": app_obj.name if app_obj else "",
            "app_number": app_obj.number if app_obj else "",
            "environment": environment,
        },
        "previous": {"node_id": start_id, "label": "Trigger", "output": prompt},
    }

    yield sse("workflow_start", {
        "run_id": run.id,
        "workflow_slug": workflow_agent.slug,
        "workflow_name": workflow_agent.name,
    })

    async for chunk in _execute_dag_from_queue(
        session,
        conv,
        user,
        workflow_agent,
        run,
        start_node_ids=[start_id],
        state=init_state,
        executed=set(),
        skipped=set(),
        model_ref=model_ref or workflow_agent.default_model or None,
        environment=environment,
        step_summary_strip=[],
    ):
        yield chunk


async def stream_workflow_resume(
    session: Session,
    action: PendingAction,
    user: User,
    *,
    approved: bool,
    comment: str = "",
    model_ref: str | None = None,
) -> AsyncIterator[str]:
    """Resume a paused WorkflowRun from its Approval / Interactive Input Gate."""
    args = dict(action.arguments or {})
    run_id = int(args.get("workflow_run_id") or 0)
    paused_node_id = str(args.get("node_id") or "")
    run = session.get(WorkflowRun, run_id)
    conv = session.get(Conversation, action.conversation_id)
    if not run or not conv:
        yield sse("error", {"message": "Workflow run not found for this approval gate."})
        return
    workflow_agent = session.get(AgentDefinition, run.workflow_agent_id)
    if not workflow_agent:
        yield sse("error", {"message": "Workflow definition no longer exists."})
        return

    action.status = "approved" if approved else "rejected"
    action.decided_at = utcnow()
    action.result = {"approved": approved, "comment": comment}
    session.add(action)

    wf = _wf_graph(workflow_agent)
    nodes = [n for n in (wf.get("nodes") or []) if isinstance(n, dict)]
    edges = [e for e in (wf.get("edges") or []) if isinstance(e, dict)]
    by_id = {str(n["id"]): n for n in nodes}
    gate_node = by_id.get(paused_node_id) or {"id": paused_node_id, "type": "approval", "data": {"label": "Approval Gate"}}
    gate_label = str((gate_node.get("data") or {}).get("label") or "Approval Gate")

    saved = dict(run.state_json or {})
    state: dict[str, Any] = dict(saved.get("state") or {})
    executed: set[str] = set(saved.get("executed") or [])
    skipped: set[str] = set(saved.get("skipped") or [])
    step_strip: list[dict[str, Any]] = [
        s for s in (saved.get("step_strip") or []) if s.get("node_id") != paused_node_id
    ]
    remaining_q: list[str] = list(saved.get("remaining_queue") or [])
    environment = str(saved.get("environment") or "Production")

    if not approved:
        run.status = "rejected"
        run.final_output = f"Workflow stopped at '{gate_label}' (rejected by {user.name})."
        run.updated_at = utcnow()
        session.add(run)
        _persist_step_row(
            session,
            run.id or 0,
            gate_node,
            status="rejected",
            output_text=comment or "Rejected by reviewer.",
        )
        step_strip.append({"node_id": paused_node_id, "label": gate_label, "node_type": "approval", "status": "rejected", "duration_ms": 0})
        session.add(Message(conversation_id=conv.id or 0, role="assistant", content=run.final_output))
        session.commit()
        yield sse("workflow_node_error", {"run_id": run.id, "node_id": paused_node_id, "label": gate_label, "error": "Rejected by user"})
        yield sse("replace_text", {"text": run.final_output})
        yield sse("done", {"conversation_id": conv.id, "agent_slug": workflow_agent.slug, "workflow_run_id": run.id, "status": "rejected"})
        return

    # Approved! Inject reviewer comment / interactive user_input into workflow state
    executed.add(paused_node_id)
    user_input = (comment or "").strip()
    gate_out = f"Approved by {user.name}" + (f": {user_input}" if user_input else "")
    state[paused_node_id] = {
        "label": gate_label,
        "approved": True,
        "user_input": user_input,
        "output": user_input or gate_out,
    }
    if user_input:
        state["previous"] = {"node_id": paused_node_id, "label": gate_label, "output": user_input}

    _persist_step_row(session, run.id or 0, gate_node, status="done", output_text=gate_out)
    step_strip.append({"node_id": paused_node_id, "label": gate_label, "node_type": "approval", "status": "done", "duration_ms": 0})
    run.status = "running"
    run.paused_node_id = ""
    session.add(run)
    session.commit()

    yield sse("workflow_node_done", {"run_id": run.id, "node_id": paused_node_id, "label": gate_label, "duration_ms": 0, "output_preview": gate_out})

    next_ids = [str(e["target"]) for e in edges if str(e.get("source")) == paused_node_id]
    for qid in remaining_q:
        if qid not in next_ids:
            next_ids.append(qid)

    async for chunk in _execute_dag_from_queue(
        session,
        conv,
        user,
        workflow_agent,
        run,
        start_node_ids=next_ids,
        state=state,
        executed=executed,
        skipped=skipped,
        model_ref=model_ref or workflow_agent.default_model or None,
        environment=environment,
        step_summary_strip=step_strip,
    ):
        yield chunk


def serialize_workflow_run(session: Session, run: WorkflowRun) -> dict[str, Any]:
    steps = session.exec(
        select(WorkflowStepRun)
        .where(WorkflowStepRun.run_id == run.id)
        .order_by(col(WorkflowStepRun.id))
    ).all()
    return {
        "id": run.id,
        "workflow_agent_id": run.workflow_agent_id,
        "workflow_slug": run.workflow_slug,
        "conversation_id": run.conversation_id,
        "status": run.status,
        "prompt": run.prompt,
        "paused_node_id": run.paused_node_id,
        "final_output": run.final_output,
        "duration_ms": run.duration_ms,
        "created_at": iso_utc(run.created_at),
        "updated_at": iso_utc(run.updated_at),
        "steps": [
            {
                "id": s.id,
                "node_id": s.node_id,
                "node_type": s.node_type,
                "label": s.label,
                "status": s.status,
                "input_preview": s.input_preview,
                "output_text": s.output_text,
                "branch_taken": s.branch_taken,
                "duration_ms": s.duration_ms,
                "meta": s.meta or {},
            }
            for s in steps
        ],
    }


def _deterministic_workflow_blueprint(prompt: str) -> dict[str, Any]:
    low = (prompt or "").lower()
    if any(k in low for k in ("browser", "portal", "playwright", "website", "ui")):
        return {
            "name": "Web Portal Watcher Flow",
            "role": "Automated Playwright Monitor Workflow",
            "description": prompt.strip()[:220],
            "icon": "globe",
            "workflow": {
                "nodes": [
                    {"id": "n-trigger", "type": "trigger", "position": {"x": 40, "y": 190}, "data": {"label": "Start Trigger", "trigger_type": "prompt"}},
                    {"id": "n-browser", "type": "tool", "position": {"x": 310, "y": 190}, "data": {"label": "Use Browser", "capability_id": "tool_use_browser", "capability_config": {"browser_url_source": "prompt", "browser_actions": ["extract", "screenshot"]}}},
                    {"id": "n-cond", "type": "condition", "position": {"x": 600, "y": 190}, "data": {"label": "Issue Detected?", "condition_mode": "rule", "operator": "contains", "expected_value": "error"}},
                    {"id": "n-gate", "type": "approval", "position": {"x": 890, "y": 90}, "data": {"label": "Confirm Teams Alert", "gate_mode": "approval", "prompt_question": "Approve posting the portal alert to Microsoft Teams?"}},
                    {"id": "n-teams", "type": "connector", "position": {"x": 1170, "y": 90}, "data": {"label": "Send Teams Message (Hook)", "capability_id": "conn_teams_webhook", "capability_config": {"teams_channel": "#ops-alerts", "teams_trigger": "approval"}}},
                    {"id": "n-out", "type": "output", "position": {"x": 1170, "y": 290}, "data": {"label": "Portal Health Report", "output_format": "Markdown Report"}},
                ],
                "edges": [
                    {"id": "e1", "source": "n-trigger", "target": "n-browser"},
                    {"id": "e2", "source": "n-browser", "target": "n-cond"},
                    {"id": "e3", "source": "n-cond", "target": "n-gate", "sourceHandle": "true", "label": "True"},
                    {"id": "e4", "source": "n-cond", "target": "n-out", "sourceHandle": "false", "label": "False"},
                    {"id": "e5", "source": "n-gate", "target": "n-teams"},
                    {"id": "e6", "source": "n-teams", "target": "n-out"},
                ],
            },
        }

    # Default flagship P1 Parallel RCA + Conditional Approval Flow
    return {
        "name": "P1 Parallel RCA & Approval Flow",
        "role": "Multi-Step Incident Orchestration",
        "description": prompt.strip()[:220] or "Correlates ServiceNow & Dynatrace in parallel, branches on severity, and pauses for approval before writes.",
        "icon": "activity",
        "workflow": {
            "nodes": [
                {"id": "n-trigger", "type": "trigger", "position": {"x": 40, "y": 200}, "data": {"label": "Incident Trigger", "trigger_type": "prompt"}},
                {"id": "n-par", "type": "parallel", "position": {"x": 290, "y": 200}, "data": {"label": "Parallel Investigation"}},
                {"id": "n-snow", "type": "connector", "position": {"x": 540, "y": 90}, "data": {"label": "ServiceNow Read-Only", "capability_id": "conn_snow_read", "capability_config": {"list_queue_tickets": True, "ticket_types": ["incidents", "changes"], "fetch_incident_detail": True, "incident_input_source": "prompt"}}},
                {"id": "n-dt", "type": "connector", "position": {"x": 540, "y": 310}, "data": {"label": "Dynatrace Fetch Logs", "capability_id": "conn_dynatrace_logs", "capability_config": {"dt_targets": ["problems", "logs", "metrics"], "dt_timeframe": "2h"}}},
                {"id": "n-synth", "type": "agent", "position": {"x": 830, "y": 200}, "data": {"label": "RCA Synthesis Agent", "agent_slug": "analyzer", "instructions": "Correlate ServiceNow incidents and Dynatrace telemetry into a verified root cause."}},
                {"id": "n-cond", "type": "condition", "position": {"x": 1110, "y": 200}, "data": {"label": "P1 / Critical Impact?", "condition_mode": "rule", "operator": "priority_p1", "expected_value": "P1"}},
                {"id": "n-gate", "type": "approval", "position": {"x": 1390, "y": 90}, "data": {"label": "Human Approval Gate", "gate_mode": "approval", "prompt_question": "Approve posting RCA work note to ServiceNow & alerting Teams?"}},
                {"id": "n-write", "type": "connector", "position": {"x": 1670, "y": 90}, "data": {"label": "ServiceNow Write", "capability_id": "conn_snow_write", "capability_config": {"write_actions": ["work_note"], "require_approval_note": True}}},
                {"id": "n-out", "type": "output", "position": {"x": 1670, "y": 300}, "data": {"label": "Executive RCA Report", "output_format": "Markdown Report"}},
            ],
            "edges": [
                {"id": "e1", "source": "n-trigger", "target": "n-par"},
                {"id": "e2", "source": "n-par", "target": "n-snow"},
                {"id": "e3", "source": "n-par", "target": "n-dt"},
                {"id": "e4", "source": "n-snow", "target": "n-synth"},
                {"id": "e5", "source": "n-dt", "target": "n-synth"},
                {"id": "e6", "source": "n-synth", "target": "n-cond"},
                {"id": "e7", "source": "n-cond", "target": "n-gate", "sourceHandle": "true", "label": "True"},
                {"id": "e8", "source": "n-cond", "target": "n-out", "sourceHandle": "false", "label": "False"},
                {"id": "e9", "source": "n-gate", "target": "n-write"},
                {"id": "e10", "source": "n-write", "target": "n-out"},
            ],
        },
    }


async def synthesize_workflow_from_prompt(
    prompt: str,
    model_ref: str | None = None,
) -> dict[str, Any]:
    """AI Workflow Co-Builder: generate an auto-laid-out multi-step workflow DAG from plain English."""
    fallback = _deterministic_workflow_blueprint(prompt)
    registry = get_provider_registry()
    if not registry.default_model and not model_ref:
        return {"source": "smart_template", "blueprint": fallback}

    sys_msg = (
        "You are Optimus Agent Studio Workflow Co-Builder for Pfizer Digital.\n"
        "Convert the user's description into a clean left-to-right multi-step workflow DAG JSON.\n"
        "NODE TYPES: trigger, parallel, connector, tool, agent, condition, approval, output.\n"
        "CONNECTOR capability_id values: conn_snow_read, conn_snow_write, conn_db_readonly, conn_dynatrace_logs, conn_nas_logs, conn_teams_webhook.\n"
        "TOOL capability_id values: tool_use_browser, tool_html_presentation, tool_presentation, tool_create_visuals, tool_python_sandbox.\n"
        "AGENT agent_slug values: itsm, analyzer, data-analyst, visualizer, browser, formatting.\n"
        "For condition edges set sourceHandle='true'/'false' and label='True'/'False'.\n"
        "Always place an approval node before conn_snow_write or conn_teams_webhook.\n"
        "Return ONLY valid JSON: {name, role, description, icon, workflow: {nodes: [{id,type,position:{x,y},data:{...}}], edges: [{id,source,target,sourceHandle?,label?}]}}."
    )
    chunks: list[str] = []

    async def _call() -> str:
        async for ev in registry.stream_chat(
            model_ref or None,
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
        raw = await asyncio.wait_for(_call(), timeout=15.0)
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            parsed = json.loads(m.group(0))
            wf = parsed.get("workflow") if isinstance(parsed, dict) else None
            if isinstance(wf, dict) and validate_workflow_graph(wf)["valid"]:
                return {
                    "source": "ai_workflow_cobuilder",
                    "blueprint": {
                        "name": str(parsed.get("name") or fallback["name"])[:56],
                        "role": str(parsed.get("role") or fallback["role"])[:64],
                        "description": str(parsed.get("description") or fallback["description"])[:240],
                        "icon": str(parsed.get("icon") or fallback["icon"]),
                        "workflow": wf,
                    },
                }
    except Exception:
        pass
    return {"source": "smart_template", "blueprint": fallback}
