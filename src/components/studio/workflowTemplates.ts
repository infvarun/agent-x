import type { WorkflowEdgeDef, WorkflowGraphDef, WorkflowNodeDef } from "../../types";
import { generateClientPlaywrightCode } from "./BrowserScriptStudioTab";

export interface WorkflowTemplateDef {
  id: string;
  badge: string;
  tone: "teal" | "yellow" | "lavender" | "sky";
  name: string;
  role: string;
  description: string;
  icon: string;
  workflow: WorkflowGraphDef;
}

const PORTAL_PLAYWRIGHT_STEPS = [
  { id: "wf-bp-1", action: "navigate" as const, target: "http://localhost:8443/", value: "", note: "Open target enterprise portal" },
  { id: "wf-bp-2", action: "wait" as const, target: "", value: "1.5", note: "Wait for metrics to hydrate" },
  { id: "wf-bp-3", action: "extract" as const, target: "main", value: "", note: "Extract visible status metrics" },
  { id: "wf-bp-4", action: "screenshot" as const, target: "portal_health.png", value: "", note: "Capture verification proof" },
];

export const WORKFLOW_TEMPLATES: WorkflowTemplateDef[] = [
  {
    id: "wf-p1-parallel-rca",
    badge: "SRE",
    tone: "teal",
    name: "P1 Parallel RCA & War-Room Alert",
    role: "Parallel Telemetry & Approval Flow",
    description:
      "Runs ServiceNow Read-Only, Dynatrace Fetch Logs & Read NAS Logs concurrently, synthesizes RCA, branches on P1 impact, and pauses for approval before updating ServiceNow & Teams.",
    icon: "activity",
    workflow: {
      nodes: [
        { id: "n-trigger", type: "trigger", position: { x: 40, y: 230 }, data: { label: "Incident Trigger", trigger_type: "prompt" } },
        { id: "n-par", type: "parallel", position: { x: 396, y: 230 }, data: { label: "Parallel Investigation" } },
        {
          id: "n-snow",
          type: "connector",
          position: { x: 752, y: 60 },
          data: {
            label: "ServiceNow Read-Only",
            capability_id: "conn_snow_read",
            capability_config: { list_queue_tickets: true, ticket_types: ["incidents", "changes"], fetch_incident_detail: true, incident_input_source: "prompt" },
          },
        },
        {
          id: "n-dt",
          type: "connector",
          position: { x: 752, y: 230 },
          data: {
            label: "Dynatrace Fetch Logs",
            capability_id: "conn_dynatrace_logs",
            capability_config: { dt_targets: ["problems", "logs", "metrics"], dt_timeframe: "2h", dt_log_level: "error_warn" },
          },
        },
        {
          id: "n-nas",
          type: "connector",
          position: { x: 752, y: 400 },
          data: {
            label: "Read NAS Logs",
            capability_id: "conn_nas_logs",
            capability_config: { nas_paths: ["/mnt/nas/app-logs/*.log"], nas_mode: "tail_errors" },
          },
        },
        {
          id: "n-synth",
          type: "agent",
          position: { x: 1108, y: 230 },
          data: {
            label: "RCA Synthesis Agent",
            agent_slug: "analyzer",
            instructions: "Correlate ServiceNow incidents, Dynatrace errors, and NAS stack traces into a concise root-cause brief.",
          },
        },
        {
          id: "n-cond",
          type: "condition",
          position: { x: 1464, y: 214 },
          data: { label: "P1 / Critical Impact?", condition_mode: "rule", operator: "priority_p1", expected_value: "P1" },
        },
        {
          id: "n-gate",
          type: "approval",
          position: { x: 1820, y: 110 },
          data: {
            label: "War-Room Sign-Off",
            gate_mode: "approval",
            prompt_question: "Approve posting RCA work note to ServiceNow & alerting the Teams war-room channel?",
          },
        },
        {
          id: "n-write",
          type: "connector",
          position: { x: 2176, y: 110 },
          data: {
            label: "ServiceNow Write",
            capability_id: "conn_snow_write",
            capability_config: { write_actions: ["work_note"], require_approval_note: true },
          },
        },
        {
          id: "n-out",
          type: "output",
          position: { x: 2176, y: 320 },
          data: { label: "Executive RCA Report", output_format: "Markdown Report" },
        },
      ],
      edges: [
        { id: "e1", source: "n-trigger", target: "n-par" },
        { id: "e2", source: "n-par", target: "n-snow" },
        { id: "e3", source: "n-par", target: "n-dt" },
        { id: "e4", source: "n-par", target: "n-nas" },
        { id: "e5", source: "n-snow", target: "n-synth" },
        { id: "e6", source: "n-dt", target: "n-synth" },
        { id: "e7", source: "n-nas", target: "n-synth" },
        { id: "e8", source: "n-synth", target: "n-cond" },
        { id: "e9", source: "n-cond", target: "n-gate", sourceHandle: "true", label: "True" },
        { id: "e10", source: "n-cond", target: "n-out", sourceHandle: "false", label: "False" },
        { id: "e11", source: "n-gate", target: "n-write" },
        { id: "e12", source: "n-write", target: "n-out" },
      ],
    },
  },
  {
    id: "wf-cab-gxp-gate",
    badge: "GxP",
    tone: "yellow",
    name: "CAB & GxP Release Readiness Gate",
    role: "Compliance & Change Risk Flow",
    description:
      "Inspects open ServiceNow CAB changes and Dynatrace service health, evaluates release collision risk, and pauses at a GxP approval gate when risk is high.",
    icon: "shield",
    workflow: {
      nodes: [
        { id: "n-trigger", type: "trigger", position: { x: 40, y: 190 }, data: { label: "Release Audit Trigger", trigger_type: "app_context" } },
        { id: "n-par", type: "parallel", position: { x: 396, y: 190 }, data: { label: "Gather CAB + Health" } },
        {
          id: "n-chg",
          type: "connector",
          position: { x: 752, y: 95 },
          data: {
            label: "ServiceNow Read-Only",
            capability_id: "conn_snow_read",
            capability_config: { list_queue_tickets: true, ticket_types: ["changes", "incidents"], fetch_incident_detail: false },
          },
        },
        {
          id: "n-dt",
          type: "connector",
          position: { x: 752, y: 285 },
          data: {
            label: "Dynatrace Fetch Logs",
            capability_id: "conn_dynatrace_logs",
            capability_config: { dt_targets: ["problems", "metrics"], dt_timeframe: "24h" },
          },
        },
        {
          id: "n-audit",
          type: "agent",
          position: { x: 1108, y: 190 },
          data: {
            label: "GxP Change Auditor",
            agent_slug: "itsm",
            instructions: "Check backout plans, overlapping incidents, and GxP test evidence. Score Go / Conditional / No-Go.",
          },
        },
        {
          id: "n-cond",
          type: "condition",
          position: { x: 1464, y: 174 },
          data: { label: "High Risk / No-Go?", condition_mode: "rule", operator: "contains", expected_value: "High" },
        },
        {
          id: "n-gate",
          type: "approval",
          position: { x: 1820, y: 95 },
          data: {
            label: "CAB Lead Override",
            gate_mode: "input",
            prompt_question: "High change risk detected. Enter CAB justification note to approve or deny release:",
            input_placeholder: "CAB ticket / approval note…",
          },
        },
        { id: "n-out", type: "output", position: { x: 2176, y: 190 }, data: { label: "Go / No-Go CAB Matrix", output_format: "Markdown Report" } },
      ],
      edges: [
        { id: "e1", source: "n-trigger", target: "n-par" },
        { id: "e2", source: "n-par", target: "n-chg" },
        { id: "e3", source: "n-par", target: "n-dt" },
        { id: "e4", source: "n-chg", target: "n-audit" },
        { id: "e5", source: "n-dt", target: "n-audit" },
        { id: "e6", source: "n-audit", target: "n-cond" },
        { id: "e7", source: "n-cond", target: "n-gate", sourceHandle: "true", label: "True" },
        { id: "e8", source: "n-cond", target: "n-out", sourceHandle: "false", label: "False" },
        { id: "e9", source: "n-gate", target: "n-out" },
      ],
    },
  },
  {
    id: "wf-csv-batch-deck",
    badge: "Batch",
    tone: "lavender",
    name: "Batch CSV Incident Audit & Deck",
    role: "Bulk CSV Analytics & Presentation Flow",
    description:
      "Reads Incident IDs from an uploaded CSV, pulls ServiceNow details, runs Python SLA anomaly analytics, and delivers an executive 16:9 HTML slide deck.",
    icon: "database",
    workflow: {
      nodes: [
        { id: "n-trigger", type: "trigger", position: { x: 40, y: 180 }, data: { label: "CSV Upload Trigger", trigger_type: "csv_batch" } },
        {
          id: "n-snow",
          type: "connector",
          position: { x: 396, y: 180 },
          data: {
            label: "ServiceNow Read-Only",
            capability_id: "conn_snow_read",
            capability_config: { list_queue_tickets: false, fetch_incident_detail: true, incident_input_source: "csv", csv_column: "incident_number" },
          },
        },
        {
          id: "n-py",
          type: "tool",
          position: { x: 752, y: 180 },
          data: {
            label: "Analyze Data (Python Sandbox)",
            capability_id: "tool_python_sandbox",
            capability_config: { py_tasks: ["profiling", "anomaly", "csv_export"], py_allow_venv_install: true },
          },
        },
        {
          id: "n-deck",
          type: "tool",
          position: { x: 1108, y: 180 },
          data: {
            label: "Create HTML Presentation",
            capability_id: "tool_html_presentation",
            capability_config: { pres_source: "prompt_findings", pres_slides: "5-8", pres_theme: "pfizer_light" },
          },
        },
        { id: "n-out", type: "output", position: { x: 1464, y: 180 }, data: { label: "Executive Slide Deck", output_format: "16:9 Slide Deck" } },
      ],
      edges: [
        { id: "e1", source: "n-trigger", target: "n-snow" },
        { id: "e2", source: "n-snow", target: "n-py" },
        { id: "e3", source: "n-py", target: "n-deck" },
        { id: "e4", source: "n-deck", target: "n-out" },
      ],
    },
  },
  {
    id: "wf-portal-playwright",
    badge: "Web",
    tone: "sky",
    name: "Web Portal Health Watcher (Playwright)",
    role: "Tested Browsing Script & Teams Alert Flow",
    description:
      "Executes a verified Playwright navigation script against your portal, branches if an anomaly is found, pauses for human confirmation, and alerts Teams.",
    icon: "globe",
    workflow: {
      nodes: [
        { id: "n-trigger", type: "trigger", position: { x: 40, y: 190 }, data: { label: "Portal Check Trigger", trigger_type: "prompt" } },
        {
          id: "n-browser",
          type: "tool",
          position: { x: 396, y: 190 },
          data: {
            label: "Use Browser",
            capability_id: "tool_use_browser",
            capability_config: {
              browser_url_source: "fixed_urls",
              browser_urls: ["http://localhost:8443/"],
              browser_actions: ["extract", "screenshot"],
              browser_script: {
                name: "Portal Health Script",
                language: "python",
                steps: PORTAL_PLAYWRIGHT_STEPS,
                playwright_code: generateClientPlaywrightCode(PORTAL_PLAYWRIGHT_STEPS, "python", "Portal Health Script"),
              },
            },
          },
        },
        {
          id: "n-cond",
          type: "condition",
          position: { x: 752, y: 174 },
          data: { label: "Error or Degradation?", condition_mode: "rule", operator: "contains", expected_value: "error" },
        },
        {
          id: "n-gate",
          type: "approval",
          position: { x: 1108, y: 95 },
          data: {
            label: "Approve Teams Alert",
            gate_mode: "approval",
            prompt_question: "Portal anomaly detected. Approve sending Adaptive Card alert to Teams?",
          },
        },
        {
          id: "n-teams",
          type: "connector",
          position: { x: 1464, y: 95 },
          data: {
            label: "Send Teams Message (Hook)",
            capability_id: "conn_teams_webhook",
            capability_config: { teams_channel: "#ops-portal-alerts", teams_trigger: "approval" },
          },
        },
        { id: "n-out", type: "output", position: { x: 1464, y: 295 }, data: { label: "Health Verification Summary", output_format: "Markdown Report" } },
      ],
      edges: [
        { id: "e1", source: "n-trigger", target: "n-browser" },
        { id: "e2", source: "n-browser", target: "n-cond" },
        { id: "e3", source: "n-cond", target: "n-gate", sourceHandle: "true", label: "True" },
        { id: "e4", source: "n-cond", target: "n-out", sourceHandle: "false", label: "False" },
        { id: "e5", source: "n-gate", target: "n-teams" },
        { id: "e6", source: "n-teams", target: "n-out" },
      ],
    },
  },
];

export const DEFAULT_BLANK_WORKFLOW: WorkflowGraphDef = {
  nodes: [
    { id: "n-trigger", type: "trigger", position: { x: 60, y: 190 }, data: { label: "Start Trigger", trigger_type: "prompt" } },
    {
      id: "n-snow",
      type: "connector",
      position: { x: 416, y: 190 },
      data: {
        label: "ServiceNow Read-Only",
        capability_id: "conn_snow_read",
        capability_config: { list_queue_tickets: true, ticket_types: ["incidents"], fetch_incident_detail: true, incident_input_source: "prompt" },
      },
    },
    { id: "n-out", type: "output", position: { x: 772, y: 190 }, data: { label: "Summary Report", output_format: "Markdown Report" } },
  ],
  edges: [
    { id: "e-start-snow", source: "n-trigger", target: "n-snow" },
    { id: "e-snow-out", source: "n-snow", target: "n-out" },
  ],
};

/** Detect whether adding `source -> target` would introduce a cycle in the workflow DAG. */
export function wouldCreateCycle(
  edges: WorkflowEdgeDef[],
  source: string,
  target: string,
): boolean {
  if (source === target) return true;
  const adj = new Map<string, string[]>();
  for (const e of edges) {
    const arr = adj.get(e.source) ?? [];
    arr.push(e.target);
    adj.set(e.source, arr);
  }
  const visited = new Set<string>();
  const stack = [target];
  while (stack.length > 0) {
    const cur = stack.pop()!;
    if (cur === source) return true;
    if (visited.has(cur)) continue;
    visited.add(cur);
    for (const nxt of adj.get(cur) ?? []) {
      stack.push(nxt);
    }
  }
  return false;
}

/** Clean left-to-right layered DAG auto-layout (zero overlaps, crisp spacing). */
export function autoLayoutWorkflowNodes(
  nodes: WorkflowNodeDef[],
  edges: WorkflowEdgeDef[],
): WorkflowNodeDef[] {
  if (nodes.length === 0) return nodes;
  const adj = new Map<string, string[]>();
  const indeg = new Map<string, number>();
  for (const n of nodes) {
    adj.set(n.id, []);
    indeg.set(n.id, 0);
  }
  for (const e of edges) {
    if (!adj.has(e.source) || !indeg.has(e.target)) continue;
    adj.get(e.source)!.push(e.target);
    indeg.set(e.target, (indeg.get(e.target) ?? 0) + 1);
  }

  const layer = new Map<string, number>();
  const queue: string[] = [];
  for (const n of nodes) {
    if ((indeg.get(n.id) ?? 0) === 0) {
      layer.set(n.id, 0);
      queue.push(n.id);
    }
  }
  while (queue.length > 0) {
    const cur = queue.shift()!;
    const curL = layer.get(cur) ?? 0;
    for (const nxt of adj.get(cur) ?? []) {
      layer.set(nxt, Math.max(layer.get(nxt) ?? 0, curL + 1));
      indeg.set(nxt, (indeg.get(nxt) ?? 1) - 1);
      if ((indeg.get(nxt) ?? 0) <= 0) {
        queue.push(nxt);
      }
    }
  }

  const byLayer = new Map<number, WorkflowNodeDef[]>();
  for (const n of nodes) {
    const l = layer.get(n.id) ?? 0;
    const arr = byLayer.get(l) ?? [];
    arr.push(n);
    byLayer.set(l, arr);
  }

  const colWidth = 356;
  const rowHeight = 168;
  const positioned = new Map<string, { x: number; y: number }>();
  for (const [l, group] of byLayer.entries()) {
    const startY = Math.round(220 - ((group.length - 1) * rowHeight) / 2);
    group.forEach((n, idx) => {
      positioned.set(n.id, { x: 40 + l * colWidth, y: Math.max(40, startY + idx * rowHeight) });
    });
  }

  return nodes.map((n) => ({
    ...n,
    position: positioned.get(n.id) ?? n.position,
  }));
}
